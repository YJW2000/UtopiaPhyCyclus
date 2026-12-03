import UIKit
import CoreText

enum LocalPaper {
    @MainActor
    static func writePDF(to destination: URL, questions: [BankQuestion], title: String,
                         includeAnswers: Bool, store: BankStore) throws {
        guard !questions.isEmpty else { throw BankError.emptySelection }
        let bounds = CGRect(x: 0, y: 0, width: 595.28, height: 841.89)
        let format = UIGraphicsPDFRendererFormat()
        format.documentInfo = [kCGPDFContextTitle as String: title]
        let renderer = UIGraphicsPDFRenderer(bounds: bounds, format: format)
        let temporary = destination.deletingLastPathComponent().appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: temporary) }
        var failed = false
        try renderer.writePDF(to: temporary) { context in
            let page = PaperLayout(context: context, bounds: bounds, title: title)
            page.newPage()
            page.text(title, size: 25, weight: .bold)
            for (index, question) in questions.enumerated() {
                page.heading("第 \(index + 1) 题　\(question.chapter)")
                if let source = question.source {
                    page.text("【\(source.year) \(source.paper)，\(source.number)】", size: 11)
                }
                page.text(question.prompt)
                for item in question.images {
                    let drawn = autoreleasepool {
                        guard let image = store.thumbnail(item, maxPixelSize: 1500) else { return false }
                        page.image(image)
                        return true
                    }
                    if !drawn { failed = true; return }
                }
            }
            if includeAnswers {
                page.newPage()
                page.text("参考答案与解析", size: 25, weight: .bold)
                for (index, question) in questions.enumerated() {
                    page.heading("第 \(index + 1) 题")
                    page.text("答案　" + (question.answer.isEmpty ? "未填写" : question.answer))
                    if !question.solution.isEmpty { page.text("解析　" + question.solution) }
                }
            }
        }
        if failed { throw BankError.unreadableImage }
        let fm = FileManager.default
        if fm.fileExists(atPath: destination.path) {
            _ = try fm.replaceItemAt(destination, withItemAt: temporary)
        } else {
            try fm.moveItem(at: temporary, to: destination)
        }
    }
}

@MainActor
private final class PaperLayout {
    private let context: UIGraphicsPDFRendererContext
    private let bounds: CGRect
    private let title: String
    private let ink = UIColor(red: 0.15, green: 0.14, blue: 0.12, alpha: 1)
    private let terra = UIColor(red: 0.62, green: 0.32, blue: 0.23, alpha: 1)
    private let margin: CGFloat = 45
    private var page = 0
    private var y: CGFloat = 0
    private var width: CGFloat { bounds.width - 2 * margin }
    private var bottom: CGFloat { bounds.height - 50 }

    init(context: UIGraphicsPDFRendererContext, bounds: CGRect, title: String) {
        self.context = context
        self.bounds = bounds
        self.title = title
    }

    func newPage() {
        context.beginPage()
        page += 1
        y = 58
        let graphics = context.cgContext
        graphics.setFillColor(UIColor(red: 0.994, green: 0.988, blue: 0.975, alpha: 1).cgColor)
        graphics.fill(bounds)
        graphics.setStrokeColor(terra.cgColor)
        graphics.setLineWidth(0.5)
        graphics.move(to: CGPoint(x: margin, y: y - 12))
        graphics.addLine(to: CGPoint(x: margin + width, y: y - 12))
        graphics.strokePath()
        let style = NSMutableParagraphStyle()
        style.lineBreakMode = .byTruncatingTail
        let attributes: [NSAttributedString.Key: Any] = [
            .font: UIFont.systemFont(ofSize: 10), .foregroundColor: UIColor.darkGray, .paragraphStyle: style
        ]
        (title as NSString).draw(in: CGRect(x: margin, y: 27, width: width, height: 15),
                                 withAttributes: attributes)
        ("第 \(page) 页" as NSString).draw(at: CGPoint(x: margin, y: bottom + 16), withAttributes: attributes)
    }

    func heading(_ value: String) {
        if bottom - y < 63 { newPage() } else { y += 10 }
        text(value, size: 15, weight: .semibold)
    }

    func text(_ value: String, size: CGFloat = 13, weight: UIFont.Weight = .regular) {
        guard !value.isEmpty else { return }
        let system = UIFont.systemFont(ofSize: size, weight: weight)
        let descriptor = system.fontDescriptor.withDesign(.serif) ?? system.fontDescriptor
        let preferredFont = weight == .regular ? "SourceHanSerifSC-Regular" : "SourceHanSerifSC-Bold"
        let font = UIFont(name: preferredFont, size: size) ?? UIFont(descriptor: descriptor, size: size)
        let string = NSAttributedString(string: value, attributes: [.font: font, .foregroundColor: weight == .regular ? ink : terra])
        let typesetter = CTTypesetterCreateWithAttributedString(string)
        var start = 0
        while start < string.length {
            let count = CTTypesetterSuggestLineBreak(typesetter, start, Double(width))
            let length = max(count, 1)
            let line = CTTypesetterCreateLine(typesetter, CFRange(location: start, length: length))
            var ascent: CGFloat = 0, descent: CGFloat = 0, leading: CGFloat = 0
            _ = CTLineGetTypographicBounds(line, &ascent, &descent, &leading)
            let height = max(font.lineHeight, ascent + descent + leading) + 4
            if y + height > bottom { newPage() }
            let cg = context.cgContext
            cg.saveGState()
            cg.translateBy(x: margin, y: y + max(ascent, font.ascender))
            cg.scaleBy(x: 1, y: -1)
            cg.textMatrix = .identity
            cg.textPosition = .zero
            CTLineDraw(line, cg)
            cg.restoreGState()
            start += length
            y += height
        }
        y += 3
    }

    func image(_ image: UIImage) {
        let scale = min(1, width / image.size.width, (bottom - 75) / image.size.height)
        let height = image.size.height * scale
        if y + height > bottom { newPage() }
        image.draw(in: CGRect(x: margin, y: y, width: image.size.width * scale, height: height))
        y += height + 8
    }
}
