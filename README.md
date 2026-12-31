# UE4-Anime-Port

[中文说明](#中文简介) | [English Overview](#english-overview)

---

## 中文简介

**UE4-Anime-Port** 是一套面向 **Unreal Engine 4 二次元游戏**（首发完整适配 **《偶像大师 星耀季节 / THE IDOLM@STER STARLIT SEASON》UE 4.24**）的开源 **原生 3D 捏人/参数工作台 + AI 辅助模型移植（Porting）+ Blender 视觉门禁 + UE 4.24 无头烘焙打包 + RE-UE4SS 运行时 MCP 控制** 完整工程体系。

项目架构对标 [`OpenKK-AI-Port`](https://github.com/zhenyan-ops/OpenKK-AI-Port) 的 **人机协同（Human-in-the-Loop）+ 分阶段契约门禁 + Agent Skill + MCP 运行时桥接** 设计，完整落地四大核心支柱与原生桌面软件：

1. **原生桌面 3D 工作室（`tools/desktop_app/` — PySide6 Qt6 + OpenGL 3.3 GLSL）**
   - 双击 `Start-UE4-Toolbox.bat` 直接启动原生 Windows 桌面软件（无浏览器套壳）。
   - **真 3D 游戏模型实时渲染与试穿**：通过 `repak + UModel` 自动解包本地 `.pak` 中的星耀季节真实骨骼网格（`.gltf`）与贴图（`.png`），支持二次元背面剔除描边、点击服装即时换装试穿、`glamor` 胸围形态 GPU 实时变形与弹簧物理回弹预览。
   - **6 大纯功能分类 & PNG 人物卡片系统**：统一按 `01_Camera`、`02_Body_Skin`、`03_Physics`、`04_Costumes`、`05_Hair_Face`、`06_System_UI` 管理与按需增量生成独立 `.pak + .sig`，支持恋活风格 PNG 人物卡（`UE4AP_CARD` 数据块）存取与拖拽读卡。
2. **Blender 自动化与四宫格分色视觉门禁（`tools/blender_ue4_helpers/`）**
   - `starlit_auto_pipeline.py`：无头自动统一 `DiffuseUV`、权重迁移、生成 `glamor` 形态键、刷描边顶点色 Alpha（`0.52`）、复制 `Merge by Distance` 生成 `_outline` 双网格、执行 `Armature` U3 导出契约门禁并导出 UE 4.24 合规 FBX。
   - `starlit_visual_gate.py`：自动赋予高对比分色材质（`青色 = 素体皮肤` / `粉色 = 服装` / `琥珀色 = 发型配饰`），无头渲染正 / 侧 / 背 / 低角特写并拼接 **2×2 四宫格穿模验收图**。
3. **双通道无头打包器（`tools/ue4_mod_cli/`）**
   - **参数快车道（Lane A）**：`UAssetGUI (tojson/fromjson)` + `repak` + `.sig` 自动配对，1 秒编译镜头/体型/物理/系统解锁包。
   - **3D 模型无头烘焙车道（Lane B，`headless_cooker.py`）**：自动构建 `StarlitSeason.uproject` 宿主工程、注入 DirectX/VC 运行时依赖、调用 `UE4Editor-Cmd.exe` 无头导入 Skeleton/SkeletalMesh/5 类贴图（自动将 `_nml` 设为 `TC_NORMALMAP` + `sRGB=False`）、执行 `-run=Cook -targetplatform=WindowsNoEditor`、自动剔除禁发 `Base/` 与 `Material/` 目录并打包 `.pak + .sig`。
4. **AI Agent Skill + 13 工具 MCP 服务端 + RE-UE4SS 运行时桥接**
   - `skills/ue4-starlit-port/`：包含 `SKILL.md` 及 `references/` 下的 `U0–U3`、`U4–U5`、运行时 QA 完整分阶段契约手册。
   - `mcp/ue4-starlit-mcp/` + `mcp/ue4ss-bridge/`：暴露 13 个 MCP 工具（覆盖 `.pak` 审计、6 类打包、Blender 自动预处理、四宫格视觉门禁、UE 4.24 无头 Cook，以及通过 SHA-256 原子文件队列控制游戏内实时镜头、列举场上偶像与自动截图）。

> **开源边界声明**：本仓库**仅包含纯源码、工艺文档、Agent Skill 与配置模板**，**绝不包含**任何游戏原版资产、`.pak/.sig/.uasset/.uexp`、第三方二进制程序（`.exe/.dll`）或角色私模。

---

## English Overview

**UE4-Anime-Port** is an open-source, contract-gated 3D character/costume porting, parameter modding, native Qt6 + OpenGL 3D studio, headless Blender/UE 4.24 build pipeline, and `RE-UE4SS` runtime MCP bridge for **Unreal Engine 4 anime games** — starting with ***THE IDOLM@STER STARLIT SEASON* (UE 4.24)**.

### Repository Layout

| Directory | Purpose |
| --- | --- |
| `Start-UE4-Toolbox.bat` | One-click launcher for the Native Qt6 + OpenGL 3.3 3D Studio |
| `tools/desktop_app/` | Native PySide6 + PyOpenGL 3.3 3D Studio (`glTF` live try-on, `glamor` GPU morph, PNG cards, 6-pack builder) |
| `tools/ue4_mod_cli/` | CLI & core engine: `.pak` inspector, 6-category conflict catalog, JSON patcher, PNG card codec, headless UE 4.24 cooker |
| `tools/blender_ue4_helpers/` | Headless Blender U1–U3 auto-prep, U3 contract preflight gate, and 4-grid layer-color clipping visual gate |
| `mcp/ue4-starlit-mcp/` | Stdio JSON-RPC 2.0 MCP server (`v0.2.0`, 13 tools) |
| `mcp/ue4ss-bridge/` | `RE-UE4SS` Lua file-queue runtime bridge (`UE4AnimePortBridge`) |
| `skills/ue4-starlit-port/` | Self-contained Agent Skill (`SKILL.md` + `references/` stage manuals) |
| `docs/` | Architecture specification, external prerequisites checklist, and `U0–U5` SOP overview |
| `scripts/` | Environment checker (`check_env.py`) and open-source hygiene auditor (`audit_open_source_hygiene.py`) |

---

## Quick Start / 快速开始

1. 阅读 [docs/ASSETS_CHECKLIST.md](docs/ASSETS_CHECKLIST.md) 准备外部工具，并复制 `ue4port.config.example.json` 为 `ue4port.config.json` 填入本机路径。
2. 环境与开源卫生检查：
   ```powershell
   python scripts/check_env.py --config ue4port.config.json
   python scripts/audit_open_source_hygiene.py
   ```
3. 启动原生 Qt6 + OpenGL 3D 桌面工作室：
   ```powershell
   .\Start-UE4-Toolbox.bat
   ```
4. 运行无头 UE 4.24 导入 + Cook + 打包管线：
   ```powershell
   python -m tools.ue4_mod_cli headless-cook --job job.json --out runs/MyCostume.pak --config ue4port.config.json
   ```
5. 运行全套单元测试：
   ```powershell
   python -m unittest discover -s tests -p "test_*.py" -v
   ```
