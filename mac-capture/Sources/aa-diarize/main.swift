// aa-diarize: who spoke when, on this Mac, for one stretch of kept microphone audio.
//
//   aa-diarize --prepare                         download the speaker models once (the only network use)
//   aa-diarize --dir D --from T1 --to T2         diarize the audio kept in D between unix times T1 and T2
//   aa-diarize --file F.wav                      diarize one audio file (testing); times are seconds into it
//
// Prints JSON: {"audio_seconds", "speech_seconds", "segments": [{"speaker", "start", "end"}],
// "speakers": {"S1": {"seconds", "embedding"}}}. Segment times are unix seconds (or file seconds).
// Embeddings are unit length. Runs with the network disabled unless --prepare is given.

@preconcurrency import AVFoundation
import FluidAudio
import Foundation
import SpeakerCore

let args = CommandLine.arguments
func arg(_ name: String) -> String? {
    guard let i = args.firstIndex(of: name), i + 1 < args.count else { return nil }
    return args[i + 1]
}
func fail(_ msg: String) -> Never {
    FileHandle.standardError.write(Data("aa-diarize: \(msg)\n".utf8))
    exit(1)
}

let rate = 16_000.0

/// The samples of `url` from `offset` for `length` seconds, as 16 kHz mono floats.
func read(_ url: URL, offset: Double, length: Double) throws -> [Float] {
    let f = try AVAudioFile(forReading: url, commonFormat: .pcmFormatFloat32, interleaved: false)
    guard f.processingFormat.sampleRate == rate, f.processingFormat.channelCount == 1 else {
        throw NSError(domain: "aa-diarize", code: 1, userInfo: [NSLocalizedDescriptionKey: "\(url.lastPathComponent) is not 16 kHz mono"])
    }
    f.framePosition = AVAudioFramePosition(offset * rate)
    let n = AVAudioFrameCount(max(0, min(length * rate, Double(f.length - f.framePosition))))
    guard n > 0, let buf = AVAudioPCMBuffer(pcmFormat: f.processingFormat, frameCapacity: n) else { return [] }
    try f.read(into: buf, frameCount: n)
    return Array(UnsafeBufferPointer(start: buf.floatChannelData![0], count: Int(buf.frameLength)))
}

/// A whole file converted to 16 kHz mono.
func readAny(_ url: URL) throws -> [Float] {
    let f = try AVAudioFile(forReading: url)
    let target = AVAudioFormat(commonFormat: .pcmFormatFloat32, sampleRate: rate, channels: 1, interleaved: false)!
    guard let input = AVAudioPCMBuffer(pcmFormat: f.processingFormat, frameCapacity: AVAudioFrameCount(f.length)) else { return [] }
    try f.read(into: input)
    let conv = AVAudioConverter(from: f.processingFormat, to: target)!
    let out = AVAudioPCMBuffer(pcmFormat: target, frameCapacity: AVAudioFrameCount(Double(f.length) * rate / f.processingFormat.sampleRate + 1024))!
    var done = false
    var err: NSError?
    conv.convert(to: out, error: &err) { _, s in
        if done { s.pointee = .endOfStream; return nil }
        done = true; s.pointee = .haveData; return input
    }
    if let err { throw err }
    return Array(UnsafeBufferPointer(start: out.floatChannelData![0], count: Int(out.frameLength)))
}

func makeManager() -> OfflineDiarizerManager {
    var config = OfflineDiarizerConfig()
    config.postProcessing.exclusiveSegments = true   // one speaker at a time: each transcript line gets one voice
    config.segmentation.batchSize = 8                // ~100 MB peak instead of ~400 MB
    return OfflineDiarizerManager(config: config)
}

if args.contains("--prepare") {
    try await makeManager().prepareModels()
    print("{\"ok\": true}")
    exit(0)
}
ModelHub.offlineMode = true  // audio and models never leave or reach this Mac from here on

var samples: [Float] = []
var origin = 0.0
var speech = 0.0
if let file = arg("--file") {
    samples = try readAny(URL(fileURLWithPath: file))
    speech = Double(samples.count) / rate
} else {
    guard let dir = arg("--dir"), let from = arg("--from").flatMap(Double.init), let to = arg("--to").flatMap(Double.init), to > from
    else { fail("usage: aa-diarize --dir D --from T1 --to T2 | --file F | --prepare") }
    let names = (try? FileManager.default.contentsOfDirectory(atPath: dir)) ?? []
    var chunks: [AudioChunk] = []
    for n in names {
        guard let start = AudioChunk.start(ofFileNamed: n),
              let f = try? AVAudioFile(forReading: URL(fileURLWithPath: dir).appendingPathComponent(n)) else { continue }
        chunks.append(AudioChunk(name: n, start: start, duration: Double(f.length) / f.processingFormat.sampleRate))
    }
    let pieces = layout(chunks, from: from, to: to)
    guard !pieces.isEmpty else { fail("no kept audio between \(from) and \(to)") }
    origin = from
    speech = covered(pieces)
    samples = [Float](repeating: 0, count: Int((pieces.last!.at + pieces.last!.length) * rate))
    for p in pieces {
        let s = try read(URL(fileURLWithPath: dir).appendingPathComponent(p.chunk), offset: p.from, length: p.length)
        let at = Int(p.at * rate)
        for (i, x) in s.enumerated() where at + i < samples.count { samples[at + i] = x }
    }
}

let manager = makeManager()
do { try await manager.prepareModels() } catch { fail("speaker models missing; run aa-diarize --prepare (\(error.localizedDescription))") }
let result = try await manager.process(audio: samples)

var seconds: [String: Double] = [:]
for s in result.segments { seconds[s.speakerId, default: 0] += Double(s.durationSeconds) }
let out: [String: Any] = [
    "audio_seconds": Double(samples.count) / rate,
    "speech_seconds": speech,
    "segments": result.segments.map { ["speaker": $0.speakerId, "start": origin + Double($0.startTimeSeconds),
                                       "end": origin + Double($0.endTimeSeconds)] },
    "speakers": Dictionary(uniqueKeysWithValues: (result.speakerDatabase ?? [:]).map { id, emb in
        (id, ["seconds": seconds[id] ?? 0, "embedding": normalized(emb)] as [String: Any]) }),
]
FileHandle.standardOutput.write(try JSONSerialization.data(withJSONObject: out))
print()
