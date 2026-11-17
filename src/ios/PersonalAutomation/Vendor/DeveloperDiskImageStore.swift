// Adapted from pinned OpenMinis/iCTRL c1e4268; Apache-2.0. See LICENSE-iCTRL.txt.
import Combine
import Foundation

/// The files a DDI mount needs, kept on disk.
///
/// Which files depends on the OS: up to iOS 26.3 the personalized image is
/// mounted through the image mounter; from iOS 26.4 the DDI is a cryptex,
/// installed through cryptexd from a different set of files. Each set lives in
/// its own directory, so an OS update that crosses 26.4 downloads the other
/// set instead of mounting files the device no longer accepts.
///
/// Not bundled in the app: the images change with Xcode releases, and most
/// users mounting a DDI already have network. Downloaded once and reused — the
/// mount itself is what needs to be repeated after a reboot, not the download.
@MainActor
final class DeveloperDiskImageStore: ObservableObject {
    static let shared = DeveloperDiskImageStore()

    enum MountMethod: String, Sendable {
        /// iOS 17 – 26.3: image mounter, personalized image.
        case personalized
        /// iOS 26.4 and later: cryptexd installs the DDI cryptex.
        case cryptex

        /// Mirror folder, maintained by the pymobiledevice3 author. Apple does
        /// not publish these for direct download; the same content ships inside
        /// Xcode, so a user with a Mac can supply their own copy instead (see
        /// `importComponent`).
        var mirrorFolder: String {
            switch self {
            case .personalized: return "Xcode_iOS_DDI_Personalized"
            case .cryptex: return "Xcode_iOS_DDI_Cryptex"
            }
        }

        var components: [Component] {
            switch self {
            case .personalized: return [.buildManifest, .image, .trustCache]
            case .cryptex: return [.buildManifest, .image, .trustCache, .cryptexInfo, .rootHash]
            }
        }
    }

    /// The method this device's OS needs.
    nonisolated static var mountMethod: MountMethod {
        let v = ProcessInfo.processInfo.operatingSystemVersion
        return v.majorVersion > 26 || (v.majorVersion == 26 && v.minorVersion >= 4) ? .cryptex : .personalized
    }

    private nonisolated static let mirrorBase =
        "https://github.com/doronz88/DeveloperDiskImage/raw/refs/heads/main/PersonalizedImages"

    enum Component: String, CaseIterable, Sendable {
        case buildManifest = "BuildManifest.plist"
        case image = "Image.dmg"
        case trustCache = "Image.dmg.trustcache"
        case cryptexInfo = "Image.dmg.cryptex_info"
        case rootHash = "Image.dmg.root_hash"

        /// Download location for this device's mount method.
        var remoteURL: URL {
            URL(string: "\(DeveloperDiskImageStore.mirrorBase)/\(DeveloperDiskImageStore.mountMethod.mirrorFolder)/\(rawValue)")!
        }

        /// Share of the download, for a progress bar that moves with the bytes.
        var weight: Double {
            switch self {
            case .image: return 0.9
            case .buildManifest: return 0.07
            default: return 0.01
            }
        }
    }

    @Published private(set) var isDownloading = false
    @Published private(set) var isImporting = false
    @Published private(set) var progress: Double = 0
    @Published private(set) var statusMessage: String?

    private nonisolated static var rootDirectory: URL {
        FileManager.default.urls(for: .applicationSupportDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("DDI")
    }

    /// This device's file set. Builds before the cryptex split kept the
    /// personalized files directly in `DDI/`; they are moved into place
    /// rather than downloaded again.
    nonisolated static var directory: URL {
        let dir = rootDirectory.appendingPathComponent(mountMethod.mirrorFolder)
        migrateLegacyFiles(into: dir)
        return dir
    }

    private nonisolated static func migrateLegacyFiles(into dir: URL) {
        guard mountMethod == .personalized else { return }
        let fm = FileManager.default
        for c in MountMethod.personalized.components {
            let old = rootDirectory.appendingPathComponent(c.rawValue)
            guard fm.fileExists(atPath: old.path) else { continue }
            try? fm.createDirectory(at: dir, withIntermediateDirectories: true)
            let new = dir.appendingPathComponent(c.rawValue)
            if fm.fileExists(atPath: new.path) { try? fm.removeItem(at: old) } else { try? fm.moveItem(at: old, to: new) }
        }
    }

    nonisolated static func url(for component: Component) -> URL {
        directory.appendingPathComponent(component.rawValue)
    }

    /// True when every file of this device's set is present. Deliberately does
    /// not validate their contents — a corrupt image surfaces as a mount error,
    /// and guessing at validity here would just add a second place to be wrong.
    static var isComplete: Bool {
        mountMethod.components.allSatisfy {
            FileManager.default.fileExists(atPath: url(for: $0).path)
        }
    }

    static var totalBytesOnDisk: Int64 {
        mountMethod.components.reduce(0) { sum, c in
            let attrs = try? FileManager.default.attributesOfItem(atPath: url(for: c).path)
            return sum + ((attrs?[.size] as? Int64) ?? 0)
        }
    }

    func download() async throws {
        guard !isDownloading && !isImporting else { throw DDIError.downloadFailed("镜像文件", "已有文件操作正在进行。") }
        isDownloading = true
        progress = 0
        defer { isDownloading = false; statusMessage = nil }

        try FileManager.default.createDirectory(at: Self.directory,
                                                withIntermediateDirectories: true)

        // Weight by size so the bar reflects reality: the image dwarfs the
        // rest, and an evenly-weighted bar would sit near the end for the
        // whole download.
        let components = Self.mountMethod.components
        let total = components.reduce(0) { $0 + $1.weight }
        var completed = 0.0

        for component in components {
            let dest = Self.url(for: component)
            let weight = component.weight / total
            try Task.checkCancellation()
            if (try? Self.validateFile(dest, component: component)) != nil {
                completed += weight
                progress = completed
                continue
            }
            statusMessage = "Downloading \(component.rawValue)…"
            try await downloadComponent(component, from: component.remoteURL, to: dest) { [weak self] frac in
                Task { @MainActor in self?.progress = completed + frac * weight }
            }
            completed += weight
            progress = completed
        }
        statusMessage = nil
    }

    private static let session: URLSession = {
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 120
        config.timeoutIntervalForResource = 60 * 60
        return URLSession(configuration: config)
    }()

    func downloadComponent(_ component: Component, from remoteURL: URL, to dest: URL,
                           onProgress: @escaping (Double) -> Void = { _ in }) async throws {
        // HEAD is small and lets us reject insufficient space before a large transfer.
        var head = URLRequest(url: remoteURL)
        head.httpMethod = "HEAD"
        let (_, metadata) = try await Self.session.data(for: head)
        guard let response = metadata as? HTTPURLResponse, response.statusCode == 200 else {
            throw DDIError.downloadFailed(component.rawValue, "无法读取文件大小，请重试或导入已有文件。")
        }
        let expected = response.expectedContentLength
        guard expected > 0 else {
            throw DDIError.downloadFailed(component.rawValue, "服务器未提供文件大小，请稍后重试或导入已有文件。")
        }
        try Self.requireSpace(for: expected, at: dest.deletingLastPathComponent())
        // URLSession writes to disk and propagates Swift task cancellation.
        // Each retry starts a fresh file, so partial responses cannot be concatenated incorrectly.
        for attempt in 1...3 {
            try Task.checkCancellation()
            try Self.requireSpace(for: expected, at: dest.deletingLastPathComponent())
            let guardDelegate = DDIDownloadGuard(expected: expected, directory: dest.deletingLastPathComponent())
            do {
                let (temporary, response) = try await Self.session.download(for: URLRequest(url: remoteURL), delegate: guardDelegate)
                defer { try? FileManager.default.removeItem(at: temporary) }
                try Task.checkCancellation()
                guard let http = response as? HTTPURLResponse, http.statusCode == 200 else {
                    throw DDIError.downloadFailed(component.rawValue, "服务器没有返回完整文件。")
                }
                try Self.validateFile(temporary, component: component, expectedSize: expected)
                try Self.installFile(temporary, at: dest)
                onProgress(1)
                return
            } catch {
                if Task.isCancelled { throw CancellationError() }
                if let reason = guardDelegate.failure { throw DDIError.downloadFailed(component.rawValue, reason) }
                guard attempt < 3, error is URLError else { throw error }
                statusMessage = "正在重试 \(component.rawValue)（\(attempt)/2）"
                try await Task.sleep(nanoseconds: 1_000_000_000)
            }
        }
    }

    nonisolated static func requireSpace(for bytes: Int64, at directory: URL) throws {
        let values = try FileManager.default.attributesOfFileSystem(forPath: directory.path)
        let free = (values[.systemFreeSize] as? NSNumber)?.int64Value ?? 0
        guard free >= bytes + 64 * 1024 * 1024 else {
            throw DDIError.downloadFailed("镜像文件", "可用空间不足，需要文件大小加约 64 MB 临时空间。")
        }
    }

    nonisolated private static func validateFile(_ url: URL, component: Component, expectedSize: Int64 = -1) throws {
        let size = (try FileManager.default.attributesOfItem(atPath: url.path)[.size] as? NSNumber)?.int64Value ?? 0
        guard size > 0, expectedSize < 0 || Int64(size) == expectedSize else {
            throw DDIError.downloadFailed(component.rawValue, "文件为空或长度不完整。")
        }
        if component == .buildManifest {
            guard size < 16 * 1024 * 1024 else {
                throw DDIError.downloadFailed(component.rawValue, "清单文件过大。")
            }
            guard let manifest = try PropertyListSerialization.propertyList(from: Data(contentsOf: url), format: nil) as? [String: Any], !manifest.isEmpty else {
                throw DDIError.downloadFailed(component.rawValue, "清单格式无效。")
            }
        }
    }

    nonisolated private static func installFile(_ temporary: URL, at destination: URL) throws {
        if FileManager.default.fileExists(atPath: destination.path) {
            _ = try FileManager.default.replaceItemAt(destination, withItemAt: temporary)
        } else {
            try FileManager.default.moveItem(at: temporary, to: destination)
        }
    }

    /// Copy on a worker thread; the existing component stays intact until validation succeeds.
    func importComponent(_ component: Component, from url: URL) async throws {
        guard !isDownloading && !isImporting else { throw DDIError.downloadFailed("镜像文件", "已有文件操作正在进行。") }
        isImporting = true
        defer { isImporting = false }
        try await Self.copyComponent(component, from: url, to: Self.url(for: component))
    }

    nonisolated static func copyComponent(_ component: Component, from url: URL, to destination: URL) async throws {
        let worker = Task.detached(priority: .utility) {
            let scoped = url.startAccessingSecurityScopedResource()
            defer { if scoped { url.stopAccessingSecurityScopedResource() } }
            let directory = destination.deletingLastPathComponent()
            try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
            let size = (try FileManager.default.attributesOfItem(atPath: url.path)[.size] as? NSNumber)?.int64Value ?? 0
            try requireSpace(for: Int64(size), at: directory)
            let temporary = directory.appendingPathComponent("import-" + UUID().uuidString + ".partial")
            defer { try? FileManager.default.removeItem(at: temporary) }
            guard FileManager.default.createFile(atPath: temporary.path, contents: nil) else {
                throw DDIError.downloadFailed(component.rawValue, "无法创建临时文件。")
            }
            let source = try FileHandle(forReadingFrom: url)
            defer { try? source.close() }
            let target = try FileHandle(forWritingTo: temporary)
            defer { try? target.close() }
            while true {
                try Task.checkCancellation()
                guard let chunk = try source.read(upToCount: 1024 * 1024), !chunk.isEmpty else { break }
                try target.write(contentsOf: chunk)
            }
            try target.synchronize()
            try Task.checkCancellation()
            try validateFile(temporary, component: component, expectedSize: Int64(size))
            try installFile(temporary, at: destination)
        }
        try await withTaskCancellationHandler {
            try await worker.value
        } onCancel: { worker.cancel() }
    }

    static func removeAll() {
        try? FileManager.default.removeItem(at: rootDirectory)
    }
}

/// Bound temporary disk usage even if the server changes its response after HEAD.
private final class DDIDownloadGuard: NSObject, URLSessionDownloadDelegate, @unchecked Sendable {
    private let expected: Int64
    private let directory: URL
    private let lock = NSLock()
    private var reason: String?
    private var checkedBytes: Int64 = -8 * 1024 * 1024
    init(expected: Int64, directory: URL) { self.expected = expected; self.directory = directory }
    var failure: String? { lock.lock(); defer { lock.unlock() }; return reason }
    func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask, didFinishDownloadingTo location: URL) {}
    func urlSession(_ session: URLSession, downloadTask: URLSessionDownloadTask,
                    didWriteData bytesWritten: Int64, totalBytesWritten: Int64, totalBytesExpectedToWrite: Int64) {
        lock.lock()
        defer { lock.unlock() }
        if totalBytesWritten > expected || (totalBytesExpectedToWrite > 0 && totalBytesExpectedToWrite != expected) {
            reason = "下载长度与服务器预告不符，已停止；请重试。"
        } else if totalBytesWritten - checkedBytes >= 8 * 1024 * 1024 {
            checkedBytes = totalBytesWritten
            do { try DeveloperDiskImageStore.requireSpace(for: max(0, expected - totalBytesWritten), at: directory) }
            catch { reason = "剩余空间不足，已停止下载。" }
        }
        if reason != nil { downloadTask.cancel() }
    }
}
