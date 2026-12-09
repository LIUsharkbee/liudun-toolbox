# 六吨工具箱 · 独立版源码

独立版（.addin + LiuDun.dll）的 C# 源码与构建脚本。pyRevit 扩展版见仓库根目录 `六吨工具箱.extension\`。

## 目录

| 路径 | 说明 |
|---|---|
| `src\App.cs` | `IExternalApplication`：注册 Ribbon（读 `manifest.txt`）、加载图片、启动日志、署名校验 |
| `src\Host.cs` | `IExternalCommand`：运行 `scripts\b0xx\script.py` / `script.dat`，IronPython 装配 pyrevit shim |
| `src\Protect.cs` | LD1 加解密（`DecryptBytes / DecryptText / IsProtected`） |
| `src\Author.cs` | 署名加载与校验（`author.dat` → 回落内置署名） |
| `src\Commands.g.cs` | Ribbon 命令表（`build.py` 生成） |
| `src\AssemblyInfo.cs` | 程序集元数据（Product / Company / Version / Author） |
| `author.txt` | 署名明文（`build.py` 打包时加密成 `author.dat`） |
| `build.py` | 构建：编译 DLL、打包 payload、可选脚本加密 |

## 构建

```
cd 六吨工具箱独立版
python build.py
```

产物在 `out\六吨工具箱\`，安装包由 `install.ps1` 生成。

## 加密说明（开源项目，做的是“改不掉署名”）

- **脚本**：`build.py` 把非【系统】面板的 `script.py` 加密成 `script.dat`（`LD1` + 16B nonce + 密文 + SHA256，密钥流 `SHA256(KEY+nonce+块序号)`），`Host.cs` 运行时解密执行；【系统】面板保持明文。
- **署名**：`author.txt` 明文保留在仓库，发行包里只有加密的 `author.dat`；`Author.Load()` 解密后校验 SHA256 与 `sig`，校验不过会回落内置署名并提示。
- 目标不是“藏起来”，而是“改不掉”——签名与密钥都在 DLL 里，改 `author.dat` 必然校验失败。

## 许可

见仓库根目录 `LICENSE`。
