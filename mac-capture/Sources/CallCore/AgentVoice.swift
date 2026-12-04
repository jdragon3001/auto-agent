import Foundation

/// Apps that use the microphone to talk to an AI or to type by voice: dictation tools and AI
/// voice modes. Their mic use is never a call, and what is said while they listen is an
/// instruction to an agent (already being handled), so the hub keeps it as context but makes
/// no tasks from it. Exact ids or process names, or prefixes ending in `*`; case-insensitive.
public let agentVoiceApps: Set<String> = [
    "audio-recorder",                         // Vowen's recorder helper (no bundle id)
    "com.vowen*",
    "com.apple.dictation*", "com.apple.DictationIM",
    "com.anthropic.claudefordesktop",         // Claude app voice
    "com.openai.chat",                        // ChatGPT app voice
    "com.superduper.superwhisper", "com.electron.wispr-flow*", "com.wispr*",
]

public func isAgentVoice(_ app: String) -> Bool {
    agentVoiceApps.contains { CallDetector.matches(app, $0) }
}

/// Remembers when the user was talking to an agent, so transcript segments (which arrive a few
/// seconds late) can be matched to those moments.
public struct AgentVoiceLog: Sendable {
    public var padBefore: TimeInterval = 1.5
    public var padAfter: TimeInterval = 3
    private var spans: [Span] = []
    private var openSince: Date?

    struct Span: Sendable { let start: Date, end: Date }

    public init() {}

    /// Call every sample with whether an agent-voice app is using the mic right now.
    public mutating func sample(active: Bool, at now: Date) {
        if active, openSince == nil { openSince = now }
        if !active, let s = openSince { spans.append(Span(start: s, end: now)); openSince = nil }
        spans.removeAll { now.timeIntervalSince($0.end) > 600 }
    }

    /// Did speech between `start` and `end` overlap a moment of talking to an agent?
    public func covers(start: Date, end: Date, now: Date = Date()) -> Bool {
        let all = spans + (openSince.map { [Span(start: $0, end: now)] } ?? [])
        return all.contains { start <= $0.end.addingTimeInterval(padAfter) && end >= $0.start.addingTimeInterval(-padBefore) }
    }
}
