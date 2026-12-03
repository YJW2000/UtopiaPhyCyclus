import CoreTransferable
import PhotosUI
import SwiftUI
import UIKit
import UniformTypeIdentifiers

private struct PickedPhoto: Transferable {
    let url: URL
    static var transferRepresentation: some TransferRepresentation {
        FileRepresentation(importedContentType: .image) { received in
            let url = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
                .appendingPathExtension(received.file.pathExtension)
            try FileManager.default.copyItem(at: received.file, to: url)
            return PickedPhoto(url: url)
        }
    }
}

private enum IntakeKind {
    case image, recognition, text
    var types: [UTType] {
        switch self {
        case .image: return [.image]
        case .recognition: return [.image, .pdf]
        case .text: return [.plainText, UTType(filenameExtension: "tex") ?? .text]
        }
    }
}

enum EditorTeXSource {
    // Ignore comments, escaped control characters and verbatim examples when counting questions.
    static func problemOpenings(_ source: String) -> [NSRange] {
        let pattern = #"%[^\r\n]*|\\\\|\\%|\\verb\*?([^A-Za-z\s]).*?\1|\\begin\{verbatim\*?\}[\s\S]*?\\end\{verbatim\*?\}|\\begin\s*\{\s*(problem)\s*\}"#
        guard let regex = try? NSRegularExpression(pattern: pattern) else { return [] }
        return regex.matches(in: source, range: NSRange(source.startIndex..., in: source))
            .filter { $0.range(at: 2).location != NSNotFound }.map(\.range)
    }

    static func problemCount(_ source: String) -> Int { problemOpenings(source).count }
}

private struct PendingTextImport {
    let text: String
    let isTeX: Bool
}

@MainActor
struct QuestionEditor: View {
    @Environment(\.dismiss) private var dismiss
    let question: BankQuestion
    let store: BankStore
    let onSave: (BankQuestion) throws -> Void
    @State private var draft: BankQuestion
    @State private var photo: PhotosPickerItem?
    @State private var pickFile = false
    @State private var intakeKind = IntakeKind.image
    @State private var staged: [BankImage] = []
    @State private var recognition: Task<Void, Never>?
    @State private var loadingPhoto = false
    @State private var confirmDiscard = false
    @State private var saveConflict = false
    @State private var confirmingSave = false
    @State private var notice: BankNotice?
    @State private var pendingImport: PendingTextImport?

    init(question: BankQuestion, store: BankStore, onSave: @escaping (BankQuestion) throws -> Void) {
        self.question = question
        self.store = store
        self.onSave = onSave
        _draft = State(initialValue: question)
    }

    private var canSave: Bool {
        !loadingPhoto && recognition == nil &&
            (!draft.prompt.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || !draft.images.isEmpty)
    }

    var body: some View {
        NavigationStack {
            Form {
                Section("题目信息") { information }
                Section("题干") {
                    editor("题干", $draft.prompt, id: "questionPrompt", height: 100)
                    Menu {
                        Button("从图片或 PDF 识别文字") { present(.recognition) }
                        Button("导入单题 TeX 或文本") { present(.text) }
                    } label: { Label("导入题文", systemImage: "text.viewfinder") }
                    .disabled(recognition != nil)
                    .accessibilityIdentifier("intakeQuestion")
                    .confirmationDialog(pendingImport?.isTeX == true ? "怎样录入这道 TeX 题？" : "将此 PDF 作为一道题录入？",
                                        isPresented: Binding(get: { pendingImport != nil },
                                                             set: { if !$0 { pendingImport = nil } }),
                                        titleVisibility: .visible, presenting: pendingImport) { source in
                        if source.isTeX {
                            Button("按题干、答案和解析填入") {
                                let fields = OfflineIntake.fields(from: source.text)
                                if let header = OfflineIntake.header(from: source.text) {
                                    var info = header.source
                                    let known = header.chapters.filter(store.config.chapters.contains)
                                    if let first = known.first { draft.chapter = first }
                                    info.secondary = Array(known.dropFirst())
                                    draft.source = info
                                    let unknown = header.chapters.filter { !known.contains($0) }
                                    if !unknown.isEmpty {
                                        notice = BankNotice(message: "请核对当前学科目录中缺少的知识板块：" + unknown.joined(separator: "，"))
                                    }
                                }
                                draft.prompt = appended(draft.prompt, fields.prompt)
                                draft.answer = appended(draft.answer, fields.answer)
                                draft.solution = appended(draft.solution, fields.solution)
                            }
                            Button("保留完整源码到题干") { draft.prompt = appended(draft.prompt, source.text) }
                        } else {
                            Button("追加所有页面的文字") { draft.prompt = appended(draft.prompt, source.text) }
                        }
                        Button("取消", role: .cancel) {}
                    } message: { source in
                        Text(source.isTeX
                             ? "分栏填入会提取题目环境。保留源码会同时保留导言、自定义宏和 TikZ。引用的外部图片请在“题图”中添加。"
                             : "识别结果按页连续追加到当前题干。整份试卷请先拆出单题页。图形和公式请对照原页复核，可在“题图”中添加截图。")
                    }
                    if recognition != nil { ProgressView("正在本机处理题文") }
                }
                Section("题图") {
                    ForEach(Array(draft.images.enumerated()), id: \.element.id) { index, image in
                        HStack {
                            AttachmentPreview(store: store, image: image, pixels: 160)
                                .frame(width: 64, height: 56)
                                .accessibilityHidden(true)
                            Text("题图 \(index + 1)").font(.subheadline)
                            Spacer()
                            Button { importText(store.imageURL(image), splitFields: false) } label: {
                                Image(systemName: "text.viewfinder").frame(minWidth: 44, minHeight: 44)
                            }
                            .buttonStyle(.borderless)
                            .disabled(recognition != nil)
                            .accessibilityLabel("识别题图 \(index + 1) 的文字")
                            Button(role: .destructive) { draft.images.removeAll { $0.id == image.id } } label: {
                                Image(systemName: "trash").frame(minWidth: 44, minHeight: 44)
                            }
                            .buttonStyle(.borderless)
                            .accessibilityLabel("移除题图 \(index + 1)")
                        }
                    }
                    PhotosPicker(selection: $photo, matching: .images) {
                        Label("从照片选择", systemImage: "photo.on.rectangle")
                    }
                    .disabled(loadingPhoto)
                    .accessibilityIdentifier("attachPhoto")
                    Button { present(.image) } label: {
                        Label("从文件添加图片", systemImage: "folder")
                    }
                    .disabled(loadingPhoto)
                    .accessibilityIdentifier("attachImageFile")
                    if loadingPhoto { ProgressView("正在载入照片") }
                }
                Section("答案") { editor("答案", $draft.answer, id: "questionAnswer", height: 68) }
                Section("解析") { editor("解析", $draft.solution, id: "questionSolution", height: 100) }
            }
            .navigationTitle("编辑题目")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("取消") {
                        if draft == question { closeEditor() } else { confirmDiscard = true }
                    }
                    .confirmationDialog("放弃本次修改？", isPresented: $confirmDiscard, titleVisibility: .visible) {
                        Button("放弃修改", role: .destructive) { closeEditor() }
                        Button("继续编辑", role: .cancel) {}
                    }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button("保存") {
                        do {
                            try draft.source?.validate(config: store.config)
                            confirmingSave = true
                        } catch { notice = BankNotice(message: error.localizedDescription) }
                    }
                    .disabled(!canSave)
                    .accessibilityIdentifier("saveQuestion")
                }
            }
        }
        .interactiveDismissDisabled(draft != question || !staged.isEmpty || loadingPhoto || recognition != nil)
        .fileImporter(isPresented: $pickFile, allowedContentTypes: intakeKind.types,
                      allowsMultipleSelection: intakeKind == .image) { result in
            do {
                let urls = try result.get()
                if intakeKind == .image {
                    for url in urls {
                        let image = try withPickedFile(url) { try store.stageImage(file: $0) }
                        staged.append(image)
                        draft.images.append(image)
                    }
                } else if let url = urls.first {
                    importText(url, splitFields: intakeKind == .text)
                }
            } catch { notice = BankNotice(message: error.localizedDescription) }
        }
        .task(id: photo) {
            guard let item = photo else { return }
            loadingPhoto = true
            defer { loadingPhoto = false }
            do {
                guard let picked = try await item.loadTransferable(type: PickedPhoto.self) else {
                    throw CocoaError(.fileReadCorruptFile)
                }
                defer { try? FileManager.default.removeItem(at: picked.url) }
                try Task.checkCancellation()
                let image = try store.stageImage(file: picked.url)
                staged.append(image)
                draft.images.append(image)
                photo = nil
            } catch is CancellationError {
                return
            } catch {
                photo = nil
                notice = BankNotice(message: error.localizedDescription)
            }
        }
        .alert(store.questions.contains { $0.id == draft.id } ? "确认保存原题" : "确认录入题目", isPresented: $confirmingSave) {
            Button("返回编辑", role: .cancel) {}
            Button("确认保存") { save(draft) }.accessibilityIdentifier("confirmSaveQuestion")
        } message: { Text(saveSummary) }
        .alert(item: $notice) { Alert(title: Text("编辑题目"), message: Text($0.message)) }
        .alert("原题已更新或删除", isPresented: $saveConflict) {
            Button("另存为新题") {
                var copy = draft
                copy.id = UUID()
                save(copy)
            }
            Button("返回编辑", role: .cancel) {}
        } message: { Text("可将本窗口的草稿保存为新题，保留其他窗口中的修改。") }
    }

    private func editor(_ label: String, _ binding: Binding<String>, id: String, height: CGFloat) -> some View {
        TextEditor(text: binding)
            .frame(minHeight: height)
            .autocorrectionDisabled()
            .accessibilityLabel(label)
            .accessibilityIdentifier(id)
    }

    private var saveSummary: String {
        let fields = draft.source?.fields(chapter: draft.chapter) ?? ["", "", "", "", draft.chapter]
        let labels = ["年份", "试卷类别", "试卷名称", "原卷题号", "知识板块", "题型", "标签"]
        let values = fields + [draft.source?.kind ?? "", draft.source?.tags ?? ""]
        return zip(labels, values).map { label, value in
            "\(label)　\(value.isEmpty ? "未填写" : value)"
        }.joined(separator: "\n")
    }

    private func sourceField(_ key: WritableKeyPath<QuestionSource, String>) -> Binding<String> {
        Binding(get: { (draft.source ?? QuestionSource())[keyPath: key] }, set: { value in
            var source = draft.source ?? QuestionSource()
            source[keyPath: key] = value
            draft.source = source == QuestionSource() ? nil : source
        })
    }

    @ViewBuilder private var information: some View {
        TextField("年份（四位数字）", text: sourceField(\.year)).keyboardType(.numberPad)
            .accessibilityIdentifier("questionYear")
        Picker("试卷类别", selection: sourceField(\.paperType)) {
            ForEach(QuestionSource.paperTypes.keys.sorted(), id: \.self) { code in
                Text("\(code)（\(QuestionSource.paperTypes[code] ?? code)）").tag(code)
            }
        }
        TextField("试卷名称", text: sourceField(\.paper)).accessibilityIdentifier("questionPaper")
        TextField("原卷题号", text: sourceField(\.number)).keyboardType(.numberPad)
            .accessibilityIdentifier("questionNumber")
        Picker("主知识板块", selection: $draft.chapter) {
            ForEach(store.config.chapters, id: \.self) { Text($0).tag($0) }
        }.accessibilityIdentifier("questionChapter")
        DisclosureGroup("更多题目信息") {
            Menu("其他知识板块") {
                ForEach(store.config.chapters.filter { $0 != draft.chapter }, id: \.self) { chapter in
                    Button {
                        var source = draft.source ?? QuestionSource()
                        if source.secondary.contains(chapter) { source.secondary.removeAll { $0 == chapter } }
                        else { source.secondary.append(chapter) }
                        draft.source = source == QuestionSource() ? nil : source
                    } label: {
                        if draft.source?.secondary.contains(chapter) == true { Label(chapter, systemImage: "checkmark") }
                        else { Text(chapter) }
                    }
                }
            }
            if let source = draft.source, !source.secondary.isEmpty { Text(source.secondary.joined(separator: "，")) }
            Picker("题型", selection: sourceField(\.kind)) {
                Text("未指定").tag("")
                ForEach(store.config.questionTypes, id: \.self) { Text($0).tag($0) }
            }
            TextField("标签（用逗号分隔）", text: sourceField(\.tags))
        }
    }

    private func present(_ kind: IntakeKind) {
        intakeKind = kind
        pickFile = true
    }

    private func closeEditor() {
        recognition?.cancel()
        store.discardStaged(staged)
        dismiss()
    }

    private func save(_ value: BankQuestion) {
        do { try onSave(value); closeEditor() }
        catch is DraftConflict { saveConflict = true }
        catch { notice = BankNotice(message: error.localizedDescription) }
    }

    private func importText(_ url: URL, splitFields: Bool) {
        recognition = Task { @MainActor in
            let scoped = url.startAccessingSecurityScopedResource()
            defer {
                if scoped { url.stopAccessingSecurityScopedResource() }
                recognition = nil
            }
            do {
                let text = try await OfflineIntake.recognize(file: url)
                try Task.checkCancellation()
                if splitFields && url.pathExtension.lowercased() == "tex" {
                    let count = EditorTeXSource.problemCount(text)
                    if count > 1 {
                        notice = BankNotice(message: "此文件含 \(count) 个 problem 题目环境。请把每题的 problem、answer 和 solutions 保存到独立 TeX 文件后逐题导入。当前草稿已保留。")
                    } else if count == 1 {
                        pendingImport = PendingTextImport(text: text, isTeX: true)
                    } else {
                        draft.prompt = appended(draft.prompt, text)
                    }
                } else if url.pathExtension.lowercased() == "pdf" {
                    pendingImport = PendingTextImport(text: text, isTeX: false)
                } else { draft.prompt = appended(draft.prompt, text) }
            } catch is CancellationError { return }
            catch { notice = BankNotice(message: error.localizedDescription) }
        }
    }

    private func appended(_ current: String, _ incoming: String) -> String {
        guard !incoming.isEmpty else { return current }
        return current.isEmpty ? incoming : current + "\n\n" + incoming
    }
}

struct AttachmentPreview: View {
    let store: BankStore
    let image: BankImage
    let pixels: Int
    @State private var preview: UIImage?
    var body: some View {
        Group {
            if let preview {
                Image(uiImage: preview).resizable().scaledToFit()
            } else { Image(systemName: "photo").foregroundStyle(.secondary) }
        }
        .onAppear { preview = store.thumbnail(image, maxPixelSize: pixels) }
        .onDisappear { preview = nil }
    }
}
