// The preview itself: title, state and time, the message, Open chat and Close chat. It never takes the keyboard.
import Cocoa

final class PeekPanel: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

final class PeekText: NSTextView {
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}

final class PeekScroll: NSScrollView {
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
}

/// A plain button that takes the first click and shows the pointer over it, though its window is never the active one.
final class PeekButton: NSButton {
    private var over = false { didSet { paint() } }
    var fill: NSColor? { didSet { paint() } }
    var said: () -> Void = {}

    init(_ title: String) {
        super.init(frame: .zero)
        isBordered = false
        wantsLayer = true
        layer?.cornerRadius = 6
        target = self
        action = #selector(press)
        name(title)
        translatesAutoresizingMaskIntoConstraints = false
        heightAnchor.constraint(equalToConstant: 26).isActive = true
    }
    required init?(coder: NSCoder) { fatalError() }

    func name(_ s: String) {
        title = s
        setAccessibilityLabel(s)
        paint()
    }
    override var intrinsicContentSize: NSSize { NSSize(width: super.intrinsicContentSize.width + 22, height: 26) }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    @objc private func press() { said() }
    override func updateTrackingAreas() {
        trackingAreas.forEach(removeTrackingArea)
        addTrackingArea(NSTrackingArea(rect: bounds, options: [.mouseEnteredAndExited, .activeAlways], owner: self))
        super.updateTrackingAreas()
    }
    override func mouseEntered(with event: NSEvent) { over = true }
    override func mouseExited(with event: NSEvent) { over = false }
    override func viewDidChangeEffectiveAppearance() { super.viewDidChangeEffectiveAppearance(); paint() }
    private func paint() {
        attributedTitle = NSAttributedString(string: title, attributes: [.font: NSFont.systemFont(ofSize: 12.5, weight: .medium),
                                                                         .foregroundColor: !isEnabled ? NSColor.tertiaryLabelColor : fill == nil ? .labelColor : .white])
        effectiveAppearance.performAsCurrentDrawingAppearance {
            layer?.backgroundColor = (fill.map { over ? $0.blended(withFraction: 0.15, of: .black)! : $0 } ?? NSColor.labelColor.withAlphaComponent(over ? 0.14 : 0.07)).cgColor
        }
        invalidateIntrinsicContentSize()
    }
    override var isEnabled: Bool { didSet { paint() } }
}

final class PeekView: NSView, NSTextViewDelegate {
    static let width: CGFloat = 580
    private let ground = NSView()
    let title = NSTextField(wrappingLabelWithString: "")
    private let dot = NSView()
    let meta = NSTextField(labelWithString: "")
    let text = PeekText(usingTextLayoutManager: false)
    let scroll = PeekScroll()
    private let line = NSBox()
    let newer = PeekButton("Show new message")
    let note = NSTextField(labelWithString: "")
    let open = PeekButton("Open chat")
    let close = PeekButton("Close chat")
    var opened: (URL) -> Void = { _ in }

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        layer?.cornerRadius = 12
        layer?.masksToBounds = true
        ground.wantsLayer = true
        ground.layer?.cornerRadius = 12
        ground.layer?.borderWidth = 1

        title.font = .systemFont(ofSize: 15, weight: .bold)
        title.maximumNumberOfLines = 2
        title.lineBreakMode = .byTruncatingTail
        title.cell?.truncatesLastVisibleLine = true
        title.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        dot.wantsLayer = true
        dot.layer?.cornerRadius = 4
        meta.font = .systemFont(ofSize: 12)
        meta.textColor = .secondaryLabelColor
        meta.lineBreakMode = .byTruncatingTail
        meta.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)

        text.isEditable = false
        text.isSelectable = true          // links need it
        text.drawsBackground = false
        text.textContainerInset = NSSize(width: 11, height: 4)
        text.linkTextAttributes = [.foregroundColor: NSColor.linkColor, .cursor: NSCursor.pointingHand]
        text.isVerticallyResizable = true
        text.autoresizingMask = [.width]
        text.textContainer?.widthTracksTextView = true
        text.delegate = self
        scroll.documentView = text
        scroll.drawsBackground = false
        scroll.hasVerticalScroller = true
        scroll.scrollerStyle = .overlay
        scroll.autohidesScrollers = true

        line.boxType = .separator
        note.font = .systemFont(ofSize: 12)
        note.textColor = .secondaryLabelColor
        note.lineBreakMode = .byTruncatingTail
        note.setContentCompressionResistancePriority(.defaultLow, for: .horizontal)
        newer.isHidden = true
        let buttons = NSStackView(views: [open, close])
        buttons.spacing = 8
        for v in [ground, title, dot, meta, scroll, line, newer, note, buttons] { v.translatesAutoresizingMaskIntoConstraints = false; addSubview(v) }
        NSLayoutConstraint.activate([
            ground.leadingAnchor.constraint(equalTo: leadingAnchor), ground.trailingAnchor.constraint(equalTo: trailingAnchor),
            ground.topAnchor.constraint(equalTo: topAnchor), ground.bottomAnchor.constraint(equalTo: bottomAnchor),
            title.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 16), title.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -16),
            title.topAnchor.constraint(equalTo: topAnchor, constant: 12),
            dot.leadingAnchor.constraint(equalTo: title.leadingAnchor), dot.widthAnchor.constraint(equalToConstant: 8), dot.heightAnchor.constraint(equalToConstant: 8),
            dot.centerYAnchor.constraint(equalTo: meta.centerYAnchor),
            meta.leadingAnchor.constraint(equalTo: dot.trailingAnchor, constant: 6), meta.trailingAnchor.constraint(equalTo: title.trailingAnchor),
            meta.topAnchor.constraint(equalTo: title.bottomAnchor, constant: 3),
            scroll.leadingAnchor.constraint(equalTo: leadingAnchor), scroll.trailingAnchor.constraint(equalTo: trailingAnchor),
            scroll.topAnchor.constraint(equalTo: meta.bottomAnchor, constant: 6), scroll.bottomAnchor.constraint(equalTo: line.topAnchor, constant: -4),
            line.leadingAnchor.constraint(equalTo: leadingAnchor), line.trailingAnchor.constraint(equalTo: trailingAnchor),
            line.bottomAnchor.constraint(equalTo: buttons.topAnchor, constant: -8),
            buttons.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -10), buttons.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -10),
            buttons.heightAnchor.constraint(equalToConstant: 26),
            note.leadingAnchor.constraint(equalTo: title.leadingAnchor), note.centerYAnchor.constraint(equalTo: buttons.centerYAnchor),
            note.trailingAnchor.constraint(lessThanOrEqualTo: buttons.leadingAnchor, constant: -10),
            newer.leadingAnchor.constraint(equalTo: leadingAnchor, constant: 10), newer.centerYAnchor.constraint(equalTo: buttons.centerYAnchor),
        ])
        setAccessibilityRole(.group)
        setAccessibilityLabel("Chat preview")
        viewDidChangeEffectiveAppearance()
    }
    required init?(coder: NSCoder) { fatalError() }

    override func viewDidChangeEffectiveAppearance() {
        effectiveAppearance.performAsCurrentDrawingAppearance {
            ground.layer?.backgroundColor = NSColor.windowBackgroundColor.cgColor  // solid: a chat's text shining through is hard to read over
            ground.layer?.borderColor = NSColor.separatorColor.cgColor
        }
    }

    func color(_ hex: String) {
        let v = UInt32(hex.dropFirst(), radix: 16) ?? 0x868E96
        dot.layer?.backgroundColor = NSColor(srgbRed: CGFloat(v >> 16 & 255) / 255, green: CGFloat(v >> 8 & 255) / 255, blue: CGFloat(v & 255) / 255, alpha: 1).cgColor
    }

    /// How high the preview is when nothing has to scroll.
    func height(width: CGFloat) -> CGFloat {
        title.preferredMaxLayoutWidth = width - 32
        let head = 12 + title.intrinsicContentSize.height + 3 + meta.intrinsicContentSize.height + 6
        text.setFrameSize(NSSize(width: width, height: 10))
        text.layoutManager!.ensureLayout(for: text.textContainer!)
        return ceil(head + text.layoutManager!.usedRect(for: text.textContainer!).height + 2 * text.textContainerInset.height + 4 + 1 + 8 + 26 + 10)
    }

    var scrolled: Bool { scroll.contentView.bounds.minY > 2 }
    func toTop() { text.scroll(.zero) }

    func textView(_ view: NSTextView, clickedOnLink link: Any, at index: Int) -> Bool {
        if let url = link as? URL ?? (link as? String).flatMap(URL.init(string:)) { opened(url) }
        return true
    }
}
