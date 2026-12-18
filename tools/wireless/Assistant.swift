import Combine
import AppKit
import SwiftUI

struct Link: Decodable {
    var usb = false, online = false, listening = false, endpoint = "", live = false, enrolled = false, updated = 0.0
    var model = "", image = ""
    var canConnect: Bool { usb ? live : enrolled && !endpoint.isEmpty }
    var title: String {
        if online { return "无线已连接" }
        if usb { return listening ? "等待无线连接" : "USB 已连接" }
        return enrolled ? "无线未连接" : "等待 USB 连接或授权"
    }
    var hint: String {
        if online { return usb ? "已核对头显身份，可以拔下 USB 线。" : "可以通过 Wi-Fi 安装应用和调试。" }
        if usb { return live ? (listening ? "端口已开启，点击连接即可继续调试。" : "已自动读取地址，开启后即可拔线。") : "请先将头显接入与 Mac 相同的 Wi-Fi。" }
        return enrolled ? "重启或更换网络后，请插线重新读取地址。" : "插入数据线，在头显里允许 USB 调试。"
    }
}

final class Model: ObservableObject {
    @Published var link = Link()
    @Published var busy = ""
    @Published var notice = ""
    @Published var failed = false
    @Published var ready = false
    private var polling = false
    private var queued: String?
    private var expiry: DispatchWorkItem?
    func toast(_ text: String, error: Bool = false) {
        expiry?.cancel()
        notice = text
        failed = error
        let task = DispatchWorkItem { [weak self] in self?.notice = "" }
        expiry = task
        DispatchQueue.main.asyncAfter(deadline: .now() + (error ? 8 : 4), execute: task)
    }

    static func run(_ args: [String]) throws -> Data {
        guard let resources = Bundle.main.resourceURL else {
            throw NSError(domain:"PICO",code:2,userInfo:[NSLocalizedDescriptionKey:"找不到应用资源，请重新解压。"])
        }
        let p = Process(), pipe = Pipe()
        p.executableURL = resources.appendingPathComponent("bin/python3.12")
        p.arguments = ["-I", "-S", resources.appendingPathComponent("wireless.py").path] + args
        var environment = ProcessInfo.processInfo.environment
        environment["PATH"] = resources.appendingPathComponent("bin").path + ":/usr/bin:/bin"
        environment["FORGE_ROOT"] = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/PICO LinkDesk").path
        p.environment = environment
        p.standardOutput = pipe
        p.standardError = pipe
        do { try p.run() } catch { throw NSError(domain:"PICO",code:3,userInfo:[NSLocalizedDescriptionKey:"无法运行连接工具，请检查本机执行权限。"]) }
        let data = pipe.fileHandleForReading.readDataToEndOfFile()
        p.waitUntilExit()
        if p.terminationStatus != 0 {
            let msg = String(decoding: data, as: UTF8.self).split(separator:"\n").last.map(String.init).flatMap { $0.range(of:"[一-龥]",options:.regularExpression) == nil ? nil : $0 }
            throw NSError(domain:"PICO", code:1, userInfo:[NSLocalizedDescriptionKey:msg ?? "请检查头显和数据线。"])
        }
        return data
    }
    func perform(_ op: String = "status", quiet: Bool = false) {
        guard busy.isEmpty else { return }
        if polling {
            if !quiet && queued == nil { queued = op }
            return
        }
        if quiet { polling = true } else { busy = op; notice = "" }
        DispatchQueue.global(qos:.userInitiated).async {
            var message = "", problem = false
            if op != "status" {
                do {
                    let response = try Self.run([op])
                    message = String(decoding:response, as:UTF8.self).split(separator:"\n").first.map(String.init) ?? ""
                } catch { problem = true; message = error.localizedDescription }
            }
            let result = Result { try JSONDecoder().decode(Link.self, from: Self.run(["status","--json"])) }
            DispatchQueue.main.async { [message,problem] in
                self.busy = ""; self.polling = false
                defer {
                    if let next = self.queued {
                        self.queued = nil
                        if self.ready && (next == "status" || next == "off" || (next == "disconnect") == self.link.online) {
                            self.perform(next)
                        }
                    }
                }
                switch result {
                case .success(let current):
                    self.link = current; self.ready = true
                    if !message.isEmpty { self.toast(message, error:problem) }
                case .failure(let error):
                    self.ready = false
                    self.link = Link()
                    if !quiet || self.notice.isEmpty { self.toast(error is DecodingError ? "未能读取连接状态，请刷新重试。" : error.localizedDescription, error:true) }
                }
            }
        }
    }
}

private struct ConnectionLabelStyle: LabelStyle {
    func makeBody(configuration: Configuration) -> some View {
        HStack(spacing: 8) {
            configuration.icon.frame(width: 18)
            configuration.title
        }
    }
}

struct Dashboard: View {
    @ObservedObject var model: Model
    @State private var confirm = false
    private let timer = Timer.publish(every: 6, on:.main, in:.common).autoconnect()
    var body: some View {
        let s = model.link
        let busy = !model.busy.isEmpty
        let color = s.online ? Color.green : s.usb ? Color.blue : Color.secondary
        VStack(alignment:.leading,spacing:18) {
            HStack(spacing:14) {
                Group {
                    if (s.usb || s.online), !s.image.isEmpty,
                       let url = Bundle.main.url(forResource:s.image, withExtension:nil, subdirectory:"images"),
                       let photo = NSImage(contentsOf:url) {
                        Image(nsImage:photo).resizable().scaledToFit()
                    } else {
                        Image(systemName:"vision.pro.fill").font(.system(size:36)).foregroundStyle(.blue)
                    }
                }.frame(width:112,height:112)
                VStack(alignment:.leading,spacing:5) {
                    Text(s.model.isEmpty ? "PICO 头显" : s.model).lineLimit(1).minimumScaleFactor(0.7).font(.system(size:21,weight:.semibold))
                    HStack(spacing:6) {
                        Circle().fill(color).frame(width:8,height:8)
                        Text(model.ready ? s.title : busy ? "正在读取头显…" : "无法读取状态").font(.system(size:13,weight:.medium))
                    }
                }
                Spacer()
                if busy { ProgressView().controlSize(.small) }
                Button { model.perform() } label:{ Image(systemName:"arrow.clockwise") }.help("刷新连接状态").accessibilityLabel("刷新连接状态").keyboardShortcut("r")
            }
            VStack(spacing:12) {
                HStack {
                    Label("无线地址",systemImage:"wifi")
                    Spacer()
                    Text(s.endpoint.isEmpty ? "未获取" : s.endpoint).monospacedDigit().textSelection(.enabled)
                    Button {
                        NSPasteboard.general.clearContents()
                        NSPasteboard.general.setString(s.endpoint, forType:.string)
                        model.toast("地址已复制")
                    } label:{ Image(systemName:"doc.on.doc") }.buttonStyle(.plain).disabled(s.endpoint.isEmpty).help("复制地址").accessibilityLabel("复制地址")
                }
                Divider()
                HStack {
                    Label("地址来源",systemImage:"cable.connector")
                    Spacer()
                    Text(s.live ? "USB 实时读取" : s.online ? "无线已核验" : s.endpoint.isEmpty ? "等待头显" : "上次记录")
                    if s.live {
                        Text(Date(),format:.dateTime.hour().minute()).foregroundStyle(Color.primary.opacity(0.77))
                    } else if s.updated>0 {
                        Text(Date(timeIntervalSince1970:s.updated),format:.dateTime.month().day().hour().minute()).foregroundStyle(Color.primary.opacity(0.77))
                    }
                }
                Divider()
                HStack {
                    Label("USB 连接",systemImage:"externaldrive.connected.to.line.below")
                    Spacer()
                    Text(s.usb ? "已授权" : "未连接")
                }
            }
            .labelStyle(ConnectionLabelStyle())
            .padding(16).background(.background,in:RoundedRectangle(cornerRadius:13))
            Text(model.ready ? s.hint : busy ? "正在核对设备身份及无线连接…" : "请检查设备授权及项目工具是否可用。").foregroundStyle(Color.primary.opacity(0.77))
            HStack(spacing:10) {
                Button {
                    if s.online { model.perform("disconnect") }
                    else { model.perform(s.usb ? "on" : "connect") }
                } label: {
                    Label(s.online ? "断开连接" : s.usb && !s.listening ? "开启并连接" : "无线连接",systemImage:s.online ? "wifi.slash" : "wifi")
                        .frame(maxWidth:.infinity)
                }.buttonStyle(.borderedProminent).disabled(!s.online && !s.canConnect)
                Button { confirm = true } label: {
                    Label("关闭无线调试",systemImage:"power").frame(maxWidth:.infinity)
                }.disabled(!s.online && !s.listening && (!s.enrolled || s.usb))
            }.controlSize(.large).disabled(!model.ready)
            Text("断开只影响本机，关闭会停止头显的无线调试。\n连接未加密，请仅在可信网络使用。")
                .font(.callout).foregroundStyle(Color.primary.opacity(0.77)).fixedSize(horizontal:false,vertical:true)
        }.padding(24).frame(width:460).disabled(busy)
        .overlay(alignment:.topTrailing) {
            if !model.notice.isEmpty {
                Text(model.notice).font(.callout).foregroundStyle(model.failed ? Color.red : Color.primary)
                    .padding(12).frame(maxWidth:265).background(.regularMaterial,in:RoundedRectangle(cornerRadius:12))
                    .shadow(color:.black.opacity(0.14),radius:8).padding(12).allowsHitTesting(false)
            }
        }
        .alert("关闭头显的无线调试？",isPresented:$confirm) {
            Button("取消",role:.cancel){}
            Button("关闭无线调试",role:.destructive){model.perform("off")}
        } message: { Text("所有无线调试连接将断开。下次开启需要用 USB 连接头显。") }
        .onAppear { if !model.ready { model.perform() } }
        .onReceive(timer) { _ in if !confirm { model.perform(quiet:true) } }
    }
}

@main struct Assistant: App {
    @StateObject var model = Model()
    var body: some Scene {
        Window("PICO 无线调试",id:"main") { Dashboard(model:model) }
            .windowResizability(.contentSize)
    }
}
