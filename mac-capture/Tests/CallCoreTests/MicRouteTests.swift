import Foundation
import Testing
@testable import CallCore

@Test func macCallWinsThenPhoneCallThenRoom() {
    #expect(micRoute(macCall: true, phoneCallSince: 5, roomEnabled: true) == .muted)
    #expect(micRoute(macCall: false, phoneCallSince: 5, roomEnabled: true) == .phoneCall(since: 5))
    #expect(micRoute(macCall: false, phoneCallSince: 5, roomEnabled: false) == .phoneCall(since: 5))
    #expect(micRoute(macCall: false, phoneCallSince: nil, roomEnabled: true) == .room)
    #expect(micRoute(macCall: false, phoneCallSince: nil, roomEnabled: false) == .off)
}

@Test func readsHubSignal() {
    #expect(parsePhoneCallSignal(Data(#"{"phone_call":{"device":"iPhone","since":1764800000.5}}"#.utf8)) == .some(1764800000.5))
    #expect(parsePhoneCallSignal(Data(#"{"phone_call":null}"#.utf8)) == .some(nil))
    #expect(parsePhoneCallSignal(Data(#"{"detail":"bad token"}"#.utf8)) == nil)   // unknown: keep previous state
    #expect(parsePhoneCallSignal(Data("<html>".utf8)) == nil)
}
