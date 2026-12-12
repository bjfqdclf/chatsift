// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "ChatSift",
    platforms: [.macOS(.v14)],
    products: [
        .executable(name: "ChatSift", targets: ["ChatSift"])
    ],
    targets: [
        .executableTarget(
            name: "ChatSift",
            path: "Sources/ChatSift",
            swiftSettings: [.swiftLanguageMode(.v5)]
        ),
        .testTarget(name: "ChatSiftTests", dependencies: ["ChatSift"])
    ]
)
