// On-device continuous transcription with Apple's SpeechAnalyzer (iOS 26 / macOS 26).
// Shared verbatim by the Mac helper and the iPhone capture module.

@preconcurrency import AVFoundation
import Foundation
@preconcurrency import Speech

public struct TranscriptSegment: Sendable {
    public let text: String
    public let startedAt: Date
    public let endedAt: Date
}

public enum TranscriberError: Error, CustomStringConvertible {
    case unsupportedLocale(String)
    case noAudioFormat
    case converterFailed
    case unavailableOnDevice

    public var description: String {
        switch self {
        case .unsupportedLocale(let l): return "speech model not available for locale \(l)"
        case .noAudioFormat: return "no compatible audio format"
        case .converterFailed: return "could not convert microphone audio"
        case .unavailableOnDevice: return "on-device transcription isn't available here (it needs a real iPhone/Mac with a Neural Engine; the Simulator can't run it)"
        }
    }
}

/// Feed it microphone buffers (in order, from one thread); it emits finished phrases.
public final class LiveTranscriber: @unchecked Sendable {
    private let lock = NSLock()
    private var analyzer: SpeechAnalyzer?
    private var transcriber: SpeechTranscriber?
    private var inputContinuation: AsyncStream<AnalyzerInput>.Continuation?
    private var resultsTask: Task<Void, Never>?
    private var converter: AVAudioConverter?
    public private(set) var analyzerFormat: AVAudioFormat?
    private let onSegment: @Sendable (TranscriptSegment) -> Void
    private let onError: @Sendable (String) -> Void
    private let onEnded: @Sendable () -> Void
    private var sessionStart = Date()
    private var stopping = false
    /// Audio buffers dropped because the analyzer fell behind (bounded queue).
    public private(set) var droppedBuffers = 0

    /// `onEnded` fires if the analyzer stops producing results without `stop()` being called
    /// (it crashed or finished on its own); the owner should restart.
    public init(onSegment: @escaping @Sendable (TranscriptSegment) -> Void,
                onError: @escaping @Sendable (String) -> Void = { _ in },
                onEnded: @escaping @Sendable () -> Void = {}) {
        self.onSegment = onSegment
        self.onError = onError
        self.onEnded = onEnded
    }

    /// Downloads the on-device model if needed, then starts the analyzer.
    public func start(locale: Locale = .current) async throws {
        guard let supported = await SpeechTranscriber.supportedLocale(equivalentTo: locale) else {
            throw TranscriberError.unsupportedLocale(locale.identifier)
        }
        let transcriber = SpeechTranscriber(locale: supported, preset: .transcription)
        try await Self.ensureModel(for: transcriber, locale: supported)
        guard let format = await SpeechAnalyzer.bestAvailableAudioFormat(compatibleWith: [transcriber]) else {
            throw TranscriberError.noAudioFormat
        }
        let (stream, continuation) = AsyncStream<AnalyzerInput>.makeStream(bufferingPolicy: .bufferingNewest(3000))  // ~4 min of audio
        let analyzer = SpeechAnalyzer(modules: [transcriber])
        try await analyzer.prepareToAnalyze(in: format)
        lock.withLock {
            self.transcriber = transcriber
            self.analyzer = analyzer
            self.analyzerFormat = format
            self.inputContinuation = continuation
            self.converter = nil
            self.sessionStart = Date()
            self.stopping = false
        }
        let onSegment = self.onSegment
        let onError = self.onError
        let onEnded = self.onEnded
        resultsTask = Task { [weak self] in
            do {
                for try await result in transcriber.results where result.isFinal {
                    let text = String(result.text.characters).trimmingCharacters(in: .whitespacesAndNewlines)
                    guard !text.isEmpty else { continue }
                    // Wall clock, not session start + audio offset: dropped buffers would skew the latter.
                    let end = Date()
                    let dur = result.range.duration.isNumeric ? result.range.duration.seconds : 0
                    onSegment(TranscriptSegment(text: text, startedAt: end.addingTimeInterval(-dur), endedAt: end))
                }
            } catch {
                onError("results: \(error)")
            }
            if let self, !self.lock.withLock({ self.stopping }) { onEnded() }
        }
        try await analyzer.start(inputSequence: stream)
    }

    /// Call from the audio tap with the hardware-format buffer.
    public func append(_ buffer: AVAudioPCMBuffer) {
        lock.lock(); defer { lock.unlock() }
        guard let continuation = inputContinuation, let target = analyzerFormat else { return }
        if buffer.format == target {
            if case .dropped = continuation.yield(AnalyzerInput(buffer: buffer)) { droppedBuffers += 1 }
            return
        }
        if converter == nil || converter?.inputFormat != buffer.format {
            converter = AVAudioConverter(from: buffer.format, to: target)
            converter?.primeMethod = .none
        }
        guard let converter else { return }
        let ratio = target.sampleRate / buffer.format.sampleRate
        let capacity = AVAudioFrameCount(Double(buffer.frameLength) * ratio + 1024)
        guard let out = AVAudioPCMBuffer(pcmFormat: target, frameCapacity: capacity) else { return }
        var consumed = false
        var err: NSError?
        let status = converter.convert(to: out, error: &err) { _, outStatus in
            if consumed { outStatus.pointee = .noDataNow; return nil }
            consumed = true
            outStatus.pointee = .haveData
            return buffer
        }
        if status == .error || err != nil { onError("convert: \(String(describing: err))"); return }
        if out.frameLength > 0, case .dropped = continuation.yield(AnalyzerInput(buffer: out)) { droppedBuffers += 1 }
    }

    /// Flush pending speech into final results and stop.
    public func stop() async {
        let analyzer: SpeechAnalyzer? = lock.withLock {
            stopping = true
            inputContinuation?.finish()
            inputContinuation = nil
            return self.analyzer
        }
        do { try await analyzer?.finalizeAndFinishThroughEndOfInput() } catch { onError("finish: \(error)") }
        await resultsTask?.value
        lock.withLock {
            resultsTask = nil
            self.analyzer = nil
            transcriber = nil
        }
    }

    /// Apps must reserve a locale before they can check or download its on-device model
    /// ("not subscribed to transcription.<lang>" otherwise). Reserving an already reserved
    /// locale is a no-op.
    static func ensureModel(for transcriber: SpeechTranscriber, locale: Locale) async throws {
        guard SpeechTranscriber.isAvailable else { throw TranscriberError.unavailableOnDevice }
        let reserved = await AssetInventory.reservedLocales
        if !reserved.contains(where: { $0.identifier == locale.identifier }),
           reserved.count >= AssetInventory.maximumReservedLocales, let oldest = reserved.first {
            await AssetInventory.release(reservedLocale: oldest)  // free a slot (the limit is small)
        }
        _ = try await AssetInventory.reserve(locale: locale)
        if let request = try await AssetInventory.assetInstallationRequest(supporting: [transcriber]) {
            try await request.downloadAndInstall()
        }
    }

    /// Convenience for tests: transcribe a whole audio file.
    public static func transcribeFile(_ url: URL, locale: Locale = Locale(identifier: "en-US")) async throws -> [String] {
        guard let supported = await SpeechTranscriber.supportedLocale(equivalentTo: locale) else {
            throw TranscriberError.unsupportedLocale(locale.identifier)
        }
        let transcriber = SpeechTranscriber(locale: supported, preset: .transcription)
        try await ensureModel(for: transcriber, locale: supported)
        let analyzer = SpeechAnalyzer(modules: [transcriber])
        let file = try AVAudioFile(forReading: url)
        async let collected: [String] = {
            var out: [String] = []
            for try await r in transcriber.results where r.isFinal { out.append(String(r.text.characters)) }
            return out
        }()
        try await analyzer.start(inputAudioFile: file, finishAfterFile: true)
        return try await collected
    }
}
