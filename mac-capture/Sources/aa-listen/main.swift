// aa-listen: always-on Mac microphone -> on-device transcription -> autoagent hub.
//
//   aa-listen --file <audio>          transcribe a file (whole-file API)
//   aa-listen --stream-file <audio>   push a file through the live path in mic-sized chunks
//   aa-listen --mic                   listen continuously and post phrases to the hub
//
// Hub URL and token come from AUTOAGENT_URL (default http://127.0.0.1:8765) and ~/.autoagent/token.

@preconcurrency import AVFoundation
import Foundation
import TranscriptionKit

let args = CommandLine.arguments
setvbuf(stdout, nil, _IOLBF, 0)  // line-buffered so logs show up when piped

func hubPoster() -> (@Sendable (TranscriptSegment) -> Void) {
    let base = ProcessInfo.processInfo.environment["AUTOAGENT_URL"] ?? "http://127.0.0.1:8765"
    let tokenPath = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".autoagent/token")
    let token = (try? String(contentsOf: tokenPath, encoding: .utf8))?.trimmingCharacters(in: .whitespacesAndNewlines) ?? ""
    let host = Host.current().localizedName ?? "mac"
    return { seg in
        let id = "\(host)-\(Int(seg.startedAt.timeIntervalSince1970 * 1000))"
        let day = ISO8601DateFormatter.string(from: seg.startedAt, timeZone: .current, formatOptions: [.withFullDate])
        let body: [String: Any] = [
            "device": host,
            "events": [[
                "source": "mac_mic", "external_id": id, "thread_id": "mac:\(day)",
                "thread_name": "Mac microphone", "speaker": "mic",
                "text": seg.text, "ts": seg.startedAt.timeIntervalSince1970,
            ]],
        ]
        var req = URLRequest(url: URL(string: base + "/api/events")!)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.httpBody = try? JSONSerialization.data(withJSONObject: body)
        URLSession.shared.dataTask(with: req) { _, resp, err in
            let code = (resp as? HTTPURLResponse)?.statusCode ?? -1
            if err != nil || code != 200 { FileHandle.standardError.write("post failed \(code) \(String(describing: err))\n".data(using: .utf8)!) }
        }.resume()
        print("[\(seg.startedAt)] \(seg.text)")
    }
}

if args.count >= 3 && args[1] == "--file" {
    for l in try await LiveTranscriber.transcribeFile(URL(fileURLWithPath: args[2])) { print("FINAL:", l) }
    exit(0)
}

if args.count >= 3 && args[1] == "--stream-file" {
    // Simulates the microphone: 48 kHz float buffers of 4800 frames, delivered in order.
    let src = try AVAudioFile(forReading: URL(fileURLWithPath: args[2]))
    let micFormat = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: 48000, channels: 1, interleaved: false)!
    let conv = AVAudioConverter(from: src.processingFormat, to: micFormat)!
    let whole = AVAudioPCMBuffer(pcmFormat: src.processingFormat, frameCapacity: AVAudioFrameCount(src.length))!
    try src.read(into: whole)
    let up = AVAudioPCMBuffer(pcmFormat: micFormat, frameCapacity: AVAudioFrameCount(Double(src.length) * 48000 / src.processingFormat.sampleRate) + 4800)!
    var fed = false
    _ = conv.convert(to: up, error: nil) { _, st in
        if fed { st.pointee = .endOfStream; return nil }
        fed = true; st.pointee = .haveData; return whole
    }
    let count = Counter()
    let t = LiveTranscriber(onSegment: { seg in count.add(); print("SEGMENT:", seg.text) },
                            onError: { print("ERROR:", $0) })
    try await t.start(locale: Locale(identifier: "en-US"))
    var offset: AVAudioFrameCount = 0
    while offset < up.frameLength {
        let n = min(4800, up.frameLength - offset)
        let chunk = AVAudioPCMBuffer(pcmFormat: micFormat, frameCapacity: n)!
        chunk.frameLength = n
        memcpy(chunk.floatChannelData![0], up.floatChannelData![0] + Int(offset), Int(n) * 4)
        t.append(chunk)
        offset += n
    }
    await t.stop()
    print("segments:", count.value)
    exit(count.value > 0 ? 0 : 1)
}

if args.count >= 2 && args[1] == "--mic" {
    let post = hubPoster()
    let transcriber = LiveTranscriber(onSegment: post, onError: { FileHandle.standardError.write("transcriber: \($0)\n".data(using: .utf8)!) })
    try await transcriber.start()
    let engine = AVAudioEngine()
    let input = engine.inputNode
    let fmt = input.outputFormat(forBus: 0)
    input.installTap(onBus: 0, bufferSize: 4096, format: fmt) { buf, _ in transcriber.append(buf) }
    try engine.start()
    print("listening on \(fmt.sampleRate) Hz; Ctrl-C to stop")
    signal(SIGINT, SIG_IGN)
    let sig = DispatchSource.makeSignalSourceSignal(SIGINT)
    sig.setEventHandler {
        engine.stop()
        Task { await transcriber.stop(); exit(0) }
    }
    sig.resume()
    while true { try await Task.sleep(for: .seconds(3600)) }
}

print("usage: aa-listen --file <audio> | --stream-file <audio> | --mic")
exit(2)

final class Counter: @unchecked Sendable {
    private let l = NSLock(); private var n = 0
    func add() { l.withLock { n += 1 } }
    var value: Int { l.withLock { n } }
}

extension DispatchSource {
    static func makeSignalSourceSignal(_ s: Int32) -> DispatchSourceSignal { makeSignalSource(signal: s, queue: .main) }
}
