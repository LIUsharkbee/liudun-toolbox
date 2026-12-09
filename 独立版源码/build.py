# -*- coding: utf-8 -*-
"""把 pyRevit 扩展打包成独立 Revit 插件（C# 外壳 + 内嵌 IronPython）。

用法：python build.py
输出：out/六吨工具箱/（可直接复制到 %APPDATA%\\Autodesk\\Revit\\Addins\\2020\\）
"""
import glob
import hashlib
import io
import os
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
EXT_CANDIDATES = [
    r"C:\Users\cyl\Documents\deepseek-harness\default-workspace\六吨工具箱\六吨工具箱.extension",
    r"C:\Users\cyl\AppData\Roaming\pyRevit\Extensions\六吨工具箱.extension",
]
EXT = next((x for x in EXT_CANDIDATES if os.path.isdir(x)), EXT_CANDIDATES[-1])
REVIT = r"C:\Program Files\Autodesk\Revit 2020"
CSC = r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"

OUT = os.path.join(HERE, "out")
TMP = os.path.join(os.path.dirname(HERE), "_build_tmp")
PAYLOAD = os.path.join(OUT, u"六吨工具箱")
IP = os.path.join(HERE, "_libs")


def read_bundle(folder):
    title = os.path.basename(folder)
    for suffix in (".pushbutton", ".pulldown", ".stack", ".panel"):
        if title.endswith(suffix):
            title = title[: -len(suffix)]
    tooltip = u"六吨工具箱"
    path = os.path.join(folder, "bundle.yaml")
    if os.path.isfile(path):
        for line in io.open(path, encoding="utf-8"):
            line = line.strip()
            if line.startswith("title:"):
                title = line.split(":", 1)[1].strip().strip('"')
            elif line.startswith("tooltip:"):
                tooltip = line.split(":", 1)[1].strip().strip('"')
    return title, tooltip


EXCLUDE = (u"启动我的世界",)


def iter_buttons(panel_dir):
    for name in sorted(os.listdir(panel_dir)):
        path = os.path.join(panel_dir, name)
        if not os.path.isdir(path):
            continue
        if any(name.startswith(word) for word in EXCLUDE):
            continue
        if name.endswith(".pushbutton"):
            yield path, u""
        elif name.endswith(".stack") or name.endswith(".pulldown"):
            group = name.rsplit(".", 1)[0]
            for child in sorted(os.listdir(path)):
                child_path = os.path.join(path, child)
                if os.path.isdir(child_path) and child.endswith(".pushbutton"):
                    yield child_path, group


def scale_icons(icon_path, dest_dir, base):
    try:
        from PIL import Image
    except Exception:
        return None, None
    if not os.path.isfile(icon_path):
        return None, None
    image = Image.open(icon_path).convert("RGBA")
    big = os.path.join(dest_dir, base + "-32.png")
    small = os.path.join(dest_dir, base + "-16.png")
    image.resize((32, 32), Image.LANCZOS).save(big)
    image.resize((16, 16), Image.LANCZOS).save(small)
    return os.path.relpath(big, PAYLOAD).replace("\\", "/"), \
        os.path.relpath(small, PAYLOAD).replace("\\", "/")


GROUP_ICON_KEYS = {
    u"构件": "goujian",
    u"检查": "jiancha",
    u"楼板": "louban",
    u"楼梯": "louti",
    u"系统": "xitong",
}


GAC = r"C:\Windows\Microsoft.NET\assembly"


def gac_path(name):
    for folder in ("GAC_MSIL", "GAC_32", "GAC_64"):
        pattern = os.path.join(GAC, folder, name, "v4.0_*")
        for version in glob.glob(pattern):
            candidate = os.path.join(version, name + ".dll")
            if os.path.isfile(candidate):
                return candidate
    return name


# ── 脚本分发加密 ───────────────────────────────────────────────
# 【系统】面板不加密（用户要求：不得修改系统内容），其余脚本编译期加密成 script.dat，
# 由 Host 在内存里解密执行，磁盘上不留明文 .py。
PROTECT_EXCLUDE_PANELS = (u"系统",)
PROTECT_KEY = bytes(bytearray([
    0x4C, 0x69, 0x75, 0x44, 0x75, 0x6E, 0x2D, 0x36,
    0x54, 0x2D, 0x54, 0x6F, 0x6F, 0x6C, 0x42, 0x6F,
    0x78, 0x2D, 0x32, 0x30, 0x32, 0x36, 0x2D, 0x4C,
    0x44, 0x2D, 0x45, 0x4E, 0x43, 0x2D, 0x76, 0x31,
]))


def _keystream_block(nonce, index):
    h = hashlib.sha256()
    h.update(PROTECT_KEY)
    h.update(nonce)
    h.update(("%d" % index).encode("ascii"))
    return h.digest()


def protect_bytes(plain):
    nonce = os.urandom(16)
    out = bytearray()
    for i, byte in enumerate(bytearray(plain)):
        if i % 32 == 0:
            ks = _keystream_block(nonce, i // 32)
        out.append(byte ^ bytearray(ks)[i % 32])
    return b"LD1" + nonce + bytes(out) + hashlib.sha256(plain).digest()


def main():
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(os.path.join(PAYLOAD, "scripts"))
    os.makedirs(os.path.join(PAYLOAD, "icons"))
    # 署名文件：开源仓库保留 author.txt 明文，发行包里只放加密的 author.dat
    author_src = os.path.join(HERE, "author.txt")
    if os.path.isfile(author_src):
        with open(author_src, "rb") as handle:
            with open(os.path.join(PAYLOAD, "author.dat"), "wb") as out:
                out.write(protect_bytes(handle.read()))
    os.makedirs(os.path.join(PAYLOAD, "shim"))

    entries = []
    used_group_icons = set()
    index = 0
    tab_dirs = [name for name in os.listdir(EXT) if name.endswith(".tab")]
    for tab in tab_dirs:
        tab_path = os.path.join(EXT, tab)
        if not os.path.isdir(tab_path):
            continue
        for panel in sorted(os.listdir(tab_path)):
            panel_path = os.path.join(tab_path, panel)
            if not (os.path.isdir(panel_path) and panel.endswith(".panel")):
                continue
            panel_name = panel[: -len(".panel")]
            for button_dir, group_name in iter_buttons(panel_path):
                title, tooltip = read_bundle(button_dir)
                script_src = os.path.join(button_dir, "script.py")
                if not os.path.isfile(script_src):
                    continue
                key = "b%03d" % index
                dest = os.path.join(PAYLOAD, "scripts", key)
                os.makedirs(dest)
                protected = panel_name not in PROTECT_EXCLUDE_PANELS
                if protected:
                    with open(script_src, "rb") as handle:
                        plain = handle.read()
                    with open(os.path.join(dest, "script.dat"), "wb") as handle:
                        handle.write(protect_bytes(plain))
                    script_rel = "scripts/%s/script.dat" % key
                else:
                    shutil.copy2(script_src, os.path.join(dest, "script.py"))
                    script_rel = "scripts/%s/script.py" % key
                # 按钮目录里的其它资源（.py 模块、.dll、skills 等）一起打包
                for name in sorted(os.listdir(button_dir)):
                    if name in ("script.py", "bundle.yaml", "icon.png"):
                        continue
                    src_item = os.path.join(button_dir, name)
                    dst_item = os.path.join(dest, name)
                    try:
                        if os.path.isdir(src_item):
                            shutil.copytree(src_item, dst_item)
                        else:
                            shutil.copy2(src_item, dst_item)
                    except Exception:
                        pass
                bundle = os.path.join(button_dir, "bundle.yaml")
                if os.path.isfile(bundle):
                    shutil.copy2(bundle, os.path.join(dest, "bundle.yaml"))
                icon = os.path.join(button_dir, "icon.png")
                big, small = scale_icons(icon, os.path.join(PAYLOAD, "icons"), key)
                gkey = GROUP_ICON_KEYS.get(group_name)
                if gkey and gkey not in used_group_icons:
                    gsrc = os.path.join(HERE, "assets", "group_%s.png" % gkey)
                    gbig, gsmall = scale_icons(gsrc, os.path.join(PAYLOAD, "icons"),
                                               "group_" + gkey)
                    if gbig:
                        big, small = gbig, gsmall
                        used_group_icons.add(gkey)
                entries.append({
                    "panel": panel_name,
                    "group": group_name,
                    "title": title,
                    "tooltip": tooltip,
                    "big": big,
                    "small": small,
                    "script": script_rel,
                    "cls": "LiuDun.Commands.Cmd_%03d" % index,
                    "id": key,
                })
                index += 1

    lines = []
    for item in entries:
        lines.append(u"|".join([
            item["panel"], item["group"], item["title"], item["tooltip"],
            item["big"] or "", item["small"] or "",
            item["script"], item["cls"], item["id"],
        ]))
    # 版本文件一起打包，供「关于」读取
    src_ver = os.path.join(EXT, "version.json")
    if os.path.isfile(src_ver):
        shutil.copy2(src_ver, os.path.join(PAYLOAD, "version.json"))

    with io.open(os.path.join(PAYLOAD, "manifest.txt"), "w", encoding="utf-8") as handle:
        handle.write(u"\n".join(lines) + u"\n")

    commands = [
        u"using System;",
        u"using Autodesk.Revit.Attributes;",
        u"using Autodesk.Revit.DB;",
        u"using Autodesk.Revit.UI;",
        u"namespace LiuDun.Commands {",
    ]
    for item in entries:
        commands.append(u"    [Transaction(TransactionMode.Manual)]")
        commands.append(u"    public class Cmd_{0} : IExternalCommand {{".format(item["id"][1:]))
        commands.append(u"        public Result Execute(ExternalCommandData data, ref string message, ElementSet elements) {")
        commands.append(u"            try {{ App.LogText(\"CMD {0} {1}\"); }} catch {{ }}".format(item["id"], item["title"]))
        commands.append(u"            try {{ return Host.Run(data, @\"{0}\"); }}".format(item["script"].replace("\\", "\\\\")))
        commands.append(u"            catch (Exception ex) {{ try {{ App.LogText(\"CMD FAIL {0}: \" + ex.ToString()); }} catch {{ }} TaskDialog.Show(\"六吨工具箱\", ex.Message); return Result.Failed; }}".format(item["id"]))
        commands.append(u"        }")
        commands.append(u"    }")
    commands.append(u"}")
    with io.open(os.path.join(HERE, "src", "Commands.g.cs"), "w", encoding="utf-8") as handle:
        handle.write(u"\n".join(commands) + u"\n")

    for name in ("IronPython.dll", "IronPython.Modules.dll", "IronPython.Wpf.dll"):
        shutil.copy2(os.path.join(IP, name), os.path.join(PAYLOAD, name))
    for name in ("Microsoft.Scripting.dll", "Microsoft.Dynamic.dll", "Microsoft.Scripting.Metadata.dll"):
        shutil.copy2(os.path.join(IP, name), os.path.join(PAYLOAD, name))

    stdlib = os.path.join(HERE, "_stdlib", "Lib")
    if os.path.isdir(stdlib):
        shutil.copytree(stdlib, os.path.join(PAYLOAD, "Lib"))

    shim_src = os.path.join(HERE, "shim", "pyrevit")
    shutil.copytree(shim_src, os.path.join(PAYLOAD, "shim", "pyrevit"))

    # 应用图标（窗口标题栏 / 任务栏）：assets 整个目录带进 payload
    assets_src = os.path.join(HERE, "assets")
    if os.path.isdir(assets_src):
        shutil.copytree(assets_src, os.path.join(PAYLOAD, "assets"))

    sources = [os.path.join(HERE, "src", name) for name in ("App.cs", "AssemblyInfo.cs", "Protect.cs", "Author.cs", "Host.cs", "Commands.g.cs")]
    refs = [
        os.path.join(REVIT, "RevitAPI.dll"),
        os.path.join(REVIT, "RevitAPIUI.dll"),
        os.path.join(PAYLOAD, "IronPython.dll"),
        os.path.join(PAYLOAD, "Microsoft.Scripting.dll"),
        os.path.join(PAYLOAD, "Microsoft.Dynamic.dll"),
        os.path.join(PAYLOAD, "IronPython.Modules.dll"),
        "System.dll", "System.Core.dll", "System.Xml.dll",
        gac_path("WindowsBase"), gac_path("PresentationCore"), gac_path("PresentationFramework"),
        gac_path("System.Xaml"),
    ]
    if not os.path.isdir(TMP):
        os.makedirs(TMP)
    args = [CSC, "/nologo", "/target:library", "/platform:x64", "/codepage:65001",
            "/out:" + os.path.join(TMP, "LiuDun.dll")]
    for ref in refs:
        args.append("/r:" + ref)
    args.extend(sources)

    print("compiling...")
    env = dict(os.environ)
    env["TMP"] = TMP
    env["TEMP"] = TMP
    process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, env=env)
    output = process.communicate()[0]
    text = output.decode("gbk", "replace") if output else ""
    if process.returncode != 0:
        print("returncode:", process.returncode)
        print("args:", len(args))
        print(text or "<no output>")
        sys.exit(1)
    shutil.copy2(os.path.join(TMP, "LiuDun.dll"), os.path.join(PAYLOAD, "LiuDun.dll"))
    print(text.strip() or "ok")
    print("buttons:", len(entries))
    print("output:", PAYLOAD)


if __name__ == "__main__":
    main()
