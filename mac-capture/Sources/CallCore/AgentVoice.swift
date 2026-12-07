import Foundation

/// Apps that use the microphone to talk to an AI or to type by voice: dictation tools and AI
/// voice modes. Their mic use is never a call, and what is said while they listen is an
/// instruction to an agent (already being handled), so the hub keeps it as context but makes
/// no tasks from it. Exact ids or process names, or prefixes ending in `*`; case-insensitive.
public let agentVoiceApps: [String: String] = [
    "audio-recorder": "Vowen",                         // Vowen's recorder helper (no bundle id)
    "com.vowen*": "Vowen",
    "com.apple.dictation*": "Apple Dictation", "com.apple.DictationIM": "Apple Dictation",
    "com.anthropic.claudefordesktop": "Claude app voice",
    "com.openai.chat": "ChatGPT voice",
    "com.superduper.superwhisper": "superwhisper",
    "com.electron.wispr-flow*": "Wispr Flow", "com.wispr*": "Wispr Flow",
]

/// The friendly name of the voice tool, or nil when `app` isn't one.
public func agentVoiceTool(_ app: String) -> String? {
    agentVoiceApps.first { CallDetector.matches(app, $0.key) }?.value
}

public func isAgentVoice(_ app: String) -> Bool { agentVoiceTool(app) != nil }

/// Terminals and editors where an AI agent usually runs as a command-line tool.
public let agentHostApps: Set<String> = ["Terminal", "iTerm2", "Ghostty", "Warp", "WezTerm", "kitty", "Alacritty",
                                         "Code", "Visual Studio Code", "Cursor", "Windsurf", "Zed"]
public let cliAgents: [String: String] = ["claude": "Claude Code", "codex": "Codex", "gemini": "Gemini CLI",
                                          "aider": "Aider", "cursor-agent": "Cursor Agent"]

/// Who the words were for, e.g. "Claude Code in Ghostty, via Vowen".
/// `front` is the app in front while dictating; `running` the command-line agents running then.
public func agentTarget(tool: String, front: String?, running: [String]) -> String {
    if tool.hasSuffix(" voice") { return tool }                 // the AI app's own voice mode
    guard let front, !front.isEmpty else { return "via \(tool)" }
    let agents = running.compactMap { cliAgents[$0] }.sorted()
    if agentHostApps.contains(front), !agents.isEmpty {
        return "\(agents.joined(separator: " or ")) in \(front), via \(tool)"
    }
    return "\(front), via \(tool)"
}

/// Remembers when the user was talking to an agent, and to which, so transcript segments
/// (which arrive a few seconds late) can be matched to those moments.
public struct AgentVoiceLog: Sendable {
    public var padBefore: TimeInterval = 1.5
    public var padAfter: TimeInterval = 3
    private var spans: [Span] = []
    private var open: (since: Date, target: String)?

    struct Span: Sendable { let start: Date, end: Date, target: String }

    public init() {}

    public var isOpen: Bool { open != nil }

    /// Call every sample with the agent being dictated to right now (nil when none). The first
    /// target of a stretch is kept: it says where the dictation was aimed when it started.
    public mutating func sample(target: String?, at now: Date) {
        if let target, open == nil { open = (now, target) }
        if target == nil, let o = open { spans.append(Span(start: o.since, end: now, target: o.target)); open = nil }
        spans.removeAll { now.timeIntervalSince($0.end) > 600 }
    }

    /// The agent being talked to during speech between `start` and `end`, if any.
    public func target(start: Date, end: Date, now: Date = Date()) -> String? {
        let all = spans + (open.map { [Span(start: $0.since, end: now, target: $0.target)] } ?? [])
        return all.last { start <= $0.end.addingTimeInterval(padAfter) && end >= $0.start.addingTimeInterval(-padBefore) }?.target
    }

    public func covers(start: Date, end: Date, now: Date = Date()) -> Bool {
        target(start: start, end: end, now: now) != nil
    }
}
