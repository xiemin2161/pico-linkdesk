import AppKit
import Darwin
import Security

struct LinkDeskInstanceVersion: Codable, Comparable {
    let components: [Int]

    init?(_ value: String) {
        let pieces = value.split(separator: ".", omittingEmptySubsequences: false)
        let numbers = pieces.compactMap { Int($0) }
        guard pieces.count == 3, numbers.count == 3, numbers.allSatisfy({ $0 >= 0 }) else { return nil }
        components = numbers
    }

    static func < (lhs: Self, rhs: Self) -> Bool {
        lhs.components.lexicographicallyPrecedes(rhs.components)
    }
}

private final class LinkDeskInstanceLock {
    let fd: Int32

    init(_ url: URL) throws {
        let descriptor = open(url.path, O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW | O_NONBLOCK, mode_t(0o600))
        guard descriptor >= 0 else { throw POSIXError(.EACCES) }
        var info = stat()
        guard fstat(descriptor, &info) == 0, info.st_uid == getuid(), info.st_mode & S_IFMT == S_IFREG else {
            close(descriptor)
            throw POSIXError(.EACCES)
        }
        fd = descriptor
    }

    deinit { close(fd) }

    func acquire() throws -> Bool {
        if flock(fd, LOCK_EX | LOCK_NB) == 0 { return true }
        if errno == EWOULDBLOCK || errno == EINTR { return false }
        throw POSIXError(.EIO)
    }

    func unlock() { flock(fd, LOCK_UN) }

    func read() -> Data {
        var buffer = [UInt8](repeating: 0, count: 1024)
        let count = pread(fd, &buffer, buffer.count, 0)
        return count > 0 ? Data(buffer.prefix(count)) : Data()
    }

    func write(_ data: Data) throws {
        guard ftruncate(fd, 0) == 0, data.withUnsafeBytes({ pwrite(fd, $0.baseAddress, $0.count, 0) }) == data.count else {
            throw POSIXError(.EIO)
        }
    }
}

final class LinkDeskInstanceLifecycle {
    private struct Owner: Codable {
        let pid: pid_t
        let version: LinkDeskInstanceVersion
    }

    private struct Signature: Equatable {
        let team: String
        let certificate: Data
    }

    private let bundleID: String
    private let version: LinkDeskInstanceVersion
    private let oldestParticipant: LinkDeskInstanceVersion
    private let signature: Signature
    private let gate: LinkDeskInstanceLock
    private let lease: LinkDeskInstanceLock
    private let sender = ProcessInfo.processInfo.processIdentifier
    private let center = DistributedNotificationCenter.default()
    private var gateHeld = false
    private var timer: Timer?
    private var observer: NSObjectProtocol?
    private var previous: NSRunningApplication?
    private var focusRequest: (pid: pid_t, deadline: Date)?
    private var lastRequest = Date.distantPast
    private var legacyPID: pid_t?
    private let ready: () -> Void
    private let focus: () -> Void
    private let requestQuit: (pid_t) -> Void
    private let notice: (String?, Bool) -> Void
    private let exit: () -> Void

    init(bundle: Bundle = .main, directory: URL? = nil, oldestParticipant: String = "0.75.0",
         ready: @escaping () -> Void, focus: @escaping () -> Void,
         requestQuit: @escaping (pid_t) -> Void, notice: @escaping (String?, Bool) -> Void,
         exit: @escaping () -> Void) throws {
        guard let identifier = bundle.bundleIdentifier,
              let rawVersion = bundle.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String,
              let version = LinkDeskInstanceVersion(rawVersion),
              let oldest = LinkDeskInstanceVersion(oldestParticipant),
              let signature = Self.signature(ProcessInfo.processInfo.processIdentifier) else {
            throw POSIXError(.EACCES)
        }
        bundleID = identifier
        self.version = version
        self.oldestParticipant = oldest
        self.signature = signature
        self.ready = ready
        self.focus = focus
        self.requestQuit = requestQuit
        self.notice = notice
        self.exit = exit
        let root = directory ?? FileManager.default.homeDirectoryForCurrentUser
            .appendingPathComponent("Library/Application Support/VR LinkDesk/InstanceControl", isDirectory: true)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true,
                                                attributes: [.posixPermissions: 0o700])
        gate = try LinkDeskInstanceLock(root.appendingPathComponent("startup.lock"))
        lease = try LinkDeskInstanceLock(root.appendingPathComponent("running.lock"))
    }

    deinit {
        timer?.invalidate()
        if let observer { center.removeObserver(observer) }
    }

    private static func signature(_ pid: pid_t) -> Signature? {
        var code: SecCode?
        let attributes = [kSecGuestAttributePid as String: pid] as CFDictionary
        guard SecCodeCopyGuestWithAttributes(nil, attributes, [], &code) == errSecSuccess, let code,
              SecCodeCheckValidity(code, [], nil) == errSecSuccess else { return nil }
        var staticCode: SecStaticCode?
        guard SecCodeCopyStaticCode(code, [], &staticCode) == errSecSuccess, let staticCode else { return nil }
        var info: CFDictionary?
        guard SecCodeCopySigningInformation(staticCode, SecCSFlags(rawValue: kSecCSSigningInformation), &info) == errSecSuccess else { return nil }
        guard let details = info as? [String: Any],
              let team = details[kSecCodeInfoTeamIdentifier as String] as? String,
              let certificates = details[kSecCodeInfoCertificates as String] as? [SecCertificate],
              let leaf = certificates.first else { return nil }
        return Signature(team: team, certificate: SecCertificateCopyData(leaf) as Data)
    }

    private func trusted(_ app: NSRunningApplication) -> Bool {
        app.bundleIdentifier == bundleID && Self.signature(app.processIdentifier) == signature
    }

    private func version(of app: NSRunningApplication) -> LinkDeskInstanceVersion? {
        guard let url = app.bundleURL,
              let raw = Bundle(url: url)?.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String else { return nil }
        return LinkDeskInstanceVersion(raw)
    }

    private func name(_ command: String) -> Notification.Name {
        Notification.Name(bundleID + ".instance." + command)
    }

    func start() {
        timer = Timer.scheduledTimer(withTimeInterval: 0.4, repeats: true) { [weak self] _ in self?.advance() }
        advance()
    }

    private func post(_ command: String, to pid: pid_t) {
        center.postNotificationName(name(command), object: String(pid),
                                    userInfo: ["sender": sender], deliverImmediately: true)
    }

    private func receive(_ message: Notification) {
        guard let sender = message.userInfo?["sender"] as? NSNumber,
              let source = NSRunningApplication(processIdentifier: sender.int32Value), trusted(source),
              let sourceVersion = version(of: source) else { return }
        if message.name == name("focus"), sourceVersion <= version {
            focus()
            post("activated", to: source.processIdentifier)
        } else if message.name == name("takeover"), sourceVersion > version {
            requestQuit(source.processIdentifier)
        }
    }

    private func becomeOwner() throws {
        let takeover = name("takeover")
        // Both commands share a PID-scoped observer, with exact names checked before acting.
        observer = center.addObserver(forName: nil, object: String(sender), queue: .main) { [weak self] note in
            guard let self, note.name == takeover || note.name == self.name("focus") else { return }
            self.receive(note)
        }
        try lease.write(JSONEncoder().encode(Owner(pid: sender, version: version)))
        endStartup()
        notice(nil, false)
        ready()
    }

    private func endStartup() {
        timer?.invalidate()
        timer = nil
        if gateHeld { gate.unlock(); gateHeld = false }
    }

    private func finishDuplicate() {
        focusRequest = nil
        if let observer { center.removeObserver(observer); self.observer = nil }
        endStartup()
        exit()
    }

    private func advance() {
        do {
            if let request = focusRequest {
                if Date() >= request.deadline { finishDuplicate() }
                return
            }
            if !gateHeld {
                guard try gate.acquire() else { return }
                gateHeld = true
            }
            if let previous, !previous.isTerminated {
                if Date().timeIntervalSince(lastRequest) >= 1, trusted(previous) {
                    post("takeover", to: previous.processIdentifier)
                    lastRequest = .now
                }
                return
            }
            previous = nil
            if try lease.acquire() {
                let legacy = NSRunningApplication.runningApplications(withBundleIdentifier: bundleID)
                    .first { app in
                        app.processIdentifier != sender && !app.isTerminated &&
                        (version(of: app).map { $0 < oldestParticipant } ?? true)
                    }
                if let legacy {
                    lease.unlock()
                    if legacyPID != legacy.processIdentifier {
                        legacyPID = legacy.processIdentifier
                        if trusted(legacy) {
                            legacy.unhide()
                            legacy.activate(options: [])
                        }
                    }
                    notice("请在正在运行的旧版中完成任务并退出。退出后会自动打开新版。", false)
                    return
                }
                try becomeOwner()
                return
            }
            guard let owner = try? JSONDecoder().decode(Owner.self, from: lease.read()),
                  owner.pid != sender, let running = NSRunningApplication(processIdentifier: owner.pid),
                  !running.isTerminated, trusted(running) else {
                notice("正在等候当前运行的 VR LinkDesk。", false)
                return
            }
            if owner.version >= version {
                focusRequest = (owner.pid, Date().addingTimeInterval(2))
                observer = center.addObserver(forName: name("activated"), object: String(sender), queue: .main) { [weak self] note in
                    guard let self, let expected = self.focusRequest?.pid,
                          let sender = note.userInfo?["sender"] as? NSNumber, sender.int32Value == expected,
                          let source = NSRunningApplication(processIdentifier: expected), self.trusted(source) else { return }
                    self.finishDuplicate()
                }
                post("focus", to: owner.pid)
                running.unhide()
                running.activate(options: [])
            } else {
                previous = running
                lastRequest = .now
                post("takeover", to: owner.pid)
                notice("正在等待旧版完成任务并退出。", false)
            }
        } catch {
            lease.unlock()
            endStartup()
            notice("无法核验 VR LinkDesk 的运行状态，请退出已打开的窗口后重试。", true)
        }
    }
}
