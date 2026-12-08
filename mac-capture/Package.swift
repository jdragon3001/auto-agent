// swift-tools-version: 6.1
import PackageDescription

let package = Package(
    name: "mac-capture",
    platforms: [.macOS("26.0")],
    products: [
        .executable(name: "aa-listen", targets: ["aa-listen"]),
        .executable(name: "aa-typed", targets: ["aa-typed"]),
        .executable(name: "aa-calls", targets: ["aa-calls"]),
        .executable(name: "AutoAgentApp", targets: ["AutoAgentApp"]),
        .executable(name: "aa-diarize", targets: ["aa-diarize"]),
    ],
    dependencies: [
        // speaker diarization on the Neural Engine; only the Diarizer subsystem is built
        .package(url: "https://github.com/FluidInference/FluidAudio.git", exact: "0.18.5", traits: ["Diarizer"]),
    ],
    targets: [
        .target(name: "TranscriptionKit"),
        .executableTarget(name: "aa-listen", dependencies: ["TranscriptionKit"]),
        .target(name: "TypedCore"),
        .executableTarget(name: "aa-typed", dependencies: ["TypedCore"]),
        .testTarget(name: "TypedCoreTests", dependencies: ["TypedCore"]),
        .target(name: "CallCore"),
        .executableTarget(name: "aa-calls", dependencies: ["CallCore", "TranscriptionKit"]),
        .testTarget(name: "CallCoreTests", dependencies: ["CallCore"]),
        .executableTarget(name: "AutoAgentApp"),
        .target(name: "SpeakerCore"),
        .executableTarget(name: "aa-diarize", dependencies: ["SpeakerCore", .product(name: "FluidAudio", package: "FluidAudio")]),
        .testTarget(name: "SpeakerCoreTests", dependencies: ["SpeakerCore"]),
    ],
    swiftLanguageModes: [.v5]
)
