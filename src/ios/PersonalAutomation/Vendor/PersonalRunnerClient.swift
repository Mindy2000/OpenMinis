// Adapted from iCTRL c1e4268; Apache-2.0. See LICENSE-iCTRL.txt.
import CryptoKit
import Foundation

/// Read-only authenticated status probe using the task CLI's existing local credential.
/// Protocol and verification are reused from the pinned iCTRL client.
final class PersonalRunnerClient {
    enum Failure: LocalizedError, Equatable {
        /// Nothing answers on the port: the runner isn't running.
        case notRunning
        /// No key yet; `pair()` first.
        case notPaired
        /// The runner no longer accepts our key (revoked, expired, reinstalled).
        case keyRejected
        case pairDenied
        /// Another request is waiting, or one was just refused.
        case pairUnavailable(retryAfter: Int, busy: Bool)
        case server(String)

        var errorDescription: String? {
            switch self {
            case .notRunning: return "The runner is not running."
            case .notPaired: return "Not connected to the runner."
            case .keyRejected: return "The runner no longer accepts this app's key."
            case .pairDenied: return "The request was refused or not answered in time."
            case .pairUnavailable(let s, let busy):
                return busy ? "Another request is waiting for approval (retry in \(s)s)."
                            : "A request was just refused; retry in \(s)s."
            case .server(let m): return m
            }
        }
    }

    private struct Record { var key: String; var tok: String }
    let port = 8200
    private var record: Record?

    /// Read the SAME credential used by the phone's command tool. Never export it
    /// or create a separate management pairing that could falsely imply task readiness.
    init(deviceID: String? = nil) {
        let url = RootfsManager.shared.dataPath.appendingPathComponent("root/.ictrl/token.json")
        if let size = try? url.resourceValues(forKeys: [.fileSizeKey]).fileSize, size < 1024 * 1024,
           let data = try? Data(contentsOf: url),
           let records = try? JSONSerialization.jsonObject(with: data) as? [String: [String: Any]],
           let item = ([deviceID.map { "device:" + $0 }, deviceID.map { "nearby:" + $0 }, "127.0.0.1:8200"]
                .compactMap { $0 }.compactMap { records[$0] }.first(where: {
                    ($0["key"] as? String)?.count == 64 && ($0["tok"] as? String)?.count == 8
                })),
           let key = item["key"] as? String, key.count == 64,
           let tok = item["tok"] as? String, tok.count == 8 {
            record = Record(key: key, tok: tok)
        }
    }
    var isPaired: Bool { record != nil }
    private func forget() { record = nil }

    // MARK: - RPC

    /// One enveloped JSON-RPC call; returns its `result` object.
    func call(_ method: String, _ params: [String: Any] = [:], timeout: TimeInterval = 15) async throws -> [String: Any] {
        guard let record, let key = Data(personalHexString: record.key), let tok4 = Data(personalHexString: record.tok),
              let nonce = PersonalRunnerEnvelope.randomBytes(16) else { throw Failure.notPaired }

        let request: [String: Any] = ["jsonrpc": "2.0", "method": method, "params": params, "id": 1]
        let plaintext = try JSONSerialization.data(withJSONObject: request)
        let ts = UInt64(Date().timeIntervalSince1970)
        let kEnc = PersonalRunnerEnvelope.hmac(key, Data(PersonalRunnerEnvelope.labelEncRequest.utf8) + nonce)
        let kMac = PersonalRunnerEnvelope.hmac(key, Data(PersonalRunnerEnvelope.labelMac.utf8) + nonce)
        let ct = PersonalRunnerEnvelope.keystreamXOR(key: kEnc, nonce: nonce, data: plaintext)
        let tag = PersonalRunnerEnvelope.hmac(kMac, Data("v1".utf8) + tok4 + PersonalRunnerEnvelope.be64(ts) + nonce + ct)

        let (status, body) = try await post("/rpc", json: [
            "v": 1, "tok": record.tok, "ts": Int(ts), "nonce": nonce.personalHexString,
            "ct": ct.base64EncodedString(), "tag": tag.personalHexString,
        ], timeout: timeout)

        if status == 401 {
            // Revoked from elsewhere, expired, or the runner was reinstalled:
            // the key is dead for good, so drop it rather than retry with it.
            forget()
            throw Failure.keyRejected
        }
        guard status == 200 else { throw Failure.server(Self.message(body, status: status)) }

        guard let respCtB64 = body["ct"] as? String, let respCt = Data(base64Encoded: respCtB64),
              let respTagHex = body["tag"] as? String, let respTag = Data(personalHexString: respTagHex),
              PersonalRunnerEnvelope.tagMatches(respTag, message: Data("resp".utf8) + nonce + respCt, key: kMac) else {
            throw Failure.server("Response failed verification")
        }
        let kEncResp = PersonalRunnerEnvelope.hmac(key, Data(PersonalRunnerEnvelope.labelEncResponse.utf8) + nonce)
        let decoded = PersonalRunnerEnvelope.keystreamXOR(key: kEncResp, nonce: nonce, data: respCt)
        guard let reply = try JSONSerialization.jsonObject(with: decoded) as? [String: Any] else {
            throw Failure.server("Malformed response")
        }
        if let error = reply["error"] as? [String: Any] {
            throw Failure.server(error["message"] as? String ?? "RPC error")
        }
        return reply["result"] as? [String: Any] ?? [:]
    }

    // MARK: - HTTP

    private func post(_ path: String, json: [String: Any], timeout: TimeInterval) async throws -> (Int, [String: Any]) {
        var request = URLRequest(url: URL(string: "http://127.0.0.1:\(port)\(path)")!)
        request.httpMethod = "POST"
        request.timeoutInterval = timeout
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try JSONSerialization.data(withJSONObject: json)
        do {
            let (data, response) = try await URLSession.shared.data(for: request)
            let status = (response as? HTTPURLResponse)?.statusCode ?? 0
            let body = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? [:]
            return (status, body)
        } catch let error as URLError where [.cannotConnectToHost, .networkConnectionLost,
                                             .cannotFindHost, .notConnectedToInternet].contains(error.code) {
            throw Failure.notRunning
        }
    }

    private static func message(_ body: [String: Any], status: Int) -> String {
        if let error = body["error"] as? [String: Any], let message = error["message"] as? String { return message }
        return "HTTP \(status)"
    }
}
