#!/usr/bin/env python3
"""Run production storage/permission code against isolated local fixtures. No app data."""
from pathlib import Path
import subprocess, tempfile, os, threading, plistlib, time, sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
ROOT=Path(__file__).resolve().parents[2]

manifest_bytes = plistlib.dumps({'BuildIdentities': ['network fixture']})
counts = {}
class Fixture(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    def log_message(self, *args): pass
    def do_HEAD(self):
        self.send_response(200)
        if self.path != '/unknown': self.send_header('Content-Length', str(8*1024*1024 if self.path == '/slow' else len(manifest_bytes)))
        self.end_headers()
    def do_GET(self):
        counts[self.path] = counts.get(self.path, 0)+1
        self.send_response(200)
        if self.path == '/oversized': data = manifest_bytes*2
        elif self.path == '/slow': data = b'a'*(8*1024*1024)
        else: data = manifest_bytes
        self.send_header('Content-Length', str(len(data))); self.end_headers()
        try:
            if self.path == '/retry' and counts[self.path] == 1:
                self.wfile.write(data[:20]); self.wfile.flush(); self.close_connection = True; return
            if self.path == '/slow':
                for offset in range(0,len(data),65536):
                    self.wfile.write(data[offset:offset+65536]); self.wfile.flush(); time.sleep(.02)
            else:self.wfile.write(data)
        except (BrokenPipeError,ConnectionResetError,OSError):pass
class FixtureServer(ThreadingHTTPServer):
    def handle_error(self, request, address):
        if isinstance(sys.exc_info()[1], (ConnectionResetError, BrokenPipeError)): return
        super().handle_error(request, address)
server = FixtureServer(('127.0.0.1',0), Fixture)
threading.Thread(target=server.serve_forever, daemon=True).start()
def section(path, end=None):
    s=(ROOT/path).read_text()
    if end:s=s[:s.index(end)]
    return s.replace('import SwiftUI','import Combine')
source='''import Foundation
import Combine
struct AppLogger { init(category: String) {} ; func info(_ value: String) {} }
enum DDIError: Error { case downloadFailed(String, String) }
enum SubAgentDefinition { static let toolName = "subagent_task" }
'''
source+=section('src/ios/PersonalAutomation/Vendor/DeveloperDiskImageStore.swift')
source+=section('src/ios/PersonalAutomation/PersonalTaskTemplates.swift','struct PersonalTaskTemplatesView')
source+=section('src/ios/Agent/Offload/OffloadPermissionManager.swift')
source+=section('src/ios/PersonalAutomation/PersonalFeatureDefaults.swift')
source+=section('src/ios/PersonalAutomation/PersonalExecutionScope.swift','struct PersonalExecutionScopeView')
source+=r'''
@main struct Tests {
    @MainActor static func main() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: root) }
        let file = root.appendingPathComponent("templates.json")
        let store = PersonalTaskTemplateStore(file: file)
        let first = PersonalTaskTemplate(title: "中文任务", prompt: "检查进度，不发送消息。")
        try store.save(first)
        try store.save(PersonalTaskTemplate(title: "另一项", prompt: "保持此项"))
        var edited = first; edited.prompt = "修改后的内容"
        try store.save(edited)
        let reloaded = PersonalTaskTemplateStore(file: file)
        precondition(reloaded.items.count == 2 && reloaded.items[0].prompt == edited.prompt)
        do { try store.save(PersonalTaskTemplate(title: " ", prompt: "text")); fatalError("empty title accepted") } catch {}
        try reloaded.delete([first.id])
        precondition(PersonalTaskTemplateStore(file: file).items.count == 1)
        let invalid = Data("not valid json".utf8); try invalid.write(to: file)
        let corrupt = PersonalTaskTemplateStore(file: file)
        precondition(corrupt.loadError != nil)
        do { try corrupt.save(first); fatalError("overwrote corrupt file") } catch {}
        precondition(try Data(contentsOf: file) == invalid)
        print("PASS templates: create/edit/reload/delete/invalid input/corruption preservation")

        let manifest = root.appendingPathComponent("source.plist")
        let destination = root.appendingPathComponent("ddi/BuildManifest.plist")
        let good = try PropertyListSerialization.data(fromPropertyList: ["BuildIdentities": ["fixture"]], format: .xml, options: 0)
        try good.write(to: manifest)
        try await DeveloperDiskImageStore.copyComponent(.buildManifest, from: manifest, to: destination)
        precondition(try Data(contentsOf: destination) == good)
        try Data("invalid plist".utf8).write(to: manifest)
        do { try await DeveloperDiskImageStore.copyComponent(.buildManifest, from: manifest, to: destination); fatalError("invalid manifest replaced good one") } catch {}
        precondition(try Data(contentsOf: destination) == good)
        try Data().write(to: manifest)
        do { try await DeveloperDiskImageStore.copyComponent(.image, from: manifest, to: destination); fatalError("empty file accepted") } catch {}
        let next = try PropertyListSerialization.data(fromPropertyList: ["BuildIdentities": ["new fixture"]], format: .binary, options: 0)
        try next.write(to: manifest)
        try await DeveloperDiskImageStore.copyComponent(.buildManifest, from: manifest, to: destination)
        precondition(try Data(contentsOf: destination) == next)
        let free = (try FileManager.default.attributesOfFileSystem(forPath: root.path)[.systemFreeSize] as! NSNumber).int64Value
        do { try DeveloperDiskImageStore.requireSpace(for: free, at: root); fatalError("low space accepted") } catch {}
        let huge = root.appendingPathComponent("sparse-source")
        FileManager.default.createFile(atPath: huge.path, contents: nil)
        let handle = try FileHandle(forWritingTo: huge); try handle.truncate(atOffset: 128 * 1024 * 1024); try handle.close()
        let task = Task { try await DeveloperDiskImageStore.copyComponent(.image, from: huge, to: destination) }
        task.cancel()
        do { try await task.value; fatalError("cancelled import completed") } catch {}
        precondition(try Data(contentsOf: destination) == next)
        precondition(try FileManager.default.contentsOfDirectory(atPath: destination.deletingLastPathComponent().path).filter { $0.hasSuffix(".partial") }.isEmpty)
        print("PASS DDI: import/atomic replace/empty & invalid rejection/space/cancellation/temp cleanup")

        let base = URL(string: ProcessInfo.processInfo.environment["PERSONAL_TEST_DDI_URL"]!)!
        let downloader = DeveloperDiskImageStore()
        let networkFile = root.appendingPathComponent("network.plist")
        try await downloader.downloadComponent(.buildManifest, from: base.appendingPathComponent("valid"), to: networkFile)
        let networkGood = try Data(contentsOf: networkFile)
        try await downloader.downloadComponent(.buildManifest, from: base.appendingPathComponent("retry"), to: networkFile)
        precondition(try Data(contentsOf: networkFile) == networkGood)
        for route in ["oversized", "unknown"] {
            do {
                try await downloader.downloadComponent(.buildManifest, from: base.appendingPathComponent(route), to: networkFile)
                fatalError("invalid download accepted: " + route)
            } catch {}
            precondition(try Data(contentsOf: networkFile) == networkGood)
        }
        let download = Task { try await downloader.downloadComponent(.image, from: base.appendingPathComponent("slow"), to: networkFile) }
        try await Task.sleep(nanoseconds: 150_000_000)
        download.cancel()
        do { try await download.value; fatalError("cancelled download completed") } catch {}
        precondition(try Data(contentsOf: networkFile) == networkGood)
        print("PASS network DDI: disk download/retry/inconsistent size/unknown size/cancellation/old file preserved")

        let suite = "personal-test-" + UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        let manager = OffloadPermissionManager(defaults: defaults)
        PersonalFeatureDefaults.apply(to: defaults)
        precondition(defaults.bool(forKey: "memory.global.enabled"))
        precondition(defaults.bool(forKey: "agent.tools.agents.enabled"))
        precondition(manager.permissionLevel(for: PersonalExecutionScope.commands.key) == .askOnce)
        precondition(manager.permissionLevel(for: PersonalExecutionScope.browser.key) == .askOnce)
        precondition(manager.permissionLevel(for: PersonalExecutionScope.memory.key) == .bypass)
        precondition(OffloadPermissionManager.allCommands.contains { $0.name == "apple-bluetooth" })
        precondition(!OffloadPermissionManager.allCommands.contains { $0.name == "apple-healthkit" })
        precondition(PersonalExecutionScope.category(tool: "memory_write", arguments: [:]) == .memory)
        defaults.set(false, forKey: "memory.global.enabled")
        PersonalFeatureDefaults.apply(to: defaults)
        precondition(!defaults.bool(forKey: "memory.global.enabled"))
        print("PASS personal selection: requested startup defaults, isolated memory policy and one-time migration")
        func allowed(_ result: PermissionResult) -> Bool { if case .allowed = result { return true }; return false }
        precondition(allowed(await manager.checkPermission(for: "test", sessionId: "one")))
        manager.setPermissionLevel(.notAllowed, for: "test")
        precondition(!allowed(await manager.checkPermission(for: "test", sessionId: "one")))
        manager.setPermissionLevel(.askOnce, for: "test")
        let a = Task { await manager.checkPermission(for: "test", sessionId: "one", singleUse: true) }
        while manager.pendingRequest == nil { await Task.yield() }
        let firstID = manager.pendingRequest!.id
        let b = Task { await manager.checkPermission(for: "test", sessionId: "two", singleUse: true) }
        for _ in 0..<20 { await Task.yield() }
        precondition(manager.pendingRequest?.id == firstID)
        manager.respond(to: firstID, allowed: true)
        precondition(allowed(await a.value))
        while manager.pendingRequest == nil { await Task.yield() }
        b.cancel()
        precondition(!allowed(await b.value))
        precondition(manager.pendingRequest == nil)
        let c = Task { await manager.checkPermission(for: "test", sessionId: "one", singleUse: true) }
        while manager.pendingRequest == nil { await Task.yield() }
        manager.respond(to: manager.pendingRequest!.id, allowed: false)
        precondition(!allowed(await c.value)) // single-use grant never becomes a session grant
        let d = Task { await manager.checkPermission(for: "test", sessionId: "one") }
        while manager.pendingRequest == nil { await Task.yield() }
        manager.respond(to: manager.pendingRequest!.id, allowed: true)
        precondition(allowed(await d.value))
        precondition(allowed(await manager.checkPermission(for: "test", sessionId: "one")))
        manager.setPermissionLevel(.askOnce, for: "test") // changing rules revokes prior session grants
        let e = Task { await manager.checkPermission(for: "test", sessionId: "one") }
        while manager.pendingRequest == nil { await Task.yield() }
        let queued = Task { await manager.checkPermission(for: "test", sessionId: "queued", singleUse: true) }
        for _ in 0..<20 { await Task.yield() }
        queued.cancel()
        precondition(!allowed(await queued.value))
        e.cancel()
        precondition(!allowed(await e.value))
        precondition(PersonalExecutionScope.category(tool: "shell_execute", arguments: [:]) == .commands)
        precondition(PersonalExecutionScope.category(tool: "file_write", arguments: [:]) == .writing)
        precondition(PersonalExecutionScope.category(tool: "browser_use", arguments: [:]) == .browser)
        precondition(PersonalExecutionScope.category(tool: "user_ask", arguments: [:]) == nil)
        precondition(PersonalExecutionScope.category(tool: "new_tool", arguments: [:]) == .other)
        precondition(PersonalExecutionScope.category(tool: "subagent_task", arguments: ["action": "resume"]) == .delegation)
        precondition(PersonalExecutionScope.category(tool: "subagent_task", arguments: ["action": "cancel"]) == nil)
        print("PASS permissions: allow/deny/queue/cancel active & queued/single-use/session grants/rule change/category mapping")
    }
}
'''
# precondition's autoclosure is synchronous/nonthrowing; evaluate async/throwing expressions first.
lines=[]
for i,line in enumerate(source.splitlines()):
    stripped=line.strip()
    if stripped.startswith('precondition(') and ('await ' in stripped or 'try ' in stripped):
        # All these assertions are one-line expressions with an optional comment.
        code=stripped.split(' //')[0]
        expr=code[len('precondition('):-1]
        lines.append('        let assertion'+str(i)+' = '+expr)
        lines.append('        precondition(assertion'+str(i)+')')
    else:lines.append(line)
source='\n'.join(lines)+'\n'
with tempfile.TemporaryDirectory(prefix='personal-model-tests-') as tmp:
    tmp=Path(tmp); (tmp/'Tests.swift').write_text(source)
    subprocess.run(['xcrun','swiftc','-D','MINIS_PERSONAL_TEAM','-parse-as-library','-module-cache-path',str(tmp/'cache'),str(tmp/'Tests.swift'),'-o',str(tmp/'Tests')],check=True)
    subprocess.run([str(tmp/'Tests')],check=True,timeout=30,env={**os.environ,'PERSONAL_TEST_DDI_URL':f'http://127.0.0.1:{server.server_port}'})
    assert counts.get('/retry') == 2, counts
    assert counts.get('/unknown',0) == 0, counts
server.shutdown()
