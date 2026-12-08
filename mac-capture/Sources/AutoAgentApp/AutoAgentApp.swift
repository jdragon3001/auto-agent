import AppKit
import CoreImage.CIFilterBuiltins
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

        Window("Pair iPhone", id: "pair") {
            PairView(services: services)
        }
        .windowResizability(.contentSize)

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
        Button("Pair iPhone…") {
            openWindow(id: "pair")
            NSApp.activate()
        }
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
    @Environment(\.openWindow) private var openWindow

    var body: some View {
        VStack(spacing: 0) {
            HStack(spacing: 14) {
                Label(services.paused ? "Paused" : (services.listening ? "Listening" : "Starting…"),
                      systemImage: services.paused ? "pause.circle" : "waveform")
                    .foregroundStyle(services.paused ? .orange : .green)
                Button("iPhone: \(services.iphone)") { openWindow(id: "pair") }
                    .buttonStyle(.link).help("Pair iPhone…")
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

/// A QR code of the pairing link: the iPhone camera opens it straight in AutoAgent's pairing sheet.
struct PairView: View {
    let services: Services
    @State private var copied = false

    var body: some View {
        VStack(spacing: 14) {
            if let link = services.pairingLink, let qr = qrImage(link) {
                Text("Pair your iPhone").font(.title2.bold())
                Image(nsImage: qr).interpolation(.none).resizable().frame(width: 260, height: 260)
                VStack(alignment: .leading, spacing: 6) {
                    Text("1. Turn Tailscale on, on the iPhone.")
                    Text("2. Point the iPhone camera at this code and tap “Open in AutoAgent”.")
                    Text("3. Confirm in AutoAgent, then tap Start listening.")
                }
                .frame(maxWidth: 300, alignment: .leading)
                Button(copied ? "Copied" : "Copy link instead") {
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(link, forType: .string)
                    copied = true
                }
                Text("iPhone: \(services.iphone)").foregroundStyle(.secondary)
                Text("The code contains this hub's access key. Only show it to your own phone.")
                    .font(.footnote).foregroundStyle(.secondary)
            } else {
                Text("The phone needs the hub's tailnet address").font(.title3.bold())
                Text("Run this once in Terminal, then quit and reopen AutoAgent:")
                Text("tailscale serve --bg --https=8765 http://127.0.0.1:8765")
                    .font(.system(.body, design: .monospaced)).textSelection(.enabled)
            }
        }
        .padding(28)
        .frame(width: 380)
    }

    private func qrImage(_ text: String) -> NSImage? {
        let f = CIFilter.qrCodeGenerator()
        f.message = Data(text.utf8)
        f.correctionLevel = "M"
        guard let out = f.outputImage?.transformed(by: CGAffineTransform(scaleX: 10, y: 10)),
              let cg = CIContext().createCGImage(out, from: out.extent) else { return nil }
        return NSImage(cgImage: cg, size: NSSize(width: out.extent.width, height: out.extent.height))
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
