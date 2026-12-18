import AppKit
import SwiftUI

@main struct Icon {
    @MainActor static func main() throws {
        _ = NSApplication.shared
        let folder = URL(fileURLWithPath:CommandLine.arguments[1])
        for size in [16,32,128,256,512] {
            for factor in 1...2 {
                let w = CGFloat(size*factor)
                let view = Image(systemName:"vision.pro.fill").font(.system(size:w*0.405))
                    .foregroundStyle(.white).frame(width:w*0.82,height:w*0.82)
                    .background(LinearGradient(colors:[.cyan,.blue,.indigo],startPoint:.topLeading,endPoint:.bottomTrailing),
                                in:RoundedRectangle(cornerRadius:w*0.19))
                    .frame(width:w,height:w)
                let renderer = ImageRenderer(content:view)
                guard let bitmap = renderer.cgImage else { fatalError("无法创建图标") }
                let data = NSBitmapImageRep(cgImage:bitmap).representation(using:.png,properties:[:])!
                let name = "icon_\(size)x\(size)" + (factor==2 ? "@2x.png":".png")
                try data.write(to:folder.appendingPathComponent(name))
            }
        }
    }
}
