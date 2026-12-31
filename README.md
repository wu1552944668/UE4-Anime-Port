# UE4-Anime-Port

[中文说明](#中文简介) | [English Overview](#english-overview)

---

## 中文简介

**UE4-Anime-Port** 是一套面向 **Unreal Engine 4 二次元游戏**（首发适配 **《偶像大师 星耀季节 / THE IDOLM@STER STARLIT SEASON》UE 4.24**）的开源 **AI 辅助 Mod 制作、模型移植（Porting）、参数改表打包与运行时 MCP 控制** 工具链。

项目架构参考 [`OpenKK-AI-Port`](https://github.com/zhenyan-ops/OpenKK-AI-Port) 的 **人机协同（Human-in-the-Loop）+ 门禁校验 + Agent Skill + MCP 运行时桥接** 设计理念，结合 UE4 生态成熟开源工具（`UAssetAPI`、`repak`、`RE-UE4SS`、`Robust Weight Transfer`、`UModel/FModel`），覆盖三大核心场景：

1. **摄像头与数据表 Mod（Phase 1 MVP，纯脚本自动化）**
   - 检查/解包现有 `.pak` 资产路径清单（如 `S4UCameraConfig`、`S4UPhotoModeConfig`、`MD_PhysicsCharaBustParam`、`CharacterModelDataTable`）。
   - 基于 `UAssetAPI` / `UAssetGUI` JSON 补丁修改镜头角度/距离/防穿模/物理/身高胸围表，调用 `repak` / `UnrealPak` 自动打包 `.pak` 并配对 `.sig` 部署到 `~mods`。
2. **服装与角色模型移植（`U0–U5` 管线 + Blender 自动化门禁）**
   - 固化星耀季节 UE 4.24 关键约束：`SK_chr_body_base` 素体、`glamor` 形态键、`DiffuseUV` 统一 UV 命名、`Armature` 命名门禁、顶点色 Alpha 通道描边控制与描边网格生成、5 类贴图槽位校验（`Diffuse / _nml / _ref / _lut / _sdw`）以及无头 Cook 打包。
3. **游戏运行时 MCP 控制桥接（`mcp/ue4-starlit-mcp/` + `RE-UE4SS`）**
   - 通过本地原子文件队列（File Queue IPC + SHA-256 身份门禁）连接 AI 助手（Antigravity、Claude Code、Codex 等）与游戏内 `RE-UE4SS` Lua/C++ 桥接插件，实现自由镜头、换装、姿态/鉴赏控制与自动多角度截图验收。

> **开源边界声明**：本仓库**仅包含纯源码、工艺文档、Agent Skill 与配置模板**，**绝不包含**任何游戏原版文件、`.pak`/`.sig`/`.uasset`/`.uexp`、第三方二进制程序（`.exe`/`.dll`）或角色私模。请先阅读 [docs/ASSETS_CHECKLIST.md](docs/ASSETS_CHECKLIST.md) 准备外部前置工具。

---

## English Overview

**UE4-Anime-Port** is an open-source, AI-assisted modding, 3D asset porting, parameter patching, and runtime MCP control toolkit for **Unreal Engine 4 anime games** — starting with ***THE IDOLM@STER STARLIT SEASON* (UE 4.24)**.

Inspired by [`OpenKK-AI-Port`](https://github.com/zhenyan-ops/OpenKK-AI-Port)'s human-in-the-loop contract-gated architecture, it adapts the workflow to the UE4 modding ecosystem (`UAssetAPI`, `repak`, `RE-UE4SS`, Blender, UE 4.24 headless cook).

### Repository Layout

| Directory | Purpose |
| --- | --- |
| `docs/` | Architecture specification, external tools checklist, and `U0–U5` costume/character porting SOPs |
| `skills/ue4-starlit-port/` | Self-contained Agent Skill (`SKILL.md`) for AI coding assistants |
| `tools/ue4-mod-cli/` | Phase 1 MVP CLI: `.pak` inspector, JSON patcher wrapper, `.pak + .sig` packager & `~mods` deployer |
| `tools/blender-ue4-helpers/` | Blender headless/interactive pre-export validator & Starlit Season outline/UV/Armature helpers |
| `mcp/ue4-starlit-mcp/` | Stdio JSON-RPC 2.0 MCP server skeleton + file-queue protocol for `RE-UE4SS` runtime bridge |
| `scripts/` | Environment checker (`check_env.py`) and open-source hygiene auditor (`audit_open_source_hygiene.py`) |

---

## Architecture / 总体架构

```mermaid
flowchart LR
    subgraph LaneA["Lane A: Camera / Physics / DataTable (No UE4 Editor)"]
        PAK_IN["Existing .pak / .uasset"] --> INSPECT["ue4-mod-cli inspect"]
        INSPECT --> PATCH["UAssetAPI JSON Patch"]
        PATCH --> REPAK["repak + .sig pairing"]
    end

    subgraph LaneB["Lane B: Costume & Character Porting (U0-U5)"]
        SRC["Source 3D Model<br/>(PMX / FBX / VRM)"] --> BLEND["Blender Helpers<br/>(Fit, Weights, glamor Morph,<br/>Vertex Color Outline, DiffuseUV)"]
        BLEND --> GATE["Pre-Export Contract Gate"]
        GATE --> COOK["UE 4.24 Headless Cook"]
        COOK --> REPAK
    end

    REPAK --> MODS["StarlitSeason/Content/Paks/~mods"]

    subgraph LaneC["Lane C: Runtime QA & Control"]
        MCP["AI Agent / MCP<br/>(ue4-starlit-mcp)"] <-->|"File Queue IPC + SHA-256"| UE4SS["RE-UE4SS Lua Bridge"]
        UE4SS <--> GAME["Live UE4 Game"]
    end
```

---

## Quick Start / 快速开始

1. 阅读 [docs/ASSETS_CHECKLIST.md](docs/ASSETS_CHECKLIST.md) 准备外部工具（Python 3.10+、`repak`、`UAssetGUI`、Blender、UE 4.24、`RE-UE4SS`）。
2. 复制配置模板并填入本机路径：
   ```powershell
   Copy-Item ue4port.config.example.json ue4port.config.json
   ```
3. 运行环境检查与开源卫生检查：
   ```powershell
   python scripts/check_env.py --config ue4port.config.json
   python scripts/audit_open_source_hygiene.py
   ```
4. 体验 Phase 1 MVP CLI（扫描 `.pak` 或 `.zip` 内的 UE4 资产清单）：
   ```powershell
   python -m tools.ue4_mod_cli inspect "path/to/mod.pak"
   ```
5. 运行单元测试：
   ```powershell
   python -m unittest discover -s tests -p "test_*.py" -v
   ```

---

## Community Ethics / 社区伦理声明

- 移植任何第三方 3D 模型前，必须严格遵守原作者的二次分发与非商用许可协议。
- 本项目仅供个人学习、技术研究与非商用 Mod 创作，严禁用于批量倒卖、盗搬或任何商业变现行为。
