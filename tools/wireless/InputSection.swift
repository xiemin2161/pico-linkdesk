import SwiftUI

struct InputSection: View {
    @ObservedObject var model:Model
    @ObservedObject var meter:LiveMeter
    @State private var spinning = false
    @State private var dragging = false
    private var selection:some View {
        HStack(spacing:10) {
            Text("输入设备").fixedSize()
            Picker("选择设备",selection:$model.selectedMicrophoneID) {
                if model.selectedInput == nil {
                    Text(model.inputLocked ? "等待设备重连" : "设备未连接").tag(model.selectedMicrophoneID)
                }
                ForEach(model.microphoneDevices) { device in
                    Text(device.name).lineLimit(1).truncationMode(.middle).tag(device.key)
                }
            }.labelsHidden().pickerStyle(.menu).buttonStyle(.borderless).deskField().deskHover().frame(maxWidth:.infinity,alignment:.leading)
                .disabled(model.recoveringMicrophone || model.inputLocked || model.microphoneDevices.isEmpty)
                .accessibilityLabel("选择设备").help(model.inputLocked ? "请先解除锁定再选择其他设备" : "选择输入设备")
            Button {
                spinning = true
                model.refreshMicrophoneDevices()
                DispatchQueue.main.asyncAfter(deadline:.now()+0.7) { spinning = false }
            } label: {
                if spinning {
                    TimelineView(.animation) { tick in UpdateRing().rotationEffect(.degrees(tick.date.timeIntervalSinceReferenceDate*510)) }
                } else { UpdateRing() }
            }.buttonStyle(DeskControlStyle(round:true)).disabled(spinning).help("刷新设备列表").accessibilityLabel("刷新设备列表")
            DeskAction(model.recoveringMicrophone && !model.restartingWand ? "设置中…" : "设为默认",
                       icon:"checkmark.circle",prominent:true) {
                model.recoverMicrophone()
            }
            .disabled(model.selectedInput == nil || model.recoveringMicrophone)
            .help("设为 Mac 默认输入设备并刷新音量")
        }
    }

    private var levels:some View {
        VStack(spacing:6) {
            HStack(spacing:10) {
                Text("输入音量").frame(width:74,alignment:.leading)
                Slider(value:Binding(get:{ model.microphoneVolume },set:model.setMicrophoneVolume),in:0...1,onEditingChanged:{
                    dragging = $0
                    model.setVolumeEditing($0)
                })
                .disabled(!model.volumeSupported || model.recoveringMicrophone).accessibilityLabel("输入音量")
                Text(model.volumeSupported ? "\(Int((model.microphoneVolume*100).rounded()))%" : "不可调")
                    .monospacedDigit().frame(width:46,alignment:.trailing)
                if model.inputMuted == true {
                    DeskAction("解除静音",icon:"mic.slash") { model.unmuteInput() }
                }
            }.frame(minHeight:DeskControlStyle.height)
            HStack(spacing:10) {
                Text("输入电平").frame(width:74,alignment:.leading)
                if !model.levelMonitoring || meter.unavailable || meter.power == nil {
                    Text(model.levelMonitorStatus).font(.callout).foregroundStyle(.secondary)
                        .frame(maxWidth:.infinity,alignment:.leading)
                } else {
                    HStack(spacing:4) {
                        ForEach(0..<20,id:\.self) { index in
                            Capsule().fill(Double(index) < (meter.power ?? 0)*20 && model.inputMuted != true
                                           ? Color.green : Color.secondary.opacity(0.24))
                                .frame(maxWidth:7).frame(height:14)
                        }
                    }.frame(maxWidth:.infinity,alignment:.leading).accessibilityElement(children:.ignore)
                        .accessibilityLabel("输入电平").accessibilityValue("\(Int((meter.power ?? 0)*100))%")
                }
            }
        }
    }

    var body:some View {
        VStack(alignment:.leading,spacing:8) {
            Label("Mac 音频输入设备",deskImage:"mic").font(.title3.bold())
            selection
            DeskSwitch(title:"锁定设备",icon:"lock",isOn:Binding(get:{model.inputLocked},set:model.lockInput))
                .disabled(model.recoveringMicrophone || (!model.inputLocked && model.selectedInput == nil))
                .help("运行期间自动切回此默认输入。设备断开时等待重连，无法限制其他应用自行选择麦克风。")
            Divider()
            levels
            DeskSwitch(title:"监测输入电平",icon:"waveform",isOn:Binding(get:{model.levelMonitoring},set:model.setLevelMonitoring))
                .help("监测所选输入设备。切换页面后继续监测，只读取电平，不保存声音。")
            Divider()
            HStack {
                Text("收音保护").font(.headline)
                Spacer()
                DeskAction(model.restartingWand ? "正在恢复…" : "一键恢复收音",icon:"arrow.clockwise") { model.restoreWand() }
                    .disabled(model.recoveringMicrophone)
                    .help("设为默认、刷新音量并重连已开启的魔杖 Wi-Fi 收音，需要辅助功能权限")
            }
            Text(model.protectionOn ? model.protectionDetail : "静音保护已关闭")
                .font(.callout).foregroundStyle(.secondary).lineLimit(1).truncationMode(.tail)
                .frame(maxWidth:.infinity,alignment:.leading).help(model.protectionDetail)
            DeskSwitch(title:"防止 PICO 互联静音并检查收音",icon:"checkmark.shield",isOn:$model.protectionOn)
                .help("仅在确认 PICO 互联造成静音时恢复输入。")
                .disabled(model.restartingWand || (model.selectedInput == nil && !model.protectionOn))
            DeskSwitch(title:"PICO 静音恢复后重连魔杖电脑接收",icon:"link",isOn:$model.reconnectWandInStandby)
                .disabled(!model.protectionOn || model.restartingWand)
                .help("允许在确认 PICO 静音并解除后，将已开启的魔杖电脑接收重连一次，即使魔杖显示待机。")
        }
        .onDisappear { model.setVolumeEditing(false) }
        .onChange(of:model.protectionOn) { _,_ in model.syncProtection() }
        .onChange(of:model.reconnectWandInStandby) { _,value in
            UserDefaults.standard.set(value,forKey:"reconnectWandInStandby")
        }
        .onChange(of:model.selectedMicrophoneID) { _,value in
            UserDefaults.standard.set(value,forKey:"selectedMicrophoneID")
            model.syncProtection()
        }
        .onReceive(NotificationCenter.default.publisher(for:NSApplication.didBecomeActiveNotification)) { _ in
            model.refreshMicrophoneMetrics()
        }
        .onReceive(Timer.publish(every:0.6,on:.main,in:.common).autoconnect()) { _ in
            model.refreshMicrophoneMetrics(includeVolume:!dragging && !model.recoveringMicrophone)
        }
    }
}
