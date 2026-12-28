import SwiftUI

/// 各 Agent 厂商官方矢量图标（均基于 24×24 标准化路径，自动继承 `foregroundStyle` 与任意尺寸缩放）。
struct AgentSourceIcon: View {
    let source: AgentSource
    var size: CGFloat = 15

    var body: some View {
        AgentBrandShape(source: source)
            .fill(style: FillStyle(eoFill: true))
            .frame(width: size, height: size)
            .accessibilityHidden(true)
    }
}

struct AgentBrandShape: Shape {
    let source: AgentSource

    func path(in rect: CGRect) -> Path {
        let raw = AgentBrandPaths.path(for: source)
        let scale = min(rect.width, rect.height) / 24.0
        let dx = rect.midX - 12.0 * scale
        let dy = rect.midY - 12.0 * scale
        var transform = CGAffineTransform(translationX: dx, y: dy)
        transform = transform.scaledBy(x: scale, y: scale)
        return raw.applying(transform)
    }
}

enum AgentBrandPaths {
    /// 预解析 24×24 坐标空间下的官方矢量路径，避免每次重绘重复解析字符串。
    private static let cache: [AgentSource: Path] = {
        var result: [AgentSource: Path] = [:]
        for source in AgentSource.allCases {
            result[source] = SVGPathParser.parse(svgData(for: source))
        }
        return result
    }()

    static func path(for source: AgentSource) -> Path {
        cache[source] ?? Path()
    }

    /// 各厂商官方单色矢量轮廓（viewBox 0 0 24 24）。
    static func svgData(for source: AgentSource) -> String {
        switch source {
        case .claude:
            // Anthropic Claude 官方 12 芒星火图标
            return "m4.714 15.956l4.718-2.648l.079-.23l-.08-.128h-.23l-.79-.048l-2.695-.073l-2.337-.097l-2.265-.122l-.57-.121l-.535-.704l.055-.353l.48-.321l.685.06l1.518.104l2.277.157l1.651.098l2.447.255h.389l.054-.158l-.133-.097l-.103-.098l-2.356-1.596l-2.55-1.688l-1.336-.972l-.722-.491L2 6.223l-.158-1.008l.656-.722l.88.06l.224.061l.893.686l1.906 1.476l2.49 1.833l.364.304l.146-.104l.018-.072l-.164-.274l-1.354-2.446l-1.445-2.49l-.644-1.032l-.17-.619a3 3 0 0 1-.103-.729L6.287.133L6.7 0l.995.134l.42.364l.619 1.415L9.735 4.14l1.555 3.03l.455.898l.243.832l.09.255h.159V9.01l.127-1.706l.237-2.095l.23-2.695l.08-.76l.376-.91l.747-.492l.583.28l.48.685l-.067.444l-.286 1.851l-.558 2.903l-.365 1.942h.213l.243-.242l.983-1.306l1.652-2.064l.728-.82l.85-.904l.547-.431h1.032l.759 1.129l-.34 1.166l-1.063 1.347l-.88 1.142l-1.263 1.7l-.79 1.36l.074.11l.188-.02l2.853-.606l1.542-.28l1.84-.315l.832.388l.09.395l-.327.807l-1.967.486l-2.307.462l-3.436.813l-.043.03l.049.061l1.548.146l.662.036h1.62l3.018.225l.79.522l.473.638l-.08.485l-1.213.62l-1.64-.389l-3.825-.91l-1.31-.329h-.183v.11l1.093 1.068l2.003 1.81l2.508 2.33l.127.578l-.321.455l-.34-.049l-2.204-1.657l-.85-.747l-1.925-1.62h-.127v.17l.443.649l2.343 3.521l.122 1.08l-.17.353l-.607.213l-.668-.122l-1.372-1.924l-1.415-2.168l-1.141-1.943l-.14.08l-.674 7.254l-.316.37l-.728.28l-.607-.461l-.322-.747l.322-1.476l.388-1.924l.316-1.53l.285-1.9l.17-.632l-.012-.042l-.14.018l-1.432 1.967l-2.18 2.945l-1.724 1.845l-.413.164l-.716-.37l.066-.662l.401-.589l2.386-3.036l1.439-1.882l.929-1.086l-.006-.158h-.055L4.138 18.56l-1.13.146l-.485-.456l.06-.746l.231-.243l1.907-1.312Z"
        case .codex:
            // OpenAI 官方六瓣花结图标
            return "M22.282 9.821a6 6 0 0 0-.516-4.91a6.05 6.05 0 0 0-6.51-2.9A6.065 6.065 0 0 0 4.981 4.18a6 6 0 0 0-3.998 2.9a6.05 6.05 0 0 0 .743 7.097a5.98 5.98 0 0 0 .51 4.911a6.05 6.05 0 0 0 6.515 2.9A6 6 0 0 0 13.26 24a6.06 6.06 0 0 0 5.772-4.206a6 6 0 0 0 3.997-2.9a6.06 6.06 0 0 0-.747-7.073M13.26 22.43a4.48 4.48 0 0 1-2.876-1.04l.141-.081l4.779-2.758a.8.8 0 0 0 .392-.681v-6.737l2.02 1.168a.07.07 0 0 1 .038.052v5.583a4.504 4.504 0 0 1-4.494 4.494M3.6 18.304a4.47 4.47 0 0 1-.535-3.014l.142.085l4.783 2.759a.77.77 0 0 0 .78 0l5.843-3.369v2.332a.08.08 0 0 1-.033.062L9.74 19.95a4.5 4.5 0 0 1-6.14-1.646M2.34 7.896a4.5 4.5 0 0 1 2.366-1.973V11.6a.77.77 0 0 0 .388.677l5.815 3.354l-2.02 1.168a.08.08 0 0 1-.071 0l-4.83-2.786A4.504 4.504 0 0 1 2.34 7.872zm16.597 3.855l-5.833-3.387L15.119 7.2a.08.08 0 0 1 .071 0l4.83 2.791a4.494 4.494 0 0 1-.676 8.105v-5.678a.79.79 0 0 0-.407-.667m2.01-3.023l-.141-.085l-4.774-2.782a.78.78 0 0 0-.785 0L9.409 9.23V6.897a.07.07 0 0 1 .028-.061l4.83-2.787a4.5 4.5 0 0 1 6.68 4.66zm-12.64 4.135l-2.02-1.164a.08.08 0 0 1-.038-.057V6.075a4.5 4.5 0 0 1 7.375-3.453l-.142.08L8.704 5.46a.8.8 0 0 0-.393.681zm1.097-2.365l2.602-1.5l2.607 1.5v2.999l-2.597 1.5l-2.607-1.5Z"
        case .opencode:
            // OpenCode 官方几何方框 O 图标（配合 even-odd 填充）
            return "M16 6H8v12h8V6zm4 16H4V2h16v20z"
        case .gemini:
            // Google Gemini 官方四角星芒图标
            return "M11.04 19.32Q12 21.51 12 24q0-2.49.93-4.68.96-2.19 2.58-3.81t3.81-2.55Q21.51 12 24 12q-2.49 0-4.68-.93a12.3 12.3 0 0 1-3.81-2.58 12.3 12.3 0 0 1-2.58-3.81Q12 2.49 12 0q0 2.49-.96 4.68-.93 2.19-2.55 3.81a12.3 12.3 0 0 1-3.81 2.58Q2.49 12 0 12q2.49 0 4.68.96 2.19.93 3.81 2.55t2.55 3.81Z"
        case .antigravity:
            // Google Antigravity 官方拱形 A 图标
            return "M19.94 20.59c1.09.82 2.73.27 1.23-1.23C16.67 15 17.62 3 12.03 3S7.39 15 2.89 19.36c-1.64 1.64.14 2.05 1.23 1.23c4.23-2.86 3.95-7.91 7.91-7.91s3.68 5.05 7.91 7.91Z"
        }
    }
}

/// 轻量纯 Swift SVG Path `d` 解析器（支持 M/L/H/V/C/S/Q/T/A/Z 绝对与相对命令）。
private enum SVGPathParser {
    static func parse(_ d: String) -> Path {
        var path = Path()
        let chars = Array(d.unicodeScalars)
        var i = 0
        var current = CGPoint.zero
        var subpathStart = CGPoint.zero
        var lastCubicControl: CGPoint?
        var lastQuadControl: CGPoint?
        var activeCommand: UnicodeScalar?

        func skipSeparators() {
            while i < chars.count {
                let c = chars[i]
                if c == " " || c == "\t" || c == "\n" || c == "\r" || c == "," {
                    i += 1
                } else {
                    break
                }
            }
        }

        func isCommand(_ c: UnicodeScalar) -> Bool {
            ("A"..."Z").contains(c) || ("a"..."z").contains(c)
        }

        func hasNumber() -> Bool {
            skipSeparators()
            guard i < chars.count else { return false }
            let c = chars[i]
            return c == "+" || c == "-" || c == "." || ("0"..."9").contains(c)
        }

        func readNumber() -> CGFloat? {
            skipSeparators()
            guard i < chars.count else { return nil }
            let start = i
            if chars[i] == "+" || chars[i] == "-" { i += 1 }
            var sawDigit = false
            while i < chars.count, ("0"..."9").contains(chars[i]) {
                sawDigit = true
                i += 1
            }
            if i < chars.count, chars[i] == "." {
                i += 1
                while i < chars.count, ("0"..."9").contains(chars[i]) {
                    sawDigit = true
                    i += 1
                }
            }
            guard sawDigit else {
                i = start
                return nil
            }
            if i < chars.count, chars[i] == "e" || chars[i] == "E" {
                let expStart = i
                i += 1
                if i < chars.count, chars[i] == "+" || chars[i] == "-" { i += 1 }
                var expDigits = false
                while i < chars.count, ("0"..."9").contains(chars[i]) {
                    expDigits = true
                    i += 1
                }
                if !expDigits { i = expStart }
            }
            let str = String(String.UnicodeScalarView(chars[start..<i]))
            return Double(str).map { CGFloat($0) }
        }

        func readFlag() -> Bool? {
            skipSeparators()
            guard i < chars.count else { return nil }
            let c = chars[i]
            if c == "0" {
                i += 1
                return false
            } else if c == "1" {
                i += 1
                return true
            }
            return nil
        }

        while true {
            skipSeparators()
            guard i < chars.count else { break }

            let cmd: UnicodeScalar
            if isCommand(chars[i]) {
                cmd = chars[i]
                i += 1
                activeCommand = cmd
            } else if let prev = activeCommand {
                switch prev {
                case "M": cmd = "L"
                case "m": cmd = "l"
                default: cmd = prev
                }
            } else {
                break
            }

            switch cmd {
            case "M", "m":
                guard let x = readNumber(), let y = readNumber() else { break }
                let pt = cmd == "m" ? CGPoint(x: current.x + x, y: current.y + y) : CGPoint(x: x, y: y)
                path.move(to: pt)
                current = pt
                subpathStart = pt
                lastCubicControl = nil
                lastQuadControl = nil

            case "L", "l":
                guard let x = readNumber(), let y = readNumber() else { break }
                let pt = cmd == "l" ? CGPoint(x: current.x + x, y: current.y + y) : CGPoint(x: x, y: y)
                path.addLine(to: pt)
                current = pt
                lastCubicControl = nil
                lastQuadControl = nil

            case "H", "h":
                guard let x = readNumber() else { break }
                let pt = CGPoint(x: cmd == "h" ? current.x + x : x, y: current.y)
                path.addLine(to: pt)
                current = pt
                lastCubicControl = nil
                lastQuadControl = nil

            case "V", "v":
                guard let y = readNumber() else { break }
                let pt = CGPoint(x: current.x, y: cmd == "v" ? current.y + y : y)
                path.addLine(to: pt)
                current = pt
                lastCubicControl = nil
                lastQuadControl = nil

            case "C", "c":
                guard let x1 = readNumber(), let y1 = readNumber(),
                      let x2 = readNumber(), let y2 = readNumber(),
                      let x = readNumber(), let y = readNumber() else { break }
                let rel = cmd == "c"
                let c1 = rel ? CGPoint(x: current.x + x1, y: current.y + y1) : CGPoint(x: x1, y: y1)
                let c2 = rel ? CGPoint(x: current.x + x2, y: current.y + y2) : CGPoint(x: x2, y: y2)
                let to = rel ? CGPoint(x: current.x + x, y: current.y + y) : CGPoint(x: x, y: y)
                path.addCurve(to: to, control1: c1, control2: c2)
                current = to
                lastCubicControl = c2
                lastQuadControl = nil

            case "S", "s":
                guard let x2 = readNumber(), let y2 = readNumber(),
                      let x = readNumber(), let y = readNumber() else { break }
                let rel = cmd == "s"
                let c1: CGPoint
                if let prev = lastCubicControl {
                    c1 = CGPoint(x: 2 * current.x - prev.x, y: 2 * current.y - prev.y)
                } else {
                    c1 = current
                }
                let c2 = rel ? CGPoint(x: current.x + x2, y: current.y + y2) : CGPoint(x: x2, y: y2)
                let to = rel ? CGPoint(x: current.x + x, y: current.y + y) : CGPoint(x: x, y: y)
                path.addCurve(to: to, control1: c1, control2: c2)
                current = to
                lastCubicControl = c2
                lastQuadControl = nil

            case "Q", "q":
                guard let x1 = readNumber(), let y1 = readNumber(),
                      let x = readNumber(), let y = readNumber() else { break }
                let rel = cmd == "q"
                let c1 = rel ? CGPoint(x: current.x + x1, y: current.y + y1) : CGPoint(x: x1, y: y1)
                let to = rel ? CGPoint(x: current.x + x, y: current.y + y) : CGPoint(x: x, y: y)
                path.addQuadCurve(to: to, control: c1)
                current = to
                lastQuadControl = c1
                lastCubicControl = nil

            case "T", "t":
                guard let x = readNumber(), let y = readNumber() else { break }
                let rel = cmd == "t"
                let c1: CGPoint
                if let prev = lastQuadControl {
                    c1 = CGPoint(x: 2 * current.x - prev.x, y: 2 * current.y - prev.y)
                } else {
                    c1 = current
                }
                let to = rel ? CGPoint(x: current.x + x, y: current.y + y) : CGPoint(x: x, y: y)
                path.addQuadCurve(to: to, control: c1)
                current = to
                lastQuadControl = c1
                lastCubicControl = nil

            case "A", "a":
                guard let rx = readNumber(), let ry = readNumber(),
                      let rotation = readNumber(),
                      let largeArc = readFlag(), let sweep = readFlag(),
                      let x = readNumber(), let y = readNumber() else { break }
                let rel = cmd == "a"
                let to = rel ? CGPoint(x: current.x + x, y: current.y + y) : CGPoint(x: x, y: y)
                addSVGArc(
                    to: &path,
                    from: current,
                    toPoint: to,
                    rx: abs(rx),
                    ry: abs(ry),
                    rotationDegrees: rotation,
                    largeArc: largeArc,
                    sweep: sweep
                )
                current = to
                lastCubicControl = nil
                lastQuadControl = nil

            case "Z", "z":
                path.closeSubpath()
                current = subpathStart
                lastCubicControl = nil
                lastQuadControl = nil
                activeCommand = nil

            default:
                if !hasNumber() { activeCommand = nil }
            }
        }
        return path
    }

    /// W3C SVG F.6.5 / F.6.6 椭圆弧转三次贝塞尔曲线。
    private static func addSVGArc(
        to path: inout Path,
        from p1: CGPoint,
        toPoint p2: CGPoint,
        rx rxIn: CGFloat,
        ry ryIn: CGFloat,
        rotationDegrees: CGFloat,
        largeArc: Bool,
        sweep: Bool
    ) {
        if p1 == p2 { return }
        guard rxIn > 0, ryIn > 0 else {
            path.addLine(to: p2)
            return
        }

        let phi = rotationDegrees * .pi / 180.0
        let cosPhi = cos(phi)
        let sinPhi = sin(phi)

        let dx2 = (p1.x - p2.x) / 2.0
        let dy2 = (p1.y - p2.y) / 2.0
        let x1p = cosPhi * dx2 + sinPhi * dy2
        let y1p = -sinPhi * dx2 + cosPhi * dy2

        var rx = rxIn
        var ry = ryIn
        let rxSq = rx * rx
        let rySq = ry * ry
        let x1pSq = x1p * x1p
        let y1pSq = y1p * y1p

        let lambda = x1pSq / rxSq + y1pSq / rySq
        if lambda > 1.0 {
            let s = sqrt(lambda)
            rx *= s
            ry *= s
        }

        let rx2 = rx * rx
        let ry2 = ry * ry
        let num = max(0, rx2 * ry2 - rx2 * y1pSq - ry2 * x1pSq)
        let den = rx2 * y1pSq + ry2 * x1pSq
        let factor = den > 0 ? sqrt(num / den) * (largeArc == sweep ? -1.0 : 1.0) : 0.0

        let cxp = factor * (rx * y1p / ry)
        let cyp = factor * (-ry * x1p / rx)

        let cx = cosPhi * cxp - sinPhi * cyp + (p1.x + p2.x) / 2.0
        let cy = sinPhi * cxp + cosPhi * cyp + (p1.y + p2.y) / 2.0

        func angle(ux: CGFloat, uy: CGFloat, vx: CGFloat, vy: CGFloat) -> CGFloat {
            let dot = ux * vx + uy * vy
            let mag = sqrt((ux * ux + uy * uy) * (vx * vx + vy * vy))
            guard mag > 0 else { return 0 }
            let clamped = max(-1.0, min(1.0, dot / mag))
            let sign: CGFloat = (ux * vy - uy * vx) < 0 ? -1.0 : 1.0
            return sign * acos(clamped)
        }

        let ux = (x1p - cxp) / rx
        let uy = (y1p - cyp) / ry
        let vx = (-x1p - cxp) / rx
        let vy = (-y1p - cyp) / ry

        let theta1 = angle(ux: 1, uy: 0, vx: ux, vy: uy)
        var dTheta = angle(ux: ux, uy: uy, vx: vx, vy: vy)
        if !sweep && dTheta > 0 {
            dTheta -= 2.0 * .pi
        } else if sweep && dTheta < 0 {
            dTheta += 2.0 * .pi
        }

        let segments = max(1, Int(ceil(abs(dTheta) / (.pi / 2.0))))
        let delta = dTheta / CGFloat(segments)
        let alpha = (4.0 / 3.0) * tan(delta / 4.0)

        for seg in 0..<segments {
            let t1 = theta1 + CGFloat(seg) * delta
            let t2 = t1 + delta
            let cos1 = cos(t1), sin1 = sin(t1)
            let cos2 = cos(t2), sin2 = sin(t2)

            let e1x = cos1, e1y = sin1
            let e2x = cos2, e2y = sin2
            let q1x = e1x - alpha * sin1, q1y = e1y + alpha * cos1
            let q2x = e2x + alpha * sin2, q2y = e2y - alpha * cos2

            func mapPoint(_ x: CGFloat, _ y: CGFloat) -> CGPoint {
                let sx = rx * x
                let sy = ry * y
                return CGPoint(
                    x: cosPhi * sx - sinPhi * sy + cx,
                    y: sinPhi * sx + cosPhi * sy + cy
                )
            }

            path.addCurve(
                to: mapPoint(e2x, e2y),
                control1: mapPoint(q1x, q1y),
                control2: mapPoint(q2x, q2y)
            )
        }
    }
}
