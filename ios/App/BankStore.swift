import Combine
import CryptoKit
import Foundation
import ImageIO
import UIKit

struct BankConfig: Codable, Equatable {
    let version: String
    let subject: String
    let displayName: String
    let chapters: [String]

    static func bundled() throws -> Self {
        let app = Bundle.main
        var file = app.url(forResource: "BankConfig", withExtension: "json")
        if file == nil {
            let embedded = app.urls(forResourcesWithExtension: "bundle", subdirectory: nil) ?? []
            file = embedded.lazy.compactMap { Bundle(url: $0)?.url(forResource: "BankConfig", withExtension: "json") }.first
        }
        guard let file else { throw BankError.invalidConfig }
        return try JSONDecoder().decode(Self.self, from: Data(contentsOf: file))
    }
}

struct BankImage: Identifiable, Codable, Hashable {
    let id: UUID
    let byteCount: Int
    let sha256: String
}

struct QuestionSource: Codable, Equatable {
    static let paperTypes = ["G": "高考题", "M": "模拟题", "W": "外国题", "XK": "学考题",
                             "XS": "线上联考", "QJ": "强基计划题", "JS": "竞赛题", "WK": "挖空题"]
    var year = ""
    var paperType = "M"
    var paper = ""
    var number = ""
    var secondary: [String] = []
    var kind = ""
    var tags = ""

    func fields(chapter: String) -> [String] {
        [year, paperType, paper.replacingOccurrences(of: "-", with: "－"), number,
         ([chapter] + secondary.filter { $0 != chapter }).joined(separator: "，")]
    }

    func validate(config: BankConfig) throws {
        let unsafe = CharacterSet(charactersIn: #"<>:"/\|?*{}%#$^~&[]"#).union(.controlCharacters)
        guard year.range(of: #"^[0-9]{4}$"#, options: .regularExpression) != nil,
              Self.paperTypes[paperType] != nil, !paper.trimmingCharacters(in: .whitespaces).isEmpty,
              paper.rangeOfCharacter(from: unsafe) == nil, paper.count <= 120,
              number.range(of: #"^[0-9]+$"#, options: .regularExpression) != nil,
              kind.isEmpty || config.questionTypes.contains(kind),
              tags.rangeOfCharacter(from: .controlCharacters) == nil else { throw BankError.invalidSource }
        guard secondary.allSatisfy(config.chapters.contains) else { throw BankError.unknownChapter }
    }
}

extension BankConfig {
    var questionTypes: [String] {
        subject == "math" ? ["单项选择题", "多项选择题", "填空题", "解答题"] : ["单项选择题", "多项选择题", "实验题", "计算题"]
    }
}

struct BankQuestion: Identifiable, Codable, Equatable {
    var id = UUID()
    var chapter: String
    var prompt = ""
    var answer = ""
    var solution = ""
    var source: QuestionSource?
    var images: [BankImage] = []
    var createdAt = Date()
    var updatedAt = Date()
}

enum BankError: LocalizedError {
    case invalidConfig, wrongSubject, unsupportedFormat, duplicateID
    case missingPrompt, unknownChapter, unreadableImage, emptySelection, oversizedRecord, invalidSource

    var errorDescription: String? {
        switch self {
        case .invalidConfig: return "缺少有效的学科配置，请重新安装对应学科的应用。"
        case .wrongSubject: return "备份的学科与当前题库不同，请在对应学科的应用中导入。"
        case .unsupportedFormat: return "备份不完整，或格式、版本无法识别。"
        case .duplicateID: return "备份中有重复或冲突的编号。"
        case .missingPrompt: return "请填写题干，或添加至少一张题图。"
        case .unknownChapter: return "知识板块不在本学科目录内。"
        case .invalidSource: return "请核对四位年份、试卷类别、试卷名称、数字题号与本学科题型。"
        case .unreadableImage: return "题图缺失、损坏或内容校验失败。"
        case .emptySelection: return "请先选择要组卷的题目。"
        case .oversizedRecord: return "单道题的文字与题图目录超过 4 MiB，请缩短文字或拆题。"
        }
    }
}

@MainActor
final class BankStore: ObservableObject {
    private struct Library: Codable {
        let version: Int
        let subject: String
        let questions: [BankQuestion]
    }

    let config: BankConfig
    @Published private(set) var questions: [BankQuestion] = []
    private let directory: URL
    private let assets: URL
    private let drafts: URL
    private let file: URL
    private let fm = FileManager.default

    convenience init() throws { try self.init(config: BankConfig.bundled()) }

    init(config: BankConfig, directory: URL? = nil) throws {
        guard ["math", "physics", "chemistry"].contains(config.subject),
              !config.displayName.isEmpty, config.chapters.contains("未分类"),
              Set(config.chapters).count == config.chapters.count else { throw BankError.invalidConfig }
        self.config = config
        let base = try directory ?? FileManager.default.url(
            for: .applicationSupportDirectory, in: .userDomainMask, appropriateFor: nil, create: true
        )
        self.directory = base.appendingPathComponent(config.subject, isDirectory: true)
        self.assets = self.directory.appendingPathComponent("images", isDirectory: true)
        self.file = self.directory.appendingPathComponent("bank.json")
        self.drafts = self.directory.appendingPathComponent("staging", isDirectory: true)
        try fm.createDirectory(at: assets, withIntermediateDirectories: true)
        if fm.fileExists(atPath: file.path) {
            let library = try JSONDecoder().decode(Library.self, from: Data(contentsOf: file))
            guard library.version == 1, library.subject == config.subject else { throw BankError.unsupportedFormat }
            var ids = Set<UUID>()
            for value in library.questions {
                guard ids.insert(value.id).inserted else { throw BankError.duplicateID }
                try validate(value)
            }
            questions = library.questions
        }
        // The app has one store for all its windows. Interrupted editor/import operations are disposable.
        if fm.fileExists(atPath: drafts.path) { try fm.removeItem(at: drafts) }
        try fm.createDirectory(at: drafts, withIntermediateDirectories: true)
        removeUnusedAssets()
    }

    private func validate(_ value: BankQuestion) throws {
        guard config.chapters.contains(value.chapter) else { throw BankError.unknownChapter }
        try value.source?.validate(config: config)
        guard !value.prompt.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !value.images.isEmpty else {
            throw BankError.missingPrompt
        }
        guard value.images.allSatisfy({ $0.byteCount > 0 && $0.sha256.count == 64 }) else { throw BankError.unreadableImage }
    }

    private func stage(_ writer: (URL) throws -> Void) throws -> BankImage {
        let id = UUID()
        let url = drafts.appendingPathComponent(id.uuidString)
        do {
            try writer(url)
            guard Self.thumbnail(file: url, size: 16) != nil else { throw BankError.unreadableImage }
            let info = try Self.imageInfo(at: url, id: id)
            return info
        } catch {
            try? fm.removeItem(at: url)
            throw error
        }
    }

    func stageImage(_ data: Data) throws -> BankImage {
        try stage { try data.write(to: $0) }
    }

    func stageImage(file: URL) throws -> BankImage {
        try stage { try fm.copyItem(at: file, to: $0) }
    }

    func discardStaged(_ images: [BankImage]) {
        for image in images { try? fm.removeItem(at: drafts.appendingPathComponent(image.id.uuidString)) }
    }

    private func originalURL(_ image: BankImage) -> URL { assets.appendingPathComponent(image.id.uuidString) }

    func imageURL(_ image: BankImage) -> URL {
        let original = originalURL(image)
        return fm.fileExists(atPath: original.path) ? original : drafts.appendingPathComponent(image.id.uuidString)
    }

    func thumbnail(_ image: BankImage, maxPixelSize: Int) -> UIImage? {
        Self.thumbnail(file: imageURL(image), size: maxPixelSize)
    }

    static func thumbnail(file: URL, size: Int) -> UIImage? {
        let options: [CFString: Any] = [
            kCGImageSourceCreateThumbnailFromImageAlways: true, kCGImageSourceCreateThumbnailWithTransform: true,
            kCGImageSourceThumbnailMaxPixelSize: max(1, min(size, 2400)), kCGImageSourceShouldCacheImmediately: true
        ]
        guard let source = CGImageSourceCreateWithURL(file as CFURL, [kCGImageSourceShouldCache: false] as CFDictionary),
              let cg = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) else { return nil }
        return UIImage(cgImage: cg)
    }

    static func imageInfo(at url: URL, id: UUID) throws -> BankImage {
        let handle = try FileHandle(forReadingFrom: url)
        defer { try? handle.close() }
        var hash = SHA256()
        var bytes = 0
        while let piece = try autoreleasepool(invoking: { try handle.read(upToCount: 64 * 1024) }), !piece.isEmpty {
            hash.update(data: piece)
            bytes += piece.count
        }
        return BankImage(id: id, byteCount: bytes, sha256: hash.finalize().map { String(format: "%02x", $0) }.joined())
    }

    func save(_ question: BankQuestion) throws {
        try validate(question)
        // Backups use bounded records for metadata and separate records for photo chunks.
        try BankBackup.checkQuestionSize(question)
        var next = questions
        var value = question
        let now = Date()
        if let i = next.firstIndex(where: { $0.id == value.id }) {
            value.createdAt = next[i].createdAt
            value.updatedAt = max(now, next[i].updatedAt.addingTimeInterval(0.001))
            next[i] = value
        } else {
            value.createdAt = now
            value.updatedAt = now
            next.append(value)
        }
        try persist(next, incoming: value.images, staging: drafts)
    }

    func delete(ids: Set<UUID>) throws {
        let next = questions.filter { !ids.contains($0.id) }
        if next.count != questions.count { try persist(next, incoming: [], staging: drafts) }
    }

    func exportJSON(to destination: URL) throws {
        try BankBackup.write(questions: questions, subject: config.subject, to: destination, originalURL: originalURL)
    }

    @discardableResult
    func importJSON(from source: URL) throws -> Int {
        let staging = drafts.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try fm.createDirectory(at: staging, withIntermediateDirectories: false)
        defer { try? fm.removeItem(at: staging) }
        let incoming = try BankBackup.read(from: source, subject: config.subject, into: staging)
        var next = questions
        var positions = Dictionary(uniqueKeysWithValues: next.enumerated().map { ($0.element.id, $0.offset) })
        var changed = 0
        var images: [BankImage] = []
        for value in incoming {
            try validate(value)
            if let i = positions[value.id] {
                guard value.updatedAt > next[i].updatedAt else { continue }
                next[i] = value
            } else {
                positions[value.id] = next.count
                next.append(value)
            }
            images.append(contentsOf: value.images)
            changed += 1
        }
        if changed > 0 { try persist(next, incoming: images, staging: staging) }
        return changed
    }

    private func persist(_ next: [BankQuestion], incoming: [BankImage], staging: URL) throws {
        let existing = Set(questions.flatMap(\.images))
        var checked = Set<BankImage>()
        var installed: [URL] = []
        do {
            for image in incoming where checked.insert(image).inserted {
                let target = originalURL(image)
                if fm.fileExists(atPath: target.path) {
                    if !existing.contains(image) {
                        guard try Self.imageInfo(at: target, id: image.id) == image else { throw BankError.duplicateID }
                    }
                } else {
                    try fm.copyItem(at: staging.appendingPathComponent(image.id.uuidString), to: target)
                    installed.append(target)
                }
            }
            let library = Library(version: 1, subject: config.subject, questions: next)
            try JSONEncoder().encode(library).write(to: file, options: .atomic)
        } catch {
            for url in installed { try? fm.removeItem(at: url) }
            throw error
        }
        questions = next
        if staging == drafts { discardStaged(incoming) }
        removeUnusedAssets()
    }

    private func removeUnusedAssets() {
        let names = Set(questions.flatMap(\.images).map(\.id.uuidString))
        guard let urls = try? fm.contentsOfDirectory(at: assets, includingPropertiesForKeys: nil) else { return }
        for url in urls where !names.contains(url.lastPathComponent) { try? fm.removeItem(at: url) }
    }
}
