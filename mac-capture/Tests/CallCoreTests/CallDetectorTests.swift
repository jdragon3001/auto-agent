import Foundation
import Testing
@testable import CallCore

let t0 = Date(timeIntervalSince1970: 1_000_000)
func at(_ s: Double) -> Date { t0.addingTimeInterval(s) }

@Test func callStartsAfterDebounceAndEndsAfterSilence() {
    var d = CallDetector(startAfter: 3, endAfter: 15)
    #expect(d.sample(["us.zoom.xos"], at: at(0)) == nil)
    #expect(d.sample(["us.zoom.xos"], at: at(2)) == nil)
    #expect(d.sample(["us.zoom.xos"], at: at(3)) == .started(apps: ["us.zoom.xos"]))
    #expect(d.sample([], at: at(10)) == nil)           // brief silence mid-call
    #expect(d.sample(["us.zoom.xos"], at: at(12)) == nil)
    #expect(d.sample([], at: at(20)) == nil)
    #expect(d.sample([], at: at(36)) == .ended)
    #expect(!d.inCall)
}

@Test func shortMicUseIsNotACall() {
    var d = CallDetector(startAfter: 3, endAfter: 15)
    #expect(d.sample(["com.apple.Notes"], at: at(0)) == nil)
    #expect(d.sample([], at: at(1)) == nil)
    #expect(d.sample(["com.apple.Notes"], at: at(2)) == nil)  // debounce restarted
    #expect(d.sample(["com.apple.Notes"], at: at(4)) == nil)
}

@Test func dictationAndOurOwnHelpersIgnored() {
    var d = CallDetector(startAfter: 1, endAfter: 5)
    for s in 0..<10 { #expect(d.sample(["com.apple.corespeechd", "aa-calls"], at: at(Double(s))) == nil) }
    #expect(!d.inCall)
}

@Test func appsThatHoldTheMicWithNobodyOnTheOtherEndAreNotCalls() {
    for app in ["com.p5sys.jump.connect", "com.p5sys.jump.mac.viewer", "com.apple.VoiceMemos", "com.jdragon3001.autoagent.mac"] {
        var d = CallDetector(startAfter: 1, endAfter: 5)
        for s in 0..<10 { #expect(d.sample([app], at: at(Double(s))) == nil) }
        // a real call while one of them is running still counts
        _ = d.sample([app, "com.apple.FaceTime"], at: at(11))
        #expect(d.sample([app, "com.apple.FaceTime"], at: at(12)) == .started(apps: ["com.apple.FaceTime"]))
        #expect(d.sample([app], at: at(13)) == nil)
        #expect(d.sample([app], at: at(19)) == .ended)
    }
}

@Test func appNames() {
    #expect(callAppName(["us.zoom.xos"]) == "Zoom")
    #expect(callAppName(["com.apple.FaceTime", "us.zoom.xos"]) == "FaceTime, Zoom")
    #expect(callAppName(["com.example.thing"]) == "thing")
}

@Test func outboxPersistsAcrossRestarts() throws {
    let f = FileManager.default.temporaryDirectory.appendingPathComponent("outbox-\(UUID()).json")
    let a = Outbox(file: f, baseURL: "http://127.0.0.1:1", token: "t", device: "d")
    a.add(.init(source: "call_transcript", external_id: "x1", thread_id: "c", thread_name: "Call", speaker: "me", text: "hi", ts: 1))
    let b = Outbox(file: f, baseURL: "http://127.0.0.1:1", token: "t", device: "d")
    #expect(b.count == 1)
}

@Test func heySiriListenerIgnored() {
    var d = CallDetector(startAfter: 1, endAfter: 5)
    for s in 0..<10 { #expect(d.sample(["com.apple.CoreSpeech", "com.apple.siri.embeddedspeech"], at: at(Double(s))) == nil) }
    #expect(d.sample(["com.apple.CoreSpeech", "us.zoom.xos"], at: at(11)) == nil)
    #expect(d.sample(["com.apple.CoreSpeech", "us.zoom.xos"], at: at(12)) == .started(apps: ["us.zoom.xos"]))
}

@Test func echoOfOtherSideDropped() {
    let f = EchoFilter()
    f.heardFromOthers("Can you send me the orbit pricing sheet before our demo with the MSP on Monday?", at: at(0))
    #expect(f.isEcho("Can you send me the orbit pricing sheet before our demo with the MSP on Monday?", at: at(1)))
    #expect(f.isEcho("send me the orbit pricing sheet before our demo", at: at(2)))
    #expect(!f.isEcho("Yeah I'll send the pricing sheet tonight", at: at(3)))   // a real reply shares few words
    #expect(!f.isEcho("Can you send me the orbit pricing sheet before our demo", at: at(30)))  // too late
    #expect(!f.isEcho("ok", at: at(1)))
}

@Test func ourOwnScreenCaptureDoesNotKeepCallAlive() {
    var d = CallDetector(startAfter: 1, endAfter: 5)
    _ = d.sample(["ffmpeg"], at: at(0))
    #expect(d.sample(["ffmpeg"], at: at(1)) == .started(apps: ["ffmpeg"]))
    #expect(d.sample(["com.apple.replayd", "com.apple.CoreSpeech"], at: at(10)) == nil)
    #expect(d.sample(["com.apple.replayd", "com.apple.CoreSpeech"], at: at(16)) == .ended)
}
