import Foundation

/// Text typed since what we last emitted for this field. Fields that get cleared on send
/// (chat boxes) emit their whole last value; documents emit only the new part.
public func newText(previous: String, current: String) -> String {
    if previous.isEmpty { return current }
    if current.hasPrefix(previous) { return String(current.dropFirst(previous.count)) }
    // Edited in the middle: take the region after the common prefix.
    let common = zip(previous, current).prefix { $0 == $1 }.count
    return String(current.dropFirst(common))
}
