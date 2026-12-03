import Testing
@testable import TypedCore

@Test func firstValueIsWholeText() { #expect(newText(previous: "", current: "hello there") == "hello there") }
@Test func appendedTextOnly() { #expect(newText(previous: "Dear Sam,", current: "Dear Sam, I'll send it Friday") == " I'll send it Friday") }
@Test func unchanged() { #expect(newText(previous: "abc", current: "abc") == "") }
@Test func editInMiddle() { #expect(newText(previous: "I will call Bob", current: "I will email Bob") == "email Bob") }
@Test func emojiSafe() { #expect(newText(previous: "ok 👍", current: "ok 👍 see you at 3") == " see you at 3") }
