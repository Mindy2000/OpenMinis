import SwiftUI

struct PersonalTaskTemplate: Codable, Identifiable, Equatable {
    var id = UUID()
    var title: String
    var prompt: String
}

@MainActor
final class PersonalTaskTemplateStore: ObservableObject {
    static let shared = PersonalTaskTemplateStore()
    @Published private(set) var items: [PersonalTaskTemplate] = []
    @Published private(set) var loadError: String?
    private let file: URL
    init(file: URL? = nil) {
        self.file = file ?? FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("PersonalTasks/templates.json")
        guard FileManager.default.fileExists(atPath: self.file.path) else { return }
        do {
            let size = (try FileManager.default.attributesOfItem(atPath: self.file.path)[.size] as? NSNumber)?.int64Value ?? 0
            guard size <= 8 * 1024 * 1024 else { throw StoreError.invalidFile }
            items = try JSONDecoder().decode([PersonalTaskTemplate].self, from: Data(contentsOf: self.file))
            guard Set(items.map(\.id)).count == items.count else { throw StoreError.invalidFile }
        } catch {
            items = []
            loadError = "常用任务文件未能读取，已保留原文件：" + error.localizedDescription
        }
    }
    enum StoreError: LocalizedError {
        case invalidFile, blocked, invalidInput, full
        var errorDescription: String? {
            switch self {
            case .invalidFile: "常用任务文件格式或大小异常。"
            case .blocked: "请先恢复无法读取的文件，避免覆盖已有任务。"
            case .invalidInput: "请输入标题和任务内容（标题不超过 80 字，内容不超过 20,000 字）。"
            case .full: "最多保存 100 个常用任务，请先移除不再使用的任务。"
            }
        }
    }
    func save(_ item: PersonalTaskTemplate) throws {
        guard !item.title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              !item.prompt.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              item.title.count <= 80, item.prompt.count <= 20_000 else { throw StoreError.invalidInput }
        var next = items
        if let index = next.firstIndex(where: { $0.id == item.id }) { next[index] = item }
        else { guard next.count < 100 else { throw StoreError.full }; next.append(item) }
        try persist(next)
    }
    func delete(_ ids: Set<UUID>) throws { try persist(items.filter { !ids.contains($0.id) }) }
    private func persist(_ next: [PersonalTaskTemplate]) throws {
        guard loadError == nil else { throw StoreError.blocked }
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        let data = try JSONEncoder().encode(next)
        try data.write(to: file, options: [.atomic, .completeFileProtectionUntilFirstUserAuthentication])
        items = next
    }
}

struct PersonalTaskTemplatesView: View {
    @ObservedObject private var store = PersonalTaskTemplateStore.shared
    @State private var editor: PersonalTaskTemplate?
    @State private var preparing = false
    @State private var sessionID: String?
    @State private var showChat = false
    @State private var error: String?
    var body: some View {
        List {
            Section {
                Text("把反复使用的指令保存在本机。填入新对话后可以改写内容、选择模型，再点击发送；不会自动运行。")
                    .font(.footnote)
                Button("新建常用任务") { editor = PersonalTaskTemplate(title: "", prompt: "") }
                    .disabled(store.loadError != nil)
            }
            if let problem = store.loadError ?? error { Text(problem).foregroundStyle(.red) }
            if store.items.isEmpty { Text("尚未保存常用任务") }
            ForEach(store.items) { item in
                Section {
                    Text(item.title).font(.headline)
                    Text(item.prompt).lineLimit(4).font(.subheadline).foregroundStyle(.secondary)
                    Button("填入新任务") { prepare(item) }.disabled(preparing)
                    Button("编辑") { editor = item }
                    Button("删除", role: .destructive) {
                        do { try store.delete([item.id]) }
                        catch { self.error = error.localizedDescription }
                    }
                }
            }
            .onDelete { indexes in
                do { try store.delete(Set(indexes.map { store.items[$0].id })) }
                catch { self.error = error.localizedDescription }
            }
            if preparing { ProgressView("正在准备新对话") }
        }
        .navigationTitle("常用任务")
        .sheet(item: $editor) { item in PersonalTaskTemplateEditor(item: item) }
        .navigationDestination(isPresented: $showChat) {
            if let sessionID { AIChatView(sessionId: sessionID) }
        }
    }
    private func prepare(_ item: PersonalTaskTemplate) {
        guard !preparing else { return }
        preparing = true
        Task { @MainActor in
            defer { preparing = false }
            let vm = ViewModelCache.shared.createDraft()
            vm.sessionSource = "personal-template"
            let id = await vm.ensureSessionReturningId()
            vm.inputText = item.prompt
            sessionID = id
            showChat = true
        }
    }
}

private struct PersonalTaskTemplateEditor: View {
    @Environment(\.dismiss) private var dismiss
    @State var item: PersonalTaskTemplate
    @State private var error: String?
    var body: some View {
        NavigationStack {
            Form {
                TextField("标题", text: $item.title)
                Section("任务内容") { TextEditor(text: $item.prompt).frame(minHeight: 220) }
                if let error { Text(error).foregroundStyle(.red) }
            }
            .navigationTitle("编辑常用任务")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("取消") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("保存") {
                        do { try PersonalTaskTemplateStore.shared.save(item); dismiss() }
                        catch { self.error = error.localizedDescription }
                    }
                }
            }
        }
    }
}
