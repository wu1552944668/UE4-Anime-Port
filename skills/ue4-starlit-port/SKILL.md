---
name: ue4-starlit-port
description: Contract-gated AI-assisted modding, 6-category parameter studio, Blender U0-U3 automated preparation & 4-grid clipping visual gates, headless UE 4.24 Cook packaging (U4-U5), and RE-UE4SS live runtime MCP QA for THE IDOLM@STER STARLIT SEASON (UE 4.24).
---

# UE4 Starlit Season Porting & Modding Skill (`U0–U5`)

Use this skill whenever inspecting, modifying, porting 3D costumes/characters, or running runtime QA on **THE IDOLM@STER STARLIT SEASON (UE 4.24)** inside `UE4-Anime-Port`.

## 1. Architecture & Lane Selection

1. **Lane A — 6-Category Parameter & Asset Packs (No UE4 Editor required)**
   - Categories: `01_Camera`, `02_Body_Skin`, `03_Physics`, `04_Costumes`, `05_Hair_Face`, `06_System_UI`.
   - CLI / MCP:
     - Audit & conflict check: `python -m tools.ue4_mod_cli mods-audit --config ue4port.config.json` (or MCP `ue4_mods_audit`)
     - Build per-category `.pak + .sig`: MCP `ue4_build_category_paks` or Native Qt6 Desktop Studio (`python -m tools.desktop_app`)
2. **Lane B — 3D Costume & Character Porting (`U0–U5` Contract-Gated Pipeline)**
   - Never skip visual or structural gates. Read the stage manuals in `references/`:
     - [references/U0_U3_Blender_Prep_And_Visual_Gate.md](references/U0_U3_Blender_Prep_And_Visual_Gate.md)
     - [references/U4_U5_Headless_Cook_And_Repak.md](references/U4_U5_Headless_Cook_And_Repak.md)
3. **Lane C — Live Runtime Inspection & Screenshot QA (`RE-UE4SS` Bridge)**
   - Read [references/Runtime_UE4SS_MCP_QA.md](references/Runtime_UE4SS_MCP_QA.md) to verify live in-game framing, camera bounds, and idol mesh swaps via MCP (`ue4_runtime_status`, `ue4_camera_get/set`, `ue4_list_idols`, `ue4_capture_screenshot`).

## 2. Mandatory Gate Checklist (`U0 -> U5`)

| Gate | Tool / Command | Pass Criteria |
| --- | --- | --- |
| **U0 Slot Check** | `tools/ue4_mod_cli/data/starlit_catalog.json` | Target slot verified (avoid dual-mesh `cos008A`/`cos008B` unless splitting inner/outer meshes) |
| **U1–U2 Visual Gate** | MCP `ue4_blender_visual_gate` (`starlit_visual_gate.py`) | Inspect 4-grid PNG (`Cyan = Body Skin`, `Pink = Costume`): zero cyan skin poke-through on chest, armpits, hips, or back |
| **U3 Blender Gate** | MCP `ue4_blender_auto_prep` (`starlit_auto_pipeline.py`) | `preflight_gate.ok == true`: Armature=`Armature`, UV=`DiffuseUV`, morph=`glamor`, vertex color `Col`, `_outline` material slot |
| **U4 Headless Cook** | `python -m tools.ue4_mod_cli headless-cook` (or MCP `ue4_headless_cook`) | `UE4Editor-Cmd.exe` exits 0; `_nml` imported as `TC_NORMALMAP` (`sRGB=False`); `MI_*` overrides created as `MaterialInstanceConstant` (never `Material`); Blender FBX exported in UE4 cm (`scale_length=0.01` + `100×` apply scale) so cooked `bone[0] Scale3D == (1,1,1)` |
| **U5 Stage & Hygiene** | `python -m tools.ue4_mod_cli stage-check` + `scripts/audit_open_source_hygiene.py` | Pack with `repak pack --version V4` (never `V8B` for Starlit mods); zero `Base/`, `S_chr_*_head`, or unintended `Material/` in `.pak`; companion `.sig` paired; zero binary assets in Git |

## 3. Custom Hair Modding Reference

For all custom/swapped idol hairstyles (`05_Hair_Face`), ALWAYS follow [docs/HAIR_MODDING_SPEC.md](../../docs/HAIR_MODDING_SPEC.md):
- 14-file pak contract (`SK_chr_chrXXXX_hair.{uasset,uexp}` + all 4 matched textures `_hair`, `32×256` vertical `_lut`, linear `_sdw`, linear `_ref`).
- 2-section mesh (`MI_chr_chrXXXX_hair` + inverted-hull `MI_chr_chrXXXX_hair_outline`) with dome-blended smooth anime normals (`50%` smooth + `50%` head-sphere outward).
- Verify `bone[0] Scale3D == (1.0, 1.0, 1.0)` in cooked `.uexp` and `Import(MaterialInstanceConstant'MI_*')` via UModel `-dump` before testing in-game.

## 4. S4U Camera Tuning & Silent Direct DX11 Render Reference

For all S4U camera tuning (`01_Camera`) and automated silent visual QA, ALWAYS follow [docs/CAMERA_MODDING_SPEC.md](../../docs/CAMERA_MODDING_SPEC.md):
- Patch all 3 stage-size blocks (`StageL/M/S`) in `S4UCameraConfig.uexp`, bundle `CharacterPartsHeightTable` for low-angle modes, and put diagonal `Roll` angles (`+48°` = head top-left to feet bottom-right) in `FOLLOW MODE` (`TargetInterpConfig` / `UpBackConfig`), never `NoramlConfig`.
- Use negative `TargetOffsetZ` (`-35` to `-48`) to keep the Center idol occupying 75%–85% of the frame while staying above the stage floor; set `Aperture = 100.0` for full-body sharpness.
- Run silent background verification via `tools/ue4_mod_cli/bg_capture_launcher.py` (`-dx11 -UseFixedTimeStep -FPS=60`), saving preview clips/screenshots to `tmp/` and 1:1 finals to `output/`, and always terminate the game process in `finally`.
