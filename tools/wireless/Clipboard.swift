import AppKit
import SwiftUI

struct ClipboardSection: View {
    @ObservedObject var model: Model
    let target: String?
    @FocusState private var editingText: Bool
    @State private var text = ""
    @State private var image: NSImage?
    @State private var images = false
    @State private var busy = false

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Label("双向剪贴板",deskImage:"doc.on.clipboard").font(.title3.bold())
                Spacer()
                DeskCapsules(title:"内容类型",selection:$images,first:("文字",false),second:("图片",true)).frame(height:DeskControlStyle.height)
            }
            Group {
                if images {
                    VStack {
                        if let image {
                            Image(nsImage: image).resizable().scaledToFit()
                        } else {
                            Image(deskName:"photo",side:30).foregroundStyle(.secondary)
                        }
                        Text("发送后，头显相册会保留一份图片。").font(.caption).foregroundStyle(.secondary)
                    }
                } else {
                    ZStack(alignment:.topLeading) {
                        TextEditor(text: $text)
                            .focused($editingText)
                            .font(.body)
                            .lineSpacing(3)
                            .scrollContentBackground(.hidden)
                            .accessibilityLabel("剪贴板文字")
                        if text.isEmpty && !editingText { Text("输入文字，或切换到图片后粘贴…").font(.body).foregroundStyle(.secondary).padding(.leading,5).allowsHitTesting(false) }
                    }
                }
            }
            .padding(8).frame(maxWidth: .infinity).frame(height: 86)
            .background(Color(nsColor:.textBackgroundColor))
            .overlay(RoundedRectangle(cornerRadius: 7).stroke(Color.gray.opacity(0.32)))
            HStack(spacing:DeskControlStyle.actionGap) {
                DeskAction("粘贴电脑内容",icon:"clipboard") {
                    if images, let value = NSImage(pasteboard: .general) {
                        image = value
                    } else if !images, let value = NSPasteboard.general.string(forType: .string) {
                        text = value
                    } else {
                        model.toast(images ? "电脑剪贴板没有图片。" : "电脑剪贴板没有文字。", error: true)
                    }
                }
                Spacer()
                DeskAction("从头显读取",icon:"arrow.down.circle") { transfer(send: false) }.disabled(target == nil)
                DeskAction("发送到头显",icon:"arrow.up",prominent:true) { transfer(send: true) }
                    .disabled(target == nil || (images ? image == nil : text.isEmpty))
            }
        }.disabled(busy)
        .preference(key: DeskLoadingKey.self, value: busy)
    }

    private func transfer(send: Bool) {
        guard !busy, let target, model.link.target == target, model.ready else {
            model.toast("请先连接头显。", error: true)
            return
        }
        let picture = images
        var payload = Data()
        if send {
            if picture {
                guard let tiff = image?.tiffRepresentation, let bitmap = NSBitmapImageRep(data: tiff),
                      let png = bitmap.representation(using: .png, properties: [:]) else {
                    model.toast("无法转换这张图片。", error: true)
                    return
                }
                payload = png
            } else { payload = Data(text.utf8) }
            guard payload.count <= (picture ? 8388608 : 240000) else {
                model.toast(picture ? "图片转为 PNG 后超过 8 MB。" : "文字超过 240 KB。", error: true)
                return
            }
        }
        let bytes = payload
        let mode = (send ? "set-" : "get-") + (picture ? "image" : "text")
        let change = NSPasteboard.general.changeCount
        busy = true
        DispatchQueue.global(qos: .userInitiated).async {
            let result = try? Self.request(mode, target, bytes)
            DispatchQueue.main.async {
                busy = false
                guard model.link.target == target, model.ready else {
                    model.toast("头显连接已变化，请重新操作。", error: true)
                    return
                }
                guard let result else {
                    model.toast("头显剪贴板不可用，请检查连接、系统权限和内容格式。", error: true)
                    return
                }
                if send {
                    model.toast("已发送到头显剪贴板")
                    return
                }
                let board = NSPasteboard.general
                let value: NSPasteboardWriting
                if picture, let decoded = NSImage(data: result) {
                    image = decoded
                    value = decoded
                } else if !picture, let decoded = String(data: result, encoding: .utf8) {
                    text = decoded
                    value = decoded as NSString
                } else {
                    model.toast("无法解析头显剪贴板内容。", error: true)
                    return
                }
                guard board.changeCount == change else {
                    model.toast("已读取，电脑剪贴板有新内容，已保留。")
                    return
                }
                board.clearContents()
                if board.writeObjects([value]) { model.toast("已复制到电脑剪贴板") }
                else { model.toast("已读取，写入电脑剪贴板失败。", error: true) }
            }
        }
    }

    private static func request(_ mode: String, _ target: String, _ bytes: Data) throws -> Data? {
        let input = Pipe(), output = Pipe()
        let process = try Model.process([mode, target], script: "clipboard_image.py", pipe: output)
        process.standardInput = input
        _ = fcntl(input.fileHandleForWriting.fileDescriptor, F_SETNOSIGPIPE, 1)
        try process.run()
        if !bytes.isEmpty { try? input.fileHandleForWriting.write(contentsOf: bytes) }
        try? input.fileHandleForWriting.close()
        let reply = output.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        guard process.terminationStatus == 0 else { return nil }
        let encoded = String(decoding: reply, as: UTF8.self).trimmingCharacters(in: .whitespacesAndNewlines)
        if !bytes.isEmpty { return encoded == "OK" ? Data() : nil }
        return encoded.isEmpty ? nil : Data(base64Encoded: encoded)
    }
}
