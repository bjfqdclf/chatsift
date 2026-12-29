import AppKit
import SwiftUI
import Testing

@testable import ChatSift

@Suite("页面顶部胶囊分段切换")
@MainActor
struct CapsuleTabPickerTests {
    @Test func activityAndDoctorTabsHaveTitlesAndSymbols() {
        for tab in ActivityTab.allCases {
            #expect(!tab.title.isEmpty)
            #expect(!tab.symbol.isEmpty)
        }
        for tab in DoctorTab.allCases {
            #expect(!tab.title.isEmpty)
            #expect(!tab.symbol.isEmpty)
        }
    }

    @Test func rendersCompactSymmetricCapsuleForActivityTabs() {
        let picker = CapsuleTabPicker(
            selection: .constant(ActivityTab.runs),
            options: ActivityTab.allCases,
            accessibilityLabel: "活动页内容",
            title: \.title,
            symbol: \.symbol
        )
        let hosting = NSHostingView(rootView: picker)
        let size = hosting.fittingSize
        #expect(size.width >= 210 && size.width <= 270, "活动页胶囊宽度异常：\(size.width)")
        #expect(size.height >= 30 && size.height <= 42, "活动页胶囊高度异常：\(size.height)")
    }

    @Test func rendersCompactSymmetricCapsuleForDoctorTabs() {
        let picker = CapsuleTabPicker(
            selection: .constant(DoctorTab.checks),
            options: DoctorTab.allCases,
            accessibilityLabel: "体检内容",
            title: \.title,
            symbol: \.symbol,
            dotColor: { $0 == .wiki ? Color.accentColor : nil }
        )
        let hosting = NSHostingView(rootView: picker)
        let size = hosting.fittingSize
        #expect(size.width >= 210 && size.width <= 290, "体检页胶囊宽度异常：\(size.width)")
        #expect(size.height >= 30 && size.height <= 42, "体检页胶囊高度异常：\(size.height)")
    }
}
