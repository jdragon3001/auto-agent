import XCTest

/// Drives the installed autoagent app on a real iPhone.
/// Speech is played from the Mac next to the phone while `testB` waits in the background.
final class AutoagentDeviceTests: XCTestCase {
    let app = XCUIApplication(bundleIdentifier: "com.jdragon3001.autoagent")
    let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")

    override func setUp() { continueAfterFailure = false }

    private func shot(_ name: String) {
        let a = XCTAttachment(screenshot: XCUIScreen.main.screenshot())
        a.name = name
        a.lifetime = .keepAlways
        add(a)
    }

    private func text(matching pattern: String) -> XCUIElement {
        app.staticTexts.matching(NSPredicate(format: "label MATCHES %@", pattern)).firstMatch
    }

    /// Tap through any system permission alerts (mic, speech, notifications).
    private func allowAlerts(for seconds: TimeInterval) {
        let end = Date().addingTimeInterval(seconds)
        while Date() < end {
            let alert = springboard.alerts.firstMatch
            if alert.waitForExistence(timeout: 1) {
                for label in ["Allow", "OK", "Allow While Using App", "Allow Once"] where alert.buttons[label].exists {
                    print("DRIVER: alert '\(alert.label)' -> \(label)")
                    alert.buttons[label].tap()
                    break
                }
            } else if text(matching: "● (listening|error|interrupted).*").exists {
                return
            }
        }
    }

    func testA_StartListening() throws {
        app.activate()
        XCTAssertTrue(app.wait(for: .runningForeground, timeout: 15))
        app.buttons.matching(NSPredicate(format: "label BEGINSWITH 'Listen'")).firstMatch.tap()
        XCTAssertTrue(text(matching: "Hub: .*").waitForExistence(timeout: 10), "app is not paired")
        if app.buttons["Start listening"].exists {
            app.buttons["Start listening"].tap()
            allowAlerts(for: 150)  // first start also downloads the speech model
        }
        for t in app.staticTexts.allElementsBoundByIndex.prefix(12) { print("DRIVER: text: \(t.label)") }
        shot("after-start")
        if app.alerts.firstMatch.exists { print("DRIVER: in-app alert: \(app.alerts.firstMatch.label) / \(app.alerts.firstMatch.staticTexts.allElementsBoundByIndex.map(\.label))") }
        XCTAssertTrue(text(matching: "● listening").waitForExistence(timeout: 30), "not listening")
    }

    /// Leaves autoagent in the background for `AA_BG_SECONDS` while the Mac plays speech.
    func testB_BackgroundCapture() throws {
        app.activate()
        XCTAssertTrue(text(matching: "● listening").waitForExistence(timeout: 10), "not listening at start")
        let before = text(matching: ".*phrases heard.*").label
        print("DRIVER: before: \(before)")
        XCUIDevice.shared.press(.home)
        print("DRIVER: backgrounded at \(Date())")
        Thread.sleep(forTimeInterval: 70)
        app.activate()
        _ = text(matching: ".*phrases heard.*").waitForExistence(timeout: 10)
        let after = text(matching: ".*phrases heard.*").label
        print("DRIVER: after: \(after)")
        for t in app.staticTexts.allElementsBoundByIndex.prefix(20) { print("DRIVER: text: \(t.label)") }
        shot("after-background")
        XCTAssertNotEqual(before, after, "no new phrases while backgrounded")
    }
}
