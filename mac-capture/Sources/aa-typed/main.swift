// aa-typed: capture what you type on the Mac by reading the focused text field through the
// Accessibility API (not a keylogger: it sees final text, including paste and autocorrect, and
// never sees password fields). Posts finished text to the autoagent hub as `mac_typed` events.
//
//   aa-typed            run (prompts for Accessibility permission the first time)
//   aa-typed --check    print whether Accessibility permission is granted and exit
//   aa-typed --dry-run  print what would be sent instead of posting
//
// Hub URL: AUTOAGENT_URL (default http://127.0.0.1:8765); token: ~/.autoagent/token.

import AppKit
import ApplicationServices
import Foundation
import TypedCore

let args = Set(CommandLine.arguments.dropFirst())
setvbuf(stdout, nil, _IOLBF, 0)  // line-buffered so logs show up when piped
let dryRun = args.contains("--dry-run")

// Apps never read: password managers, keychain, terminals (secrets), and Messages (already
// captured from the Messages database, so reading it here would double-log).
let excludedBundles: Set<String> = [
    "com.1password.1password", "com.agilebits.onepassword7", "com.bitwarden.desktop", "com.apple.keychainaccess",
    "com.apple.Passwords", "com.apple.Terminal", "com.googlecode.iterm2", "dev.warp.Warp-Stable", "com.mitchellh.ghostty",
    "com.apple.MobileSMS", "com.lastpass.LastPass", "com.dashlane.dashlanephonefinal",
]
let minChars = 12
let idleSeconds: TimeInterval = 4
let maxChars = 4000

func axTrusted(prompt: Bool) -> Bool {
    let opts = [kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String: prompt] as CFDictionary
    return AXIsProcessTrustedWithOptions(opts)
}

if args.contains("--check") {
    print(axTrusted(prompt: false) ? "accessibility: granted" : "accessibility: NOT granted")
    exit(0)
}

func attr<T>(_ el: AXUIElement, _ name: String) -> T? {
    var v: CFTypeRef?
    guard AXUIElementCopyAttributeValue(el, name as CFString, &v) == .success else { return nil }
    return v as? T
}

/// Electron/Chromium apps only build their accessibility tree when asked.
var enabledApps = Set<pid_t>()
func enableAccessibility(for pid: pid_t) {
    guard !enabledApps.contains(pid) else { return }
    enabledApps.insert(pid)
    let app = AXUIElementCreateApplication(pid)
    AXUIElementSetAttributeValue(app, "AXManualAccessibility" as CFString, kCFBooleanTrue)
    AXUIElementSetAttributeValue(app, "AXEnhancedUserInterface" as CFString, kCFBooleanTrue)
}

struct Snapshot {
    let key: String        // app + element identity
    let app: String
    let bundle: String
    let title: String
    var value: String
    var changedAt: Date
}

final class Poster {
    let base = ProcessInfo.processInfo.environment["AUTOAGENT_URL"] ?? "http://127.0.0.1:8765"
    let token: String = {
        let p = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent(".autoagent/token")
        return ((try? String(contentsOf: p, encoding: .utf8)) ?? "").trimmingCharacters(in: .whitespacesAndNewlines)
    }()
    let host = Host.current().localizedName ?? "mac"

    func send(text: String, app: String, bundle: String, title: String) {
        let now = Date().timeIntervalSince1970
        if dryRun { print("[\(app)] \(text)"); return }
        let body: [String: Any] = ["device": host, "events": [[
            "source": "mac_typed", "external_id": "\(host)-\(Int(now * 1000))", "thread_id": "mac_typed:\(bundle)",
            "thread_name": title.isEmpty ? "Typed in \(app)" : "Typed in \(app): \(title.prefix(60))",
            "speaker": "me", "text": text, "ts": now, "meta": ["app": app, "bundle": bundle],
        ]]]
        var req = URLRequest(url: URL(string: base + "/api/events")!)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        req.httpBody = try? JSONSerialization.data(withJSONObject: body)
        URLSession.shared.dataTask(with: req) { _, resp, err in
            let code = (resp as? HTTPURLResponse)?.statusCode ?? -1
            if code != 200 { FileHandle.standardError.write("post failed \(code) \(String(describing: err))\n".data(using: .utf8)!) }
        }.resume()
    }
}


let poster = Poster()
var current: Snapshot?
var emitted: [String: String] = [:]  // key -> value at last emit

func emit(_ s: Snapshot) {
    let prev = emitted[s.key] ?? ""
    var text = newText(previous: prev, current: s.value).trimmingCharacters(in: .whitespacesAndNewlines)
    emitted[s.key] = s.value
    guard text.count >= minChars else { return }
    if text.count > maxChars { text = String(text.suffix(maxChars)) }
    poster.send(text: text, app: s.app, bundle: s.bundle, title: s.title)
}

func readFocused() -> Snapshot? {
    guard let front = NSWorkspace.shared.frontmostApplication, let bundle = front.bundleIdentifier,
          !excludedBundles.contains(bundle) else { return nil }
    enableAccessibility(for: front.processIdentifier)
    let system = AXUIElementCreateSystemWide()
    guard let focused: AXUIElement = attr(system, kAXFocusedUIElementAttribute) else { return nil }
    let role: String = attr(focused, kAXRoleAttribute) ?? ""
    let subrole: String = attr(focused, kAXSubroleAttribute) ?? ""
    if role == "AXSecureTextField" || subrole == "AXSecureTextField" { return nil }
    guard ["AXTextField", "AXTextArea", "AXComboBox", "AXSearchField"].contains(role) || subrole == "AXSearchField" ||
            (attr(focused, "AXEditable") as Bool? ?? false) else { return nil }
    guard let value: String = attr(focused, kAXValueAttribute) else { return nil }
    let window: AXUIElement? = attr(focused, kAXWindowAttribute)
    let title: String = window.flatMap { attr($0, kAXTitleAttribute) } ?? ""
    // Identity: the element itself (CFHash is stable for the same AX element) within the app.
    let key = "\(bundle)#\(CFHash(focused))"
    return Snapshot(key: key, app: front.localizedName ?? bundle, bundle: bundle, title: title, value: value, changedAt: Date())
}

func tick() {
    let now = Date()
    let snap = readFocused()
    if var cur = current {
        if let s = snap, s.key == cur.key {
            if s.value != cur.value {
                // A chat box was cleared (message sent): emit what was there just before.
                if s.value.trimmingCharacters(in: .whitespaces).isEmpty && !cur.value.isEmpty {
                    emit(cur)
                    emitted[cur.key] = ""
                }
                cur.value = s.value
                cur.changedAt = now
                current = cur
            } else if now.timeIntervalSince(cur.changedAt) >= idleSeconds && emitted[cur.key] != cur.value {
                emit(cur)
            }
        } else {
            // Focus moved: flush the field we were in.
            if emitted[cur.key] != cur.value { emit(cur) }
            current = snap
        }
    } else {
        current = snap
    }
}

guard axTrusted(prompt: true) else {
    print("aa-typed needs Accessibility permission: System Settings → Privacy & Security → Accessibility → enable the app that runs this (e.g. Terminal), then run again.")
    exit(1)
}
print(dryRun ? "aa-typed: dry run, printing instead of posting" : "aa-typed: posting to \(poster.base)")
let timer = Timer(timeInterval: 0.75, repeats: true) { _ in tick() }
RunLoop.main.add(timer, forMode: .common)
RunLoop.main.run()
