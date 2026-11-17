import SwiftUI
import UniformTypeIdentifiers
import os

func ictrlLog(_ message: String) {
    Logger(subsystem: Bundle.main.bundleIdentifier ?? "Minis", category: "DevicePreparation")
        .debug("\(message, privacy: .private)")
}

/// Manual setup only. Nothing is downloaded, imported or mounted on launch.
struct PersonalDDIView: View {
    @StateObject private var mounter = DDIMounter.shared
    @StateObject private var images = DeveloperDiskImageStore.shared
    @State private var choosingPairing = false
    @State private var component: DeveloperDiskImageStore.Component?
    @State private var choosingComponent = false
    @State private var revision = 0
    @State private var message: String?
    @State private var downloadTask: Task<Void, Never>?
    @Environment(\.openURL) private var openURL

    var body: some View {
        let _ = revision
        Form {
            Section {
                Text("首次需要在电脑与手机间完成配对。手机重启后可能需要重新准备调试服务。")
#if targetEnvironment(simulator)
                Text("模拟器仅供检查此页面，不能验证真机挂载。")
#endif
            }
            Section("1 · 本机连接") {
                Button("打开 LocalDevVPN") { openURL(LocalDevVPN.enableURL) }
                Text("请先在手机上安装并开启 LocalDevVPN，再回到这里。")
            }
            Section("2 · 配对文件") {
                Text(PairingFileStore.exists ? "已导入配对文件" : "尚未导入配对文件")
                Button("选择配对文件") { choosingPairing = true }.disabled(mounter.isRunning)
                Text("文件含有设备访问凭据，仅保存在本机受保护目录。请使用 RemotePairing 文件。")
            }
            Section("3 · 调试镜像") {
                Text(DeveloperDiskImageStore.isComplete ? "文件齐全" : "需要准备镜像文件")
                ForEach(DeveloperDiskImageStore.mountMethod.components, id: \.rawValue) { item in
                    Button("导入 \(item.rawValue)") { component = item; choosingComponent = true }
                        .disabled(images.isDownloading || images.isImporting || mounter.isRunning)
                }
                Button("下载所需镜像") {
                    downloadTask = Task {
                        do { try await images.download(); revision += 1; message = nil }
                        catch is CancellationError { message = "下载已取消，已完成的文件可继续使用。" }
                        catch { message = error.localizedDescription }
                        downloadTask = nil
                    }
                }.disabled(downloadTask != nil || images.isDownloading || images.isImporting || mounter.isRunning)
                if images.isDownloading {
                    ProgressView()
                    if let status = images.statusMessage { Text(status) }
                    Button("取消下载", role: .cancel) { downloadTask?.cancel() }
                }
                if images.isImporting { ProgressView("正在导入文件") }
                Text("也可从电脑导入已有文件。下载使用控制组件配置的第三方镜像地址，首次可能占用较多空间。")
            }
            Section("4 · 启用调试服务") {
                Button("开始准备") { Task { await mounter.mount(); revision += 1 } }
                    .disabled(!canMount || mounter.isRunning || images.isDownloading || images.isImporting)
                Text(phaseText)
                Text("完成后仍须启动 iCTRL runner。本页面不代表已验证脱离电脑运行。")
            }
            if let message { Section { Text(message).foregroundStyle(.red) } }
        }
        .navigationTitle("设备调试服务准备")
        .onDisappear { downloadTask?.cancel() }
        .fileImporter(isPresented: $choosingPairing, allowedContentTypes: PairingFileStore.supportedContentTypes) { result in
            do { try PairingFileStore.importFile(from: result.get()); revision += 1; message = nil }
            catch { message = error.localizedDescription }
        }
        .fileImporter(isPresented: $choosingComponent, allowedContentTypes: [.data, .propertyList, .xml]) { result in
            guard let component else { return }
            Task {
                do {
                    try await images.importComponent(component, from: result.get())
                    revision += 1; message = nil
                } catch { message = error.localizedDescription }
            }
        }
    }
    private var canMount: Bool {
#if targetEnvironment(simulator)
        false
#else
        PairingFileStore.exists && DeveloperDiskImageStore.isComplete
#endif
    }
    private var phaseText: String {
        switch mounter.phase {
        case .idle: "等待开始"
        case .connecting: "正在连接"
        case .queryingDevice: "正在检查设备"
        case .uploading(let fraction): "正在传输：\(Int(fraction * 100))%"
        case .finalizing: "正在完成"
        case .mounted: "本次准备完成；重启后需要重新检查"
        case .failed(let why): "未完成：\(why)"
        }
    }
}
