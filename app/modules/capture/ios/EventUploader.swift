import Foundation

/// Durable outbox: segments are appended to a file and posted to the hub in batches.
/// Survives no-network periods (Tailscale off, airplane mode) and app restarts.
final class EventUploader: @unchecked Sendable {
    struct Pending: Codable {
        let source: String
        let external_id: String
        let thread_id: String
        let thread_name: String
        let speaker: String
        let text: String
        let ts: Double
    }

    private let lock = NSLock()
    private var queue: [Pending] = []
    private var inFlight = false
    private var singleMode = false  // after a 422, send one item per request until the bad one is found
    private var timer: DispatchSourceTimer?
    private let fileURL: URL
    private let session: URLSession
    // Config and counters are written from the JS thread and read on background queues: lock them.
    private var hubURL: String = ""
    private var token: String = ""
    private var device: String = "iphone"
    var onStatus: (@Sendable (_ queued: Int, _ sent: Int, _ lastError: String?) -> Void)?
    var onTick: (@Sendable () -> Void)?
    private var sentTotal = 0
    private var lastError: String?

    func setConfig(hubURL: String, token: String, device: String) {
        lock.withLock { self.hubURL = hubURL; self.token = token; self.device = device }
    }

    func config() -> (hubURL: String, token: String, device: String) {
        lock.withLock { (hubURL, token, device) }
    }

    func stats() -> (queued: Int, sent: Int, lastError: String?) {
        lock.withLock { (queue.count, sentTotal, lastError) }
    }

    init() {
        let dir = FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
        try? FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
        fileURL = dir.appendingPathComponent("autoagent-outbox.json")
        let cfg = URLSessionConfiguration.default
        cfg.timeoutIntervalForRequest = 20
        cfg.waitsForConnectivity = false
        session = URLSession(configuration: cfg)
        if let data = try? Data(contentsOf: fileURL), let q = try? JSONDecoder().decode([Pending].self, from: data) {
            queue = q
        }
    }

    var queuedCount: Int { lock.withLock { queue.count } }

    func enqueue(_ p: Pending) {
        lock.withLock {
            queue.append(p)
            if queue.count > 20000 { queue.removeFirst(queue.count - 20000) }  // cap disk use
            persistLocked()
        }
        flushSoon()
    }

    func startTimer() {
        guard timer == nil else { return }
        let t = DispatchSource.makeTimerSource(queue: .global(qos: .utility))
        t.schedule(deadline: .now() + 5, repeating: 15)
        t.setEventHandler { [weak self] in self?.flush(); self?.onTick?() }
        t.resume()
        timer = t
    }

    func stopTimer() { timer?.cancel(); timer = nil }

    /// Fire-and-forget device status report so the hub can tell when the phone stopped listening.
    func postStatus(_ status: [String: Any], completion: (@Sendable () -> Void)? = nil) {
        let (url0, tok, dev) = lock.withLock { (hubURL, token, device) }
        guard !url0.isEmpty, !tok.isEmpty,
              let url = URL(string: url0.trimmingCharacters(in: CharacterSet(charactersIn: "/")) + "/api/device_status"),
              let body = try? JSONSerialization.data(withJSONObject: ["device": dev, "status": status]) else { completion?(); return }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.setValue("Bearer \(tok)", forHTTPHeaderField: "Authorization")
        req.httpBody = body
        session.dataTask(with: req) { _, _, _ in completion?() }.resume()
    }

    func flushSoon() {
        DispatchQueue.global(qos: .utility).asyncAfter(deadline: .now() + 2) { [weak self] in self?.flush() }
    }

    func flush() {
        let (batch, url0, tok, dev): ([Pending], String, String, String) = lock.withLock {
            guard !inFlight, !queue.isEmpty, !self.hubURL.isEmpty, !self.token.isEmpty else { return ([], "", "", "") }
            inFlight = true
            let n = singleMode ? 1 : 200
            return (Array(queue.prefix(n)), self.hubURL, self.token, self.device)
        }
        guard !batch.isEmpty else { return }
        guard let url = URL(string: url0.trimmingCharacters(in: CharacterSet(charactersIn: "/")) + "/api/events") else {
            finish(sent: 0, error: "bad hub URL"); return
        }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.setValue("Bearer \(tok)", forHTTPHeaderField: "Authorization")
        struct Body: Encodable { let device: String; let events: [Pending] }
        req.httpBody = try? JSONEncoder().encode(Body(device: dev, events: batch))
        session.dataTask(with: req) { [weak self] _, resp, err in
            guard let self else { return }
            let code = (resp as? HTTPURLResponse)?.statusCode ?? -1
            if err == nil && code == 200 {
                self.lock.withLock {
                    if batch.count == 1 { self.singleMode = false }
                    let ids = Set(batch.map(\.external_id))
                    self.queue.removeAll { ids.contains($0.external_id) }
                    self.persistLocked()
                }
                self.finish(sent: batch.count, error: nil)
                if self.queuedCount > 0 { self.flushSoon() }
            } else if code == 422 && batch.count == 1 {
                // This single item is malformed for the hub; drop only it.
                self.lock.withLock {
                    self.queue.removeAll { $0.external_id == batch[0].external_id }
                    self.persistLocked()
                }
                self.finish(sent: 0, error: "hub rejected one item (422)")
                self.flushSoon()
            } else if code == 422 {
                // Find the bad item: retry one at a time so good items aren't lost with it.
                self.lock.withLock { self.singleMode = true }
                self.finish(sent: 0, error: "hub rejected batch (422); retrying items one by one")
                self.flushSoon()
            } else {
                self.finish(sent: 0, error: err?.localizedDescription ?? "HTTP \(code)")
            }
        }.resume()
    }

    private func finish(sent: Int, error: String?) {
        let (q, s): (Int, Int) = lock.withLock {
            inFlight = false
            sentTotal += sent
            lastError = error
            return (queue.count, sentTotal)
        }
        onStatus?(q, s, error)
    }

    private func persistLocked() {
        if let d = try? JSONEncoder().encode(queue) {
            try? d.write(to: fileURL, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
        }
    }
}
