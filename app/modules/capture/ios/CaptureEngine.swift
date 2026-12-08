import AVFoundation
import CallKit
import Foundation
import Speech
import UIKit
import UserNotifications

/// Owns the microphone, the on-device transcriber and the outbox.
/// Keeps running in the background via the `audio` background mode.
///
/// Every start/stop/restart runs through one serial queue (`enqueue`), so a Stop can never be
/// overtaken by a restart that is still starting, and two restarts can't build two pipelines.
final class CaptureEngine: @unchecked Sendable {
    static let shared = CaptureEngine()

    enum State: String { case idle, starting, listening, interrupted, error }

    private let lock = NSLock()
    private var engine: AVAudioEngine?
    private var transcriber: LiveTranscriber?
    private var _state: State = .idle
    private var _lastError: String?
    private var wantListening = false
    private var segmentCount = 0
    private var restartTimes: [Date] = []
    private var opChain: Task<Void, Never>?
    private var lastHeartbeat = Date.distantPast
    private var inBackground = false  // tracked from lifecycle notifications; never query UIKit off-main
    /// Phone/FaceTime/WhatsApp calls (CallKit). The hub tells the Mac to record while one is active.
    private let callObserver = CXCallObserver()
    private let callDelegate = CallDelegate()
    private var callStarted: Double?
    let uploader = EventUploader()
    /// The microphone's audio, sent to the hub so conversations heard here can be told apart by voice.
    let keptAudio = KeptAudio()

    var onSegment: (@Sendable (String, Double) -> Void)?
    var onStatus: (@Sendable ([String: Any]) -> Void)?

    private init() {
        let nc = NotificationCenter.default
        nc.addObserver(self, selector: #selector(handleInterruption(_:)), name: AVAudioSession.interruptionNotification, object: nil)
        nc.addObserver(self, selector: #selector(handleRouteChange(_:)), name: AVAudioSession.routeChangeNotification, object: nil)
        nc.addObserver(self, selector: #selector(handleMediaReset(_:)), name: AVAudioSession.mediaServicesWereResetNotification, object: nil)
        nc.addObserver(self, selector: #selector(handleForeground), name: UIApplication.willEnterForegroundNotification, object: nil)
        nc.addObserver(self, selector: #selector(handleBackground), name: UIApplication.didEnterBackgroundNotification, object: nil)
        uploader.onStatus = { [weak self] _, _, _ in self?.emitStatus() }
        uploader.onTick = { [weak self] in
            guard let self else { return }
            self.heartbeat(force: false)
            let cfg = self.uploader.config()
            self.keptAudio.upload(hubURL: cfg.hubURL, token: cfg.token)
        }
        callDelegate.onChange = { [weak self] in self?.updateCallState() }
        callObserver.setDelegate(callDelegate, queue: nil)
        loadConfig()
    }

    private var state: State { lock.withLock { _state } }

    // MARK: serial operations

    /// Runs `op` after every previously enqueued operation has finished.
    @discardableResult
    private func enqueue(_ op: @escaping @Sendable () async -> Void) -> Task<Void, Never> {
        lock.withLock {
            let prev = opChain
            let t = Task {
                await prev?.value
                await op()
            }
            opChain = t
            return t
        }
    }

    // MARK: config

    func configure(hubURL: String, token: String?, device: String) {
        UserDefaults.standard.set(hubURL, forKey: "aa.hubURL")
        UserDefaults.standard.set(device, forKey: "aa.device")
        if let token, !token.isEmpty { Keychain.set(token, for: "token") }
        loadConfig()
        uploader.flushSoon()
    }

    private func loadConfig() {
        uploader.setConfig(hubURL: UserDefaults.standard.string(forKey: "aa.hubURL") ?? "",
                           token: Keychain.get("token") ?? "",
                           device: UserDefaults.standard.string(forKey: "aa.device") ?? UIDevice.current.name)
    }

    // MARK: permissions

    func requestPermissions() async -> [String: Bool] {
        let mic = await AVAudioApplication.requestRecordPermission()
        let speech: Bool = await withCheckedContinuation { c in
            SFSpeechRecognizer.requestAuthorization { c.resume(returning: $0 == .authorized) }
        }
        let notif = (try? await UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound])) ?? false
        return ["microphone": mic, "speech": speech, "notifications": notif]
    }

    // MARK: start / stop

    func start() async throws {
        lock.withLock { wantListening = true; restartTimes.removeAll() }
        var failure: Error?
        await enqueue { [self] in
            do { try await startPipeline() } catch { failure = error }
        }.value
        if let failure {
            lock.withLock { wantListening = false }
            setState(.error, error: failure.localizedDescription)
            throw failure
        }
        uploader.startTimer()
    }

    func stop() async {
        lock.withLock { wantListening = false }
        cancelResumeReminder()
        await enqueue { [self] in
            await stopPipeline()
            try? AVAudioSession.sharedInstance().setActive(false, options: .notifyOthersOnDeactivation)
            setState(.idle, error: nil)
        }.value
        uploader.flush()
    }

    /// Builds session + transcriber + engine. On any failure, tears down whatever was built.
    private func startPipeline() async throws {
        await stopPipeline()
        setState(.starting, error: nil)
        let session = AVAudioSession.sharedInstance()
        // playAndRecord + mixWithOthers: music/podcasts keep playing while we listen.
        try session.setCategory(.playAndRecord, mode: .default, options: [.mixWithOthers, .defaultToSpeaker])
        try? session.setPrefersNoInterruptionsFromSystemAlerts(true)  // incoming-call banners etc. don't stop us
        try session.setActive(true)

        let t = LiveTranscriber(
            onSegment: { [weak self] seg in self?.handleSegment(seg) },
            onError: { [weak self] msg in self?.setState(.error, error: msg) },
            onEnded: { [weak self] in self?.restartIfWanted(reason: "transcriber stopped") })
        do {
            try await t.start()
            let engine = AVAudioEngine()
            let input = engine.inputNode
            let fmt = input.outputFormat(forBus: 0)
            guard fmt.sampleRate > 0, fmt.channelCount > 0 else { throw TranscriberError.noAudioFormat }
            let kept = keptAudio
            input.installTap(onBus: 0, bufferSize: 4096, format: fmt) { buf, when in
                t.append(buf)
                kept.append(buf, capturedAt: captureDate(when))
            }
            engine.prepare()
            try engine.start()
            lock.withLock {
                self.engine = engine
                self.transcriber = t
            }
        } catch {
            await t.stop()
            throw error
        }
        cancelResumeReminder()
        setState(.listening, error: nil)
    }

    private func stopPipeline() async {
        let (e, t): (AVAudioEngine?, LiveTranscriber?) = lock.withLock {
            let pair = (engine, transcriber)
            engine = nil
            transcriber = nil
            return pair
        }
        e?.inputNode.removeTap(onBus: 0)
        e?.stop()
        keptAudio.close()
        await t?.stop()  // flushes the last phrase
    }

    /// Restart after an interruption/route change/crash. Serialized with start/stop, re-checks
    /// `wantListening` when it actually runs, and backs off if restarts keep failing.
    private func restartIfWanted(reason: String) {
        enqueue { [self] in
            guard lock.withLock({ wantListening }) else { return }
            let recent = lock.withLock { () -> Int in
                restartTimes = restartTimes.filter { Date().timeIntervalSince($0) < 120 } + [Date()]
                return restartTimes.count
            }
            if recent > 5 {
                await stopPipeline()
                setState(.error, error: "\(reason): stopped after repeated failures. Tap Start to retry.")
                notifyResumeNeeded()
                return
            }
            do {
                try await startPipeline()
            } catch {
                setState(.interrupted, error: "\(reason): could not resume (\(error.localizedDescription))")
                notifyResumeNeeded()
            }
        }
    }

    // MARK: segments

    private func handleSegment(_ seg: TranscriptSegment) {
        let n = lock.withLock { () -> Int in segmentCount += 1; return segmentCount }
        let ts = seg.startedAt.timeIntervalSince1970
        let device = uploader.config().device
        let id = "\(device)-\(Int(ts * 1000))-\(n)-\(UUID().uuidString.prefix(8))"
        uploader.enqueue(.init(source: "phone_mic", external_id: id, thread_id: "phone:\(Self.dayString(seg.startedAt))",
                               thread_name: "iPhone microphone", speaker: "mic", text: seg.text, ts: ts))
        onSegment?(seg.text, ts)
        emitStatus()
    }

    /// For text the user brings in by hand (pasted call transcript, typed note).
    /// The hub splits long text into chunks, so a whole call transcript is one event here.
    func submitText(_ text: String, source: String, threadName: String) {
        let ts = Date().timeIntervalSince1970
        let id = "\(uploader.config().device)-\(source)-\(UUID().uuidString)"
        uploader.enqueue(.init(source: source, external_id: id, thread_id: "\(source):\(id)",
                               thread_name: threadName, speaker: source == "call_transcript" ? "call" : "me",
                               text: text, ts: ts))
    }

    // MARK: audio session events

    @objc private func handleInterruption(_ note: Notification) {
        guard let info = note.userInfo, let raw = info[AVAudioSessionInterruptionTypeKey] as? UInt,
              let type = AVAudioSession.InterruptionType(rawValue: raw) else { return }
        switch type {
        case .began:
            updateCallState()
            if lock.withLock({ wantListening }) {
                setState(.interrupted, error: "paused (call, dictation or other audio)")
                // iOS may suspend us without ever sending `.ended`, so schedule the reminder now,
                // while we're still running. A successful resume cancels it.
                scheduleResumeReminder(after: 90)
            }
        case .ended:
            // A call ended. Try to resume; iOS allows this for audio-background apps that were
            // recording before the interruption, but it can still refuse (then we notify).
            restartIfWanted(reason: "interruption ended")
        @unknown default: break
        }
    }

    @objc private func handleRouteChange(_ note: Notification) {
        guard let raw = note.userInfo?[AVAudioSessionRouteChangeReasonKey] as? UInt,
              let reason = AVAudioSession.RouteChangeReason(rawValue: raw) else { return }
        // Headphones plugged/unplugged change the input format; rebuild the tap.
        if (reason == .newDeviceAvailable || reason == .oldDeviceUnavailable) && state == .listening {
            restartIfWanted(reason: "route change")
        }
    }

    @objc private func handleMediaReset(_ note: Notification) { restartIfWanted(reason: "media services reset") }

    @objc private func handleBackground() {
        lock.withLock { inBackground = true }
        heartbeat(force: true)
    }

    @objc private func handleForeground() {
        lock.withLock { inBackground = false }
        if state == .interrupted || state == .error { restartIfWanted(reason: "foreground") }
        uploader.flushSoon()
    }

    private func notifyResumeNeeded() { scheduleResumeReminder(after: nil) }

    private func scheduleResumeReminder(after seconds: TimeInterval?) {
        let c = UNMutableNotificationContent()
        c.title = "autoagent stopped listening"
        c.body = "A call, dictation or other audio paused it. Tap to resume."
        c.sound = .default
        let trigger = seconds.map { UNTimeIntervalNotificationTrigger(timeInterval: $0, repeats: false) }
        UNUserNotificationCenter.current().add(UNNotificationRequest(identifier: "aa.resume", content: c, trigger: trigger))
    }

    private func cancelResumeReminder() {
        UNUserNotificationCenter.current().removePendingNotificationRequests(withIdentifiers: ["aa.resume"])
        UNUserNotificationCenter.current().removeDeliveredNotifications(withIdentifiers: ["aa.resume"])
    }

    // MARK: calls

    /// Report a call starting or ending to the hub right away. iOS is about to suspend us (the call
    /// took the audio session), so ask for background time until the request has gone out.
    private func updateCallState() {
        let active = callObserver.calls.contains { !$0.hasEnded }
        let changed = lock.withLock { () -> Bool in
            guard active != (callStarted != nil) else { return false }
            callStarted = active ? Date().timeIntervalSince1970 : nil
            return true
        }
        guard changed else { return }
        let task = BackgroundTask()
        DispatchQueue.main.async {
            task.begin()
            self.heartbeat(force: true, completion: { task.end() })
        }
    }

    // MARK: status

    private func setState(_ s: State, error: String?) {
        let changed = lock.withLock { () -> Bool in
            let c = _state != s || _lastError != error
            _state = s; _lastError = error
            return c
        }
        emitStatus()
        if changed { heartbeat(force: true) }
    }

    /// Report status to the hub at most once a minute, or immediately on a state change.
    func heartbeat(force: Bool, completion: (@Sendable () -> Void)? = nil) {
        let due = lock.withLock { () -> Bool in
            guard force || Date().timeIntervalSince(lastHeartbeat) >= 60 else { return false }
            lastHeartbeat = Date()
            return true
        }
        guard due else { completion?(); return }
        var st = status()
        st.removeValue(forKey: "hubURL")
        st["app_state"] = lock.withLock { inBackground } ? "background" : "foreground"
        uploader.postStatus(st.mapValues { $0 is NSNull ? "" : $0 }, completion: completion)
    }

    func status() -> [String: Any] {
        let cfg = uploader.config()
        let up = uploader.stats()
        return lock.withLock {
            [
                "state": _state.rawValue,
                "error": _lastError as Any,
                "segments": segmentCount,
                "queued": up.queued,
                "sent": up.sent,
                "uploadError": up.lastError as Any,
                "hubURL": cfg.hubURL,
                "hasToken": !cfg.token.isEmpty,
                "wantListening": wantListening,
                "droppedAudio": transcriber?.droppedBuffers ?? 0,
                "audioSent": keptAudio.sent,
                "audioError": keptAudio.lastError as Any,
                "on_call": callStarted != nil,
                "call_started": callStarted ?? 0,
            ]
        }
    }

    private func emitStatus() { onStatus?(status()) }

    static func dayString(_ date: Date = Date()) -> String {
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM-dd"
        return f.string(from: date)
    }
}

private final class CallDelegate: NSObject, CXCallObserverDelegate, @unchecked Sendable {
    var onChange: (() -> Void)?
    func callObserver(_ callObserver: CXCallObserver, callChanged call: CXCall) { onChange?() }
}

/// One UIKit background task; `end` is idempotent and may be called from any thread.
private final class BackgroundTask: @unchecked Sendable {
    private var id = UIBackgroundTaskIdentifier.invalid
    func begin() { id = UIApplication.shared.beginBackgroundTask(withName: "aa.call-state") { [weak self] in self?.endNow() } }
    func end() { DispatchQueue.main.async { self.endNow() } }
    private func endNow() {
        if id != .invalid { UIApplication.shared.endBackgroundTask(id); id = .invalid }
    }
}
