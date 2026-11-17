import SwiftUI

struct PersonalControlCenter: View {
    var openTerminal: () -> Void
    var body: some View {
        List {
            Section("手机控制") {
                NavigationLink { PersonalControlStatusView(openTerminal: openTerminal) } label: {
                    Label("连接与控制状态", systemImage: "iphone.badge.radiowaves.left.and.right")
                }
                NavigationLink { PersonalTaskCenterView() } label: {
                    Label("任务执行", systemImage: "list.bullet.rectangle")
                }
                NavigationLink { PersonalTaskTemplatesView() } label: {
                    Label("常用任务", systemImage: "star")
                }
                NavigationLink { PersonalExecutionScopeView() } label: {
                    Label("执行范围", systemImage: "hand.raised")
                }
                NavigationLink("首版能力与权限") {
                    Form {
                        Section("可用") {
                            Text("聊天、本地会话和文件、网页工具、子代理、MCP、本地自动记忆和蓝牙。手机 App 操作需先完成连接、调试服务和本机配对。首轮真机验证仅打开并读取系统设置页。")
                        }
                        Section("首版关闭") {
                            Text("服务商账号登录、定时任务、快捷指令启动任务、系统闹钟、主动读取剪贴板和定位、相册自动浏览、云同步、实时活动、健康、家居、NFC 与系统天气。")
                        }
                        Section("授权") {
                            Text("网页和命令默认逐次询问。蓝牙和系统工具仍受 iOS 权限约束。MCP 连接需添加并授权对应服务。")
                        }
                    }.navigationTitle("首版能力与权限")
                }
            }
            Section {
                Text("首版使用 API Key 或兼容接口。子代理、MCP、蓝牙和自动记忆可用；蓝牙仍需系统授权。")
                    .font(.footnote).foregroundStyle(.secondary)
            }
        }.navigationTitle("手机控制中心")
    }
}

@MainActor
final class PersonalControlStatus: ObservableObject {
    static let shared = PersonalControlStatus()
    @Published var checking = false
    @Published var tunnel = "尚未检查"
    @Published var service = "尚未检查"
    @Published var runner = "尚未检查"
    @Published var authorization = "尚未检查"
    @Published var checkedAt: Date?

    func refresh() async {
        guard !checking else { return }
        checking = true
        defer { checking = false; checkedAt = Date() }
#if targetEnvironment(simulator)
        tunnel = "模拟器不验证手机连接"
        service = "须在真机验证"
#else
        switch await LocalDevVPN.probeTunnel() {
        case .reachable: tunnel = "连接正常"
        case .localNetworkDenied: tunnel = "需在系统设置允许本地网络"
        case .unreachable: tunnel = "未连接，请开启 LocalDevVPN"
        }
        service = "尚未验证，请检查配对文件及连接"
        if tunnel == "连接正常", PairingFileStore.exists {
            let path = PairingFileStore.storedURL.path
            // Same native stack requirement as mounting, but this only queries.
            let result: String = await withCheckedContinuation { continuation in
                let worker = Thread {
                    do {
                        let mounted = try DDIMounter.probeMounted(pairingPath: path)
                        continuation.resume(returning: mounted == true ? "已验证调试镜像就绪" : "未确认就绪，请重新准备")
                    } catch {
                        continuation.resume(returning: "检查失败：" + error.localizedDescription)
                    }
                }
                worker.stackSize = 4 * 1024 * 1024
                worker.qualityOfService = .utility
                worker.start()
            }
            service = result
        }
#endif
        if Task.isCancelled { return }
        var request = URLRequest(url: URL(string: "http://127.0.0.1:8200/schema")!)
        request.timeoutInterval = 2
        request.cachePolicy = .reloadIgnoringLocalCacheData
        do {
            let (data, response) = try await URLSession.shared.data(for: request)
            guard (response as? HTTPURLResponse)?.statusCode == 200,
                  let schema = try JSONSerialization.jsonObject(with: data) as? [String: Any],
                  schema["methods"] != nil else { throw URLError(.badServerResponse) }
            runner = "正在运行"
            var who = URLRequest(url: URL(string: "http://127.0.0.1:8200/whoami")!)
            who.timeoutInterval = 2
            who.cachePolicy = .reloadIgnoringLocalCacheData
            var deviceID: String?
            if let (data, response) = try? await URLSession.shared.data(for: who),
               (response as? HTTPURLResponse)?.statusCode == 200,
               let identity = try? JSONSerialization.jsonObject(with: data) as? [String: Any] {
                deviceID = identity["device_id"] as? String
            }
            let client = PersonalRunnerClient(deviceID: deviceID)
            guard client.isPaired else {
                authorization = "本机任务工具尚未配对"
                return
            }
            do {
                _ = try await client.call("config", timeout: 3)
                authorization = "本机任务工具授权有效"
            } catch PersonalRunnerClient.Failure.keyRejected {
                authorization = "授权已失效，请重新配对"
            } catch {
                authorization = "未验证：" + error.localizedDescription
            }
        } catch {
            runner = "未连接，请启动控制组件"
            authorization = "控制组件未连接，无法验证授权"
        }
    }
}

struct PersonalControlStatusView: View {
    var openTerminal: () -> Void
    @StateObject private var status = PersonalControlStatus.shared
    @Environment(\.openURL) private var openURL
    @Environment(\.scenePhase) private var scenePhase
    @State private var message: String?
    var body: some View {
        Form {
            Section("当前检查结果") {
                statusRow("本机连接", status.tunnel)
                statusRow("调试服务", status.service)
                statusRow("控制组件", status.runner)
                statusRow("任务工具授权", status.authorization)
                if let date = status.checkedAt { Text("检查时间：\(date.formatted(date: .omitted, time: .standard))").font(.footnote) }
                Button("重新检查") { Task { await status.refresh() } }.disabled(status.checking)
                if status.checking { ProgressView("正在检查") }
            }
            Section("恢复操作") {
                Button("开启 LocalDevVPN") { open(LocalDevVPN.enableURL) }
                NavigationLink("准备或重新挂载调试服务") { PersonalDDIView() }
                Button("启动控制组件") { open(URL(string: "ictrl://start?callback=minis://")!) }
                Button("打开系统设置") { open(URL(string: UIApplication.openSettingsURLString)!) }
            }
            Section("配对任务工具") {
                Text("在终端执行下方命令，并在控制组件提示中允许。此配对供任务执行使用；上方会验证同一份本机凭据。")
                Text("ictrl --host 127.0.0.1:8200 pair --name 'Minis Personal'")
                    .font(.footnote.monospaced()).textSelection(.enabled)
                Button("复制配对命令并打开终端") {
                    UIPasteboard.general.string = "ictrl --host 127.0.0.1:8200 pair --name 'Minis Personal'"
                    openTerminal()
                }
                Text("这里仅检查默认本机地址。自定义地址的控制组件请在终端单独验证。")
                    .font(.footnote).foregroundStyle(.secondary)
            }
            if let message { Section { Text(message).foregroundStyle(.red) } }
        }
        .navigationTitle("连接与控制状态")
        .task { await status.refresh() }
        .onChange(of: scenePhase) { phase in
            if phase == .active { Task { await status.refresh() } }
        }
    }
    private func statusRow(_ name: String, _ value: String) -> some View {
        VStack(alignment: .leading, spacing: 5) {
            Text(name).font(.headline)
            Text(value).font(.subheadline).foregroundStyle(.secondary)
        }
    }
    private func open(_ url: URL) {
        openURL(url) { accepted in message = accepted ? nil : "未能打开，请确认对应应用已安装。" }
    }
}
