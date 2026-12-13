// aa-calls: record and transcribe calls on this Mac automatically.
//
// Watches which apps are using the microphone (Zoom, FaceTime, Meet, Slack, iPhone calls taken on
// the Mac...). When a call starts it captures both sides with ScreenCaptureKit: the system audio
// (the other people) and the microphone (you), transcribes each on-device, and posts the text to
// the autoagent hub as a call transcript. Each side's audio is kept on this Mac until the hub has told
// the voices apart, then deleted; it is never uploaded.
//
// It also keeps the Mac's built-in microphone transcribing all the time ("room" audio, merged on the
// hub with the iPhone's microphone so overlapping speech is classified once). When the paired iPhone
// reports a call to the hub, what the Mac mic hears is filed as that phone call instead.
//
//   aa-calls                 watch for calls and record them; room mic always on
//   aa-calls --no-room       only use the mic for calls (Mac calls, or iPhone calls via the hub)
//   aa-calls --record 60     record for N seconds right now (testing)
//   aa-calls --mic-users     print which apps are using the microphone and exit
//
// Hub: AUTOAGENT_URL (default http://127.0.0.1:8765), token in ~/.autoagent/token.
// Needs Screen & System Audio Recording and Microphone permission (prompted on first use).

import AppKit
@preconcurrency import AVFoundation
import CallCore
import CoreAudio
import Foundation
@preconcurrency import ScreenCaptureKit
import TranscriptionKit

setvbuf(stdout, nil, _IOLBF, 0)
// Runs from inside AutoAgent.app, so macOS would give it a second AutoAgent icon in the Dock.
NSApplication.shared.setActivationPolicy(.accessory)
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

/// The app in front (owner of the frontmost normal window). Owner names need no screen-recording permission.
func frontmostApp() -> String? {
    guard let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID)
            as? [[String: Any]] else { return nil }
    return list.first { ($0[kCGWindowLayer as String] as? Int) == 0 }?[kCGWindowOwnerName as String] as? String
}

/// Which command-line AI agents (claude, codex...) are running right now.
func runningCLIAgents() -> [String] {
    var pids = [pid_t](repeating: 0, count: 8192)
    let n = proc_listallpids(&pids, Int32(pids.count * MemoryLayout<pid_t>.size))
    guard n > 0 else { return [] }
    return Array(Set(pids.prefix(Int(n)).compactMap(cliAgentName)))
}

/// "claude", "codex"... for a command-line agent process, judged by its executable path. Claude Code's
/// binary is named after its version (~/.local/share/claude/versions/2.1.x); tools bundled inside an
/// app (ChatGPT ships a codex helper) are not someone's terminal session.
func cliAgentName(_ pid: pid_t) -> String? {
    var buf = [CChar](repeating: 0, count: 4096)
    guard proc_pidpath(pid, &buf, UInt32(buf.count)) > 0 else { return nil }
    let path = String(cString: buf)
    if path.contains(".app/") { return nil }
    if path.contains("/claude/versions/") { return "claude" }
    let name = (path as NSString).lastPathComponent
    return cliAgents[name] != nil ? name : nil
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

/// When a captured buffer's first sample was recorded, on the wall clock.
func captureDate(_ sb: CMSampleBuffer) -> Date {
    let ago = CMTimeSubtract(CMClockGetTime(CMClockGetHostTimeClock()), sb.presentationTimeStamp).seconds
    // not on the host clock: it arrived just now, so it began its own length ago
    guard ago.isFinite, (0...30).contains(ago) else { return Date(timeIntervalSinceNow: -sb.duration.seconds) }
    return Date(timeIntervalSinceNow: -ago)
}

/// Each side of a call, kept briefly so the hub can tell its speakers apart (see RollingAudio).
let callAudio = (me: RollingAudio(dir: home.appendingPathComponent(".autoagent/audio/call_me")),
                 others: RollingAudio(dir: home.appendingPathComponent(".autoagent/audio/call_others")))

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
                             text: seg.text, ts: seg.startedAt.timeIntervalSince1970,
                             meta: ["end": String(format: "%.3f", seg.endedAt.timeIntervalSince1970),
                                    "audio": "call_\(speaker)"]))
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
        callAudio.me.close()
        callAudio.others.close()
        await others.stop()
        await me.stop()
    }

    func stream(_ stream: SCStream, didOutputSampleBuffer sb: CMSampleBuffer, of type: SCStreamOutputType) {
        guard sb.isValid, let buf = pcmBuffer(sb) else { return }
        let at = captureDate(sb)
        switch type {
        case .audio: others.append(buf, capturedAt: at); callAudio.others.append(buf, capturedAt: at)
        case .microphone: me.append(buf, capturedAt: at); callAudio.me.append(buf, capturedAt: at)
        default: break
        }
    }

    func stream(_ stream: SCStream, didStopWithError error: Error) {
        log("capture stopped: \(error.localizedDescription)")
    }
}


// MARK: - the Mac's own microphone: room audio, or an iPhone call it overhears

/// The built-in mic, so an always-on listener never grabs AirPods (which would drop them into
/// low-quality headset mode for as long as we listen).
func builtInMic() -> AudioDeviceID? {
    var addr = AudioObjectPropertyAddress(mSelector: kAudioHardwarePropertyDevices,
                                          mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
    var size: UInt32 = 0
    guard AudioObjectGetPropertyDataSize(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size) == noErr else { return nil }
    var ids = [AudioDeviceID](repeating: 0, count: Int(size) / MemoryLayout<AudioDeviceID>.size)
    guard AudioObjectGetPropertyData(AudioObjectID(kAudioObjectSystemObject), &addr, 0, nil, &size, &ids) == noErr else { return nil }
    for id in ids {
        var transport: UInt32 = 0
        var sz = UInt32(MemoryLayout<UInt32>.size)
        var a = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyTransportType,
                                           mScope: kAudioObjectPropertyScopeGlobal, mElement: kAudioObjectPropertyElementMain)
        guard AudioObjectGetPropertyData(id, &a, 0, nil, &sz, &transport) == noErr,
              transport == kAudioDeviceTransportTypeBuiltIn else { continue }
        a = AudioObjectPropertyAddress(mSelector: kAudioDevicePropertyStreams,
                                       mScope: kAudioDevicePropertyScopeInput, mElement: kAudioObjectPropertyElementMain)
        var ssz: UInt32 = 0
        if AudioObjectGetPropertyDataSize(id, &a, 0, nil, &ssz) == noErr, ssz > 0 { return id }
    }
    return nil
}

/// The Mac mic's recent audio, kept briefly so the hub can tell speakers apart (see RollingAudio).
let roomAudio = RollingAudio(dir: FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".autoagent/audio/mac"))

extension MicRoute {
    /// Audio worth keeping for speaker separation: the room, or an iPhone call the Mac overhears.
    var keepsAudio: Bool {
        switch self {
        case .room, .phoneCall: return true
        case .muted, .off: return false
        }
    }
}

final class RoomMic: @unchecked Sendable {
    private let lock = NSLock()
    private var voice = AgentVoiceLog()
    private var _route: MicRoute = .off
    private var engine: AVAudioEngine?
    private var transcriber: LiveTranscriber?
    private var dead = false
    private var lastStart = Date.distantPast

    var route: MicRoute {
        get { lock.withLock { _route } }
        set { lock.withLock { _route = newValue } }
    }

    /// Running and healthy (engine still pulling audio, analyzer still producing).
    var healthy: Bool { lock.withLock { engine?.isRunning == true && !dead } }

    func start() async throws {
        lock.withLock { lastStart = Date(); dead = false }
        let t = LiveTranscriber(onSegment: { [weak self] seg in self?.deliver(seg) },
                                onError: { log("room mic: \($0)") },
                                onEnded: { [weak self] in self?.lock.withLock { self?.dead = true } })
        try await t.start()
        let e = AVAudioEngine()
        let input = e.inputNode
        if var dev = builtInMic(), let unit = input.audioUnit {
            AudioUnitSetProperty(unit, kAudioOutputUnitProperty_CurrentDevice, kAudioUnitScope_Global, 0,
                                 &dev, UInt32(MemoryLayout<AudioDeviceID>.size))
        }
        let fmt = input.outputFormat(forBus: 0)
        guard fmt.sampleRate > 0 else { await t.stop(); throw TranscriberError.noAudioFormat }
        input.installTap(onBus: 0, bufferSize: 4096, format: fmt) { [weak self] buf, when in
            let at = captureDate(when)
            t.append(buf, capturedAt: at)
            if let self, self.route.keepsAudio { roomAudio.append(buf, capturedAt: at) }
        }
        do { try e.start() } catch { input.removeTap(onBus: 0); await t.stop(); throw error }
        lock.withLock { engine = e; transcriber = t }
    }

    func stop() async {
        let (e, t) = lock.withLock { () -> (AVAudioEngine?, LiveTranscriber?) in
            defer { engine = nil; transcriber = nil }
            return (engine, transcriber)
        }
        e?.inputNode.removeTap(onBus: 0)
        e?.stop()
        roomAudio.close()
        await t?.stop()
    }

    /// The dictation tool or AI voice app using the mic right now, if any (sampled every second).
    /// Where the words are aimed is looked up once, when the dictation starts.
    func sampleAgentVoice(_ tool: String?) {
        let starting = tool != nil && !lock.withLock { voice.isOpen }
        let target = starting ? agentTarget(tool: tool!, front: frontmostApp(), running: runningCLIAgents()) : nil
        lock.withLock { voice.sample(target: tool == nil ? nil : (target ?? "via \(tool!)"), at: Date()) }
    }

    /// Restart at most every 10 s (device changes, sleep/wake and analyzer crashes stop the engine).
    var mayRestart: Bool { lock.withLock { Date().timeIntervalSince(lastStart) > 10 } }

    private func deliver(_ seg: TranscriptSegment) {
        let ms = Int(seg.startedAt.timeIntervalSince1970 * 1000)
        // Said while dictating to an AI (Vowen, Claude, ChatGPT...): keep as context, the hub makes no tasks from it.
        let target = lock.withLock { voice.target(start: seg.startedAt, end: seg.endedAt) }
        var meta = ["end": String(format: "%.3f", seg.endedAt.timeIntervalSince1970)]
        if let target { meta["to_agent"] = "true"; meta["agent"] = target }
        let tag = target.map { " [to \($0)]" } ?? ""
        switch route {
        case .room:
            let day = { let f = DateFormatter(); f.dateFormat = "yyyy-MM-dd"; return f.string(from: seg.startedAt) }()
            outbox.add(.init(source: "mac_mic", external_id: "\(host)-room-\(ms)", thread_id: "mac:\(day)",
                             thread_name: "Mac microphone", speaker: "mic", text: seg.text,
                             ts: seg.startedAt.timeIntervalSince1970, meta: meta))
            log("room\(tag): \(seg.text)")
        case .phoneCall(let since):
            let f = DateFormatter(); f.dateFormat = "MMM d h:mm a"
            let tid = "call_transcript:\(host)-iphone-\(Int(since))"
            outbox.add(.init(source: "call_transcript", external_id: "\(tid)-mic-\(ms)", thread_id: tid,
                             thread_name: "Phone call on iPhone \(f.string(from: Date(timeIntervalSince1970: since))) (Mac mic)",
                             speaker: "mic", text: seg.text, ts: seg.startedAt.timeIntervalSince1970, meta: meta))
            log("iPhone call (Mac mic)\(tag): \(seg.text)")
        case .muted, .off:
            return
        }
        outbox.flush()  // reach the hub fast so the iPhone's copy of the same words is deduped, not classified
    }
}

/// Is the paired iPhone on a call? .some(since) / .some(nil); nil if the hub couldn't be asked.
func phoneCallSignal() async -> Double?? {
    guard !token.isEmpty, let url = URL(string: hubURL + "/api/signals") else { return nil }
    var req = URLRequest(url: url, timeoutInterval: 3)
    req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
    guard let (data, resp) = try? await URLSession.shared.data(for: req),
          (resp as? HTTPURLResponse)?.statusCode == 200 else { return nil }
    return parsePhoneCallSignal(data)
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

let roomEnabled = !args.contains("--no-room")
log("watching for calls (apps using the microphone); room mic \(roomEnabled ? "on" : "off"); hub \(hubURL)")
var detector = CallDetector()
var current: CallRecorder?
let roomMic = RoomMic()
var micRunning = false
var phoneCallSince: Double? = nil
var tick = 0
while true {
    let all = micUsers()
    let users = all.filter { !isAgentVoice($0) }  // dictation / AI voice is never a call
    roomMic.sampleAgentVoice(all.lazy.compactMap(agentVoiceTool).first)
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
    if tick % 3 == 0, let sig = await phoneCallSignal(), sig != phoneCallSince {
        log(sig != nil ? "iPhone is on a call: recording it with the Mac mic" : "iPhone call ended")
        phoneCallSince = sig
    }
    let route = micRoute(macCall: current != nil, phoneCallSince: phoneCallSince, roomEnabled: roomEnabled)
    roomMic.route = route
    if route == .off {
        if micRunning { await roomMic.stop(); micRunning = false }
    } else if (!micRunning || !roomMic.healthy) && roomMic.mayRestart {
        if micRunning { log("room mic stopped; restarting"); await roomMic.stop() }
        do { try await roomMic.start(); micRunning = true } catch {
            micRunning = false
            log("room mic failed to start: \(error)")
        }
    }
    if tick % 300 == 0 { for a in [roomAudio, callAudio.me, callAudio.others] { a.prune() } }
    tick += 1
    try await Task.sleep(for: .seconds(1))
}
