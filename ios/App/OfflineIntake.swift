import Foundation
import ImageIO
import PDFKit
import UIKit
import Vision

enum OfflineIntake {
    enum IntakeError: LocalizedError {
        case unreadable, noText, tooLarge
        var errorDescription: String? {
            switch self {
            case .unreadable: return "无法读取所选文件。请确认文件已下载到 iPad，且 PDF 可以打开。"
            case .noText: return "没有识别到文字。可以保留原图并手动录入题干。"
            case .tooLarge: return "请选取需要的题目页或较短的文本，再导入单题编辑器。"
            }
        }
    }

    static func recognize(file: URL) async throws -> String {
        let worker = Task.detached(priority: .userInitiated) {
            let scoped = file.startAccessingSecurityScopedResource()
            defer { if scoped { file.stopAccessingSecurityScopedResource() } }
            let text: String
            switch file.pathExtension.lowercased() {
            case "pdf":
                guard let doc = PDFDocument(url: file), !doc.isLocked else { throw IntakeError.unreadable }
                var result = ""
                for index in 0..<doc.pageCount {
                    try Task.checkCancellation()
                    let part: String = try autoreleasepool {
                        guard let page = doc.page(at: index) else { throw IntakeError.unreadable }
                        if let raw = page.string, !raw.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty {
                            return raw
                        }
                        let size = page.bounds(for: .cropBox).size
                        let scale = min(2048 / max(size.width, size.height, 1), 3)
                        let target = CGSize(width: max(1, size.width * scale), height: max(1, size.height * scale))
                        guard let image = page.thumbnail(of: target, for: .cropBox).cgImage else {
                            throw IntakeError.unreadable
                        }
                        return try recognizeImage(image)
                    }
                    let hasText = !part.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty
                    result += (hasText ? part : "〔第 \(index + 1) 页未识别到文字，请对照原页〕") + "\n"
                    if result.utf8.count > 2_000_000 { throw IntakeError.tooLarge }
                }
                text = result
            case "tex", "txt":
                if (try file.resourceValues(forKeys: [.fileSizeKey]).fileSize ?? 0) > 2_000_000 {
                    throw IntakeError.tooLarge
                }
                text = try String(contentsOf: file, encoding: .utf8)
            default:
                let options: [CFString: Any] = [kCGImageSourceCreateThumbnailFromImageAlways: true,
                    kCGImageSourceCreateThumbnailWithTransform: true, kCGImageSourceThumbnailMaxPixelSize: 3000]
                guard let source = CGImageSourceCreateWithURL(file as CFURL, nil),
                      let image = CGImageSourceCreateThumbnailAtIndex(source, 0, options as CFDictionary) else {
                    throw IntakeError.unreadable
                }
                text = try recognizeImage(image)
            }
            let trimmed = text.trimmingCharacters(in: .whitespacesAndNewlines)
            guard !trimmed.isEmpty else { throw IntakeError.noText }
            return text
        }
        return try await withTaskCancellationHandler(operation: { try await worker.value },
                                                     onCancel: { worker.cancel() })
    }

    private static func recognizeImage(_ image: CGImage) throws -> String {
        let request = VNRecognizeTextRequest()
        request.recognitionLevel = .accurate
        request.recognitionLanguages = ["zh-Hans", "en-US"]
        request.usesLanguageCorrection = true
        try VNImageRequestHandler(cgImage: image, options: [:]).perform([request])
        return (request.results ?? []).compactMap { $0.topCandidates(1).first?.string }.joined(separator: "\n")
    }

    static func tex(prompt: String, answer: String, solution: String, chapter: String = "未分类",
                    source: QuestionSource? = nil) -> String {
        let fields = source?.fields(chapter: chapter) ?? ["待填写", "M", "待填写", "1", chapter]
        var labels = [String]()
        if let source {
            if !source.kind.isEmpty { labels.append("% 题型: " + source.kind) }
            if !source.tags.isEmpty { labels.append("% 标签: " + source.tags) }
        }
        let prefix = labels.isEmpty ? "" : "% === Begin Label Data ===\n" + labels.joined(separator: "\n") + "\n% === End  Label Data ===\n\n"
        return prefix + """
        \\begin{problem}\(fields.map { "{" + $0 + "}" }.joined())
        \(prompt)
        \\end{problem}
        \\begin{answer}
        \(answer)
        \\end{answer}
        \\begin{solutions}
        \(solution)
        \\end{solutions}
        """
    }

    static func header(from tex: String) -> (source: QuestionSource, chapters: [String])? {
        let text = tex as NSString
        guard let opening = EditorTeXSource.problemOpenings(tex).first else { return nil }
        let start = NSMaxRange(opening)
        let group = #"\s*\{([^{}\r\n]*)\}"#
        guard let regex = try? NSRegularExpression(pattern: Array(repeating: group, count: 5).joined()),
              let match = regex.firstMatch(in: tex, options: .anchored,
                                           range: NSRange(location: start, length: text.length - start)) else { return nil }
        let values = (1...5).map { text.substring(with: match.range(at: $0)).trimmingCharacters(in: .whitespaces) }
        var info = QuestionSource(year: values[0] == "待填写" ? "" : values[0], paperType: values[1],
                                  paper: values[2] == "待填写" ? "" : values[2], number: values[3])
        let prefix = text.substring(to: opening.location)
        let blocks = try? NSRegularExpression(pattern: #"(?ms)^% === (?:Begin Label Data|Meta Data) ===\s*$\n(.*?)^% === End\s+(?:Label Data|Meta) ===[ \t]*$"#)
        if let block = blocks?.matches(in: prefix, range: NSRange(prefix.startIndex..., in: prefix)).last {
            for line in (prefix as NSString).substring(with: block.range(at: 1)).components(separatedBy: .newlines) {
                if line.hasPrefix("% 题型:") { info.kind = String(line.dropFirst(5)).trimmingCharacters(in: .whitespaces) }
                if line.hasPrefix("% 标签:") { info.tags = String(line.dropFirst(5)).trimmingCharacters(in: .whitespaces) }
            }
        }
        return (info, values[4].split { $0 == "，" || $0 == "," }.map { $0.trimmingCharacters(in: .whitespaces) })
    }

    static func fields(from tex: String) -> (prompt: String, answer: String, solution: String) {
        let opening = EditorTeXSource.problemOpenings(tex).first
        let body = opening.map { (tex as NSString).substring(from: $0.location) } ?? tex
        func sections(_ env: String, header: String = "", method: Bool = false) -> [String] {
            let pattern = #"\\begin\{"# + env + #"\}"# + header + #"(.*?)\\end\{"# + env + #"\}"#
            guard let regex = try? NSRegularExpression(pattern: pattern, options: .dotMatchesLineSeparators) else {
                return []
            }
            let source = body as NSString
            return regex.matches(in: body, range: NSRange(location: 0, length: source.length)).map {
                let body = source.substring(with: $0.range(at: method ? 2 : 1)).trimmingCharacters(in: .whitespacesAndNewlines)
                guard method, $0.range(at: 1).location != NSNotFound else { return body }
                return "【" + source.substring(with: $0.range(at: 1)) + "】\n" + body
            }
        }
        let problems = sections("problem", header: #"(?:(?:\s*\{[^{}\n]*\}){5})?"#)
        return (problems.isEmpty ? tex : problems.joined(separator: "\n\n"),
                sections("answer").joined(separator: "\n\n"),
                sections("solutions", header: #"(?:\[([^\]]*)\])?"#, method: true).joined(separator: "\n\n"))
    }
}
