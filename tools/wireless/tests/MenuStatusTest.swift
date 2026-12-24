import AppKit
import Combine

// Compile with Assistant.swift excluding its @main App, as for TaskRecordsTest.
@main struct MenuStatusTest {
    @MainActor static func main() throws {
        _ = NSApplication.shared
        NSApp.setActivationPolicy(.accessory)
        let item = NSStatusBar.system.statusItem(withLength:NSStatusItem.squareLength)
        defer { NSStatusBar.system.removeStatusItem(item) }
        let links = CurrentValueSubject<Link,Never>(Link())
        let observer = bindMenuLogo(item, links:links.eraseToAnyPublisher())
        defer { observer.cancel() }
        let cases: [(Bool?,Bool,Bool,Bool,Bool,Bool,Bool,String,String)] = [
            (nil,false,false,false,false,false,false,"检测中","检测中"),
            (false,false,false,false,false,false,false,"未配对","未配对"),
            (false,false,true,false,false,false,false,"等待确认","等待确认"),
            (true,false,false,false,false,false,false,"待核验","未连接"),
            (true,true,false,false,false,false,false,"已配对","已连接"),
            (true,true,false,true,false,false,false,"未配对","未配对"),
            (true,true,false,false,true,false,false,"需要配对","需要配对"),
            (true,true,false,false,false,true,false,"已配对","检查助手"),
            (true,true,false,false,false,false,true,"已配对","检查失败"),
            (false,false,true,false,false,true,false,"等待确认","检查助手")
        ]
        for (paired,online,waiting,other,repair,checking,failed,pair,helper) in cases {
            let state = paired.map { DirectSession.Status(awakeRevision:nil,paired:$0,online:online,host:"",
                awaitingConfirmation:waiting,usbPairingVerified:nil,pairingHint:nil,headsetToken:nil,headsetAddress:nil) }
            let labels = DirectSession.labels(state,other:other,repair:repair,checkingHelper:checking,failed:failed)
            precondition(labels == (pair,helper))
            print(pair,helper)
        }
        let saved = DirectSession.Status(awakeRevision:nil,paired:true,online:false,host:"",
            awaitingConfirmation:false,usbPairingVerified:true,pairingHint:nil,headsetToken:"A",headsetAddress:nil)
        for (usb, wifi, expected) in [(true,false,"已配对"),(false,false,"待核验"),(false,true,"已配对")] {
            precondition(DirectSession.labels(saved,other:false,repair:false,checkingHelper:false,failed:false,
                                               linkVerified:wifi,usbConnected:usb).pair == expected)
        }
        for (usb,wifi,valid) in [(false,false,true),(false,true,true),(true,true,true),
                                 (true,false,true),(false,false,true),(true,false,true),
                                 (false,true,true),(false,true,false)] {
            var link = Link()
            link.usb = usb
            link.online = wifi
            link.token = valid ? "fixture" : ""
            links.send(link)
            RunLoop.main.run(until: Date().addingTimeInterval(0.15))
            let image = try bitmap(item.button?.image)
            let pixel = image.colorAt(x:image.pixelsWide/2,y:image.pixelsHigh/2)!.usingColorSpace(.deviceRGB)!
            precondition(image.colorAt(x:0,y:0)!.alphaComponent == 0)
            let expected = valid && (usb || wifi)
            precondition(expected ? pixel.greenComponent > pixel.redComponent : pixel.redComponent > pixel.greenComponent)
            print(link.title,expected ? "绿" : "红")
        }
    }

    static func bitmap(_ image:NSImage?) throws -> NSBitmapImageRep {
        guard let data = image?.tiffRepresentation, let rep = NSBitmapImageRep(data:data) else {
            throw CocoaError(.fileReadCorruptFile)
        }
        return rep
    }
}
