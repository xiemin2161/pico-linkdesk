import Foundation

// Append to a temporary Assistant.swift copy with its @main attribute removed.
@main struct UpdateReleaseNotesTest {
    static func main() throws {
        func release(_ body: Any?) throws -> Data {
            var value: [String:Any] = [
                "tag_name":"v0.85.0", "draft":false, "prerelease":false,
                "assets":[["name":"VR-LinkDesk-macOS-arm64-0.85.0.dmg", "state":"uploaded",
                           "browser_download_url":"https://github.com/xiemin2161/vr-linkdesk/releases/download/v0.85.0/VR-LinkDesk-macOS-arm64-0.85.0.dmg",
                           "size":1, "digest":"sha256:" + String(repeating:"a",count:64)]]
            ]
            if let body { value["body"] = body }
            return try JSONSerialization.data(withJSONObject:value)
        }
        let actualBody = """
        ## VR LinkDesk 0.83.12

        ### 配对与界面
        - 优化 USB 配对与 Wi-Fi 连接。各项操作在原位显示加载图标，保留原有步骤和重试。
        - Mac、Windows、Android 普通与空间界面统一蓝色操作按钮的浅蓝底、蓝字和蓝色描边，悬停时增强反馈。

        ### 更新下载与安装
        - Mac、Windows 和头显助手复用大小与 SHA-256 匹配的完整安装包。未完成的下载支持续传，服务器不支持时重新下载。
        - 修复点击更新误报任务占用。

        旧版无法通过客户端更新时，请退出客户端，手动下载安装包。
        请用 SHA256SUMS.txt 核对附件。
        ### 下载
        - [安装包](https://example.com/file)
        ### 校验
        - SHA256: abc
        """
        let withNotes = try LinkDeskUpdate.candidate(release(actualBody),current:"0.84.0")
        precondition(withNotes?.notes?.contains("• 优化 USB 配对") == true)
        precondition(withNotes?.notes?.contains("• Mac、Windows 和头显助手复用") == true)
        precondition(withNotes?.notes?.contains("安装包](https") == false)
        precondition(withNotes?.notes?.contains("SHA256SUMS") == false)
        precondition(withNotes?.notes?.contains("SHA256: abc") == false)
        precondition(LinkDeskUpdate.displayNotes("- **功能**：[说明](https://example.com)") == "• 功能：说明")
        let mixed = LinkDeskUpdate.displayNotes("普通功能说明。\n1. 编号功能\n   续行内容\n- 无序功能\n\n请用 SHA256SUMS.txt 核对附件。")
        precondition(mixed == "普通功能说明。\n• 编号功能\n续行内容\n• 无序功能")
        let withoutNotes = try LinkDeskUpdate.candidate(release(nil),current:"0.84.0")
        precondition(withoutNotes?.notes == nil)
        let sameVersion = try LinkDeskUpdate.candidate(release("功能更新"),current:"0.85.0")
        precondition(sameVersion == nil)
    }
}
