@preconcurrency import AVFoundation
import Foundation

/// Keeps the microphone's audio for a short while and sends it to the hub, so a conversation this
/// phone heard (even in another room from the Mac) can be told apart by voice once it is over.
///
/// Audio is written as one-minute 16 kHz mono AAC files named by the wall-clock time of their first
/// sample (`<unix ms>.caf`, ~0.25 MB a minute). Each finished minute is uploaded and deleted here; the
/// hub deletes it as soon as no open conversation needs it. Files that can't be sent are dropped
/// after `keep`, so nothing piles up while the hub is unreachable.
final class KeptAudio: @unchecked Sendable {
    static let sampleRate = 16_000.0
    private let dir: URL
    private let chunkSeconds: Double
    private let keep: TimeInterval
    private let lock = NSLock()
    private var file: AVAudioFile?
    private var fileURL: URL?
    private var fileStart = Date.distantPast
    private var nextAt: Date?
    private var converter: AVAudioConverter?
    private var uploading = false
    private let format = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: sampleRate, channels: 1, interleaved: false)!
    private let session: URLSession
    private(set) var lastError: String?
    private(set) var sent = 0

    init(chunkSeconds: Double = 60, keep: TimeInterval = 2 * 3600) {
        let base = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        dir = base.appendingPathComponent("autoagent-audio", isDirectory: true)
        self.chunkSeconds = chunkSeconds
        self.keep = keep
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true,
                                                 attributes: [.protectionKey: FileProtectionType.completeUntilFirstUserAuthentication])
        var noBackup = URLResourceValues()
        noBackup.isExcludedFromBackup = true
        var d = dir
        try? d.setResourceValues(noBackup)
        let cfg = URLSessionConfiguration.default
        cfg.timeoutIntervalForRequest = 30
        session = URLSession(configuration: cfg)
    }

    /// Append a microphone buffer whose first sample was recorded at `capturedAt`.
    func append(_ buffer: AVAudioPCMBuffer, capturedAt: Date) {
        lock.lock(); defer { lock.unlock() }
        guard let out = convert(buffer) else { return }
        let duration = Double(out.frameLength) / Self.sampleRate
        // a gap (mic restarted, buffers lost) or a full minute starts a new file, so file names stay exact
        let gap = nextAt.map { abs(capturedAt.timeIntervalSince($0)) > 0.25 } ?? true
        let start = gap ? capturedAt : (nextAt ?? capturedAt)
        if file == nil || gap || capturedAt.timeIntervalSince(fileStart) >= chunkSeconds {
            open(at: start)
        }
        do { try file?.write(from: out) } catch { lastError = "write: \(error.localizedDescription)"; file = nil }
        nextAt = start.addingTimeInterval(duration)
    }

    /// The microphone stopped: finish the current file so it can be sent.
    func close() {
        lock.withLock { file = nil; fileURL = nil; nextAt = nil }
    }

    /// Send every finished minute to the hub, oldest first; delete each once the hub has it.
    func upload(hubURL: String, token: String) {
        let todo: [URL] = lock.withLock {
            guard !uploading, !hubURL.isEmpty, !token.isEmpty else { return [] }
            let all = ((try? FileManager.default.contentsOfDirectory(at: dir, includingPropertiesForKeys: nil)) ?? [])
                .filter { $0.pathExtension == "caf" && $0 != fileURL }
                .sorted { $0.lastPathComponent < $1.lastPathComponent }
            let now = Date().timeIntervalSince1970
            let fresh = all.filter { url in
                guard let ms = Double(url.deletingPathExtension().lastPathComponent), now - ms / 1000 <= keep else {
                    try? FileManager.default.removeItem(at: url)   // too old to matter: never piles up
                    return false
                }
                return true
            }
            uploading = !fresh.isEmpty
            return fresh
        }
        guard !todo.isEmpty else { return }
        let base = hubURL.trimmingCharacters(in: CharacterSet(charactersIn: "/"))
        Task {
            for url in todo {
                guard let dest = URL(string: "\(base)/api/audio/phone/\(url.lastPathComponent)"),
                      let body = try? Data(contentsOf: url) else { continue }
                var req = URLRequest(url: dest)
                req.httpMethod = "POST"
                req.setValue("application/octet-stream", forHTTPHeaderField: "Content-Type")
                req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
                do {
                    let (_, resp) = try await session.upload(for: req, from: body)
                    let code = (resp as? HTTPURLResponse)?.statusCode ?? -1
                    if code == 200 || code == 400 || code == 413 {   // stored, or one the hub will never take
                        try? FileManager.default.removeItem(at: url)
                        lock.withLock { if code == 200 { sent += 1 }; lastError = code == 200 ? nil : "audio HTTP \(code)" }
                    } else {
                        lock.withLock { lastError = "audio HTTP \(code)" }
                        break
                    }
                } catch {
                    lock.withLock { lastError = "audio: \(error.localizedDescription)" }
                    break
                }
            }
            lock.withLock { uploading = false }
        }
    }

    private func open(at start: Date) {
        file = nil
        let url = dir.appendingPathComponent("\(Int64((start.timeIntervalSince1970 * 1000).rounded())).caf")
        let settings: [String: Any] = [AVFormatIDKey: kAudioFormatMPEG4AAC, AVSampleRateKey: Self.sampleRate,
                                       AVNumberOfChannelsKey: 1, AVEncoderBitRateKey: 32_000]
        do {
            file = try AVAudioFile(forWriting: url, settings: settings, commonFormat: .pcmFormatFloat32, interleaved: false)
            fileURL = url
            fileStart = start
        } catch {
            lastError = "open: \(error.localizedDescription)"
            fileURL = nil
        }
    }

    private func convert(_ buffer: AVAudioPCMBuffer) -> AVAudioPCMBuffer? {
        if converter == nil || converter?.inputFormat != buffer.format {
            converter = AVAudioConverter(from: buffer.format, to: format)
            converter?.primeMethod = .none
        }
        guard let converter else { return nil }
        let capacity = AVAudioFrameCount(Double(buffer.frameLength) * Self.sampleRate / buffer.format.sampleRate + 1024)
        guard let out = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: capacity) else { return nil }
        var consumed = false
        var err: NSError?
        converter.convert(to: out, error: &err) { _, status in
            if consumed { status.pointee = .noDataNow; return nil }
            consumed = true
            status.pointee = .haveData
            return buffer
        }
        return err == nil && out.frameLength > 0 ? out : nil
    }
}

/// When a tap buffer's first sample was recorded, on the wall clock.
func captureDate(_ when: AVAudioTime, now: Date = Date()) -> Date {
    guard when.isHostTimeValid else { return now }
    let ago = AVAudioTime.seconds(forHostTime: mach_absolute_time()) - AVAudioTime.seconds(forHostTime: when.hostTime)
    return now.addingTimeInterval(-ago)
}
