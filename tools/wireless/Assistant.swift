import QuickLook
import Combine
import AppKit
import CryptoKit
import Security
import SwiftUI
import UniformTypeIdentifiers

struct Link: Decodable {
    var usb = false, online = false, listening = false, endpoint = "", live = false, enrolled = false, updated = 0.0
    var model = "", image = ""
    var token: String?, vendor: String?, hint: String?, mode: String?
    var target: String? { (online || usb) && token?.isEmpty == false ? token : nil }
    var usingUSB: Bool { mode == "usb" || (mode != "wifi" && usb) }
    var canConnect: Bool { usb ? live : enrolled && !endpoint.isEmpty }
    var title: String {
        if usingUSB { return target == nil ? "等待 USB 连接或授权" : "USB 已连接" }
        if online && target != nil { return "无线已连接" }
        return "无线未连接"
    }
    var instruction: String {
        if usingUSB { return target == nil ? "请插入数据线，并在头显内允许 USB 调试。" : "可通过 USB 安装应用、管理文件和清理空间。请保持数据线连接。" }
        if online && target != nil { return "可以通过 Wi-Fi 安装应用和调试。" }
        if !usb, let hint, !hint.isEmpty { return hint }
        if usb { return live ? (listening ? "端口已开启，点击连接即可继续调试。" : "已自动读取地址，开启后即可拔线。") : "请先将头显接入与 Mac 相同的 Wi-Fi。" }
        return enrolled ? "重启或更换网络后，请插线重新读取地址。" : "首次开启无线调试，请插入数据线并在头显内授权。"
    }
}

struct DeviceInfo: Decodable {
    let token: String, battery: Int, charging: Bool, used: Double, total: Double
}

struct InstalledApp: Decodable {
    let package: String, name: String, icon: String
    let size: Int64
    let usageSize: Int64?
    let cacheSize: Int64?
    let cacheBlocked: String?
    var title: String { name.isEmpty ? package : name }
    var hasSystemUsage: Bool { (usageSize ?? -1) >= 0 }
    var displaySize: Int64 { hasSystemUsage ? (usageSize ?? size) : size }
    var sizeLabel: String {
        displaySize < 0 ? "大小未知" : ByteCountFormatter.string(fromByteCount:displaySize,countStyle:.file)
    }
    var cacheIssue: String? {
        if let cacheBlocked, !cacheBlocked.isEmpty { return cacheBlocked }
        guard let cacheSize, cacheSize >= 0 else { return "缓存大小不可用" }
        return cacheSize == 0 ? "暂无缓存" : nil
    }
}

struct Job: Identifiable {
    let id = UUID()
    let url: URL, token: String
    let original: Bool
    var percent = 0, message = "等待安装"
    var waitingFor: URL?
    var stamp: String?
    var deadline: Date?
    var size: String {
        guard let bytes = try? url.resourceValues(forKeys:[.fileSizeKey]).fileSize, !url.hasDirectoryPath else { return "应用文件夹" }
        return ByteCountFormatter.string(fromByteCount:Int64(bytes),countStyle:.file)
    }
}

struct Record: Codable, Identifiable {
    let id: UUID, date: Date, name: String, result: String
}

struct CleanupItem: Decodable, Identifiable {
    let id,name,path,kind,reason:String
    let size:Int64
    let safe,canClean:Bool
}
struct CleanupReport: Decodable {
    let items,trash:[CleanupItem]
    let history,protected:[String]
    let autoScan,autoClean:Bool
    let warning,message:String
    let total,free:Int64
    let scanned:Bool?, cleanedBytes:Int64?, cleanedCount:Int?
    let totalCleanedBytes:Int64?, totalCleanedCount:Int?
    let cleanedApps:Int?, totalCleanedApps:Int?
    let cacheStatus:String?, unverified:Bool?
}

private struct UpdateError: LocalizedError {
    let reason: String
    init(_ reason:String) { self.reason = reason }
    var errorDescription: String? { reason }
}

private final class UpdateTransfer: NSObject, URLSessionDataDelegate, @unchecked Sendable {
    private let hosts: Set<String>
    private let limit: Int64
    private let output: FileHandle?
    private let completion: CheckedContinuation<Data,Error>
    private var received: Int64 = 0
    private var data = Data()
    private var failure: Error?

    init(hosts:Set<String>, limit:Int64, output:FileHandle?, completion:CheckedContinuation<Data,Error>) {
        self.hosts = hosts
        self.limit = limit
        self.output = output
        self.completion = completion
    }

    static func allowed(_ url:URL?, hosts:Set<String>) -> Bool {
        guard let url, let host = url.host, url.scheme == "https", url.user == nil,
              url.password == nil, url.port == nil else { return false }
        return hosts.contains(host)
    }

    static func fetch(_ url:URL, hosts:Set<String>, limit:Int64, output:FileHandle? = nil) async throws -> Data {
        guard allowed(url,hosts:hosts) else { throw UpdateError("更新下载地址无效。") }
        return try await withCheckedThrowingContinuation { continuation in
            let configuration = URLSessionConfiguration.ephemeral
            configuration.timeoutIntervalForRequest = 30
            configuration.timeoutIntervalForResource = 420
            let delegate = UpdateTransfer(hosts:hosts,limit:limit,output:output,completion:continuation)
            let session = URLSession(configuration:configuration,delegate:delegate,delegateQueue:nil)
            var request = URLRequest(url:url,cachePolicy:.reloadIgnoringLocalCacheData)
            request.setValue("VR-LinkDesk",forHTTPHeaderField:"User-Agent")
            session.dataTask(with:request).resume()
        }
    }

    func urlSession(_ session:URLSession, task:URLSessionTask, willPerformHTTPRedirection response:HTTPURLResponse,
                    newRequest request:URLRequest, completionHandler:@escaping (URLRequest?) -> Void) {
        if Self.allowed(request.url,hosts:hosts) { completionHandler(request) }
        else {
            failure = UpdateError("更新下载跳转到了未经允许的地址。")
            completionHandler(nil)
        }
    }

    func urlSession(_ session:URLSession, dataTask:URLSessionDataTask, didReceive response:URLResponse,
                    completionHandler:@escaping (URLSession.ResponseDisposition) -> Void) {
        guard let http = response as? HTTPURLResponse, http.statusCode == 200,
              Self.allowed(response.url,hosts:hosts), response.expectedContentLength <= limit else {
            failure = failure ?? UpdateError("GitHub 更新请求失败，或响应大小超出限制。")
            completionHandler(.cancel)
            return
        }
        completionHandler(.allow)
    }

    func urlSession(_ session:URLSession, dataTask:URLSessionDataTask, didReceive chunk:Data) {
        received += Int64(chunk.count)
        do {
            guard received <= limit else { throw UpdateError("更新下载超出大小限制。") }
            if let output { try output.write(contentsOf:chunk) }
            else { data.append(chunk) }
        } catch {
            failure = error
            dataTask.cancel()
        }
    }

    func urlSession(_ session:URLSession, task:URLSessionTask, didCompleteWithError error:Error?) {
        if let error = failure ?? error { completion.resume(throwing:error) }
        else { completion.resume(returning:data) }
        session.finishTasksAndInvalidate()
    }
}

private struct LinkDeskUpdate {
    struct ManualInstall {
        let image: URL
        let reason: String
    }

    private struct Release: Decodable {
        let tag_name: String
        let draft, prerelease: Bool
        let assets: [Asset]
    }
    private struct Asset: Decodable {
        let name, state: String
        let browser_download_url: URL
        let size: Int64
        let digest: String?
    }

    static let homepage = URL(string:"https://github.com/xiemin2161/vr-linkdesk")!
    static let converterDownload = URL(string:"https://github.com/ovrport/app/releases/latest")!
    private static let endpoint = URL(string:"https://api.github.com/repos/xiemin2161/vr-linkdesk/releases/latest")!
    private static let assetHosts: Set<String> = ["github.com","release-assets.githubusercontent.com","objects.githubusercontent.com"]
    private static let bundleID = "com.picoforge.wireless"
    private static let appName = "VR LinkDesk.app"

    let version: String
    let url: URL
    let size: Int64
    let digest: String

    static func versionParts(_ value:String) -> [Int]? {
        guard value.range(of:"\\A[0-9]+\\.[0-9]+\\.[0-9]+\\z",options:.regularExpression) != nil else { return nil }
        let parts = value.split(separator:".").compactMap { Int($0) }
        return parts.count == 3 ? parts : nil
    }

    static func candidate(_ data:Data, current:String) throws -> Self? {
        guard let installed = versionParts(current) else { throw UpdateError("当前版本无法用于检查更新。") }
        let release = try JSONDecoder().decode(Release.self,from:data)
        guard !release.draft, !release.prerelease, release.tag_name.hasPrefix("v") else { return nil }
        let version = String(release.tag_name.dropFirst())
        guard let latest = versionParts(version), installed.lexicographicallyPrecedes(latest) else { return nil }
        let filename = "VR-LinkDesk-macOS-arm64-\(version).dmg"
        let url = homepage.appendingPathComponent("releases/download/\(release.tag_name)/\(filename)")
        let matches = release.assets.filter { $0.name == filename }
        guard matches.count == 1, let asset = matches.first, asset.state == "uploaded", asset.browser_download_url == url,
              asset.size > 0, asset.size <= 512 * 1024 * 1024, let digest = asset.digest,
              digest.range(of:"\\Asha256:[0-9a-fA-F]{64}\\z",options:.regularExpression) != nil else {
            throw UpdateError("新版缺少可核验的 macOS 安装包或 SHA-256 校验值。")
        }
        return Self(version:version,url:url,size:asset.size,digest:String(digest.dropFirst(7)).lowercased())
    }

    static func latest(current:String) async throws -> Self? {
        let data = try await UpdateTransfer.fetch(endpoint,hosts:["api.github.com"],limit:2 * 1024 * 1024)
        return try candidate(data,current:current)
    }

    func validateImage(_ image:URL) throws {
        let input = try FileHandle(forReadingFrom:image)
        defer { try? input.close() }
        var actual: Int64 = 0
        var hash = SHA256()
        while let block = try input.read(upToCount:1024 * 1024), !block.isEmpty {
            actual += Int64(block.count)
            guard actual <= size else { throw UpdateError("安装包大小与 GitHub 记录不符。") }
            hash.update(data:block)
        }
        guard actual == size, hash.finalize().map({ String(format:"%02x",$0) }).joined() == digest else {
            throw UpdateError("安装包大小或 SHA-256 校验不符。")
        }
    }

    private static func diskImage(_ args:[String], timeout:TimeInterval) throws {
        let process = Process()
        let finished = DispatchSemaphore(value:0)
        process.executableURL = URL(fileURLWithPath:"/usr/bin/hdiutil")
        process.arguments = args
        process.standardOutput = FileHandle.nullDevice
        process.standardError = FileHandle.nullDevice
        process.terminationHandler = { _ in finished.signal() }
        try process.run()
        if finished.wait(timeout:.now() + timeout) == .timedOut {
            if process.isRunning { process.terminate() }
            if finished.wait(timeout:.now() + 2) == .timedOut && process.isRunning {
                kill(process.processIdentifier,SIGKILL)
            }
            throw UpdateError("更新磁盘映像操作超时。")
        }
        guard process.terminationStatus == 0 else { throw UpdateError("无法挂载或卸载更新磁盘映像。") }
    }

    private func verifyApp(_ app:URL) throws {
        let values = try app.resourceValues(forKeys:[.isSymbolicLinkKey,.isDirectoryKey])
        guard values.isDirectory == true, values.isSymbolicLink != true, let bundle = Bundle(url:app),
              bundle.bundleIdentifier == Self.bundleID,
              bundle.object(forInfoDictionaryKey:"CFBundleShortVersionString") as? String == version else {
            throw UpdateError("安装包中的应用标识或版本不符。")
        }
        var code: SecStaticCode?
        let flags = SecCSFlags(rawValue:kSecCSStrictValidate | kSecCSCheckNestedCode | kSecCSCheckAllArchitectures)
        guard SecStaticCodeCreateWithPath(app as CFURL,[],&code) == errSecSuccess, let code,
              SecStaticCodeCheckValidity(code,flags,nil) == errSecSuccess else {
            throw UpdateError("安装包中的应用签名校验失败。")
        }
    }

    private static func permissionDenied(_ error:Error) -> Bool {
        let ns = error as NSError
        if ns.domain == NSPOSIXErrorDomain && [Int(EACCES),Int(EPERM),Int(EROFS)].contains(ns.code) { return true }
        if ns.domain == NSCocoaErrorDomain && ns.code == NSFileWriteNoPermissionError { return true }
        return (ns.userInfo[NSUnderlyingErrorKey] as? Error).map(permissionDenied) ?? false
    }

    private func replaceApp(from app:URL, in directory:URL) throws {
        let files = FileManager.default
        let target = directory.appendingPathComponent(Self.appName,isDirectory:true)
        let exists = files.fileExists(atPath:target.path)
        if exists {
            let values = try target.resourceValues(forKeys:[.isSymbolicLinkKey,.isDirectoryKey])
            guard values.isDirectory == true, values.isSymbolicLink != true,
                  let bundle = Bundle(url:target), bundle.bundleIdentifier == Self.bundleID,
                  let current = bundle.object(forInfoDictionaryKey:"CFBundleShortVersionString") as? String,
                  let installed = Self.versionParts(current), let next = Self.versionParts(version),
                  installed.lexicographicallyPrecedes(next) else {
                throw UpdateError("应用程序目录中的副本身份或版本不符合升级条件。")
            }
        }
        let stage = directory.appendingPathComponent(".vr-linkdesk-\(UUID().uuidString)",isDirectory:true)
        try files.createDirectory(at:stage,withIntermediateDirectories:false,attributes:[.posixPermissions:0o700])
        defer { try? files.removeItem(at:stage) }
        let staged = stage.appendingPathComponent(Self.appName,isDirectory:true)
        try files.copyItem(at:app,to:staged)
        try verifyApp(staged)
        // An atomic swap leaves the old bundle at the staging path upon success, and untouched upon failure.
        guard renamex_np(staged.path,target.path,UInt32(exists ? RENAME_SWAP : RENAME_EXCL)) == 0 else {
            throw NSError(domain:NSPOSIXErrorDomain,code:Int(errno))
        }
    }

    private static let installDirectory = URL(fileURLWithPath:"/Applications",isDirectory:true)

    static func scheduleRelaunch() throws {
        // Launch Services must not forward the open request to the exiting process.
        let helper = Process()
        helper.executableURL = URL(fileURLWithPath:"/bin/sh")
        helper.arguments = ["-c", """
            attempt=0
            while [ "$attempt" -lt 300 ]; do
                attempt=$((attempt + 1))
                if ! kill -0 "$1" 2>/dev/null; then
                    exec /usr/bin/open "$2"
                fi
                /bin/sleep 0.1
            done
            """, "linkdesk-relaunch", String(ProcessInfo.processInfo.processIdentifier),
            installDirectory.appendingPathComponent(appName).path]
        helper.standardInput = FileHandle.nullDevice
        helper.standardOutput = FileHandle.nullDevice
        helper.standardError = FileHandle.nullDevice
        try helper.run()
    }

    func install() async throws -> ManualInstall? {
        let files = FileManager.default
        let directory = files.temporaryDirectory.appendingPathComponent("vr-linkdesk-\(UUID().uuidString)",isDirectory:true)
        try files.createDirectory(at:directory,withIntermediateDirectories:false,attributes:[.posixPermissions:0o700])
        let mount = directory.appendingPathComponent("mounted",isDirectory:true)
        let image = directory.appendingPathComponent(url.lastPathComponent)
        var keepImage = false
        defer {
            _ = rmdir(mount.path)
            if !keepImage { try? files.removeItem(at:image) }
            _ = rmdir(directory.path)
        }
        guard files.createFile(atPath:image.path,contents:nil,attributes:[.posixPermissions:0o600]) else {
            throw UpdateError("无法创建更新下载文件。")
        }
        let output = try FileHandle(forWritingTo:image)
        do {
            _ = try await UpdateTransfer.fetch(url,hosts:Self.assetHosts,limit:size,output:output)
            try output.close()
        } catch {
            try? output.close()
            throw error
        }
        try validateImage(image)
        try files.createDirectory(at:mount,withIntermediateDirectories:false)
        defer { try? Self.diskImage(["detach",mount.path,"-quiet"],timeout:8) }
        do {
            try Self.diskImage(["attach",image.path,"-readonly","-nobrowse","-noautoopen","-mountpoint",mount.path,"-quiet"],timeout:45)
        } catch {
            keepImage = true
            return ManualInstall(image:image,reason:"无法自动挂载。安装包已通过 SHA-256 校验。")
        }
        let app = mount.appendingPathComponent(Self.appName,isDirectory:true)
        try verifyApp(app)
        do {
            try replaceApp(from:app,in:Self.installDirectory)
            return nil
        } catch where Self.permissionDenied(error) {
            keepImage = true
            return ManualInstall(image:image,reason:"应用程序目录没有写入权限。安装包和应用已通过校验。")
        }
    }
}

final class Model: ObservableObject {
    @Published private(set) var checkingUpdate = false
    @Published private(set) var installingUpdate = false
    @Published private(set) var updateVersion: String?
    @Published private(set) var installedUpdateVersion: String?
    private var availableUpdate: LinkDeskUpdate?
    private var checkedOnStart = false
    var canInstallUpdate: Bool { !working && jobs.isEmpty && !loadingApps && !polling && !readingInfo && busy.isEmpty && queued == nil }

    private(set) var updateAnimationStart = Date()
    func checkForUpdate(manual:Bool = false) {
        guard !checkingUpdate, !installingUpdate, installedUpdateVersion == nil, manual || !checkedOnStart else { return }
        checkedOnStart = true
        guard let current = Bundle.main.object(forInfoDictionaryKey:"CFBundleShortVersionString") as? String else {
            if manual { toast("无法识别当前应用版本。",error:true) }
            return
        }
        updateAnimationStart = Date()
        checkingUpdate = true
        Task { @MainActor in
            defer { checkingUpdate = false }
            do {
                async let result = LinkDeskUpdate.latest(current:current)
                if manual { try await Task.sleep(for:.milliseconds(700)) }
                let update = try await result
                availableUpdate = update
                updateVersion = update?.version
                if manual { toast(update.map { "发现新版本 v\($0.version)" } ?? "当前已是最新版本") }
            } catch {
                if manual { toast((error as? UpdateError)?.reason ?? "无法检查 GitHub 更新，请稍后重试。",error:true) }
            }
        }
    }

    func installUpdate() {
        guard canInstallUpdate, !checkingUpdate, let update = availableUpdate else { return }
        updateAnimationStart = Date()
        installingUpdate = true
        toast("正在下载并验证 v\(update.version)。", info:true)
        Task { @MainActor in
            defer { installingUpdate = false }
            do {
                let manual = try await Task.detached(priority:.utility) { try await update.install() }.value
                if let manual {
                    NSWorkspace.shared.activateFileViewerSelecting([manual.image])
                    toast("\(manual.reason)请退出 VR LinkDesk，在访达双击安装包，再将新版拖入「应用程序」。",error:true)
                } else {
                    installedUpdateVersion = update.version
                    availableUpdate = nil
                    updateVersion = nil
                    do {
                        try LinkDeskUpdate.scheduleRelaunch()
                        NSApp.terminate(nil)
                    } catch {
                        toast("新版已安装，但无法自动重启。请退出后从「应用程序」打开新版。",error:true)
                    }
                }
            } catch {
                toast((error as? UpdateError)?.reason ?? "无法下载或安装更新，请稍后重试。",error:true)
            }
        }
    }

    @Published var report:CleanupReport?
    @Published var cleaning = ""
    @Published var cleanupFailure = ""
    @Published var didClean = false
    private var autoTarget:String?

    func cleanup(_ action:String, target:String, arg:String? = nil) {
        guard ready, link.target == target, !working, jobs.isEmpty, !loadingApps, busy.isEmpty, queued == nil else {
            if action != "auto" { toast("设备已切换或正在执行任务，请稍后重试。",error:true) }
            return
        }
        if action == "auto" {
            guard autoTarget != target else { return }
            autoTarget = target
        }
        fileBusy = true
        let removing = ["safe","clean"].contains(action)
        let earliestFinish = DispatchTime.now() + (removing ? 1.1 : 0)
        cleaning = action
        cleanupFailure = ""
        didClean = false
        DispatchQueue.global(qos:.utility).async {
            let result = Result {
                let args = ["clean",target,action] + (arg.map { [$0] } ?? [])
                return try JSONDecoder().decode(CleanupReport.self,from:Self.run(args,script:"desk.py"))
            }
            DispatchQueue.main.asyncAfter(deadline:earliestFinish) {
                self.fileBusy = false
                self.cleaning = ""
                if self.showingApps && self.apps.isEmpty { self.loadApps() }
                guard self.link.target == target else { return }
                switch result {
                case .success(let value):
                    self.report = value
                    if removing {
                        let apps = value.cleanedApps ?? 0
                        guard let count = value.cleanedCount, let size = value.cleanedBytes,
                              count >= 0, size >= 0, apps >= 0, count > 0 || apps > 0 || size == 0 else {
                            self.cleanupFailure = "结果未核实"
                            self.toast("未收到有效的清理统计，请重新扫描。",error:true)
                            return
                        }
                        if value.unverified == true { self.cleanupFailure = "结果未核实" }
                        else { self.didClean = true }
                    }
                    let message = [value.message,value.warning].filter { !$0.isEmpty }.joined(separator:"\n")
                    if !message.isEmpty { self.toast(message,error:!value.warning.isEmpty) }
                    if ["clean","safe","restore","auto"].contains(action) { self.readInfo() }
                case .failure(let error):
                    if ["scan","auto","clean","safe"].contains(action) {
                        self.cleanupFailure = ["clean","safe"].contains(action) ? "清理失败" : "扫描失败"
                    }
                    self.toast(error.localizedDescription,error:true)
                }
            }
        }
    }

    @Published var info: DeviceInfo?
    @Published var original = false
    @Published var jobs: [Job] = []
    @Published var apps: [InstalledApp] = []
    private struct CachePage: Decodable { let before:Int64; let message:String }
    private struct CacheCheck {
        let before: Int64
        var after: Int64?
    }
    @Published private var cacheChecks: [String:[String:CacheCheck]] = [:]
    @Published var fileBusy = false
    @Published var loadingApps = false
    @Published var removing = false
    @Published var cancelling = false
    @Published var history = (try? JSONDecoder().decode([Record].self,from:UserDefaults.standard.data(forKey:"history") ?? Data())) ?? []
    var showingApps = false
    private var readingInfo = false
    private var running: Process?
    var working: Bool { fileBusy || jobs.contains { $0.waitingFor == nil } || removing || installingUpdate || installedUpdateVersion != nil }

    private func record(_ name:String, _ result:String) {
        guard UserDefaults.standard.object(forKey:"keepHistory") as? Bool ?? true else { return }
        history.insert(Record(id:UUID(),date:Date(),name:name,result:result),at:0)
        history = Array(history.prefix(100))
        UserDefaults.standard.set(try? JSONEncoder().encode(history),forKey:"history")
    }

    func readInfo() {
        guard link.target != nil, !readingInfo else { return }
        readingInfo = true
        DispatchQueue.global().async {
            let value = try? JSONDecoder().decode(DeviceInfo.self,from:Self.run(["info"],script:"desk.py"))
            DispatchQueue.main.async {
                self.readingInfo = false
                self.info = value?.token == self.link.target ? value : nil
            }
        }
    }

    func loadApps(recheckCache:Bool = false) {
        guard !loadingApps, cleaning.isEmpty, let target = link.target else { return }
        loadingApps = true
        DispatchQueue.global().async {
            let result = Result { try JSONDecoder().decode([InstalledApp].self,from:Self.run(["apps",target],script:"desk.py")) }
            DispatchQueue.main.async {
                self.loadingApps = false
                guard self.link.target == target else { self.loadApps(); return }
                switch result {
                case .success(let packages):
                    if recheckCache, let checks = self.cacheChecks[target] {
                        let sizes = Dictionary(packages.compactMap { app in
                            app.cacheSize.flatMap { $0 >= 0 ? (app.package,$0) : nil }
                        },uniquingKeysWith:{ first,_ in first })
                        self.cacheChecks[target] = checks.reduce(into:[:]) { updated, entry in
                            updated[entry.key] = CacheCheck(before:entry.value.before,after:sizes[entry.key])
                        }
                    }
                    self.apps = packages.sorted { $0.title.localizedStandardCompare($1.title) == .orderedAscending }
                case .failure(let error): self.apps = []; self.toast(error.localizedDescription,error:true)
                }
            }
        }
    }

    func cacheChange(for package:String) -> Int64? {
        guard let target = link.target, let check = cacheChecks[target]?[package], let after = check.after else { return nil }
        return after - check.before
    }

    func openCacheSettings(_ app:InstalledApp) {
        guard let target = link.target, ready, !working, !loadingApps, busy.isEmpty, queued == nil,
              app.cacheIssue == nil else { return }
        loadingApps = true
        DispatchQueue.global().async {
            let result = Result { try JSONDecoder().decode(CachePage.self,from:Self.run(["deep",target,app.package],script:"desk.py")) }
            DispatchQueue.main.async {
                self.loadingApps = false
                guard self.link.target == target else { self.loadApps(); return }
                switch result {
                case .success(let page):
                    self.cacheChecks[target,default:[:]][app.package] = CacheCheck(before:page.before)
                    self.toast(page.message)
                case .failure(let error): self.toast(error.localizedDescription,error:true)
                }
            }
        }
    }

    func diagnose(_ package:String) {
        guard let target = link.target, !working, !loadingApps else { return }
        loadingApps = true
        DispatchQueue.global().async {
            let result = Result { try JSONDecoder().decode(String.self,from:Self.run(["diagnose",target,package],script:"desk.py")) }
            DispatchQueue.main.async {
                self.loadingApps = false
                guard self.link.target == target else { self.loadApps(); return }
                switch result {
                case .success(let message):
                    self.record(package,message)
                    self.toast(message)
                case .failure(let error): self.toast(error.localizedDescription,error:true)
                }
            }
        }
    }

    func uninstall(_ package:String, target:String) {
        guard link.target == target, apps.contains(where:{ $0.package == package }), !working, busy.isEmpty, queued == nil else {
            toast("设备或任务状态已改变，请刷新后重试。",error:true); return
        }
        removing = true
        DispatchQueue.global().async {
            let result = Result { try Self.run(["uninstall",target,package],script:"desk.py") }
            DispatchQueue.main.async {
                self.removing = false
                switch result {
                case .success:
                    self.cacheChecks[target]?[package] = nil
                    self.record(package,"卸载成功")
                    self.toast("卸载成功")
                case .failure(let error): self.record(package,"卸载失败"); self.toast(error.localizedDescription,error:true)
                }
                self.loadApps()
                self.perform(quiet:true)
            }
        }
    }

    static func installationURL(_ url:URL) -> URL? {
        guard url.isFileURL,
              let values = try? url.resourceValues(forKeys:[.isDirectoryKey,.isRegularFileKey,.isSymbolicLinkKey]),
              values.isSymbolicLink != true else { return nil }
        if values.isDirectory == true { return URL(fileURLWithPath:url.path, isDirectory:true) }
        guard values.isRegularFile == true, ["apk","zip"].contains(url.pathExtension.lowercased()) else { return nil }
        return url
    }

    @discardableResult func enqueue(_ urls:[URL]) -> Bool {
        guard !installingUpdate, installedUpdateVersion == nil else {
            toast("正在更新，请等待应用自动重启后再安装。",error:true)
            return false
        }
        guard let token = link.target, busy.isEmpty, !removing, !fileBusy, queued == nil else {
            toast("请先在“我的设备”中确认头显已连接且空闲。",error:true); return false
        }
        let previous = jobs.count
        for source in urls {
            guard let url = Self.installationURL(source) else {
                toast("仅支持 APK、ZIP 或解压后的整个文件夹。",error:true); continue
            }
            guard !jobs.contains(where:{ $0.url == url }) else { continue }
            jobs.append(Job(url:url,token:token,original:original))
        }
        guard jobs.count > previous else { return false }
        original = false
        next()
        return true
    }

    func cancel(_ job:Job) {
        if jobs.first?.id == job.id && running != nil {
            guard jobs[0].percent < 78 else { return }
            cancelling = true
            if let running, running.isRunning { running.terminate() }
        } else {
            jobs.removeAll { $0.id == job.id }
            record(job.url.lastPathComponent,"已取消")
        }
    }

    private struct Progress: Decodable {
        let percent:Int, message:String
        let output:String?, stamp:String?
    }

    static var converter: URL? {
        let id = "moe.crx.overport.app"
        let installed = URL(fileURLWithPath:"/Applications/overport.app")
        if Bundle(url:installed)?.bundleIdentifier == id { return installed }
        return NSWorkspace.shared.urlForApplication(withBundleIdentifier:id)
    }

    func showConverter(_ name: String) {
        guard let app = Self.converter else {
            toast("未找到 overport。请手动打开转换工具，结果保存到原 APK 旁。",error:true)
            return
        }
        toast("请在 overport 手动转换「" + name + "」，保存到原 APK 旁。", info:true)
        let config = NSWorkspace.OpenConfiguration()
        config.activates = true
        config.createsNewApplicationInstance = false
        NSWorkspace.shared.openApplication(at:app,configuration:config) { opened, error in
            opened?.unhide()
            opened?.activate(options:[.activateAllWindows])
            if error != nil {
                DispatchQueue.main.async { self.toast("无法打开 overport，请手动打开。",error:true) }
            }
        }
    }

    private func observe(_ id:UUID) {
        DispatchQueue.main.asyncAfter(deadline:.now()+2) { [weak self] in
            guard let self, let i = self.jobs.firstIndex(where:{$0.id == id}),
                  let file = self.jobs[i].waitingFor else { return }
            if (self.jobs[i].deadline ?? .distantPast) <= Date() {
                let job = self.jobs.remove(at:i)
                let message = "30 分钟内未收到转换结果，请转换后重新拖入"
                self.record(job.url.lastPathComponent,message)
                self.toast(message,error:true)
            } else if FileManager.default.fileExists(atPath:file.path) {
                self.jobs[i].waitingFor = nil
                self.jobs[i].message = "转换结果已就绪"
            } else {
                self.observe(id)
                return
            }
            self.next()
        }
    }

    private func next() {
        guard !installingUpdate, installedUpdateVersion == nil, running == nil, let i = jobs.firstIndex(where:{$0.waitingFor == nil}) else { return }
        if !busy.isEmpty || removing || fileBusy || queued != nil {
            DispatchQueue.main.asyncAfter(deadline:.now()+1) { [weak self] in self?.next() }
            return
        }
        if i != 0 { let ready = jobs.remove(at:i); jobs.insert(ready,at:0) }
        let job = jobs[0]
        let pipe = Pipe()
        let process: Process
        do {
            process = try Self.process([job.original ? "install-original" : "install",job.token,job.url.path] + (job.stamp.map { [$0] } ?? []),script:"desk.py",pipe:pipe)
            try process.run()
        } catch {
            finish(job,"无法启动安装工具",failed:true)
            return
        }
        running = process
        jobs[0].message = "正在检查应用"
        DispatchQueue.global(qos:.userInitiated).async {
            var pending = Data(), problem = ""
            var deferred: Progress?
            func consume(_ line:Data) {
                if let event = try? JSONDecoder().decode(Progress.self,from:line) {
                    if event.output != nil { deferred = event; return }
                    DispatchQueue.main.async {
                        guard self.jobs.first?.id == job.id else { return }
                        self.jobs[0].percent = min(100,max(0,event.percent))
                        self.jobs[0].message = event.message
                    }
                } else if !line.isEmpty { problem = String(decoding:line,as:UTF8.self) }
            }
            let handle = pipe.fileHandleForReading
            while true {
                let chunk = handle.availableData
                if chunk.isEmpty { break }
                pending.append(chunk)
                while let newline = pending.firstIndex(of:10) {
                    consume(Data(pending[..<newline]))
                    pending.removeSubrange(...newline)
                }
            }
            consume(pending)
            process.waitUntilExit()
            let failed = process.terminationStatus != 0
            DispatchQueue.main.async { [problem,deferred] in
                if process.terminationStatus == 42, let event = deferred,
                   let output = event.output, let stamp = event.stamp, !self.cancelling {
                    self.running = nil
                    var parked = self.jobs.removeFirst()
                    let first = parked.stamp == nil
                    parked.stamp = stamp
                    parked.waitingFor = URL(fileURLWithPath:output)
                    parked.message = "请在 overport 手动转换"
                    parked.deadline = parked.deadline ?? Date().addingTimeInterval(1800)
                    self.jobs.append(parked)
                    self.observe(job.id)
                    if first { self.showConverter(job.url.lastPathComponent) }
                    self.next()
                    return
                }
                let message = failed ? (problem.isEmpty ? (self.cancelling ? "已取消" : "安装失败") : problem) : (job.original ? "原包已安装，未验证运行" : "安装成功")
                self.finish(job,message,failed:failed && !message.contains("已取消"))
            }
        }
    }

    private func finish(_ job:Job, _ message:String, failed:Bool) {
        running = nil
        cancelling = false
        jobs.removeFirst()
        record(job.url.lastPathComponent,message)
        toast(job.url.lastPathComponent + " · " + message,error:failed)
        if jobs.isEmpty {
            perform(quiet:true)
            if showingApps { loadApps() }
        } else { DispatchQueue.main.async { self.next() } }
    }

    @Published var link = Link()
    @Published var busy = ""
    @Published var notice = ""
    @Published var failed = false
    @Published var informational = false
    @Published var ready = false
    private var polling = false
    private var queued: String?
    private var expiry: DispatchWorkItem?
    func toast(_ text: String, error: Bool = false, info: Bool = false) {
        informational = info
        expiry?.cancel()
        notice = text
        failed = error
        let task = DispatchWorkItem { [weak self] in self?.notice = "" }
        expiry = task
        DispatchQueue.main.asyncAfter(deadline: .now() + (error ? 8 : 4), execute: task)
    }

    static func process(_ args:[String], script:String, pipe:Pipe) throws -> Process {
        guard let resources = Bundle.main.resourceURL else {
            throw NSError(domain:"PICO",code:2,userInfo:[NSLocalizedDescriptionKey:"找不到应用资源，请重新解压。"])
        }
        let p = Process()
        p.executableURL = resources.appendingPathComponent("bin/python3.12")
        p.arguments = ["-I", "-S", "-B", "-u", resources.appendingPathComponent(script).path] + args
        var environment = ProcessInfo.processInfo.environment
        environment["PATH"] = resources.appendingPathComponent("bin").path + ":/usr/bin:/bin"
        environment["FORGE_ROOT"] = FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/PICO LinkDesk").path
        p.environment = environment
        p.standardOutput = pipe
        p.standardError = pipe
        return p
    }

    static func run(_ args:[String], script:String = "wireless.py") throws -> Data {
        let pipe = Pipe()
        let p = try process(args,script:script,pipe:pipe)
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
        // Mode preferences do not change the transport already bound by the background scan.
        guard busy.isEmpty, !working || (cleaning == "auto" && op.hasPrefix("prefer-")) else { return }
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
                        if next.hasPrefix("prefer-") || (self.ready && (next == "status" || next == "off" || (next == "disconnect") == self.link.online)) {
                            self.perform(next == "on" || next == "connect" ? (self.link.usb ? "on" : "connect") : next)
                        }
                    }
                }
                switch result {
                case .success(let current):
                    let changed = self.link.target != current.target
                    self.link = current; self.ready = true
                    if changed { self.apps = []; self.info = nil; self.report = nil; self.autoTarget = nil }
                    self.readInfo()
                    if !message.isEmpty { self.toast(message, error:problem) }
                    if let target = current.target { self.cleanup("auto",target:target) }
                    if changed && self.showingApps { self.loadApps() }
                case .failure(let error):
                    self.ready = false
                    self.link = Link(); self.info = nil; self.apps = []; self.report = nil; self.autoTarget = nil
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

private enum ConnectionSymbol {
    static let usb = "cable.connector"
    static let wifi = "wifi"
    static let source = "mappin.and.ellipse"
}

struct DevicePage: View {
    @ObservedObject var model: Model
    @State private var confirm = false

    var body: some View {
        let s = model.link
        let busy = !model.busy.isEmpty
        let color = s.target == nil ? Color.secondary : s.usingUSB ? Color.blue : Color.green
        VStack(alignment:.leading,spacing:12) {
            HStack {
                ForEach(["usb","wifi"],id:\.self) { mode in
                    let selected = s.usingUSB == (mode == "usb")
                    Button { model.perform("prefer-" + mode) } label: {
                        Label(mode == "usb" ? "USB 有线" : "Wi-Fi 无线",systemImage:mode == "usb" ? ConnectionSymbol.usb : ConnectionSymbol.wifi)
                            .frame(maxWidth:.infinity).padding(.vertical,8)
                            .background(selected ? Color.accentColor.opacity(0.14) : Color.secondary.opacity(0.07),in:RoundedRectangle(cornerRadius:8))
                            .foregroundStyle(selected ? Color.accentColor : Color.primary)
                    }.buttonStyle(.plain).accessibilityAddTraits(selected ? .isSelected : [])
                }
            }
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
                    Text(s.model.isEmpty ? "VR 头显" : s.model).lineLimit(1).minimumScaleFactor(0.7).font(.system(size:21,weight:.semibold))
                    HStack(spacing:6) {
                        Circle().fill(color).frame(width:8,height:8)
                        Text(model.ready ? s.title : busy ? "正在读取头显…" : "无法读取状态").font(.system(size:13,weight:.medium))
                    }
                }
                Spacer()
                if busy { ProgressView().controlSize(.small) }
                Button { model.perform() } label:{ Image(systemName:"arrow.clockwise") }.disabled(model.working).help("刷新连接状态").accessibilityLabel("刷新连接状态").keyboardShortcut("r")
            }
            VStack(spacing:12) {
                if s.usingUSB {
                    HStack {
                        Label("USB 连接",systemImage:ConnectionSymbol.usb)
                        Spacer()
                        Text(s.usb && s.target != nil ? "已授权" : "未连接")
                    }
                } else {
                    HStack {
                        Label("无线地址",systemImage:ConnectionSymbol.wifi)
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
                        Label("地址来源",systemImage:ConnectionSymbol.source)
                        Spacer()
                        Text(s.online ? "无线已核验" : s.live ? "实时读取" : s.endpoint.isEmpty ? "等待头显" : "上次记录")
                        if s.live {
                            Text(Date(),format:.dateTime.hour().minute()).foregroundStyle(Color.primary.opacity(0.77))
                        } else if s.updated>0 {
                            Text(Date(timeIntervalSince1970:s.updated),format:.dateTime.month().day().hour().minute()).foregroundStyle(Color.primary.opacity(0.77))
                        }
                    }
                }
            }
            .labelStyle(ConnectionLabelStyle())
            .padding(16).background(.background,in:RoundedRectangle(cornerRadius:13))
            Text(model.ready ? s.instruction : busy ? "正在核对设备身份…" : "请检查设备授权及项目工具是否可用。").foregroundStyle(Color.primary.opacity(0.77))
            if !s.usingUSB {
            HStack(spacing:10) {
                Button {
                    if s.online { model.perform("disconnect") }
                    else { model.perform(s.usb ? "on" : "connect") }
                } label: {
                    Label(s.online ? "断开连接" : s.usb && !s.listening ? "开启并连接" : "无线连接",systemImage:s.online ? "wifi.slash" : ConnectionSymbol.wifi)
                        .frame(maxWidth:.infinity)
                }.buttonStyle(.borderedProminent).disabled(!s.online && !s.canConnect)
                Button { confirm = true } label: {
                    Label("关闭无线调试",systemImage:"power").frame(maxWidth:.infinity)
                }.disabled(!s.online && !s.listening && (!s.enrolled || s.usb))
            }.controlSize(.large).disabled(!model.ready || model.working)
            Text("断开只影响本机，关闭会停止头显的无线调试。\n连接未加密，请仅在可信网络使用。")
                .font(.callout).foregroundStyle(Color.primary.opacity(0.77)).fixedSize(horizontal:false,vertical:true)
            }
        }.padding(20).frame(maxWidth:660).disabled(busy || (model.working && model.cleaning != "auto"))
        .alert("关闭头显的无线调试？",isPresented:$confirm) {
            Button("取消",role:.cancel){}
            Button("关闭无线调试",role:.destructive){model.perform("off")}
        } message: { Text("所有无线调试连接将断开。下次开启需要用 USB 连接头显。") }
    }
}

private struct RemoteFile: Decodable, Identifiable {
    let name: String, dir: Bool, size: Int64
    var id: Data { Data(name.utf8) }
    var media: Bool {
        guard !dir, let type = UTType(filenameExtension:(name as NSString).pathExtension) else { return false }
        return type.conforms(to:.image) || type.conforms(to:.movie)
    }
}

private actor ThumbnailReader {
    static let shared = ThumbnailReader()
    func read(_ target:String, _ path:String, _ names:[String]) -> [String:String] {
        struct Reply: Decodable { let images:[String:String] }
        guard !Task.isCancelled,
              let data = try? Model.run(["thumbs",target,path] + names,script:"desk.py"),
              let reply = try? JSONDecoder().decode(Reply.self,from:data) else { return [:] }
        return reply.images
    }
}

private struct FileBrowser: View {
    @AppStorage("fileGrid") private var grid = false
    @State private var revision = UUID()
    @State private var thumbnails: [Data:NSImage] = [:]
    @State private var moving: RemoteFile?
    @State private var origin = ""
    private var visibleItems:[RemoteFile] {
        moving == nil ? items : items.filter { $0.dir && child($0.name) != moveSource }
    }
    private var moveSource:String {
        (origin.isEmpty ? "" : origin + "/") + (moving?.name ?? "")
    }

    private func fetchThumbnails() async {
        let version = revision
        let media = items.filter { $0.media && thumbnails[$0.id] == nil }
        for start in stride(from:0,to:media.count,by:12) {
            guard !Task.isCancelled, version == revision else { return }
            let batch = media[start..<min(start+12,media.count)]
            let images = await ThumbnailReader.shared.read(target,path,batch.map(\.name))
            guard !Task.isCancelled, version == revision, target == model.link.target else { return }
            for item in batch {
                if let encoded = images[item.name], let data = Data(base64Encoded:encoded), let image = NSImage(data:data) {
                    thumbnails[item.id] = image
                }
            }
        }
    }

    private func move(_ source:String, to directory:String, returning:String) {
        perform("正在移动") {
            try Model.run(["files",target,"move",source,directory],script:"desk.py")
        } done: { _ in
            moving = nil
            model.toast("已移动到内部存储/" + directory)
            load(returning)
        }
    }

    // A per-list opaque URL carries no device identity or path outside the app.
    private func dragURL(_ item:RemoteFile) -> URL {
        URL(string:"linkdesk-move://\(revision.uuidString)/\(item.id.base64EncodedString())")!
    }

    private func drop(_ urls:[URL], into folder:RemoteFile) -> Bool {
        guard !blocked, moving == nil else { return false }
        if urls.count == 1, let source = items.first(where:{ dragURL($0) == urls[0] }) {
            guard source.id != folder.id else { return false }
            move(child(source.name),to:child(folder.name),returning:path)
            return true
        }
        return upload(urls,to:child(folder.name))
    }

    @ObservedObject var model: Model
    let target: String
    @State private var path = ""
    @State private var items: [RemoteFile] = []
    @State private var loaded = false
    @State private var waitingForInitialLoad = true
    @State private var creating = false
    @State private var folderName = ""
    @State private var deletion: RemoteFile?
    @State private var preview: URL?
    @State private var active = false
    @State private var hovering = false
    @State private var hoveredFolder: Data?
    @State private var status = ""
    private var blocked: Bool { model.working || !model.busy.isEmpty || !model.ready || model.link.target != target }
    private func child(_ name:String) -> String { path.isEmpty ? name : path + "/" + name }

    private func perform(_ title:String, temporary:URL? = nil, work:@escaping () throws -> Data, done:@escaping (Data) throws -> Void) {
        guard active, !blocked else { return }
        waitingForInitialLoad = false
        status = title
        model.fileBusy = true
        DispatchQueue.global(qos:.userInitiated).async {
            let result = Result { try work() }
            DispatchQueue.main.async {
                model.fileBusy = false
                status = ""
                guard active, model.link.target == target, model.ready else {
                    if let temporary, case .success = result { Self.clean(temporary) }
                    return
                }
                do { try done(result.get()) }
                catch { model.toast(error.localizedDescription,error:true) }
            }
        }
    }

    private func load(_ directory:String) {
        struct Listing: Decodable { let items:[RemoteFile] }
        perform("正在读取目录") {
            try Model.run(["files",target,"list",directory],script:"desk.py")
        } done: { data in
            items = try JSONDecoder().decode(Listing.self,from:data).items.sorted {
                $0.dir != $1.dir ? $0.dir : $0.name.localizedStandardCompare($1.name) == .orderedAscending
            }
            thumbnails = [:]
            revision = UUID()
            path = directory
            loaded = true
        }
    }

    private func change(_ action:String, name:String) {
        let destination = child(name)
        perform(action == "mkdir" ? "正在新建文件夹" : "正在删除") {
            try Model.run(["files",target,action,destination],script:"desk.py")
        } done: { _ in
            model.toast(action == "mkdir" ? "已新建文件夹" : "已删除")
            load(path)
        }
    }

    private func upload(_ urls:[URL], to directory:String) -> Bool {
        guard loaded, !blocked, !urls.isEmpty, urls.allSatisfy({
            $0.isFileURL && (try? $0.resourceValues(forKeys:[.isRegularFileKey]).isRegularFile) == true
        }) else { model.toast("请拖入本机普通文件。",error:true); return false }
        perform("正在上传（共 \(urls.count) 个文件）") {
            for (index,url) in urls.enumerated() {
                let destination = directory.isEmpty ? url.lastPathComponent : directory + "/" + url.lastPathComponent
                do { _ = try Model.run(["files",target,"upload",destination,url.path],script:"desk.py") }
                catch {
                    return Data("已上传 \(index)/\(urls.count)，在「\(url.lastPathComponent)」处停止。\(error.localizedDescription)".utf8)
                }
            }
            return Data()
        } done: { error in
            model.toast(error.isEmpty ? "已上传 \(urls.count) 个文件" : String(decoding:error,as:UTF8.self),error:!error.isEmpty)
            load(path)
        }
        return true
    }

    private func download(_ item:RemoteFile, previewing:Bool) {
        let destination:URL
        if previewing {
            let directory = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
            destination = directory.appendingPathComponent("预览").appendingPathExtension((item.name as NSString).pathExtension)
        } else {
            let panel = NSSavePanel()
            panel.nameFieldStringValue = item.name
            guard panel.runModal() == .OK, let url = panel.url else { return }
            guard !FileManager.default.fileExists(atPath:url.path) else { model.toast("文件已存在，请另存为其他名称。",error:true); return }
            destination = url
        }
        let source = child(item.name)
        perform(previewing ? "正在准备预览" : "正在下载",temporary:previewing ? destination : nil) {
            if previewing {
                try FileManager.default.createDirectory(at:destination.deletingLastPathComponent(),withIntermediateDirectories:false,attributes:[.posixPermissions:0o700])
            }
            do { return try Model.run(["files",target,"download",source,destination.path],script:"desk.py") }
            catch {
                if previewing { Self.clean(destination) }
                throw error
            }
        } done: { _ in
            if previewing { preview = destination } else { model.toast("下载完成") }
        }
    }

    private static func clean(_ url:URL) {
        try? FileManager.default.removeItem(at:url)
        _ = rmdir(url.deletingLastPathComponent().path)
    }

    var body: some View {
        VStack(spacing:12) {
            HStack {
                Button("上一级") { load(path.split(separator:"/").dropLast().joined(separator:"/")) }.disabled(path.isEmpty)
                Text(path.isEmpty ? "内部存储" : "内部存储 / " + path).lineLimit(1).truncationMode(.middle).frame(maxWidth:.infinity,alignment:.leading).help("/sdcard/" + path)
                Button("刷新") { load(path) }
                if moving != nil {
                    Button("根目录") { load("") }.disabled(path.isEmpty)
                } else {
                    Button("新建文件夹") { folderName = ""; creating = true }.disabled(!loaded)
                    Button("上传文件") {
                        let panel = NSOpenPanel()
                        panel.allowsMultipleSelection = true
                        if panel.runModal() == .OK { _ = upload(panel.urls,to:path) }
                    }.buttonStyle(.borderedProminent).disabled(!loaded)
                }
                Picker("显示方式",selection:$grid) {
                    Image(systemName:"list.bullet").accessibilityLabel("列表").help("列表").tag(false)
                    Image(systemName:"square.grid.2x2").accessibilityLabel("缩略图").help("缩略图").tag(true)
                }.labelsHidden().pickerStyle(.segmented).fixedSize()
            }
            HStack {
                if !status.isEmpty { ProgressView().controlSize(.small) }
                if let moving {
                    Text("移动「\(moving.name)」到当前文件夹").lineLimit(1).truncationMode(.middle)
                    Spacer()
                    Button("取消") { self.moving = nil; load(origin) }
                    Button("移动到此") { move(moveSource,to:path,returning:origin) }
                        .buttonStyle(.borderedProminent).disabled(path == origin)
                } else {
                    Text(status.isEmpty ? "拖入本机文件即可上传，拖动头显内的项目到文件夹即可移动" : status)
                    Spacer()
                    if loaded { Text("\(items.count) 项") }
                }
            }.foregroundStyle(.secondary)
            ScrollView {
                if grid {
                    LazyVGrid(columns:[GridItem(.adaptive(minimum:148),spacing:12)],spacing:16) {
                        entries
                    }.padding(.vertical,4)
                } else {
                    LazyVStack(spacing:0) { entries }
                }
            }.id(revision)
            .task(id:grid && moving == nil && !blocked ? revision : nil) {
                if grid && moving == nil && !blocked { await fetchThumbnails() }
            }.overlay {
                if visibleItems.isEmpty && status.isEmpty {
                    ContentUnavailableView(loaded ? (moving == nil ? "空文件夹" : "没有可进入的子目录") : "请刷新目录",systemImage:"folder")
                }
            }
        }.padding(.top,16).contentShape(Rectangle()).disabled(blocked)
        .overlay { if hovering && hoveredFolder == nil { RoundedRectangle(cornerRadius:10).stroke(Color.accentColor,lineWidth:2).allowsHitTesting(false) } }
        .dropDestination(for:URL.self) { urls,_ in moving == nil && upload(urls,to:path) } isTargeted: { hovering = $0 }
        .onAppear { active = true; load("") }
        .onChange(of:blocked) { _, busy in if !busy && waitingForInitialLoad { load("") } }
        .onDisappear { active = false; if let preview { Self.clean(preview) }; preview = nil }
        .onReceive(NotificationCenter.default.publisher(for:NSApplication.willTerminateNotification)) { _ in
            if let preview { Self.clean(preview) }
        }
        .quickLookPreview($preview)
        .onChange(of:preview) { old,_ in if let old { Self.clean(old) } }
        .alert("新建文件夹",isPresented:$creating) {
            TextField("文件夹名称",text:$folderName)
            Button("取消",role:.cancel) {}
            Button("新建") { change("mkdir",name:folderName) }
                .disabled(folderName.trimmingCharacters(in:.whitespacesAndNewlines).isEmpty || [".",".."].contains(folderName) || folderName.contains("/"))
        }
        .alert("确认删除？",isPresented:Binding(get:{deletion != nil},set:{if !$0 { deletion = nil }}),presenting:deletion) { item in
            Button("取消",role:.cancel) {}
            Button("删除",role:.destructive) { change("delete",name:item.name) }
        } message: { item in Text("将永久删除 /sdcard/\(child(item.name))。仅可删除文件或空文件夹。") }
    }

    private var entries: some View {
        ForEach(visibleItems) { item in
            if moving != nil {
                entry(item)
            } else if item.dir {
                entry(item).draggable(dragURL(item))
                    .background(hoveredFolder == item.id ? Color.accentColor.opacity(0.15) : .clear)
                    .dropDestination(for:URL.self) { urls,_ in drop(urls,into:item) }
                    isTargeted: { over in
                        if over { hoveredFolder = item.id } else if hoveredFolder == item.id { hoveredFolder = nil }
                    }
            } else {
                entry(item).draggable(dragURL(item))
            }
            if !grid { Divider() }
        }
    }

    private func entry(_ item:RemoteFile) -> some View {
        let movie = UTType(filenameExtension:(item.name as NSString).pathExtension)?.conforms(to:.movie) == true
        let icon = Image(systemName:item.dir ? "folder.fill" : item.media ? (movie ? "film" : "photo") : "doc")
            .foregroundStyle(item.dir ? Color.accentColor : .secondary)
        let name = Text(item.name).lineLimit(1).truncationMode(.middle).help(item.name)
        return Group {
            if grid {
                VStack(spacing:6) {
                    ZStack {
                        RoundedRectangle(cornerRadius:10).fill(.secondary.opacity(0.08))
                        if let image = thumbnails[item.id] {
                            Image(nsImage:image).resizable().scaledToFit()
                            if movie { Image(systemName:"play.circle.fill").font(.title).foregroundStyle(.white).shadow(radius:3) }
                        } else { icon.font(.system(size:44)) }
                    }.frame(height:100).clipShape(RoundedRectangle(cornerRadius:10))
                    HStack(spacing:4) {
                        name.frame(maxWidth:.infinity,alignment:.leading)
                        Menu { actions(item) } label: { Image(systemName:"ellipsis.circle") }
                            .menuStyle(.borderlessButton).menuIndicator(.hidden).fixedSize().accessibilityLabel("操作 " + item.name)
                    }
                }.contentShape(Rectangle()).contextMenu { actions(item) }
                .onTapGesture { if item.dir { load(child(item.name)) } else if item.media { download(item,previewing:true) } }
            } else {
                HStack(spacing:10) {
                    icon.font(.title2).frame(width:30)
                    name.frame(maxWidth:.infinity,alignment:.leading)
                    if !item.dir { Text(ByteCountFormatter.string(fromByteCount:item.size,countStyle:.file)).foregroundStyle(.secondary) }
                    actions(item)
                }.padding(.vertical,10).contentShape(Rectangle())
                .onTapGesture(count:2) {
                    if item.dir { load(child(item.name)) } else if item.media { download(item,previewing:true) }
                }
            }
        }
    }

    @ViewBuilder private func actions(_ item:RemoteFile) -> some View {
            if item.dir {
                Button("打开") { load(child(item.name)) }
            } else {
                if item.media { Button("预览") { download(item,previewing:true) } }
                Button("下载") { download(item,previewing:false) }
            }
            if moving == nil {
                Button("移动") { origin = path; moving = item }
                Button("删除",role:.destructive) { deletion = item }
            }
    }
}

private struct CleanupPage: View {
    @ObservedObject var model:Model
    let target:String
    @State private var section = "首页"
    @State private var directory = ""
    @State private var pending:String?
    @State private var argument:String?
    @State private var explanation = ""
    private func bytes(_ value:Int64) -> String {
        value == 0 ? "0 B" : ByteCountFormatter.string(fromByteCount:value,countStyle:.file)
    }
    private func cleanedItems(files:Int, apps:Int) -> String {
        guard apps > 0 else { return "\(files) 个文件" }
        let caches = "\(apps) 个应用的缓存"
        return files > 0 ? "\(files) 个文件 · \(caches)" : caches
    }
    private func ask(_ action:String, _ arg:String?, _ message:String) {
        argument = arg
        explanation = message
        pending = action
    }
    private func option(_ title:String, _ key:String, _ enabled:Bool) -> some View {
        Toggle(title,isOn:Binding(get:{ enabled },set:{ on in
            if key == "autoScan" && on && model.report?.autoClean == true {
                ask(key,"1","重新开启扫描会恢复工具残留自动清理。应用缓存需手动清理。")
            } else if key == "autoClean" && on {
                ask(key,"1","仅在连接后自动扫描开启时生效。直接移除有本机记录且校验相符的本工具过期临时组件。应用缓存需手动清理。")
            } else { model.cleanup(key,target:target,arg:on ? "1" : "0") }
        })).toggleStyle(.switch).controlSize(.small)
    }
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    private func ring(_ title:String, _ value:String, _ detail:String, spinning:Bool, removing:Bool = false) -> some View {
        ZStack {
            Circle().stroke(Color.accentColor.opacity(0.09),lineWidth:14)
            TimelineView(.animation(minimumInterval:1/30,paused:!spinning || reduceMotion)) { context in
                let period = removing ? 0.92 : 1.4
                let turns = context.date.timeIntervalSinceReferenceDate.truncatingRemainder(dividingBy:period) / period
                ZStack {
                if removing {
                    Circle().trim(from:0,to:0.4)
                        .stroke(Color.mint,style:StrokeStyle(lineWidth:6,lineCap:.round)).padding(15)
                        .rotationEffect(.degrees(reduceMotion ? 90 : -turns * 360))
                }
                Circle().trim(from:0,to:spinning ? 0.68 : 1)
                    .stroke(AngularGradient(colors:spinning ? [.cyan.opacity(0.05),.cyan,.blue,.cyan.opacity(0.05)] : [.blue,.cyan,.blue],center:.center),
                            style:StrokeStyle(lineWidth:14,lineCap:.round))
                    .rotationEffect(.degrees(spinning && !reduceMotion ? turns * 360 : -90))
                }
            }.accessibilityHidden(true)
            VStack(spacing:8) {
                Text(title).font(.system(size:15,weight:.medium)).foregroundStyle(.secondary)
                Text(value).font(.system(size:38,weight:.semibold,design:.rounded)).monospacedDigit()
                    .lineLimit(1).minimumScaleFactor(0.55)
                Text(detail).font(.callout).foregroundStyle(.secondary)
            }.frame(width:188).multilineTextAlignment(.center)
        }.frame(width:224,height:224).padding(7).accessibilityElement(children:.combine)
    }

    private var home:some View {
        let report = model.report
        let safe = report?.items.filter { $0.canClean && $0.safe } ?? []
        let direct = safe.reduce(Int64(0)) { $0 + $1.size }
        let scanned = report?.scanned == true
        let cleaned = report?.cleanedCount ?? 0
        let cleanedApps = report?.cleanedApps ?? 0
        let cacheStatus = report?.cacheStatus ?? ""
        let unavailable = scanned && safe.isEmpty && !cacheStatus.isEmpty
        let working = !model.cleaning.isEmpty
        let removing = ["safe","clean"].contains(model.cleaning)
        let failed = model.cleanupFailure
        let finished = model.didClean && failed.isEmpty
        let canStart = scanned && !finished && failed.isEmpty && !unavailable
        return VStack(spacing:22) {
            Spacer(minLength:4)
            if working {
                ring("头显存储",removing ? "清理中" : model.cleaning == "state" ? "读取中" : "扫描中","请保持设备连接",spinning:true,removing:removing)
            } else if !failed.isEmpty {
                ring("头显存储",failed,"请重新扫描",spinning:false)
            } else if finished {
                ring("本次已清理",bytes(report?.cleanedBytes ?? 0),cleaned > 0 || cleanedApps > 0 ? "清理完成" : "未清理任何项目",spinning:false)
            } else if scanned {
                ring("可清理空间估算",unavailable ? "不可用" : bytes(direct),safe.isEmpty ? "暂无安全项" : "共 \(safe.count) 项",spinning:false)
            } else {
                ring("可用空间",report.map { $0.total > 0 ? bytes($0.free) : "待扫描" } ?? "待扫描",
                     report.map { $0.total > 0 ? "共 " + bytes($0.total) : "头显存储" } ?? "头显存储",spinning:false)
            }
            Group {
                if working {
                    Text(removing ? "正在复核并清理所选项目" : "正在核对头显存储")
                } else if finished {
                    Text("本次清理 \(cleanedItems(files:cleaned,apps:cleanedApps))").font(.headline).foregroundStyle(.primary)
                } else if !failed.isEmpty {
                    Text(failed == "结果未核实" ? "未确认释放空间，请重新扫描" : "请检查设备连接后重试")
                } else if unavailable {
                    Text(cacheStatus).multilineTextAlignment(.center)
                } else {
                    Text("应用缓存清理后，部分内容可能需要重新下载")
                }
            }.foregroundStyle(.secondary).font(.system(size:14))
            Button {
                model.cleanup(canStart ? "safe" : "scan",target:target)
            } label: {
                Text(working ? "请稍候" : canStart ? "开始清理" : finished || unavailable || !failed.isEmpty ? "重新扫描" : "开始扫描")
                    .font(.system(size:16,weight:.semibold)).frame(width:164,height:28)
            }.buttonStyle(.borderedProminent).controlSize(.large).disabled(working)
            Spacer(minLength:4)
        }.frame(maxWidth:.infinity,maxHeight:.infinity)
    }

    var body:some View {
        VStack(alignment:.leading,spacing:14) {
            HStack(spacing:17) {
                if section != "首页" {
                    Button("返回首页") { section = "首页" }.buttonStyle(.link)
                }
                Spacer()
                ForEach(["明细","保护目录","回收站","清理历史","设置"],id:\.self) { item in
                    Button(item) { section = item }.buttonStyle(.plain)
                        .foregroundStyle(section == item ? Color.accentColor : Color.secondary)
                        .accessibilityAddTraits(section == item ? .isSelected : [])
                        .disabled(model.report == nil)
                }
            }
            if section == "首页" { home }
            else if let report = model.report { content(report) }
        }.padding(.top,16)
        .disabled(model.working || !model.busy.isEmpty || model.loadingApps || !model.jobs.isEmpty)
        .onChange(of:model.loadingApps,initial:true) { _, loading in
            if !loading && model.report == nil && !model.working { model.cleanup("state",target:target) }
        }
        .alert(pending == "purge" ? "永久删除本机备份？" : "确认操作？",isPresented:Binding(get:{pending != nil},set:{if !$0 { pending = nil }}),presenting:pending) { action in
            Button("取消",role:.cancel) {}
            Button(action == "purge" ? "永久删除" : "确认",role:.destructive) {
                if ["clean","safe"].contains(action) { section = "首页" }
                model.cleanup(action,target:target,arg:argument)
            }
        } message: { _ in Text(explanation) }
    }

    @ViewBuilder private func content(_ report:CleanupReport) -> some View {
        switch section {
        case "设置":
            option("连接后自动扫描","autoScan",report.autoScan)
            option("自动清理工具残留","autoClean",report.autoScan && report.autoClean)
                .disabled(!report.autoScan)
            Text("关闭自动扫描后，自动清理暂停。应用缓存需手动清理。").foregroundStyle(.secondary)
        case "保护目录":
            HStack {
                TextField("相对内部存储的目录，例如 Pictures/旅行",text:$directory).textFieldStyle(.roundedBorder)
                Button("添加保护") { model.cleanup("protect",target:target,arg:directory) }.disabled(directory.isEmpty)
            }
            List(report.protected,id:\.self) { path in
                HStack { Text(path); Spacer(); Button("解除保护") { ask("unprotect",path,"解除对 \(path) 的保护？") } }
            }.listStyle(.plain)
        case "清理历史":
            if report.history.isEmpty { ContentUnavailableView("暂无清理记录",systemImage:"clock") }
            List(report.history.indices,id:\.self) { index in Text(report.history[index]) }.listStyle(.plain)
        case "回收站":
            Text("备份保存在本机，建议保留 7 天。永久删除需手动确认。").foregroundStyle(.secondary)
            rows(report.trash,trash:true)
        default:
            Text("累计清理 \(bytes(report.totalCleanedBytes ?? 0)) · \(cleanedItems(files:report.totalCleanedCount ?? 0,apps:report.totalCleanedApps ?? 0))")
                .font(.headline)
            rows(report.items,trash:false)
        }
    }

    @ViewBuilder private func rows(_ items:[CleanupItem], trash:Bool) -> some View {
        if items.isEmpty {
            ContentUnavailableView(trash ? "回收站为空" : "暂无结果，可重新扫描",systemImage:trash ? "trash" : "magnifyingglass")
        } else {
            ScrollView {
                LazyVStack {
                    ForEach(items) { item in
                        HStack {
                            VStack(alignment:.leading,spacing:4) {
                                Text(item.name).font(.headline)
                                Text(item.path).lineLimit(2).truncationMode(.middle).help(item.path)
                                Text([item.kind,item.reason].filter { !$0.isEmpty }.joined(separator:" · ")).foregroundStyle(.secondary)
                            }.frame(maxWidth:.infinity,alignment:.leading)
                            Text((item.kind == "应用缓存" ? "约 " : "") + bytes(item.size)).monospacedDigit()
                            if trash {
                                Button("恢复") { model.cleanup("restore",target:target,arg:item.id) }
                                Button("彻底删除",role:.destructive) { ask("purge",item.id,"永久删除本机备份 \(item.path)，此操作无法撤销。不会删除头显上的文件。") }
                            } else if item.canClean {
                                Button(item.safe ? "清理" : "手动清理") {
                                    let message = item.kind == "应用缓存"
                                        ? "将清理该应用的缓存。应用可能需要重新下载缓存内容。"
                                        : item.safe
                                        ? "仅在有本机记录且校验相符时，直接移除本工具过期临时组件，不备份。"
                                        : "将文件备份到本机回收站并校验后，从头显移除。"
                                    ask("clean",item.id,"\(item.reason)\n\(item.path)\n\(message)")
                                }
                            } else { Text("仅查看").foregroundStyle(.secondary) }
                        }.padding(.vertical,6)
                        Divider()
                    }
                }
            }
        }
    }
}

private enum Page: String, CaseIterable {
    case devices = "我的设备", applications = "应用管理", files = "文件管理", cleanup = "空间管理", history = "任务记录", settings = "设置"
    var icon: String {
        switch self {
        case .devices: "vision.pro"
        case .applications: "square.grid.2x2"
        case .files: "folder"
        case .cleanup: "trash"
        case .history: "clock"
        case .settings: "gearshape"
        }
    }
}

// Keep the arc center on the button axis regardless of the arrowhead bounds.
private struct UpdateRing: View {
    var body: some View {
        Path { path in
            path.addArc(center:CGPoint(x:15,y:15), radius:7.5,
                        startAngle:.degrees(45), endAngle:.degrees(315), clockwise:false)
            path.addLine(to:CGPoint(x:21.7,y:11.1))
            path.move(to:CGPoint(x:17.1,y:11.1))
            path.addLine(to:CGPoint(x:21.7,y:11.1))
            path.addLine(to:CGPoint(x:21.7,y:6.5))
        }
        .stroke(style:StrokeStyle(lineWidth:2.2,lineCap:.round,lineJoin:.round))
        .frame(width:30,height:30)
    }
}

private struct UpdateButtonStyle: ButtonStyle {
    func makeBody(configuration: Configuration) -> some View {
        configuration.label.opacity(configuration.isPressed ? 0.7 : 1)
    }
}

private struct InstallGuide: View {
    @Environment(\.dismiss) private var dismiss

    private func steps(_ title: String, _ lines: [String]) -> some View {
        VStack(alignment:.leading,spacing:9) {
            Text(title).font(.headline)
            ForEach(lines.indices,id:\.self) { i in
                HStack(alignment:.top,spacing:9) {
                    Text(String(i+1)).font(.caption.bold()).foregroundStyle(.blue)
                        .frame(width:18,height:18).background(.blue.opacity(0.1),in:Circle())
                    Text(lines[i]).fixedSize(horizontal:false,vertical:true)
                }
            }
        }
    }

    var body: some View {
        VStack(alignment:.leading,spacing:14) {
            Text("安装说明").font(.title2.bold())
            ScrollView {
                VStack(alignment:.leading,spacing:16) {
                    steps("安装 APK、ZIP 或文件夹", [
                        "连接头显，确认目标设备。将可信的 APK、ZIP 或文件夹拖入安装区，也可以点击「选择文件」或「选择文件夹」。拖入后即开始安装。",
                        "每个文件夹只放一个应用，保留 APK 和配套的 OBB 数据包。安装进度见队列，完成后可在「任务记录」查看结果。",
                    ])
                    steps("Quest 转 PICO（需要手动转换时）", [
                        "在电脑上安装 overport，连接 PICO 并关闭「原包安装」。ZIP 请先解压。",
                        "把原 APK 或应用文件夹拖入 VR LinkDesk。若提示手动转换，软件会尝试打开 overport。没有弹出窗口时，请自行打开。",
                        "把同一个原 APK 再拖入 overport，点击转换。即使上一步拖入的是文件夹，这一步也只拖 APK。VR LinkDesk 不会代你执行转换。",
                        "将结果导出到原 APK 所在文件夹，不要覆盖原文件。\n例如，保留「游戏.apk」，将结果保存为「游戏.output.apk」。",
                        "保持头显连接和 VR LinkDesk 运行。校验通过后会自动匹配数据包并继续安装。若等待超过 30 分钟，请在导出后重新拖入原文件夹。",
                    ])
                }.frame(maxWidth:.infinity,alignment:.leading).padding(.trailing,8)
            }
            Divider()
            HStack {
                SwiftUI.Link("overport 官方下载",destination:LinkDeskUpdate.converterDownload)
                Spacer()
                Button("关闭") { dismiss() }.keyboardShortcut(.cancelAction)
            }
        }.padding(22).frame(width:580,height:464)
    }
}

private struct Dashboard: View {
    private enum StorageSection {
        case cleanup, deep
    }

    @ObservedObject var model: Model
    @State private var showInstallGuide = false
    @State private var page = Page.applications
    @State private var uninstalling = false
    @State private var storageSection = StorageSection.cleanup
    @State private var largestAppsFirst = true
    @State private var largestCacheFirst = true
    @State private var hovering = false
    @State private var removal: String?
    @State private var appSearch = ""
    @State private var cacheSearch = ""
    @AppStorage("refresh") private var refresh = true
    @AppStorage("keepHistory") private var keepHistory = true
    private let timer = Timer.publish(every:6, on:.main, in:.common).autoconnect()
    private let blue = Color(red:0.02, green:0.34, blue:1)

    private func navigation(_ item: Page) -> some View {
        Button { page = item } label: {
            HStack(spacing:13) {
                Image(systemName:item.icon).font(.system(size:21)).frame(width:26)
                Text(item.rawValue).font(.system(size:17,weight:.medium))
                Spacer()
            }.foregroundStyle(page == item ? blue : Color.primary)
                .padding(.horizontal,12).frame(height:42)
                .background(blue.opacity(page == item ? 0.14 : 0),in:RoundedRectangle(cornerRadius:10))
                .contentShape(Rectangle())
        }.buttonStyle(.plain).accessibilityAddTraits(page == item ? .isSelected : [])
        .disabled(["safe","clean","restore","purge"].contains(model.cleaning)
                  || (model.installedUpdateVersion != nil && item != .settings))
    }

    private var versionRow: some View {
        let version = Bundle.main.object(forInfoDictionaryKey:"CFBundleShortVersionString") as? String ?? "开发版"
        let action = model.installingUpdate ? "正在更新" : model.checkingUpdate ? "正在检测更新" : model.updateVersion.map { "更新至 v\($0)" } ?? "检测更新"
        return LabeledContent("版本") {
            HStack(spacing:8) {
                Text(version)
                if model.updateVersion != nil {
                    Text("有新版本").font(.caption.weight(.medium))
                        .foregroundStyle(.green).padding(.horizontal,7).padding(.vertical,3)
                        .background(.green.opacity(0.12),in:Capsule())
                }
                Button {
                    if model.updateVersion != nil { model.installUpdate() }
                    else { model.checkForUpdate(manual:true) }
                } label: {
                    Group {
                        if model.installingUpdate {
                            TimelineView(.animation) { tick in
                                let elapsed = tick.date.timeIntervalSince(model.updateAnimationStart)
                                let shift = CGFloat((elapsed / 0.8).truncatingRemainder(dividingBy:1)) * 22
                                ZStack {
                                    Image(systemName:"arrow.up").offset(y:-shift)
                                    Image(systemName:"arrow.up").offset(y:22-shift)
                                }
                                .frame(width:20,height:20).clipped()
                            }
                        } else if model.checkingUpdate {
                            TimelineView(.animation) { tick in
                                UpdateRing()
                                    .rotationEffect(.degrees(tick.date.timeIntervalSince(model.updateAnimationStart) * 360 / 0.7), anchor:.center)
                            }
                        } else if model.updateVersion == nil {
                            UpdateRing()
                        } else {
                            Image(systemName:"arrow.up")
                        }
                    }
                    .font(.system(size:15,weight:.semibold))
                    .foregroundStyle(Color.accentColor)
                    .frame(width:30,height:30)
                    .background(Color.accentColor.opacity(0.13),in:Circle())
                    .contentShape(Circle())
                }
                .buttonStyle(UpdateButtonStyle()).help(action).accessibilityLabel(Text(action))
                .disabled(model.checkingUpdate || model.installingUpdate || model.installedUpdateVersion != nil ||
                          (model.updateVersion != nil && !model.canInstallUpdate))
            }
        }
    }

    var body: some View {
        HStack(spacing:0) {
            VStack(spacing:9) {
                HStack(spacing:9) {
                    Image(systemName:"vision.pro.fill").font(.system(size:23)).foregroundStyle(.white)
                        .frame(width:39,height:39).background(blue.gradient,in:RoundedRectangle(cornerRadius:10))
                    Text("VR LinkDesk").font(.system(size:21,weight:.bold))
                }.padding(.bottom,14)
                ForEach(Page.allCases.dropLast(), id:\.self) { navigation($0) }
                Spacer()
                navigation(.settings)
            }.padding(.horizontal,10).padding(.vertical,18).frame(width:210)
                .background(Color(nsColor:.controlBackgroundColor).opacity(0.32).ignoresSafeArea())
            Divider()
            VStack(alignment:.leading,spacing:0) {
                HStack {
                    Text(page.rawValue).font(.system(size:31,weight:.bold))
                    if page == .applications {
                        Spacer()
                        Picker("应用管理", selection:$uninstalling) {
                            Text("安装").tag(false)
                            Text("卸载").tag(true)
                        }.labelsHidden().pickerStyle(.segmented).fixedSize()
                    } else if page == .cleanup {
                        Spacer()
                        Picker("空间管理",selection:$storageSection) {
                            Text("清理").tag(StorageSection.cleanup)
                            Text("深度清理").tag(StorageSection.deep)
                        }.labelsHidden().pickerStyle(.segmented).fixedSize()
                            .disabled(["safe","clean","restore","purge"].contains(model.cleaning))
                    }
                }.padding(.bottom,14)
                Divider()
                switch page {
                case .devices:
                    DevicePage(model:model).frame(maxWidth:.infinity)
                case .applications:
                    if uninstalling {
                        applications
                    } else {
                        summary
                        Divider()
                        HStack {
                            Toggle("原包安装（仅下一批）",isOn:$model.original)
                                .toggleStyle(.checkbox)
                                .help("仅安装可信文件。保留 APK 和签名，自动匹配数据包，不做平台转换，可能无法运行。")
                            Spacer()
                            Button("安装说明",systemImage:"questionmark.circle") { showInstallGuide = true }
                                .buttonStyle(.link)
                                .sheet(isPresented:$showInstallGuide) { InstallGuide() }
                        }
                        .padding(.top,12)
                        dropArea.padding(.top,8)
                        if !model.jobs.isEmpty { queue }
                    }
                case .files:
                    if let target = model.link.target, model.ready {
                        FileBrowser(model:model,target:target).id(target)
                    } else {
                        ContentUnavailableView("请先连接头显",systemImage:"vision.pro")
                    }
                case .cleanup:
                    if deepCleaning {
                        applications
                    } else if let target = model.link.target, model.ready {
                        CleanupPage(model:model,target:target).id(target)
                    } else { ContentUnavailableView("请先连接头显",systemImage:"vision.pro") }
                case .history:
                    records
                case .settings:
                    Form {
                        Toggle("每 6 秒自动刷新设备状态",isOn:$refresh)
                        Toggle("在本机保留最近 100 条任务记录",isOn:$keepHistory)
                            .onChange(of:keepHistory) { _, enabled in
                                if !enabled { UserDefaults.standard.removeObject(forKey:"history") }
                            }
                        Section("关于 VR LinkDesk") {
                            versionRow
                            SwiftUI.Link("VR LinkDesk 官方主页",destination:LinkDeskUpdate.homepage)
                        }
                        Section("关于 overport") {
                            LabeledContent("本机 overport", value: Model.converter.flatMap { Bundle(url:$0) }?.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "应用程序目录未检测到")
                            Text("安装普通 APK 无需 overport。若 Quest 应用需要外部转换，请先在电脑上安装 overport，并手动完成转换。VR LinkDesk 不会代你操作 overport。").fixedSize(horizontal:false,vertical:true)
                            Text("overport 由 ovrport 团队独立开发。").foregroundStyle(.secondary)
                            SwiftUI.Link("overport 官方下载",destination:LinkDeskUpdate.converterDownload)
                            SwiftUI.Link("查看 overport 项目与许可", destination: URL(string: "https://github.com/ovrport/app")!)
                        }
                    }.formStyle(.grouped)
                }
                Spacer(minLength:0)
            }.padding(20).frame(maxWidth:.infinity,maxHeight:.infinity,alignment:.topLeading)
                .background(Color(nsColor:.textBackgroundColor).ignoresSafeArea())
        }.frame(minWidth:910,minHeight:620).tint(blue)
        .disabled(model.installingUpdate)
        .overlay(alignment:.topTrailing) {
            if !model.notice.isEmpty {
                let tint: Color = model.failed ? .red : model.informational ? .blue : .green
                let symbol = model.failed ? "xmark" : model.informational ? "info" : "checkmark"
                HStack(spacing:8) {
                    Image(systemName:symbol).font(.system(size:10,weight:.bold))
                        .foregroundStyle(.white).frame(width:18,height:18)
                        .background(tint,in:Circle()).accessibilityHidden(true)
                    Text(model.notice).font(.callout).foregroundStyle(.primary)
                        .fixedSize(horizontal:false,vertical:true)
                }
                    .padding(.horizontal,12).padding(.vertical,10)
                    .frame(maxWidth:320).fixedSize(horizontal:true,vertical:true)
                    .background(tint.opacity(0.12),in:RoundedRectangle(cornerRadius:12))
                    .background(.regularMaterial,in:RoundedRectangle(cornerRadius:12))
                    .shadow(color:.black.opacity(0.14),radius:8).padding(12).allowsHitTesting(false)
            }
        }
        .onAppear { model.perform(); model.checkForUpdate() }
        .onReceive(timer) { _ in if refresh && removal == nil && !model.installingUpdate && model.installedUpdateVersion == nil { model.perform(quiet:true) } }
        .onChange(of:appListPage) { _, current in
            model.showingApps = current != nil
            if current != nil { model.loadApps() }
        }
    }

    private var folder: some View {
        ZStack {
            Image(systemName:"folder.fill").resizable().foregroundStyle(.cyan.gradient).frame(width:136,height:100)
            ForEach(["APK","ZIP"],id:\.self) { ext in
                Text(ext).font(.system(size:18,weight:.bold)).foregroundStyle(blue)
                    .frame(width:61,height:74).background(.white.gradient,in:RoundedRectangle(cornerRadius:7))
                    .rotationEffect(.degrees(ext == "APK" ? -13 : 15)).offset(x:ext == "APK" ? -25 : 24,y:-31)
            }
            Image(systemName:"arrow.down").font(.system(size:32,weight:.bold)).foregroundStyle(blue.gradient)
                .frame(width:135,height:65).background(LinearGradient(colors:[.cyan.opacity(0.85),.blue],startPoint:.topLeading,endPoint:.bottomTrailing),in:RoundedRectangle(cornerRadius:13)).offset(y:21)
        }.shadow(color:blue.opacity(0.18),radius:5,y:4).padding(.top,22).accessibilityHidden(true)
    }

    private func choose(directory:Bool) {
        let panel = NSOpenPanel()
        panel.canChooseDirectories = directory
        panel.canChooseFiles = !directory
        panel.prompt = directory ? "选择文件夹" : "选择文件"
        panel.allowsMultipleSelection = true
        if !directory { panel.allowedContentTypes = [.zip,UTType(filenameExtension:"apk") ?? .data] }
        if panel.runModal() == .OK { model.enqueue(panel.urls) }
    }

    private var dropArea: some View {
        let empty = model.jobs.isEmpty
        let picker = HStack(spacing:12) {
            Button { choose(directory:false) } label: {
                Text("选择文件").foregroundStyle(.white)
                    .frame(width:empty ? 154 : 110,height:empty ? 42 : 36)
                    .background(blue,in:RoundedRectangle(cornerRadius:10))
            }.keyboardShortcut("o")
            Button { choose(directory:true) } label: {
                Label("选择文件夹",systemImage:"folder").foregroundStyle(blue)
                    .frame(width:empty ? 154 : 138,height:empty ? 42 : 36)
                    .background(.background,in:RoundedRectangle(cornerRadius:10))
                    .overlay(RoundedRectangle(cornerRadius:10).stroke(blue.opacity(0.45)))
            }.keyboardShortcut("o",modifiers:[.command,.shift])
        }.buttonStyle(.plain).font(.system(size:empty ? 18 : 16,weight:.semibold))
        return Group {
            if empty {
                VStack(spacing:10) {
                    folder
                    Text("将应用拖到这里").font(.system(size:29,weight:.bold)).padding(.top,10)
                    Text("支持 APK、ZIP 或解压后的整个文件夹").font(.system(size:18)).foregroundStyle(.secondary)
                    picker.padding(.vertical,10)
                    Text(model.original ? "仅安装可信原包，保留签名和数据包，不转换，可能无法运行" : "手动转换后，同目录的 .output.apk 会自动匹配数据包并安装").font(.system(size:16)).foregroundStyle(.secondary)
                }.frame(maxWidth:.infinity,maxHeight:.infinity)
            } else {
                HStack(spacing:14) {
                    Image(systemName:"folder").font(.system(size:25)).foregroundStyle(blue)
                    Text("拖入更多应用").font(.system(size:17,weight:.semibold))
                    Spacer()
                    picker
                }.padding(.horizontal,16).frame(height:60)
            }
        }.background(blue.opacity(hovering ? 0.16 : 0.06),in:RoundedRectangle(cornerRadius:14))
            .overlay(RoundedRectangle(cornerRadius:14).stroke(blue,style:StrokeStyle(lineWidth:1,dash:[7,4])).allowsHitTesting(false))
            .contentShape(Rectangle())
            .dropDestination(for:URL.self) { urls,_ in model.enqueue(urls) }
                isTargeted: { hovering = $0 }
    }

    private var summary: some View {
        let s = model.link
        let info = model.info
        return HStack(spacing:22) {
            Group {
                if !s.image.isEmpty, let url = Bundle.main.url(forResource:s.image,withExtension:nil,subdirectory:"images"),
                   let photo = NSImage(contentsOf:url) {
                    Image(nsImage:photo).resizable().scaledToFit()
                } else {
                    Image(systemName:"vision.pro.fill").font(.system(size:60)).foregroundStyle(.secondary)
                }
            }.frame(width:148,height:110)
            VStack(alignment:.leading,spacing:12) {
                Button { page = .devices } label: {
                    HStack {
                        Text(s.model.isEmpty ? "我的设备" : s.model).font(.system(size:23,weight:.bold)).lineLimit(1).minimumScaleFactor(0.7)
                        Image(systemName:"chevron.down").fontWeight(.semibold)
                    }
                }.buttonStyle(.plain).help("查看连接详情")
                HStack(spacing:9) {
                    Circle().fill(s.target == nil ? Color.secondary : .green).frame(width:10,height:10)
                    Text(model.ready ? s.title : model.busy.isEmpty ? "未连接" : "正在读取…")
                    if let info, info.battery >= 0 {
                        Divider().frame(height:21).padding(.horizontal,6)
                        Image(systemName:info.charging ? "battery.100.bolt" : "battery.\(min(100, (info.battery + 12) / 25 * 25))").foregroundStyle(.green)
                        Text("\(info.battery)%")
                    }
                }.font(.system(size:16,weight:.medium))
            }
            Spacer(minLength:0)
            Divider().frame(height:76)
            VStack(alignment:.leading,spacing:6) {
                Text("存储空间").fontWeight(.semibold)
                if let info, info.total > 0 {
                    Text(String(format:"%.1f GB / %.1f GB",info.used,info.total)).monospacedDigit()
                    ProgressView(value:max(0,min(info.used / info.total,1))).padding(.top,4)
                } else {
                    Text("暂不可用").foregroundStyle(.secondary)
                }
            }.font(.system(size:16)).frame(width:194,alignment:.leading)
        }.frame(height:118)
    }

    private var queue: some View {
        VStack(alignment:.leading,spacing:13) {
            HStack {
                Text("安装队列").font(.system(size:25,weight:.bold))
                Text("\(model.jobs.count)").padding(.horizontal,8).padding(.vertical,3).background(.quaternary,in:RoundedRectangle(cornerRadius:5))
            }
            ScrollView {
                LazyVStack(spacing:14) {
                    ForEach(model.jobs) { job in
                        jobRow(job,active:job.waitingFor == nil && job.id == model.jobs.first?.id)
                        Divider()
                    }
                }
            }
        }.padding(.top,24)
    }

    private func jobRow(_ job:Job, active:Bool) -> some View {
        HStack(spacing:15) {
            Image(nsImage:NSWorkspace.shared.icon(forFile:job.url.path)).resizable().scaledToFit()
                .frame(width:active ? 102 : 80,height:active ? 102 : 80)
            VStack(alignment:.leading,spacing:8) {
                HStack {
                    Text((job.original ? "原包 · " : "") + job.url.lastPathComponent).font(.system(size:20,weight:.bold)).lineLimit(1).truncationMode(.middle)
                    Spacer()
                    if active {
                        Text(model.cancelling ? "正在取消…" : job.message).foregroundStyle(blue).lineLimit(2)
                        Text("\(job.percent)%").bold().foregroundStyle(blue).monospacedDigit()
                    } else {
                        if job.waitingFor != nil {
                            Button("打开 overport") { model.showConverter(job.url.lastPathComponent) }
                        } else { Label("等待安装",systemImage:"clock").foregroundStyle(.secondary) }
                    }
                }
                if active { ProgressView(value:Double(job.percent),total:100) }
                HStack {
                    Text(job.waitingFor == nil ? job.size : "请手动转换并保存到原 APK 旁，完成后自动安装")
                        .foregroundStyle(.secondary).lineLimit(2)
                    Spacer()
                    Button("取消") { model.cancel(job) }.buttonStyle(.link).disabled(active && (model.cancelling || job.percent >= 78))
                }
            }.font(.system(size:16))
        }
    }

    @State private var removalTarget = ""
    private var deepCleaning: Bool { page == .cleanup && storageSection == .deep }
    private var appListPage: Page? {
        deepCleaning || (page == .applications && uninstalling) ? page : nil
    }
    private var visibleApps: [InstalledApp] {
        let search = deepCleaning ? cacheSearch : appSearch
        let largestFirst = deepCleaning ? largestCacheFirst : largestAppsFirst
        return model.apps.filter {
            search.isEmpty || $0.title.localizedCaseInsensitiveContains(search)
                || $0.package.localizedCaseInsensitiveContains(search)
        }.sorted {
            let first = deepCleaning ? ($0.cacheSize ?? -1) : $0.displaySize
            let second = deepCleaning ? ($1.cacheSize ?? -1) : $1.displaySize
            if first < 0 || second < 0 { return first >= 0 && second < 0 }
            return largestFirst ? first > second : first < second
        }
    }

    private var applications: some View {
        VStack(spacing:12) {
            HStack {
                TextField("搜索应用名称或包名",text:deepCleaning ? $cacheSearch : $appSearch).textFieldStyle(.roundedBorder)
                if model.loadingApps || model.removing { ProgressView().controlSize(.small) }
                if deepCleaning {
                    Button(largestCacheFirst ? "缓存从大到小" : "缓存从小到大") { largestCacheFirst.toggle() }
                        .help("切换应用缓存排序方向")
                } else {
                    Button(largestAppsFirst ? "占用从大到小" : "占用从小到大") { largestAppsFirst.toggle() }
                        .help("切换应用占用排序方向")
                }
                Button(deepCleaning ? "刷新复测" : "刷新") { model.loadApps(recheckCache:deepCleaning) }
                    .disabled(model.loadingApps || model.working || model.link.target == nil)
            }
            if deepCleaning {
                Text("在头显中只点「清除缓存」，不要点「清除数据」。缓存可能包含离线内容。完成后可刷新复测，缓存差额仅供参考。")
                    .font(.callout).foregroundStyle(.secondary)
                    .frame(maxWidth:.infinity,alignment:.leading)
            }
            if model.link.target == nil {
                ContentUnavailableView("请先连接头显",systemImage:"vision.pro")
            } else if model.apps.isEmpty && !model.loadingApps {
                ContentUnavailableView("未读取到第三方应用",systemImage:"square.grid.2x2")
            } else {
                ScrollView {
                    LazyVStack(spacing:0) {
                        ForEach(visibleApps,id:\.package) { app in
                            applicationRow(app)
                            Divider()
                        }
                    }
                }.scrollIndicators(.hidden)
            }
        }.padding(.top,16)
        .alert("卸载应用？",isPresented:Binding(get:{removal != nil},set:{if !$0 { removal = nil }}),presenting:removal) { package in
            Button("取消",role:.cancel) {}
            Button("卸载",role:.destructive) { model.uninstall(package,target:removalTarget) }
        } message: { package in Text("将从头显卸载 \(package)，应用数据也可能被删除。") }
    }

    private func applicationRow(_ app:InstalledApp) -> some View {
        HStack(spacing:12) {
            Group {
                if !app.icon.isEmpty, let data = Data(base64Encoded:app.icon), let image = NSImage(data:data) {
                    Image(nsImage:image).resizable().scaledToFit()
                } else {
                    Image(systemName:"app.dashed").font(.system(size:32)).foregroundStyle(.secondary)
                }
            }.frame(width:44,height:44).accessibilityHidden(true)
            VStack(alignment:.leading,spacing:4) {
                Text(app.title).font(.system(size:17,weight:.semibold)).lineLimit(1)
                Text(app.package).font(.system(size:13)).foregroundStyle(.secondary).lineLimit(1).truncationMode(.middle)
                if deepCleaning, let issue = app.cacheIssue {
                    Text(issue).font(.caption).foregroundStyle(.secondary).fixedSize(horizontal:false,vertical:true)
                }
            }.textSelection(.enabled).frame(maxWidth:.infinity,alignment:.leading)
            if deepCleaning {
                cacheActions(app)
            } else {
                VStack(alignment:.trailing,spacing:3) {
                    Text(app.sizeLabel).font(.callout.monospacedDigit())
                        .padding(.horizontal,9).padding(.vertical,4)
                        .background(.secondary.opacity(0.12),in:Capsule())
                    if app.displaySize >= 0 {
                        Text(app.hasSystemUsage ? "系统统计" : "APK 与 OBB").font(.caption).foregroundStyle(.secondary)
                    }
                }.fixedSize()
                    .help(app.hasSystemUsage ? "Android 系统统计的应用本体与数据（含缓存）。" : "统计 APK（含拆分包）和 OBB，不含存档和缓存。")
                Button("诊断") { model.diagnose(app.package) }
                    .help("检查启动入口和最近一次退出原因，不启动应用")
                    .disabled(model.working || model.loadingApps || !model.busy.isEmpty)
                Button("卸载",role:.destructive) {
                    removalTarget = model.link.target ?? ""
                    removal = app.package
                }.disabled(model.working || model.loadingApps || !model.busy.isEmpty)
            }
        }.padding(.vertical,10)
    }

    private func cacheActions(_ app:InstalledApp) -> some View {
        let size = app.cacheSize ?? -1
        return HStack(spacing:12) {
            VStack(alignment:.trailing,spacing:3) {
                Text(size < 0 ? "缓存未知" : "缓存 \(ByteCountFormatter.string(fromByteCount:size,countStyle:.file))")
                    .font(.callout.monospacedDigit())
                if let change = model.cacheChange(for:app.package) {
                    let amount = ByteCountFormatter.string(fromByteCount:abs(change),countStyle:.file)
                    Text(change == 0 ? "复测无变化" : change < 0 ? "复测减少 \(amount)" : "复测增加 \(amount)")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }.fixedSize()
            Button("打开清理页") { model.openCacheSettings(app) }
                .disabled(app.cacheIssue != nil || model.working || model.loadingApps || !model.busy.isEmpty)
        }
    }

    private var records: some View {
        Group {
            if model.history.isEmpty {
                ContentUnavailableView("暂无任务记录",systemImage:"clock")
            } else {
                List(model.history) { record in
                    HStack {
                        VStack(alignment:.leading,spacing:4) {
                            Text(record.name).font(.headline)
                            Text(record.date.formatted()).foregroundStyle(.secondary)
                        }
                        Spacer()
                        Text(record.result).multilineTextAlignment(.trailing)
                    }.padding(.vertical,6)
                }.listStyle(.plain)
            }
        }
    }
}

@main struct Assistant: App {
    @StateObject var model = Model()
    var body: some Scene {
        Window("VR LinkDesk",id:"main") { Dashboard(model:model) }
            .windowStyle(.hiddenTitleBar)
            .defaultSize(width:990,height:650)
            .windowResizability(.contentMinSize)
    }
}
