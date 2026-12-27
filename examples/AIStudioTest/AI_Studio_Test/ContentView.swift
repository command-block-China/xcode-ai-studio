import SwiftUI

enum AppTab: String, CaseIterable, Identifiable {
    case home = "首页"
    case settings = "设置"

    var id: String { rawValue }

    var systemImage: String {
        switch self {
        case .home: return "house.fill"
        case .settings: return "gearshape.fill"
        }
    }
}

struct ContentView: View {
    @State private var selection: AppTab = .home

    var body: some View {
        TabView(selection: $selection) {
            HomeView()
                .tabItem { Label(AppTab.home.rawValue, systemImage: AppTab.home.systemImage) }
                .tag(AppTab.home)

            SettingsView()
                .tabItem { Label(AppTab.settings.rawValue, systemImage: AppTab.settings.systemImage) }
                .tag(AppTab.settings)
        }
        .tint(.accentColor)
    }
}

#Preview {
    ContentView()
        .environmentObject(AppSettings())
}
