// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "ArrowAnnotateMac",
    platforms: [.macOS(.v13)],
    targets: [.executableTarget(name: "ArrowAnnotateMac")]
)
