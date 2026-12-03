import Foundation

/// On speakerphone the microphone also hears the other side. Drop "me" phrases that closely
/// match something the other side said in the last few seconds.
public final class EchoFilter: @unchecked Sendable {
    private let lock = NSLock()
    private var recent: [(Date, Set<String>)] = []
    public let window: TimeInterval
    public let threshold: Double

    public init(window: TimeInterval = 8, threshold: Double = 0.6) {
        self.window = window
        self.threshold = threshold
    }

    static func words(_ s: String) -> Set<String> {
        Set(s.lowercased().split { !$0.isLetter && !$0.isNumber }.map(String.init).filter { $0.count > 1 })
    }

    public func heardFromOthers(_ text: String, at t: Date) {
        lock.withLock {
            recent.append((t, Self.words(text)))
            recent.removeAll { t.timeIntervalSince($0.0) > window * 2 }
        }
    }

    /// True if this mic phrase is mostly an echo of the other side.
    public func isEcho(_ text: String, at t: Date) -> Bool {
        let w = Self.words(text)
        guard w.count >= 3 else { return false }
        return lock.withLock {
            recent.contains { abs(t.timeIntervalSince($0.0)) <= window &&
                Double(w.intersection($0.1).count) / Double(w.count) >= threshold }
        }
    }
}
