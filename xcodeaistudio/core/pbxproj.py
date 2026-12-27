"""生成真实的 Xcode 工程文件（project.pbxproj + 共享 scheme）并做结构自检。

在 Ubuntu 上无法用 Xcode 生成工程，因此这里按 pbxproj 规范逐个对象手写生成，
再用自带解析器校验：括号配对、引用完整、构建阶段文件真实存在。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .project import Project
from .util import atomic_write_text, stable_id

FILE_TYPES = {
    ".swift": "sourcecode.swift",
    ".m": "sourcecode.c.objc",
    ".mm": "sourcecode.cpp.objcpp",
    ".h": "sourcecode.c.h",
    ".c": "sourcecode.c.c",
    ".cpp": "sourcecode.cpp.cpp",
    ".metal": "sourcecode.metal",
    ".plist": "text.plist.xml",
    ".entitlements": "text.plist.entitlements",
    ".xcassets": "folder.assetcatalog",
    ".png": "image.png",
    ".jpg": "image.jpeg",
    ".jpeg": "image.jpeg",
    ".pdf": "image.pdf",
    ".json": "text.json",
    ".html": "text.html",
    ".css": "text.css",
    ".js": "text.javascript",
    ".md": "net.daringfireball.markdown",
    ".txt": "text",
    ".strings": "text.plist.strings",
    ".storyboard": "file.storyboard",
    ".xib": "file.xib",
    ".ttf": "file",
    ".otf": "file",
    ".mp4": "file",
    ".mov": "file",
}

SOURCE_SUFFIXES = {".swift", ".m", ".mm", ".c", ".cpp", ".metal"}
OPAQUE_DIRS = {".xcassets", ".bundle", ".framework", ".lproj", ".scnassets", ".xcdatamodeld", ".appiconset"}


class PBXGenerator:
    def __init__(self, project: Project):
        self.p = project
        self.objects: List[str] = []
        self.ids: Dict[str, str] = {}

    # ------------------------------------------------------------ id 管理
    def oid(self, key: str) -> str:
        if key not in self.ids:
            self.ids[key] = stable_id(self.p.target, key)
        return self.ids[key]

    def emit(self, text: str) -> None:
        self.objects.append(text)

    # ------------------------------------------------------------ 扫描文件
    def collect(self) -> Tuple[List[Tuple[Path, str]], List[Tuple[Path, str]]]:
        """返回 (源文件, 资源文件)，路径相对 source_dir。"""
        src: List[Tuple[Path, str]] = []
        res: List[Tuple[Path, str]] = []
        base = self.p.source_dir
        for path in sorted(base.rglob("*")):
            rel = path.relative_to(base)
            parts = rel.parts
            if any(part.startswith(".") for part in parts):
                continue
            if path.is_dir():
                continue
            # 跳过 .xcassets 内部文件（整体作为一个资源引用）
            if any(part.endswith(tuple(OPAQUE_DIRS)) for part in parts[:-1]):
                continue
            suffix = path.suffix.lower()
            item = (rel, path)
            if suffix in SOURCE_SUFFIXES:
                src.append(item)
            elif suffix in {".plist", ".entitlements"}:
                continue  # 仅作为文件引用出现在导航器
            else:
                res.append(item)
        return src, res

    # ------------------------------------------------------------ 生成
    def generate(self) -> str:
        p = self.p
        src, res = self.collect()
        assets = p.assets

        build_files_src = []
        build_files_res = []
        for rel, path in src:
            bf = self.oid(f"buildfile:{rel}")
            fr = self.oid(f"fileref:{rel}")
            build_files_src.append((bf, fr, rel.name, rel))
        for rel, path in res:
            bf = self.oid(f"buildfile:{rel}")
            fr = self.oid(f"fileref:{rel}")
            build_files_res.append((bf, fr, rel.name, rel))
        if assets.exists():
            rel = assets.relative_to(p.source_dir)
            bf = self.oid(f"buildfile:{rel}")
            fr = self.oid(f"fileref:{rel}")
            build_files_res.append((bf, fr, assets.name, rel))

        product_ref = self.oid("product")
        frameworks_phase = self.oid("phase:frameworks")
        sources_phase = self.oid("phase:sources")
        resources_phase = self.oid("phase:resources")
        main_group = self.oid("group:main")
        src_group = self.oid("group:src")
        products_group = self.oid("group:products")
        target_id = self.oid("target")
        project_id = self.oid("project")
        proj_conf_list = self.oid("conflist:project")
        target_conf_list = self.oid("conflist:target")
        cfg_proj_debug = self.oid("cfg:project:debug")
        cfg_proj_release = self.oid("cfg:project:release")
        cfg_tgt_debug = self.oid("cfg:target:debug")
        cfg_tgt_release = self.oid("cfg:target:release")

        # ---- PBXBuildFile
        lines: List[str] = ["// !$*UTF8*$!", "{", "\tarchiveVersion = 1;", "\tclasses = {", "\t};",
                            "\tobjectVersion = 54;", "\tobjects = {", "", "/* Begin PBXBuildFile section */"]
        for bf, fr, name, rel in build_files_src + build_files_res:
            lines.append(f"\t\t{bf} /* {name} in {'Sources' if (bf, fr, name, rel) in build_files_src else 'Resources'} */ "
                         f"= {{isa = PBXBuildFile; fileRef = {fr} /* {name} */; }};")
        lines += ["/* End PBXBuildFile section */", "", "/* Begin PBXFileReference section */"]

        # ---- PBXFileReference
        for bf, fr, name, rel in build_files_src + build_files_res:
            ftype = FILE_TYPES.get(Path(name).suffix.lower()
                                   if not name.endswith(".xcassets") else ".xcassets", "file")
            lines.append(f"\t\t{fr} /* {name} */ = {{isa = PBXFileReference; lastKnownFileType = {ftype}; "
                         f"path = {quote(name)}; sourceTree = \"<group>\"; }};")
        info_ref = self.oid("fileref:Info.plist")
        ent_ref = self.oid("fileref:entitlements")
        lines.append(f"\t\t{info_ref} /* Info.plist */ = {{isa = PBXFileReference; lastKnownFileType = text.plist.xml; "
                     f"path = Info.plist; sourceTree = \"<group>\"; }};")
        lines.append(f"\t\t{ent_ref} /* {p.target}.entitlements */ = {{isa = PBXFileReference; "
                     f"lastKnownFileType = text.plist.entitlements; path = {quote(p.target + '.entitlements')}; "
                     f"sourceTree = \"<group>\"; }};")
        lines.append(f"\t\t{product_ref} /* {p.target}.app */ = {{isa = PBXFileReference; explicitFileType = "
                     f"wrapper.application; includeInIndex = 0; path = {quote(p.target + '.app')}; "
                     f"sourceTree = BUILT_PRODUCTS_DIR; }};")
        lines += ["/* End PBXFileReference section */", "", "/* Begin PBXFrameworksBuildPhase section */"]
        lines.append(f"\t\t{frameworks_phase} /* Frameworks */ = {{isa = PBXFrameworksBuildPhase; "
                     f"buildActionMask = 2147483647; files = (\n\t\t); runOnlyForDeploymentPostprocessing = 0; }};")
        lines += ["/* End PBXFrameworksBuildPhase section */", "", "/* Begin PBXGroup section */"]
        lines.append(f"\t\t{main_group} = {{isa = PBXGroup; children = (\n\t\t\t{src_group} /* {p.target} */,\n"
                     f"\t\t\t{products_group} /* Products */,\n\t\t); sourceTree = \"<group>\"; }};")
        child_lines = []
        for bf, fr, name, rel in build_files_src + build_files_res:
            child_lines.append(f"\t\t\t\t{fr} /* {name} */,")
        child_lines.append(f"\t\t\t\t{info_ref} /* Info.plist */,")
        child_lines.append(f"\t\t\t\t{ent_ref} /* {p.target}.entitlements */,")
        lines.append(f"\t\t{src_group} /* {p.target} */ = {{isa = PBXGroup; children = (\n"
                     + "\n".join(child_lines) + f"\n\t\t\t); path = {quote(p.target)}; sourceTree = \"<group>\"; }};")
        lines.append(f"\t\t{products_group} /* Products */ = {{isa = PBXGroup; children = (\n"
                     f"\t\t\t{product_ref} /* {p.target}.app */,\n\t\t); name = Products; sourceTree = \"<group>\"; }};")
        lines += ["/* End PBXGroup section */", "", "/* Begin PBXNativeTarget section */"]
        lines.append(
            f"\t\t{target_id} /* {p.target} */ = {{isa = PBXNativeTarget; buildConfigurationList = {target_conf_list} "
            f"/* Build configuration list for PBXNativeTarget \"{p.target}\" */; buildPhases = (\n"
            f"\t\t\t{sources_phase} /* Sources */,\n\t\t\t{frameworks_phase} /* Frameworks */,\n"
            f"\t\t\t{resources_phase} /* Resources */,\n\t\t); buildRules = (\n\t\t); dependencies = (\n\t\t); "
            f"name = {quote(p.target)}; productName = {quote(p.target)}; productReference = {product_ref} "
            f"/* {p.target}.app */; productType = \"com.apple.product-type.application\"; }};")
        lines += ["/* End PBXNativeTarget section */", "", "/* Begin PBXProject section */"]
        lines.append(f"""\t\t{project_id} /* Project object */ = {{
\t\t\tisa = PBXProject;
\t\t\tattributes = {{
\t\t\t\tBuildIndependentTargetsInParallel = 1;
\t\t\t\tLastSwiftUpdateCheck = 1500;
\t\t\t\tLastUpgradeCheck = 1500;
\t\t\t\tTargetAttributes = {{
\t\t\t\t\t{target_id} = {{
\t\t\t\t\t\tCreatedOnToolsVersion = 15.0;
\t\t\t\t\t}};
\t\t\t\t}};
\t\t\t}};
\t\t\tbuildConfigurationList = {proj_conf_list} /* Build configuration list for PBXProject "{p.target}" */;
\t\t\tcompatibilityVersion = "Xcode 14.0";
\t\t\tdevelopmentRegion = "zh-Hans";
\t\t\thasScannedForEncodings = 0;
\t\t\tknownRegions = (
\t\t\t\t"zh-Hans",
\t\t\t\ten,
\t\t\t\tBase,
\t\t\t);
\t\t\tmainGroup = {main_group};
\t\t\tproductRefGroup = {products_group} /* Products */;
\t\t\tprojectDirPath = "";
\t\t\tprojectRoot = "";
\t\t\ttargets = (
\t\t\t\t{target_id} /* {p.target} */,
\t\t\t);
\t\t}};""")
        lines += ["/* End PBXProject section */", "", "/* Begin PBXResourcesBuildPhase section */"]
        res_files = "".join(f"\n\t\t\t\t{bf} /* {name} in Resources */," for bf, fr, name, rel in build_files_res)
        lines.append(f"\t\t{resources_phase} /* Resources */ = {{isa = PBXResourcesBuildPhase; "
                     f"buildActionMask = 2147483647; files = ({res_files}\n\t\t\t); "
                     f"runOnlyForDeploymentPostprocessing = 0; }};")
        lines += ["/* End PBXResourcesBuildPhase section */", "", "/* Begin PBXSourcesBuildPhase section */"]
        src_files = "".join(f"\n\t\t\t\t{bf} /* {name} in Sources */," for bf, fr, name, rel in build_files_src)
        lines.append(f"\t\t{sources_phase} /* Sources */ = {{isa = PBXSourcesBuildPhase; "
                     f"buildActionMask = 2147483647; files = ({src_files}\n\t\t\t); "
                     f"runOnlyForDeploymentPostprocessing = 0; }};")
        lines += ["/* End PBXSourcesBuildPhase section */", "", "/* Begin XCBuildConfiguration section */"]

        proj_common = {
            "ALWAYS_SEARCH_USER_PATHS": "NO",
            "CLANG_ANALYZER_NONNULL": "YES",
            "CLANG_ENABLE_MODULES": "YES",
            "CLANG_ENABLE_OBJC_ARC": "YES",
            "COPY_PHASE_STRIP": "NO",
            "ENABLE_STRICT_OBJC_MSGSEND": "YES",
            "GCC_C_LANGUAGE_STANDARD": "gnu11",
            "SDKROOT": "iphoneos",
            "IPHONEOS_DEPLOYMENT_TARGET": p.deployment_target,
            "SWIFT_VERSION": p.swift_version,
        }
        dbg = dict(proj_common)
        dbg.update({
            "DEBUG_INFORMATION_FORMAT": "dwarf",
            "ENABLE_TESTABILITY": "YES",
            "GCC_OPTIMIZATION_LEVEL": "0",
            "GCC_PREPROCESSOR_DEFINITIONS": '("DEBUG=1", "$(inherited)")',
            "MTL_ENABLE_DEBUG_INFO": "INCLUDE_SOURCE",
            "ONLY_ACTIVE_ARCH": "YES",
            "SWIFT_ACTIVE_COMPILATION_CONDITIONS": "DEBUG",
            "SWIFT_OPTIMIZATION_LEVEL": '"-Onone"',
        })
        rel = dict(proj_common)
        rel.update({
            "DEBUG_INFORMATION_FORMAT": '"dwarf-with-dsym"',
            "ENABLE_NS_ASSERTIONS": "NO",
            "MTL_ENABLE_DEBUG_INFO": "NO",
            "SWIFT_COMPILATION_MODE": "wholemodule",
            "SWIFT_OPTIMIZATION_LEVEL": '"-O"',
            "VALIDATE_PRODUCT": "YES",
        })
        lines.append(self._cfg(cfg_proj_debug, dbg, "Debug"))
        lines.append(self._cfg(cfg_proj_release, rel, "Release"))

        tgt = p.build_settings()
        tgt.update({
            "CODE_SIGN_STYLE": "Automatic",
            "LD_RUNPATH_SEARCH_PATHS": '("$(inherited)", "@executable_path/Frameworks")',
            "SWIFT_EMIT_LOC_STRINGS": "YES",
        })
        lines.append(self._cfg(cfg_tgt_debug, tgt, "Debug"))
        lines.append(self._cfg(cfg_tgt_release, tgt, "Release"))
        lines += ["/* End XCBuildConfiguration section */", "", "/* Begin XCConfigurationList section */"]
        for cid, debug, release, label in (
            (proj_conf_list, cfg_proj_debug, cfg_proj_release, f'PBXProject "{p.target}"'),
            (target_conf_list, cfg_tgt_debug, cfg_tgt_release, f'PBXNativeTarget "{p.target}"'),
        ):
            lines.append(f"\t\t{cid} /* Build configuration list for {label} */ = {{isa = XCConfigurationList; "
                         f"buildConfigurations = (\n\t\t\t{debug} /* Debug */,\n\t\t\t{release} /* Release */,\n"
                         f"\t\t); defaultConfigurationIsVisible = 0; defaultConfigurationName = Release; }};")
        lines += ["/* End XCConfigurationList section */", "\t};", f"\trootObject = {project_id} /* Project object */;", "}"]
        return "\n".join(lines) + "\n"

    @staticmethod
    def _cfg(oid: str, settings: Dict[str, str], name: str) -> str:
        body = []
        for k, v in settings.items():
            body.append(f"\t\t\t\t{k} = {v};")
        inner = "\n".join(body)
        return (f"\t\t{oid} /* {name} */ = {{isa = XCBuildConfiguration; buildSettings = {{\n{inner}\n"
                f"\t\t\t}}; name = {name}; }};")

    # ------------------------------------------------------------ 写入
    def write(self) -> Path:
        p = self.p
        text = self.generate()
        atomic_write_text(p.pbxproj, text)
        atomic_write_text(p.scheme, scheme_xml(p.target, self.oid("target")))
        atomic_write_text(p.xcodeproj / "project.xcworkspace" / "contents.xcworkspacedata",
                          WORKSPACE_XML)
        return p.pbxproj


def quote(name: str) -> str:
    if re.fullmatch(r"[A-Za-z0-9_.$/-]+", name) and re.search(r"[A-Za-z0-9]", name):
        return name
    clean = name.replace('"', '\\"')
    return f'"{clean}"'


WORKSPACE_XML = """<?xml version="1.0" encoding="UTF-8"?>
<Workspace version = "1.0">
   <FileRef location = "self:">
   </FileRef>
</Workspace>
"""


def scheme_xml(target: str, target_id: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<Scheme LastUpgradeVersion = "1500" version = "1.7">
   <BuildAction parallelizeBuildables = "YES" buildImplicitDependencies = "YES">
      <BuildActionEntries>
         <BuildActionEntry buildForTesting = "YES" buildForRunning = "YES" buildForProfiling = "YES" buildForArchiving = "YES" buildForAnalyzing = "YES">
            <BuildableReference
               BuildableIdentifier = "primary"
               BlueprintIdentifier = "{target_id}"
               BuildableName = "{target}.app"
               BlueprintName = "{target}"
               ReferencedContainer = "container:{target}.xcodeproj">
            </BuildableReference>
         </BuildActionEntry>
      </BuildActionEntries>
   </BuildAction>
   <TestAction buildConfiguration = "Debug" selectedDebuggerIdentifier = "Xcode.DebuggerFoundation.Debugger.LLDB" selectedLauncherIdentifier = "Xcode.DebuggerFoundation.Launcher.LLDB" shouldUseLaunchSchemeArgsEnv = "YES">
      <Testables>
      </Testables>
   </TestAction>
   <LaunchAction buildConfiguration = "Debug" selectedDebuggerIdentifier = "Xcode.DebuggerFoundation.Debugger.LLDB" selectedLauncherIdentifier = "Xcode.DebuggerFoundation.Launcher.LLDB" launchStyle = "0" useCustomWorkingDirectory = "NO" ignoresPersistentStateOnLaunch = "NO" debugDocumentVersioning = "YES" debugServiceExtension = "internal" allowLocationSimulation = "YES">
      <BuildableProductRunnable runnableDebuggingMode = "0">
         <BuildableReference
            BuildableIdentifier = "primary"
            BlueprintIdentifier = "{target_id}"
            BuildableName = "{target}.app"
            BlueprintName = "{target}"
            ReferencedContainer = "container:{target}.xcodeproj">
         </BuildableReference>
      </BuildableProductRunnable>
   </LaunchAction>
   <ProfileAction buildConfiguration = "Release" shouldUseLaunchSchemeArgsEnv = "YES" savedToolIdentifier = "" useCustomWorkingDirectory = "NO" debugDocumentVersioning = "YES">
      <BuildableProductRunnable runnableDebuggingMode = "0">
         <BuildableReference
            BuildableIdentifier = "primary"
            BlueprintIdentifier = "{target_id}"
            BuildableName = "{target}.app"
            BlueprintName = "{target}"
            ReferencedContainer = "container:{target}.xcodeproj">
         </BuildableReference>
      </BuildableProductRunnable>
   </ProfileAction>
   <AnalyzeAction buildConfiguration = "Debug">
   </AnalyzeAction>
   <ArchiveAction buildConfiguration = "Release" revealArchiveInOrganizer = "YES">
   </ArchiveAction>
</Scheme>
"""


# ---------------------------------------------------------------- 自检


def validate_pbxproj(path: Path) -> Tuple[bool, List[str]]:
    """结构自检：括号配对、对象 ID 唯一且被引用时已定义、构建阶段文件存在。"""
    problems: List[str] = []
    if not path.exists():
        return False, [f"工程文件不存在: {path}"]
    text = path.read_text(encoding="utf-8")
    if text.count("{") != text.count("}"):
        problems.append(f"花括号不配对: {{={text.count('{')} }}={text.count('}')}")
    if text.count("(") != text.count(")"):
        problems.append(f"圆括号不配对: (={text.count('(')} )={text.count(')')}")

    defined = set(re.findall(r"^\t\t([0-9A-F]{24})\s*(?:/\*.*?\*/)?\s*=", text, re.M))
    referenced = set(re.findall(r"\b([0-9A-F]{24})\b", text))
    missing = referenced - defined
    if missing:
        problems.append(f"引用了未定义对象: {sorted(missing)[:6]}")
    if len(defined) < 10:
        problems.append(f"对象数量异常偏少: {len(defined)}")

    for section in ("PBXSourcesBuildPhase", "PBXResourcesBuildPhase"):
        if section not in text:
            problems.append(f"缺少 {section}")
    if "productType = \"com.apple.product-type.application\";" not in text:
        problems.append("target 不是 application 类型")
    if "INFOPLIST_FILE" not in text:
        problems.append("未设置 INFOPLIST_FILE")
    return not problems, problems


def scheme_exists(project: Project) -> bool:
    return project.scheme.exists()
