// cmux-jump: a "Jump to bottom" button over cmux chat panes that are scrolled up.
//
// Classic Claude Code (`"tui": "default"`) and Codex (`alternate_screen = "never"`) write to the terminal's
// own history, which gives cmux a draggable scroll bar but no Jump to bottom button: Claude's pill exists only
// in its fullscreen renderer, and cmux 0.65.2 removed its own (#20180). This helper puts one back.
//
// How it works (all measured on cmux 0.65.2):
//   - Finds terminal panes by accessibility: an AXScrollArea whose child is the "Terminal content area"
//     AXTextArea. Its AXVerticalScrollBar exists only while the pane has history (cmux removes the bar for
//     full-screen programs, so they never get a pill). The bar's value is 1.0 at the bottom, and the area's
//     AXContentSize is the whole history's height, so (1 - value) x (content - visible) is the distance up.
//     (The knob's size is no use: AppKit keeps it at a minimum on long histories.)
//   - Every 150 ms while a cmux window is on screen it reads each pane. A pane more than about a row and a
//     half up gets a pill centred near its bottom edge, unless another window covers that spot.
//   - Click: sets the bar's value to 1.0, which cmux turns into Ghostty's scroll_to_row. Checked again after
//     250 ms and set once more if needed.
//   - The pill never takes mouse events, so the wheel and drags over it reach cmux as usual. A global mouse
//     monitor sees a click inside the pill's rect (cmux gets that click too, which only focuses the pane).
//     (Re-posting wheel events from the pill lost them, and events posted to cmux's pid never reach the terminal.)
//   - "New output ↓" when the pane's history grows while the pill shows.
// It needs the Accessibility permission (shared/Permission.swift). One copy at a time.
//
//   cmux-jump --agent      run as an app of its own: asks for the permission, and stays when cmux quits
//   cmux-jump              run with the permission of the program that starts it; exits 10 s after cmux, or without the permission
//   cmux-jump --self-test  check the pure geometry and visibility rules, print PASS/FAIL
//   cmux-jump --probe      print what it sees for each pane once, then exit
//   kill -USR1 <pid>       press the first visible pill (tests)
//   CMUX_JUMP_APPEARANCE=dark|light  force the pill's appearance (tests)
import Cocoa
import ApplicationServices

let cmuxBundle = "com.cmuxterm.app"
let logPath = NSHomeDirectory() + "/Library/Logs/cmux-jump.log"
let tick: TimeInterval = 0.15
let debug = ProcessInfo.processInfo.environment["CMUX_JUMP_DEBUG"] == "1"

// MARK: - Log (state changes only)

func log(_ s: String) {
    let line = ISO8601DateFormatter().string(from: Date()) + " " + s + "\n"
    if let a = try? FileManager.default.attributesOfItem(atPath: logPath), let n = a[.size] as? Int, n > 512_000 {
        try? FileManager.default.removeItem(atPath: logPath + ".1")
        try? FileManager.default.moveItem(atPath: logPath, toPath: logPath + ".1")
    }
    if let h = FileHandle(forWritingAtPath: logPath) {
        h.seekToEndOfFile(); h.write(line.data(using: .utf8)!); h.closeFile()
    } else {
        FileManager.default.createFile(atPath: logPath, contents: line.data(using: .utf8), attributes: [.posixPermissions: 0o600])
    }
}

// MARK: - Pure rules (covered by --self-test)

enum Rules {
    /// Points of history below the window: the bar's value is 0 at the top and 1 at the bottom.
    static func pointsBelow(value: Double, content: Double, visible: Double) -> Double {
        max(0, (1 - min(max(value, 0), 1)) * max(0, content - visible))
    }

    /// Show the pill once the pane is about a row and a half up (rows are 16 to 20 pt).
    static let upThreshold = 24.0
    static func isUp(pointsBelow: Double) -> Bool { pointsBelow >= upThreshold }

    /// History grew by two rows or more since the pill appeared.
    static func newOutput(contentAtShow: Double, contentNow: Double) -> Bool { contentNow - contentAtShow >= 34 }

    /// The pill's rect (CG coordinates: origin top left, y down), centred near the pane's bottom edge.
    static func pillRect(pane: CGRect, size: CGSize, inset: CGFloat = 18) -> CGRect {
        CGRect(x: (pane.midX - size.width / 2).rounded(), y: (pane.maxY - inset - size.height).rounded(),
               width: size.width, height: size.height)
    }

    /// CG rect (top-left origin) to AppKit (bottom-left origin of the primary screen).
    static func toAppKit(_ r: CGRect, primaryHeight: CGFloat) -> NSRect {
        NSRect(x: r.minX, y: primaryHeight - r.maxY, width: r.width, height: r.height)
    }

    /// True when any window in front of the cmux window overlaps the pill.
    static func covered(_ pill: CGRect, inFront: [CGRect]) -> Bool {
        inFront.contains { $0.intersects(pill.insetBy(dx: -2, dy: -2)) }
    }

    /// Panes too small to hold a useful pill get none.
    static func roomy(_ pane: CGRect, pill: CGSize) -> Bool {
        pane.width >= pill.width + 40 && pane.height >= 140
    }
}

func selfTest() -> Int32 {
    var fails = 0
    func check(_ name: String, _ ok: Bool) { print(ok ? "PASS" : "FAIL", name); if !ok { fails += 1 } }
    // Numbers from a test pane: 68037 pt of history, 598 pt visible, 17 pt rows.
    check("at the bottom", !Rules.isUp(pointsBelow: Rules.pointsBelow(value: 1.0, content: 68037, visible: 598)))
    check("one row up is not up", !Rules.isUp(pointsBelow: 17))
    check("one notch up (7 rows) is up", Rules.isUp(pointsBelow: Rules.pointsBelow(value: 1 - 119.0 / 67439, content: 68037, visible: 598)))
    check("10 notches at 3 rows = 30 rows", abs(Rules.pointsBelow(value: 0.992438, content: 68037, visible: 598) / 17 - 30) < 0.05)
    check("no history below a full pane", Rules.pointsBelow(value: 0.3, content: 500, visible: 598) == 0)
    check("new output after two rows", Rules.newOutput(contentAtShow: 68037, contentNow: 68071)
          && !Rules.newOutput(contentAtShow: 68037, contentNow: 68054))
    let pane = CGRect(x: 240, y: 86, width: 1384, height: 994)
    let p = Rules.pillRect(pane: pane, size: CGSize(width: 150, height: 30))
    check("pill centred", abs(p.midX - pane.midX) <= 1)
    check("pill near bottom", p.maxY == pane.maxY - 18)
    let k = Rules.toAppKit(CGRect(x: 10, y: 20, width: 100, height: 30), primaryHeight: 1080)
    check("to AppKit", k == NSRect(x: 10, y: 1030, width: 100, height: 30))
    check("covered", Rules.covered(p, inFront: [CGRect(x: 900, y: 1000, width: 200, height: 200)]))
    check("not covered", !Rules.covered(p, inFront: [CGRect(x: 0, y: 0, width: 200, height: 200)]))
    check("roomy", Rules.roomy(pane, pill: CGSize(width: 150, height: 30))
          && !Rules.roomy(CGRect(x: 0, y: 0, width: 150, height: 600), pill: CGSize(width: 150, height: 30)))
    print(fails == 0 ? "ALL PASS" : "\(fails) FAILED")
    return fails == 0 ? 0 : 1
}

// MARK: - Accessibility

@_silgen_name("_AXUIElementGetWindow")
func _AXUIElementGetWindow(_ element: AXUIElement, _ id: UnsafeMutablePointer<CGWindowID>) -> AXError

func axGet(_ e: AXUIElement, _ name: String) -> AnyObject? {
    var v: AnyObject?
    return AXUIElementCopyAttributeValue(e, name as CFString, &v) == .success ? v : nil
}

func axElement(_ v: AnyObject?) -> AXUIElement? {
    guard let v, CFGetTypeID(v) == AXUIElementGetTypeID() else { return nil }
    return (v as! AXUIElement)
}

func axSize(_ v: AnyObject?) -> CGSize? {
    guard let v, CFGetTypeID(v) == AXValueGetTypeID() else { return nil }
    var s = CGSize.zero
    return AXValueGetValue(v as! AXValue, .cgSize, &s) ? s : nil
}

func axFrame(_ e: AXUIElement) -> CGRect? {
    guard let pv = axGet(e, kAXPositionAttribute), CFGetTypeID(pv) == AXValueGetTypeID(),
          let s = axSize(axGet(e, kAXSizeAttribute)) else { return nil }
    var p = CGPoint.zero
    guard AXValueGetValue(pv as! AXValue, .cgPoint, &p) else { return nil }
    return CGRect(origin: p, size: s)
}

func axChildCount(_ e: AXUIElement) -> Int {
    var n: CFIndex = 0
    return AXUIElementGetAttributeValueCount(e, kAXChildrenAttribute as CFString, &n) == .success ? n : 0
}

func axChildren(_ e: AXUIElement) -> [AXUIElement] { (axGet(e, kAXChildrenAttribute) as? [AXUIElement]) ?? [] }

struct Pane {
    let area: AXUIElement     // the AXScrollArea
    let text: AXUIElement     // its "Terminal content area"
    let window: CGWindowID    // the cmux window it is in
}

/// Terminal panes in one cmux AX window. Skips the sidebars (scroll areas holding hundreds of rows) and web views.
func findPanes(in window: AXUIElement, windowID: CGWindowID) -> [Pane] {
    var out: [Pane] = []
    var visited = 0
    func walk(_ e: AXUIElement, _ depth: Int) {
        visited += 1
        if depth > 14 || visited > 400 { return }
        let role = axGet(e, kAXRoleAttribute) as? String ?? ""
        switch role {
        case "AXWebArea", "AXStaticText", "AXButton", "AXImage", "AXTextField", "AXMenuBar", "AXToolbar":
            return
        case "AXScrollArea":
            guard axChildCount(e) <= 3 else { return }
            if let t = axChildren(e).first(where: { (axGet($0, kAXRoleAttribute) as? String) == "AXTextArea" }) {
                out.append(Pane(area: e, text: t, window: windowID))
            }
            return
        default:
            for c in axChildren(e) { walk(c, depth + 1) }
        }
    }
    walk(window, 0)
    return out
}

struct PaneReading {
    let frame: CGRect
    let value: Double
    let content: Double
    var below: Double { Rules.pointsBelow(value: value, content: content, visible: Double(frame.height)) }
}

/// One pane's state now, or nil when it has no history bar (full-screen program) or the element is gone.
func read(_ pane: Pane) -> PaneReading? {
    guard let frame = axFrame(pane.area), frame.width > 0, frame.height > 0,
          let content = axSize(axGet(pane.area, "AXContentSize"))?.height,
          let bar = axElement(axGet(pane.area, kAXVerticalScrollBarAttribute)),
          let value = (axGet(bar, kAXValueAttribute) as? NSNumber)?.doubleValue else { return nil }
    return PaneReading(frame: frame, value: value, content: Double(content))
}

func scrollToBottom(_ pane: Pane) -> AXError {
    guard let bar = axElement(axGet(pane.area, kAXVerticalScrollBarAttribute)) else { return .noValue }
    return AXUIElementSetAttributeValue(bar, kAXValueAttribute as CFString, NSNumber(value: 1.0))
}

// MARK: - Pill

final class PillPanel: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

final class PillView: NSView {
    private let effect = NSVisualEffectView()
    private let tint = NSView()
    private let label = NSTextField(labelWithString: "Jump to bottom")
    private let arrow = NSImageView()
    var hovering = false { didSet { if hovering != oldValue { updateTint() } } }
    var pressed = false { didSet { if pressed != oldValue { updateTint() } } }
    static let size = CGSize(width: 148, height: 30)
    var newOutput = false {
        didSet {
            guard newOutput != oldValue else { return }
            label.stringValue = newOutput ? "New output" : "Jump to bottom"
            setAccessibilityLabel(label.stringValue)
        }
    }

    override init(frame: NSRect) {
        super.init(frame: frame)
        wantsLayer = true
        effect.material = .popover
        effect.blendingMode = .behindWindow
        effect.state = .active
        effect.wantsLayer = true
        effect.layer?.cornerRadius = Self.size.height / 2
        effect.layer?.masksToBounds = true
        effect.layer?.borderWidth = 1
        effect.frame = bounds
        effect.autoresizingMask = [.width, .height]
        addSubview(effect)
        tint.wantsLayer = true
        tint.frame = bounds
        tint.autoresizingMask = [.width, .height]
        tint.layer?.cornerRadius = Self.size.height / 2
        addSubview(tint)
        label.font = .systemFont(ofSize: 12.5, weight: .medium)
        label.textColor = .labelColor
        arrow.image = NSImage(systemSymbolName: "arrow.down", accessibilityDescription: nil)?
            .withSymbolConfiguration(.init(pointSize: 11, weight: .semibold))
        arrow.contentTintColor = .labelColor
        let stack = NSStackView(views: [label, arrow])
        stack.orientation = .horizontal
        stack.spacing = 6
        stack.translatesAutoresizingMaskIntoConstraints = false
        addSubview(stack)
        NSLayoutConstraint.activate([stack.centerXAnchor.constraint(equalTo: centerXAnchor),
                                     stack.centerYAnchor.constraint(equalTo: centerYAnchor)])
        setAccessibilityRole(.button)
        setAccessibilityLabel("Jump to bottom")
        updateTint()
    }
    required init?(coder: NSCoder) { fatalError() }

    override func viewDidChangeEffectiveAppearance() { updateTint() }

    private func updateTint() {
        effectiveAppearance.performAsCurrentDrawingAppearance {
            effect.layer?.borderColor = NSColor.separatorColor.cgColor
            let a: CGFloat = pressed ? 0.16 : (hovering ? 0.08 : 0)
            tint.layer?.backgroundColor = NSColor.labelColor.withAlphaComponent(a).cgColor
        }
    }

}

// MARK: - Controller

struct Pill {
    let panel: PillPanel
    let view: PillView
    let pane: Pane
    let contentAtShow: Double
}

final class Controller {
    private var cmux: NSRunningApplication?
    private var appAX: AXUIElement?
    private var panes: [Pane] = []
    private var lastWalk = Date.distantPast
    private var dirty = true
    private var pills: [CFHashCode: Pill] = [:]
    private var goneSince: Date?
    private var suppressUntil: [CFHashCode: Date] = [:]
    private var observer: AXObserver?
    private var shownCount = 0
    private var jumpCount = 0
    private var lastSummary = Date()
    private var lastTrustCheck = Date()
    private let forcedAppearance: NSAppearance? = {
        switch ProcessInfo.processInfo.environment["CMUX_JUMP_APPEARANCE"] {
        case "dark": return NSAppearance(named: .darkAqua)
        case "light": return NSAppearance(named: .aqua)
        default: return nil
        }
    }()

    func start() {
        log("start pid=\(getpid()) trusted=\(AXIsProcessTrusted())")
        Permission.whenGranted(log: log) { [self] in watch() }
    }

    private var timer: Timer?
    private var mouse: Any?
    private func watch() {
        timer = Timer.scheduledTimer(withTimeInterval: tick, repeats: true) { [weak self] _ in self?.step() }
        if let mouse { NSEvent.removeMonitor(mouse) }  // one made without the permission gets no events
        watchMouse()
        if activation != nil { return }
        activation = NSWorkspace.shared.notificationCenter.addObserver(forName: NSWorkspace.didActivateApplicationNotification,
                                                                       object: nil, queue: .main) { [weak self] _ in self?.step() }
    }
    private var activation: Any?
    private var lookedFor = Date.distantPast

    private func attach(_ app: NSRunningApplication) {
        cmux = app
        let ax = AXUIElementCreateApplication(app.processIdentifier)
        AXUIElementSetMessagingTimeout(ax, 0.3)
        appAX = ax
        panes = []
        dirty = true
        observer = nil
        var obs: AXObserver?
        let cb: AXObserverCallback = { _, _, _, refcon in
            guard let refcon else { return }
            Unmanaged<Controller>.fromOpaque(refcon).takeUnretainedValue().dirty = true
        }
        if AXObserverCreate(app.processIdentifier, cb, &obs) == .success, let obs {
            let me = Unmanaged.passUnretained(self).toOpaque()
            for n in [kAXFocusedUIElementChangedNotification, kAXMainWindowChangedNotification,
                      kAXWindowCreatedNotification, kAXWindowMovedNotification, kAXWindowResizedNotification,
                      kAXUIElementDestroyedNotification] {
                AXObserverAddNotification(obs, ax, n as CFString, me)
            }
            CFRunLoopAddSource(CFRunLoopGetMain(), AXObserverGetRunLoopSource(obs), .defaultMode)
            observer = obs
        }
        log("attached to cmux pid=\(app.processIdentifier)")
    }

    private func walk() {
        guard let ax = appAX else { return }
        var found: [Pane] = []
        for w in (axGet(ax, kAXWindowsAttribute) as? [AXUIElement]) ?? [] {
            var wid: CGWindowID = 0
            guard _AXUIElementGetWindow(w, &wid) == .success, wid != 0,
                  let f = axFrame(w), f.width > 400, f.height > 300 else { continue }
            found += findPanes(in: w, windowID: wid)
        }
        panes = found
        lastWalk = Date()
        dirty = false
    }

    private func step() {
        if cmux == nil || cmux!.isTerminated {
            cmux = nil
            if goneSince != nil, Date().timeIntervalSince(lookedFor) < 1 { return }  // cmux is off
            lookedFor = Date()
            if let app = NSRunningApplication.runningApplications(withBundleIdentifier: cmuxBundle).first {
                attach(app)
            } else {
                hideAll()
                if goneSince == nil { goneSince = Date() }
                if !agentMode, Date().timeIntervalSince(goneSince!) > 10 { log("cmux gone 10 s; exiting"); exit(0) }
                return
            }
        }
        goneSince = nil
        if Date().timeIntervalSince(lastTrustCheck) > 60 {
            lastTrustCheck = Date()
            if !AXIsProcessTrusted() {
                log("lost the Accessibility permission")
                hideAll()
                timer?.invalidate()
                Permission.whenGranted(log: log) { [self] in cmux = nil; watch() }
                return
            }
        }
        guard let cmux else { return }
        let pid = cmux.processIdentifier

        // On-screen windows, front to back.
        let list = (CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID)
                    as? [[String: Any]]) ?? []
        var order: [CGWindowID: Int] = [:]
        var frames: [(id: CGWindowID, pid: pid_t, layer: Int, rect: CGRect)] = []
        for (i, w) in list.enumerated() {
            guard let id = w[kCGWindowNumber as String] as? CGWindowID,
                  let owner = w[kCGWindowOwnerPID as String] as? pid_t,
                  let layer = w[kCGWindowLayer as String] as? Int,
                  let b = w[kCGWindowBounds as String] as? NSDictionary,
                  let r = CGRect(dictionaryRepresentation: b) else { continue }
            let alpha = (w[kCGWindowAlpha as String] as? Double) ?? 1
            order[id] = i
            if alpha > 0.05 { frames.append((id, owner, layer, r)) }
        }
        if !frames.contains(where: { $0.pid == pid && $0.layer == 0 && $0.rect.width > 400 }) { hideAll(); return }

        if dirty || Date().timeIntervalSince(lastWalk) > 3 || (panes.isEmpty && Date().timeIntervalSince(lastWalk) > 1) {
            walk()
        }

        let me = getpid()
        let primaryHeight = NSScreen.screens.first?.frame.height ?? 1080
        var wanted: Set<CFHashCode> = []
        for pane in panes {
            let key = CFHash(pane.area)
            guard let r = read(pane) else { continue }
            // The element must still be the pane on screen at that spot (tab switches swap surfaces).
            var hit: AXUIElement?
            if let ax = appAX,
               AXUIElementCopyElementAtPosition(ax, Float(r.frame.midX), Float(r.frame.midY), &hit) == .success,
               let hit, !CFEqual(hit, pane.text), !CFEqual(hit, pane.area) {
                dirty = true
                if debug { log("hit test at pane centre found another element") }
                continue
            }
            guard Rules.isUp(pointsBelow: r.below), Rules.roomy(r.frame, pill: PillView.size) else { continue }
            if let until = suppressUntil[key], until > Date() { continue }
            let pill = Rules.pillRect(pane: r.frame, size: PillView.size)
            // Anything in front of the cmux window over the pill (another app, a cmux popover or menu) hides it.
            guard let myIndex = order[pane.window] else { continue }
            let inFront = frames.filter { f in
                guard let i = order[f.id], i < myIndex, f.pid != me else { return false }
                return (f.layer >= 0 && f.layer < 20) || f.pid == pid
            }.map(\.rect)
            if Rules.covered(pill, inFront: inFront) {
                if debug { log("covered: pill \(pill) by \(inFront.filter { $0.intersects(pill.insetBy(dx: -2, dy: -2)) })") }
                continue
            }
            wanted.insert(key)
            show(key: key, pane: pane, reading: r, at: Rules.toAppKit(pill, primaryHeight: primaryHeight))
        }
        for (key, p) in pills where !wanted.contains(key) { p.panel.orderOut(nil); pills[key] = nil }

        if Date().timeIntervalSince(lastSummary) > 3600 {
            if shownCount > 0 || jumpCount > 0 { log("last hour: pill shown \(shownCount) times, pressed \(jumpCount)") }
            shownCount = 0; jumpCount = 0; lastSummary = Date()
        }
    }

    private func show(key: CFHashCode, pane: Pane, reading: PaneReading, at frame: NSRect) {
        if let p = pills[key] {
            if p.panel.frame != frame { p.panel.setFrame(frame, display: true) }
            p.view.newOutput = Rules.newOutput(contentAtShow: p.contentAtShow, contentNow: reading.content)
            if !p.panel.isVisible { p.panel.orderFrontRegardless() }
            return
        }
        let panel = PillPanel(contentRect: frame, styleMask: [.borderless, .nonactivatingPanel],
                              backing: .buffered, defer: false)
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = true
        panel.level = .floating
        panel.hidesOnDeactivate = false
        panel.isMovable = false
        panel.becomesKeyOnlyIfNeeded = true
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle, .stationary]
        panel.appearance = forcedAppearance
        panel.ignoresMouseEvents = true
        let view = PillView(frame: NSRect(origin: .zero, size: frame.size))
        panel.contentView = view
        panel.orderFrontRegardless()
        pills[key] = Pill(panel: panel, view: view, pane: pane, contentAtShow: reading.content)
        shownCount += 1
    }

    private func hideAll() {
        for (_, p) in pills { p.panel.orderOut(nil) }
        pills.removeAll()
    }

    /// Clicks and hover come from a global monitor, because the pill lets every mouse event through to cmux.
    /// The pill under the last mouse-down. Kept by value: the click itself focuses cmux, which can make the next
    /// step drop and rebuild the pill before the mouse comes up.
    private var pressed: (key: CFHashCode, pane: Pane, frame: NSRect)?
    func watchMouse() {
        mouse = NSEvent.addGlobalMonitorForEvents(matching: [.mouseMoved, .leftMouseDown, .leftMouseUp, .leftMouseDragged]) { [weak self] e in
            guard let self else { return }
            let p = e.window == nil ? e.locationInWindow : NSEvent.mouseLocation   // screen point of the event itself
            let hit = self.pills.first { $0.value.panel.isVisible && $0.value.panel.frame.contains(p) }?.key
            if debug && e.type != .mouseMoved {
                log("mouse \(e.type.rawValue) at \(p) hit=\(hit != nil) pills=\(self.pills.values.map { $0.panel.frame })")
            }
            for (k, pill) in self.pills { pill.view.hovering = (k == hit) }
            switch e.type {
            case .leftMouseDown:
                self.pressed = hit.flatMap { k in self.pills[k].map { (k, $0.pane, $0.panel.frame) } }
                if let hit { self.pills[hit]?.view.pressed = true }
            case .leftMouseUp:
                for (_, pill) in self.pills { pill.view.pressed = false }
                if let d = self.pressed, d.frame.insetBy(dx: -4, dy: -4).contains(p) { self.jump(key: d.key, pane: d.pane) }
                self.pressed = nil
            default: break
            }
        }
    }

    private func jump(key: CFHashCode, pane: Pane) {
        if let p = pills[key] { p.panel.orderOut(nil); pills[key] = nil }
        suppressUntil[key] = Date().addingTimeInterval(0.4)
        jumpCount += 1
        let first = scrollToBottom(pane)
        DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) {
            if let r = read(pane), Rules.isUp(pointsBelow: r.below) {
                let again = scrollToBottom(pane)
                log("jump: still \(Int(r.below)) pt up after set (\(first.rawValue)); set again (\(again.rawValue))")
            } else if first != .success {
                log("jump: set failed (\(first.rawValue)) but the pane is at the bottom")
            }
        }
    }

    /// SIGUSR1 (tests): press the first visible pill as a click would.
    func pressFirstPill() {
        guard let (key, pill) = pills.first else { log("usr1: no pill to press"); return }
        log("usr1: pressing a pill")
        jump(key: key, pane: pill.pane)
    }

    /// --probe: print each pane's reading once.
    func probe() {
        print("trusted:", AXIsProcessTrusted())
        guard let app = NSRunningApplication.runningApplications(withBundleIdentifier: cmuxBundle).first else {
            print("cmux not running"); return
        }
        attach(app)
        walk()
        for p in panes {
            var settable: DarwinBoolean = false
            if let bar = axElement(axGet(p.area, kAXVerticalScrollBarAttribute)) {
                AXUIElementIsAttributeSettable(bar, kAXValueAttribute as CFString, &settable)
            }
            if let r = read(p) {
                print(String(format: "pane window=%u frame=%.0f,%.0f %.0fx%.0f value=%.6f content=%.0f below=%.0fpt up=%d settable=%d",
                             p.window, r.frame.minX, r.frame.minY, r.frame.width, r.frame.height, r.value, r.content,
                             r.below, Rules.isUp(pointsBelow: r.below) ? 1 : 0, settable.boolValue ? 1 : 0))
            } else {
                let f = axFrame(p.area) ?? .zero
                print(String(format: "pane window=%u frame=%.0f,%.0f %.0fx%.0f no history bar", p.window, f.minX, f.minY, f.width, f.height))
            }
        }
        print("panes:", panes.count)
    }
}

// MARK: - Main

let args = CommandLine.arguments
if args.contains("--self-test") { exit(selfTest()) }
if args.contains("--probe") { Controller().probe(); exit(0) }

Permission.onlyCopy("cmux-jump.lock")

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let controller = Controller()
controller.start()
signal(SIGUSR1, SIG_IGN)
let usr1 = DispatchSource.makeSignalSource(signal: SIGUSR1, queue: .main)
usr1.setEventHandler { controller.pressFirstPill() }
usr1.resume()
app.run()
