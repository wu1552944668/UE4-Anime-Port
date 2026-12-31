# Starlit Season Costume Porting SOP (`U0–U5`)

基于社区实战指南（DeadInside's Guide）与 `OpenKK-AI-Port` 门禁思想整理的 **星耀季节（UE 4.24）服装移植标准作业流程**。

## 阶段总览

| 阶段 | 目标 | 核心产物 | 门禁检查 |
| --- | --- | --- | --- |
| **U0** | 游戏素体与目标槽位提取 | `SK_chr_body_base`（含 `glamor` Morph）+ 目标服装 PSK 骨架 + 材质/贴图槽位清单 | 确认目标服装 ID（避免新手直接改 `cos008A`/`cos008B` 双网格槽位） |
| **U1** | Blender 素体对齐与静态修模 | 贴合 `SK_chr_body_base` 的服装网格（保留源素体备份） | 多视角无静态穿模，手臂/腿部比例与星耀季节素体一致 |
| **U2** | 骨架绑定与权重迁移 | 绑定至目标服装 PSK 骨架（导出导入禁用 `Reorient bones` 与 `Scale down`），完成权重迁移 | 使用游戏 `.psa` 动作测试（清除 `ps_*` 动骨关键帧后预览），无撕裂/飞点 |
| **U3** | `glamor` 形态键 + 描边网格与顶点色 | `glamor` Shape Key + 顶点色 RGBA（A 通道 `0.35–0.55` 控制描边）+ 描边网格（Merge by Distance） | 运行 `tools/blender-ue4-helpers/starlit_preflight.py` 全部通过 |
| **U4** | UE 4.24 贴图配置与无头 Cook | 按原游戏路径导入 5 类贴图并 Cook 至 `WindowsNoEditor` | 5 类贴图命名匹配原材质引用；DXT1/DXT5 或 BC7（注意 sRGB 开关） |
| **U5** | 剔除禁发目录 + 打包 `.pak` & `.sig` | `<ModName>.pak` + `<ModName>.sig` 部署至 `~mods` | 运行 `ue4-mod-cli stage-check` 确认无 `Base/` 与 `Material/` 残留 |

---

## 关键避坑红线（自动化门禁强制检查）

1. **骨架与物体命名**：导出 FBX 前，骨架（Armature）与主网格对象名称必须符合 UE4 导入约定（推荐骨架命名为 `Armature`，并确认缩放为 `0.01` 或导出缩放 `0.01` 匹配 PSK 尺寸）。
2. **统一 UV Map 名称**：合并素体与服装网格前，**两者的 UV Map 必须同名**（星耀季节默认为 `DiffuseUV`），否则合并后贴图 UV 会直接错乱。
3. **描边双网格与顶点色**：
   - 顶点色 Alpha 通道控制描边粗细（`0` 无描边，`1` 最大描边，服装基准 `0.50–0.55`，高可见边缘 `0.35–0.45`），RGB 通道同步填充同值。
   - 服装需复制一份作为描边网格（`Merge Vertices -> By Distance` 节省性能），并分配带 `_outline` 后缀的材质槽。
4. **5 类贴图语义**：
   - **Diffuse**（无后缀）：基础色，Alpha 通道控制半透明（仅支持 translucent/masked 材质）。
   - **Normal**（`_nml`）：法线贴图；无自定义法线可用游戏 `dummy_normal`。
   - **Ref**（`_ref`）：反射贴图；不需要时可用 `T_chr_comn_black_dmy`。
   - **LUT**（`_lut`）：二次元阴影色带查找表。
   - **SDW**（`_sdw`）：四通道复用 —— `R` 边缘光、`G` 自发光、`B` 次表面散射、`A` 手绘阴影（不需要时可用纯红 `255,0,0` 无 Alpha 的 32x32 TGA）。
5. **打包剔除规则**：Cook 完成后，打包目录 `StarlitSeason/Content/...` 下**必须删除** `Base/`（骨架目录）和目标服装下的 `Material/` 目录，避免覆盖原版材质实例导致着色失效。
