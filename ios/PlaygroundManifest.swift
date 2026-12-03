// swift-tools-version: 5.7
import PackageDescription
import AppleProductTypes

let package = Package(
    name: "UtopiaBank",
    platforms: [.iOS("16.0")],
    products: [
        .iOSApplication(
            name: "乌托邦高中化学题库助手",
            targets: ["UtopiaBank"],
            bundleIdentifier: "org.utopiacyclus.bank.chemistry",
            displayVersion: "1.2.0",
            bundleVersion: "1",
            appIcon: .placeholder(icon: .pencil),
            accentColor: .presetColor(.orange),
            supportedDeviceFamilies: [.pad],
            supportedInterfaceOrientations: [.portrait, .landscapeRight, .landscapeLeft, .portraitUpsideDown(.when(deviceFamilies: [.pad]))]
        )
    ],
    targets: [.executableTarget(name: "UtopiaBank", path: "App", resources: [.copy("BankConfig.json")])]
)
