import Foundation

/// Durable upload queue for Mac helpers: events are appended to a JSON file and posted to the
/// hub in batches, so nothing is lost while the hub is down or the network is off.
public final class Outbox: @unchecked Sendable {
    public struct Item: Codable, Equatable, Sendable {
        public let source: String, external_id: String, thread_id: String, thread_name: String
        public let speaker: String, text: String, ts: Double
        public let meta: [String: String]?
        public init(source: String, external_id: String, thread_id: String, thread_name: String,
                    speaker: String, text: String, ts: Double, meta: [String: String]? = nil) {
            self.source = source; self.external_id = external_id; self.thread_id = thread_id
            self.thread_name = thread_name; self.speaker = speaker; self.text = text; self.ts = ts
            self.meta = meta
        }
    }

    private let lock = NSLock()
    private var items: [Item] = []
    private var inFlight = false
    private let file: URL
    public let baseURL: String
    private let token: String
    private let device: String
    public private(set) var sent = 0
    public private(set) var lastError: String?

    public init(file: URL, baseURL: String, token: String, device: String) {
        self.file = file; self.baseURL = baseURL; self.token = token; self.device = device
        if let d = try? Data(contentsOf: file), let q = try? JSONDecoder().decode([Item].self, from: d) { items = q }
    }

    public var count: Int { lock.withLock { items.count } }

    public func add(_ item: Item) {
        lock.withLock { items.append(item); persistLocked() }
    }

    /// Posts up to 200 queued items; completion reports success.
    public func flush(completion: (@Sendable (Bool) -> Void)? = nil) {
        let batch: [Item] = lock.withLock {
            guard !inFlight, !items.isEmpty else { return [] }
            inFlight = true
            return Array(items.prefix(200))
        }
        guard !batch.isEmpty, let url = URL(string: baseURL + "/api/events") else {
            lock.withLock { inFlight = false }; completion?(true); return
        }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.timeoutInterval = 20
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        struct Body: Encodable { let device: String; let events: [Item] }
        req.httpBody = try? JSONEncoder().encode(Body(device: device, events: batch))
        URLSession.shared.dataTask(with: req) { [self] _, resp, err in
            let code = (resp as? HTTPURLResponse)?.statusCode ?? -1
            let ok = err == nil && code == 200
            lock.withLock {
                inFlight = false
                if ok {
                    let ids = Set(batch.map(\.external_id))
                    items.removeAll { ids.contains($0.external_id) }
                    sent += batch.count
                    lastError = nil
                    persistLocked()
                } else {
                    lastError = err?.localizedDescription ?? "HTTP \(code)"
                }
            }
            completion?(ok)
        }.resume()
    }

    private func persistLocked() {
        try? FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        if let d = try? JSONEncoder().encode(items) { try? d.write(to: file, options: .atomic) }
    }
}
