import Foundation
import CryptoKit

@main struct UpdateCacheTest {
    actor Calls {
        var offsets:[UInt64] = []
        func add(_ value:UInt64) { offsets.append(value) }
        func read() -> [UInt64] { offsets }
    }
    static func main() async throws {
        let bytes = Data("valid-update-fixture".utf8)
        let digest = SHA256.hash(data:bytes).map { String(format:"%02x",$0) }.joined()
        let root = URL(fileURLWithPath:CommandLine.arguments[1],isDirectory:true)
        let update = LinkDeskUpdate(version:"1.2.3",url:URL(string:"https://github.com/test.dmg")!,size:Int64(bytes.count),digest:digest)
        let file = root.appendingPathComponent("1.2.3-" + digest + ".part")
        let calls = Calls()
        let fetch: @Sendable (URL,Set<String>,Int64,FileHandle,@escaping @Sendable (Int64,Int64?) -> Void) async throws -> Void = { _,_,_,output,_ in
            let offset = try output.seekToEnd()
            await calls.add(offset)
            try output.write(contentsOf:bytes.dropFirst(Int(offset)))
        }
        try bytes.write(to:file)
        try await update.download(in:root,progress:{ _,_ in },fetch:fetch)
        var offsets = await calls.read()
        precondition(offsets.isEmpty, "valid cache should not request bytes")
        try bytes.prefix(5).write(to:file)
        try await update.download(in:root,progress:{ _,_ in },fetch:fetch)
        offsets = await calls.read()
        precondition(offsets == [5], "partial cache must resume")
        try Data(repeating:0,count:bytes.count).write(to:file)
        try await update.download(in:root,progress:{ _,_ in },fetch:fetch)
        offsets = await calls.read()
        precondition(offsets == [5,0], "corrupt cache must restart")
        let other = LinkDeskUpdate(version:"1.2.4",url:update.url,size:update.size,digest:digest)
        try await other.download(in:root,progress:{ _,_ in },fetch:fetch)
        offsets = await calls.read()
        precondition(offsets == [5,0,0], "different version must not reuse cache")
        let legacy = root.appendingPathComponent(digest + ".part")
        try bytes.write(to:legacy)
        let migrated = LinkDeskUpdate(version:"1.2.5",url:update.url,size:update.size,digest:digest)
        try await migrated.download(in:root,progress:{ _,_ in },fetch:fetch)
        offsets = await calls.read()
        precondition(offsets == [5,0,0], "complete legacy cache must be validated and reused")
        try bytes.prefix(5).write(to:legacy)
        let resumed = LinkDeskUpdate(version:"1.2.6",url:update.url,size:update.size,digest:digest)
        try await resumed.download(in:root,progress:{ _,_ in },fetch:fetch)
        offsets = await calls.read()
        precondition(offsets == [5,0,0,5], "partial legacy cache must resume and validate")
    }
}
