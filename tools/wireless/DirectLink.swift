import AppKit
import Darwin
import SwiftUI

private struct DirectRequest: Encodable {
    let op: String
    var token: String? = nil
    var usbToken: String? = nil
    var wirelessToken: String? = nil
}

private struct DirectReply<Value: Decodable>: Decodable {
    let ok: Bool
    let error: String?
    let data: Value?
}

private struct DirectLinkError: LocalizedError {
    let errorDescription: String?
    init(_ message: String) { errorDescription = message }
}

private final class DirectLinkProcess {
    private let process: Process
    private let input: FileHandle
    private let output: FileHandle
    private let termination: NSObjectProtocol
    private var unread = Data()

    init() throws {
        let stdin = Pipe()
        let stdout = Pipe()
        let process = try Model.process([],script:"direct_session.py",pipe:stdout)
        process.standardInput = stdin
        process.standardError = FileHandle.nullDevice
        let writer = stdin.fileHandleForWriting
        guard fcntl(writer.fileDescriptor,F_SETNOSIGPIPE,1) != -1 else {
            throw DirectLinkError("无法创建头显助手的通信通道。")
        }
        try process.run()
        self.process = process
        input = writer
        output = stdout.fileHandleForReading
        termination = NotificationCenter.default.addObserver(
            forName:NSApplication.willTerminateNotification,object:nil,queue:nil
        ) { _ in
            try? writer.close()
        }
    }

    deinit {
        NotificationCenter.default.removeObserver(termination)
        try? input.close()
        try? output.close()
    }

    var running: Bool { process.isRunning }

    func request<Value: Decodable>(_ request: DirectRequest, as: Value.Type) throws -> Value {
        var bytes = try JSONEncoder().encode(request)
        bytes.append(0x0a)
        try input.write(contentsOf:bytes)
        while true {
            if let end = unread.firstIndex(of:0x0a) {
                let line = Data(unread[..<end])
                unread.removeSubrange(...end)
                let reply = try JSONDecoder().decode(DirectReply<Value>.self,from:line)
                if reply.ok, let value = reply.data { return value }
                throw DirectLinkError(reply.error ?? "头显助手未返回操作结果。")
            }
            let chunk = output.availableData
            guard !chunk.isEmpty, unread.count + chunk.count <= 64 * 1024 * 1024 else {
                throw CocoaError(.fileReadCorruptFile)
            }
            unread.append(chunk)
        }
    }
}

final class DirectSession: ObservableObject {
    struct Status: Decodable {
        let awakeRevision: String?
        let paired: Bool, online: Bool, host: String
        let awaitingConfirmation: Bool?
        let headsetToken: String?
        var hasPairing: Bool { paired || awaitingConfirmation == true }
        var verifiedHeadsetToken: String? {
            guard paired, online, let headsetToken, !headsetToken.isEmpty else { return nil }
            return headsetToken
        }
    }

    @Published private(set) var status: Status?
    @Published private(set) var pending: String?
    private let queue = DispatchQueue(label:"com.picoforge.wireless.direct",qos:.userInitiated)
    private var worker: DirectLinkProcess?
    private var checking = false

    private func request<Value: Decodable>(_ request: DirectRequest, _ type: Value.Type, completion: @escaping (Result<Value,Error>) -> Void) {
        queue.async {
            let result = Result {
                do {
                    if self.worker?.running != true { self.worker = try DirectLinkProcess() }
                    guard let worker = self.worker else { throw DirectLinkError("无法启动头显助手。") }
                    return try worker.request(request,as:Value.self)
                } catch let error as DirectLinkError {
                    throw error
                } catch {
                    self.worker = nil
                    throw DirectLinkError("头显助手通信中断，请重试。")
                }
            }
            DispatchQueue.main.async { completion(result) }
        }
    }

    func isOtherHeadset(_ model: Model) -> Bool {
        guard let current = model.link.target, let paired = status?.headsetToken, !paired.isEmpty else { return false }
        return current != paired
    }

    func pairingText(_ model: Model) -> String {
        guard let state = status else { return "检测中" }
        if isOtherHeadset(model) { return "未配对" }
        if state.awaitingConfirmation == true { return "等待确认" }
        if model.currentPairingNeedsRepair { return "需重新配对" }
        return state.paired ? "已配对" : "未配对"
    }

    func connectionText(_ model: Model) -> String {
        guard let state = status else { return "检测中" }
        if isOtherHeadset(model) { return "未配对" }
        if state.awaitingConfirmation == true { return "等待确认" }
        if model.currentPairingNeedsRepair { return "需重新配对" }
        guard state.paired else { return "未配对" }
        return state.online ? "已连接" : "未连接"
    }

    func refresh(_ link: Link? = nil) {
        guard !checking, pending == nil else { return }
        checking = true
        request(DirectRequest(op:"status", usbToken:link.map { $0.usbConnected ? ($0.target ?? "") : "" }, wirelessToken:link.map { $0.wifiConnected ? ($0.target ?? "") : "" }),Status.self) { result in
            self.checking = false
            switch result {
            case .success(let status):
                self.status = status
            case .failure: self.status = nil
            }
        }
    }

    private func perform(_ request: DirectRequest, pending title: String, model: Model, done: (() -> Void)? = nil) {
        guard pending == nil else { return }
        model.notice = ""
        pending = title
        self.request(request,String.self) { result in
            self.pending = nil
            switch result {
            case .success(let message):
                model.toast(message)
                done?()
            case .failure(let error): model.toast(error.localizedDescription,error:true)
            }
            self.refresh(model.link)
        }
    }

    func pair(_ token: String, using model: Model) {
        guard model.ready, model.link.autoAvailable == true, model.link.autoToken == token else {
            model.toast("USB 头显连接已变化，请重新连接后再配对。",error:true)
            return
        }
        perform(DirectRequest(op:"pair",token:token),pending:"正在启动头显配对，请在头显中确认…",model:model)
    }

    func unpair(using model: Model) {
        perform(DirectRequest(op:"unpair"),pending:"正在解除头显助手配对…",model:model) {
            self.status = nil
        }
    }
}

struct DirectLinkRows: View {
    @ObservedObject var model: Model
    @ObservedObject var session: DirectSession
    @State private var confirmingUnpair = false

    var body: some View {
        let hasPairing = session.status?.hasPairing == true && !session.isOtherHeadset(model)
        let status = session.pairingText(model)
        VStack(alignment:.leading,spacing:6) {
            HStack(spacing:DeskControlStyle.actionGap) {
                DeviceRowLabel(title:"电脑与头显配对",icon:"pair")
                Spacer()
                Text(status)
                    .foregroundStyle(status == "已配对" ? Color.green : Color.secondary)
                DeskAction(hasPairing ? "重新配对" : "USB 配对",icon:"link") { model.showDirectPairing() }
                    .disabled(!model.ready || !model.link.usbConnected || session.status?.awaitingConfirmation == true)
                if hasPairing {
                    DeskAction("解除配对",icon:"link.badge.minus",role:.destructive) { confirmingUnpair = true }
                }
            }
            if hasPairing && !model.link.usbConnected {
                Text("USB 连接时才能重新配对。").font(.callout).foregroundStyle(.secondary)
            }
        }
        .disabled(session.pending != nil)
        .alert("解除头显助手配对？",isPresented:$confirmingUnpair) {
            Button("取消",role:.cancel) {}
            Button("解除配对",role:.destructive) { session.unpair(using:model) }
        } message: {
            Text("解除后需通过 USB 重新配对。")
        }
    }
}
