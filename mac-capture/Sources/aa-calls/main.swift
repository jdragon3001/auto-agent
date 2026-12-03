// aa-calls: record and transcribe calls on this Mac automatically.
//
// Watches which apps are using the microphone (Zoom, FaceTime, Meet, Slack, iPhone calls taken on
// the Mac...). When a call starts it captures both sides with ScreenCaptureKit: the system audio
// (the other people) and the microphone (you), transcribes each on-device, and posts the text to
// the autoagent hub as a call transcript. Audio is never stored or uploaded.
//
//   aa-calls                 watch for calls and record them
//   aa-calls --record 60     record for N seconds right now (testing)
//   aa-calls --mic-users     print which apps are using the microphone and exit
//
// Hub: AUTOAGENT_URL (default http://127.0.0.1:8765), token in ~/.autoagent/token.
// Needs Screen & System Audio Recording and Microphone permission (prompted on first use).

@preconcurrency import AVFoundation
import CallCore
import CoreAudio
import Foundation
@preconcurrency import ScreenCaptureKit
import TranscriptionKit

setvbuf(stdout, nil, _IOLBF, 0)
let args = CommandLine.arguments
let home = FileManager.default.homeDirectoryForCurrentUser
let hubURL = ProcessInfo.processInfo.environment["AUTOAGENT_URL"] ?? "http://127.0.0.1:8765"
let token = ((try? String(contentsOf: home.appendingPathComponent(".autoagent/token"), encoding: .utf8)) ?? "")
    .trimmingCharacters(in: .whitespacesAndNewlines)
let host = Host.current().localizedName ?? "mac"
let outbox = Outbox(file: home.appendingPathComponent(".autoagent/aa-calls-outbox.json"),
                    baseURL: hubURL, token: token, device: host)

func log(_ s: String) {
    let f = DateFormatter(); f.dateFormat = "HH:mm:ss"
    print("[\(f.string(from: Date()))] \(s)")
}

// MARK: - which apps are using the microphone (Core Audio process objects, macOS 14+)

func micUsers() -> [String] {
    var addr = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyProcessObjectList,
                                          mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
    var size: UInt32 = 0
    guard AudioObjectGetPropertyDataSize(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size) == noErr else { return [] }
    var ids = [AudioObjectID](repeating: 0, count: Int(size) / MemoryLayout<AudioObjectID>.size)
    guard AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size, &ids) == noErr else { return [] }
    let me = getpid()
    var out: [String] = []
    for id in ids {
        var running: UInt32 = 0
        var sz = UInt32(MemoryLayout<UInt32>.size)
        var a = AudioObjectPropertyAddress(mSelector: kAudioProcessPropertyIsRunningInput,
                                           mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
        guard AudioObjectGetPropertyData(id, &a, 0, nil, &sz, &running) == noErr, running == 1 else { continue }
        var pid: pid_t = 0
        sz = UInt32(MemoryLayout<pid_t>.size)
        a.mSelector = kAudioProcessPropertyPID
        AudioObjectGetPropertyData(id, &a, 0, nil, &sz, &pid)
        if pid == me { continue }
        var bundle: Unmanaged<CFString>?
        sz = UInt32(MemoryLayout<Unmanaged<CFString>?>.size)
        a.mSelector = kAudioProcessPropertyBundleID
        var name = ""
        if AudioObjectGetPropertyData(id, &a, 0, nil, &sz, &bundle) == noErr, let b = bundle?.takeRetainedValue() {
            name = b as String
        }
        if name.isEmpty { name = ProcessInfo.processInfo.processName == "" ? "pid\(pid)" : (processName(pid) ?? "pid\(pid)") }
        out.append(name)
    }
    return out
}

func processName(_ pid: pid_t) -> String? {
    var buf = [CChar](repeating: 0, count: 1024)
    return proc_name(pid, &buf, UInt32(buf.count)) > 0 ? String(cString: buf) : nil
}

// MARK: - capture both sides of a call

func pcmBuffer(_ sb: CMSampleBuffer) -> AVAudioPCMBuffer? {
    guard let fd = sb.formatDescription, var asbd = fd.audioStreamBasicDescription,
          let fmt = AVAudioFormat(streamDescription: &asbd) else { return nil }
    let frames = AVAudioFrameCount(sb.numSamples)
    guard frames > 0, let buf = AVAudioPCMBuffer(pcmFormat: fmt, frameCapacity: frames) else { return nil }
    buf.frameLength = frames
    let st = CMSampleBufferCopyPCMDataIntoAudioBufferList(sb, at: 0, frameCount: Int32(frames), into: buf.mutableAudioBufferList)
    return st == noErr ? buf : nil
}

final class CallRecorder: NSObject, SCStreamOutput, SCStreamDelegate, @unchecked Sendable {
    let threadID: String
    let threadName: String
    private var stream: SCStream?
    private let others: LiveTranscriber
    private let me: LiveTranscriber
    private let queue = DispatchQueue(label: "aa-calls.audio")
    private(set) var segments = 0
    private let lock = NSLock()

    init(app: String, startedAt: Date) {
        let f = DateFormatter(); f.dateFormat = "MMM d h:mm a"
        let tid = "call_transcript:\(host)-\(Int(startedAt.timeIntervalSince1970))"
        let tname = "Call (\(app)) \(f.string(from: startedAt))"
        threadID = tid
        threadName = tname
        let echo = EchoFilter()
        let enqueue: @Sendable (String, TranscriptSegment) -> Void = { speaker, seg in
            outbox.add(.init(source: "call_transcript",
                             external_id: "\(tid)-\(speaker)-\(Int(seg.startedAt.timeIntervalSince1970 * 1000))",
                             thread_id: tid, thread_name: tname, speaker: speaker,
                             text: seg.text, ts: seg.startedAt.timeIntervalSince1970))
            log("\(speaker): \(seg.text)")
        }
        others = LiveTranscriber(onSegment: { seg in
            echo.heardFromOthers(seg.text, at: seg.endedAt)
            enqueue("others", seg)
        }, onError: { log("others transcriber: \($0)") })
        me = LiveTranscriber(onSegment: { seg in
            // The two transcribers race: wait so the other side's copy of an echo has arrived first.
            DispatchQueue.global().asyncAfter(deadline: .now() + 4) {
                if echo.isEcho(seg.text, at: seg.endedAt) { log("(dropped echo) \(seg.text)"); return }
                enqueue("me", seg)
            }
        }, onError: { log("me transcriber: \($0)") })
        super.init()
    }

    func start() async throws {
        try await others.start()
        try await me.start()
        let content = try await SCShareableContent.excludingDesktopWindows(false, onScreenWindowsOnly: true)
        guard let display = content.displays.first else { throw TranscriberError.noAudioFormat }
        let filter = SCContentFilter(display: display, excludingApplications: [], exceptingWindows: [])
        let cfg = SCStreamConfiguration()
        cfg.capturesAudio = true                 // what you hear: the other side
        cfg.captureMicrophone = true             // what you say
        cfg.excludesCurrentProcessAudio = true
        cfg.sampleRate = 48000
        cfg.channelCount = 1
        cfg.width = 2; cfg.height = 2            // video is required by the API but unused
        cfg.minimumFrameInterval = CMTime(value: 1, timescale: 1)
        let s = SCStream(filter: filter, configuration: cfg, delegate: self)
        try s.addStreamOutput(self, type: .audio, sampleHandlerQueue: queue)
        try s.addStreamOutput(self, type: .microphone, sampleHandlerQueue: queue)
        try await s.startCapture()
        stream = s
    }

    func stop() async {
        try? await stream?.stopCapture()
        stream = nil
        await others.stop()
        await me.stop()
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer sb: CMSampleBuffer, of type: SCStreamOutputType) {
        guard sb.isValid, let buf = pcmBuffer(sb) else { return }
        switch type {
        case .audio: others.append(buf)
        case .microphone: me.append(buf)
        default: break
        }
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        log("capture stopped: \(error.localizedDescription)")
    }
}

// MARK: - main

let flushTimer = DispatchSource.makeTimerSource(queue: .global())
flushTimer.schedule(deadline: .now() + 5, repeating: 10)
flushTimer.setEventHandler { outbox.flush() }
flushTimer.resume()

if args.contains("--mic-users") {
    print(micUsers())
    exit(0)
}

if let i = args.firstIndex(of: "--record"), i + 1 < args.count, let secs = Double(args[i + 1]) {
    let rec = CallRecorder(app: "manual test", startedAt: Date())
    do { try await rec.start() } catch { log("could not start capture: \(error)"); exit(1) }
    log("recording both sides for \(Int(secs))s -> \(rec.threadName)")
    try await Task.sleep(for: .seconds(secs))
    await rec.stop()
    try await Task.sleep(for: .seconds(5))  // held "me" phrases (echo check) land in the outbox
    await withCheckedContinuation { c in outbox.flush { _ in c.resume() } }
    log("done; \(outbox.sent) sent, \(outbox.count) queued\(outbox.lastError.map { " (" + $0 + ")" } ?? "")")
    exit(0)
}

log("watching for calls (apps using the microphone); hub \(hubURL)")
var detector = CallDetector()
var current: CallRecorder?
while true {
    let users = micUsers()
    if let ev = detector.sample(users, at: Date()) {
        switch ev {
        case .started(let apps):
            let rec = CallRecorder(app: callAppName(apps), startedAt: Date())
            do {
                try await rec.start()
                current = rec
                log("call started (\(callAppName(apps))): recording")
            } catch {
                log("call started but capture failed: \(error.localizedDescription)")
            }
        case .ended:
            if let rec = current {
                await rec.stop()
                current = nil
                outbox.flush()
                log("call ended")
            }
        }
    }
    try await Task.sleep(for: .seconds(1))
}
