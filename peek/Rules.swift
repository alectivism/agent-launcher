// The pure parts of cmux-peek: no windows, no accessibility, no clock of their own. Checked by `cmux-peek --self-test`.
import Cocoa

/// What lib.js writes behind each chat row (chatTag): one text at its top edge, and "/chat:<surface>" at its bottom edge.
struct ChatTag: Decodable, Equatable {
    let surface: String      // without it (a remote tab that isn't ready) there is no preview: closing would hit the open chat
    let workspace: String
    let session: String?     // the agent's session, its kind and its transcript
    let agent: String?
    let path: String?
    let title: String
    let project: String
    let state: String        // waiting, unread, unchecked, working, background, onOthers, done, idle, shell
    let word: String         // the same in the sidebar's words
    let color: String
    let since: Double
    let why: String
    let ports: [Int]
    let pinned: Bool
    let atOnce: Bool         // safe to close and no server in it: one click is enough

    static let start = "chat:", end = "/chat:"
    /// The preview, the question and the close all belong to one session in one tab.
    var key: String { surface + "|" + (session ?? "") }
    static func parse(_ text: String) -> ChatTag? {
        guard text.hasPrefix(start), let t = try? JSONDecoder().decode(ChatTag.self, from: Data(text.dropFirst(start.count).utf8)),
              UUID(uuidString: t.surface) != nil, UUID(uuidString: t.workspace) != nil else { return nil }
        return t
    }
}

struct Row: Equatable {
    let tag: ChatTag
    let band: CGRect
    /// The same chat can stand in both sidebars; the preview belongs beside the one under the pointer.
    var spot: String { "\(Int(band.minX))|" + tag.key }
}

enum Rules {
    /// The rows of one sidebar, from its texts in any order.
    static func rows(_ texts: [(text: String, rect: CGRect)], region: CGRect) -> [Row] {
        var ends: [String: [CGFloat]] = [:]
        for t in texts where t.text.hasPrefix(ChatTag.end) { ends[String(t.text.dropFirst(ChatTag.end.count)), default: []].append(t.rect.maxY) }
        return texts.compactMap { t in
            guard let tag = ChatTag.parse(t.text), let bottom = ends[tag.surface]?.filter({ $0 > t.rect.minY }).min() else { return nil }
            return Row(tag: tag, band: CGRect(x: region.minX, y: t.rect.minY, width: region.width, height: bottom - t.rect.minY))
        }
    }

    static func row(at p: CGPoint, in rows: [Row]) -> Row? { rows.first { $0.band.contains(p) } }

    /// Is the pointer on its way from the row to the preview? Inside the triangle between the spot where it left the row and the
    /// preview's near edge, the rows it crosses don't count.
    static func headingFor(panel: CGRect, from a: CGPoint, now p: CGPoint) -> Bool {
        let right = panel.midX > a.x
        let edge = right ? panel.minX : panel.maxX
        let full = edge - a.x, gone = p.x - a.x
        guard full != 0, gone / full > 0, gone / full <= 1.05 else { return false }
        let t = gone / full
        return p.y >= a.y + (panel.minY - 10 - a.y) * t - 4 && p.y <= a.y + (panel.maxY + 10 - a.y) * t + 4
    }

    static let gap: CGFloat = 8
    /// Beside the sidebar, its top level with the row, inside the screen. Top-left coordinates.
    static func panel(row: CGRect, region: CGRect, onRight: Bool, size: CGSize, screen: CGRect) -> CGRect {
        let room = (onRight ? screen.maxX - region.maxX : region.minX - screen.minX) - gap * 2
        let w = min(size.width, max(280, room))
        let h = min(size.height, screen.height - 2 * gap)
        let y = min(max(row.minY - 6, screen.minY + gap), screen.maxY - gap - h)
        return CGRect(x: (onRight ? region.maxX + gap : region.minX - gap - w).rounded(), y: y.rounded(), width: w, height: h)
    }

    /// What the Close button asks first, or nil when one click closes.
    static func question(_ t: ChatTag) -> String? {
        if t.atOnce { return nil }
        let servers = t.ports.isEmpty ? "" : "stops localhost:" + t.ports.map(String.init).joined(separator: ", ")
        let what: String
        switch t.state {
        case "done": what = ""
        case "waiting": what = "Needs your answer"
        case "working", "background": what = "Still working"
        case "onOthers": what = "Still waiting"
        case "unchecked", "unread": what = "New message"
        default: what = "No closing line"
        }
        let parts = [what, servers].filter { !$0.isEmpty }.joined(separator: ", ")
        return parts.prefix(1).uppercased() + parts.dropFirst() + ". Close anyway?"
    }

    /// Top-left to bottom-left origin of the primary screen, and back.
    static func toAppKit(_ r: CGRect, primaryHeight: CGFloat) -> CGRect { CGRect(x: r.minX, y: primaryHeight - r.maxY, width: r.width, height: r.height) }

    static let askFor = 5.0
    /// The second click counts between half a second (a double-click is one click) and five seconds after the question.
    static func answers(askedAt: Double?, now: Double) -> Bool {
        guard let a = askedAt else { return false }
        return now - a >= 0.5 && now - a <= askFor
    }

    static func ago(_ seconds: Double) -> String {
        let s = max(0, seconds)
        return s < 60 ? "just now" : s < 3600 ? "\(Int(s / 60)) min ago" : s < 86400 ? "\(Int(s / 3600)) h ago" : "\(Int(s / 86400)) d ago"
    }
}

/// When a preview comes, changes and goes. Fed on every tick; tells what to do.
struct Hover {
    enum Act: Equatable { case none, show(String), hide }
    static let first = 0.35, next = 0.12, grace = 0.25, hold = 0.2

    private(set) var shown: String?
    private var candidate: (key: String, since: Double)?
    private var leftAt: Double?
    private var onRowAt = CGPoint.zero       // the last spot on the shown row
    private var closest = CGFloat.infinity   // how near the pointer has come to the preview since then
    private var progressAt = 0.0
    private var blocked: String?             // clicked: no preview until the pointer has left this row
    private var parked: CGPoint?             // a click, key or scroll: nothing until the pointer moves from here
    private var holding = false              // on the way to the preview
    /// Something is due that needs no movement.
    var waiting: Bool { candidate != nil || leftAt != nil || holding }

    /// A click, key press or scroll ends the preview.
    mutating func stop(at p: CGPoint, blocking key: String?) -> Act {
        let was = shown
        shown = nil; candidate = nil; leftAt = nil; holding = false; parked = p
        if let key { blocked = key }
        return was == nil ? .none : .hide
    }

    mutating func step(now: Double, at p: CGPoint, row: String?, inPanel: Bool, panel: CGRect?) -> Act {
        if let q = parked {
            if hypot(p.x - q.x, p.y - q.y) < 4 { return .none }
            parked = nil
        }
        if row != blocked { blocked = nil }
        holding = false
        if inPanel, shown != nil { candidate = nil; leftAt = nil; return .none }
        let target = row == blocked ? nil : row
        if let t = target, t == shown {
            candidate = nil; leftAt = nil; onRowAt = p; closest = .infinity; progressAt = now
            return .none
        }
        if shown != nil, let panel {
            let d = min(abs(p.x - panel.minX), abs(p.x - panel.maxX))
            if d < closest - 1 { closest = d; progressAt = now }
            if now - progressAt < Hover.hold, Rules.headingFor(panel: panel, from: onRowAt, now: p) { candidate = nil; holding = true; return .none }
        }
        guard let t = target else {
            candidate = nil
            guard shown != nil else { return .none }
            if leftAt == nil { leftAt = now }
            guard now - leftAt! >= Hover.grace else { return .none }
            shown = nil; leftAt = nil
            return .hide
        }
        leftAt = nil
        if candidate?.key != t { candidate = (t, now) }
        guard now - candidate!.since >= (shown == nil ? Hover.first : Hover.next) else { return .none }
        candidate = nil; shown = t; onRowAt = p; closest = .infinity; progressAt = now
        return .show(t)
    }
}
