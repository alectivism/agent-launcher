// A chat's reply as formatted text: headings, lists, quotes, code, tables, links. Only what agents write.
import Cocoa

enum Markdown {
    enum Block: Equatable {
        case text(String), heading(Int, String), item(Int, String, String), quote(String), code(String), table([[String]]), rule
    }

    static func blocks(_ source: String) -> [Block] {
        var out: [Block] = [], para: [String] = []
        let lines = source.replacingOccurrences(of: "\r\n", with: "\n").components(separatedBy: "\n")
        func flush() { if !para.isEmpty { out.append(.text(para.joined(separator: "\n"))); para = [] } }
        var i = 0
        while i < lines.count {
            let line = lines[i], t = line.trimmingCharacters(in: .whitespaces)
            if t.hasPrefix("```") || t.hasPrefix("~~~") {
                flush()
                let fence = String(t.prefix(3)), lead = line.prefix { $0 == " " }.count
                var code: [String] = []
                i += 1
                while i < lines.count, !lines[i].trimmingCharacters(in: .whitespaces).hasPrefix(fence) {
                    code.append(String(lines[i].dropFirst(min(lead, lines[i].prefix { $0 == " " }.count)))); i += 1
                }
                out.append(.code(code.joined(separator: "\n")))
            } else if t.isEmpty {
                flush()
            } else if let m = t.wholeMatch(of: #/(#{1,6})\s+(.+?)\s*#*/#) {
                flush(); out.append(.heading(m.1.count, String(m.2)))
            } else if t.wholeMatch(of: #/(?:-\s?){3,}|(?:\*\s?){3,}|_{3,}/#) != nil {
                flush(); out.append(.rule)
            } else if let m = line.wholeMatch(of: #/(\s*)([-*+•]|\d{1,3}[.)])\s+(.*)/#) {
                flush()
                let depth = min(4, m.1.replacingOccurrences(of: "\t", with: "    ").count / 2)
                out.append(.item(depth, m.2.first!.isNumber ? String(m.2) : "•", String(m.3)))
            } else if t.hasPrefix(">") {
                flush()
                let q = String(t.dropFirst()).trimmingCharacters(in: .whitespaces)
                if case .quote(let before)? = out.last, i > 0, lines[i - 1].trimmingCharacters(in: .whitespaces).hasPrefix(">") { out[out.count - 1] = .quote(before + "\n" + q) }
                else { out.append(.quote(q)) }
            } else if t.hasPrefix("|"), i + 1 < lines.count, lines[i + 1].trimmingCharacters(in: .whitespaces).wholeMatch(of: #/\|?[\s:|-]*-[\s:|-]*/#) != nil {
                flush()
                var rows = [cells(t)]
                i += 2
                while i < lines.count, lines[i].trimmingCharacters(in: .whitespaces).hasPrefix("|") { rows.append(cells(lines[i])); i += 1 }
                let n = rows.map(\.count).max() ?? 1
                out.append(.table(rows.map { $0 + Array(repeating: "", count: n - $0.count) }))
                continue
            } else if line.hasPrefix("  "), para.isEmpty, case .item(let d, let mark, let said)? = out.last, i > 0, !lines[i - 1].trimmingCharacters(in: .whitespaces).isEmpty {
                out[out.count - 1] = .item(d, mark, said + "\n" + t)  // a list item that goes on
            } else {
                para.append(t)
            }
            i += 1
        }
        flush()
        return out
    }

    static func cells(_ line: String) -> [String] {
        var s = line.trimmingCharacters(in: .whitespaces)
        if s.hasPrefix("|") { s.removeFirst() }
        if s.hasSuffix("|"), !s.hasSuffix("\\|") { s.removeLast() }
        return s.replacingOccurrences(of: "\\|", with: "\u{1}").components(separatedBy: "|")
            .map { $0.replacingOccurrences(of: "\u{1}", with: "|").trimmingCharacters(in: .whitespaces) }
    }

    static let size: CGFloat = 13
    static let body = NSFont.systemFont(ofSize: size)
    static let mono = NSFont.monospacedSystemFont(ofSize: 11.5, weight: .regular)
    private static let links = try! NSDataDetector(types: NSTextCheckingResult.CheckingType.link.rawValue)

    static func inline(_ s: String, _ font: NSFont = body, _ color: NSColor = .labelColor) -> NSMutableAttributedString {
        let out = NSMutableAttributedString()
        let options = AttributedString.MarkdownParsingOptions(interpretedSyntax: .inlineOnlyPreservingWhitespace, failurePolicy: .returnPartiallyParsedIfPossible)
        let parsed = (try? AttributedString(markdown: s, options: options)) ?? AttributedString(s)
        for run in parsed.runs {
            let how = run.inlinePresentationIntent ?? []
            var f = font, a: [NSAttributedString.Key: Any] = [.foregroundColor: color]
            if how.contains(.code) {
                f = NSFont.monospacedSystemFont(ofSize: font.pointSize - 1, weight: how.contains(.stronglyEmphasized) ? .semibold : .regular)
                a[.backgroundColor] = NSColor.quaternaryLabelColor.withAlphaComponent(0.12)
            } else {
                if how.contains(.stronglyEmphasized) { f = NSFontManager.shared.convert(f, toHaveTrait: .boldFontMask) }
                if how.contains(.emphasized) { f = NSFontManager.shared.convert(f, toHaveTrait: .italicFontMask) }
            }
            if how.contains(.strikethrough) { a[.strikethroughStyle] = NSUnderlineStyle.single.rawValue }
            if let url = run.link { a[.link] = url }
            a[.font] = f
            out.append(NSAttributedString(string: String(parsed[run.range].characters).replacingOccurrences(of: "\n", with: "\u{2028}"), attributes: a))
        }
        links.enumerateMatches(in: out.string, range: NSRange(location: 0, length: out.length)) { m, _, _ in
            if let m, let url = m.url, url.scheme != "mailto", out.attribute(.link, at: m.range.location, effectiveRange: nil) == nil { out.addAttribute(.link, value: url, range: m.range) }
        }
        return out
    }

    static func render(_ source: String) -> NSAttributedString {
        let out = NSMutableAttributedString()
        func add(_ s: NSMutableAttributedString, _ style: NSMutableParagraphStyle) {
            s.append(NSAttributedString(string: "\n", attributes: [.font: body]))
            s.addAttribute(.paragraphStyle, value: style, range: NSRange(location: 0, length: s.length))
            out.append(s)
        }
        func space() { out.append(NSAttributedString(string: "\n", attributes: [.font: NSFont.systemFont(ofSize: 6), .paragraphStyle: NSParagraphStyle.default])) }
        func style(before: CGFloat = 0, after: CGFloat = 8, indent: CGFloat = 0) -> NSMutableParagraphStyle {
            let p = NSMutableParagraphStyle()
            p.lineSpacing = 2; p.paragraphSpacingBefore = before; p.paragraphSpacing = after
            p.firstLineHeadIndent = indent; p.headIndent = indent
            return p
        }
        let all = blocks(source)
        for (i, b) in all.enumerated() {
            switch b {
            case .text(let s): add(inline(s), style())
            case .heading(let n, let s):
                add(inline(s, .systemFont(ofSize: n == 1 ? 16 : n == 2 ? 15 : 13.5, weight: .semibold)), style(before: i == 0 ? 0 : 6, after: 5))
            case .item(let depth, let mark, let s):
                let x = CGFloat(depth) * 16, w: CGFloat = mark == "•" ? 14 : 22
                var last = true
                if i + 1 < all.count, case .item = all[i + 1] { last = false }
                let p = style(after: last ? 8 : 3, indent: x)
                p.headIndent = x + w
                p.tabStops = [NSTextTab(textAlignment: .left, location: x + w)]
                let line = NSMutableAttributedString(string: mark + "\t", attributes: [.font: body, .foregroundColor: NSColor.secondaryLabelColor])
                line.append(inline(s))
                add(line, p)
            case .quote(let s): add(inline(s, body, .secondaryLabelColor), style(indent: 14))
            case .rule: add(NSMutableAttributedString(string: "⸻", attributes: [.font: body, .foregroundColor: NSColor.tertiaryLabelColor]), style())
            case .code(let s):
                let box = NSTextBlock()
                box.setContentWidth(100, type: .percentageValueType)
                box.setWidth(8, type: .absoluteValueType, for: .padding)
                box.backgroundColor = NSColor.quaternaryLabelColor.withAlphaComponent(0.1)
                let p = style(after: 0)
                p.textBlocks = [box]
                add(NSMutableAttributedString(string: s.replacingOccurrences(of: "\n", with: "\u{2028}"), attributes: [.font: mono, .foregroundColor: NSColor.labelColor]), p)
                space()
            case .table(let rows):
                let table = NSTextTable()
                table.numberOfColumns = rows[0].count
                table.collapsesBorders = true
                table.setContentWidth(100, type: .percentageValueType)
                for (r, row) in rows.enumerated() {
                    for (c, cell) in row.enumerated() {
                        let box = NSTextTableBlock(table: table, startingRow: r, rowSpan: 1, startingColumn: c, columnSpan: 1)
                        box.setWidth(5, type: .absoluteValueType, for: .padding)
                        box.setWidth(1, type: .absoluteValueType, for: .border)
                        box.setBorderColor(.separatorColor)
                        box.verticalAlignment = .topAlignment
                        let p = style(after: 0)
                        p.textBlocks = [box]
                        add(inline(cell, .systemFont(ofSize: 12, weight: r == 0 ? .semibold : .regular)), p)
                    }
                }
                space()
            }
        }
        if out.string.hasSuffix("\n") { out.deleteCharacters(in: NSRange(location: out.length - 1, length: 1)) }
        return out
    }
}
