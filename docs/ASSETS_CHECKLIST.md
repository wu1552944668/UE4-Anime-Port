# External Tools & Assets Checklist / 外部前置工具清单

本仓库遵循开源卫生原则，**不内置任何第三方 `.exe`/`.dll`、游戏资产或 `.sig` 文件**。请按需从官方/上游仓库获取以下工具，并在 `ue4port.config.json` 中配置路径。

## 1. 基础环境（必需）

- **Python 3.10+**（用于运行 CLI、检查脚本与 MCP 服务器）
- **Git**（用于版本管理）

## 2. Lane A：摄像头 / 物理 / DataTable 改表工具

- **UAssetGUI / UAssetAPI**：https://github.com/atenfyr/UAssetGUI
  - 用途：将 `.uasset`/`.uexp` 导出为 JSON 进行参数修改，再写回 `.uasset`。
- **repak**（推荐）或 **UnrealPak**：https://github.com/trumank/repak
  - 用途：将 `StarlitSeason/Content/...` 目录打包为 UE4 `.pak` 文件。
- **模板 `.sig` 文件**：从游戏原版 `Paks/` 目录或已有可用 Mod 中复制任意一份 `.sig` 文件路径配置到 `game.template_sig_path`。

## 3. Lane B：服装与角色模型移植工具（`U0–U5`）

- **UModel (UE Viewer，带 Morph 导出支持)**：https://github.com/gildor2/UEViewer
  - 或 **FModel**：https://github.com/4sval/FModel
- **Blender**（推荐 3.6 LTS 或 4.x）及常用插件：
  - `io_scene_psk_psa`（导入 UE4 `.psk`/`.psa` 骨架与动画）
  - `sentfromspacevr/robust-weight-transfer`（一键高质量权重迁移）
  - `Vertex Color Master`（编辑顶点色 A 通道控制描边粗细）
  - `CATS Blender Plugin`（可选：Apply as Rest Pose、Pose to Shape Key 制作 `glamor` 形态键）
- **Unreal Engine 4.24**：用于导入 FBX / TGA 贴图并 Cook 生成目标游戏兼容的 `.uasset`/`.uexp`。

## 4. Lane C：游戏运行时 MCP 控制（可选，Phase 2）

- **RE-UE4SS**：https://github.com/UE4SS-RE/RE-UE4SS
  - 解压至 `<GAME_ROOT>/StarlitSeason/Binaries/Win64/`，用于加载 Lua 桥接脚本。

## 5. 验证配置

完成配置后运行：

```powershell
python scripts/check_env.py --config ue4port.config.json
```
