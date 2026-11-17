import SwiftUI

/// Controls model tool invocations, including those issued by child sessions.
/// This is an approval boundary for a whole invocation, not an OS sandbox.
enum PersonalExecutionScope: String, CaseIterable, Identifiable {
    case commands, browser, writing, memory, reading, delegation, other
    var id: String { rawValue }
    var key: String { "personal-scope." + rawValue }
    var title: String {
        switch self {
        case .commands: "命令与手机操作"
        case .browser: "浏览器操作"
        case .writing: "文件修改"
        case .memory: "自动写入记忆"
        case .reading: "文件与记忆读取"
        case .delegation: "分派或继续子任务"
        case .other: "其他工具"
        }
    }
    static func category(tool: String, arguments: [String: Any]) -> Self? {
        switch tool {
        case "user_ask": return nil
        case "shell_execute": return .commands
        case "browser_use": return .browser
        case "file_write", "file_edit": return .writing
        case "memory_write": return .memory
        case "file_read", "read_image", "memory_get": return .reading
        case SubAgentDefinition.toolName:
            return ["status", "cancel"].contains(arguments["action"] as? String ?? "delegate") ? nil : .delegation
        default: return .other
        }
    }
    struct Refusal: LocalizedError {
        let message: String
        var errorDescription: String? { message }
    }
    @MainActor
    static func authorize(tool: String, arguments: [String: Any], sessionID: String?) async throws {
        guard let scope = category(tool: tool, arguments: arguments) else { return }
        let manager = OffloadPermissionManager.shared
        let body = (try? JSONSerialization.data(withJSONObject: arguments, options: [.prettyPrinted, .sortedKeys]))
            .flatMap { String(data: $0, encoding: .utf8) } ?? "{}"
        let result = await manager.checkPermission(
            for: scope.key, sessionId: sessionID, fullCommand: tool + "\n" + body,
            singleUse: true, displayLabel: scope.title,
            explanation: "只授权本次调用。命令、浏览器和外部工具可能执行多步操作；请查看完整内容。60 秒未答复会拒绝执行。"
        )
        try Task.checkCancellation()
        if case .denied = result {
            throw Refusal(message: "执行范围未允许这次操作（\(scope.title)）。操作未执行；请等待用户决定，不要换用其他工具绕过限制。")
        }
        // A setting can change while an approval sheet is open.
        if manager.permissionLevel(for: scope.key) == .notAllowed {
            throw Refusal(message: "用户已禁止\(scope.title)，操作未执行。")
        }
    }
}

struct PersonalExecutionScopeView: View {
    @State private var revision = 0
    var body: some View {
        let _ = revision
        Form {
            Section {
                Text("按工具调用决定是否自动执行。命令和浏览器默认逐次询问，记忆默认可自动写入。")
                Text("“每次询问”只授权当次调用。未及时答复或停止任务时，该调用不会执行。")
            }
            Section("执行范围") {
                ForEach(PersonalExecutionScope.allCases) { scope in
                    Picker(scope.title, selection: Binding(
                        get: { OffloadPermissionManager.shared.permissionLevel(for: scope.key) },
                        set: { OffloadPermissionManager.shared.setPermissionLevel($0, for: scope.key); revision += 1 }
                    )) {
                        Text("自动执行").tag(OffloadPermissionLevel.bypass)
                        Text("每次询问").tag(OffloadPermissionLevel.askOnce)
                        Text("禁止执行").tag(OffloadPermissionLevel.notAllowed)
                    }
                }
            }
            Section("设置的边界") {
                Text("一次命令或浏览器调用可能包含多步操作。例如命令也能修改文件、访问网络或控制手机，因此禁止“文件修改”不会禁止已允许的命令做同样的事。需要逐次确认时，请同时将相关工具设为“每次询问”或“禁止执行”。")
                Text("规则在新的工具调用开始前检查，覆盖子任务。已经开始的操作请在任务页面停止；停止不撤销已完成的操作。手机系统权限及控制组件配对仍需单独授权。")
            }
        }.navigationTitle("执行范围")
    }
}
