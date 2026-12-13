import Foundation

/// Decides when a call starts and ends from periodic samples of which other apps are
/// using the microphone. Debounced so a 2-second dictation or a notification sound
/// doesn't count as a call, and a short silence mid-call doesn't end it.
public struct CallDetector {
    public enum Event: Equatable { case started(apps: [String]), ended }

    public var startAfter: TimeInterval
    public var endAfter: TimeInterval
    /// Processes that use the mic but aren't calls (Siri, dictation, our own helpers).
    public var ignored: Set<String>

    private(set) public var inCall = false
    private var activeSince: Date?
    private var idleSince: Date?
    private var apps: [String] = []

    public init(startAfter: TimeInterval = 3, endAfter: TimeInterval = 15,
                ignored: Set<String> = CallDetector.defaultIgnored) {
        self.startAfter = startAfter
        self.endAfter = endAfter
        self.ignored = ignored
    }

    /// Exact ids, or prefixes ending in `*`. Matching is case-insensitive.
    public static let defaultIgnored: Set<String> = [
        "com.apple.corespeech*",        // "Hey Siri" listener, always on
        "com.apple.assistant*", "com.apple.siri*", "com.apple.speechrecognitioncore*",
        "com.apple.dictation*", "com.apple.DictationIM",
        "com.apple.replayd",            // ScreenCaptureKit's own mic capture (our recording) — not a call
        "aa-calls", "aa-listen", "com.jdragon3001.autoagent*",
        "com.p5sys.jump*",              // Jump Desktop holds the mic for as long as a remote session is open
        "com.apple.VoiceMemos",         // a recording of the room, with nobody on the other end
    ]

    /// `pattern` is an exact id, or a prefix ending in `*`; case-insensitive.
    static func matches(_ id: String, _ pattern: String) -> Bool {
        let i = id.lowercased(), p = pattern.lowercased()
        return p.hasSuffix("*") ? i.hasPrefix(String(p.dropLast())) : i == p
    }

    /// Feed the bundle ids (or process names) currently running mic input.
    public mutating func sample(_ micUsers: [String], at now: Date) -> Event? {
        let relevant = micUsers.filter { u in !u.isEmpty && !ignored.contains { Self.matches(u, $0) } }
        if !relevant.isEmpty {
            idleSince = nil
            apps = Array(Set(apps + relevant)).sorted()
            if inCall { return nil }
            if activeSince == nil { activeSince = now }
            if now.timeIntervalSince(activeSince!) >= startAfter {
                inCall = true
                return .started(apps: apps)
            }
            return nil
        }
        activeSince = nil
        if !inCall { apps = []; return nil }
        if idleSince == nil { idleSince = now }
        if now.timeIntervalSince(idleSince!) >= endAfter {
            inCall = false
            idleSince = nil
            apps = []
            return .ended
        }
        return nil
    }
}

/// Friendly name for the calling app, for the conversation title.
public func callAppName(_ bundleIds: [String]) -> String {
    let known: [String: String] = [
        "us.zoom.xos": "Zoom", "com.apple.FaceTime": "FaceTime", "com.tinyspeck.slackmacgap": "Slack",
        "com.microsoft.teams2": "Teams", "com.microsoft.teams": "Teams", "com.google.Chrome": "Chrome (Meet?)",
        "com.apple.Safari": "Safari", "com.hnc.Discord": "Discord", "com.apple.TelephonyUtilities": "Phone (iPhone)",
        "com.apple.InCallService": "Phone (iPhone)", "net.whatsapp.WhatsApp": "WhatsApp",
    ]
    let names = bundleIds.map { known[$0] ?? $0.split(separator: ".").last.map(String.init) ?? $0 }
    return Array(Set(names)).sorted().joined(separator: ", ")
}
