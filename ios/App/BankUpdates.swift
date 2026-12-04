import Combine
import Foundation

struct BankVersion: Comparable {
    private let parts: [Int]

    init?(_ value: String) {
        let fields = value.split(separator: ".", omittingEmptySubsequences: false)
        guard fields.count == 3 else { return nil }
        var parts: [Int] = []
        for field in fields {
            guard !field.isEmpty, field.utf8.allSatisfy({ (48...57).contains($0) }),
                  field.count == 1 || field.first != "0", let part = Int(field) else { return nil }
            parts.append(part)
        }
        self.parts = parts
    }

    static func < (lhs: Self, rhs: Self) -> Bool { lhs.parts.lexicographicallyPrecedes(rhs.parts) }
}

struct BankRelease {
    let version: String
    let number: BankVersion
    let notes: String
    let published: Date
    let download: URL
}

enum BankReleaseFeed {
    private struct Entry: Decodable {
        struct Asset: Decodable {
            let name: String
            let state: String
            let browser_download_url: String
        }

        let tag_name: String
        let draft: Bool
        let prerelease: Bool
        let body: String?
        let published_at: Date?
        let assets: [Asset]
    }

    static func newest(in data: Data, subject: String) throws -> BankRelease? {
        guard ["physics", "math", "chemistry"].contains(subject) else { throw BankError.invalidConfig }
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .iso8601
        let prefix = "\(subject)-v"
        let releases = try decoder.decode([Entry].self, from: data)
        return releases.compactMap { entry -> BankRelease? in
            guard !entry.draft, !entry.prerelease, entry.tag_name.hasPrefix(prefix),
                  let published = entry.published_at else { return nil }
            let version = String(entry.tag_name.dropFirst(prefix.count))
            guard let number = BankVersion(version) else { return nil }
            let name = "Utopia-\(subject)-\(version)-ipad.zip"
            let expected = "https://github.com/YJW2000/UtopiaPhyCyclus/releases/download/\(entry.tag_name)/\(name)"
            guard entry.assets.contains(where: {
                $0.name == name && $0.state == "uploaded" && $0.browser_download_url == expected
            }), let download = URL(string: expected) else { return nil }
            return BankRelease(version: version, number: number, notes: entry.body ?? "", published: published, download: download)
        }.max { $0.number < $1.number }
    }

    static func latest(_ subject: String) async throws -> BankRelease? {
        #if DEBUG
        if let fixture = ProcessInfo.processInfo.environment["UTOPIA_UI_TEST_RELEASES"] {
            return try newest(in: Data(fixture.utf8), subject: subject)
        }
        #endif
        var page = 1
        var best: BankRelease?
        while true {
            let url = URL(string: "https://api.github.com/repos/YJW2000/UtopiaPhyCyclus/releases?per_page=100&page=\(page)")!
            var request = URLRequest(url: url, cachePolicy: .reloadRevalidatingCacheData, timeoutInterval: 12)
            request.setValue("application/vnd.github+json", forHTTPHeaderField: "Accept")
            request.setValue("UtopiaPhyCyclus-iPad", forHTTPHeaderField: "User-Agent")
            let (data, response) = try await URLSession.shared.data(for: request)
            guard let http = response as? HTTPURLResponse, http.statusCode == 200 else {
                throw URLError(.badServerResponse)
            }
            if let candidate = try newest(in: data, subject: subject),
               best.map({ $0.number < candidate.number }) ?? true { best = candidate }
            guard http.value(forHTTPHeaderField: "Link")?.contains("rel=\"next\"") == true else { return best }
            page += 1
        }
    }
}

@MainActor
final class BankUpdates: ObservableObject {
    @Published private(set) var checking = false
    @Published private(set) var checked = false
    @Published private(set) var latest: BankRelease?
    @Published private(set) var error: String?
    @Published private(set) var startupPrompt = false
    private var startupChecked = false
    private var dismissed = false
    private let load: (String) async throws -> BankRelease?

    init(load: @escaping (String) async throws -> BankRelease? = BankReleaseFeed.latest) {
        self.load = load
    }

    func check(_ config: BankConfig, onStartup: Bool = false) async {
        if onStartup {
            guard !startupChecked else { return }
            startupChecked = true
        }
        guard !checking else { return }
        guard let installed = BankVersion(config.version) else {
            error = "无法识别本机版本 \(config.version)。"
            return
        }
        checking = true
        error = nil
        defer { checking = false }
        do {
            latest = try await load(config.subject)
            checked = true
            if onStartup, !dismissed, let latest, latest.number > installed {
                startupPrompt = true
            }
        } catch {
            latest = nil
            checked = false
            self.error = "暂时无法从 GitHub 获取版本。请检查网络，稍后重试。"
        }
    }

    func dismissStartupPrompt() {
        dismissed = true
        startupPrompt = false
    }
}
