import SwiftUI

/// 全局设置模型：用 @AppStorage 持久化，任何页面都能通过 environmentObject 读取。
final class AppSettings: ObservableObject {
    @AppStorage("useDarkAppearance") var useDarkAppearance: Bool = true {
        willSet { objectWillChange.send() }
    }
    @AppStorage("hapticsEnabled") var hapticsEnabled: Bool = true {
        willSet { objectWillChange.send() }
    }
    @AppStorage("launchCount") var launchCount: Int = 0 {
        willSet { objectWillChange.send() }
    }
    @AppStorage("userName") var userName: String = "AI 开发者" {
        willSet { objectWillChange.send() }
    }
}
