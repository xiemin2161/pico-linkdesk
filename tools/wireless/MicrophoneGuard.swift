import Foundation
import CoreAudio
import AVFoundation
import OSLog
import UserNotifications

struct AudioChange {
    let key:String
    let label:String
    let before:String?
    let after:String

    static func percent(_ volume:Float32) -> String {
        let value = Double(volume)*100
        if abs(value-value.rounded()) < 0.001 { return "\(Int(value.rounded()))%" }
        return String(format:"%.2f%%",value)
    }

    static func summarize(_ changes:[AudioChange]) -> String {
        var groups:[(key:String,label:String,values:[String])] = []
        for change in changes where change.before != change.after {
            if let before = change.before,
               let last = groups.lastIndex(where:{$0.key == change.key}),
               groups[last].values.last == before {
                groups[last].values.append(change.after)
            } else {
                groups.append((change.key,change.label,[change.before,change.after].compactMap{$0}))
            }
        }
        return groups.map { group in
            let path = group.values
            let detail:String
            if path.count > 5 {
                let enteredZero = path.dropFirst().dropLast().contains("0%")
                detail = path[0] + (enteredZero ? " → 0% → … → " : " → … → ") + path[path.count-1]
            } else {
                detail = path.joined(separator:" → ")
            }
            return [group.label,detail].filter{!$0.isEmpty}.joined(separator:" ")
        }.joined(separator:"\n")
    }
}

final class AudioChangeReport {
    private let lock = NSLock()
    private var changes:[AudioChange] = []

    func record(_ key:String,_ label:String,from before:String? = nil,to after:String) {
        guard before != after else { return }
        lock.lock()
        changes.append(AudioChange(key:key,label:label,before:before,after:after))
        lock.unlock()
    }

    var hasChanges:Bool {
        lock.lock()
        defer { lock.unlock() }
        return !changes.isEmpty
    }

    deinit { AudioSystemNotifications.enqueue(changes) }
}

final class AudioSystemNotifications: NSObject, UNUserNotificationCenterDelegate {
    private static let shared = AudioSystemNotifications()
    private var pending:[AudioChange] = []
    private var scheduled:DispatchWorkItem?
    private var explainedPermissions = false
    private var checkingPermission = false
    private var fallback:((String)->Void)?
    private var active = false

    static func configure(fallback:@escaping (String)->Void) {
        shared.active = true
        shared.fallback = fallback
        UNUserNotificationCenter.current().delegate = shared
    }

    static func disable() {
        shared.active = false
        shared.scheduled?.cancel()
        shared.scheduled = nil
        shared.pending.removeAll()
        shared.fallback = nil
    }

    static func enqueue(_ changes:[AudioChange]) {
        guard !changes.isEmpty else { return }
        DispatchQueue.main.async {
            guard shared.active else { return }
            shared.pending += changes
            shared.scheduled?.cancel()
            let work = DispatchWorkItem { shared.deliver() }
            shared.scheduled = work
            DispatchQueue.main.asyncAfter(deadline:.now()+0.8,execute:work)
        }
    }

    private func deliver() {
        guard active, !pending.isEmpty, !checkingPermission else { return }
        checkingPermission = true
        let center = UNUserNotificationCenter.current()
        center.getNotificationSettings { settings in
            DispatchQueue.main.async {
                guard self.active else { self.checkingPermission = false; return }
                if settings.authorizationStatus == .notDetermined {
                    center.requestAuthorization(options:[.alert]) { granted,_ in
                        DispatchQueue.main.async { self.finish(center,allowed:granted) }
                    }
                } else {
                    let allowed = (settings.authorizationStatus == .authorized ||
                                   settings.authorizationStatus == .provisional) &&
                        settings.alertSetting == .enabled && settings.alertStyle != .none
                    self.finish(center,allowed:allowed)
                }
            }
        }
    }

    private func finish(_ center:UNUserNotificationCenter, allowed:Bool) {
        checkingPermission = false
        guard active else { pending.removeAll(); return }
        let body = AudioChange.summarize(pending)
        pending.removeAll()
        guard !body.isEmpty else { return }
        if allowed {
            explainedPermissions = false
            let content = UNMutableNotificationContent()
            content.title = "VR LinkDesk · 麦克风"
            content.body = body
            center.add(UNNotificationRequest(identifier:UUID().uuidString,content:content,trigger:nil)) { error in
                if error != nil { DispatchQueue.main.async { self.unavailable(body) } }
            }
        } else {
            unavailable(body)
        }
    }

    private func unavailable(_ body:String) {
        guard active else { return }
        let instructions = explainedPermissions ? "" : "\n系统通知不可用，请在「系统设置 → 通知」中为 VR LinkDesk 启用提醒。"
        explainedPermissions = true
        fallback?(body+instructions)
    }

    func userNotificationCenter(_ center:UNUserNotificationCenter, willPresent notification:UNNotification,
                                withCompletionHandler completionHandler:@escaping (UNNotificationPresentationOptions)->Void) {
        completionHandler([.banner,.list])
    }
}

// A HAL notification alone cannot identify its writer. Require three independent
// records in the same live PICO session, never replay an old mute on launch.
enum PicoEvidence {
    struct Match {
        let picoVolume: Float32?
        func permits(initial:Float32, settled:Float32?, current:Float32?) -> Bool {
            guard let current, current > 0, current == settled else { return false }
            if current == initial { return true }
            guard let picoVolume else { return false }
            return abs(picoVolume-current) < 0.0001
        }
    }

    static func matches(_ lines:[String], uid:String, edge:Date, service:(Int32)->Bool) -> Bool {
        match(lines,uid:uid,edge:edge,service:service) != nil
    }

    static func match(_ lines:[String], uid:String, edge:Date, service:(Int32)->Bool) -> Match? {
        let format = DateFormatter()
        format.locale = Locale(identifier:"en_US_POSIX")
        format.timeZone = .current
        format.dateFormat = "yyyy-MM-dd HH:mm:ss.SSS"
        var start:[Int32:Double] = [:]
        var gain:(Int32,String,Double,Float32)?
        var request:(Int32,String,Double)?
        var lastInput:[Int32:String] = [:]
        var stopped = Set<Int32>()
        for line in lines {
            guard line.contains("SetMicrophoneVolume: volume=") || line.contains("StartDisplayStreamingRequest") || line.contains("SetMicrophoneMute:") ||
                  line.contains("NotifyAudioDeviceVolumeChanged:") || line.contains("StopDisplayStreaming: stop_all=") ||
                  line.contains("Reset: reset audio device manager,") || line.contains("NotifyDefaultAudioDeviceChanged:") else { continue }
            guard line.hasPrefix("["), let stamp = format.date(from:String(line.dropFirst().prefix(23))),
                  let pipe = line.firstIndex(of:"|"), let pid = Int32(line[..<pipe].split(separator:"[").last ?? "") else { continue }
            let dt = stamp.timeIntervalSince(edge)
            if (-300..<0).contains(dt), line.contains(", kCapture,"),
               let obj = line.components(separatedBy:"this= ").last, obj.hasPrefix("0x") {
                lastInput[pid] = line.contains("{"+uid+", ") && line.contains(", kCapture, Virtual}, 0,") ? obj : nil
            }
            guard (-1.5...1.8).contains(dt) else { continue }
            if line.contains("ForwardPeerRequestToClient: StartDisplayStreamingRequest") {
                start[pid] = dt
                gain = nil
            } else if line.contains("SetMicrophoneVolume: volume="),
                      let raw = line.components(separatedBy:"volume= ").last?.split(separator:",").first,
                      let volume = Float32(raw), let obj = line.components(separatedBy:"this= ").last {
                gain = (pid,obj,dt,volume)
            } else if line.contains("SetMicrophoneMute: mute=") {
                request = nil
                guard line.contains("SetMicrophoneMute: mute= 1,"), let t = start[pid],
                      (0...1).contains(dt-t), (-0.32...0.001).contains(dt),
                      let obj = line.components(separatedBy:"this= ").last, obj.hasPrefix("0x") else { continue }
                request = (pid,obj,dt)
                stopped.remove(pid)
            } else if let (sender,obj,time) = request, sender == pid, dt >= time {
                if line.contains("device volume changed, {"+uid+", "), line.contains(", kCapture, Virtual}, 1,"),
                   line.hasSuffix("this= "+obj), service(pid) {
                    if let (owner,manager,when,level) = gain, owner == pid, manager == obj,
                       abs(when-time) <= 0.08,
                       let raw = line.components(separatedBy:"Virtual}, 1, ").last?.split(separator:",").first,
                       let reported = Float32(raw), abs(reported-level) < 0.0001 {
                        return Match(picoVolume:level)
                    }
                    return Match(picoVolume:nil)
                }
                guard (-0.05...0).contains(time), (0...1.2).contains(dt), lastInput[pid] == obj else { continue }
                if line.contains("StopDisplayStreaming: stop_all=") { stopped.insert(pid) }
                if stopped.contains(pid), line.contains("Reset: reset audio device manager,"), line.hasSuffix("this= "+obj), service(pid) { return Match(picoVolume:nil) }
            }
        }
        return nil
    }

    static func confirmed(uid:String, edge:Date) -> Match? {
        let root = FileManager.default.homeDirectoryForCurrentUser.appendingPathComponent("Library/Application Support/PICO Streaming Service")
        // Each installed PICO service has its own log and process identity.
        for (dir, executable) in [(root.appendingPathComponent("swan"), "/Library/Application Support/PICO Streaming Service.app/Contents/MacOS/ps_server"),
                                  (root, "/Library/Application Support/PICO/Streaming Service.app/Contents/MacOS/ps_server")] {
            if let result = confirmed(uid:uid,edge:edge,dir:dir,executable:executable) { return result }
        }
        return nil
    }

    private static func confirmed(uid:String, edge:Date, dir:URL, executable:String) -> Match? {
        var lines:[String] = []
        for name in ["ps_server.1.log","ps_server.log"] {
            let url = dir.appendingPathComponent(name)
            guard let attrs = try? url.resourceValues(forKeys:[.contentModificationDateKey,.isRegularFileKey,.isSymbolicLinkKey]),
                  attrs.isRegularFile == true, attrs.isSymbolicLink == false,
                  let date = attrs.contentModificationDate, date >= edge.addingTimeInterval(-1),
                  let file = try? FileHandle(forReadingFrom:url) else { continue }
            defer { try? file.close() }
            guard let size = try? file.seekToEnd() else { continue }
            let limit:UInt64 = 2097152
            try? file.seek(toOffset:size > limit ? size-limit : 0)
            guard let data = try? file.read(upToCount:2097152) else { continue }
            lines += String(decoding:data,as:UTF8.self).components(separatedBy:"\n").filter {
                $0.contains("SetMicrophoneVolume: volume=") || $0.contains("StartDisplayStreamingRequest") || $0.contains("SetMicrophoneMute:") || $0.contains("NotifyAudioDeviceVolumeChanged:") ||
                $0.contains("StopDisplayStreaming: stop_all=") || $0.contains("Reset: reset audio device manager,") || $0.contains("NotifyDefaultAudioDeviceChanged:")
            }
        }
        // A fast disconnect can cancel the delayed device report. Only in that
        // case consult the preceding input event for the same audio manager.
        if lines.contains(where:{ $0.contains("Reset: reset audio device manager,") }),
           let file = try? FileHandle(forReadingFrom:dir.appendingPathComponent("ps_server.log")) {
            defer { try? file.close() }
            if let size = try? file.seekToEnd() {
                let limit:UInt64 = 16777216
                try? file.seek(toOffset:size > limit ? size-limit : 0)
                if let data = try? file.read(upToCount:Int(limit)) {
                    let bytes = data as NSData
                    var end = bytes.length
                    let marker = Data(", kCapture,".utf8)
                    while end > 0 {
                        let hit = bytes.range(of:marker,options:.backwards,in:NSRange(location:0,length:end))
                        if hit.location == NSNotFound { break }
                        let lo = max(0,hit.location-400), hi = min(bytes.length,hit.location+120)
                        let chunk = String(decoding:data[lo..<hi],as:UTF8.self)
                        if let previous = chunk.components(separatedBy:"\n").first(where:{ ($0.contains("NotifyAudioDeviceVolumeChanged:") || $0.contains("NotifyDefaultAudioDeviceChanged:")) && $0.contains(", kCapture,") }) {
                            lines.insert(previous,at:0); break
                        }
                        end = hit.location
                    }
                }
            }
        }
        return match(lines,uid:uid,edge:edge) { pid in
            var path = [CChar](repeating:0,count:4096)
            guard proc_pidpath(pid,&path,UInt32(path.count)) > 0 else { return false }
            return String(cString:path) == executable
        }
    }
}

final class InputProtection {
    private var device:MicrophoneDevice?
    private var listener:AudioObjectPropertyListenerBlock?
    private var generation = UUID()
    private var prior:Bool?
    private var settledVolume:Float32?
    private var poll:Timer?
    private let log = Logger(subsystem:"com.picoforge.wireless",category:"microphone")
    private var property = AudioObjectPropertyAddress(mSelector:kAudioDevicePropertyMute,mScope:kAudioDevicePropertyScopeInput,mElement:0)
    var stateChanged:((MicrophoneDevice,Bool?)->Void)?
    private var protecting = false
    var interrupted:((MicrophoneDevice,pid_t,@escaping () -> Bool,AudioChangeReport)->Void)?
    private var running:(pid_t, Date)?
    private var lastSample = Date.distantPast
    var notify:((String,Bool)->Void)?
    private var trackWand = false
    func watch(_ next:MicrophoneDevice?, enabled:Bool, reconnect:Bool) {
        if trackWand != reconnect {
            trackWand = reconnect
            running = nil
        }
        if protecting != enabled {
            generation = UUID()
            running = nil
            protecting = enabled
        }
        if device == next && listener != nil { return }
        if let listener, let device { AudioObjectRemovePropertyListenerBlock(device.id,&property,.main,listener) }
        poll?.invalidate()
        listener = nil
        generation = UUID()
        running = nil
        device = next
        guard let next else { return }
        prior = MicrophoneRecovery.muted(next.id)
        let block:AudioObjectPropertyListenerBlock = { [weak self] _,_ in self?.changed(next) }
        guard prior != nil, AudioObjectAddPropertyListenerBlock(next.id,&property,.main,block) == noErr else {
            if enabled { notify?("当前设备不支持静音保护",true) }; return
        }
        listener = block
        log.notice("Input mute protection armed")
        poll = Timer.scheduledTimer(withTimeInterval:0.15,repeats:true) { [weak self] _ in self?.changed(next) }
    }
    private func changed(_ selected:MicrophoneDevice) {
        guard device == selected else { return }
        let edge = Date()
        let old = prior
        let value = MicrophoneRecovery.muted(selected.id)
        if protecting && trackWand && value == false && old == false && edge.timeIntervalSince(lastSample) >= 1 {
            lastSample = edge
            if let route = WandRecovery.route(selected), WandRecovery.ready(selected) {
                running = (route.pid,edge)
            } else { running = nil }
        }
        guard value != old else { return }
        let baseline = running
        running = nil
        prior = value
        stateChanged?(selected,value)
        log.notice("Input mute changed: \(value == true)")
        generation = UUID()
        let ticket = generation
        guard protecting, old == false, prior == true, MicrophoneRecovery.current(selected),
              let level = MicrophoneRecovery.volume(selected.id), level > 0 else { return }
        // PICO can write gain immediately after mute. Recheck after that batch,
        // and reject a subsequent user adjustment even if the device is unchanged.
        settledVolume = nil
        DispatchQueue.main.asyncAfter(deadline:.now()+0.12) { [weak self] in
            guard let self, self.generation == ticket else { return }
            self.settledVolume = MicrophoneRecovery.volume(selected.id)
        }
        DispatchQueue.global(qos:.userInitiated).asyncAfter(deadline:.now()+1.15) { [weak self] in
            var matched:PicoEvidence.Match?
            for attempt in 0..<4 {
                if attempt > 0 { usleep(650000) }
                guard DispatchQueue.main.sync(execute:{ self?.generation == ticket && self?.protecting == true }) else { return }
                matched = PicoEvidence.confirmed(uid:selected.key,edge:edge)
                if matched != nil { break }
            }
            guard let evidence = matched else { self?.log.notice("No matching PICO mute; keeping mute"); return }
            DispatchQueue.main.async { [weak self] in
                guard let self, self.protecting, self.generation == ticket, self.device == selected,
                      Date().timeIntervalSince(edge) < 5, MicrophoneRecovery.current(selected),
                      MicrophoneRecovery.muted(selected.id) == true else { return }
                guard evidence.permits(initial:level,settled:self.settledVolume,current:MicrophoneRecovery.volume(selected.id)) else {
                    self.log.notice("Input gain changed without matching PICO gain; keeping mute")
                    return
                }
                let report = AudioChangeReport()
                var off:UInt32 = 0
                let status = AudioObjectSetPropertyData(selected.id,&self.property,0,nil,4,&off)
                DispatchQueue.main.asyncAfter(deadline:.now()+0.15) { [weak self] in
                    guard let self, self.protecting, self.device == selected else { return }
                    let ok = status == noErr && MicrophoneRecovery.uid(selected.id) == selected.key &&
                        MicrophoneRecovery.muted(selected.id) == false
                    if ok {
                        report.record("mute:\(selected.id)","\(selected.name) 输入静音",from:"开",to:"关")
                    }
                    Logger(subsystem:"com.picoforge.wireless",category:"microphone").notice("PICO mute recovery status=\(status) verified=\(ok)")
                    if ok, self.trackWand, let (pid,when) = baseline, (0...1.6).contains(edge.timeIntervalSince(when)),
                       self.protecting, self.prior == false, WandRecovery.ready(selected) {
                        let restored = self.generation
                        DispatchQueue.main.asyncAfter(deadline:.now()+1.5) { [weak self] in
                            // Core Audio can report a running output after the receiver stops delivering speech.
                            let valid = { [weak self] in
                                guard let self else { return false }
                                return self.generation == restored && self.protecting && self.trackWand && self.device == selected &&
                                    WandRecovery.ready(selected)
                            }
                            guard Date().timeIntervalSince(edge) < 8, valid() else { return }
                            self?.interrupted?(selected,pid,valid,report)
                        }
                    }
                    let message = self.trackWand && baseline == nil ? "已解除静音，未检测到原魔杖音频进程" : "已解除 PICO 互联造成的静音"
                    self.notify?(ok ? message : "未能解除静音，请检查输入设备",!ok)
                }
            }
        }
    }
}

final class LiveMeter: NSObject, ObservableObject, AVCaptureAudioDataOutputSampleBufferDelegate, @unchecked Sendable {
    @Published var power:Double?
    @Published var unavailable = false
    private(set) var lastReading:Date?
    private(set) var changingSession = false
    private let queue = DispatchQueue(label:"linkdesk.input.level")
    private var session:AVCaptureSession?
    private var ticket = UUID()
    private var sessionTicket = UUID()
    private var last = Date.distantPast
    func monitor(_ uid:String?) {
        ticket = UUID()
        let current = ticket
        power = nil
        unavailable = false
        lastReading = nil
        changingSession = true
        queue.async {
            defer {
                DispatchQueue.main.async {
                    if self.ticket == current { self.changingSession = false }
                }
            }
            self.session?.stopRunning()
            self.session = nil
            guard let uid, !uid.isEmpty else { return }
            guard AVCaptureDevice.authorizationStatus(for:.audio) == .authorized else {
                DispatchQueue.main.async { if self.ticket == current { self.unavailable = true } }
                return
            }
            let capture = AVCaptureSession()
            let output = AVCaptureAudioDataOutput()
            guard let device = AVCaptureDevice(uniqueID:uid), device.hasMediaType(.audio),
                  let input = try? AVCaptureDeviceInput(device:device), capture.canAddInput(input) else {
                DispatchQueue.main.async { if self.ticket == current { self.unavailable = true } }
                return
            }
            capture.addInput(input)
            guard capture.canAddOutput(output) else {
                DispatchQueue.main.async { if self.ticket == current { self.unavailable = true } }
                return
            }
            capture.addOutput(output)
            output.setSampleBufferDelegate(self, queue:self.queue)
            self.sessionTicket = current
            self.last = .distantPast
            self.session = capture
            capture.startRunning()
        }
    }

    func clearStaleLevel() {
        if power != nil { power = nil }
    }

    func captureOutput(_ output:AVCaptureOutput,didOutput sampleBuffer:CMSampleBuffer,from connection:AVCaptureConnection) {
        guard session?.outputs.first === output else { return }
        let time = Date()
        let db = connection.audioChannels.map { $0.averagePowerLevel }.max() ?? -160
        let level = max(0,min(1,(Double(db)+60)/60))
        guard time.timeIntervalSince(last) > 0.065 else { return }
        last = time
        let current = sessionTicket
        DispatchQueue.main.async {
            guard self.ticket == current else { return }
            self.lastReading = time
            self.power = level
        }
    }
}

struct InputLevelHealth {

    enum Issue:Equatable {
        case disconnected, stalled

        var detail:String {
            switch self {
            case .disconnected: return "输入设备已断开"
            case .stalled: return "输入电平采样已停止，请检查设备"
            }
        }
    }
    private(set) var issue:Issue?
    private var startedAt:Date?
    private var lastRestart:Date?

    mutating func check(deviceAvailable:Bool, lastReading:Date?, now:Date) -> String? {
        if !deviceAvailable {
            startedAt = nil
            lastRestart = nil
            return change(to:.disconnected)
        }
        if startedAt == nil { startedAt = now }
        guard let lastReading, now.timeIntervalSince(lastReading) < 5 else {
            if let startedAt, now.timeIntervalSince(startedAt) >= 5 { return change(to:.stalled) }
            return nil
        }
        // Silence is valid input. Only missing callbacks indicate a stalled sampler.
        return change(to:nil)
    }

    mutating func takeRestart(now:Date) -> Bool {
        guard issue == .stalled, lastRestart.map({now.timeIntervalSince($0) >= 15}) ?? true else { return false }
        lastRestart = now
        return true
    }

    private mutating func change(to next:Issue?) -> String? {
        guard issue != next else { return nil }
        issue = next
        if let next { return next.detail }
        return "输入电平采样已恢复"
    }
}
