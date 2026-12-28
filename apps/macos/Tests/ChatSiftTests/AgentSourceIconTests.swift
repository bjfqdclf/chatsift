import CoreGraphics
import Testing
@testable import ChatSift

@Suite("Agent 厂商官方矢量图标")
struct AgentSourceIconTests {
    @Test func allSourcesHaveValidOfficialPaths() {
        for source in AgentSource.allCases {
            let path = AgentBrandPaths.path(for: source)
            let bounds = path.boundingRect
            #expect(!path.isEmpty, "\(source.rawValue) 路径为空")
            #expect(bounds.width > 12 && bounds.width <= 24.5, "\(source.rawValue) 宽度异常：\(bounds.width)")
            #expect(bounds.height > 12 && bounds.height <= 24.5, "\(source.rawValue) 高度异常：\(bounds.height)")
            #expect(bounds.minX >= -0.5 && bounds.maxX <= 24.5, "\(source.rawValue) X 越界：\(bounds)")
            #expect(bounds.minY >= -0.5 && bounds.maxY <= 24.5, "\(source.rawValue) Y 越界：\(bounds)")
        }
    }

    @Test func brandShapeScalesIntoTargetRect() {
        let rect = CGRect(x: 0, y: 0, width: 16, height: 16)
        for source in AgentSource.allCases {
            let scaled = AgentBrandShape(source: source).path(in: rect)
            let bounds = scaled.boundingRect
            #expect(!scaled.isEmpty, "\(source.rawValue) 缩放后路径为空")
            #expect(bounds.minX >= -0.5 && bounds.maxX <= 16.5, "\(source.rawValue) 缩放后 X 越界：\(bounds)")
            #expect(bounds.minY >= -0.5 && bounds.maxY <= 16.5, "\(source.rawValue) 缩放后 Y 越界：\(bounds)")
        }
    }
}
