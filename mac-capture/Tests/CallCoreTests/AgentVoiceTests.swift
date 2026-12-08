import Foundation
import Testing
@testable import CallCore

@Test func dictationToolsAndAIVoiceAreNotCalls() {
    #expect(agentVoiceTool("audio-recorder") == "Vowen")
    #expect(agentVoiceTool("com.apple.DictationIM") == "Apple Dictation")
    #expect(agentVoiceTool("com.openai.chat") == "ChatGPT voice")
    #expect(isAgentVoice("com.anthropic.claudefordesktop"))
    #expect(!isAgentVoice("us.zoom.xos"))
    #expect(!isAgentVoice("com.apple.FaceTime"))
}

@Test func theTargetNamesTheAgentAndWhereItRuns() {
    #expect(agentTarget(tool: "Vowen", front: "Ghostty", running: ["claude"]) == "Claude Code in Ghostty, via Vowen")
    #expect(agentTarget(tool: "Vowen", front: "Claude", running: ["claude"]) == "Claude, via Vowen")
    #expect(agentTarget(tool: "Vowen", front: "Terminal", running: []) == "Terminal, via Vowen")
    #expect(agentTarget(tool: "ChatGPT voice", front: "Safari", running: []) == "ChatGPT voice")
    #expect(agentTarget(tool: "Apple Dictation", front: nil, running: []) == "via Apple Dictation")
}

@Test func speechDuringDictationIsMarkedWithItsTarget() {
    var log = AgentVoiceLog()
    log.sample(target: nil, at: at(0))
    log.sample(target: "Claude Code in Ghostty, via Vowen", at: at(10))   // Vowen key pressed
    log.sample(target: "Claude Code in Ghostty, via Vowen", at: at(18))
    log.sample(target: nil, at: at(20))                                    // released
    // transcript of the dictation arrives late but its timing overlaps
    #expect(log.target(start: at(11), end: at(19), now: at(26)) == "Claude Code in Ghostty, via Vowen")
    #expect(log.covers(start: at(19.5), end: at(22), now: at(26)))       // trailing words just after release
    // talking to a person a while later is not marked
    #expect(!log.covers(start: at(40), end: at(45), now: at(46)))
    #expect(!log.covers(start: at(2), end: at(7), now: at(46)))
}

@Test func stillDictatingCountsAsOpen() {
    var log = AgentVoiceLog()
    log.sample(target: "ChatGPT voice", at: at(100))
    #expect(log.target(start: at(101), end: at(104), now: at(105)) == "ChatGPT voice")
}
