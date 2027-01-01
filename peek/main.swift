// cmux-peek: point at a chat in either cmux sidebar and read its whole last message beside it. README.md says how and why.
//
//   cmux-peek --agent      run as an app of its own: asks for the Accessibility permission, and stays when cmux quits
//   cmux-peek              run with the permission of the program that starts it; exits 10 s after cmux, or without the permission
//   cmux-peek --self-test  check the pure rules, print PASS/FAIL
//   cmux-peek --probe      print the rows it sees, then exit
//   CMUX_PEEK_POINTER=<file>          tests: the pointer is where this file says ("x y", top-left origin), so the real one isn't needed
//   CMUX_PEEK_APPEARANCE=dark|light   tests
import ApplicationServices
import Cocoa

let cmuxBundle = "com.cmuxterm.app"
let home = NSHomeDirectory()
let logPath = home + "/Library/Logs/cmux-peek.log"
let env = ProcessInfo.processInfo.environment
let args = CommandLine.arguments
let debug = env["CMUX_PEEK_DEBUG"] == "1"

func log(_ s: String) {
    let line = ISO8601DateFormatter().string(from: Date()) + " " + s + "\n"
    if let n = (try? FileManager.default.attributesOfItem(atPath: logPath))?[.size] as? Int, n > 512_000 {
        try? FileManager.default.removeItem(atPath: logPath + ".1")
        try? FileManager.default.moveItem(atPath: logPath, toPath: logPath + ".1")
    }
    if let h = FileHandle(forWritingAtPath: logPath) { h.seekToEndOfFile(); h.write(Data(line.utf8)); h.closeFile() }
    else { FileManager.default.createFile(atPath: logPath, contents: Data(line.utf8), attributes: [.posixPermissions: 0o600]) }
}

// MARK: - Accessibility

func axGet(_ e: AXUIElement, _ name: String) -> AnyObject? {
    var v: AnyObject?
    return AXUIElementCopyAttributeValue(e, name as CFString, &v) == .success ? v : nil
}
func axKids(_ e: AXUIElement) -> [AXUIElement] { axGet(e, kAXChildrenAttribute) as? [AXUIElement] ?? [] }

/// Role, identifier, text and frame in one call to cmux.
func axRead(_ e: AXUIElement) -> (role: String, id: String, text: String, rect: CGRect)? {
    let names = [kAXRoleAttribute, "AXIdentifier", kAXValueAttribute, kAXPositionAttribute, kAXSizeAttribute] as CFArray
    var got: CFArray?
    guard AXUIElementCopyMultipleAttributeValues(e, names, AXCopyMultipleAttributeOptions(rawValue: 0), &got) == .success, let v = got as? [AnyObject], v.count == 5 else { return nil }
    var p = CGPoint.zero, s = CGSize.zero
    if CFGetTypeID(v[3]) == AXValueGetTypeID() { AXValueGetValue(v[3] as! AXValue, .cgPoint, &p) }
    if CFGetTypeID(v[4]) == AXValueGetTypeID() { AXValueGetValue(v[4] as! AXValue, .cgSize, &s) }
    return (v[0] as? String ?? "", v[1] as? String ?? "", v[2] as? String ?? "", CGRect(origin: p, size: s))
}

struct Sidebar {
    let area: AXUIElement
    let left: Bool
    let rect: CGRect
}

/// The scroll areas of the two sidebars in every cmux window.
func sidebars(_ app: AXUIElement) -> [Sidebar] {
    var out: [Sidebar] = []
    func look(_ e: AXUIElement, _ depth: Int, _ inRight: Bool) {
        guard depth < 5, let r = axRead(e) else { return }
        if r.role == "AXScrollArea" {
            if r.id == "Sidebar" || inRight { out.append(Sidebar(area: e, left: !inRight, rect: r.rect)) }
            return
        }
        guard depth == 0 || r.role == "AXGroup" else { return }
        for k in axKids(e) { look(k, depth + 1, inRight || r.id == "RightSidebar") }
    }
    for w in axGet(app, kAXWindowsAttribute) as? [AXUIElement] ?? [] {
        if (axGet(w, "AXIdentifier") as? String)?.hasPrefix("cmux.main") == true { look(w, 0, false) }
    }
    return out
}

func rows(in bar: Sidebar) -> [Row] {
    var texts: [(text: String, rect: CGRect)] = []
    func look(_ e: AXUIElement, _ depth: Int) {
        guard let r = axRead(e) else { return }
        if r.role == "AXStaticText" { if r.text.hasPrefix(ChatTag.start) || r.text.hasPrefix(ChatTag.end) { texts.append((r.text, r.rect)) } }
        else if r.role == "AXGroup", depth < 3 { for k in axKids(e) { look(k, depth + 1) } }
    }
    for k in axKids(bar.area) { look(k, 0) }
    return Rules.rows(texts, region: bar.rect)
}

// MARK: - peek.py

let python = ["/opt/homebrew/bin/python3", "/usr/bin/python3"].first { FileManager.default.isExecutableFile(atPath: $0) }!
/// peek.py: named by the caller, inside the app, or beside the folder of the program.
let script = env["CMUX_PEEK_HELPER"] ?? Bundle.main.path(forResource: "peek", ofType: "py")
    ?? URL(fileURLWithPath: CommandLine.arguments[0]).resolvingSymlinksInPath().deletingLastPathComponent().deletingLastPathComponent().appendingPathComponent("peek.py").path
/// cmux's command line program: the one inside the app that runs.
var cmuxTool: String {
    let app = NSRunningApplication.runningApplications(withBundleIdentifier: cmuxBundle).first?.bundleURL?.path ?? "/Applications/cmux.app"
    return app + "/Contents/Resources/bin/cmux"
}
let work = DispatchQueue(label: "peek", attributes: .concurrent)

func peek(_ args: [String], limit: Double = 10, then: @escaping ([String: Any]) -> Void) {
    work.async {
        let p = Process(), pipe = Pipe()
        p.executableURL = URL(fileURLWithPath: python)
        p.arguments = [script] + args
        p.standardOutput = pipe
        p.standardError = FileHandle.nullDevice
        var more = env
        more["PATH"] = "/opt/homebrew/bin:/Applications/cmux.app/Contents/Resources/bin:/usr/bin:/bin:/usr/sbin:/sbin:" + home + "/.local/bin"
        more["CMUX_BIN"] = cmuxTool
        p.environment = more
        var out: [String: Any] = ["error": "peek.py didn't start"]
        if (try? p.run()) != nil {
            let stop = DispatchWorkItem { p.terminate() }
            DispatchQueue.global().asyncAfter(deadline: .now() + limit, execute: stop)
            let data = pipe.fileHandleForReading.readDataToEndOfFile()
            p.waitUntilExit()
            stop.cancel()
            out = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] ?? ["error": "no answer (\(args[0]))"]
        }
        DispatchQueue.main.async { then(out) }
    }
}

struct Reply { let stamp: String, at: Double, text: String, you: String }

/// A transcript's last reply, read again only when the file has changed.
final class Replies {
    private var kept: [String: Reply] = [:]
    private var asked: [String: [() -> Void]] = [:]                    // reading now, and who waits for it
    private var paths: [String: (path: String, agent: String)] = [:]   // for a tab whose transcript cmux doesn't name

    func file(_ t: ChatTag) -> (path: String, agent: String)? {
        if let p = t.path, !p.isEmpty, let a = t.agent, FileManager.default.fileExists(atPath: p) { return (p, a) }
        return paths[t.key]
    }
    func have(_ t: ChatTag) -> Reply? { kept[t.key] }

    private func done(_ key: String) { asked.removeValue(forKey: key)?.forEach { $0() } }

    func fetch(_ t: ChatTag, then: @escaping () -> Void = {}) {
        if asked[t.key] != nil { asked[t.key]!.append(then); return }
        guard let f = file(t) else {
            asked[t.key] = [then]
            peek(["find", t.surface]) { out in
                if let p = out["path"] as? String, let a = out["agent"] as? String, t.session == nil || out["session"] as? String == t.session {
                    self.paths[t.key] = (p, a)
                    let waiting = self.asked.removeValue(forKey: t.key) ?? []
                    self.fetch(t) { waiting.forEach { $0() } }
                } else { self.kept[t.key] = Reply(stamp: "", at: 0, text: "", you: ""); self.done(t.key) }
            }
            return
        }
        let a = try? FileManager.default.attributesOfItem(atPath: f.path)
        let stamp = "\(a?[.size] ?? 0) \((a?[.modificationDate] as? Date)?.timeIntervalSince1970 ?? 0)"
        if kept[t.key]?.stamp == stamp { then(); return }
        asked[t.key] = [then]
        peek(["reply", f.path, f.agent]) { out in
            if let e = out["error"] { log("reply: \(e)") }
            if self.kept.count > 60 { self.kept.removeAll() }
            self.kept[t.key] = Reply(stamp: stamp, at: out["at"] as? Double ?? 0, text: String((out["text"] as? String ?? "").prefix(200_000)), you: out["you"] as? String ?? "")
            self.done(t.key)
        }
    }
}

// MARK: - Controller

final class Controller {
    private var cmux: NSRunningApplication?
    private var appAX: AXUIElement?
    private var bars: [Sidebar] = []
    private var barsAt = 0.0
    private var seen: (bar: CGRect, rows: [Row], at: Double)?
    private var hover = Hover()
    private var last = CGPoint(x: -1, y: -1)
    private var counts: [UInt32] = []
    private var goneSince: Double?
    private var checkedAt = 0.0, lookedFor = 0.0
    private let replies = Replies()

    private let panel = PeekPanel(contentRect: .zero, styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: true)
    private let view = PeekView(frame: .zero)
    private var tag: ChatTag?                                   // the chat in the preview
    private var place: (row: CGRect, region: CGRect, left: Bool) = (.zero, .zero, true)
    private var frame = CGRect.zero                             // the preview's, top-left origin
    private var drawn = ""                                      // the message in it
    private var refreshedAt = 0.0, missingSince: Double?
    private var asked: (key: String, at: Double)?
    private var closing = false, closed: (key: String, at: Double)?
    private var shownCount = 0, summaryAt = Date().timeIntervalSince1970
    private let pointerFile = env["CMUX_PEEK_POINTER"]

    private var now: Double { ProcessInfo.processInfo.systemUptime }
    private var primaryHeight: CGFloat { NSScreen.screens.first?.frame.height ?? 0 }

    func start() {
        log("start pid=\(getpid()) trusted=\(AXIsProcessTrusted())")
        panel.isOpaque = false
        panel.backgroundColor = .clear
        panel.hasShadow = true
        panel.level = .floating
        panel.hidesOnDeactivate = false
        panel.isMovable = false
        panel.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle, .stationary]
        panel.animationBehavior = .none
        if let a = env["CMUX_PEEK_APPEARANCE"] { panel.appearance = NSAppearance(named: a == "dark" ? .darkAqua : .aqua) }
        panel.contentView = view
        view.open.said = { [weak self] in self?.openChat() }
        view.close.said = { [weak self] in self?.closePressed() }
        view.newer.said = { [weak self] in self?.draw(force: true) }
        view.opened = { [weak self] url in
            guard ["http", "https", "file", "cmux", "mailto"].contains(url.scheme?.lowercased() ?? "") else { return }
            NSWorkspace.shared.open(url)
            self?.dismiss(blocking: self?.hover.shown)
        }
        Permission.whenGranted(log: log) { [self] in watch() }
    }

    private var timer: Timer?
    private func watch() {
        let t = Timer(timeInterval: 0.08, repeats: true) { [weak self] _ in self?.tick() }
        t.tolerance = 0.02
        RunLoop.main.add(t, forMode: .common)
        timer = t
    }

    // MARK: the pointer

    private func pointer() -> CGPoint {
        if let f = pointerFile {
            let n = ((try? String(contentsOfFile: f, encoding: .utf8)) ?? "").split(whereSeparator: \.isWhitespace).compactMap { Double($0) }
            return n.count == 2 ? CGPoint(x: n[0], y: n[1]) : last
        }
        return CGEvent(source: nil)?.location ?? last
    }

    /// Is the pointer over this cmux window's own sidebar, or over something in front of it?
    private func overCmux(_ p: CGPoint) -> Bool {
        guard let pid = cmux?.processIdentifier else { return false }
        let list = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? []
        for w in list {
            guard let owner = w[kCGWindowOwnerPID as String] as? pid_t, owner != getpid(), let layer = w[kCGWindowLayer as String] as? Int,
                  (layer >= 0 && layer < 20) || owner == pid, (w[kCGWindowAlpha as String] as? Double ?? 1) > 0.05,
                  let b = w[kCGWindowBounds as String] as? NSDictionary, let r = CGRect(dictionaryRepresentation: b), r.contains(p) else { continue }
            return owner == pid && layer == 0 && r.width > 400
        }
        return false
    }

    private func attach() -> Bool {
        if let c = cmux, !c.isTerminated { return true }
        if goneSince != nil, now - lookedFor < 1 { return false }  // cmux is off
        lookedFor = now
        cmux = NSRunningApplication.runningApplications(withBundleIdentifier: cmuxBundle).first
        bars = []; seen = nil
        guard let c = cmux else {
            if goneSince == nil { goneSince = now; hide() }
            if !agentMode, now - goneSince! > 10 { log("cmux gone 10 s; exiting"); exit(0) }
            return false
        }
        goneSince = nil
        appAX = AXUIElementCreateApplication(c.processIdentifier)
        AXUIElementSetMessagingTimeout(appAX!, 0.3)
        if !args.contains("--probe") { log("attached to cmux pid=\(c.processIdentifier)") }
        return true
    }

    private func bar(at p: CGPoint) -> Sidebar? {
        if now - barsAt > 2, let ax = appAX { bars = sidebars(ax); barsAt = now }
        return bars.first { $0.rect.contains(p) }
    }

    /// The rows of one sidebar; `fresh`: not older than this moment.
    private func rowsOf(_ b: Sidebar, fresh: Bool = false) -> [Row] {
        if !fresh, let s = seen, s.bar == b.rect, now - s.at < 0.6 { return s.rows }
        let found = rows(in: b)
        seen = (b.rect, found, now)
        return found
    }

    private func tick() {
        guard attach() else { return }
        if now - checkedAt > 60 {
            checkedAt = now
            if !AXIsProcessTrusted() {
                log("lost the Accessibility permission")
                hide()
                timer?.invalidate()
                Permission.whenGranted(log: log) { [self] in cmux = nil; watch() }
                return
            }
            let t = Date().timeIntervalSince1970
            if t - summaryAt > 3600 { if shownCount > 0 { log("last hour: \(shownCount) previews") }; shownCount = 0; summaryAt = t }
        }
        let p = pointer()
        let inPanel = panel.isVisible && frame.contains(p)
        if pointerFile == nil {
            let c = [CGEventType.keyDown, .leftMouseDown, .rightMouseDown, .scrollWheel].map { CGEventSource.counterForEventType(.combinedSessionState, eventType: $0) }
            defer { counts = c }
            if !counts.isEmpty, c != counts {
                let clicked = c[1] != counts[1] || c[2] != counts[2], typed = c[0] != counts[0]
                if typed || !inPanel {
                    seen = nil  // a scroll moved the rows
                    let under = clicked ? bar(at: p).flatMap { Rules.row(at: p, in: rowsOf($0)) }?.spot : nil
                    if hover.stop(at: p, blocking: under ?? (typed ? hover.shown : nil)) == .hide { hide() }
                    last = p
                    return
                }
            }
            if NSEvent.pressedMouseButtons != 0, !inPanel { return }
        }
        if p == last && !hover.waiting { refresh(inPanel: inPanel); return }
        last = p

        var under: (row: Row, bar: Sidebar)?
        if !inPanel, bars.isEmpty || now - barsAt > 2 || bars.contains(where: { $0.rect.contains(p) }), overCmux(p), let b = bar(at: p) {
            under = Rules.row(at: p, in: rowsOf(b)).map { ($0, b) }
        }
        if let r = under?.row, r.spot != hover.shown { replies.fetch(r.tag) }  // ready by the time the preview comes
        if let c = closed, under == nil, now - c.at < 3 { refresh(inPanel: inPanel); return }  // "Closed", with Reopen, stays a moment
        if debug { log("at \(p) row=\(under?.row.tag.title ?? "-") inPanel=\(inPanel) shown=\(hover.shown ?? "-")") }
        switch hover.step(now: now, at: p, row: under?.row.spot, inPanel: inPanel, panel: panel.isVisible ? frame : nil) {
        case .none: break
        case .hide: hide()
        case .show(let key):
            guard let b = under?.bar, let row = Rules.row(at: p, in: rowsOf(b, fresh: true)), row.spot == key,
                  row.tag.state != "shell" || replies.file(row.tag) != nil else { _ = hover.stop(at: p, blocking: key); hide(); return }
            show(row, in: b)
        }
        refresh(inPanel: inPanel)
    }

    // MARK: the preview

    private func show(_ row: Row, in b: Sidebar) {
        tag = row.tag
        place = (row.band, b.rect, b.left)
        asked = nil; closed = nil; closing = false; missingSince = nil; drawn = "\u{0}"
        refreshedAt = now
        shownCount += 1
        view.newer.isHidden = true
        view.note.stringValue = ""
        if replies.have(row.tag) != nil { draw(force: true) }
        let key = row.tag.key
        replies.fetch(row.tag) { [weak self] in if self?.tag?.key == key { self?.draw(force: self?.drawn == "\u{0}") } }
    }

    private func hide() {
        panel.orderOut(nil)
        tag = nil; asked = nil; closed = nil; missingSince = nil
    }

    private func dismiss(blocking key: String?) {
        _ = hover.stop(at: last, blocking: key)
        hide()
    }

    private func head() {
        guard let t = tag else { return }
        view.title.stringValue = t.title
        view.color(t.color)
        let at = replies.have(t)?.at ?? 0
        view.meta.stringValue = [t.word.prefix(1).uppercased() + t.word.dropFirst(), t.project, at > 0 ? "message from " + Rules.ago(Date().timeIntervalSince1970 - at) : ""]
            .filter { !$0.isEmpty }.joined(separator: " · ")
        view.close.isHidden = t.pinned || closed != nil
        view.open.name(closed == nil ? "Open chat" : "Reopen")
        view.open.isHidden = false
        if !closing, closed == nil {
            view.close.fill = asked == nil ? nil : NSColor(srgbRed: 0.88, green: 0.19, blue: 0.19, alpha: 1)
            if asked == nil { view.close.name("Close chat") }
        }
    }

    /// The message. When you have scrolled down, a new one waits behind a button instead of moving the text.
    private func draw(force: Bool = false) {
        guard let t = tag, let r = replies.have(t) else { return }
        var s = r.text
        let bare = { (x: String) in String(x.lowercased().filter { $0.isLetter || $0.isNumber }) }
        if t.state == "waiting", !t.why.isEmpty, !bare(s).contains(bare(t.why).prefix(30)) { s = "**" + t.why.replacingOccurrences(of: "*", with: "") + "**\n\n" + s }  // an open prompt isn't in the reply
        if s.isEmpty { s = r.you.isEmpty ? "*No message yet.*" : "*No message yet. You asked:*\n\n" + r.you }
        if s != drawn {
            if !force, panel.isVisible, view.scrolled { view.newer.isHidden = false; head(); return }
            drawn = s
            view.newer.isHidden = true
            view.text.textStorage!.setAttributedString(Markdown.render(s))
            head()
            layout()
            view.toTop()
        } else { head() }
        if !panel.isVisible { layout(); panel.orderFrontRegardless(); view.scroll.flashScrollers() }
    }

    private func layout() {
        let row = Rules.toAppKit(place.row, primaryHeight: primaryHeight)
        let screen = NSScreen.screens.first { $0.frame.contains(NSPoint(x: row.midX, y: row.midY)) } ?? NSScreen.main!
        let free = Rules.toAppKit(screen.visibleFrame, primaryHeight: primaryHeight)  // its own inverse
        let fit = Rules.panel(row: place.row, region: place.region, onRight: place.left, size: CGSize(width: PeekView.width, height: 10), screen: free)
        let high = min(view.height(width: fit.width), (free.height * 0.75).rounded())
        var f = Rules.panel(row: place.row, region: place.region, onRight: place.left, size: CGSize(width: fit.width, height: high), screen: free)
        if panel.isVisible, frame.contains(last) { f = CGRect(x: f.minX, y: frame.minY, width: f.width, height: frame.height) }  // nothing moves under the pointer
        frame = f
        panel.setFrame(Rules.toAppKit(f, primaryHeight: primaryHeight), display: true)
        view.layoutSubtreeIfNeeded()
        panel.invalidateShadow()
    }

    /// Once a second while it shows: the row's state now, and a new message.
    private func refresh(inPanel: Bool) {
        guard panel.isVisible, let t = tag else { return }
        if let a = asked, now - a.at > Rules.askFor { asked = nil; head() }
        if let c = closed { if now - c.at > 3, !inPanel, !closing { dismiss(blocking: nil) }; return }
        guard now - refreshedAt >= 1, !closing else { return }
        refreshedAt = now
        if let new = current(t) {
            missingSince = nil
            if new.key != t.key { dismiss(blocking: nil); return }                       // another session took over the tab
            if new.state != t.state || new.ports != t.ports || new.atOnce != t.atOnce { asked = nil }
            if new != t { tag = new; head() }
        } else {
            if missingSince == nil { missingSince = now }
            if now - missingSince! > 4 { dismiss(blocking: nil); return }                // closed elsewhere; a reload takes less
        }
        replies.fetch(tag!) { [weak self] in if self?.tag?.key == t.key { self?.draw() } }
    }

    /// The chat's row as its sidebar has it now. A chat that needs you stands in both sidebars; the same tag is behind both rows.
    private func current(_ t: ChatTag) -> ChatTag? {
        guard let b = bars.first(where: { $0.rect == place.region }) else { barsAt = 0; _ = bar(at: .zero); return nil }
        return rowsOf(b, fresh: true).first { $0.tag.surface == t.surface }?.tag
    }

    // MARK: buttons

    private func openChat() {
        guard let t = tag else { return }
        if let c = closed {
            closing = true
            view.open.name("Reopening…"); view.open.isEnabled = false
            peek(["reopen", c.key], limit: 40) { [weak self] out in
                log("reopen \(c.key): \(out)")
                guard let self else { return }
                self.view.open.isEnabled = true; self.closing = false
                guard self.closed?.key == c.key else { return }
                if let e = out["error"] as? String { self.view.note.stringValue = e; self.head() } else { self.dismiss(blocking: nil) }
            }
            return
        }
        for (m, p) in [("workspace.select", ["workspace_id": t.workspace]), ("surface.focus", ["surface_id": t.surface, "workspace_id": t.workspace])] where !rpc(m, p) {
            view.note.stringValue = "cmux refused. Set Socket Control Mode to Automation in its settings."
            return
        }
        cmux?.activate()
        dismiss(blocking: hover.shown)
    }

    private func rpc(_ method: String, _ params: [String: String]) -> Bool {
        let p = Process()
        p.executableURL = URL(fileURLWithPath: cmuxTool)
        p.arguments = ["rpc", method, String(decoding: (try? JSONEncoder().encode(params)) ?? Data(), as: UTF8.self)]
        p.standardOutput = FileHandle.nullDevice; p.standardError = FileHandle.nullDevice
        guard (try? p.run()) != nil else { return false }
        p.waitUntilExit()
        return p.terminationStatus == 0
    }

    private func ask(_ question: String, _ key: String) {
        asked = (key, now)
        view.close.name(question)
        head()
    }

    private func closePressed() {
        guard !closing, closed == nil, let shown = tag, let t = current(shown), t.key == shown.key else { view.note.stringValue = "Not in the sidebar right now"; return }
        tag = t
        let yes = asked?.key == t.key && Rules.answers(askedAt: asked?.at, now: now)
        if asked != nil, !yes { return }                                                 // the second half of a double-click
        if !yes, let q = Rules.question(t) { ask(q, t.key); return }
        var args = ["close", t.workspace, t.surface]
        if yes { args.append("asked") }
        else if let f = replies.file(t), let r = replies.have(t) { args += [f.path, f.agent, String(r.at)] }
        else { ask("No message read. Close anyway?", t.key); return }
        let reopenKey = replies.file(t).flatMap { f in t.session.map { f.agent + ":" + $0 } }
        asked = nil; closing = true
        view.close.name("Closing…")
        peek(args) { [weak self] out in
            log("close \(t.surface) \(t.state)\(yes ? " after asking" : ""): \(out)")
            guard let self, self.tag?.key == t.key else { return }
            self.closing = false
            if let q = out["ask"] as? String { self.ask(q, t.key) }
            else if out["closed"] as? Bool == true {
                self.closed = (reopenKey ?? "", self.now)
                self.view.note.stringValue = "Closed"
                self.head()
                self.view.open.isHidden = reopenKey == nil
            } else { self.view.note.stringValue = out["error"] as? String ?? "It didn't close"; self.head() }
        }
    }

    func probe() {
        print("trusted:", AXIsProcessTrusted())
        guard attach(), let ax = appAX else { print("cmux not running"); return }
        for b in sidebars(ax) {
            let t0 = now, found = rows(in: b)
            print(b.left ? "left" : "right", b.rect, "rows:", found.count, String(format: "%.0f ms", (now - t0) * 1000))
            for r in found { print(String(format: "  %5.0f-%5.0f", r.band.minY, r.band.maxY), r.tag.word, "|", r.tag.title, "|", r.tag.agent ?? "-", r.tag.path == nil ? "no path" : "") }
        }
    }
}

if args.contains("--self-test") { exit(selfTest()) }
if args.contains("--probe") { Controller().probe(); exit(0) }
Permission.onlyCopy(env["CMUX_PEEK_POINTER"] == nil ? "cmux-peek.lock" : "cmux-peek-test.lock")  // a test copy has its own lock

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let controller = Controller()
controller.start()
app.run()
