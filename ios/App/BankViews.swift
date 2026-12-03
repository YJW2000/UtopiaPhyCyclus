import SwiftUI
import UniformTypeIdentifiers
import UIKit

private let accent = Color(red: 0.66, green: 0.30, blue: 0.19)

@MainActor
struct BankHomeView: View {
    @ObservedObject var session: BankSession

    var body: some View {
        Group {
            if let store = session.store {
                LibraryView(store: store, updates: session.updates)
            } else if let startupError = session.errorMessage {
                VStack(spacing: 16) {
                    Image(systemName: "externaldrive.badge.exclamationmark").font(.largeTitle)
                    Text("无法打开本机题库").font(.title2.bold())
                    Text(startupError).foregroundStyle(.secondary)
                    Button("重新打开", action: session.open).buttonStyle(.borderedProminent)
                }
                .padding()
            } else {
                ProgressView("正在打开题库").onAppear(perform: session.open)
            }
        }
        .tint(accent)
    }

}

struct BankNotice: Identifiable {
    let id = UUID()
    let message: String
}

enum DraftConflict: Error { case changedInAnotherWindow }

func withPickedFile<T>(_ url: URL, _ operation: (URL) throws -> T) rethrows -> T {
    let scoped = url.startAccessingSecurityScopedResource()
    defer { if scoped { url.stopAccessingSecurityScopedResource() } }
    return try operation(url)
}

/// Hand a real file to the Files app. Large backups and PDFs need no extra Data copy.
private struct BankExport: Identifiable {
    let id = UUID()
    let url: URL
    init(name: String, ext: String, write: (URL) throws -> Void) throws {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent(id.uuidString, isDirectory: true)
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        let invalid = CharacterSet(charactersIn: "/:\\").union(.controlCharacters)
        let cleaned = name.components(separatedBy: invalid).joined(separator: "_")
            .trimmingCharacters(in: CharacterSet(charactersIn: ".").union(.whitespacesAndNewlines))
        var filename = cleaned
        while filename.utf8.count + ext.utf8.count + 1 > 255 { filename.removeLast() }
        url = folder.appendingPathComponent(filename.isEmpty ? "题库" : filename).appendingPathExtension(ext)
        do { try write(url) }
        catch {
            try? FileManager.default.removeItem(at: folder)
            throw error
        }
    }
}

private struct ExportPicker: UIViewControllerRepresentable {
    let file: BankExport
    let finished: (Bool) -> Void
    final class Coordinator: NSObject, UIDocumentPickerDelegate {
        let file: BankExport
        let finished: (Bool) -> Void
        init(_ parent: ExportPicker) { file = parent.file; finished = parent.finished }
        func documentPicker(_ controller: UIDocumentPickerViewController, didPickDocumentsAt urls: [URL]) { finished(!urls.isEmpty) }
        func documentPickerWasCancelled(_ controller: UIDocumentPickerViewController) { finished(false) }
    }
    func makeCoordinator() -> Coordinator { Coordinator(self) }
    func makeUIViewController(context: Context) -> UIDocumentPickerViewController {
        let picker = UIDocumentPickerViewController(forExporting: [file.url], asCopy: true)
        picker.delegate = context.coordinator
        return picker
    }
    func updateUIViewController(_ controller: UIDocumentPickerViewController, context: Context) {}
    static func dismantleUIViewController(_ controller: UIDocumentPickerViewController, coordinator: Coordinator) {
        try? FileManager.default.removeItem(at: coordinator.file.url.deletingLastPathComponent())
    }
}

@MainActor
private struct LibraryView: View {
    @ObservedObject var store: BankStore
    @ObservedObject var updates: BankUpdates
    @Environment(\.scenePhase) private var scenePhase
    @Environment(\.dynamicTypeSize) private var textSize
    @State private var visibility = NavigationSplitViewVisibility.all
    @State private var search = ""
    @State private var chapter = ""
    @State private var selectedID: UUID?
    @State private var editing: BankQuestion?
    @State private var editingExisting = false
    @State private var deletion: BankQuestion?
    @State private var basket: [UUID] = []
    @State private var showingPaper = false
    @State private var showingUpdates = false
    @State private var importing = false
    @State private var outgoing: BankExport?
    @State private var notice: BankNotice?

    private var canOfferUpdate: Bool {
        scenePhase == .active && updates.startupPrompt && !showingUpdates && editing == nil &&
            !showingPaper && !importing && outgoing == nil && deletion == nil && notice == nil
    }

    private func showUpdates() {
        updates.openedSettings()
        showingUpdates = true
    }

    var chapters: [String] {
        store.config.chapters
    }

    var filtered: [BankQuestion] {
        let words = search.split(whereSeparator: \.isWhitespace).map(String.init)
        return store.questions.filter { question in
            guard chapter.isEmpty || question.chapter == chapter else { return false }
            guard !words.isEmpty else { return true }
            let fields = [question.chapter, question.prompt, question.answer, question.solution,
                          question.source?.kind ?? "", question.source?.tags ?? ""] + (question.source?.fields(chapter: question.chapter) ?? [])
            return words.allSatisfy { term in fields.contains { $0.localizedStandardContains(term) } }
        }.sorted { $0.updatedAt > $1.updatedAt }
    }

    private func addQuestion() {
        let initialChapter = chapter.isEmpty ? (chapters.first ?? "未分类") : chapter
        editingExisting = false
        editing = BankQuestion(chapter: initialChapter)
    }

    private var sidebar: some View {
        let visible = filtered
        return VStack(spacing: 0) {
            HStack {
                Image(systemName: "magnifyingglass").foregroundStyle(.secondary)
                TextField("搜索题干、答案或章节", text: $search)
                    .textInputAutocapitalization(.never)
                    .frame(minHeight: 44)
                    .accessibilityIdentifier("searchQuestions")
                if !search.isEmpty {
                    Button { search = "" } label: {
                        Image(systemName: "xmark.circle.fill").frame(minWidth: 44, minHeight: 44)
                            .contentShape(Rectangle())
                    }
                    .accessibilityLabel("清除搜索")
                }
            }
            .padding(.leading, 10)
            .padding(.trailing, search.isEmpty ? 10 : 0)
            .background(Color(uiColor: .tertiarySystemFill), in: RoundedRectangle(cornerRadius: 10))
            .padding(.horizontal, 12)

            HStack {
                Menu {
                    Picker("章节", selection: $chapter) {
                        Text("全部章节").tag("")
                        ForEach(chapters, id: \.self) { Text($0).tag($0) }
                    }
                } label: {
                    Label(chapter.isEmpty ? "全部章节" : chapter, systemImage: "line.3.horizontal.decrease.circle")
                        .frame(minHeight: 44)
                        .contentShape(Rectangle())
                }
                .accessibilityIdentifier("chapterFilter")
                Spacer()
                Text("\(visible.count) 题").font(.footnote).foregroundStyle(.secondary)
            }
            .padding(.horizontal, 12)

            if visible.isEmpty {
                VStack(spacing: 12) {
                    Spacer()
                    Image(systemName: store.questions.isEmpty ? "books.vertical" : "magnifyingglass")
                        .font(.largeTitle).foregroundStyle(.secondary)
                    Text(store.questions.isEmpty ? "题库中还没有题目" : "没有找到匹配的题目")
                        .font(.headline)
                    if store.questions.isEmpty {
                        Button("录入第一道题", action: addQuestion)
                            .buttonStyle(.borderedProminent).accessibilityIdentifier("createFirstQuestion")
                    } else {
                        Button("清除筛选") { search = ""; chapter = "" }
                    }
                    Spacer()
                }.frame(maxWidth: .infinity)
            } else {
                List(selection: $selectedID) {
                    ForEach(visible) { question in
                        NavigationLink(value: question.id) {
                            VStack(alignment: .leading, spacing: 3) {
                                Text(question.prompt.isEmpty ? "图片题" : question.prompt)
                                    .lineLimit(2).font(.body)
                                HStack {
                                    Text(question.chapter)
                                    if !question.images.isEmpty {
                                        Label("\(question.images.count)", systemImage: "photo")
                                    }
                                    if basket.contains(question.id) {
                                        Label("已选", systemImage: "checkmark")
                                    }
                                }.font(.caption).foregroundStyle(.secondary)
                            }.frame(minHeight: 44, alignment: .leading)
                        }
                        .accessibilityLabel(question.prompt.isEmpty ? "图片题" : question.prompt)
                        .accessibilityValue(question.chapter)
                        .accessibilityIdentifier("questionRow")
                    }
                }.listStyle(.plain)
            }
        }
        .navigationTitle(store.config.displayName)
        .navigationBarTitleDisplayMode(.inline)
        .navigationSplitViewColumnWidth(min: 240, ideal: textSize.isAccessibilitySize ? 340 : 280, max: 460)
        .safeAreaInset(edge: .bottom, spacing: 0) {
            Button { showingPaper = true } label: {
                Label("组卷（\(basket.count)）", systemImage: "doc.on.doc")
                    .frame(maxWidth: .infinity, minHeight: 44)
                    .contentShape(Rectangle())
            }
            .background(.bar)
            .accessibilityIdentifier("openPaper")
        }
        .toolbar {
            ToolbarItem(placement: .primaryAction) {
                Button(action: addQuestion) { Label("录题", systemImage: "plus") }
                    .accessibilityIdentifier("addQuestion")
            }
            ToolbarItem(placement: .secondaryAction) {
                Button(action: showUpdates) { Label("设置", systemImage: "gearshape") }
                    .accessibilityIdentifier("updateSettings")
            }
            ToolbarItem(placement: .secondaryAction) {
                Menu {
                    Button("导入 JSON 备份") { importing = true }
                    Button("导出 JSON 备份", action: exportBackup)
                } label: { Label("题库备份", systemImage: "externaldrive") }
                .accessibilityIdentifier("backupMenu")
            }
        }
    }

    @ViewBuilder private var detail: some View {
        if let question = store.questions.first(where: { $0.id == selectedID }) {
            QuestionDetail(question: question, store: store)
                .toolbar {
                    ToolbarItemGroup(placement: .primaryAction) {
                        Button {
                            if basket.contains(question.id) { basket.removeAll { $0 == question.id } }
                            else { basket.append(question.id) }
                        } label: {
                            Label(basket.contains(question.id) ? "移出试卷" : "加入试卷",
                                  systemImage: basket.contains(question.id) ? "checkmark.circle.fill" : "plus.circle")
                        }.accessibilityIdentifier("togglePaperSelection")
                        Button {
                            editingExisting = true
                            editing = question
                        } label: { Label("编辑", systemImage: "pencil") }
                        .accessibilityIdentifier("editQuestion")
                        Menu {
                            Button("查看组卷") { showingPaper = true }
                            Menu("导出题文（仅文字）") {
                                Button("题干、答案与解析（.tex）") { exportText(question, format: .wrappedTeX) }
                                Button("题干原文（.tex）") { exportText(question, format: .rawTeX) }
                                Button("纯文本（.txt）") { exportText(question, format: .plain) }
                            }
                            if !question.images.isEmpty {
                                Button("连同原图导出整库备份", action: exportBackup)
                            }
                            Button("删除题目", role: .destructive) { deletion = question }
                        } label: { Label("更多", systemImage: "ellipsis.circle") }
                        .accessibilityIdentifier("questionActions")
                    }
                }
        } else {
            VStack(spacing: 12) {
                Image(systemName: "book").font(.system(size: 44)).foregroundStyle(.secondary)
                Text("选择一道题目").font(.title2.weight(.medium))
                Text("从题目列表查看题干、答案和解析。").foregroundStyle(.secondary)
                if store.questions.isEmpty {
                    Button("录入题目", action: addQuestion).buttonStyle(.borderedProminent)
                        .accessibilityIdentifier("addQuestionFromDetail")
                }
            }
            .padding()
        }
    }

    var body: some View {
        NavigationSplitView(columnVisibility: $visibility) { sidebar } detail: { detail }
        .navigationSplitViewStyle(.balanced)
        .onAppear { if canOfferUpdate { showUpdates() } }
        .onChange(of: canOfferUpdate) { ready in
            if ready && canOfferUpdate { showUpdates() }
        }
        .sheet(isPresented: $showingUpdates) { BankUpdateSettings(store: store, updates: updates) }
        .onReceive(store.$questions) { questions in
            let ids = Set(questions.map(\.id))
            basket.removeAll { !ids.contains($0) }
            if let selectedID, !ids.contains(selectedID) { self.selectedID = nil }
        }
        .sheet(item: $editing) { question in
            QuestionEditor(question: question, store: store) { saved in
                if editingExisting, saved.id == question.id,
                   store.questions.first(where: { $0.id == saved.id })?.updatedAt != question.updatedAt {
                    throw DraftConflict.changedInAnotherWindow
                }
                try store.save(saved)
                if chapter != saved.chapter { chapter = "" }
                search = ""
                selectedID = saved.id
            }
        }
        .sheet(isPresented: $showingPaper) {
            PaperComposer(store: store, basket: $basket)
        }
        .sheet(item: $outgoing) { file in ExportPicker(file: file) { _ in outgoing = nil } }
        .confirmationDialog("删除此题？", isPresented: Binding(
            get: { deletion != nil }, set: { if !$0 { deletion = nil } }
        ), titleVisibility: .visible, presenting: deletion) { question in
            Button("删除题目", role: .destructive) {
                do {
                    try store.delete(ids: [question.id])
                    basket.removeAll { $0 == question.id }
                    if selectedID == question.id { selectedID = nil }
                } catch { notice = BankNotice(message: error.localizedDescription) }
            }
            Button("取消", role: .cancel) {}
        } message: { _ in Text("题干、答案、解析及附图将一并删除。") }
        .fileImporter(isPresented: $importing, allowedContentTypes: [.json]) { result in
            do {
                let count = try withPickedFile(result.get()) { try store.importJSON(from: $0) }
                notice = BankNotice(message: "已导入。新增或更新 \(count) 题。")
            } catch { notice = BankNotice(message: error.localizedDescription) }
        }
        .alert(item: $notice) { Alert(title: Text("题库"), message: Text($0.message)) }
    }

    private enum TextExport { case wrappedTeX, rawTeX, plain }

    private func exportBackup() {
        do {
            outgoing = try BankExport(name: "\(store.config.displayName)-备份", ext: "json") {
                try store.exportJSON(to: $0)
            }
        } catch { notice = BankNotice(message: error.localizedDescription) }
    }

    private func exportText(_ question: BankQuestion, format: TextExport) {
        do {
            let name = question.source?.fields(chapter: question.chapter)
                .map { $0.replacingOccurrences(of: "-", with: "－") }.joined(separator: "-") ?? "\(question.chapter)-题文"
            outgoing = try BankExport(name: name, ext: format == .plain ? "txt" : "tex") { url in
                let text: String
                switch format {
                case .wrappedTeX:
                    text = OfflineIntake.tex(prompt: question.prompt, answer: question.answer,
                                             solution: question.solution, chapter: question.chapter, source: question.source)
                case .rawTeX: text = question.prompt
                case .plain:
                    text = [question.prompt, "答案\n" + question.answer, "解析\n" + question.solution].joined(separator: "\n\n")
                }
                try text.write(to: url, atomically: true, encoding: .utf8)
            }
        } catch { notice = BankNotice(message: error.localizedDescription) }
    }
}

@MainActor
private struct BankUpdateSettings: View {
    let store: BankStore
    @ObservedObject var updates: BankUpdates
    @Environment(\.dismiss) private var dismiss
    @Environment(\.openURL) private var openURL
    @State private var backup: BankExport?
    @State private var pendingRelease: BankRelease?
    @State private var backedUpRelease: BankRelease?
    @State private var downloadAfterDismiss = false
    @State private var message: String?

    private var available: BankRelease? {
        guard let current = BankVersion(store.config.version), let latest = updates.latest,
              latest.number > current else { return nil }
        return latest
    }

    var body: some View {
        NavigationStack {
            Form {
                Section("版本更新") {
                    LabeledContent("当前版本", value: store.config.version)
                    if let latest = updates.latest {
                        LabeledContent("最新发行版", value: latest.version)
                        LabeledContent("发布日期") { Text(latest.published, style: .date) }
                        if available == nil { Text("当前版本已是最新或更高版本。") }
                    } else if updates.checked {
                        Text("尚无适用于本学科 iPad 的正式发行版。")
                    }
                    Button(updates.checking ? "正在检查…" : "检查更新") {
                        Task { await updates.check(store.config) }
                    }
                    .disabled(updates.checking)
                    .accessibilityIdentifier("checkForUpdates")
                    if let error = updates.error { Text(error).foregroundStyle(.secondary) }
                }
                if let latest = updates.latest, !latest.notes.isEmpty {
                    Section("更新说明") { Text(verbatim: latest.notes).textSelection(.enabled) }
                }
                if let release = available {
                    Section {
                        Text("先将整库 JSON 备份存到“文件”。下载后轻点 ZIP 解压，用 Swift Playground 打开新版 .swiftpm 并运行。如果题目未显示，请在“题库备份”中导入刚保存的 JSON。")
                        Button("备份并获取 \(release.version)") { exportForUpdate(release) }
                            .accessibilityIdentifier("backupAndUpdate")
                        if let saved = backedUpRelease, saved.version == release.version {
                            Button("再次打开下载链接") { openDownload(saved) }
                            ShareLink(item: saved.download) { Label("分享下载链接", systemImage: "square.and.arrow.up") }
                        }
                    } header: { Text("发现新版本") }
                }
                if let message { Section { Text(message) } }
            }
            .navigationTitle("设置")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button(available == nil ? "完成" : "稍后") { dismiss() }
                        .accessibilityIdentifier("closeUpdateSettings")
                }
            }
        }
        .sheet(item: $backup, onDismiss: {
            if downloadAfterDismiss, let release = backedUpRelease { openDownload(release) }
            downloadAfterDismiss = false
            pendingRelease = nil
        }) { file in
            ExportPicker(file: file) { saved in
                if saved {
                    backedUpRelease = pendingRelease
                    downloadAfterDismiss = true
                }
                backup = nil
            }
        }
    }

    private func exportForUpdate(_ release: BankRelease) {
        message = nil
        do {
            let file = try BankExport(name: "\(store.config.displayName)-备份", ext: "json") {
                try store.exportJSON(to: $0)
            }
            pendingRelease = release
            backup = file
        } catch { message = "未能导出题库备份。\(error.localizedDescription)" }
    }

    private func openDownload(_ release: BankRelease) {
        openURL(release.download) { accepted in
            message = accepted ? "备份已保存。下载完成后，请在 Swift Playground 中打开新版项目。"
                : "备份已保存。请重试或分享下载链接，在浏览器中打开。"
        }
    }
}

private struct QuestionDetail: View {
    let question: BankQuestion
    let store: BankStore
    var body: some View {
        ScrollView {
            LazyVStack(alignment: .leading, spacing: 24) {
                Text(question.source?.fields(chapter: question.chapter).joined(separator: " · ") ?? question.chapter)
                    .font(.subheadline.weight(.semibold)).foregroundStyle(.secondary)
                    .accessibilityIdentifier("questionDetailSource")
                if let source = question.source, !source.kind.isEmpty || !source.tags.isEmpty {
                    Text([source.kind, source.tags].filter { !$0.isEmpty }.joined(separator: " · "))
                        .font(.subheadline).foregroundStyle(.secondary)
                }
                Text(question.prompt.isEmpty ? "图片题" : question.prompt)
                    .font(.title3).textSelection(.enabled)
                    .accessibilityIdentifier("questionDetailPrompt")
                ForEach(question.images) { item in
                    AttachmentPreview(store: store, image: item, pixels: 1600)
                        .accessibilityLabel("题图")
                }
                if !question.answer.isEmpty { section("答案", question.answer) }
                if !question.solution.isEmpty { section("解析", question.solution) }
            }
            .frame(maxWidth: 720, alignment: .leading)
            .padding(24)
            .frame(maxWidth: .infinity, alignment: .center)
        }
        .navigationTitle("题目详情").navigationBarTitleDisplayMode(.inline)
    }

    private func section(_ title: String, _ content: String) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            Divider()
            Text(title).font(.headline).foregroundStyle(accent)
            Text(content).textSelection(.enabled)
        }
    }
}

@MainActor
private struct PaperComposer: View {
    @Environment(\.dismiss) private var dismiss
    @ObservedObject var store: BankStore
    @Binding var basket: [UUID]
    @State private var title = "练习卷"
    @State private var includeAnswers = false
    @State private var outgoing: BankExport?
    @State private var notice: BankNotice?
    var questions: [BankQuestion] {
        let available = Dictionary(uniqueKeysWithValues: store.questions.map { ($0.id, $0) })
        return basket.compactMap { available[$0] }
    }
    var body: some View {
        NavigationStack {
            Form {
                Section("试卷设置") {
                    TextField("试卷名称", text: $title)
                    Toggle("附答案与解析", isOn: $includeAnswers)
                }
                Section("已选题目（\(questions.count)）") {
                    if questions.isEmpty {
                        Text("在题目详情中点“加入试卷”，再回来导出。").foregroundStyle(.secondary)
                    } else {
                        ForEach(questions) { question in
                            VStack(alignment: .leading) {
                                Text(question.prompt.isEmpty ? "图片题" : question.prompt).lineLimit(2)
                                Text(question.chapter).font(.caption).foregroundStyle(.secondary)
                            }
                        }
                        .onDelete { basket.remove(atOffsets: $0) }
                        .onMove { basket.move(fromOffsets: $0, toOffset: $1) }
                    }
                }
                Section {
                    Button {
                        do {
                            outgoing = try BankExport(name: title, ext: "pdf") {
                                try LocalPaper.writePDF(to: $0, questions: questions, title: title,
                                                       includeAnswers: includeAnswers, store: store)
                            }
                        } catch { notice = BankNotice(message: error.localizedDescription) }
                    } label: { Label("导出 PDF", systemImage: "square.and.arrow.up") }
                    .disabled(questions.isEmpty || title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                    .accessibilityIdentifier("exportPaper")
                }
            }
            .navigationTitle("组卷")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("完成") { dismiss() } }
                ToolbarItem(placement: .primaryAction) { EditButton().disabled(questions.isEmpty) }
            }
        }
        .sheet(item: $outgoing) { file in ExportPicker(file: file) { _ in outgoing = nil } }
        .alert(item: $notice) { Alert(title: Text("组卷"), message: Text($0.message)) }
    }
}
