# 星耀季节（UE 4.24）S4U 镜头精调与后台 DX11 直出渲染规范

本文档沉淀自 **S4U 8 槽位实机抽帧迭代（`v1 → v10`）** 以及 **专用后台静默 DX11 显存直出视频引擎** 的全部实机排坑经验。后续所有镜头参数调整、机位验证与自动化出片必须遵守本规范。

---

## 1. S4U 实机 8 槽位与方向子键的底层映射

`S4UCameraConfig.uexp` 内部包含 3 组相同结构的舞台尺寸块（`StageL`、`StageM`、`StageS`），修改时必须同步修补全部 3 块，才能保证大型巨蛋、海滩与小型舞台表现一致。

| 模式 | 按键 | 实机 HUD 槽名 | 底层结构体 | 是否原生支持 `Roll` 斜角 | 典型定位（v10 实机已验证） |
| :--- | :---: | :--- | :--- | :---: | :--- |
| **`NORMAL MODE`** | **`W`** | `UP CAM` | `NoramlConfig` (`UpFocalLengthRate`) | 否 | **`上.png` 俯拍特写**（`TopAngle=+42°`, `Distance=255`, `UpFocal=0.28`） |
| **`NORMAL MODE`** | **`A`** | `MID CAM` | `NoramlConfig` (`MiddleFocalLengthRate`) | 否 | 唯一自定义多角度自动切镜槽（`↑` 俯拍 / `←→` 侧仰 / `↓` 背面低仰） |
| **`NORMAL MODE`** | **`S`** | `LONG CAM` | `NoramlConfig` (`LongFocal`) + `StageMoveConfig` | 否 | 舞台大摇臂平移全景 |
| **`NORMAL MODE`** | **`D`** | `AUTO CAM` | 歌曲独立 `LS_SngXXX_Common_Camera` | 是（曲目固定） | 官方原版歌曲 MV 导播（保留） |
| **`FOLLOW MODE`** (`Tab`) | **`W`** | `CAM 1` | `TrackConfig` | 否 | 单人正面追焦（`Distance=300`, `UpFocal=0.34`） |
| **`FOLLOW MODE`** (`Tab`) | **`A`** | `CAM 2` | `UpBackConfig` + `PanConfig` | 是 (`BeginRoll/EndRoll`) | **`下.png` 正前低角仰拍 + `左.png` 侧仰**（`UpDistance=195`, `BackDistance=225`, `Zoom=22`, `Pitch=-24°`） |
| **`FOLLOW MODE`** (`Tab`) | **`D`** | `CAM 3` | `TargetInterpConfig` | 是 (`BeginRollTop/Bottom`) | **`↑` = `斜.png / 01 / 02` 对角低仰固定主槽**（`Roll=+48°`, `Pitch=-23°`, `Distance=235`, `Zoom=0.22`, `TargetOffsetZ=-35`）；**`↓` = `后.png` 背面低仰**（`Yaw=180°`, `Pitch=-26°`, `Roll=0°`, `TargetOffsetZ=-48`） |
| **`FOLLOW MODE`** (`Tab`) | **`S`** | `CAM 4` | `PendulumConfig` + `AllPanConfig` | 是 | **低角群像大景**（`Distance=380`, `TopPitch=-6°`, `BottomPitch=-14°`，平视微仰 3~5 人全身不偏上） |

---

## 2. 6 大镜头调校红线（避坑铁律）

1. **只有 `FOLLOW MODE` 才吃斜角 `Roll`**：
   - `NoramlConfig` 中的 `Rotator.Roll` 会被引擎忽略；想做 `01.png / 02.png / 斜.png` 那种对角线斜拍，必须写入 `TargetInterpConfig / UpBackConfig / PanConfig / AllPanConfig` 的 `BeginRoll* / EndRoll*`。
   - **正负号实测结论**：`Roll = +48°` 为**头在左上、腿在右下**（与 `斜.png / 01 / 02` 同向）；`Roll = -48°` 为反向。
2. **真低角仰拍必须配套 `CharacterPartsHeightTable` 降焦高表**：
   - 仅靠改 `S4UCameraConfig` 时，游戏默认焦点钉在胸口/颈部；必须在 `zz_01_Camera_P.pak` 中一并打入 `MD/CharacterModel/CharacterPartsHeightTable.{uasset,uexp}`（源自 `LowAngleCamera_Loose`），将焦点下移至腰胯，仰拍才能自然收进裙下与全身。
3. **`TargetOffsetZ` 正负号与“75%~85% 满屏”规律**：
   - `TargetOffsetZ` 移动的是**镜头盯着的焦点**而非镜头本身：
     - 写成正值（如 `+14`）会让镜头往上看天空，把人物压到下半屏甚至够不到画面中点；
     - 写成负值（`-35 ~ -48`）会把焦点压到腰胯/大腿，把人物自然抬到画面 **75%~85%** 高度；
     - 若写成原版默认值 `-110`，则会直接把低角镜头拉进舞台地板下方导致“模糊地板遮挡”。
4. **防钻地几何公式**：
   - 低角机位必须满足 `Distance × sin(|Pitch|) ≤ 95 cm`（配合 `TargetOffsetZ = -35 ~ -48` 且 `Pitch` 控制在 `-17° ~ -26°`），即可在看清裙下的同时彻底避免镜头穿入地板。
5. **消除虚焦糊脸**：
   - 所有自定义槽位统一将 `Aperture` 设为 `100.0`（大景深全清晰），防止低角仰拍时腿清脸糊或脸清裙糊。
6. **避免 `UpBackConfig` 刚切入就贴胸**：
   - `UpDistance` 不得远小于 `BackDistance`（例如设 `UpDistance=195, BackDistance=225, Zoom=22`），否则切到 `FOLLOW CAM 2` 的前几秒会只拍到胸以上。

---

## 3. 专用后台静默 DX11 显存直出渲染规范（方案 A）

为了在不抢占鼠标、不切换前台焦点、不触发游戏失焦 `PAUSE` 菜单的前提下自动出片与视觉验帧，本项目建立了独立的后台录制通道（平时点 `🚀 实机` 完全不加载）：

- **注入钩子**：`runtime/bg_capture_hook/starlit_bg_capture_hook.cpp`（VS2022 编译至 `local_assets/tools/bg_capture/starlit_bg_capture_hook.dll`，严禁提交二进制到 Git）。
  - 挂钩 16 个 `USER32.dll` IAT（含 `ClipCursor` / `SetCursorPos` / `SetForegroundWindow` / `ShowWindow` → `SW_SHOWNOACTIVATE` / `GetForegroundWindow` / `WindowFromPoint` / `GetAsyncKeyState`）+ 子类化 `WndProc` 吞掉失焦消息。
  - 挂钩 DX11 `IDXGISwapChain::Present (slot 8)` 与 `IDXGISwapChain1::Present1 (slot 22)`（兼容 `FLIP_DISCARD` 与 `DISCARD`），直接把 `DXGI_FORMAT_R10G10B10A2_UNORM`（format `24`）10-bit 后台缓冲区经复用 `D3D11_USAGE_STAGING` 纹理与 Win32 命名管道直喂 `ffmpeg`。
  - **严禁在 `Hook_Present` 里篡改 `SyncInterval` 覆盖 `DXGI_PRESENT_ALLOW_TEARING`**（会触发 `DXGI_ERROR_INVALID_CALL` 崩溃）；未录制期间只做轻量 `Sleep(15)` 稳住 60fps 菜单节奏，录制期间全速直出。
- **固定步长与零掉帧**：启动参数固定带 `-dx11 -UseFixedTimeStep -FPS=60`，保证 1.0x 原生布料/头发物理与绝对零掉帧。
- **UE4 实时状态机导航**：`StarlitAutoCaptureMod/Scripts/main.lua` 实时输出 `runs/ue4_stage_state.txt`（`boot → title_top → top_menu → s4u_menu → boot(NOW LOADING) → live_stage`）；Python 端（`tools/ue4_mod_cli/bg_capture_launcher.py`）检测到离开 `s4u_menu` 进入 `NOW LOADING` 后立即停止发键并耐心等待 `live_stage`，避免误发 `Esc`。
- **输出分流规范**：
  - 临时测试截图与快测片段统一写入 `tmp/screenshots/` 与 `tmp/preview_clips/`；
  - 1:1 正式成品视频统一写入 `output/`（两者均已在 `.gitignore` 屏蔽）。
- **资源回收底线**：所有自动化会话必须放在 `try/finally` 中调用 `session.terminate()` 与管道/ffmpeg 关闭，严禁残留 `StarlitSeason-Win64-Shipping.exe` 孤儿进程。
