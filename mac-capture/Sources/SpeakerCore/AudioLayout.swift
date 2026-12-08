import Foundation

/// One kept audio file: when its first sample was recorded and how long it runs.
public struct AudioChunk: Equatable, Sendable {
    public let name: String
    public let start: Double     // unix seconds
    public let duration: Double

    public init(name: String, start: Double, duration: Double) {
        self.name = name
        self.start = start
        self.duration = duration
    }

    public var end: Double { start + duration }

    /// `1796419200123.caf` -> start 1796419200.123
    public static func start(ofFileNamed name: String) -> Double? {
        guard name.hasSuffix(".caf"), let ms = Double(name.dropLast(4)) else { return nil }
        return ms / 1000
    }
}

/// A run of samples to copy from a chunk into the stitched audio.
public struct Piece: Equatable, Sendable {
    public let chunk: String
    public let from: Double      // seconds into the chunk
    public let length: Double    // seconds
    public let at: Double        // seconds into the stitched audio
}

/// How to stitch the kept chunks covering `from...to` into one stream that starts at `from`:
/// each piece goes where its wall time says, and gaps between them stay silent. Overlapping
/// chunks (clock corrections) never write the same second twice.
public func layout(_ chunks: [AudioChunk], from: Double, to: Double) -> [Piece] {
    var out: [Piece] = []
    var cursor = from
    for c in chunks.sorted(by: { $0.start < $1.start }) where c.end > cursor && c.start < to {
        let s = max(c.start, cursor), e = min(c.end, to)
        guard e - s > 0.001 else { continue }
        out.append(Piece(chunk: c.name, from: s - c.start, length: e - s, at: s - from))
        cursor = e
    }
    return out
}

/// Seconds of real audio the pieces cover (the rest is silence).
public func covered(_ pieces: [Piece]) -> Double { pieces.reduce(0) { $0 + $1.length } }

/// Scale to unit length, so voices compare by cosine with a plain dot product.
public func normalized(_ v: [Float]) -> [Float] {
    let n = sqrt(v.reduce(0) { $0 + $1 * $1 })
    return n > 0 ? v.map { $0 / n } : v
}
