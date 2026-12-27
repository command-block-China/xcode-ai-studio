import SwiftUI

@main
struct AIStudioTestApp: App {
    @StateObject private var settings = AppSettings()

    var body: some Scene {
        WindowGroup {
            ContentView()
                .environmentObject(settings)
                .preferredColorScheme(settings.useDarkAppearance ? .dark : nil)
        }
    }
}
