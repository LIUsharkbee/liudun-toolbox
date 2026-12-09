using System;
using System.IO;
using System.Security.Cryptography;
using System.Text;

namespace LiuDun
{
    /// <summary>
    /// 轻量保护层（LD1）：脚本与署名文件共用同一套字节流加密。
    /// 格式：'L','D','1' + 16 字节 nonce + 密文 + 32 字节 SHA256(明文)
    /// 密钥流：SHA256(KEY + nonce + 块序号)，每 32 字节一块。
    /// </summary>
    public static class Protect
    {
        public static readonly byte[] Key = new byte[]
        {
            0x4C, 0x69, 0x75, 0x44, 0x75, 0x6E, 0x2D, 0x36,
            0x54, 0x2D, 0x54, 0x6F, 0x6F, 0x6C, 0x42, 0x6F,
            0x78, 0x2D, 0x32, 0x30, 0x32, 0x36, 0x2D, 0x4C,
            0x44, 0x2D, 0x45, 0x4E, 0x43, 0x2D, 0x76, 0x31
        };

        const int Head = 3;
        const int NonceLen = 16;
        const int HashLen = 32;

        static byte[] KeystreamBlock(byte[] nonce, int index)
        {
            byte[] suffix = Encoding.ASCII.GetBytes(index.ToString());
            byte[] buf = new byte[Key.Length + nonce.Length + suffix.Length];
            Buffer.BlockCopy(Key, 0, buf, 0, Key.Length);
            Buffer.BlockCopy(nonce, 0, buf, Key.Length, nonce.Length);
            Buffer.BlockCopy(suffix, 0, buf, Key.Length + nonce.Length, suffix.Length);
            using (SHA256 sha = SHA256.Create())
            {
                return sha.ComputeHash(buf);
            }
        }

        public static byte[] DecryptBytes(byte[] all)
        {
            if (all == null || all.Length <= Head + NonceLen + HashLen ||
                all[0] != (byte)'L' || all[1] != (byte)'D' || all[2] != (byte)'1')
            {
                throw new InvalidDataException("不是 LD1 加密文件");
            }
            byte[] nonce = new byte[NonceLen];
            Buffer.BlockCopy(all, Head, nonce, 0, NonceLen);
            int body = all.Length - Head - NonceLen - HashLen;
            byte[] plain = new byte[body];
            byte[] ks = null;
            for (int i = 0; i < body; i++)
            {
                if (i % 32 == 0) { ks = KeystreamBlock(nonce, i / 32); }
                plain[i] = (byte)(all[Head + NonceLen + i] ^ ks[i % 32]);
            }
            byte[] expect = new byte[HashLen];
            Buffer.BlockCopy(all, Head + NonceLen + body, expect, 0, HashLen);
            byte[] actual;
            using (SHA256 sha = SHA256.Create()) { actual = sha.ComputeHash(plain); }
            for (int i = 0; i < HashLen; i++)
            {
                if (expect[i] != actual[i]) { throw new InvalidDataException("校验失败（文件被修改）"); }
            }
            return plain;
        }

        public static string DecryptText(string path)
        {
            byte[] plain = DecryptBytes(File.ReadAllBytes(path));
            string text = Encoding.UTF8.GetString(plain);
            if (text.Length > 0 && text[0] == '\uFEFF') { text = text.Substring(1); }
            return text;
        }

        public static bool IsProtected(string path)
        {
            return !string.IsNullOrEmpty(path) &&
                   path.EndsWith(".dat", StringComparison.OrdinalIgnoreCase);
        }
    }
}
