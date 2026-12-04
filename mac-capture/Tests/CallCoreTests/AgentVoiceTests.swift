import Foundation
import Testing
@testable import CallCore

@Test func dictationToolsAndAIVoiceAreNotCalls() {
    #expect(isAgentVoice("audio-recorder"))                 // Vowen
    #expect(isAgentVoice("com.apple.DictationIM"))
    #expect(isAgentVoice("com.openai.chat"))
    #expect(isAgentVoice("com.anthropic.claudefordesktop"))
    #expect(!isAgentVoice("us.zoom.xos"))
    #expect(!isAgentVoice("com.apple.FaceTime"))
}

@Test func speechDuringDictationIsMarked() {
    var log = AgentVoiceLog()
    log.sample(active: false, at: at(0))
    log.sample(active: true, at: at(10))     // Vowen key pressed
    log.sample(active: true, at: at(18))
    log.sample(active: false, at: at(20))    // released
    // transcript of the dictation arrives late but its timing overlaps
    #expect(log.covers(start: at(11), end: at(19), now: at(26)))
    #expect(log.covers(start: at(19.5), end: at(22), now: at(26)))   // trailing words just after release
    // talking to a person a while later is not marked
    #expect(!log.covers(start: at(40), end: at(45), now: at(46)))
    #expect(!log.covers(start: at(2), end: at(7), now: at(46)))
}

@Test func stillDictatingCountsAsOpen() {
    var log = AgentVoiceLog()
    log.sample(active: true, at: at(100))
    #expect(log.covers(start: at(101), end: at(104), now: at(105)))
}
