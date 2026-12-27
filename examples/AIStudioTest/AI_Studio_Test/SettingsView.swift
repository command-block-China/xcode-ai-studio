import SwiftUI

struct SettingsView: View {
    @EnvironmentObject private var settings: AppSettings

    var body: some View {
        NavigationStack {
            Form {
                Section("外观") {
                    Toggle("深色外观", isOn: Binding(
                        get: { settings.useDarkAppearance },
                        set: { settings.useDarkAppearance = $0 }
                    ))
                }

                Section("交互") {
                    Toggle("触感反馈", isOn: Binding(
                        get: { settings.hapticsEnabled },
                        set: { settings.hapticsEnabled = $0 }
                    ))
                }

                Section("个人信息") {
                    TextField("你的名字", text: Binding(
                        get: { settings.userName },
                        set: { settings.userName = $0 }
                    ))
                }

                Section("关于") {
                    LabeledContent("应用名称", value: "AI Studio Test")
                    LabeledContent("版本", value: versionString)
                    LabeledContent("Bundle ID", value: "com.xas.aistudiotest")
                    LabeledContent("最低系统", value: "iOS 16.0")
                }

                Section {
                    HStack {
                        Spacer()
                        Text("Made with Xcode AI Studio")
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                        Spacer()
                    }
                }
            }
            .navigationTitle("设置")
        }
    }

    private var versionString: String {
        let info = Bundle.main.infoDictionary
        let short = info?["CFBundleShortVersionString"] as? String ?? "1.0.0"
        let build = info?["CFBundleVersion"] as? String ?? "1"
        return "\(short) (\(build))"
    }
}

#Preview {
    SettingsView()
        .environmentObject(AppSettings())
}
