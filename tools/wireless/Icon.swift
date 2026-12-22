import AppKit

@main struct Icon {
    @MainActor static func main() throws {
        let folder = URL(fileURLWithPath: CommandLine.arguments[1])
        let source = URL(fileURLWithPath: CommandLine.arguments[2])
        // Desktop shells supply their own mask. Only reuse the two foreground layers.
        let layers = try (1...2).map { index -> NSImage in
            let url = source.appendingPathComponent("icon_3d_layer_\(index).png")
            guard let image = NSImage(contentsOf: url) else { throw CocoaError(.fileReadCorruptFile) }
            return image
        }
        let artwork = NSImage(size: NSSize(width:1024, height:1024), flipped:false) { rect in
            let plate = NSBezierPath(roundedRect:rect, xRadius:224, yRadius:224)
            NSColor(srgbRed:220/255, green:228/255, blue:238/255, alpha:1).setFill()
            plate.fill()
            plate.addClip()
            NSGraphicsContext.current?.imageInterpolation = .high
            let foreground = NSRect(x:-83, y:-51, width:1126, height:1126)
            for layer in layers {
                layer.draw(in:foreground, from:.zero, operation:.sourceOver, fraction:1)
            }
            return true
        }
        if CommandLine.arguments.count == 4 {
            guard NSWorkspace.shared.setIcon(artwork, forFile: CommandLine.arguments[3], options: []) else {
                fatalError("无法设置安装包图标")
            }
            return
        }
        for size in [16,32,128,256,512] {
            for factor in 1...2 {
                let w = size * factor
                guard let bitmap = NSBitmapImageRep(bitmapDataPlanes:nil, pixelsWide:w, pixelsHigh:w,
                    bitsPerSample:8, samplesPerPixel:4, hasAlpha:true, isPlanar:false,
                    colorSpaceName:.deviceRGB, bytesPerRow:0, bitsPerPixel:0),
                    let context = NSGraphicsContext(bitmapImageRep: bitmap) else { fatalError("无法创建图标") }
                NSGraphicsContext.saveGraphicsState()
                NSGraphicsContext.current = context
                context.imageInterpolation = .high
                artwork.draw(in: CGRect(x:0, y:0, width:w, height:w), from:.zero, operation:.copy, fraction:1)
                NSGraphicsContext.restoreGraphicsState()
                let name = "icon_\(size)x\(size)" + (factor==2 ? "@2x.png":".png")
                try bitmap.representation(using:.png, properties:[:])!.write(to:folder.appendingPathComponent(name))
            }
        }
    }
}
