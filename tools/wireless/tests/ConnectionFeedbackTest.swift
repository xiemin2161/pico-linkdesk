import Foundation

// Compile against a temporary Assistant.swift copy with @main removed and queued exposed.
@main struct ConnectionFeedbackTest {
    static func main() {
        var link = Link()
        link.online = true
        link.token = "headset"
        link.connectionLog = [
            ConnectionLogStep(stage:"USB", state:"failed", code:"USB_ERROR", message:"授权失败。", action:"请检查授权。"),
            ConnectionLogStep(stage:"无线", state:"succeeded", code:"OK", message:"已连接", action:"")
        ]
        precondition(link.refreshFailure(op:"status", quiet:false) == "授权失败。 请检查授权。")
        precondition(link.wifiConnected && link.refreshFailure(op:"status", quiet:true) == nil)
        precondition(link.refreshFailure(op:"connect", quiet:false) == nil)
        let payload = #"{"paired":true,"online":true,"host":"","headsetToken":"headset","wirelessAutomatic":true,"wirelessEnabled":false,"wirelessSupported":true}"#
        var status = try! JSONDecoder().decode(DirectSession.Status.self,from:Data(payload.utf8))
        for field in ["paired", "online"] {
            let invalid = payload.replacingOccurrences(of:"\"\(field)\":true", with:"\"\(field)\":false")
            let stale = try! JSONDecoder().decode(DirectSession.Status.self,from:Data(invalid.utf8))
            precondition(link.headsetWirelessHint(stale) == "头显无线调试：未知，头显自动开启无线调试：未知")
        }
        link.autoEnabled = false
        precondition(link.headsetWirelessHint(status) == "头显无线调试：已关闭，头显自动开启无线调试：已开启")
        link.token = "other"
        precondition(link.headsetWirelessHint(status) == link.headsetWirelessHint(nil))
        link.token = "headset"
        link.headsetWifiEnabled = true
        status.wirelessSupported = false
        precondition(link.headsetWirelessHint(status) == "头显无线调试：已开启，头显自动开启无线调试：不支持")
        let model = Model()
        precondition(model.connectionOperation.isEmpty)
        model.queued = ("connect",nil,nil)
        precondition(model.connectionOperation == "connect", "queued interaction must show immediately")
        model.queued = nil
        model.busy = "connect"
        precondition(model.connectionOperation == "connect", "spinner must stay visible while connecting")
        model.busy = ""
        precondition(model.connectionOperation.isEmpty, "spinner must clear after completion or failure")
    }
}
