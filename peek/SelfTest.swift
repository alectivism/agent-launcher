import Cocoa

func selfTest() -> Int32 {
    var fails = 0
    func check(_ name: String, _ ok: Bool) { print(ok ? "PASS" : "FAIL", name); if !ok { fails += 1 } }
    let S = "11111111-1111-4111-8111-111111111111", T = "22222222-2222-4222-8222-222222222222"
    func json(_ s: String, _ more: String = "") -> String {
        "chat:{\"surface\":\"\(s)\",\"workspace\":\"\(T)\",\"session\":\"x\",\"title\":\"A \\\"b\\\"\",\"project\":\"p\",\"state\":\"done\",\"word\":\"safe to close\",\"color\":\"#2F9E44\",\"since\":1,\"why\":\"\",\"ports\":[],\"pinned\":false,\"atOnce\":true\(more)}"
    }
    // Tags
    check("a tag without a real tab id is no chat", ChatTag.parse(json("")) == nil && ChatTag.parse(json("T3")) == nil && ChatTag.parse("chat:{") == nil)
    let region = CGRect(x: 0, y: 50, width: 240, height: 900)
    // Accessibility lists texts by their place, not by row: the markers must work in any order.
    let texts: [(text: String, rect: CGRect)] = [("/chat:" + T, CGRect(x: 8, y: 160, width: 4, height: 2)), (json(S), CGRect(x: 8, y: 100, width: 90, height: 2)), ("Title", CGRect(x: 14, y: 103, width: 90, height: 15)),
                 (json(T), CGRect(x: 8, y: 131, width: 90, height: 2)), ("/chat:" + S, CGRect(x: 8, y: 128, width: 4, height: 2))]
    let rows = Rules.rows(texts, region: region)
    check("rows by their two markers", rows.count == 2 && Rules.row(at: CGPoint(x: 200, y: 129), in: rows)?.tag.surface == S && Rules.row(at: CGPoint(x: 20, y: 150), in: rows)?.tag.surface == T)
    check("nothing between or below rows", Rules.row(at: CGPoint(x: 20, y: 130.5), in: rows) == nil && Rules.row(at: CGPoint(x: 20, y: 400), in: rows) == nil)
    check("a row without its end is left out", Rules.rows([texts[1]], region: region).isEmpty)

    // Place
    let screen = CGRect(x: 0, y: 25, width: 1600, height: 1000), row = CGRect(x: 0, y: 900, width: 240, height: 30)
    let l = Rules.panel(row: row, region: region, onRight: true, size: CGSize(width: 580, height: 600), screen: screen)
    check("beside the left sidebar, inside the screen", l.minX == 248 && l.maxY == 1017 && l.height == 600)
    let right = CGRect(x: 1300, y: 50, width: 300, height: 900)
    let r = Rules.panel(row: CGRect(x: 1300, y: 200, width: 300, height: 30), region: right, onRight: false, size: CGSize(width: 580, height: 300), screen: screen)
    check("beside the right one, level with its row", r.maxX == 1292 && r.minY == 194)
    let a = CGRect(x: 10, y: 20, width: 100, height: 30)
    check("coordinates and back", Rules.toAppKit(Rules.toAppKit(a, primaryHeight: 1080), primaryHeight: 1080) == a)

    // Hover
    let box = CGRect(x: 248, y: 100, width: 580, height: 600)
    var h = Hover(), t = 0.0
    func go(_ dt: Double, _ p: CGPoint, _ row: String?, _ inPanel: Bool = false) -> Hover.Act { t += dt; return h.step(now: t, at: p, row: row, inPanel: inPanel, panel: h.shown == nil ? nil : box) }
    check("not at once", go(0, CGPoint(x: 50, y: 200), "a") == .none && go(0.2, CGPoint(x: 50, y: 200), "a") == .none)
    check("after a third of a second, pointer still", go(0.2, CGPoint(x: 50, y: 200), "a") == .show("a"))
    check("straight down: the next row takes over", go(0.05, CGPoint(x: 50, y: 230), "b") == .none && go(0.13, CGPoint(x: 50, y: 231), "b") == .show("b"))
    _ = go(0.05, CGPoint(x: 100, y: 231), "b")
    var held = true
    for i in 1...7 { held = go(0.08, CGPoint(x: 100 + Double(i) * 20, y: 231 + Double(i) * 12), "c") == .none && held }
    check("on the way to the preview other rows don't count", held && h.shown == "b")
    check("a pointer that stops on the way still gets an answer", {
        var k = Hover(), t = 0.0
        func go(_ dt: Double, _ p: CGPoint, _ row: String?) -> Hover.Act { t += dt; return k.step(now: t, at: p, row: row, inPanel: false, panel: k.shown == nil ? nil : box) }
        _ = go(0, CGPoint(x: 100, y: 231), "b"); _ = go(0.4, CGPoint(x: 100, y: 231), "b")
        _ = go(0.08, CGPoint(x: 200, y: 260), nil)
        for _ in 0..<8 where k.waiting { if go(0.08, CGPoint(x: 200, y: 260), nil) == .hide { return true } }
        return false
    }())
    check("in the preview it stays", go(0.1, CGPoint(x: 300, y: 330), nil, true) == .none && go(60, CGPoint(x: 300, y: 330), nil, true) == .none)
    check("it goes a quarter of a second after both are left", go(0.1, CGPoint(x: 900, y: 330), nil) == .none && go(0.3, CGPoint(x: 900, y: 330), nil) == .hide)
    var flashes = false
    for i in 0..<20 { if go(0.08, CGPoint(x: 50, y: 200 + Double(i) * 25), "r\(i)") != .none { flashes = true } }
    check("no previews while the pointer runs down the list", !flashes)
    check("a click hides it and keeps it away from that row", {
        _ = go(1, CGPoint(x: 50, y: 200), "a"); _ = go(0.4, CGPoint(x: 50, y: 200), "a")
        guard h.shown == "a", h.stop(at: CGPoint(x: 50, y: 200), blocking: "a") == .hide else { return false }
        _ = go(1, CGPoint(x: 60, y: 205), "a")
        if go(1, CGPoint(x: 61, y: 205), "a") != .none { return false }
        _ = go(1, CGPoint(x: 60, y: 240), "b"); _ = go(0.5, CGPoint(x: 60, y: 240), "b")
        _ = go(0.1, CGPoint(x: 60, y: 205), "a")
        return go(0.2, CGPoint(x: 60, y: 205), "a") == .show("a")
    }())
    check("rows that move under a resting pointer show nothing", {
        _ = h.stop(at: CGPoint(x: 50, y: 200), blocking: nil)
        _ = go(1, CGPoint(x: 50, y: 200), "z")
        return go(1, CGPoint(x: 51, y: 200), "z") == .none
    }())

    // Close
    func tag(_ state: String, _ once: Bool = false, _ ports: String = "[]") -> ChatTag {
        ChatTag.parse(json(S).replacingOccurrences(of: "\"state\":\"done\"", with: "\"state\":\"\(state)\"").replacingOccurrences(of: "\"atOnce\":true", with: "\"atOnce\":\(once)").replacingOccurrences(of: "\"ports\":[]", with: "\"ports\":" + ports))!
    }
    check("safe to close: one click", Rules.question(tag("done", true)) == nil)
    check("anything else asks", Rules.question(tag("working")) == "Still working. Close anyway?" && Rules.question(tag("waiting")) == "Needs your answer. Close anyway?"
          && Rules.question(tag("done", false, "[3000]")) == "Stops localhost:3000. Close anyway?" && Rules.question(tag("idle")) != nil && Rules.question(tag("unchecked")) != nil)
    check("a double-click is one click, and a question runs out", !Rules.answers(askedAt: 10, now: 10.3) && Rules.answers(askedAt: 10, now: 11) && !Rules.answers(askedAt: 10, now: 16) && !Rules.answers(askedAt: nil, now: 1))

    // Markdown
    let md = "## Head\nOne **bold**\nline\n\n- a\n  - b `c`\n1. d\n\n```sh\nls | x\n```\n| A | B |\n|---|---|\n| 1 | 2 \\| 3 |\n\n> q\n---\n🟢 Safe to close: https://a.b/c"
    check("blocks", Markdown.blocks(md) == [.heading(2, "Head"), .text("One **bold**\nline"), .item(0, "•", "a"), .item(1, "•", "b `c`"), .item(0, "1.", "d"), .code("ls | x"),
                                            .table([["A", "B"], ["1", "2 | 3"]]), .quote("q"), .rule, .text("🟢 Safe to close: https://a.b/c")])
    let drawn = Markdown.render("See [x](https://a.b/c) and https://d.e/f, **b**")
    var links: [String] = []
    drawn.enumerateAttribute(.link, in: NSRange(location: 0, length: drawn.length)) { v, _, _ in if let u = v as? URL { links.append(u.absoluteString) } }
    check("links", links == ["https://a.b/c", "https://d.e/f"] && !drawn.string.contains("**"))
    check("odd input doesn't crash", ["", "```", "|", "|a|\n|-|", "- ", "*", "#"].allSatisfy { _ = Markdown.render($0); return true })
    print(fails == 0 ? "ALL PASS" : "\(fails) FAILED")
    return fails == 0 ? 0 : 1
}
