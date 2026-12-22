import SwiftUI
import AppKit
import ImageIO

import AVFoundation
import AVKit

private struct CaptureFile {
    let id: URL
    let modified: Date
    let fileID: NSNumber
    static let folder = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Movies/VR LinkDesk")

    private static func identity(_ url: URL, modified: Date) -> NSNumber? {
        guard url.deletingLastPathComponent().standardizedFileURL.path == folder.standardizedFileURL.path,
              ["jpg","png","mp4"].contains(url.pathExtension),
              let attributes = try? FileManager.default.attributesOfItem(atPath:url.path),
              attributes[.type] as? FileAttributeType == .typeRegular,
              attributes[.modificationDate] as? Date == modified else { return nil }
        return attributes[.systemFileNumber] as? NSNumber
    }

    func trash() throws {
        guard Self.identity(id, modified:modified) == fileID else { throw CocoaError(.fileReadUnknown) }
        try FileManager.default.trashItem(at:id, resultingItemURL:nil)
    }

    static func list() throws -> [Self] {
        let manager = FileManager.default
        guard manager.fileExists(atPath:folder.path) else { return [] }
        guard try manager.attributesOfItem(atPath:folder.path)[.type] as? FileAttributeType == .typeDirectory else {
            throw CocoaError(.fileReadUnknown)
        }
        let urls = try manager.contentsOfDirectory(at:folder,includingPropertiesForKeys:[.contentModificationDateKey])
        return urls.compactMap { url -> Self? in
            guard let date = try? url.resourceValues(forKeys:[.contentModificationDateKey]).contentModificationDate,
                  let fileID = identity(url,modified:date) else { return nil }
            return Self(id:url,modified:date,fileID:fileID)
        }.sorted { $0.modified > $1.modified }
    }

    static func history(video:Bool) throws -> [Self] {
        try list().filter { file in
            let name = file.id.deletingPathExtension().lastPathComponent
            if video {
                return file.id.pathExtension == "mp4" && name.range(of:"^[a-f0-9]{32}$",options:.regularExpression) != nil
            }
            return file.id.pathExtension != "mp4" && UUID(uuidString:name) != nil
        }
    }
}

private struct LocalCapture: Identifiable {
    let file: CaptureFile
    var id: URL { file.id }
    let preview: NSImage
    let caption: String

    static func recent() -> [Self] {
        let entries = (try? CaptureFile.list()) ?? []
        var result = [Self]()
        for file in entries {
            let url = file.id, date = file.modified
            var caption = date.formatted(.dateTime.month().day().hour().minute())
            let frame: CGImage
            if url.pathExtension == "mp4" {
                let asset = AVURLAsset(url:url)
                let generator = AVAssetImageGenerator(asset:asset)
                generator.maximumSize = CGSize(width:480,height:320)
                generator.appliesPreferredTrackTransform = true
                guard let image = try? generator.copyCGImage(at:.zero,actualTime:nil),
                      asset.duration.seconds.isFinite else { continue }
                frame = image
                let seconds = Int(asset.duration.seconds.rounded())
                caption += String(format:"  %02d:%02d",seconds/60,seconds%60)
            } else {
                guard let source = CGImageSourceCreateWithURL(url as CFURL,nil),
                      let image = CGImageSourceCreateThumbnailAtIndex(source,0,[kCGImageSourceCreateThumbnailFromImageAlways:true,kCGImageSourceThumbnailMaxPixelSize:480] as CFDictionary) else { continue }
                frame = image
            }
            result.append(Self(file:file,preview:NSImage(cgImage:frame,size:.zero),caption:caption))
            if result.count == 3 { break }
        }
        return result
    }
}

private struct NativeCapturePlayer: NSViewRepresentable {
    let player: AVPlayer?
    func makeNSView(context: Context) -> AVPlayerView {
        let view = AVPlayerView()
        view.controlsStyle = .floating
        view.player = player
        return view
    }
    func updateNSView(_ view: AVPlayerView, context: Context) { view.player = player }
    static func dismantleNSView(_ view: AVPlayerView, coordinator: ()) { view.player = nil }
}

private struct CaptureVideoPreview: View {
    let url: URL
    @State private var player: AVPlayer?
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        VStack(spacing: 0) {
            HStack {
                Text("录屏预览").font(.headline)
                Spacer()
                Button("关闭") { dismiss() }
            }.padding()
            NativeCapturePlayer(player: player).frame(minWidth: 640, minHeight: 360)
        }
        .onAppear {
            let next = AVPlayer(url: url)
            player = next
            next.play()
        }
        .onDisappear {
            player?.pause()
            player?.replaceCurrentItem(with: nil)
            player = nil
        }
    }
}

private final class CaptureState: ObservableObject {
    static let shared = CaptureState()
    @Published var cleaning = false
    var scan: UUID?
    @Published var recent = [LocalCapture]()
    @Published var shooting = false
    @Published var session: String?
    @Published var stopping = false
    @Published var owner: String?

}

struct CaptureSection: View {
    static var blocksExit: Bool {
        let state = CaptureState.shared
        return state.session != nil || state.shooting || state.stopping || state.cleaning
    }

    @ObservedObject var model: Model
    let target: String?
    @ObservedObject private var state = CaptureState.shared

    @State private var hovered: URL?
    @State private var videoPreview: LocalCapture?

    private struct Batch {
        let video: Bool
        let target: String?
        let files: [CaptureFile]
        let count: Int
        let stamp: String
        var kind: String { video ? "录屏" : "截图" }
        var title: String { (target == nil ? "本机" : "头显") + kind }
    }
    @State private var pending: Batch?

    private func prepare(video:Bool, headset:Bool) {
        guard !state.cleaning, !state.shooting, state.session == nil else { return }
        let device = headset ? target : nil
        if headset && (device == nil || device != model.link.target || !model.ready || model.fileBusy) {
            model.toast("请连接头显并等待当前任务完成",error:true)
            return
        }
        state.cleaning = true
        DispatchQueue.global(qos:.userInitiated).async {
            do {
                let batch: Batch
                if let device {
                    struct Plan: Decodable { let count:Int; let stamp:String }
                    let data = try Model.run(["capture-plan",device,video ? "recordings":"screenshots"],script:"desk.py")
                    let plan = try JSONDecoder().decode(Plan.self,from:data)
                    guard !plan.stamp.isEmpty else { throw CocoaError(.fileReadUnknown) }
                    batch = Batch(video:video,target:device,files:[],count:plan.count,stamp:plan.stamp)
                } else {
                    let files = try CaptureFile.history(video:video)
                    batch = Batch(video:video,target:nil,files:files,count:files.count,stamp:"")
                }
                DispatchQueue.main.async {
                    state.cleaning = false
                    if let device, device != model.link.target || !model.ready {
                        model.toast("头显连接已变化，请重试",error:true)
                    } else if batch.count == 0 { model.toast("暂无可清除的" + batch.title) }
                    else { pending = batch }
                }
            } catch {
                DispatchQueue.main.async {
                    state.cleaning = false
                    model.toast(headset ? "无法读取头显文件，请检查连接" : "无法读取本机历史文件夹",error:true)
                }
            }
        }
    }

    private func clear(_ batch: Batch) {
        guard !state.cleaning, !state.shooting, state.session == nil else {
            model.toast("请等待截图或录屏完成",error:true)
            return
        }
        if let device = batch.target {
            guard device == model.link.target, model.ready, !model.fileBusy else {
                model.toast("头显连接或任务状态已变化，请重试",error:true)
                return
            }
            model.fileBusy = true
        }
        state.cleaning = true
        DispatchQueue.global(qos:.userInitiated).async {
            let count: Int
            if let device = batch.target {
                do {
                    struct Reply: Decodable { let count:Int }
                    let data = try Model.run([batch.video ? "clear-recordings":"clear-screenshots",device,batch.stamp],script:"desk.py")
                    count = try JSONDecoder().decode(Reply.self,from:data).count
                } catch {
                    DispatchQueue.main.async {
                        model.fileBusy = false
                        state.cleaning = false
                        model.toast("头显清除未完成，请检查连接和剩余文件后重试",error:true)
                    }
                    return
                }
            } else {
                count = batch.files.filter { (try? $0.trash()) != nil }.count
            }
            DispatchQueue.main.async {
                state.cleaning = false
                if batch.target != nil { model.invalidateDirectories(); model.fileBusy = false } else { reload() }
                let result = batch.target == nil ? "已移到废纸篓" : "已永久删除"
                let missed = batch.count - count
                model.toast("\(batch.title) \(count) 个\(result)" + (missed > 0 ? "，\(missed) 个未清除" : ""),error:missed > 0)
            }
        }
    }

    private func trash(_ item: LocalCapture) {
        guard !state.cleaning else { return }
        do {
            try item.file.trash()
            hovered = nil
            state.recent.removeAll { $0.id == item.id }
            model.toast("已移到废纸篓")
        } catch {
            model.toast("删除失败，请检查本机文件是否已更改或被占用",error:true)
        }
        reload()
    }

    private func reload() {
        let scan = UUID()
        state.scan = scan
        DispatchQueue.global(qos:.utility).async {
            let entries = LocalCapture.recent()
            DispatchQueue.main.async { if state.scan == scan { state.recent = entries } }
        }
    }

    private func perform(_ args:[String], completion:@escaping (Bool)->Void) {
        DispatchQueue.global(qos:.userInitiated).async {
            do {
                let data = try Model.run(args,script:"desk.py")
                if args.first == "capture" {
                    struct Reply: Decodable { let image:Data }
                    let image = try JSONDecoder().decode(Reply.self,from:data).image
                    let folder = CaptureFile.folder
                    try FileManager.default.createDirectory(at:folder,withIntermediateDirectories:true)
                    try image.write(to:folder.appendingPathComponent(UUID().uuidString).appendingPathExtension(image.first == 255 ? "jpg":"png"),options:.withoutOverwriting)
                }
                DispatchQueue.main.async { completion(true) }
            } catch {
                DispatchQueue.main.async { model.toast(error.localizedDescription,error:true); completion(false) }
            }
        }
    }

    private func record() {
        guard let target, target == model.link.target, model.ready else { return }
        if let session = state.session {
            guard state.owner == target, !state.stopping else { return }
            state.stopping = true
            perform(["recording",target,session,"stop"]) { ok in
                if !ok && state.session == session { state.stopping = false }
            }
        } else {
            let id = UUID().uuidString.lowercased().replacingOccurrences(of:"-",with:"")
            state.session = id
            state.owner = target
            perform(["recording",target,id,"start"]) { ok in
                state.session = nil
                state.owner = nil
                state.stopping = false
                if ok { reload(); model.toast("录制已保存到本机") }
            }
        }
    }

    var body: some View {
        VStack(alignment:.leading,spacing:14) {
            HStack(spacing:DeskControlStyle.actionGap) {
                Label("截图与录制",deskImage:"video").font(.title3.bold()).foregroundStyle(.primary)
                Spacer(minLength:4)
                Group {
                    DeskAction(state.shooting ? "截图中…" : "一键截图",icon:"camera",prominent:true) {
                        guard let target, target == model.link.target, model.ready, !state.shooting else { return }
                        state.shooting = true
                        perform(["capture",target]) { ok in
                            state.shooting = false
                            if ok { reload(); model.toast("截图已保存到本机") }
                        }
                    }.disabled(state.shooting)
                    DeskAction(state.stopping ? "保存中…" : state.session == nil ? "一键录制" : "停止录制",
                               icon:state.session == nil ? "record.circle" : "stop.fill",
                               role:state.session == nil ? nil : .destructive, action:record)
                        .disabled(state.stopping || (state.session != nil && state.owner != target))
                        .help("每次最多录制 3 分钟")
                }.disabled(state.cleaning || target == nil || !model.ready || target != model.link.target)
                DeskAction("查看全部",icon:"folder") {
                    do {
                        try FileManager.default.createDirectory(at:CaptureFile.folder,withIntermediateDirectories:true)
                        if !NSWorkspace.shared.open(CaptureFile.folder) { model.toast("无法打开历史文件夹",error:true) }
                    } catch { model.toast(error.localizedDescription,error:true) }
                }.help("打开本机截图与录屏文件夹")
            }
            if state.recent.isEmpty {
                Text("暂无截图或录制").foregroundStyle(.secondary).frame(maxWidth:.infinity,minHeight:74)
            } else {
            HStack(spacing:10) {
                ForEach(state.recent) { item in
                    Button {
                        if item.id.pathExtension.lowercased() == "mp4" { videoPreview = item }
                        else { NSWorkspace.shared.open(item.id) }
                    } label: {
                        VStack(alignment:.leading,spacing:5) {
                            Color.black.aspectRatio(1.78,contentMode:.fit)
                                .overlay(Image(nsImage:item.preview).resizable().scaledToFill())
                                .overlay {
                                    if item.id.pathExtension.lowercased() == "mp4" {
                                        Image(systemName:"play.fill")
                                            .font(.system(size:18,weight:.semibold))
                                            .foregroundStyle(.white)
                                            .frame(width:44,height:44)
                                            .background(.black.opacity(0.68),in:Circle())
                                            .accessibilityHidden(true)
                                    }
                                }
                                .clipShape(RoundedRectangle(cornerRadius:7))
                            Text(item.caption).font(.caption).foregroundStyle(.secondary).lineLimit(1).minimumScaleFactor(0.7)
                        }
                    }
                    .overlay(alignment:.topTrailing) {
                        if hovered == item.id && !state.cleaning {
                            Button { trash(item) } label: {
                                Image(deskName:"trash")
                                    .font(.system(size:14,weight:.medium))
                                    .foregroundStyle(.white)
                                    .frame(width:28,height:28)
                                    .background(.black.opacity(0.68),in:Circle())
                                    .contentShape(Circle())
                            }
                            .help("移到本机废纸篓")
                            .accessibilityLabel(item.id.pathExtension == "mp4" ? "删除本机录屏" : "删除本机截图")
                            .padding(6)
                        }
                    }
                    .onHover { inside in
                        if inside { hovered = item.id }
                        else if hovered == item.id { hovered = nil }
                    }
                    .accessibilityAction(named:"移到本机废纸篓") { trash(item) }
                }
                ForEach(state.recent.count..<3,id: \.self) { _ in Color.clear.frame(height:1) }
            }
            }
            HStack(spacing:DeskControlStyle.actionGap) {
                DeskAction("清除本机截图",icon:"trash",role:.destructive) { prepare(video:false,headset:false) }
                DeskAction("清除本机录屏",icon:"trash",role:.destructive) { prepare(video:true,headset:false) }
                Divider().frame(height:14)
                Group {
                    DeskAction("清除头显截图",icon:"trash",role:.destructive) { prepare(video:false,headset:true) }
                    DeskAction("清除头显录屏",icon:"trash",role:.destructive) { prepare(video:true,headset:true) }
                }.disabled(target == nil || !model.ready || target != model.link.target || model.fileBusy)
                if state.cleaning { ProgressView().controlSize(.small) }
            }
            .disabled(state.cleaning || state.shooting || state.session != nil)
        }.buttonStyle(PressFeedback()).frame(maxWidth:.infinity,alignment:.leading).onAppear { if state.scan == nil { reload() } }
        .sheet(item:$videoPreview) { item in CaptureVideoPreview(url:item.id) }
        .preference(key: DeskLoadingKey.self, value: state.shooting || state.stopping || state.cleaning)
        .alert("清除\(pending?.title ?? "")？",isPresented:Binding(get:{pending != nil},set:{if !$0 { pending = nil }}),presenting:pending) { batch in
            Button("取消",role:.cancel) {}
            Button(batch.target == nil ? "移到废纸篓" : "永久删除",role:.destructive) { clear(batch) }
        } message: { batch in
            Text(batch.target == nil
                 ? "将 VR LinkDesk 在本机保存的全部 \(batch.count) 个\(batch.kind)移到废纸篓。头显相册不受影响。"
                 : "将永久删除当前头显相册中匹配的 \(batch.count) 个\(batch.kind)，无法撤销。本机副本不受影响。")
        }
    }
}
