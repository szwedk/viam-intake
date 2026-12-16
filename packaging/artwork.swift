// Native vector artwork for the app icon and Finder's drag-to-install window.
import AppKit

let out = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
let manager = FileManager.default
let iconset = out.appendingPathComponent("Intake.iconset", isDirectory: true)
try manager.createDirectory(at: iconset, withIntermediateDirectories: true)

func color(_ hex: Int) -> NSColor {
    NSColor(srgbRed: CGFloat(hex >> 16) / 255, green: CGFloat((hex >> 8) & 255) / 255,
            blue: CGFloat(hex & 255) / 255, alpha: 1)
}
func canvas(_ file: URL, _ width: Int, _ height: Int, _ scale: CGFloat, draw: () -> Void) throws {
    let bitmap = NSBitmapImageRep(bitmapDataPlanes: nil, pixelsWide: width, pixelsHigh: height,
        bitsPerSample: 8, samplesPerPixel: 4, hasAlpha: true, isPlanar: false,
        colorSpaceName: .deviceRGB, bytesPerRow: 0, bitsPerPixel: 0)!
    NSGraphicsContext.saveGraphicsState()
    let graphics = NSGraphicsContext(bitmapImageRep: bitmap)!
    NSGraphicsContext.current = graphics
    graphics.shouldAntialias = true
    graphics.cgContext.scaleBy(x: scale, y: scale)
    draw()
    graphics.flushGraphics()
    NSGraphicsContext.restoreGraphicsState()
    try bitmap.representation(using: .png, properties: [:])!.write(to: file)
}
func rounded(_ x: CGFloat, _ y: CGFloat, _ w: CGFloat, _ h: CGFloat, _ radius: CGFloat) -> NSBezierPath {
    NSBezierPath(roundedRect: NSRect(x: x, y: y, width: w, height: h), xRadius: radius, yRadius: radius)
}
func line(_ path: NSBezierPath, _ ink: NSColor, _ weight: CGFloat) {
    path.lineWidth = weight
    path.lineCapStyle = .round
    path.lineJoinStyle = .round
    ink.setStroke()
    path.stroke()
}
func icon() {
    let base = rounded(100, 100, 824, 824, 188)
    NSGraphicsContext.saveGraphicsState()
    let shadow = NSShadow()
    shadow.shadowBlurRadius = 26
    shadow.shadowOffset = NSSize(width: 0, height: -14)
    shadow.shadowColor = NSColor.black.withAlphaComponent(0.26)
    shadow.set()
    color(0x113137).setFill()
    base.fill()
    NSGraphicsContext.restoreGraphicsState()
    NSGradient(starting: color(0x20464c), ending: color(0x091d21))!.draw(in: base, angle: -76)
    line(base, .white.withAlphaComponent(0.12), 5)
    let cyan = color(0x0fe0e6)
    for radius in [118, 221] {
        let arc = NSBezierPath()
        arc.appendArc(withCenter: NSPoint(x: 512, y: 548), radius: CGFloat(radius),
                      startAngle: 48, endAngle: 132)
        line(arc, cyan, 48)
    }
    let ear = rounded(199, 360, 626, 132, 52)
    cyan.setFill()
    ear.fill()
    let face = rounded(249, 273, 526, 310, 112)
    NSGradient(starting: color(0xffffff), ending: color(0xc6f4f6))!.draw(in: face, angle: -90)
    color(0x102a30).setFill()
    rounded(303, 330, 418, 196, 75).fill()
    cyan.setFill()
    for x in [399, 565] { rounded(CGFloat(x), 378, 60, 101, 30).fill() }
}
for points in [16, 32, 128, 256, 512] {
    for multiplier in 1...2 {
        let side = points * multiplier
        let suffix = multiplier == 1 ? "" : "@2x"
        let file = iconset.appendingPathComponent("icon_\(points)x\(points)\(suffix).png")
        try canvas(file, side, side, CGFloat(side) / 1024) { icon() }
    }
}
func caption(_ text: String, baseline: CGFloat, size: CGFloat, weight: NSFont.Weight, ink: Int) {
    let string = NSAttributedString(string: text, attributes: [
        .font: NSFont.systemFont(ofSize: size, weight: weight), .foregroundColor: color(ink)
    ])
    string.draw(at: NSPoint(x: (640 - string.size().width) / 2, y: baseline))
}
for scale in 1...2 {
    let filename = scale == 1 ? "install.png" : "install@2x.png"
    try canvas(out.appendingPathComponent(filename), 640 * scale, 356 * scale, CGFloat(scale)) {
        let background = NSRect(x: 0, y: 0, width: 640, height: 356)
        NSGradient(starting: color(0xffffff), ending: color(0xe3f2f4))!.draw(in: background, angle: -90)
        caption("Install RoboStore Intake", baseline: 284, size: 27, weight: .bold, ink: 0x15272a)
        caption("Drag the app to Applications, then open it from there.", baseline: 254,
                size: 15, weight: .regular, ink: 0x405c60)
        let arrow = NSBezierPath()
        arrow.move(to: NSPoint(x: 274, y: 150))
        arrow.line(to: NSPoint(x: 366, y: 150))
        arrow.move(to: NSPoint(x: 348, y: 168))
        arrow.line(to: NSPoint(x: 366, y: 150))
        arrow.line(to: NSPoint(x: 348, y: 132))
        line(arrow, color(0x008796), 5)
    }
}
