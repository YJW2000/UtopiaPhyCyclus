import SwiftUI

@MainActor
final class BankSession: ObservableObject {
    @Published private(set) var store: BankStore?
    @Published private(set) var errorMessage: String?

    func open() {
        guard store == nil else { return }
        do {
            store = try BankStore(config: BankConfig.bundled())
            errorMessage = nil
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
