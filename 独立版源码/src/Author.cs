using System;
using System.Collections.Generic;
using System.IO;
using System.Text;

namespace LiuDun
{
    /// <summary>
    /// 作者 / 插件信息。发行包里是加密的 author.dat（LD1 + SHA256 校验），
    /// 明文只存在于开源仓库的 author.txt。启动时解密校验：
    ///  · 校验通过 → 采用包里的署名（Verified = true）
    ///  · 文件缺失/被改写 → 回落内置默认署名（Verified = false），并提示
    /// 目的不是“藏起来”，而是“改不掉”：谁把署名改成自己，校验就会失败。
    /// </summary>
    public static class Author
    {
        public const string BuiltinName = "LIUsharkbee";
        public const string BuiltinAlias = "六吨";
        public const string BuiltinRepo = "https://github.com/LIUsharkbee/liudun-toolbox";
        public const string BuiltinYear = "2026";
        public const string BuiltinSig = "LIUsharkbee-2026-LD1";

        public static string Name = BuiltinName;
        public static string Alias = BuiltinAlias;
        public static string Repo = BuiltinRepo;
        public static string Year = BuiltinYear;
        public static string Edition = "六吨工具箱";
        public static bool Verified = false;
        public static string Problem = "";

        public static string Display()
        {
            return string.Format("{0}（{1}）", Name, Alias);
        }

        public static void Load(string root)
        {
            Name = BuiltinName;
            Alias = BuiltinAlias;
            Repo = BuiltinRepo;
            Year = BuiltinYear;
            Verified = false;
            Problem = "";

            string path = Path.Combine(root, "author.dat");
            if (!File.Exists(path))
            {
                Problem = "缺少署名文件 author.dat";
                return;
            }
            try
            {
                string text = Protect.DecryptText(path);
                Dictionary<string, string> map = new Dictionary<string, string>();
                foreach (string raw in text.Replace("\r\n", "\n").Split('\n'))
                {
                    string line = raw.Trim();
                    if (line.Length == 0 || line.StartsWith("#")) { continue; }
                    int eq = line.IndexOf('=');
                    if (eq <= 0) { continue; }
                    map[line.Substring(0, eq).Trim().ToLowerInvariant()] = line.Substring(eq + 1).Trim();
                }

                string sig;
                if (!map.TryGetValue("sig", out sig) || sig != BuiltinSig)
                {
                    Problem = "署名签名不一致";
                    return;
                }
                string name;
                if (!map.TryGetValue("name", out name) || name.Length == 0)
                {
                    Problem = "署名为空";
                    return;
                }
                if (name != BuiltinName)
                {
                    Problem = "署名被替换为 " + name;
                    return;
                }

                Name = name;
                if (map.ContainsKey("alias")) { Alias = map["alias"]; }
                if (map.ContainsKey("repo")) { Repo = map["repo"]; }
                if (map.ContainsKey("year")) { Year = map["year"]; }
                if (map.ContainsKey("edition")) { Edition = map["edition"]; }
                Verified = true;
            }
            catch (Exception ex)
            {
                Problem = ex.Message;
            }
        }
    }
}
