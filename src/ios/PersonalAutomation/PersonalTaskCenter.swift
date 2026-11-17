import SwiftUI

struct PersonalTaskCenterView: View {
    @ObservedObject private var tracker = SessionActivityTracker.shared
    @State private var sessions: [ChatSession] = []
    @State private var interrupted = Set<String>()
    var body: some View {
        List {
            Section {
                Text("显示最近 50 个本机会话。打开详情查看进度、停止或继续；停止不会撤销已经完成的操作。")
                    .font(.footnote)
            }
            if sessions.isEmpty { Text("还没有任务，可从常用任务创建。") }
            ForEach(sessions, id: \.id) { session in
                NavigationLink { PersonalTaskDetailView(session: session) } label: {
                    VStack(alignment: .leading, spacing: 6) {
                        Text(session.title ?? "未命名任务").lineLimit(2)
                        Text(summary(session.id)).font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
        }
        .navigationTitle("任务执行")
        .task { await reload() }
        .refreshable { await reload() }
        .onReceive(tracker.$busySessions) { _ in Task { await reload() } }
    }
    private func summary(_ id: String) -> String {
        if let info = tracker.sessionToolInfo[id], tracker.isBusy(id) {
            return info.toolStatus.isEmpty ? "正在执行：" + info.toolName : info.toolStatus
        }
        if tracker.isBusy(id) { return "正在执行或等待后续任务" }
        if interrupted.contains(id) { return "已暂停，可打开详情继续" }
        return "当前未执行 · 打开查看结果"
    }
    private func reload() async {
        var recent = await ChatStore.shared.listSessions(limit: 50).filter { !$0.isRemote && !$0.isChild }
        for id in tracker.busySessions where !recent.contains(where: { $0.id == id }) {
            if let session = await ChatStore.shared.getSession(id), !session.isRemote && !session.isChild { recent.append(session) }
        }
        sessions = recent.sorted {
            if tracker.isBusy($0.id) != tracker.isBusy($1.id) { return tracker.isBusy($0.id) }
            return $0.updatedAt > $1.updatedAt
        }
        interrupted = await ChatStore.shared.interruptedSessionIds()
    }
}

private struct PersonalTaskDetailView: View {
    let session: ChatSession
    @StateObject private var holder: PersonalTaskViewModel
    @State private var showChat = false
    init(session: ChatSession) {
        self.session = session
        _holder = StateObject(wrappedValue: PersonalTaskViewModel(sessionID: session.id))
    }
    var body: some View {
        PersonalTaskDetailContent(session: session, holder: holder, vm: holder.vm, showChat: $showChat)
            .onAppear { ViewModelCache.shared.setOnScreen(session.id, true) }
            .onDisappear { ViewModelCache.shared.setOnScreen(session.id, false) }
            .task { await holder.load() }
    }
}

@MainActor
private final class PersonalTaskViewModel: ObservableObject {
    let vm: AIChatViewModel
    private var needsLoad: Bool
    @Published var loaded = false
    init(sessionID: String) {
        let cached = ViewModelCache.shared.getOrCreate(for: sessionID)
        vm = cached.vm
        needsLoad = cached.isNew || ViewModelCache.shared.consumeStaleFlag(sessionId: sessionID)
    }
    func load() async {
        if needsLoad && !vm.isProcessing { needsLoad = false; await vm.loadSession() }
        loaded = true
    }
}

private struct PersonalTaskDetailContent: View {
    let session: ChatSession
    @ObservedObject var holder: PersonalTaskViewModel
    @ObservedObject var vm: AIChatViewModel
    @ObservedObject private var tracker = SessionActivityTracker.shared
    @ObservedObject private var permissions = OffloadPermissionManager.shared
    @Binding var showChat: Bool
    var body: some View {
        Form {
            Section("执行状态") {
                Text(session.title ?? "未命名任务").font(.headline)
                Text(vm.isProcessing ? "正在执行" : vm.canResume ? "已暂停，可继续" : "当前未执行")
                if let info = tracker.sessionToolInfo[session.id] {
                    if !info.toolName.isEmpty { Text("当前工具：" + info.toolName) }
                    if !info.toolStatus.isEmpty { Text(info.toolStatus) }
                }
                if let error = vm.errorMessage { Text(error).foregroundStyle(.red) }
                if permissions.pendingRequest != nil { Text("有操作等待确认，请查看授权窗口。") }
                if !holder.loaded { ProgressView("读取任务") }
            }
            Section("操作") {
                Button("停止任务", role: .destructive) { vm.cancel() }
                    .disabled(!holder.loaded || (!vm.isProcessing && !tracker.isBusy(session.id)))
                Button("继续任务") { vm.resume() }
                    .disabled(!holder.loaded || vm.isProcessing || !vm.canResume)
                Button("打开对话与完整执行记录") { showChat = true }.disabled(!holder.loaded)
            }
            Section {
                Text("继续会复用当前会话和执行记录。遇到需要补充信息的任务，请在对话中回答；不能恢复的任务可在对话中发出新的指令。")
                    .font(.footnote)
            }
        }
        .navigationTitle("任务详情")
        .navigationDestination(isPresented: $showChat) { AIChatView(sessionId: session.id) }
        .offloadPermissionDialog(enabled: !showChat)
    }
}
