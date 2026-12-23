import Foundation

@main struct TaskRecordsTest {
    struct Legacy: Codable { let id:UUID, date:Date, name:String, result:String }

    static func main() throws {
        func audio(_ explicit:Bool?, _ locked:String? = nil, _ monitor:Bool = false,
                   _ protect:Bool = false, _ reconnect:Bool = false) -> Bool {
            AudioInputPolicy.enabled(explicit:explicit,lockedUID:locked,monitoring:monitor,
                                     protection:protect,reconnect:reconnect)
        }
        precondition(!audio(nil) && !audio(nil,""))
        precondition(audio(nil,"saved-device") && audio(nil,nil,true) && audio(nil,nil,false,true))
        precondition(audio(nil,nil,false,false,true) && audio(true))
        precondition(!audio(false,"saved-device",true,true,true))
        let legacy = Legacy(id:UUID(),date:Date(),name:"旧版安装记录",result:"安装成功")
        let old = try JSONDecoder().decode(Record.self,from:JSONEncoder().encode(legacy))
        precondition(old.recordCategory == "应用管理" && old.events == nil)
        precondition(old.logOutcome == "succeeded")
        for (message, outcome) in [("未完成","failed"), ("已取消","cancelled"), ("已卸载","succeeded")] {
            var record = old
            record.result = message
            precondition(record.logOutcome == outcome)
        }

        func event(_ id:String, _ stage:String, _ state:String, _ time:Double,
                   _ message:String = "检查完成。", _ terminal:Bool = false) -> TaskRecordEvent {
            TaskRecordEvent(id:String(repeating:id,count:32),taskId:String(repeating:"b",count:32),
                category:"连接与配对",task:"连接头显",stage:stage,state:state,code:"USB_CHECK",
                message:message,action:"",at:time,startedAt:100,elapsedMs:Int((time-100)*1000),terminal:terminal)
        }
        for state in ["running","cancelled","succeeded","failed"] {
            var record = old
            record.events = [event("a", "检查", state, 101, "检查完成。", state != "running")]
            precondition(record.logOutcome == state)
        }

        let start = event("a","开始","running",100,"正在检查。")
        let finish = event("c","完成","succeeded",102,"检查完成。",true)
        var history = [old]
        precondition(TaskRecordStore.merge([finish,start],into:&history))
        precondition(history.count == 2 && history[0].events?.map(\.id) == [start.id,finish.id])
        precondition(history[0].result == "检查完成。")
        precondition(!TaskRecordStore.merge([finish],into:&history) && history[0].events?.count == 2)
        let unsafe = event("d","阶段","failed",103,"地址 192.168.1.9 不可达。",true)
        precondition(!unsafe.safe && !TaskRecordStore.merge([unsafe],into:&history))
        let secret = event("e","阶段","failed",103,String(repeating:"f",count:64),true)
        precondition(!secret.safe)
        let blocked = TaskRecordEvent(id:String(repeating:"3",count:32),taskId:String(repeating:"4",count:32),
            category:"更新与设置",task:"更新应用",stage:"准备更新",state:"failed",code:"UPDATE_BLOCKED",
            message:"文件操作尚未结束。",action:"请等待当前操作结束后重试。",at:103,startedAt:100,elapsedMs:3000,terminal:true)
        var updateHistory:[Record] = []
        precondition(blocked.safe && TaskRecordStore.merge([blocked],into:&updateHistory))
        precondition(updateHistory[0].recordCategory == "更新与设置" && updateHistory[0].logOutcome == "failed")
        let encoded = try JSONEncoder().encode(history)
        let restored = try JSONDecoder().decode([Record].self,from:encoded)
        precondition(restored.count == 2 && restored[0].events?.count == 2)
        let png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
        let app = RecordedApplication(package:"com.example.demo",name:"示例应用",icon:png)
        precondition(app.valid && !RecordedApplication(package:"bad/package",name:"示例",icon:png).valid)
        precondition(!RecordedApplication(package:"com.example.demo",name:"示例",icon:String(repeating:"A",count:65540)).valid)
        var oldApp = Record(id:UUID(),date:Date(),name:app.package,result:"卸载成功")
        oldApp.category = "应用管理"
        var records = [oldApp]
        precondition(TaskRecordStore.backfill(&records,from:[app]))
        precondition(records[0].application == app && records[0].result == "卸载成功")
        let saved = try JSONEncoder().encode(records)
        var reloaded = try JSONDecoder().decode([Record].self,from:saved)
        precondition(reloaded[0].application == app && !TaskRecordStore.backfill(&reloaded,from:[]))
        var unavailable = [Record(id:UUID(),date:Date(),name:"com.linkdesk.tourdemo",result:"卸载成功")]
        precondition(!TaskRecordStore.backfill(&unavailable,from:[app]) && unavailable[0].application == nil)
        var appEvent = TaskRecordEvent(id:String(repeating:"1",count:32),taskId:String(repeating:"2",count:32),
            category:"应用管理",task:"卸载应用",stage:"结束",state:"succeeded",code:"TASK_COMPLETED",
            message:"操作已完成。",action:"",at:101,startedAt:100,elapsedMs:1000,terminal:true)
        appEvent.application = app
        var appHistory = [oldApp]
        precondition(TaskRecordStore.merge([appEvent],into:&appHistory) && appHistory.count == 2)
        precondition(appHistory.allSatisfy { $0.application == app })
        let appReloaded = try JSONDecoder().decode([Record].self,from:JSONEncoder().encode(appHistory))
        precondition(appReloaded.allSatisfy { $0.application == app })
        print("Task records: legacy, merge, order, dedup and privacy checks passed.")
    }
}
