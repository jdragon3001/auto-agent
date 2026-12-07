@preconcurrency import AVFoundation
import Foundation

/// Keeps the microphone's audio for a short while, as one-minute 16 kHz mono files named by the
/// wall-clock time of their first sample (`<unix ms>.caf`). It exists so the hub can tell speakers
/// apart once a conversation is over; the hub deletes each file as soon as it has been used or
/// turns out not to be needed, and `prune` removes anything older than `keep` regardless.
public final class RollingAudio: @unchecked Sendable {
    public static let sampleRate = 16_000.0
    private let dir: URL
    private let chunkSeconds: Double
    private let keep: TimeInterval
    private let lock = NSLock()
    private var file: AVAudioFile?
    private var fileStart = Date.distantPast
    private var nextAt: Date?
    private var converter: AVAudioConverter?
    private let format = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: sampleRate, channels: 1, interleaved: false)!
    public private(set) var lastError: String?

    public init(dir: URL, chunkSeconds: Double = 60, keep: TimeInterval = 6 * 3600) {
        self.dir = dir
        self.chunkSeconds = chunkSeconds
        self.keep = keep
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true,
                                                 attributes: [.posixPermissions: 0o700])
    }

    /// Append a microphone buffer recorded at `capturedAt` (its first sample).
    public func append(_ buffer: AVAudioPCMBuffer, capturedAt: Date) {
        lock.lock(); defer { lock.unlock() }
        guard let out = convert(buffer) else { return }
        let duration = Double(out.frameLength) / Self.sampleRate
        // a gap (mic stopped, buffers lost) or a full minute starts a new file, so file names stay exact
        let gap = nextAt.map { abs(capturedAt.timeIntervalSince($0)) > 0.25 } ?? true
        if file == nil || gap || capturedAt.timeIntervalSince(fileStart) >= chunkSeconds {
            open(at: gap ? capturedAt : (nextAt ?? capturedAt))
        }
        do { try file?.write(from: out) } catch { lastError = "write: \(error)"; file = nil }
        nextAt = (gap ? capturedAt : (nextAt ?? capturedAt)).addingTimeInterval(duration)
    }

    public func close() {
        lock.withLock { file = nil; nextAt = nil }
    }

    /// Delete files older than `keep` (the hub normally deletes them much sooner).
    public func prune(now: Date = Date()) {
        let files = (try? FileManager.default.contentsOfDirectory(at: dir, includingPropertiesForKeys: nil)) ?? []
        for f in files where f.pathExtension == "caf" {
            if let ms = Double(f.deletingPathExtension().lastPathComponent),
               now.timeIntervalSince1970 - ms / 1000 > keep {
                try? FileManager.default.removeItem(at: f)
            }
        }
    }

    private func open(at start: Date) {
        file = nil
        let url = dir.appendingPathComponent("\(Int64((start.timeIntervalSince1970 * 1000).rounded())).caf")
        let settings: [String: Any] = [AVFormatIDKey: kAudioFormatLinearPCM, AVSampleRateKey: Self.sampleRate,
                                       AVNumberOfChannelsKey: 1, AVLinearPCMBitDepthKey: 16,
                                       AVLinearPCMIsFloatKey: false, AVLinearPCMIsBigEndianKey: false]
        do {
            file = try AVAudioFile(forWriting: url, settings: settings, commonFormat: .pcmFormatFloat32, interleaved: false)
            try? FileManager.default.setAttributes([.posixPermissions: 0o600], ofItemAtPath: url.path)
            fileStart = start
        } catch {
            lastError = "open: \(error)"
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
public func captureDate(_ when: AVAudioTime, now: Date = Date()) -> Date {
    guard when.isHostTimeValid else { return now }
    let ago = AVAudioTime.seconds(forHostTime: mach_absolute_time()) - AVAudioTime.seconds(forHostTime: when.hostTime)
    return now.addingTimeInterval(-ago)
}
