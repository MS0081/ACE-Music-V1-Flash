// Copyright 2026 Shazron Abdullah and Bunyi contributors
//
// Licensed under the Apache License, Version 2.0 (the "License");
// you may not use this file except in compliance with the License.
// You may obtain a copy of the License at
//
//     http://www.apache.org/licenses/LICENSE-2.0
//
// Unless required by applicable law or agreed to in writing, software
// distributed under the License is distributed on an "AS IS" BASIS,
// WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
// See the License for the specific language governing permissions and
// limitations under the License.

// M1-Music brand adaptation from the family-standard M1-TTS 1024px masters.
// Usage: swift generate_m1_music_icons.swift tts-app.png tts-installer.png music-app.png music-installer.png
// Extract masters using iconutil -c iconset. See spec/M1-FAMILY-BRAND.md.
import AppKit
import CoreGraphics
import ImageIO
import UniformTypeIdentifiers

let size = 1024
struct Raster {
    var bytes: [UInt8]
    init(_ path: String) {
        guard let source = CGImageSourceCreateWithURL(URL(fileURLWithPath:path) as CFURL,nil),
              let image = CGImageSourceCreateImageAtIndex(source,0,nil),
              image.width == size, image.height == size else {fatalError("1024px master required")}
        bytes = [UInt8](repeating:0,count:size*size*4)
        bytes.withUnsafeMutableBytes { buf in
            let context = CGContext(data:buf.baseAddress,width:size,height:size,bitsPerComponent:8,bytesPerRow:size*4,space:CGColorSpace(name:CGColorSpace.sRGB)!,bitmapInfo:CGImageAlphaInfo.premultipliedLast.rawValue)!
            context.draw(image,in:CGRect(x:0,y:0,width:size,height:size))
        }
    }
    func index(_ x:Int,_ y:Int,_ c:Int)->Int {(y*size+x)*4+c}
    func get(_ x:Int,_ y:Int,_ c:Int)->Double {Double(bytes[index(x,y,c)])}
    mutating func set(_ x:Int,_ y:Int,_ c:Int,_ v:Double) {bytes[index(x,y,c)]=UInt8(max(0,min(255,v.rounded())))}
    // Blend the clean upper/lower strips across the old lettering. Feather
    // the boundary, retain original alpha, and do not alter the rest of the art.
    mutating func clearLabel(x0:Int,x1:Int,y0:Int,y1:Int,feather:Int) {
        let src=self
        for y in y0...y1 { for x in x0...x1 {
            let t=Double(y-y0)/Double(y1-y0)
            let edge=min(x-x0,x1-x,y-y0,y1-y)
            let blend=min(1,Double(edge)/Double(feather))
            for c in 0..<3 {
                let clean=src.get(x,y0,c)*(1-t)+src.get(x,y1,c)*t
                set(x,y,c,src.get(x,y,c)*(1-blend)+clean*blend)
            }
        }}
    }
    // Reuse actual original Studio letter pixels, subtracting their local
    // dark backdrop and transferring the emissive stroke and glow.
    mutating func glyph(from src:Raster, cleaned:Raster, sourceX:Int,width:Int,targetX:Int,y0:Int,y1:Int) {
        for y in y0...y1 {for dx in 0..<width {
            let sx=sourceX+dx, tx=targetX+dx
            let blend=min(1,Double(min(dx,width-1-dx,y-y0,y1-y))/7)
            for c in 0..<3 {
                let light=max(0,src.get(sx,y,c)-cleaned.get(sx,y,c))
                set(tx,y,c,get(tx,y,c)+light*blend)
            }
        }}
    }
    mutating func write(_ path:String, overlay:((CGContext)->Void)?=nil) {
        bytes.withUnsafeMutableBytes { buf in
            let context=CGContext(data:buf.baseAddress,width:size,height:size,bitsPerComponent:8,bytesPerRow:size*4,space:CGColorSpace(name:CGColorSpace.sRGB)!,bitmapInfo:CGImageAlphaInfo.premultipliedLast.rawValue)!
            overlay?(context)
            let dest=CGImageDestinationCreateWithURL(URL(fileURLWithPath:path) as CFURL,UTType.png.identifier as CFString,1,nil)!
            CGImageDestinationAddImage(dest,context.makeImage()!,nil)
            precondition(CGImageDestinationFinalize(dest))
        }
    }
}
// Keep the M1 mark, waveform, border, orbit and alpha intact; only the
// designated product-name bands change.
func drawLabel(_ ctx: CGContext, center: CGFloat, bottom: CGFloat, size: CGFloat,
               maxWidth: CGFloat, kern: CGFloat, stretch: Bool = false, candidates: [String]) {
    NSGraphicsContext.saveGraphicsState()
    NSGraphicsContext.current = NSGraphicsContext(cgContext: ctx, flipped: false)
    let font = candidates.compactMap { NSFont(name: $0, size: size) }.first
        ?? NSFont.systemFont(ofSize: size, weight: .medium)
    let attrs: [NSAttributedString.Key: Any] = [
        .font: font, .foregroundColor: NSColor(srgbRed: 0.99, green: 0.92, blue: 1, alpha: 1),
        .kern: kern
    ]
    let text = NSAttributedString(string: "MUSIC", attributes: attrs)
    let dim = text.size()
    let scale = stretch ? maxWidth / dim.width : min(1.0, maxWidth / dim.width)
    ctx.saveGState()
    ctx.translateBy(x: center, y: bottom)
    ctx.scaleBy(x: scale, y: 1)
    let shadow = NSShadow()
    shadow.shadowOffset = .zero
    shadow.shadowBlurRadius = 8
    shadow.shadowColor = NSColor(srgbRed: 0.82, green: 0.13, blue: 0.99, alpha: 0.66)
    shadow.set()
    text.draw(at: NSPoint(x: -dim.width / 2, y: 0))
    ctx.restoreGState()
    NSGraphicsContext.restoreGraphicsState()
    print("MUSIC label:", font.fontName, "width:", dim.width * scale)
}

let a = CommandLine.arguments
precondition(a.count == 5)
var app = Raster(a[1])
app.clearLabel(x0: 249, x1: 778, y0: 605, y1: 683, feather: 10)
app.write(a[3]) { ctx in
    drawLabel(ctx, center: 512, bottom: 337, size: 64, maxWidth: 380, kern: 16, stretch: true,
              candidates: ["Eurostile-BoldExtendedTwo", "BankGothic-Medium", "AvenirNext-DemiBold"])
}
var installer = Raster(a[2])
installer.clearLabel(x0: 480, x1: 700, y0: 671, y1: 773, feather: 10)
installer.write(a[4]) { ctx in
    drawLabel(ctx, center: 617, bottom: 249, size: 72, maxWidth: 296, kern: 5,
              candidates: ["AvenirNext-Regular"])
}
