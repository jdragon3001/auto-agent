import ExpoModulesCore

public class CaptureModule: Module {
  public func definition() -> ModuleDefinition {
    Name("Capture")

    Events("onSegment", "onStatus")

    OnCreate {
      let engine = CaptureEngine.shared
      engine.onSegment = { [weak self] text, ts in
        self?.sendEvent("onSegment", ["text": text, "ts": ts])
      }
      engine.onStatus = { [weak self] status in
        self?.sendEvent("onStatus", status)
      }
    }

    Function("getStatus") { () -> [String: Any] in
      CaptureEngine.shared.status()
    }

    Function("configure") { (hubURL: String, token: String?, device: String) in
      CaptureEngine.shared.configure(hubURL: hubURL, token: token, device: device)
    }

    AsyncFunction("requestPermissions") { () async -> [String: Bool] in
      await CaptureEngine.shared.requestPermissions()
    }

    AsyncFunction("start") { () async throws in
      try await CaptureEngine.shared.start()
    }

    AsyncFunction("stop") { () async in
      await CaptureEngine.shared.stop()
    }

    Function("submitText") { (text: String, source: String, threadName: String) in
      CaptureEngine.shared.submitText(text, source: source, threadName: threadName)
    }

    Function("flush") {
      CaptureEngine.shared.uploader.flush()
    }

    /// Transcribe an audio file on device (e.g. a call recording shared into the app).
    AsyncFunction("transcribeFile") { (path: String) async throws -> String in
      let url = path.hasPrefix("file://") ? URL(string: path)! : URL(fileURLWithPath: path)
      let accessed = url.startAccessingSecurityScopedResource()
      defer { if accessed { url.stopAccessingSecurityScopedResource() } }
      let lines = try await LiveTranscriber.transcribeFile(url, locale: Locale.current)
      return lines.map { $0.trimmingCharacters(in: .whitespaces) }.joined(separator: " ")
    }
  }
}
