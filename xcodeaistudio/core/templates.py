"""项目模板：7 种 iOS/iPadOS 模板，生成真实可编译的 Swift 源码与配套配置。"""
from __future__ import annotations

from typing import Dict, List, Tuple

from .project import Project, TEMPLATES

File = Tuple[str, str]  # (相对 source_dir 的路径, 内容)


def template_files(project: Project) -> List[File]:
    t = project.target
    name = project.app_display_name
    builder = {
        "swiftui-blank": _swiftui_blank,
        "uikit-app": _uikit,
        "ipad-app": _ipad,
        "iphone-app": _iphone,
        "universal-app": _universal,
        "webview-app": _webview,
        "local-tool": _local_tool,
    }.get(project.template)
    if builder is None:
        builder = _swiftui_blank
    return builder(t, name)


def template_plist_overrides(project: Project) -> Dict:
    if project.template == "uikit-app":
        return {
            "UIApplicationSceneManifest": {
                "UIApplicationSupportsMultipleScenes": False,
                "UISceneConfigurations": {
                    "UIWindowSceneSessionRoleApplication": [{
                        "UISceneConfigurationName": "Default Configuration",
                        "UISceneDelegateClassName": "$(PRODUCT_MODULE_NAME).SceneDelegate",
                    }]
                },
            },
            "UILaunchScreen": {"UIColorName": "LaunchBackground"},
        }
    return {}


# ---------------------------------------------------------------- SwiftUI 通用


def _app_swift(t: str) -> str:
    return f"""import SwiftUI

@main
struct {t}App: App {{
    var body: some Scene {{
        WindowGroup {{
            ContentView()
        }}
    }}
}}
"""


def _swiftui_blank(t: str, name: str) -> List[File]:
    return [
        ("App.swift", _app_swift(t)),
        ("ContentView.swift", f"""import SwiftUI

struct ContentView: View {{
    @State private var count: Int = 0

    var body: some View {{
        NavigationStack {{
            VStack(spacing: 24) {{
                Image(systemName: "swift")
                    .font(.system(size: 56, weight: .semibold))
                    .foregroundStyle(.tint)
                Text("{name}")
                    .font(.largeTitle.bold())
                Text("由 Xcode AI Studio 生成")
                    .font(.footnote)
                    .foregroundStyle(.secondary)
                Button("点我 +1（当前 \\(count)）") {{
                    count += 1
                }}
                .buttonStyle(.borderedProminent)
            }}
            .padding()
            .navigationTitle("首页")
        }}
    }}
}}

#Preview {{
    ContentView()
}}
"""),
    ]


def _uikit(t: str, name: str) -> List[File]:
    return [
        ("AppDelegate.swift", f"""import UIKit

@main
class AppDelegate: UIResponder, UIApplicationDelegate {{
    func application(_ application: UIApplication,
                     didFinishLaunchingWithOptions launchOptions: [UIApplication.LaunchOptionsKey: Any]?) -> Bool {{
        true
    }}

    func application(_ application: UIApplication,
                     configurationForConnecting connectingSceneSession: UISceneSession,
                     options: UIScene.ConnectionOptions) -> UISceneConfiguration {{
        UISceneConfiguration(name: "Default Configuration", sessionRole: connectingSceneSession.role)
    }}
}}
"""),
        ("SceneDelegate.swift", f"""import UIKit

class SceneDelegate: UIResponder, UIWindowSceneDelegate {{
    var window: UIWindow?

    func scene(_ scene: UIScene, willConnectTo session: UISceneSession,
               options connectionOptions: UIScene.ConnectionOptions) {{
        guard let windowScene = scene as? UIWindowScene else {{ return }}
        let window = UIWindow(windowScene: windowScene)
        window.rootViewController = UINavigationController(rootViewController: MainViewController())
        window.makeKeyAndVisible()
        self.window = window
    }}
}}
"""),
        ("MainViewController.swift", f"""import UIKit

final class MainViewController: UIViewController {{
    private let label = UILabel()

    override func viewDidLoad() {{
        super.viewDidLoad()
        title = "{name}"
        view.backgroundColor = .systemBackground

        label.text = "UIKit 模板已就绪"
        label.font = .preferredFont(forTextStyle: .title2)
        label.textAlignment = .center
        label.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(label)

        NSLayoutConstraint.activate([
            label.centerXAnchor.constraint(equalTo: view.centerXAnchor),
            label.centerYAnchor.constraint(equalTo: view.centerYAnchor),
        ])
    }}
}}
"""),
    ]


def _ipad(t: str, name: str) -> List[File]:
    return [
        ("App.swift", _app_swift(t)),
        ("ContentView.swift", f"""import SwiftUI

struct ContentView: View {{
    @State private var selection: Int? = 0
    private let items = ["概览", "素材库", "设置"]

    var body: some View {{
        NavigationSplitView {{
            List(items, id: \\.self, selection: $selection) {{ item in
                Text(item)
            }}
            .navigationTitle("{name}")
        }} detail: {{
            DetailView(title: items[max(selection ?? 0, 0)])
        }}
    }}
}}

struct DetailView: View {{
    let title: String

    var body: some View {{
        VStack(spacing: 16) {{
            Image(systemName: "ipad.and.iphone")
                .font(.system(size: 64))
                .foregroundStyle(.tint)
            Text(title).font(.title.bold())
            Text("iPad 分栏布局：左侧导航，右侧内容。")
                .foregroundStyle(.secondary)
        }}
        .frame(maxWidth: .infinity, maxHeight: .infinity)
        .background(Color(.secondarySystemBackground))
    }}
}}
"""),
    ]


def _iphone(t: str, name: str) -> List[File]:
    return [
        ("App.swift", _app_swift(t)),
        ("ContentView.swift", f"""import SwiftUI

struct ContentView: View {{
    @State private var items: [String] = ["第一条", "第二条"]
    @State private var draft: String = ""

    var body: some View {{
        NavigationStack {{
            List {{
                ForEach(items, id: \\.self) {{ item in
                    Text(item)
                }}
                .onDelete {{ indexSet in
                    items.remove(atOffsets: indexSet)
                }}
            }}
            .navigationTitle("{name}")
            .safeAreaInset(edge: .bottom) {{
                HStack {{
                    TextField("新增一条", text: $draft)
                        .textFieldStyle(.roundedBorder)
                    Button("添加") {{
                        guard !draft.isEmpty else {{ return }}
                        items.append(draft)
                        draft = ""
                    }}
                }}
                .padding()
                .background(.bar)
            }}
        }}
    }}
}}
"""),
    ]


def _universal(t: str, name: str) -> List[File]:
    return [
        ("App.swift", _app_swift(t)),
        ("ContentView.swift", f"""import SwiftUI

enum Tab: String, CaseIterable, Identifiable {{
    case home = "首页"
    case settings = "设置"

    var id: String {{ rawValue }}

    var icon: String {{
        switch self {{
        case .home: return "house.fill"
        case .settings: return "gearshape.fill"
        }}
    }}
}}

struct ContentView: View {{
    @State private var tab: Tab = .home

    var body: some View {{
        TabView(selection: $tab) {{
            HomeView()
                .tabItem {{ Label(Tab.home.rawValue, systemImage: Tab.home.icon) }}
                .tag(Tab.home)
            SettingsView()
                .tabItem {{ Label(Tab.settings.rawValue, systemImage: Tab.settings.icon) }}
                .tag(Tab.settings)
        }}
    }}
}}

struct HomeView: View {{
    var body: some View {{
        NavigationStack {{
            VStack(spacing: 20) {{
                Image(systemName: "rectangle.on.rectangle.angled")
                    .font(.system(size: 60))
                    .foregroundStyle(.tint)
                Text("{name}").font(.largeTitle.bold())
                Text("通用 iOS/iPadOS 双端模板").foregroundStyle(.secondary)
            }}
            .padding()
            .navigationTitle("首页")
        }}
    }}
}}

struct SettingsView: View {{
    @AppStorage("notificationsEnabled") private var notificationsEnabled = true

    var body: some View {{
        NavigationStack {{
            Form {{
                Section("通用") {{
                    Toggle("允许通知", isOn: $notificationsEnabled)
                }}
                Section("关于") {{
                    LabeledContent("版本", value: "1.0.0")
                }}
            }}
            .navigationTitle("设置")
        }}
    }}
}}
"""),
    ]


def _webview(t: str, name: str) -> List[File]:
    return [
        ("App.swift", _app_swift(t)),
        ("ContentView.swift", f"""import SwiftUI
import WebKit

struct WebView: UIViewRepresentable {{
    let url: URL
    @Binding var isLoading: Bool

    func makeCoordinator() -> Coordinator {{ Coordinator(self) }}

    func makeUIView(context: Context) -> WKWebView {{
        let view = WKWebView()
        view.navigationDelegate = context.coordinator
        view.load(URLRequest(url: url))
        return view
    }}

    func updateUIView(_ uiView: WKWebView, context: Context) {{ }}

    final class Coordinator: NSObject, WKNavigationDelegate {{
        private let parent: WebView

        init(_ parent: WebView) {{ self.parent = parent }}

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {{
            parent.isLoading = false
        }}
    }}
}}

struct ContentView: View {{
    @State private var isLoading = true
    @State private var reloadKey = UUID()
    private let home = URL(string: "https://www.apple.com.cn")!

    var body: some View {{
        NavigationStack {{
            ZStack {{
                WebView(url: home, isLoading: $isLoading).id(reloadKey)
                if isLoading {{ ProgressView() }}
            }}
            .navigationTitle("{name}")
            .toolbar {{
                Button {{
                    isLoading = true
                    reloadKey = UUID()
                }} label: {{ Image(systemName: "arrow.clockwise") }}
            }}
        }}
    }}
}}
"""),
    ]


def _local_tool(t: str, name: str) -> List[File]:
    return [
        ("App.swift", _app_swift(t)),
        ("ContentView.swift", f"""import SwiftUI

struct ContentView: View {{
    @State private var input: String = "1024"
    @State private var mode: UnitMode = .bytes

    private var result: String {{
        guard let value = Double(input) else {{ return "请输入数字" }}
        return mode.convert(value)
    }}

    var body: some View {{
        NavigationStack {{
            Form {{
                Section("输入") {{
                    TextField("数值", text: $input)
                        .keyboardType(.decimalPad)
                    Picker("换算类型", selection: $mode) {{
                        ForEach(UnitMode.allCases) {{ Text($0.title).tag($0) }}
                    }}
                }}
                Section("结果") {{
                    Text(result).font(.title2.monospacedDigit())
                }}
            }}
            .navigationTitle("{name}")
        }}
    }}
}}

enum UnitMode: String, CaseIterable, Identifiable {{
    case bytes, length, temperature

    var id: String {{ rawValue }}

    var title: String {{
        switch self {{
        case .bytes: return "KB → MB"
        case .length: return "米 → 英尺"
        case .temperature: return "°C → °F"
        }}
    }}

    func convert(_ v: Double) -> String {{
        switch self {{
        case .bytes: return String(format: "%.2f MB", v / 1024)
        case .length: return String(format: "%.2f ft", v * 3.28084)
        case .temperature: return String(format: "%.1f °F", v * 9 / 5 + 32)
        }}
    }}
}}
"""),
    ]
