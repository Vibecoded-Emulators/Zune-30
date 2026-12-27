// SPDX-License-Identifier: GPL-2.0-only
import AppKit

/// The Zune's screen.  Takes keys, clicks, scrolling and dropped files.
final class ScreenView: NSView {
    static let size = NSSize(width: 240, height: 320)

    var onButton: ((ZuneButton, Bool) -> Void)?
    var onPress: ((ZuneButton) -> Void)?
    var onDrop: (([URL]) -> Void)?

    /// Turned a quarter to the left, as you would hold the Zune for a video.
    /// The arrow keys turn with it.
    var isTurned = false { didSet { needsDisplay = true } }

    private var image: CGImage?
    private var held: [UInt16: ZuneButton] = [:]
    private var scrolled = CGPoint.zero
    private var isDropTarget = false { didSet { needsDisplay = true } }
    private var notice: NoticeHost?

    /// Covers the screen with a message; nil fades it out.
    func show(notice text: String?, isBusy: Bool = false) {
        let old = notice
        notice = nil
        if let text {
            let new = NoticeHost(rootView: NoticeView(text: text, isBusy: isBusy))
            new.sizingOptions = []
            new.frame = bounds
            new.autoresizingMask = [.width, .height]
            addSubview(new)
            notice = new
            old?.removeFromSuperview()
        } else if let old {
            NSAnimationContext.runAnimationGroup { context in
                context.duration = 0.6
                old.animator().alphaValue = 0
            } completionHandler: {
                old.removeFromSuperview()
            }
        }
    }

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        layerContentsRedrawPolicy = .onSetNeedsDisplay
        registerForDraggedTypes([.fileURL])
        setAccessibilityElement(true)
        setAccessibilityRole(.image)
        setAccessibilityLabel("Zune screen")
    }

    required init?(coder: NSCoder) { fatalError() }

    override var isOpaque: Bool { true }
    override var acceptsFirstResponder: Bool { true }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }

    func show(_ picture: CGImage?) {
        image = picture
        needsDisplay = true
    }

    override func draw(_ dirtyRect: NSRect) {
        guard let context = NSGraphicsContext.current?.cgContext else { return }
        context.setFillColor(.black)
        context.fill(bounds)
        if let image {
            // Whole multiples stay sharp; other sizes are smoothed.
            let scale = convertToBacking(bounds).width / CGFloat(isTurned ? image.height : image.width)
            context.interpolationQuality = scale == scale.rounded() ? .none : .high
            context.saveGState()
            if isTurned {
                context.translateBy(x: bounds.width, y: 0)
                context.rotate(by: .pi / 2)
                context.draw(image, in: CGRect(x: 0, y: 0, width: bounds.height, height: bounds.width))
            } else {
                context.draw(image, in: bounds)
            }
            context.restoreGState()
        }
        if isDropTarget {
            label("Drop to add to your Zune", in: context)
        }
    }

    private func label(_ text: String, in context: CGContext) {
        context.setFillColor(CGColor(gray: 0, alpha: 0.78))
        context.fill(bounds)
        let style = NSMutableParagraphStyle()
        style.alignment = .center
        let string = NSAttributedString(string: text, attributes: [
            .font: NSFont.systemFont(ofSize: max(11, min(bounds.width, bounds.height) / 17), weight: .medium),
            .foregroundColor: NSColor.white, .paragraphStyle: style,
        ])
        let box = bounds.insetBy(dx: bounds.width * 0.09, dy: 0)
        let height = string.boundingRect(with: NSSize(width: box.width, height: .infinity),
                                         options: .usesLineFragmentOrigin).height
        string.draw(with: NSRect(x: box.minX, y: bounds.midY - height / 2, width: box.width, height: height),
                    options: .usesLineFragmentOrigin)
    }

    // MARK: Buttons

    /// The Zune's button in this direction on the Mac's screen.
    private func arrow(_ button: ZuneButton) -> ZuneButton {
        guard isTurned else { return button }
        switch button {
        case .up: return .right
        case .down: return .left
        case .left: return .up
        case .right: return .down
        default: return button
        }
    }

    private func button(for event: NSEvent) -> ZuneButton? {
        switch event.keyCode {
        case 126: return arrow(.up)
        case 125: return arrow(.down)
        case 123: return arrow(.left)
        case 124: return arrow(.right)
        case 36, 76: return .select
        case 51, 53: return .back
        case 49, 35: return .play
        default: return nil
        }
    }

    override func keyDown(with event: NSEvent) {
        guard event.modifierFlags.intersection([.command, .control, .option]).isEmpty,
              let button = button(for: event) else { return super.keyDown(with: event) }
        if !event.isARepeat {
            held[event.keyCode] = button
            onButton?(button, true)
        }
    }

    override func keyUp(with event: NSEvent) {
        if let button = held.removeValue(forKey: event.keyCode) { onButton?(button, false) }
    }

    /// Key-up events go elsewhere once the window is not in front.
    func releaseAll() {
        held.values.forEach { onButton?($0, false) }
        held = [:]
    }

    override func resignFirstResponder() -> Bool {
        releaseAll()
        return super.resignFirstResponder()
    }

    override func mouseUp(with event: NSEvent) {
        if bounds.contains(convert(event.locationInWindow, from: nil)) { onPress?(.select) }
    }

    override func scrollWheel(with event: NSEvent) {
        guard event.momentumPhase.isEmpty else { return }
        if event.phase == .began { scrolled = .zero }
        let unit: CGFloat = event.hasPreciseScrollingDeltas ? 1 : 24
        scrolled.x += event.scrollingDeltaX * unit
        scrolled.y += event.scrollingDeltaY * unit
        let step: CGFloat = 24
        while abs(scrolled.y) >= step {
            onPress?(arrow(scrolled.y > 0 ? .up : .down))
            scrolled.y -= scrolled.y > 0 ? step : -step
            scrolled.x = 0
        }
        while abs(scrolled.x) >= step * 2.5 {
            onPress?(arrow(scrolled.x > 0 ? .left : .right))
            scrolled.x -= scrolled.x > 0 ? step * 2.5 : -step * 2.5
            scrolled.y = 0
        }
    }

    // MARK: Dropping files

    private func urls(_ info: NSDraggingInfo) -> [URL] {
        info.draggingPasteboard.readObjects(forClasses: [NSURL.self],
                                            options: [.urlReadingFileURLsOnly: true]) as? [URL] ?? []
    }

    override func draggingEntered(_ sender: NSDraggingInfo) -> NSDragOperation {
        isDropTarget = !urls(sender).isEmpty
        return isDropTarget ? .copy : []
    }

    override func draggingExited(_ sender: NSDraggingInfo?) { isDropTarget = false }
    override func draggingEnded(_ sender: NSDraggingInfo) { isDropTarget = false }

    override func performDragOperation(_ sender: NSDraggingInfo) -> Bool {
        let files = urls(sender)
        onDrop?(files)
        return !files.isEmpty
    }
}
