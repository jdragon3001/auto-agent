import AppKit
import SwiftUI
import WebKit

@main
struct AutoAgentApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @State private var services = Services.shared

    var body: some Scene {
        Window("AutoAgent", id: "dashboard") {
            DashboardView(services: services)
        }
        .defaultSize(width: 1150, height: 820)

        MenuBarExtra {
            MenuContent(services: services)
        } label: {
            Image(systemName: services.listening ? "waveform.circle.fill" : "waveform.circle")
        }
    }
}

final class AppDelegate: NSObject, NSApplicationDelegate {
    func applicationDidFinishLaunching(_ note: Notification) {
        MainActor.assumeIsolated { Services.shared.start() }
    }
    func applicationWillTerminate(_ note: Notification) {
        MainActor.assumeIsolated { Services.shared.stopAll() }
    }
    /// Closing the window keeps listening in the menu bar; Quit stops everything.
    func applicationShouldTerminateAfterLastWindowClosed(_ app: NSApplication) -> Bool { false }
}

struct MenuContent: View {
    let services: Services
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        Text(hubLine)
        Text(services.paused ? "Mac mic: paused" : (services.listening ? "Mac mic: listening" : "Mac mic: starting…"))
        Text("iPhone: \(services.iphone)")
        if let n = services.openTasks { Text("Open actions: \(n)") }
        if !services.imessageOK {
            Button("iMessage needs Full Disk Access…") { openFullDiskAccess() }
        }
        if let p = services.problem { Text(p) }
        Divider()
        Button("Open Dashboard") {
            openWindow(id: "dashboard")
            NSApp.activate()
        }
        .keyboardShortcut("d")
        Button(services.paused ? "Resume Listening" : "Pause Listening") {
            services.setPaused(!services.paused)
        }
        .keyboardShortcut("p")
        Divider()
        Button("Quit AutoAgent (stops everything)") { NSApp.terminate(nil) }
            .keyboardShortcut("q")
    }

    private var hubLine: String {
        switch services.hub {
        case .starting: "Hub: starting…"
        case .running: "Hub: running"
        case .external: "Hub: running (started elsewhere)"
        case .down(let why): "Hub: stopped — \(why)"
        }
    }
}

func openFullDiskAccess() {
    NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles")!)
}

struct DashboardView: View {
    let services: Services
    @State private var reloadToken = 0

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 14) {
                Label(services.paused ? "Paused" : (services.listening ? "Listening" : "Starting…"),
                      systemImage: services.paused ? "pause.circle" : "waveform")
                    .foregroundStyle(services.paused ? .orange : .green)
                Text("iPhone: \(services.iphone)").foregroundStyle(.secondary)
                if let n = services.openTasks { Text("\(n) open actions").foregroundStyle(.secondary) }
                if !services.imessageOK {
                    Button("iMessage needs Full Disk Access") { openFullDiskAccess() }
                }
                Spacer()
                Button(services.paused ? "Resume Listening" : "Pause Listening") {
                    services.setPaused(!services.paused)
                }
                Button { reloadToken += 1 } label: { Image(systemName: "arrow.clockwise") }
                    .help("Reload")
            }
            .padding(.horizontal, 14).padding(.vertical, 8)
            Divider()
            switch services.hub {
            case .running, .external:
                WebView(url: services.dashboardURL, reloadToken: reloadToken)
            case .starting:
                ProgressView("Starting the hub…").frame(maxWidth: .infinity, maxHeight: .infinity)
            case .down(let why):
                ContentUnavailableView("Hub isn't running", systemImage: "exclamationmark.triangle",
                                       description: Text(why)).frame(maxWidth: .infinity, maxHeight: .infinity)
            }
        }
    }
}

struct WebView: NSViewRepresentable {
    let url: URL
    let reloadToken: Int

    final class Coordinator { var lastReload = 0 }
    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeNSView(context: Context) -> WKWebView {
        let v = WKWebView()
        v.load(URLRequest(url: url))
        return v
    }

    func updateNSView(_ v: WKWebView, context: Context) {
        if context.coordinator.lastReload != reloadToken {
            context.coordinator.lastReload = reloadToken
            v.load(URLRequest(url: url))
        }
    }
}
