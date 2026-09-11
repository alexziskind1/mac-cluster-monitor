// swift-tools-version:5.9
import PackageDescription

let package = Package(
    name: "MacClusterMonitor",
    platforms: [.macOS(.v13)],   // MenuBarExtra needs macOS 13+
    targets: [
        .executableTarget(name: "MacClusterMonitor", path: "Sources/MacClusterMonitor")
    ]
)
