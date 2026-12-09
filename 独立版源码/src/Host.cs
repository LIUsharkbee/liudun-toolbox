using System;
using System.Collections.Generic;
using System.IO;
using System.Security.Cryptography;
using System.Text;
using Autodesk.Revit.DB;
using Autodesk.Revit.UI;
using IronPython.Hosting;
using Microsoft.Scripting.Hosting;

namespace LiuDun
{
    public static class Host
    {
        static ScriptEngine engine;

        public static ScriptEngine Engine()
        {
            if (engine != null) { return engine; }

            Dictionary<string, object> options = new Dictionary<string, object>();
            options["Frames"] = true;
            options["FullFrames"] = true;
            engine = Python.CreateEngine(options);

            List<string> paths = new List<string>();
            // 开发覆盖：dev.txt 指向的目录优先（脚本与 shim 都可热更新）
            try
            {
                string cfg = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
                    "六吨工具箱", "dev.txt");
                if (File.Exists(cfg))
                {
                    string devRoot = File.ReadAllText(cfg, Encoding.UTF8).Trim();
                    if (devRoot.Length > 0 && Directory.Exists(devRoot))
                    {
                        paths.Add(Path.Combine(devRoot, "shim"));
                        paths.Add(Path.Combine(devRoot, "Lib"));
                        paths.Add(devRoot);
                    }
                }
            }
            catch { }
            paths.Add(Path.Combine(App.Root, "shim"));
            paths.Add(Path.Combine(App.Root, "Lib"));
            paths.Add(App.Root);
            foreach (string existing in engine.GetSearchPaths())
            {
                if (!paths.Contains(existing)) { paths.Add(existing); }
            }
            engine.SetSearchPaths(paths);

            string revitDir = Path.GetDirectoryName(typeof(UIApplication).Assembly.Location);
            string revitApi = Path.Combine(revitDir, "RevitAPI.dll");
            string revitUi = Path.Combine(revitDir, "RevitAPIUI.dll");
            string bootstrap =
                "import clr\n" +
                "clr.AddReferenceToFileAndPath(r'" + revitApi + "')\n" +
                "clr.AddReferenceToFileAndPath(r'" + revitUi + "')\n";
            engine.Execute(bootstrap);
            engine.Execute("import pyrevit\n");
            return engine;
        }

        // 开发覆盖：%APPDATA%\六吨工具箱\dev.txt 里写一个脚本根目录，
        // 存在对应脚本时优先用它 —— 改脚本不用重装、不用重启 Revit。
        static string ResolveScript(string relative)
        {
            try
            {
                string cfg = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
                    "六吨工具箱", "dev.txt");
                if (File.Exists(cfg))
                {
                    string root = File.ReadAllText(cfg, Encoding.UTF8).Trim();
                    if (root.Length > 0)
                    {
                        string candidate = Path.Combine(root, relative);
                        if (File.Exists(candidate)) { return candidate; }
                    }
                }
            }
            catch { }
            return Path.Combine(App.Root, relative);
        }

        public static Result Run(ExternalCommandData data, string scriptRelative)
        {
            UIApplication uiApp = data.Application;
            if (uiApp == null)
            {
                TaskDialog.Show(Unicode("六吨工具箱"), Unicode("请先打开一个项目，再点这个按钮。"));
                return Result.Cancelled;
            }

            UIDocument uidoc = null;
            try { uidoc = uiApp.ActiveUIDocument; }
            catch { }
            if (uidoc == null)
            {
                // 有时 ActiveUIDocument 拿不到（文档刚打开/正在重生成），退回命令自带的视图
                try
                {
                    Document viaView = (data.View == null) ? null : data.View.Document;
                    if (viaView != null) { uidoc = new UIDocument(viaView); }
                }
                catch { }
            }
            if (uidoc == null)
            {
                TaskDialog.Show(Unicode("六吨工具箱"), Unicode("请先打开一个项目，再点这个按钮。"));
                return Result.Cancelled;
            }

            Document document = null;
            try { document = uidoc.Document; }
            catch { }
            App.LogText("Run " + scriptRelative + " uidoc=" + (uidoc == null ? "null" : "ok") +
                        " doc=" + (document == null ? "null" : document.Title) +
                        " view=" + (data.View == null ? "null" : data.View.Name));
            if (document == null)
            {
                TaskDialog.Show(Unicode("六吨工具箱"), Unicode("请先打开一个项目，再点这个按钮。"));
                return Result.Cancelled;
            }

            string full = ResolveScript(scriptRelative);
            if (!File.Exists(full))
            {
                TaskDialog.Show(Unicode("六吨工具箱"), Unicode("找不到脚本：") + full);
                return Result.Failed;
            }

            try
            {
                ScriptEngine eng = Engine();
                ScriptScope scope = eng.CreateScope();
                scope.SetVariable("__revit__", uiApp);
                scope.SetVariable("__file__", full);
                scope.SetVariable("__name__", "__main__");

                ScriptScope revitModule = eng.ImportModule("pyrevit.revit");
                revitModule.SetVariable("doc", document);
                revitModule.SetVariable("uidoc", uidoc);
                revitModule.SetVariable("HOST_APP", uiApp.Application);

                // 再从脚本侧写一遍，避免模块对象与 scope 不是同一份
                scope.SetVariable("__liudun_doc__", document);
                scope.SetVariable("__liudun_uidoc__", uidoc);
                scope.SetVariable("__liudun_app__", uiApp.Application);
                eng.Execute(
                    "import pyrevit.revit as _r\n" +
                    "_r.doc = __liudun_doc__\n" +
                    "_r.uidoc = __liudun_uidoc__\n" +
                    "_r.HOST_APP = __liudun_app__\n", scope);

                try
                {
                    object isNone = eng.Execute(
                        "import pyrevit.revit as _r\n_r.doc is None\n", scope);
                    App.LogText("doc-check " + scriptRelative + " -> doc is None: " + isNone);
                }
                catch (Exception checkError)
                {
                    App.LogText("doc-check failed: " + checkError.Message);
                }

                if (IsEncryptedScript(full))
                {
                    // 加密脚本：在内存里解密后执行，磁盘上不留明文
                    string code = DecryptScript(full);
                    ScriptSource source = eng.CreateScriptSourceFromString(
                        code, full, Microsoft.Scripting.SourceCodeKind.File);
                    source.Execute(scope);
                }
                else
                {
                    eng.ExecuteFile(full, scope);
                }

                try
                {
                    eng.Execute("import pyrevit\npyrevit.script.flush()\n");
                }
                catch { }

                return Result.Succeeded;
            }
            catch (Exception ex)
            {
                if (IsQuiet(ex))
                {
                    return Result.Cancelled;
                }
                Log(ex);
                string detail = ex.Message;
                try
                {
                    ExceptionOperations ops = engine.GetService<ExceptionOperations>();
                    detail = ops.FormatException(ex);
                }
                catch { }
                TaskDialog.Show(Unicode("六吨工具箱 · 执行出错"), detail);
                return Result.Failed;
            }
        }

        // 脚本解密统一走 Protect（LD1），此处只保留调用
        static string DecryptScript(string path)
        {
            return Protect.DecryptText(path);
        }

        static bool IsEncryptedScript(string path)
        {
            return Protect.IsProtected(path);
        }

        static bool IsQuiet(Exception ex)
        {
            string name = ex.GetType().Name;
            if (name.IndexOf("SystemExit", StringComparison.OrdinalIgnoreCase) >= 0) { return true; }
            if (name.IndexOf("KeyboardInterrupt", StringComparison.OrdinalIgnoreCase) >= 0) { return true; }
            if (ex.Message != null && ex.Message.IndexOf("SystemExit", StringComparison.OrdinalIgnoreCase) >= 0)
            {
                return true;
            }
            return false;
        }

        public static void Log(Exception ex)
        {
            try
            {
                string dir = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
                    "六吨工具箱", "logs");
                Directory.CreateDirectory(dir);
                string file = Path.Combine(dir, "host.log");
                StringBuilder sb = new StringBuilder();
                sb.AppendLine(DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + "  " + ex.GetType().FullName);
                sb.AppendLine(ex.Message);
                sb.AppendLine(ex.StackTrace);
                Exception inner = ex.InnerException;
                while (inner != null)
                {
                    sb.AppendLine("INNER " + inner.GetType().FullName + ": " + inner.Message);
                    inner = inner.InnerException;
                }
                File.AppendAllText(file, sb.ToString() + Environment.NewLine, Encoding.UTF8);
            }
            catch { }
        }

        static string Unicode(string text)
        {
            return text;
        }
    }
}
