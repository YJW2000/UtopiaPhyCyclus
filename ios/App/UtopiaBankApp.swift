import SwiftUI

@MainActor
final class BankSession: ObservableObject {
    let updates = BankUpdates()
    @Published private(set) var store: BankStore?
    @Published private(set) var errorMessage: String?

    func open() {
        guard store == nil else { return }
        do {
            let config = try BankConfig.bundled()
            store = try BankStore(config: config)
            errorMessage = nil
            Task { await updates.check(config, onStartup: true) }
        } catch {
            errorMessage = error.localizedDescription
        }
    }
}

@main
@MainActor
struct UtopiaBankApp: App {
    @StateObject private var session = BankSession()

    var body: some Scene {
        WindowGroup { BankHomeView(session: session) }
    }
}
