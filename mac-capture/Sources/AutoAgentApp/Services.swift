import AppKit
import Foundation
import Observation

/// Runs the hub and the Mac recorder (aa-calls) while the app is open, and reports their state.
/// Nothing is installed as a login item: quitting the app stops everything it started.
@MainActor @Observable
final class Services {
    static let shared = Services()

    struct Config: Decodable { let repo: String; let path: String }

    enum HubState: Equatable { case starting, running, external, down(String) }

    private(set) var hub: HubState = .starting
    private(set) var listening = false
    private(set) var paused = UserDefaults.standard.bool(forKey: "paused")
    private(set) var openTasks: Int?
    private(set) var iphone = "not paired"
    private(set) var imessageOK = true
    private(set) var lastHeard = ""
    private(set) var problem: String?

    private var hubProc: Process?
    private var callsProc: Process?
    private var timer: Timer?
    private let home = FileManager.default.homeDirectoryForCurrentUser
    private var config: Config?

    let port = 8765
    var base: String { "http://127.0.0.1:\(port)" }
    var token: String {
        ((try? String(contentsOf: home.appendingPathComponent(".autoagent/token"), encoding: .utf8)) ?? "")
            .trimmingCharacters(in: .whitespacesAndNewlines)
    }
    /// The autoagent://pair link the hub wrote (needs the tailnet HTTPS address), or nil.
    var pairingLink: String? {
        let text = (try? String(contentsOf: home.appendingPathComponent(".autoagent/links.txt"), encoding: .utf8)) ?? ""
        return text.split(separator: "\n").first { $0.hasPrefix("phone pairing link:") }
            .map { $0.dropFirst("phone pairing link:".count).trimmingCharacters(in: .whitespaces) }
    }

    var dashboardURL: URL {
        let t = token.addingPercentEncoding(withAllowedCharacters: .alphanumerics) ?? ""
        return URL(string: "\(base)/#token=\(t)")!
    }

    func start() {
        let cfgURL = home.appendingPathComponent(".autoagent/app.json")
        guard let d = try? Data(contentsOf: cfgURL), let c = try? JSONDecoder().decode(Config.self, from: d) else {
            problem = "Missing ~/.autoagent/app.json (run scripts/build-mac-app.sh)"
            hub = .down("not configured")
            return
        }
        config = c
        Task {
            if await healthy() { hub = .external } else { launchHub() }
            if !paused { launchCalls() }
        }
        timer = Timer.scheduledTimer(withTimeInterval: 3, repeats: true) { _ in
            Task { @MainActor in await Services.shared.refresh() }
        }
    }

    // MARK: processes

    private func env() -> [String: String] {
        var e = ProcessInfo.processInfo.environment
        e["PATH"] = config?.path ?? "/usr/bin:/bin"
        e["PYTHONUNBUFFERED"] = "1"
        return e
    }

    private func logHandle(_ name: String) -> FileHandle? {
        let url = home.appendingPathComponent(".autoagent/\(name)")
        if !FileManager.default.fileExists(atPath: url.path) { FileManager.default.createFile(atPath: url.path, contents: nil) }
        let h = try? FileHandle(forWritingTo: url)
        _ = try? h?.seekToEnd()
        return h
    }

    private func launchHub() {
        guard let c = config else { return }
        let p = Process()
        p.executableURL = URL(fileURLWithPath: c.repo + "/hub/.venv/bin/autoagent")
        p.arguments = ["-v", "serve"]
        p.currentDirectoryURL = URL(fileURLWithPath: c.repo + "/hub")
        p.environment = env()
        p.standardOutput = logHandle("hub.log"); p.standardError = p.standardOutput
        p.terminationHandler = { proc in
            Task { @MainActor in
                let s = Services.shared
                guard s.hubProc === proc else { return }
                s.hubProc = nil
                s.hub = .down("hub exited (\(proc.terminationStatus)); see ~/.autoagent/hub.log")
            }
        }
        do { try p.run(); hubProc = p; hub = .starting } catch { hub = .down(error.localizedDescription) }
    }

    private func launchCalls() {
        guard callsProc == nil, let exe = Bundle.main.url(forAuxiliaryExecutable: "aa-calls") else { return }
        let p = Process()
        p.executableURL = exe
        p.environment = env()
        p.standardOutput = logHandle("aa-calls.log"); p.standardError = p.standardOutput
        p.terminationHandler = { proc in
            Task { @MainActor in
                let s = Services.shared
                guard s.callsProc === proc else { return }
                s.callsProc = nil
                s.listening = false
                if !s.paused {  // crashed: try again shortly
                    try? await Task.sleep(for: .seconds(5))
                    if !s.paused { s.launchCalls() }
                }
            }
        }
        do { try p.run(); callsProc = p; listening = true } catch { problem = "Recorder: \(error.localizedDescription)" }
    }

    func setPaused(_ on: Bool) {
        paused = on
        UserDefaults.standard.set(on, forKey: "paused")
        if on {
            let p = callsProc; callsProc = nil; listening = false
            p?.terminate()
        } else {
            launchCalls()
        }
    }

    /// Stop what this app started (an externally started hub is left alone).
    func stopAll() {
        timer?.invalidate()
        for p in [callsProc, hubProc].compactMap({ $0 }) where p.isRunning {
            p.terminate()
            let deadline = Date().addingTimeInterval(4)
            while p.isRunning && Date() < deadline { usleep(50_000) }
            if p.isRunning { kill(p.processIdentifier, SIGKILL) }
        }
        callsProc = nil; hubProc = nil
    }

    // MARK: status

    private func healthy() async -> Bool {
        guard let url = URL(string: "\(base)/api/health") else { return false }
        var req = URLRequest(url: url, timeoutInterval: 2)
        req.cachePolicy = .reloadIgnoringLocalCacheData
        return ((try? await URLSession.shared.data(for: req))?.1 as? HTTPURLResponse)?.statusCode == 200
    }

    func refresh() async {
        if hubProc != nil || hub == .external || hub == .starting {
            if await healthy() {
                if hub == .starting { hub = .running }
            } else if hubProc == nil && hub == .external {
                hub = .down("hub stopped")
            }
        }
        guard let url = URL(string: "\(base)/api/stats") else { return }
        var req = URLRequest(url: url, timeoutInterval: 3)
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        guard let (data, resp) = try? await URLSession.shared.data(for: req),
              (resp as? HTTPURLResponse)?.statusCode == 200,
              let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { return }
        openTasks = (obj["tasks"] as? [String: Any])?["open"] as? Int ?? 0
        if let devs = obj["devices"] as? [String: [String: Any]], let (_, st) = devs.first {
            let state = st["state"] as? String ?? "?"
            let ago = (st["seconds_ago"] as? Int) ?? 0
            iphone = ago > 600 && state == "listening" ? "silent \(ago / 60) min" : state
        }
        if let health = obj["health"] as? [String: Any], let im = health["imessage"] as? [String: Any] {
            imessageOK = im["ok"] as? Bool ?? true
        }
        lastHeard = lastLogLine()
    }

    private func lastLogLine() -> String {
        let url = home.appendingPathComponent(".autoagent/aa-calls.log")
        guard let h = try? FileHandle(forReadingFrom: url) else { return "" }
        defer { try? h.close() }
        let size = (try? h.seekToEnd()) ?? 0
        try? h.seek(toOffset: size > 400 ? size - 400 : 0)
        let tail = String(decoding: h.readDataToEndOfFile(), as: UTF8.self)
        return tail.split(separator: "\n").last.map(String.init) ?? ""
    }
}
