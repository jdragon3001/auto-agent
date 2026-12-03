// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "mac-capture",
    platforms: [.macOS("26.0")],
    products: [
        .executable(name: "aa-listen", targets: ["aa-listen"]),
        .executable(name: "aa-typed", targets: ["aa-typed"]),
        .executable(name: "aa-calls", targets: ["aa-calls"]),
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
    ],
    swiftLanguageModes: [.v5]
)
