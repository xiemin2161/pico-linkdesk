import Foundation
@main struct TestMicrophone {
    static func main() {
        let edge = Date(timeIntervalSince1970:1700000000)
        let format = DateFormatter()
        format.locale = Locale(identifier:"en_US_POSIX")
        format.dateFormat = "yyyy-MM-dd HH:mm:ss.SSS"
        func event(_ seconds:Double,_ body:String) -> String {
            "[\(format.string(from:edge.addingTimeInterval(seconds)))] [PSS] [debug] [555|0x1]"+body
        }
        let start = event(-0.1,"ForwardPeerRequestToClient: StartDisplayStreamingRequest")
        let mute = event(-0.01,"SetMicrophoneMute: mute= 1, this= 0x123")
        let changed = event(0.92,"NotifyAudioDeviceVolumeChanged: device volume changed, {selected, Device, kCapture, Virtual}, 1, 0.9, this= 0x123")
        let lines = [start,mute,changed]
        func accept(_ data:[String],_ delta:Double = 0)->Bool {
            PicoEvidence.matches(data,uid:"selected",edge:edge.addingTimeInterval(delta),service:{ $0 == 555 })
        }
        precondition(accept(lines))
        precondition(!accept([changed]))
        precondition(!accept([start,changed]))
        precondition(!accept([start,mute]))
        precondition(!accept([mute,changed]))
        precondition(!accept(lines,1))
        precondition(!accept(lines,-1))
        precondition(!accept([start,mute,changed.replacingOccurrences(of:"selected",with:"other")]))
        precondition(!accept([start,mute,changed.replacingOccurrences(of:"0x123",with:"0x321")]))
        precondition(!PicoEvidence.matches(lines,uid:"selected",edge:edge,service:{ _ in false }))
        let prior = event(-155,"NotifyAudioDeviceVolumeChanged: device volume changed, {selected, Device, kCapture, Virtual}, 0, 0.9, this= 0x123")
        let stop = event(0.25,"StopDisplayStreaming: stop_all=0")
        let reset = event(0.42,"Reset: reset audio device manager, this= 0x123")
        precondition(accept([prior,start,mute,stop,reset]))
        precondition(!accept([start,mute,stop,reset]))
        precondition(!accept([prior,start,mute,reset]))
        precondition(!accept([prior,start,mute,stop,reset],0.2))
        precondition(!accept([prior,start,mute,stop,reset.replacingOccurrences(of:"0x123",with:"0x321")]))
        let gain = event(-0.009,"SetMicrophoneVolume: volume= 0.9, this= 0x123")
        let batch = PicoEvidence.match([start,mute,gain,changed],uid:"selected",edge:edge,service:{ $0 == 555 })!
        precondition(batch.permits(initial:1,settled:0.9,current:0.9))
        precondition(!batch.permits(initial:1,settled:0.9,current:0.7))
        precondition(!batch.permits(initial:1,settled:0.7,current:0.7))
        precondition(!batch.permits(initial:1,settled:0,current:0))
        let other = PicoEvidence.match([start,mute,gain.replacingOccurrences(of:"0x123",with:"0x321"),changed],uid:"selected",edge:edge,service:{ _ in true })!
        precondition(!other.permits(initial:1,settled:0.9,current:0.9))
        precondition(other.permits(initial:0.9,settled:0.9,current:0.9))
        func recover(_ pid:pid_t?, active:Bool = false, receiving:Bool = true, forwarding:Bool = true,
                     standby:Bool = false, allowStandby:Bool = false) -> Bool {
            WandRecovery.eligible(before:12,route:pid.map { ($0,active) },receiving:receiving,forwarding:forwarding,
                                  standby:standby,allowStandby:allowStandby)
        }
        precondition(recover(12))
        precondition(!recover(12,active:true))
        precondition(recover(12,active:true,allowStandby:true))
        precondition(!recover(nil))
        precondition(!recover(13))
        precondition(!recover(12,forwarding:false))
        precondition(!recover(12,receiving:false))
        precondition(!recover(12,standby:true))
        precondition(!recover(12,active:true,forwarding:false,standby:true))
        precondition(recover(12,active:true,forwarding:false,standby:true,allowStandby:true))
        precondition(recover(12,active:false,forwarding:false,standby:true,allowStandby:true))
        precondition(!recover(12,active:true,receiving:false,forwarding:false,standby:true,allowStandby:true))
        precondition(!recover(13,active:true,forwarding:false,standby:true,allowStandby:true))
        precondition(!WandRecovery.eligible(before:nil,route:nil,receiving:true,forwarding:true,standby:false,allowStandby:true))
        let changes = [
            AudioChange(key:"volume:7",label:"输入音量",before:"100%",after:"99%"),
            AudioChange(key:"volume:7",label:"输入音量",before:"99%",after:"100%"),
            AudioChange(key:"mute:7",label:"输入静音",before:"开",after:"关"),
            AudioChange(key:"wand",label:"魔杖电脑接收",before:"开",after:"关"),
            AudioChange(key:"wand",label:"魔杖电脑接收",before:"关",after:"开"),
            AudioChange(key:"default",label:"默认输入",before:"设备 A",after:"设备 A")
        ]
        precondition(AudioChange.summarize(changes) == """
        输入音量 100% → 99% → 100%
        输入静音 开 → 关
        魔杖电脑接收 开 → 关 → 开
        """)
        precondition(AudioChange.summarize(Array(changes.prefix(4))).hasSuffix("魔杖电脑接收 开 → 关"))
        let slider = ["100%","80%","50%","0%","30%","70%","100%"]
        let drag = zip(slider,slider.dropFirst()).map {
            AudioChange(key:"volume:7",label:"输入音量",before:$0,after:$1)
        }
        precondition(AudioChange.summarize(drag) == "输入音量 100% → 0% → … → 100%")
        let external = AudioChange(key:"volume:7",label:"输入音量",before:"20%",after:"80%")
        precondition(AudioChange.summarize([changes[0],external]) == "输入音量 100% → 99%\n输入音量 20% → 80%")

        var meter = InputLevelHealth()
        func check(_ time:Double, connected:Bool = true, reading:Double?) -> String? {
            meter.check(deviceAvailable:connected,lastReading:reading.map{edge.addingTimeInterval($0)},
                        now:edge.addingTimeInterval(time))
        }
        precondition(check(0,reading:0) == nil)
        precondition(check(20,reading:20) == nil)
        precondition(check(21,reading:21) == nil)
        precondition(check(32,reading:32) == nil)
        precondition(check(33,reading:33) == nil)
        precondition(check(44,reading:44) == nil)
        precondition(check(48,reading:48) == nil)
        precondition(check(49,reading:49) == nil)
        precondition(check(56,reading:49) == InputLevelHealth.Issue.stalled.detail)
        precondition(meter.takeRestart(now:edge.addingTimeInterval(56)))
        precondition(!meter.takeRestart(now:edge.addingTimeInterval(57)))
        precondition(check(70,reading:nil) == nil)
        precondition(!meter.takeRestart(now:edge.addingTimeInterval(70)))
        precondition(meter.takeRestart(now:edge.addingTimeInterval(71)))
        precondition(check(72,reading:72) == "输入电平采样已恢复")
        precondition(!meter.takeRestart(now:edge.addingTimeInterval(72.5)))
        precondition(check(73,connected:false,reading:nil) == InputLevelHealth.Issue.disconnected.detail)
        precondition(!meter.takeRestart(now:edge.addingTimeInterval(93)))
        precondition(check(74,connected:false,reading:nil) == nil)
        precondition(check(75,reading:75) == "输入电平采样已恢复")
        precondition(check(7200,reading:7200) == nil && meter.issue == nil)
        print("通过 21 项静音来源及音量、14 项转发保护、4 项通知合并、21 项电平监测校验")
    }
}
