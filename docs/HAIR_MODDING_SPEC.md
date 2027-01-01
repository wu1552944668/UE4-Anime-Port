# 星耀季节（UE 4.24）自定义发型制作与实机烹饪规范

本文档沉淀自 **天海春香 (`chr0101`) ← 星野露比侧马尾** 实机全链路（`v1 → v9`）排坑经验。后续所有偶像换发、原创发型制作、UE4.24 无头烹饪与 `.pak` 封包必须严格遵守本规范。

---

## 1. 实机 `.pak` 最小纯净文件契约（14 文件标准）

针对任意目标偶像 `chrXXXX`（例如天海春香 `chr0101`），实机发型 Mod 包只允许包含以下 **14 个烹饪文件**（模型 2 个 + 4 套贴图各 3 个），并配对同名 `.sig`：

```text
StarlitSeason/Content/Model/Character/Chr/chrXXXX/
├── Mesh/
│   ├── SK_chr_chrXXXX_hair.uasset
│   └── SK_chr_chrXXXX_hair.uexp
└── Texture/
    ├── T_chr_chrXXXX_hair.{uasset,uexp,ubulk}      # sRGB=True  主色（Diffuse）
    ├── T_chr_chrXXXX_hair_lut.{uasset,uexp,ubulk}  # sRGB=True  32×256 竖向卡通阴影 LUT
    ├── T_chr_chrXXXX_hair_sdw.{uasset,uexp,ubulk}  # sRGB=False 线性通道遮罩（R=阴影阈值, G=天使环高光, B=0, A=边缘光）
    └── T_chr_chrXXXX_hair_ref.{uasset,uexp,ubulk}  # sRGB=False 线性高光反射图
```

> [!CAUTION]
> **严禁打入 `.pak` 的文件：**
> - 严禁打入 `S_chr_chrXXXX_head.*`（骨架资产）——必须复用游戏本体原版骨架。
> - 严禁打入 `Material/MI_chr_chrXXXX_hair.*` 或 `MI_chr_chrXXXX_hair_outline.*`——必须复用游戏本体 `ToonBaseHair` / `ToonOutline` 着色器。

---

## 2. 7 大实机踩坑红线（发布前必须全部二进制核验）

| # | 现象 / 踩坑表现 | 根因 | 强制规范（解决方式） |
| --- | --- | --- | --- |
| **1** | 实机 S4U 画面一整片纯褐紫色、人物和舞台全部消失 | `repak pack` 默认打出 **`Pak V8B`**（204B 页脚），而星耀季节全部可用社区 Mod 均为 **`Pak V4`**（44B 页脚） | 所有 `repak pack` 必须显式传 **`--version V4`**（已在 `staging.py` 和 `costume_workspace.py` 固化） |
| **2** | 实机“超大头发”放大 100 倍挡满屏幕 | Blender 默认米制（`scale_length=1.0`）导出 FBX 时把 `bone[0] (Root_Head)` 的 `Scale3D` 写成了 `(100, 100, 100)`，实机加载时叠加放大 100 倍 | 导出 FBX 前必须设 `scene.unit_settings.scale_length = 0.01`，将骨架和网格统一 `×100` 后执行 `Apply Scale`，再以 `apply_unit_scale=True` 导出；烹饪后必须用二进制校验 **`bone[0] Scale3D == (1.0, 1.0, 1.0)`** 且子骨位移为厘米级 |
| **3** | 实机头发材质绑定失败或呈灰白棋盘格 | UE4 材质占位建成了 `Material` 类，但原版游戏包导出的是 **`MaterialInstanceConstant`** 类 | `ue4_editor_import_worker.py` 凡是 `MI_*` 路径必须创建 `unreal.MaterialInstanceConstant`（UModel `-dump` 必须显示 `Import(MaterialInstanceConstant'MI_chr_chrXXXX_hair')`） |
| **4** | 骨骼错位或头身分离 | 未绑定目标偶像原版骨架，或骨架对象未命名为 `Armature` 导致 UE4 多套一层根节点 | 必须导入目标偶像 `chrXXXX` 原版头发骨架，将骨架对象严格命名为 `Armature`（UE4 自动剥离，保留 `Root_Head -> SO_Hair` 为真根），且重烹前清理 `UE4_CookProject/Content/Model/Character/Chr/chrXXXX/` 防止旧骨架缓存残留 |
| **5** | 特定侧光角度出现大片难看的深褐/锯齿状阴影块 | ① 漏替换原版 `_sdw` / `_ref`，导致原角色的旧 UV 暗斑被直接贴在新发型上；② 卡通渲染对多边形折痕法线极其敏感 | ① 必须 4 张贴图（`_hair` / `_lut` / `_sdw` / `_ref`）全套替换对齐；② 导出前必须重算外向法线，并按 **`50% 平滑法线 + 50% 头部球面外向法线`** 混合写入自定义拆分法线（`normals_split_custom_set`） |
| **6** | 对比其他偶像头发发灰、发暗、没有二次元质感 | ① 缺少第 2 材质槽 `MI_chr_chrXXXX_hair_outline` 卡通描边；② 深发色偶像（如春香）原版 `MI` 自带深褐色 `ToonShadowColor` 参数压暗浅发色；③ `_lut` 方向画反 | ① 模型必须包含 **2 个材质槽**（外层 `MI_*_hair` + 翻转法线内壳 `MI_*_hair_outline`）；② `_lut` 必须是 **`32×256` 竖向渐变**（顶=柔和阴影，底=纯白受光）；③ 给深发色偶像换浅金/粉发时，`_sdw.R` 提高至 `0.90~0.96` 并适度提亮基色 |
| **7** | 头顶穿模冒出两个小点/蝴蝶结/发夹 | 这是原角色（如春香）自带的发饰槽或当前服装自带的头饰，独立挂在头部骨骼上 | 服装头饰可在游戏换装界面设为隐藏；若需永久隐藏某偶像原版发饰，单独替换其对应头饰资产即可 |

---

## 3. 烹饪后 3 项必过自动核验（发布门禁）

每次生成 `zz_05_Hair_<名称>_chrXXXX_P.pak` 后，必须通过以下核验才可进游戏测试：

1. **Pak 格式**：页脚版本 `V4`（44 字节），配对同名 `.sig`。
2. **UModel `-dump` 契约核验**：
   - `Import(Skeleton'S_chr_chrXXXX_head')`
   - `Import(MaterialInstanceConstant'MI_chr_chrXXXX_hair')`
   - `Import(MaterialInstanceConstant'MI_chr_chrXXXX_hair_outline')`
   - `Sections[2]`（槽 0 主体 + 槽 1 描边），`BoneCount` 与原版一致（如春香 `217`）。
3. **二进制骨架缩放核验**：
   - `SK_chr_chrXXXX_hair.uexp` 中 `RawRefBonePose` 的 `bone[0] (Root_Head)` 的 `Scale3D` 必须严格等于 `(1.0000, 1.0000, 1.0000)`。

---

## 4. 如何随时还原原版发型 & 一键切换回去

**完全无损、不会修改游戏本体任何文件！** 本项目所有 Mod 都放在 `~mods` 目录通过热挂载生效，随时可在 **原版** 与 **自定义发型** 之间 1 秒来回切换：

- **方式 A（推荐 · 工具箱一键开关）**：
  1. 打开桌面版 3D 工具箱，切换到左侧 **`07 Mod管理`**。
  2. 找到 **`05_Hair_Face\zz_05_Hair_Ruby_chr0101_P.pak`**。
  3. **双击该条目**（或点击切换开关）：
     - 变为**停用**（底层自动改名为 `.pak.disabled`）→ 进游戏立刻**100% 还原天海春香原版发型**。
     - 再次**双击启用**（改回 `.pak`）→ 进游戏立刻**切回星野露比侧马尾**。
- **方式 B（手动文件切换）**：
  - 打开目录：`local_assets\THE IDOLM@STER STARLIT SEASON\StarlitSeason\Content\Paks\~mods\05_Hair_Face\`
  - 把 `zz_05_Hair_Ruby_chr0101_P.pak` 改名为 `zz_05_Hair_Ruby_chr0101_P.pak.disabled`（或移出 `~mods`）即还原原版；改回 `.pak` 即切回露比发型。
  - **注意**：切换后需重新启动游戏生效（游戏只在启动时扫描 `~mods`）。
