import XCTest
import UIKit
import PDFKit
@testable import UtopiaBank

final class BankTests: XCTestCase {
    private let config = BankConfig(version: "1.2.0", subject: "math", displayName: "高中数学题库", chapters: ["函数", "未分类"])

    private func workspace() throws -> URL {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        addTeardownBlock { try FileManager.default.removeItem(at: root) }
        return root
    }

    func testLatestIPadReleaseMatchesSubjectAssetAndNumericVersion() throws {
        func entry(_ subject: String, _ version: String, _ platform: String = "ipad",
                   prerelease: Bool = false, draft: Bool = false, link: String? = nil) -> [String: Any] {
            let tag = "\(subject)-v\(version)"
            let name = "Utopia-\(subject)-\(version)-\(platform).zip"
            return ["tag_name": tag, "draft": draft, "prerelease": prerelease,
                    "published_at": "2026-12-04T00:00:00Z", "body": "题库更新",
                    "assets": [["state": "uploaded", "name": name,
                                "browser_download_url": link ?? "https://github.com/YJW2000/UtopiaPhyCyclus/releases/download/\(tag)/\(name)"]]]
        }
        let entries = [entry("math", "1.2.10"), entry("math", "1.2.9"), entry("math", "1.20.0", "windows"),
                       entry("math", "2.0.0", prerelease: true), entry("math", "2.1.0", draft: true),
                       entry("math", "3.2.0", link: "https://example.com/other.zip"),
                       entry("math", "1.02.99"), entry("physics", "3.0.0"), entry("chemistry", "4.0.0")]
        let data = try JSONSerialization.data(withJSONObject: entries)
        let release = try XCTUnwrap(BankReleaseFeed.newest(in: data, subject: "math"))
        XCTAssertEqual(release.version, "1.2.10")
        XCTAssertEqual(release.notes, "题库更新")
        XCTAssertEqual(try BankReleaseFeed.newest(in: data, subject: "physics")?.version, "3.0.0")
        XCTAssertEqual(try BankReleaseFeed.newest(in: data, subject: "chemistry")?.version, "4.0.0")
        XCTAssertThrowsError(try BankReleaseFeed.newest(in: data, subject: "unknown"))
        XCTAssertNil(try BankReleaseFeed.newest(in: Data("[]".utf8), subject: "math"))
    }

    @MainActor
    func testUpdatePromptOncePerLaunchAndOfflineRetry() async throws {
        var checks = 0
        let newer = BankRelease(version: "1.2.1", number: try XCTUnwrap(BankVersion("1.2.1")),
                                notes: "", published: Date(), download: URL(fileURLWithPath: "/unused"))
        let updates = BankUpdates { subject in
            XCTAssertEqual(subject, self.config.subject)
            checks += 1
            if checks == 2 { throw URLError(.notConnectedToInternet) }
            return newer
        }
        await updates.check(config, onStartup: true)
        XCTAssertTrue(updates.startupPrompt)
        await updates.check(config, onStartup: true)
        XCTAssertTrue(updates.startupPrompt)
        updates.dismissStartupPrompt()
        await updates.check(config, onStartup: true)
        XCTAssertFalse(updates.startupPrompt)
        XCTAssertEqual(checks, 1)
        await updates.check(config)
        XCTAssertNotNil(updates.error)
        XCTAssertNil(updates.latest)
        await updates.check(config)
        XCTAssertEqual(updates.latest?.version, "1.2.1")
        XCTAssertNil(updates.error)
        XCTAssertFalse(updates.startupPrompt)
        let current = BankConfig(version: "1.2.1", subject: config.subject, displayName: config.displayName, chapters: config.chapters)
        let same = BankUpdates { _ in newer }
        await same.check(current, onStartup: true)
        XCTAssertFalse(same.startupPrompt)
        let alreadyDismissed = BankUpdates { _ in newer }
        alreadyDismissed.dismissStartupPrompt()
        await alreadyDismissed.check(config, onStartup: true)
        XCTAssertFalse(alreadyDismissed.startupPrompt)
        let fresh = BankUpdates { _ in newer }
        await fresh.check(config, onStartup: true)
        XCTAssertTrue(fresh.startupPrompt)
    }

    @MainActor
    func testOpeningNextVersionAndRestoringInFreshContainer() throws {
        let base = try workspace()
        let store = try BankStore(config: config, directory: base)
        let bytes = try imageData()
        let image = try store.stageImage(bytes)
        let question = BankQuestion(chapter: "函数", prompt: "题干", answer: "答案", solution: "解析", images: [image])
        try store.save(question)
        let backup = base.appendingPathComponent("before-update.json")
        try store.exportJSON(to: backup)
        let version = BankConfig(version: "1.2.1", subject: config.subject, displayName: config.displayName, chapters: config.chapters)
        let next = try BankStore(config: version, directory: base)
        XCTAssertEqual(next.questions, store.questions)
        let restored = try BankStore(config: version, directory: try workspace())
        XCTAssertEqual(try restored.importJSON(from: backup), 1)
        XCTAssertEqual(try restored.importJSON(from: backup), 0)
        XCTAssertEqual(restored.questions, store.questions)
        XCTAssertEqual(try Data(contentsOf: restored.imageURL(image)), bytes)
    }

    // Deterministic incompressible grayscale fixture spans more than one JSON attachment block.
    private func imageData(seed: UInt32 = 1, side: Int = 400) throws -> Data {
        var state = seed
        var pixels = [UInt8]()
        pixels.reserveCapacity(side * side)
        for _ in 0..<(side * side) {
            state = state &* 1664525 &+ 1013904223
            pixels.append(UInt8(state >> 24))
        }
        let provider = try XCTUnwrap(CGDataProvider(data: Data(pixels) as CFData))
        let cg = try XCTUnwrap(CGImage(width: side, height: side, bitsPerComponent: 8, bitsPerPixel: 8,
                                      bytesPerRow: side, space: CGColorSpaceCreateDeviceGray(),
                                      bitmapInfo: CGBitmapInfo(rawValue: CGImageAlphaInfo.none.rawValue),
                                      provider: provider, decode: nil, shouldInterpolate: false, intent: .defaultIntent))
        let data = try XCTUnwrap(UIImage(cgImage: cg).pngData())
        XCTAssertGreaterThan(data.count, 48 * 1024)
        return data
    }

    @MainActor
    func testRestartEditingSharedAssetsAndDeletion() throws {
        let base = try workspace()
        let library = try BankStore(config: config, directory: base)
        let bytes = try imageData()
        let image = try library.stageImage(bytes)
        let second = try library.stageImage(imageData(seed: 7))
        let cancelled = try library.stageImage(bytes)
        library.discardStaged([cancelled])
        XCTAssertFalse(FileManager.default.fileExists(atPath: library.imageURL(cancelled).path))
        XCTAssertThrowsError(try library.stageImage(Data([1, 2, 3])))
        let first = BankQuestion(chapter: "函数", images: [image, second])
        try library.save(first)
        try library.save(BankQuestion(chapter: "未分类", prompt: "共用图", images: [image]))
        let disk = try BankStore(config: config, directory: base)
        XCTAssertEqual(disk.questions, library.questions)
        let indexSize = try Data(contentsOf: base.appendingPathComponent("math/bank.json")).count
        XCTAssertLessThan(indexSize, 4 * 1024)
        XCTAssertEqual(try Data(contentsOf: disk.imageURL(image)), bytes)
        XCTAssertEqual(disk.thumbnail(image, maxPixelSize: 64)?.cgImage?.width, 64)
        var edited = try XCTUnwrap(disk.questions.first)
        edited.answer = "解答"
        edited.images.removeLast()
        try disk.save(edited)
        XCTAssertFalse(FileManager.default.fileExists(atPath: disk.imageURL(second).path))
        try disk.delete(ids: [edited.id])
        XCTAssertTrue(FileManager.default.fileExists(atPath: disk.imageURL(image).path))
        try disk.delete(ids: Set(disk.questions.map(\.id)))
        XCTAssertFalse(FileManager.default.fileExists(atPath: disk.imageURL(image).path))
        XCTAssertTrue(try BankStore(config: config, directory: base).questions.isEmpty)
    }

    @MainActor
    func testStreamingRoundTripMergeAndFailedImportIsAtomic() throws {
        let base = try workspace()
        let src = try BankStore(config: config, directory: base.appendingPathComponent("src"))
        let dst = try BankStore(config: config, directory: base.appendingPathComponent("dst"))
        let bytes = try imageData()
        let localFile = base.appendingPathComponent("source.png")
        try bytes.write(to: localFile)
        let photo = try src.stageImage(file: localFile)
        // Include quotes, braces and non-ASCII text spanning multiple decoder read buffers.
        let question = BankQuestion(chapter: "函数", prompt: String(repeating: "题\"{a\\b}\"　", count: 9000), images: [photo])
        try src.save(question)
        let backup = base.appendingPathComponent("backup.json")
        try src.exportJSON(to: backup)
        XCTAssertEqual(try dst.importJSON(from: backup), 1)
        XCTAssertEqual(try dst.importJSON(from: backup), 0)
        XCTAssertEqual(dst.questions, src.questions)
        XCTAssertEqual(try Data(contentsOf: dst.imageURL(photo)), bytes)
        var current = try XCTUnwrap(src.questions.first)
        current.prompt = "新题干"
        try src.save(current)
        try src.exportJSON(to: backup)
        XCTAssertEqual(try dst.importJSON(from: backup), 1)
        let newer = try XCTUnwrap(dst.questions.first)
        XCTAssertEqual(newer.prompt, "新题干")
        var localEdit = newer
        localEdit.prompt = "本地修订"
        try dst.save(localEdit)
        XCTAssertEqual(try dst.importJSON(from: backup), 0)
        let saved = dst.questions
        var frames = try XCTUnwrap(try JSONSerialization.jsonObject(with: Data(contentsOf: backup)) as? [[String: Any]])
        let imageFrame = try XCTUnwrap(frames.lastIndex(where: { ($0["kind"] as? String) == "bytes" }))
        frames[imageFrame]["bytes"] = "////"
        try JSONSerialization.data(withJSONObject: frames).write(to: backup)
        XCTAssertThrowsError(try dst.importJSON(from: backup))
        XCTAssertEqual(dst.questions, saved)
        XCTAssertEqual(try Data(contentsOf: dst.imageURL(photo)), bytes)
        frames[0]["subject"] = "chemistry"
        try JSONSerialization.data(withJSONObject: frames).write(to: backup)
        XCTAssertThrowsError(try dst.importJSON(from: backup))
        XCTAssertEqual(dst.questions, saved)
    }

    @MainActor
    func testOfflinePDFPaginatesImagesAndOptionalAnswerAppendix() throws {
        let base = try workspace()
        let store = try BankStore(config: config, directory: base)
        let image = try store.stageImage(imageData())
        let text = String(repeating: "第一行公式 x + y = 1。\n", count: 80) + "LASTPROMPT"
        try store.save(BankQuestion(chapter: "函数", prompt: text, answer: "KEYANSWER", solution: "METHOD", images: [image]))
        let file = base.appendingPathComponent("paper.pdf")
        XCTAssertThrowsError(try LocalPaper.writePDF(to: file, questions: [], title: "空试卷", includeAnswers: false, store: store))
        try LocalPaper.writePDF(to: file, questions: store.questions, title: "练习", includeAnswers: false, store: store)
        let student = try XCTUnwrap(PDFDocument(url: file))
        XCTAssertGreaterThanOrEqual(student.pageCount, 2)
        XCTAssertTrue(student.string?.contains("LASTPROMPT") == true)
        XCTAssertFalse(student.string?.contains("KEYANSWER") == true)
        try LocalPaper.writePDF(to: file, questions: store.questions, title: "讲义", includeAnswers: true, store: store)
        let teacher = try XCTUnwrap(PDFDocument(url: file))
        XCTAssertTrue(teacher.string?.contains("KEYANSWER") == true)
        XCTAssertTrue(teacher.string?.contains("METHOD") == true)
    }

    func testTexRoundTripAndOptionalSolutionLabels() {
        let prompt = #"求曲线 \(y=x^2\) 在点 A 的切线。"#
        let answer = "斜率为 2。"
        let solution = "先求导数，再代入横坐标。"
        let document = OfflineIntake.tex(prompt: prompt, answer: answer, solution: solution, chapter: "函数")
        let parsed = OfflineIntake.fields(from: document)
        XCTAssertEqual(parsed.prompt, prompt)
        XCTAssertEqual(parsed.answer, answer)
        XCTAssertEqual(parsed.solution, solution)
        let labelled = document.replacingOccurrences(of: #"\begin{solutions}"#, with: #"\begin{solutions}[法一]"#)
            + "\n" + #"\begin{solutions}[法二]构造辅助函数。\end{solutions}"#
        let methods = OfflineIntake.fields(from: labelled).solution
        XCTAssertTrue(methods.contains("【法一】\n" + solution))
        XCTAssertTrue(methods.contains("【法二】\n构造辅助函数。"))
    }

    func testTeXEditorCountsOnlyRealProblemEnvironments() {
        let example = #"""
        % \begin{problem} appears in this comment
        \verb|\begin{problem}|
        """#
        XCTAssertEqual(EditorTeXSource.problemCount(example), 0)
        let pair = #"""
        \begin{problem}第一道题。\end{problem}
        \begin{problem}第二道题。\end{problem}
        """#
        XCTAssertEqual(EditorTeXSource.problemCount(example + "\n" + pair), 2)
    }

    @MainActor
    func testStandardSourceSurvivesEditingBackupAndTeXExport() throws {
        let base = try workspace()
        let store = try BankStore(config: config, directory: base)
        var source = QuestionSource(year: "2025", paperType: "G", paper: "综合卷", number: "15",
                                    secondary: ["未分类"], kind: "填空题", tags: "函数，图像")
        var question = BankQuestion(chapter: "函数", prompt: "求零点。", answer: "0", solution: "代入计算。", source: source)
        try store.save(question)
        source.number = "16"
        question.source = source
        try store.save(question)
        let backup = base.appendingPathComponent("backup.json")
        try store.exportJSON(to: backup)
        let restored = try BankStore(config: config, directory: try workspace())
        _ = try restored.importJSON(from: backup)
        XCTAssertEqual(restored.questions.first?.source, source)

        let tex = OfflineIntake.tex(prompt: question.prompt, answer: question.answer, solution: question.solution,
                                    chapter: question.chapter, source: source)
        let prelude = #"% \begin{problem}{0000}{M}{注释}{1}{无效}"# + "\n"
        XCTAssertTrue(tex.contains(#"\begin{problem}{2025}{G}{综合卷}{16}{函数，未分类}"#))
        let fields = try XCTUnwrap(OfflineIntake.header(from: prelude + tex))
        XCTAssertEqual(fields.source.number, "16")
        XCTAssertEqual(fields.source.kind, "填空题")
        XCTAssertEqual(fields.source.tags, "函数，图像")
        XCTAssertEqual(fields.chapters, ["函数", "未分类"])
        XCTAssertEqual(OfflineIntake.fields(from: prelude + tex).prompt, question.prompt)
        source.year = "25"
        question.source = source
        XCTAssertThrowsError(try restored.save(question))

        // A backup written before the source fields existed still decodes.
        var original = question
        original.source = nil
        let legacy = try JSONEncoder().encode(original)
        XCTAssertNil(try JSONDecoder().decode(BankQuestion.self, from: legacy).source)
    }

    @MainActor
    func testRecognizesSelectableTextInLocalPDF() async throws {
        let base = try workspace()
        let store = try BankStore(config: config, directory: base)
        try store.save(BankQuestion(chapter: "函数", prompt: "OfflineTextProbe2026"))
        let document = base.appendingPathComponent("selectable.pdf")
        try LocalPaper.writePDF(to: document, questions: store.questions, title: "单页练习", includeAnswers: false, store: store)
        let text = try await OfflineIntake.recognize(file: document)
        XCTAssertTrue(text.contains("OfflineTextProbe2026"))
    }

    @MainActor
    func testPhotoBrowsingAndPaperMemoryFootprint() throws {
        let base = try workspace()
        let library = try BankStore(config: config, directory: base)
        for index in 0..<6 {
            let image = try library.stageImage(imageData(seed: UInt32(index + 10), side: 1024))
            try library.save(BankQuestion(chapter: "函数", prompt: "附图 \(index)", images: [image]))
        }
        let metadataURL = base.appendingPathComponent("math/bank.json")
        let metadata = try metadataURL.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? 0
        let originals = library.questions.flatMap(\.images).reduce(0) { $0 + $1.byteCount }
        print("Native iPad storage: \(library.questions.count) questions, \(metadata) metadata bytes, \(originals) original image bytes")
        let paper = base.appendingPathComponent("images.pdf")
        let options = XCTMeasureOptions()
        options.iterationCount = 3
        measure(metrics: [XCTMemoryMetric()], options: options) {
            for _ in 0..<3 {
                for image in library.questions.flatMap(\.images) {
                    autoreleasepool { XCTAssertNotNil(library.thumbnail(image, maxPixelSize: 320)) }
                }
            }
            do {
                try LocalPaper.writePDF(to: paper, questions: library.questions, title: "附图练习",
                                        includeAnswers: false, store: library)
            } catch { XCTFail(error.localizedDescription) }
        }
    }
}
