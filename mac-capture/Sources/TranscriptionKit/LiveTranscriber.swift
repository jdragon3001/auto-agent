// On-device continuous transcription with Apple's SpeechAnalyzer (iOS 26 / macOS 26).
// Shared verbatim by the Mac helper and the iPhone capture module.

@preconcurrency import AVFoundation
import CoreMedia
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
    /// Timeline position (seconds after sessionStart) where the next timestamped buffer starts.
    private var nextAt: Double?
    private var timestamped = false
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
            self.nextAt = nil
            self.timestamped = false
        }
        let onSegment = self.onSegment
        let onError = self.onError
        let onEnded = self.onEnded
        resultsTask = Task { [weak self] in
            do {
                for try await result in transcriber.results where result.isFinal {
                    let text = String(result.text.characters).trimmingCharacters(in: .whitespacesAndNewlines)
                    guard !text.isEmpty else { continue }
                    let (start, timed) = self?.lock.withLock { (self!.sessionStart, self!.timestamped) } ?? (Date(), false)
                    if timed, result.range.start.isNumeric, result.range.end.isNumeric {
                        // buffers carried their capture time, so the result's range is on the wall clock
                        onSegment(TranscriptSegment(text: text, startedAt: start.addingTimeInterval(result.range.start.seconds),
                                                    endedAt: start.addingTimeInterval(result.range.end.seconds)))
                        continue
                    }
                    // Untimed audio: wall clock at arrival, not session start + offset (dropped buffers would skew it).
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

    /// Call from the audio tap with the hardware-format buffer. Pass `capturedAt` (when the buffer's
    /// first sample was recorded) to get segment times on the wall clock, exact to the audio: they
    /// then line up with other recordings of the same audio, such as the one used to tell speakers apart.
    public func append(_ buffer: AVAudioPCMBuffer, capturedAt: Date? = nil) {
        lock.lock(); defer { lock.unlock() }
        guard let continuation = inputContinuation, let target = analyzerFormat else { return }
        if buffer.format == target {
            let time = capturedAt.map { position(of: buffer, capturedAt: $0) }
            if case .dropped = continuation.yield(AnalyzerInput(buffer: buffer, bufferStartTime: time)) { droppedBuffers += 1 }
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
        guard out.frameLength > 0 else { return }
        // timed by the converted audio actually handed over, so consecutive buffers never overlap
        let time = capturedAt.map { position(of: out, capturedAt: $0) }
        if case .dropped = continuation.yield(AnalyzerInput(buffer: out, bufferStartTime: time)) { droppedBuffers += 1 }
    }

    /// Where a buffer sits on the analyzer's timeline. Consecutive buffers follow on sample-exactly;
    /// the clock is consulted again only after a real gap (the mic stopped, buffers were lost),
    /// so host-clock jitter never makes buffers overlap. Caller holds the lock.
    private func position(of buffer: AVAudioPCMBuffer, capturedAt: Date) -> CMTime {
        timestamped = true
        let wall = capturedAt.timeIntervalSince(sessionStart)
        var at = nextAt ?? wall
        if abs(wall - at) > 0.25 { at = max(wall, nextAt ?? wall) }
        let rate = buffer.format.sampleRate
        let start = CMTime(value: CMTimeValue((at * rate).rounded()), timescale: CMTimeScale(rate))
        // the next buffer starts exactly where this one ends, in whole samples (no rounding overlap)
        nextAt = Double(start.value + CMTimeValue(buffer.frameLength)) / rate
        return start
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
