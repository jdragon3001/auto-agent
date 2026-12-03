import Foundation

/// Where the Mac's always-on microphone transcript goes right now.
public enum MicRoute: Equatable, Sendable {
    /// Room audio: merged on the hub with the iPhone's microphone (duplicates removed there).
    case room
    /// The iPhone is on a call (it reported so to the hub): file what the Mac hears as that call.
    case phoneCall(since: Double)
    /// A call is running on this Mac; the call recorder already captures the mic, so drop ours.
    case muted
    /// Room listening is turned off and nothing needs the mic.
    case off
}

public func micRoute(macCall: Bool, phoneCallSince: Double?, roomEnabled: Bool) -> MicRoute {
    if macCall { return .muted }
    if let since = phoneCallSince { return .phoneCall(since: since) }
    return roomEnabled ? .room : .off
}

/// Reads `{"phone_call": {"device": ..., "since": 1764...}}` (or `{"phone_call": null}`) from /api/signals.
/// Returns .some(nil) when no call, nil when the response can't be read (keep the previous state).
public func parsePhoneCallSignal(_ data: Data) -> Double?? {
    guard let obj = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
          obj.keys.contains("phone_call") else { return nil }
    guard let call = obj["phone_call"] as? [String: Any] else { return .some(nil) }
    guard let since = (call["since"] as? NSNumber)?.doubleValue else { return nil }
    return .some(since)
}
