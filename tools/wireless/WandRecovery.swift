import AppKit
import CoreAudio
import ApplicationServices

enum WandRecovery {
    static let bundle = "com.codingwand.companion"
    static func authorized(prompt:Bool = false) -> Bool {
        var options = [String:Any]()
        if #available(macOS 27.3, *) {
            options[kAXTrustedCheckOptionTargetBundleIdentifier as String] = bundle
        }
        if prompt { options[kAXTrustedCheckOptionPrompt.takeUnretainedValue() as String] = true }
        return AXIsProcessTrustedWithOptions(options as CFDictionary)
    }

    static var app:NSRunningApplication? { NSRunningApplication.runningApplications(withBundleIdentifier:bundle).first }

    // A verified PICO mute and the original forwarding process identify the affected route.
    static func eligible(before:pid_t?, route:(pid:pid_t,active:Bool)?, receiving:Bool, forwarding:Bool,
                         standby:Bool, allowStandby:Bool) -> Bool {
        guard let before, let route, before == route.pid, receiving else { return false }
        return standby ? allowStandby : forwarding && (allowStandby || !route.active)
    }

    static func route(_ device:MicrophoneDevice, tracking:pid_t? = nil) -> (pid:pid_t,active:Bool)? {
        guard #available(macOS 14.2,*), let url = app?.bundleURL else { return nil }
        func values(_ object:UInt32,_ key:UInt32,_ scope:UInt32=kAudioObjectPropertyScopeGlobal) -> [UInt32]? {
            var address = AudioObjectPropertyAddress(mSelector:key,mScope:scope,mElement:0)
            var size:UInt32 = 0
            guard AudioObjectGetPropertyDataSize(object,&address,0,nil,&size)==noErr, size%4 == 0 else { return nil }
            if size == 0 { return [] }
            var result = [UInt32](repeating:0,count:Int(size)/4)
            guard AudioObjectGetPropertyData(object,&address,0,nil,&size,&result)==noErr else { return nil }
            return Array(result.prefix(Int(size)/4))
        }
        for p in values(1,kAudioHardwarePropertyProcessObjectList) ?? [] {
            guard let id = values(p,kAudioProcessPropertyPID)?.first, id > 0, id <= UInt32(Int32.max),
                  tracking == nil || tracking == Int32(id) else { continue }
            var path = [CChar](repeating:0,count:4096)
            guard proc_pidpath(Int32(id),&path,4096)>0,
                  String(cString:path).hasPrefix(url.path+"/Contents/Resources/project/runtime/"),
                  let outputs = values(p,kAudioProcessPropertyDevices,kAudioObjectPropertyScopeOutput),
                  outputs.contains(device.id) || (outputs.isEmpty && tracking == Int32(id)),
                  let active = values(p,kAudioProcessPropertyIsRunningOutput)?.first else { continue }
            return (Int32(id),active == 1)
        }
        return nil
    }

    static func ready(_ d:MicrophoneDevice)->Bool {
        MicrophoneRecovery.current(d) && MicrophoneRecovery.muted(d.id) == false && (MicrophoneRecovery.volume(d.id) ?? 0)>0
    }

    private static func attr(_ e:AXUIElement,_ key:String)->AnyObject? {
        var value:CFTypeRef?
        guard AXUIElementCopyAttributeValue(e,key as CFString,&value) == .success else { return nil }
        return value
    }
    private struct Panel {
        var toggles:[AXUIElement] = []
        var toggle:AXUIElement? { toggles.count == 1 ? toggles.first : nil }
        var tab:AXUIElement?
        var texts = Set<String>()
        var enabled:Bool { toggle.flatMap { attr($0,"AXValue") as? Int } == 1 }
        var receivingPage:Bool { texts.contains(where:{$0.contains("接收魔杖的声音")}) }
        var forwarding:Bool { texts.contains(where:{$0.contains("转发中")}) }
        var standby:Bool { texts.contains(where:{$0.contains("待机")}) }
        mutating func read(_ node:AXUIElement, depth:Int = 0) {
            guard depth < 16 else { return }
            switch attr(node,"AXRole") as? String {
            case "AXCheckBox":
                if let label = attr(node,"AXDescription") as? String,
                   ["关闭 Wi-Fi 语音模式","开启 Wi-Fi 语音模式"].contains(label) { toggles.append(node) }
            case "AXButton":
                if attr(node,"AXTitle") as? String == "Wi-Fi 语音模式" { tab = node }
            case "AXStaticText":
                if let value = attr(node,"AXValue") as? String { texts.insert(value) }
            default:
                for child in attr(node,"AXChildren") as? [AXUIElement] ?? [] { read(child,depth:depth+1) }
            }
        }
    }

    struct Failure:LocalizedError {
        let errorDescription:String?
        init(_ text:String) { errorDescription = text }
    }

    enum Result {
        case forwarding, standby, skipped
    }

    static func restart(_ device:MicrophoneDevice, previous:pid_t?, allowStandby:Bool,
                        report:AudioChangeReport, valid:()->Bool) throws -> Result {

        guard authorized() else { throw Failure("请在系统设置的辅助功能中允许 VR LinkDesk") }
        // Explicit recovery can reopen a closed companion. Automatic protection
        // must never launch it or change the user's active page.
        let manual = previous == nil
        let running = app
        let needsWindow = running.map {
            let root = AXUIElementCreateApplication($0.processIdentifier)
            return (attr(root,"AXWindows") as? [AXUIElement] ?? []).isEmpty
        } ?? true
        if manual && needsWindow {
            guard valid(), let url = running?.bundleURL ?? NSWorkspace.shared.urlForApplication(withBundleIdentifier:bundle)
            else { throw Failure("未找到魔杖管家，请检查是否已安装") }
            let configuration = NSWorkspace.OpenConfiguration()
            configuration.activates = false
            configuration.addsToRecentItems = false
            let opened = DispatchSemaphore(value:0)
            NSWorkspace.shared.openApplication(at:url, configuration:configuration) { _,_ in opened.signal() }
            guard opened.wait(timeout:.now()+6) == .success, app != nil else {
                throw Failure("魔杖管家未能启动，请检查应用状态")
            }
            report.record("wand-open","魔杖管家",to:running == nil ? "已启动" : "已请求打开窗口")
        }
        guard let companion = app else { return .skipped }
        let root = AXUIElementCreateApplication(companion.processIdentifier)
        AXUIElementSetMessagingTimeout(root,0.5)
        func panel()->Panel {
            var view = Panel()
            for window in attr(root,"AXWindows") as? [AXUIElement] ?? [] {
                var candidate = Panel()
                candidate.read(window)
                if candidate.receivingPage && candidate.toggle != nil { return candidate }
                if candidate.tab != nil { view = candidate }
            }
            return view
        }
        var view = panel()
        if manual {
            var requested = false
            for _ in 0..<40 {
                guard valid(), !companion.isTerminated else { throw Failure("收音设备或魔杖管家状态已变化") }
                if view.toggle != nil, view.receivingPage { break }
                if !requested, let tab = view.tab {
                    requested = AXUIElementPerformAction(tab,"AXPress" as CFString) == .success
                    if requested { report.record("wand-tab","魔杖管家",to:"已切换至 Wi-Fi 语音模式") }
                }
                Thread.sleep(forTimeInterval:0.15)
                view = panel()
            }
        }
        guard view.toggle != nil, view.receivingPage else {
            throw Failure("未能访问魔杖管家的 Wi-Fi 语音开关，请检查辅助功能权限和应用版本")
        }
        guard view.enabled else {
            if previous != nil { return .skipped }
            throw Failure("魔杖接收已关闭，已保留你的设置")
        }
        if previous == nil && valid() && MicrophoneRecovery.uid(device.id) == device.key &&
           MicrophoneRecovery.muted(device.id) == false && (MicrophoneRecovery.volume(device.id) ?? 0) > 0 {
            _ = try MicrophoneRecovery.restoreDefault(id:device.id,report:report)
            Thread.sleep(forTimeInterval:0.35)
            view = panel()
        }
        guard let toggle = view.toggle, view.receivingPage, view.texts.contains(device.name+" 就绪") else {
            throw Failure("请确认魔杖管家与系统使用同一输入设备")
        }
        if let previous {
            guard eligible(before:previous,route:route(device,tracking:previous),receiving:view.enabled,
                           forwarding:view.forwarding,standby:view.standby,allowStandby:allowStandby) else {
                return .skipped
            }
        }
        // Refuse to race a person interacting with the companion. Only observe
        // aggregate click/key counts, never the typed keys or microphone audio.
        func interactions() -> [UInt32] {
            [CGEventType.leftMouseDown,.keyDown].map { CGEventSource.counterForEventType(.combinedSessionState,eventType:$0) }
        }
        let start = interactions()
        let wasForeground = companion.isActive
        guard valid(), ready(device), attr(toggle,"AXValue") as? Int == 1,
              attr(toggle,"AXDescription") as? String == "关闭 Wi-Fi 语音模式",
              (!companion.isActive || interactions() == start),
              AXUIElementPerformAction(toggle,"AXPress" as CFString) == .success else { throw Failure("收音状态已变化，请重新检查") }
        // Only undo our own transition. Never retry a toggle after an ambiguous result.
        var sawOff = false
        for _ in 0..<12 {
            Thread.sleep(forTimeInterval:0.1)
            if (wasForeground || companion.isActive) && interactions() != start {
                throw Failure("检测到魔杖管家操作，已停止重连，请检查接收开关")
            }
            if let current = attr(toggle,"AXValue") as? Int {
                if current == 0 {
                    if !sawOff {
                        sawOff = true
                        report.record("wand-receive","魔杖电脑接收",from:"开",to:"关")
                    }
                } else if sawOff { throw Failure("接收状态已变化，已停止重连") }
            }
        }
        let off = panel()
        guard sawOff, let control = off.toggle, CFEqual(control,toggle), off.receivingPage,
              attr(control,"AXValue") as? Int == 0,
              attr(control,"AXDescription") as? String == "开启 Wi-Fi 语音模式",
              valid(), ready(device), (!(wasForeground || companion.isActive) || interactions() == start),
              attr(control,"AXValue") as? Int == 0, AXUIElementPerformAction(control,"AXPress" as CFString) == .success else {
            throw Failure("转发重连中断，请检查魔杖管家的接收开关")
        }
        var sawOn = false
        for _ in 0..<12 {
            Thread.sleep(forTimeInterval:0.5)
            if (wasForeground || companion.isActive) && interactions() != start {
                throw Failure("检测到魔杖管家操作，已停止核验接收状态")
            }
            let check = panel()
            guard let checked = check.toggle, CFEqual(checked,toggle), check.receivingPage, check.enabled else { continue }
            if !sawOn {
                sawOn = true
                report.record("wand-receive","魔杖电脑接收",from:"关",to:"开")
            }
            guard check.texts.contains(device.name+" 就绪"), ready(device) else { continue }
            if check.forwarding && route(device)?.active == true { return .forwarding }
            if check.standby && !check.forwarding { return .standby }
        }
        throw Failure("尚未确认转发，请按魔杖语音键检查电平")
    }
}
