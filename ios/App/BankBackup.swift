import Foundation

// A portable JSON array of independent records. Images are split into 48 KiB blocks before base64 encoding.
@MainActor
enum BankBackup {
    private static let blockSize = 48 * 1024
    private static let maximumRecord = 4 * 1024 * 1024

    private struct Record: Codable {
        var kind: String
        var version: Int? = nil
        var subject: String? = nil
        var question: BankQuestion? = nil
        var image: BankImage? = nil
        var bytes: Data? = nil
    }

    static func checkQuestionSize(_ question: BankQuestion) throws {
        guard try JSONEncoder().encode(Record(kind: "question", question: question)).count < maximumRecord else {
            throw BankError.oversizedRecord
        }
    }

    static func write(questions: [BankQuestion], subject: String, to url: URL,
                      originalURL: (BankImage) -> URL) throws {
        let fm = FileManager.default
        let temp = url.deletingLastPathComponent().appendingPathComponent(UUID().uuidString)
        guard fm.createFile(atPath: temp.path, contents: nil) else { throw CocoaError(.fileWriteUnknown) }
        defer { try? fm.removeItem(at: temp) }
        let output = try FileHandle(forWritingTo: temp)
        defer { try? output.close() }
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.withoutEscapingSlashes]
        var first = true
        func append(_ value: Record) throws {
            let data = try encoder.encode(value)
            guard data.count < maximumRecord else { throw BankError.oversizedRecord }
            try output.write(contentsOf: Data((first ? "[\n" : ",\n").utf8))
            try output.write(contentsOf: data)
            first = false
        }
        try append(Record(kind: "bank", version: 1, subject: subject))
        for question in questions { try append(Record(kind: "question", question: question)) }
        var seen = Set<UUID>()
        for question in questions {
            for image in question.images where seen.insert(image.id).inserted {
                try append(Record(kind: "image", image: image))
                let input = try FileHandle(forReadingFrom: originalURL(image))
                defer { try? input.close() }
                var count = 0
                while let block = try autoreleasepool(invoking: { try input.read(upToCount: blockSize) }), !block.isEmpty {
                    try autoreleasepool { try append(Record(kind: "bytes", bytes: block)) }
                    count += block.count
                }
                guard count == image.byteCount else { throw BankError.unreadableImage }
            }
        }
        try output.write(contentsOf: Data("\n]\n".utf8))
        try output.close()
        if fm.fileExists(atPath: url.path) {
            _ = try fm.replaceItemAt(url, withItemAt: temp)
        } else {
            try fm.moveItem(at: temp, to: url)
        }
    }

    static func read(from url: URL, subject: String, into staging: URL) throws -> [BankQuestion] {
        var header = false
        var questions: [BankQuestion] = []
        var ids = Set<UUID>()
        var referenced = Set<BankImage>()
        var received = Set<BankImage>()
        var active: BankImage?
        var sink: FileHandle?
        var remaining = 0
        defer { try? sink?.close() }
        let decoder = JSONDecoder()
        try records(in: url) { data in
            let record: Record
            do { record = try decoder.decode(Record.self, from: data) }
            catch { throw BankError.unsupportedFormat }
            if !header {
                guard record.kind == "bank", record.version == 1 else { throw BankError.unsupportedFormat }
                guard record.subject == subject else { throw BankError.wrongSubject }
                header = true
                return
            }
            if let image = active, let writer = sink {
                guard record.kind == "bytes", let bytes = record.bytes, !bytes.isEmpty,
                      bytes.count <= min(remaining, blockSize) else { throw BankError.unreadableImage }
                try writer.write(contentsOf: bytes)
                remaining -= bytes.count
                if remaining == 0 {
                    try writer.close()
                    sink = nil
                    active = nil
                    let url = staging.appendingPathComponent(image.id.uuidString)
                    guard try BankStore.imageInfo(at: url, id: image.id) == image,
                          BankStore.thumbnail(file: url, size: 16) != nil else { throw BankError.unreadableImage }
                    received.insert(image)
                }
                return
            }
            switch record.kind {
            case "question":
                guard let value = record.question else { throw BankError.unsupportedFormat }
                guard ids.insert(value.id).inserted else { throw BankError.duplicateID }
                questions.append(value)
                referenced.formUnion(value.images)
            case "image":
                guard let image = record.image, referenced.contains(image), !received.contains(image), image.byteCount > 0
                else { throw BankError.unreadableImage }
                let url = staging.appendingPathComponent(image.id.uuidString)
                guard !FileManager.default.fileExists(atPath: url.path),
                      FileManager.default.createFile(atPath: url.path, contents: nil) else { throw BankError.duplicateID }
                sink = try FileHandle(forWritingTo: url)
                active = image
                remaining = image.byteCount
            default: throw BankError.unsupportedFormat
            }
        }
        guard header, active == nil, received == referenced else { throw BankError.unsupportedFormat }
        return questions
    }

    // Split top-level objects without loading the array. Nested JSON, whitespace and escaped
    // quotes in question text are valid, including backups reformatted by another JSON tool.
    private static func records(in url: URL, consume: (Data) throws -> Void) throws {
        enum State { case start, first, next, delimiter, done }
        let input = try FileHandle(forReadingFrom: url)
        defer { try? input.close() }
        var state = State.start
        var depth = 0
        var quoted = false, escaped = false
        var pending = Data()
        while let chunk = try autoreleasepool(invoking: { try input.read(upToCount: 64 * 1024) }), !chunk.isEmpty {
            var recordStart = depth > 0 ? chunk.startIndex : nil
            for index in chunk.indices {
                let b = chunk[index]
                if depth > 0 {
                    if escaped { escaped = false }
                    else if quoted && b == 92 { escaped = true }
                    else if b == 34 { quoted.toggle() }
                    else if !quoted && b == 123 { depth += 1 }
                    else if !quoted && b == 125 { depth -= 1 }
                    if depth == 0, let start = recordStart {
                        pending.append(contentsOf: chunk[start...index])
                        guard pending.count < maximumRecord else { throw BankError.oversizedRecord }
                        try autoreleasepool { try consume(pending) }
                        pending.removeAll(keepingCapacity: true)
                        recordStart = nil
                        state = .delimiter
                    }
                    continue
                }
                if b == 32 || b == 10 || b == 13 || b == 9 { continue }
                switch (state, b) {
                case (.start, 91): state = .first
                case (.first, 123), (.next, 123):
                    depth = 1
                    recordStart = index
                case (.delimiter, 44): state = .next
                case (.first, 93), (.delimiter, 93): state = .done
                default: throw BankError.unsupportedFormat
                }
            }
            if let start = recordStart { pending.append(contentsOf: chunk[start...]) }
            guard pending.count < maximumRecord else { throw BankError.oversizedRecord }
        }
        guard state == .done, depth == 0 else { throw BankError.unsupportedFormat }
    }
}
