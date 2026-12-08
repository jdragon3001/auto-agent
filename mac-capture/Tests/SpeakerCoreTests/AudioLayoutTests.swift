import Testing
@testable import SpeakerCore

@Test func fileNamesCarryTheirStartTime() {
    #expect(AudioChunk.start(ofFileNamed: "1796419200123.caf") == 1796419200.123)
    #expect(AudioChunk.start(ofFileNamed: "notes.txt") == nil)
}

@Test func chunksAreStitchedByWallTimeWithSilenceInGaps() {
    let chunks = [AudioChunk(name: "a", start: 100, duration: 60),
                  AudioChunk(name: "b", start: 160, duration: 60),
                  AudioChunk(name: "c", start: 300, duration: 60)]     // the mic was off 220-300
    let p = layout(chunks, from: 130, to: 320)
    #expect(p == [Piece(chunk: "a", from: 30, length: 30, at: 0),
                  Piece(chunk: "b", from: 0, length: 60, at: 30),
                  Piece(chunk: "c", from: 0, length: 20, at: 170)])
    #expect(covered(p) == 110)
}

@Test func overlappingChunksNeverWriteTheSameSecondTwice() {
    let chunks = [AudioChunk(name: "a", start: 0, duration: 60), AudioChunk(name: "b", start: 59.5, duration: 60)]
    let p = layout(chunks, from: 0, to: 100)
    #expect(p.map(\.chunk) == ["a", "b"])
    #expect(p[1].from == 0.5 && p[1].at == 60)
}

@Test func voicesAreScaledToUnitLength() {
    let v = normalized([3, 4])
    #expect(abs(v[0] - 0.6) < 1e-6 && abs(v[1] - 0.8) < 1e-6)
}
