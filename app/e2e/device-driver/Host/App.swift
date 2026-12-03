import SwiftUI

// Empty host app: XCUITest needs one, but the tests drive autoagent by bundle id.
@main
struct DriverHost: App {
    var body: some Scene { WindowGroup { Text("autoagent device driver") } }
}
