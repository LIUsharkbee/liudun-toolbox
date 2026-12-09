using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Text;
using System.Windows.Media.Imaging;
using Autodesk.Revit.UI;

namespace LiuDun
{
    public class App : IExternalApplication
    {
        public static string Root = "";
        public static string DllPath = "";

        public Result OnStartup(UIControlledApplication app)
        {
            LogText("OnStartup begin");
            try
            {
                Root = Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
                DllPath = Assembly.GetExecutingAssembly().Location;

                // 署名保护：解 author.dat（LD1 + SHA256），校验作者信息未被替换
                Author.Load(Root);
                LogText("author: " + Author.Display() + " verified=" + Author.Verified +
                        (Author.Problem.Length > 0 ? " problem=" + Author.Problem : ""));
                // 只有“文件存在但校验不过/署名被换掉”才弹提示；缺文件（旧包/开发目录）只记日志
                if (!Author.Verified && Author.Problem.Length > 0 &&
                    Author.Problem.IndexOf(u8("缺少")) < 0)
                {
                    try
                    {
                        TaskDialog.Show(u8("六吨工具箱 · 署名校验"),
                            u8("作者信息校验失败：") + Author.Problem + "\n\n" +
                            u8("工具仍可使用，但署名可能已被替换。") );
                    }
                    catch { }
                }

                string manifest = Path.Combine(Root, "manifest.txt");
                if (!File.Exists(manifest))
                {
                    return Result.Succeeded;
                }

                string tabName = u8("六吨工具箱");
                bool created = false;
                try { app.CreateRibbonTab(tabName); created = true; }
                catch { }
                if (!created)
                {
                    tabName = u8("六吨工具箱·独立版");
                    try { app.CreateRibbonTab(tabName); }
                    catch { }
                }

                Dictionary<string, RibbonPanel> panels = new Dictionary<string, RibbonPanel>();
                Dictionary<string, PulldownButton> pulldowns = new Dictionary<string, PulldownButton>();
                string[] lines = File.ReadAllLines(manifest, Encoding.UTF8);
                foreach (string raw in lines)
                {
                    string line = raw.Trim();
                    if (line.Length == 0 || line.StartsWith("#"))
                    {
                        continue;
                    }
                    string[] parts = line.Split('|');
                    if (parts.Length < 9)
                    {
                        continue;
                    }
                    string panelName = u8(parts[0]);
                    string groupName = u8(parts[1]);
                    string title = u8(parts[2]);
                    string tooltip = u8(parts[3]);
                    string icon32 = parts[4];
                    string icon16 = parts[5];
                    string script = parts[6];
                    string className = parts[7];
                    string id = parts[8];

                    RibbonPanel panel;
                    if (!panels.ContainsKey(panelName))
                    {
                        try
                        {
                            panel = app.CreateRibbonPanel(tabName, panelName);
                        }
                        catch
                        {
                            continue;
                        }
                        panels[panelName] = panel;
                    }
                    else
                    {
                        panel = panels[panelName];
                    }

                    PushButtonData data = new PushButtonData(id, title, DllPath, className);
                    data.ToolTip = tooltip;
                    BitmapImage large = LoadImage(Path.Combine(Root, icon32));
                    BitmapImage small = LoadImage(Path.Combine(Root, icon16));
                    if (large != null) { data.LargeImage = large; }
                    if (small != null) { data.Image = small; }
                    if (groupName.Length == 0)
                    {
                        try { panel.AddItem(data); }
                        catch { }
                        continue;
                    }

                    string groupKey = panelName + "|" + groupName;
                    PulldownButton dropdown;
                    if (!pulldowns.TryGetValue(groupKey, out dropdown))
                    {
                        PulldownButtonData groupData =
                            new PulldownButtonData("pd_" + panelName + "_" + groupName, groupName);
                        if (large != null) { groupData.Image = small ?? large; }
                        try
                        {
                            dropdown = panel.AddItem(groupData) as PulldownButton;
                        }
                        catch
                        {
                            dropdown = null;
                        }
                        if (dropdown == null)
                        {
                            continue;
                        }
                        if (large != null) { dropdown.LargeImage = large; }
                        pulldowns[groupKey] = dropdown;
                    }
                    try { dropdown.AddPushButton(data); }
                    catch { }
                }
                LogText("OnStartup done: " + panels.Count + " panels");
                return Result.Succeeded;
            }
            catch (Exception ex)
            {
                LogText("OnStartup FAILED: " + ex.GetType().FullName + ": " + ex.Message + "\n" + ex.StackTrace);
                return Result.Succeeded;
            }
        }

        public Result OnShutdown(UIControlledApplication app)
        {
            return Result.Succeeded;
        }

        public static void LogText(string message)
        {
            try
            {
                string dir = Path.Combine(
                    Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
                    "六吨工具箱", "logs");
                Directory.CreateDirectory(dir);
                File.AppendAllText(Path.Combine(dir, "startup.log"),
                    DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss") + "  " + message + Environment.NewLine,
                    Encoding.UTF8);
            }
            catch { }
        }

        static BitmapImage LoadImage(string path)
        {
            try
            {
                if (!File.Exists(path)) { return null; }
                BitmapImage bmp = new BitmapImage();
                bmp.BeginInit();
                bmp.UriSource = new Uri(path, UriKind.Absolute);
                bmp.CacheOption = BitmapCacheOption.OnLoad;
                bmp.EndInit();
                bmp.Freeze();
                return bmp;
            }
            catch { return null; }
        }

        static string u8(string text)
        {
            return text;
        }
    }
}
