// SPDX-License-Identifier: GPL-2.0-only
// Draws the app icon: an original drawing of a brown pocket player.
// usage: make-icon <out.iconset>
import AppKit

let out = CommandLine.arguments[1]
try! FileManager.default.createDirectory(atPath: out, withIntermediateDirectories: true)

func color(_ hex: Int, _ alpha: CGFloat = 1) -> CGColor {
    CGColor(red: CGFloat(hex >> 16 & 255) / 255, green: CGFloat(hex >> 8 & 255) / 255,
            blue: CGFloat(hex & 255) / 255, alpha: alpha)
}

func draw(_ c: CGContext, _ size: CGFloat) {
    c.scaleBy(x: size / 1024, y: size / 1024)
    func shape(_ r: CGRect, _ radius: CGFloat) -> CGPath {
        CGPath(roundedRect: r, cornerWidth: radius, cornerHeight: radius, transform: nil)
    }
    func fill(_ path: CGPath, _ colors: [CGColor], from: CGPoint, to: CGPoint) {
        c.saveGState()
        c.addPath(path)
        c.clip()
        c.drawLinearGradient(CGGradient(colorsSpace: nil, colors: colors as CFArray, locations: nil)!,
                             start: from, end: to, options: [.drawsBeforeStartLocation, .drawsAfterEndLocation])
        c.restoreGState()
    }
    let tile = CGRect(x: 100, y: 100, width: 824, height: 824)
    c.saveGState()
    c.setShadow(offset: CGSize(width: 0, height: -12), blur: 28, color: color(0, 0.35))
    c.addPath(shape(tile, 186))
    c.setFillColor(color(0xE8743B))
    c.fillPath()
    c.restoreGState()
    fill(shape(tile, 186), [color(0xF6A04D), color(0xD9486A), color(0x8C3A8F)],
         from: CGPoint(x: 200, y: 924), to: CGPoint(x: 824, y: 100))

    let body = CGRect(x: 312, y: 176, width: 400, height: 672)
    c.saveGState()
    c.setShadow(offset: CGSize(width: 0, height: -22), blur: 48, color: color(0, 0.5))
    c.addPath(shape(body, 44))
    c.setFillColor(color(0x4A372B))
    c.fillPath()
    c.restoreGState()
    fill(shape(body, 44), [color(0x6B5141), color(0x3B2B21)],
         from: CGPoint(x: 512, y: 848), to: CGPoint(x: 512, y: 176))
    c.addPath(shape(body.insetBy(dx: 3, dy: 3), 41))
    c.setStrokeColor(color(0xFFFFFF, 0.16))
    c.setLineWidth(6)
    c.strokePath()

    let screen = CGRect(x: 350, y: 444, width: 324, height: 366)
    fill(shape(screen, 14), [color(0x1A1511), color(0x070504)],
         from: CGPoint(x: 350, y: 810), to: CGPoint(x: 674, y: 444))
    // A list, the first line picked
    for (i, width) in [210.0, 150, 180, 120].enumerated() {
        c.addPath(shape(CGRect(x: 380, y: 740 - Double(i) * 62, width: width, height: 26), 13))
        c.setFillColor(i == 0 ? color(0xFFFFFF) : color(0xFFFFFF, 0.34))
        c.fillPath()
    }
    // The pad
    let pad = CGRect(x: 420, y: 218, width: 184, height: 184)
    fill(CGPath(ellipseIn: pad, transform: nil), [color(0x8A6C59), color(0x553F32)],
         from: CGPoint(x: 512, y: 402), to: CGPoint(x: 512, y: 218))
    fill(CGPath(ellipseIn: pad.insetBy(dx: 50, dy: 50), transform: nil), [color(0x5B4436), color(0x7A5E4D)],
         from: CGPoint(x: 512, y: 352), to: CGPoint(x: 512, y: 268))
}

for (points, scale) in [16, 32, 128, 256, 512].flatMap({ p in [(p, 1), (p, 2)] }) {
    let pixels = points * scale
    let rep = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: pixels, pixelsHigh: pixels, bitsPerSample: 8,
                               samplesPerPixel: 4, hasAlpha: true, isPlanar: false, colorSpaceName: .deviceRGB,
                               bytesPerRow: 0, bitsPerPixel: 0)!
    draw(NSGraphicsContext(bitmapImageRep: rep)!.cgContext, CGFloat(pixels))
    let name = "icon_\(points)x\(points)\(scale == 2 ? "@2x" : "").png"
    try! rep.representation(using: .png, properties: [:])!.write(to: URL(fileURLWithPath: out + "/" + name))
}
