import Foundation

let files = FileManager.default
let source = URL(fileURLWithPath: CommandLine.arguments[1])
let target = URL(fileURLWithPath: CommandLine.arguments[2])
// Stage on the destination volume so a failed copy leaves the installed app intact.
let staged = target.deletingLastPathComponent().appendingPathComponent(".picoforge-install-" + UUID().uuidString)
do {
    try files.copyItem(at: source, to: staged)
    if files.fileExists(atPath: target.path) {
        _ = try files.replaceItemAt(target, withItemAt: staged, options: .usingNewMetadataOnly)
    } else {
        try files.moveItem(at: staged, to: target)
    }
} catch {
    if files.fileExists(atPath: staged.path) { try? files.trashItem(at: staged, resultingItemURL: nil) }
    fputs("安装失败，未能替换应用。请检查应用程序目录权限。\n", stderr)
    exit(1)
}
