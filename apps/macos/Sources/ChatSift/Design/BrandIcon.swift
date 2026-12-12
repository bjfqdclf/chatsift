import AppKit
import SwiftUI

/// ChatSift · 筛知 品牌图标：
/// - `BrandBadge`：侧边栏等场景使用的全出血圆角毛玻璃矢量徽标（筛漏层叠 + 图谱结晶）。
/// - `BrandMenuBarIcon`：菜单栏 18×18 pt 单色 Template 矢量图标（自动适配浅色/深色系统菜单栏与 Retina 缩放）。
struct BrandBadge: View {
    var size: CGFloat = 32

    var body: some View {
        // 以 824×824（标准 macOS 图标内框）为基准做无损矢量缩放
        let scale = size / 824.0
        let corner = size * 0.255
        let shape = RoundedRectangle(cornerRadius: corner, style: .continuous)

        ZStack {
            shape
                .fill(
                    LinearGradient(
                        stops: [
                            .init(color: Color(red: 0.15, green: 0.78, blue: 1.00), location: 0.0),
                            .init(color: Color(red: 0.06, green: 0.44, blue: 0.96), location: 0.48),
                            .init(color: Color(red: 0.03, green: 0.17, blue: 0.52), location: 1.0)
                        ],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    )
                )

            shape
                .fill(
                    RadialGradient(
                        colors: [
                            Color(red: 0.16, green: 0.92, blue: 0.76).opacity(0.38),
                            Color.clear
                        ],
                        center: UnitPoint(x: 0.50, y: 0.78),
                        startRadius: 1,
                        endRadius: size * 0.48
                    )
                )

            BrandMarkCanvas()
                .frame(width: 824, height: 824)
                .scaleEffect(scale)
                .frame(width: size, height: size)

            shape
                .strokeBorder(
                    LinearGradient(
                        colors: [.white.opacity(0.50), .white.opacity(0.14)],
                        startPoint: .top,
                        endPoint: .bottom
                    ),
                    lineWidth: max(0.75, size * 0.024)
                )
        }
        .frame(width: size, height: size)
        .shadow(color: .black.opacity(0.14), radius: max(1.5, size * 0.06), y: max(0.8, size * 0.03))
    }
}

private struct BrandMarkCanvas: View {
    var body: some View {
        // 内部坐标将 1024 画布中心 (512,512) 平移至 824 内框中心 (412,412)
        let tier1Center = CGPoint(x: 412, y: 232)
        let tier2Center = CGPoint(x: 412, y: 372)
        let ptSpout = CGPoint(x: 412, y: 448)
        let ptLeft  = CGPoint(x: 234, y: 546)
        let ptRight = CGPoint(x: 590, y: 546)
        let ptBot   = CGPoint(x: 412, y: 644)

        ZStack {
            Canvas { ctx, canvasSize in
                let fullRect = Path(CGRect(origin: .zero, size: canvasSize))
                let tier2Mask = BrandGeometry.isometricCardPath(
                    center: tier2Center,
                    squareSize: 290,
                    cornerRadius: 66,
                    yScale: 0.565
                )
                var outsideTier2 = fullRect
                outsideTier2.addPath(tier2Mask)
                ctx.clip(to: outsideTier2, style: FillStyle(eoFill: true))

                func drawEdge(_ a: CGPoint, _ b: CGPoint, rA: CGFloat, rB: CGFloat, width: CGFloat, opacity: Double, cap: CGLineCap) {
                    let dx = b.x - a.x, dy = b.y - a.y
                    let dist = hypot(dx, dy)
                    guard dist > rA + rB else { return }
                    let ux = dx / dist, uy = dy / dist
                    var path = Path()
                    path.move(to: CGPoint(x: a.x + ux * rA, y: a.y + uy * rA))
                    path.addLine(to: CGPoint(x: b.x - ux * rB, y: b.y - uy * rB))
                    ctx.stroke(path, with: .color(.white.opacity(opacity)), style: StrokeStyle(lineWidth: width, lineCap: cap))
                }

                drawEdge(ptLeft, ptRight, rA: 46, rB: 46, width: 16, opacity: 0.38, cap: .round)
                drawEdge(ptSpout, ptLeft, rA: 0, rB: 45, width: 17, opacity: 0.58, cap: .butt)
                drawEdge(ptSpout, ptRight, rA: 0, rB: 45, width: 17, opacity: 0.58, cap: .butt)
                drawEdge(ptSpout, ptBot, rA: 0, rB: 63, width: 20, opacity: 0.76, cap: .butt)
                drawEdge(ptLeft, ptBot, rA: 46, rB: 64, width: 24, opacity: 0.94, cap: .round)
                drawEdge(ptRight, ptBot, rA: 46, rB: 64, width: 24, opacity: 0.94, cap: .round)
            }

            // 顶层宽筛片
            isometricLayer(
                squareSize: 386,
                cornerRadius: 84,
                center: tier1Center,
                topAlpha: 0.62,
                bottomAlpha: 0.36,
                strokeAlpha: 0.85
            )

            // 中层收敛筛片
            isometricLayer(
                squareSize: 290,
                cornerRadius: 66,
                center: tier2Center,
                topAlpha: 0.86,
                bottomAlpha: 0.58,
                strokeAlpha: 0.95
            )

            // 底部连通 Wiki 结晶节点
            crystalNode(center: ptLeft, radius: 48, hasGem: false)
            crystalNode(center: ptRight, radius: 48, hasGem: false)
            crystalNode(center: ptBot, radius: 66, hasGem: true)
        }
    }

    private func isometricLayer(
        squareSize: CGFloat,
        cornerRadius: CGFloat,
        center: CGPoint,
        topAlpha: Double,
        bottomAlpha: Double,
        strokeAlpha: Double
    ) -> some View {
        let shape = RoundedRectangle(cornerRadius: cornerRadius, style: .continuous)
        return shape
            .fill(
                LinearGradient(
                    colors: [
                        .white.opacity(topAlpha),
                        Color(red: 0.82, green: 0.96, blue: 1.0).opacity(bottomAlpha)
                    ],
                    startPoint: .topLeading,
                    endPoint: .bottomTrailing
                )
            )
            .overlay(
                shape.strokeBorder(.white.opacity(strokeAlpha), lineWidth: 6)
            )
            .frame(width: squareSize, height: squareSize)
            .rotationEffect(.degrees(45))
            .scaleEffect(x: 1.0, y: 0.565)
            .position(center)
    }

    private func crystalNode(center: CGPoint, radius: CGFloat, hasGem: Bool) -> some View {
        ZStack {
            Circle()
                .fill(
                    LinearGradient(
                        colors: [.white, Color(red: 0.86, green: 0.98, blue: 1.0).opacity(0.88)],
                        startPoint: .topLeading,
                        endPoint: .bottomTrailing
                    )
                )
            if hasGem {
                RoundedRectangle(cornerRadius: radius * 0.18, style: .continuous)
                    .fill(
                        LinearGradient(
                            colors: [
                                Color(red: 0.08, green: 0.54, blue: 0.98),
                                Color(red: 0.14, green: 0.84, blue: 0.74)
                            ],
                            startPoint: .topLeading,
                            endPoint: .bottomTrailing
                        )
                    )
                    .frame(width: radius * 0.64, height: radius * 0.64)
                    .rotationEffect(.degrees(45))
            }
        }
        .frame(width: radius * 2, height: radius * 2)
        .position(center)
    }
}

enum BrandMenuBarIcon {
    /// 18×18 pt 系统菜单栏单色 Template 矢量图（支持任意 Retina 倍率与深浅色模式切换）。
    static let image: NSImage = {
        let size = NSSize(width: 18, height: 18)
        let img = NSImage(size: size, flipped: true) { rect in
            guard let ctx = NSGraphicsContext.current?.cgContext else { return false }
            let s = min(rect.width, rect.height) / 18.0

            let p1 = BrandGeometry.isometricCardPath(
                center: CGPoint(x: 9.0 * s, y: 4.5 * s),
                squareSize: 9.3 * s,
                cornerRadius: 2.1 * s,
                yScale: 0.56
            ).cgPath
            let p2Halo = BrandGeometry.isometricCardPath(
                center: CGPoint(x: 9.0 * s, y: 8.2 * s),
                squareSize: 8.7 * s,
                cornerRadius: 2.1 * s,
                yScale: 0.56
            ).cgPath
            let p2 = BrandGeometry.isometricCardPath(
                center: CGPoint(x: 9.0 * s, y: 8.2 * s),
                squareSize: 7.0 * s,
                cornerRadius: 1.65 * s,
                yScale: 0.56
            ).cgPath

            // 顶层筛片（围绕中层做 SF Symbol 风格镂空留白，确保 18pt 下层次分明）
            ctx.saveGState()
            ctx.addRect(rect)
            ctx.addPath(p2Halo)
            ctx.clip(using: .evenOdd)
            ctx.addPath(p1)
            ctx.setFillColor(NSColor.black.withAlphaComponent(0.92).cgColor)
            ctx.fillPath()
            ctx.restoreGState()

            // 中层筛片
            ctx.saveGState()
            ctx.addPath(p2)
            ctx.setFillColor(NSColor.black.withAlphaComponent(0.76).cgColor)
            ctx.fillPath()
            ctx.restoreGState()

            // 底部三节点 Wiki 图谱结晶
            let cSpout = CGPoint(x: 9.0 * s, y: 10.2 * s)
            let cLeft  = CGPoint(x: 4.1 * s, y: 12.8 * s)
            let cRight = CGPoint(x: 13.9 * s, y: 12.8 * s)
            let cBot   = CGPoint(x: 9.0 * s, y: 15.35 * s)

            ctx.saveGState()
            ctx.setStrokeColor(NSColor.black.withAlphaComponent(0.92).cgColor)
            ctx.setLineWidth(1.35 * s)
            ctx.setLineCap(.round)
            ctx.setLineJoin(.round)
            ctx.move(to: cLeft)
            ctx.addLine(to: cBot)
            ctx.addLine(to: cRight)
            ctx.move(to: cSpout)
            ctx.addLine(to: cBot)
            ctx.strokePath()

            ctx.setFillColor(NSColor.black.cgColor)
            for (pt, rad) in [(cLeft, 1.55 * s), (cRight, 1.55 * s), (cBot, 2.05 * s)] {
                ctx.fillEllipse(in: CGRect(x: pt.x - rad, y: pt.y - rad, width: rad * 2, height: rad * 2))
            }
            ctx.restoreGState()
            return true
        }
        img.isTemplate = true
        return img
    }()
}

private enum BrandGeometry {
    static func isometricCardPath(center: CGPoint, squareSize: CGFloat, cornerRadius: CGFloat, yScale: CGFloat) -> Path {
        let baseRect = CGRect(x: -squareSize / 2.0, y: -squareSize / 2.0, width: squareSize, height: squareSize)
        let basePath = RoundedRectangle(cornerRadius: cornerRadius, style: .continuous).path(in: baseRect)
        var t = CGAffineTransform.identity
        t = t.translatedBy(x: center.x, y: center.y)
        t = t.scaledBy(x: 1.0, y: yScale)
        t = t.rotated(by: .pi / 4.0)
        return basePath.applying(t)
    }
}
