import SwiftUI

struct HomeView: View {
    @EnvironmentObject private var settings: AppSettings
    @State private var counter: Int = 0
    @State private var showDetail = false

    private let features: [(String, String, String)] = [
        ("swift", "Swift + SwiftUI", "全部界面用 SwiftUI 声明式构建"),
        ("square.stack.3d.up", "页面切换", "首页与设置通过 TabView 切换"),
        ("checkmark.seal", "工程完整", "Info.plist / entitlements / AppIcon 齐备")
    ]

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 18) {
                    header
                    featureList
                    counterCard
                    Button {
                        showDetail = true
                    } label: {
                        Label("查看关于本应用", systemImage: "info.circle")
                            .frame(maxWidth: .infinity)
                    }
                    .buttonStyle(.borderedProminent)
                    .controlSize(.large)
                }
                .padding(20)
            }
            .background(Color(.systemGroupedBackground))
            .navigationTitle("首页")
            .navigationBarTitleDisplayMode(.large)
            .sheet(isPresented: $showDetail) {
                AboutSheet()
                    .presentationDetents([.medium])
            }
        }
    }

    private var header: some View {
        VStack(spacing: 10) {
            Image(systemName: "sparkles")
                .font(.system(size: 44, weight: .semibold))
                .foregroundStyle(.white)
                .frame(width: 84, height: 84)
                .background(
                    LinearGradient(colors: [Color(red: 0.04, green: 0.52, blue: 1.0),
                                            Color(red: 0.75, green: 0.35, blue: 0.95)],
                                   startPoint: .topLeading, endPoint: .bottomTrailing)
                )
                .clipShape(RoundedRectangle(cornerRadius: 20, style: .continuous))
                .shadow(color: .black.opacity(0.18), radius: 10, y: 6)

            Text("AI Studio Test")
                .font(.title.bold())
            Text("由 Xcode AI Studio 生成并检查的示例应用")
                .font(.subheadline)
                .foregroundStyle(.secondary)
                .multilineTextAlignment(.center)
            Text("你好，\(settings.userName)")
                .font(.footnote.weight(.medium))
                .padding(.horizontal, 12)
                .padding(.vertical, 5)
                .background(Color.accentColor.opacity(0.15), in: Capsule())
        }
        .frame(maxWidth: .infinity)
        .padding(.vertical, 22)
        .background(Color(.secondarySystemGroupedBackground), in: RoundedRectangle(cornerRadius: 18, style: .continuous))
    }

    private var featureList: some View {
        VStack(spacing: 0) {
            ForEach(Array(features.enumerated()), id: \.offset) { index, item in
                HStack(spacing: 14) {
                    Image(systemName: item.0)
                        .font(.system(size: 18, weight: .medium))
                        .foregroundStyle(.tint)
                        .frame(width: 30)
                    VStack(alignment: .leading, spacing: 2) {
                        Text(item.1).font(.body.weight(.semibold))
                        Text(item.2).font(.caption).foregroundStyle(.secondary)
                    }
                    Spacer()
                }
                .padding(.vertical, 12)
                .padding(.horizontal, 16)
                if index < features.count - 1 {
                    Divider().padding(.leading, 60)
                }
            }
        }
        .background(Color(.secondarySystemGroupedBackground), in: RoundedRectangle(cornerRadius: 18, style: .continuous))
    }

    private var counterCard: some View {
        VStack(spacing: 12) {
            Text("交互测试").font(.headline)
            Text("\(counter)")
                .font(.system(size: 44, weight: .bold, design: .rounded))
                .contentTransition(.numericText())
            HStack(spacing: 12) {
                Button("-1") { if counter > 0 { counter -= 1 } }
                    .buttonStyle(.bordered)
                Button("+1") { counter += 1 }
                    .buttonStyle(.borderedProminent)
            }
            Text("按钮点击会触发触感反馈（设置里可关闭）")
                .font(.caption2)
                .foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity)
        .padding(20)
        .background(Color(.secondarySystemGroupedBackground), in: RoundedRectangle(cornerRadius: 18, style: .continuous))
        .animation(.snappy, value: counter)
    }
}

struct AboutSheet: View {
    @Environment(\.dismiss) private var dismiss

    var body: some View {
        NavigationStack {
            VStack(spacing: 14) {
                Image(systemName: "sparkles")
                    .font(.system(size: 40))
                    .foregroundStyle(.tint)
                Text("AI Studio Test").font(.title2.bold())
                Text("Bundle ID: com.xas.aistudiotest")
                    .font(.footnote.monospaced())
                    .foregroundStyle(.secondary)
                Text("此工程由 Xcode AI Studio 通过 ide.* 接口生成：\n创建项目 → 写 Swift 代码 → 配置应用 → 检查 → 构建。")
                    .font(.footnote)
                    .multilineTextAlignment(.center)
                    .foregroundStyle(.secondary)
                    .padding(.horizontal)
                Spacer()
            }
            .padding(.top, 28)
            .toolbar {
                ToolbarItem(placement: .confirmationAction) {
                    Button("完成") { dismiss() }
                }
            }
        }
    }
}
