#!/usr/bin/env python3
"""Exercise the production acceptance/receipt guard with a stub task body (no UIKit)."""
from pathlib import Path
import subprocess,tempfile
ROOT=Path(__file__).resolve().parents[2]
s=(ROOT/'src/ios/Debug/DebugRPCProviderChat.swift').read_text()
start=s.index('    private static var promptReceipts:')
end=s.index('        let prompt = try require(params["prompt"]',start)
source='''import Foundation
struct DebugRPCErr: Error { let code: Int; init(_ code: Int, _ message: String) { self.code = code } }
@MainActor final class UIApplication {
    static let shared = UIApplication()
    enum State { case active, background }
    var applicationState: State = .active
}
@MainActor enum GuardUnderTest {
    static var accepted = 0
'''+s[start:end]+'''
        await Task.yield()
        accepted += 1
        return receipt(["sessionId": UUID().uuidString])
    }
}
@main struct Tests {
    @MainActor static func main() async throws {
        let id = UUID().uuidString
        let first = try await GuardUnderTest.prompt(params: ["requestId": id, "requestExpiresAt": Date().timeIntervalSince1970 + 1])
        try await Task.sleep(nanoseconds: 1_100_000_000)
        let retry = try await GuardUnderTest.prompt(params: ["requestId": id, "requestExpiresAt": Date().timeIntervalSince1970 - 1])
        precondition(first["sessionId"] as? String == retry["sessionId"] as? String)
        UIApplication.shared.applicationState = .background
        let background = try await GuardUnderTest.prompt(params: ["requestId": id, "requestExpiresAt": Date().timeIntervalSince1970 - 1])
        precondition(first["sessionId"] as? String == background["sessionId"] as? String)
        precondition(GuardUnderTest.accepted == 1)
        do {
            _ = try await GuardUnderTest.prompt(params: ["requestId": "new-background", "requestExpiresAt": Date().timeIntervalSince1970 + 10])
            fatalError("accepted new background task")
        } catch let error as DebugRPCErr { precondition(error.code == -32020) }
        UIApplication.shared.applicationState = .active
        do {
            _ = try await GuardUnderTest.prompt(params: ["requestId": "new-expired", "requestExpiresAt": Date().timeIntervalSince1970 - 1])
            fatalError("accepted expired task")
        } catch let error as DebugRPCErr { precondition(error.code == -32022) }
        precondition(GuardUnderTest.accepted == 1)
        let concurrentID = UUID().uuidString
        let a = Task { try await GuardUnderTest.prompt(params: ["requestId": concurrentID]) }
        let b = Task { try await GuardUnderTest.prompt(params: ["requestId": concurrentID]) }
        for task in [a,b] {
            do { _ = try await task.value }
            catch let error as DebugRPCErr { precondition(error.code == -32021) }
        }
        precondition(GuardUnderTest.accepted == 2)
        print("PASS receipt guard: expired receipt/background receipt/no duplicate/new expiry/new background/concurrent acceptance")
    }
}
'''
with tempfile.TemporaryDirectory(prefix='receipt-guard-test-') as temp:
    p=Path(temp);(p/'Tests.swift').write_text(source)
    subprocess.run(['xcrun','swiftc','-parse-as-library','-module-cache-path',str(p/'cache'),str(p/'Tests.swift'),'-o',str(p/'Tests')],check=True)
    subprocess.run([str(p/'Tests')],check=True,timeout=20)
