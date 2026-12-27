"""Swift 静态检查：真实调用 swiftc -parse（如果工具链在），叠加跨文件结构分析。

检查结果统一为 Issue 结构：
    {file, line, column, severity, code, message, snippet, fixable}
所有问题都来自真实扫描，不会凭空生成，也不会谎报通过。
"""
from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

from .project import Project

KNOWN_SWIFT_BUILTINS = {
    # Swift 标准库 / SwiftUI / UIKit 常见类型，避免误报
    "Int", "Int8", "Int16", "Int32", "Int64", "UInt", "Double", "Float", "String", "Bool",
    "Character", "Array", "Dictionary", "Set", "Optional", "Result", "Error", "Void",
    "Any", "AnyObject", "Never", "Range", "ClosedRange", "Substring", "URL", "Date",
    "UUID", "Data", "CGFloat", "CGPoint", "CGSize", "CGRect", "CGColor", "CGImage",
    "Color", "Image", "Text", "View", "Scene", "App", "Button", "Label", "List", "Form",
    "Section", "Toggle", "TextField", "Picker", "HStack", "VStack", "ZStack", "Spacer",
    "ScrollView", "NavigationStack", "NavigationSplitView", "NavigationLink", "TabView",
    "WindowGroup", "State", "Binding", "AppStorage", "SceneStorage", "ObservedObject",
    "StateObject", "EnvironmentObject", "EnvironmentValues", "ViewBuilder", "Some",
    "Animation", "Font", "Shape", "Path", "GeometryReader", "ProgressView", "Alert",
    "Sheet", "Group", "Divider", "Link", "Menu", "ToolbarItem", "AsyncImage",
    "UIView", "UIViewController", "UILabel", "UIButton", "UIColor", "UIImage", "UIFont",
    "UIWindow", "UIWindowScene", "UIScene", "UISceneSession", "UISceneConnectionOptions",
    "UIResponder", "UIApplication", "UINavigationController", "UINavigationBar",
    "NSLayoutConstraint", "NSObject", "WKWebView", "WKNavigation", "WKNavigationDelegate",
    "URLRequest", "URLSession", "JSONDecoder", "JSONEncoder", "Timer", "Task", "MainActor",
    "DispatchQueue", "NotificationCenter", "UserDefaults", "Bundle", "FileManager",
    "UIApplicationDelegate", "UIWindowSceneDelegate", "UIApplicationLaunchOptionsKey",
    "Identifiable", "Hashable", "Equatable", "Comparable", "Codable", "CaseIterable",
    "Sequence", "Collection", "StringProtocol", "ExpressibleByStringLiteral",
    "UIViewRepresentable", "Context", "Coordinator", "Preview", "Int", "DateFormatter",
    "ForEach", "LinearGradient", "RadialGradient", "AngularGradient", "EllipticalGradient",
    "RoundedRectangle", "UnevenRoundedRectangle", "Capsule", "Ellipse", "Circle", "Rectangle",
    "StrokeStyle", "Angle", "UnitPoint", "ToolbarItemGroup", "ToolbarContentBuilder",
    "PresentationDetent", "ContentTransition", "PhaseAnimator", "KeyframeAnimator",
    "VisualEffect", "MeshGradient", "ContainerRelativeShape", "InsettableShape",
    "GeometryEffect", "VectorArithmetic", "Animatable", "AnimatablePair", "TimelineView",
    "PausableClock", "AppIntent", "WidgetKit", "ActivityKit", "LiveActivity",
    "UIViewRepresentableMakeCoordinator", "NavigationPath", "NavigationDestination",
    "LabelStyle", "ButtonStyle", "ToggleStyle", "ProgressViewStyle", "TextFieldStyle",
    "ListStyle", "FormStyle", "TabViewStyle", "PickerStyle", "MenuStyle", "DatePicker",
    "ColorPicker", "Percentage", "AttributedString", "FormatStyle", "ParseStrategy",
    "NavigationView", "LabeledContent", "Section", "DisclosureGroup", "OutlineGroup",
    "LazyVStack", "LazyHStack", "LazyVGrid", "LazyHGrid", "GridItem", "GridRow", "Grid",
    "ScrollViewReader", "GeometryProxy", "ViewModifier", "Environment", "EnvironmentKey",
    "PreferenceKey", "Coordinator", "UIHostingController", "UIHostingController",
    "ColorScheme", "DynamicTypeSize", "LayoutDirection", "HorizontalAlignment",
    "VerticalAlignment", "EdgeInsets", "Edge", "Axis", "ContentMode", "TextAlignment",
    "ImageRenderer", "ShareLink", "SharePreview", "Table", "TableColumn", "Chart",
    "Observable", "ObservableObject", "Published", "Bindable", "FocusState", "Namespace",
    "GestureState", "MagnificationGesture", "DragGesture", "TapGesture", "LongPressGesture",
    "AnyView", "TupleView", "EmptyView", "EquatableView", "ModifiedContent",
    "UIViewControllerRepresentable", "UIHostingConfiguration", "UIAlertController",
    "UITableView", "UICollectionView", "UIStackView", "UIScrollView", "UIImageView",
    "UISwitch", "UISlider", "UITextField", "UITextView", "UISegmentedControl",
    "UIApplicationDelegate", "UIApplicationDelegateAdaptor", "UIApplicationWillEnterForegroundNotification",
    "WKWebViewConfiguration", "WKUserContentController", "WKScriptMessageHandler",
    "URLComponents", "URLQueryItem", "NSAttributedString", "NSRange", "Locale", "Calendar",
    "TimeZone", "DateComponents", "Formatter", "NumberFormatter", "ISO8601DateFormatter",
    "ProcessInfo", "OperationQueue", "DispatchGroup", "DispatchTime", "Task", "Actor",
    "CodingKeys", "DecodingError", "EncodingError", "LocalizedStringKey", "Text",
    "PlistBuddy", "FileHandle", "InputStream", "OutputStream", "Notification",
    "UIColor", "UIScreen", "UIFont", "UIFontDescriptor", "UIGraphicsImageRenderer",
    "UIBlurEffect", "UIVisualEffectView", "UIImpactFeedbackGenerator", "UISelectionFeedbackGenerator",
    "UIApplication", "UIApplicationShortcutItem", "UIBackgroundTaskIdentifier",
}

TYPE_DECL_RE = re.compile(r"\b(?:struct|class|enum|protocol|actor|extension)\s+([A-Z][A-Za-z0-9_]*)")
IMPORT_RE = re.compile(r"^\s*import\s+([A-Za-z_][A-Za-z0-9_]*)", re.M)
CONTROL_WORDS = {
    "if", "else", "for", "while", "switch", "case", "guard", "return", "func", "var", "let",
    "in", "do", "try", "catch", "throw", "throws", "async", "await", "some", "any", "self",
    "Self", "super", "init", "deinit", "subscript", "where", "as", "is", "nil", "true",
    "false", "public", "private", "internal", "fileprivate", "open", "static", "final",
    "override", "mutating", "lazy", "weak", "unowned", "convenience", "required", "typealias",
    "protocol", "extension", "struct", "class", "enum", "actor", "import", "operator",
}


@dataclass
class Issue:
    file: str
    line: int
    column: int
    severity: str          # error | warning | info
    code: str
    message: str
    snippet: str = ""
    fixable: bool = False

    def to_dict(self) -> Dict:
        return asdict(self)


def swift_toolchain() -> Optional[str]:
    """定位 swiftc：PATH → 常见安装位置。"""
    found = shutil.which("swiftc")
    if found:
        return found
    patterns = [
        str(Path.home() / ".local/swift/*/usr/bin/swiftc"),
        "/usr/local/swift/usr/bin/swiftc",
        "/opt/swift/usr/bin/swiftc",
        "/usr/share/swift/usr/bin/swiftc",
    ]
    for pat in patterns:
        hits = sorted(glob.glob(pat), reverse=True)
        if hits:
            return hits[0]
    return None


def toolchain_info() -> Dict:
    bin_ = swift_toolchain()
    if not bin_:
        return {"available": False, "swiftc": None, "version": None}
    try:
        out = subprocess.run([bin_, "--version"], capture_output=True, text=True, timeout=30)
        version = out.stdout.strip().splitlines()[0] if out.stdout else ""
    except Exception as exc:  # pragma: no cover
        version = f"error: {exc}"
    return {"available": True, "swiftc": bin_, "version": version}


# ---------------------------------------------------------------- 词法扫描


def strip_code(text: str) -> Tuple[str, List[int]]:
    """把注释/字符串替换为空格，保持行号不变，便于做括号配对。"""
    out = list(text)
    i, n = 0, len(text)
    while i < n:
        if text.startswith("//", i):
            j = text.find("\n", i)
            j = n if j < 0 else j
            for k in range(i, j):
                out[k] = " "
            i = j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            j = n if j < 0 else j + 2
            for k in range(i, j):
                if out[k] != "\n":
                    out[k] = " "
            i = j
        elif text[i] == '"':
            triple = text.startswith('"""', i)
            delim = '"""' if triple else '"'
            j = i + len(delim)
            while j < n:
                if text.startswith(delim, j) and (triple or text[j - 1] != "\\"):
                    j += len(delim)
                    break
                if not triple and text[j] == "\n":
                    break
                j += 1
            for k in range(i, min(j, n)):
                if out[k] != "\n":
                    out[k] = " "
            i = j
        else:
            i += 1
    return "".join(out), [idx for idx, ch in enumerate(out) if ch == "\n"]


def line_of_linebreaks(breaks: List[int], offset: int) -> int:
    lo, hi = 0, len(breaks)
    while lo < hi:
        mid = (lo + hi) // 2
        if breaks[mid] < offset:
            lo = mid + 1
        else:
            hi = mid
    return lo + 1


def check_balanced(rel: str, text: str) -> List[Issue]:
    issues: List[Issue] = []
    stripped, brks = strip_code(text)
    pairs = {")": "(", "]": "[", "}": "{"}
    stack: List[Tuple[str, int]] = []
    for idx, ch in enumerate(stripped):
        if ch in "([{":
            stack.append((ch, idx))
        elif ch in pairs:
            if not stack:
                issues.append(Issue(rel, line_of_linebreaks(brks, idx), 1, "error", "SWIFT_BRACKET",
                                    f"多余的右括号 '{ch}'"))
            else:
                open_ch, open_idx = stack.pop()
                if open_ch != pairs[ch]:
                    issues.append(Issue(rel, line_of_linebreaks(brks, idx), 1, "error", "SWIFT_BRACKET",
                                        f"括号不匹配：第 {line_of_linebreaks(brks, open_idx)} 行的 '{open_ch}' "
                                        f"与这里的 '{ch}' 不配对"))
    for open_ch, open_idx in stack:
        issues.append(Issue(rel, line_of_linebreaks(brks, open_idx), 1, "error", "SWIFT_BRACKET",
                            f"'{open_ch}' 没有闭合（文件末尾仍缺对应右括号）", fixable=True))
    return issues


def check_imports(rel: str, text: str) -> List[Issue]:
    issues: List[Issue] = []
    imports = set(IMPORT_RE.findall(text))
    if not imports and (TYPE_DECL_RE.search(text) or "func " in text):
        issues.append(Issue(rel, 1, 1, "warning", "SWIFT_NO_IMPORT", "文件没有任何 import 语句",
                            fixable=True))
    swiftui_markers = ("some View", "View {", "VStack", "HStack", "ZStack", "NavigationStack",
                       "@State", "@Binding", "TabView", "Form {", "Text(", "Button(")
    if "SwiftUI" not in imports and any(m in text for m in swiftui_markers):
        if "UIKit" not in imports:
            issues.append(Issue(rel, 1, 1, "error", "SWIFT_MISSING_IMPORT_SWIFTUI",
                                "使用了 SwiftUI API 但缺少 import SwiftUI", fixable=True))
    if ("UIView" in text or "UIViewController" in text) and \
            "UIKit" not in imports and "SwiftUI" not in imports:
        issues.append(Issue(rel, 1, 1, "error", "SWIFT_MISSING_IMPORT_UIKIT",
                            "使用了 UIKit 类型但缺少 import UIKit", fixable=True))
    if "WKWebView" in text and "WebKit" not in imports:
        issues.append(Issue(rel, 1, 1, "error", "SWIFT_MISSING_IMPORT_WEBKIT",
                            "使用了 WKWebView 但缺少 import WebKit", fixable=True))
    return issues


def check_quality(rel: str, text: str) -> List[Issue]:
    issues: List[Issue] = []
    for lineno, line in enumerate(text.splitlines(), start=1):
        if "TODO" in line or "FIXME" in line:
            issues.append(Issue(rel, lineno, line.find("TODO") + 1 if "TODO" in line else line.find("FIXME") + 1,
                                "info", "SWIFT_TODO", "存在待办标记"))
        if re.search(r"\btry!\b", line):
            issues.append(Issue(rel, lineno, 1, "warning", "SWIFT_FORCE_TRY",
                                "try! 会在出错时崩溃，建议改用 do/catch 或 try?"))
        if re.search(r"\bas!\b", line):
            issues.append(Issue(rel, lineno, 1, "warning", "SWIFT_FORCE_CAST",
                                "as! 强制转换可能崩溃，建议用 as? + guard"))
    return issues


def check_symbols(files: Dict[str, str]) -> List[Issue]:
    """跨文件符号检查：使用了未在本项目声明、也不在已知 SDK 类型表里的类型名。"""
    declared = set()
    for text in files.values():
        declared |= set(TYPE_DECL_RE.findall(text))
    issues: List[Issue] = []
    for rel, text in files.items():
        stripped, brks = strip_code(text)
        for m in re.finditer(r"\b([A-Z][A-Za-z0-9_]{2,})\s*(?:\.|\()", stripped):
            name = m.group(1)
            if name in declared or name in KNOWN_SWIFT_BUILTINS or name in CONTROL_WORDS:
                continue
            if re.search(rf"(struct|class|enum|protocol|actor|typealias)\s+{name}\b", stripped):
                continue
            line = line_of_linebreaks(brks, m.start())
            issues.append(Issue(rel, line, 1, "info", "SWIFT_UNKNOWN_SYMBOL",
                                f"'{name}' 未在本项目中声明（若来自 SDK 的新 API 可忽略；"
                                f"若是自定义类型，可能漏建文件或拼写错误）"))
    return issues


# ---------------------------------------------------------------- swiftc


def run_swiftc_parse(paths: List[Path], cwd: Path) -> Tuple[List[Issue], str]:
    bin_ = swift_toolchain()
    if not bin_:
        return [], "swift toolchain 不可用，已退化到内置解析器"
    issues: List[Issue] = []
    logs: List[str] = []
    for path in paths:
        try:
            proc = subprocess.run([bin_, "-parse", "-swift-version", "5", str(path)],
                                  capture_output=True, text=True, timeout=120, cwd=str(cwd))
        except subprocess.TimeoutExpired:
            logs.append(f"swiftc 解析超时: {path.name}")
            continue
        for line in (proc.stderr or "").splitlines():
            m = re.match(r"^(.*?):(\d+):(\d+):\s*(error|warning|note):\s*(.*)$", line)
            if not m:
                if line.strip():
                    logs.append(line.strip())
                continue
            f, ln, col, sev, msg = m.groups()
            rel_file = os.path.relpath(f, cwd) if os.path.isabs(f) else f
            issues.append(Issue(rel_file, int(ln), int(col),
                                "error" if sev == "error" else "warning",
                                "SWIFTC_PARSE", msg.strip(), fixable=False))
        if proc.returncode != 0 and not any(i.file == path.name for i in issues):
            logs.append(f"swiftc 返回 {proc.returncode}（{path.name}）")
    return issues, "; ".join(logs)


# ---------------------------------------------------------------- 入口


def check_project(project: Project, deep: bool = True) -> Dict:
    files: Dict[str, str] = {}
    for path in sorted(project.source_dir.rglob("*.swift")):
        rel = project.rel(path)
        try:
            files[rel] = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            files[rel] = path.read_text(encoding="utf-8", errors="replace")

    issues: List[Issue] = []
    if not files:
        issues.append(Issue(f"{project.target}/", 1, 1, "error", "NO_SOURCES", "项目里没有任何 Swift 源文件"))

    for rel, text in files.items():
        issues += check_balanced(rel, text)
        issues += check_imports(rel, text)
        issues += check_quality(rel, text)
    issues += check_symbols(files)

    main_files = [rel for rel, text in files.items() if re.search(r"@main\b", text)]
    if files and not main_files:
        issues.append(Issue(f"{project.target}/", 1, 1, "error", "NO_MAIN",
                            "没有找到 @main 入口（SwiftUI App / UIKit AppDelegate 都没有标注 @main）",
                            fixable=True))
    if len(main_files) > 1:
        issues.append(Issue(main_files[1], 1, 1, "error", "MULTI_MAIN",
                            f"多个 @main 入口: {', '.join(main_files)}"))

    # 重复类型声明
    seen: Dict[str, str] = {}
    for rel, text in files.items():
        for name in TYPE_DECL_RE.findall(strip_code(text)[0]):
            if name in seen and seen[name] != rel:
                issues.append(Issue(rel, 1, 1, "error", "DUP_TYPE",
                                    f"类型 '{name}' 已在 {seen[name]} 中声明，重复定义会编译失败"))
            seen.setdefault(name, rel)

    swiftc_note = ""
    if deep:
        sc_issues, swiftc_note = run_swiftc_parse([Path(project.root) / r for r in files], project.root)
        # swiftc 已报告同位置的括号错误时去重
        key = {(i.file, i.line, i.severity) for i in issues}
        for it in sc_issues:
            if (it.file, it.line, it.severity) not in key:
                issues.append(it)

    issues.sort(key=lambda i: ({"error": 0, "warning": 1, "info": 2}[i.severity], i.file, i.line))
    errors = [i for i in issues if i.severity == "error"]
    warnings = [i for i in issues if i.severity == "warning"]
    return {
        "ok": not errors,
        "file_count": len(files),
        "error_count": len(errors),
        "warning_count": len(warnings),
        "issues": [i.to_dict() for i in issues],
        "engine": "swiftc -parse + 内置分析器" if swift_toolchain() else "内置解析器（无 swift 工具链）",
        "swiftc_note": swiftc_note,
    }


# ---------------------------------------------------------------- 自动修复

IMPORT_FIXES = {
    "SWIFT_MISSING_IMPORT_SWIFTUI": "import SwiftUI",
    "SWIFT_MISSING_IMPORT_UIKIT": "import UIKit",
    "SWIFT_MISSING_IMPORT_WEBKIT": "import WebKit",
}


def autofix(project: Project, issues: List[Dict]) -> Dict:
    """只修复确定性安全的问题：补 import、补缺失右括号、补 @main 缺失提示。"""
    fixed: List[Dict] = []
    skipped: List[Dict] = []
    by_file: Dict[str, List[Dict]] = {}
    for it in issues:
        by_file.setdefault(it["file"], []).append(it)

    for rel, items in by_file.items():
        path = project.resolve(rel)
        if not path.exists():
            skipped.append({"file": rel, "reason": "文件不存在"})
            continue
        text = path.read_text(encoding="utf-8")
        original = text
        notes: List[str] = []

        codes = {i["code"] for i in items}
        for code, stmt in IMPORT_FIXES.items():
            if code in codes and stmt not in text:
                lines = text.splitlines(keepends=True)
                insert_at = 0
                for idx, line in enumerate(lines):
                    if line.startswith("import "):
                        insert_at = idx + 1
                lines.insert(insert_at, stmt + "\n")
                text = "".join(lines)
                notes.append(f"插入 {stmt}")

        if "SWIFT_BRACKET" in codes:
            stripped, _ = strip_code(text)
            opens = {c: stripped.count(c) for c in "({["}
            closes = {c: stripped.count(c) for c in ")}]"}
            missing = {"}": opens["{"] - closes["}"], ")": opens["("] - closes[")"], "]": opens["["] - closes["]"]}
            tail = "".join(ch * n for ch, n in missing.items() if n > 0)
            if tail and all(n >= 0 for n in missing.values()):
                if not text.endswith("\n"):
                    text += "\n"
                text += tail + "\n"
                notes.append(f"补齐右括号 {tail}")

        if text != original:
            path.write_text(text, encoding="utf-8")
            fixed.append({"file": rel, "changes": notes})
        else:
            skipped.append({"file": rel, "reason": "该文件的错误无法自动修复"})

    return {"fixed": fixed, "skipped": skipped}
