# UE4 Starlit MCP Server (`mcp/ue4-starlit-mcp`)

Stdio JSON-RPC 2.0 MCP server (`v0.2.0`) for **UE4-Anime-Port**, exposing **13 tools** across parameter patching, headless Blender + UE 4.24 3D asset porting, and live `RE-UE4SS` game control.

## Exposed Tools (13)

### 1. Parameter & Pak Tooling (5)
- `ue4_inspect_pak`: Scan a `.pak`, `.zip`, or mod directory and classify embedded UE4 assets.
- `ue4_mods_audit`: Scan `~mods` across the 6 functional categories (`01_Camera` .. `06_System_UI`) and detect asset conflicts.
- `ue4_stage_check`: Validate a `StarlitSeason/Content/...` staging directory against packing rules (forbids `Base/` and costume `Material/`).
- `ue4_json_patch`: Apply declarative `set_property` / `scale_property` / `set_path` operations to a UAssetGUI-exported JSON file.
- `ue4_build_category_paks`: Incrementally compile checked Maker categories into independent `zz_01_Camera` / `zz_02_Body_Skin` / `zz_03_Physics` / `zz_06_System_UI` `.pak + .sig` files.

### 2. Blender & UE 4.24 Headless Porting Pipeline (3)
- `ue4_blender_auto_prep`: Run headless Blender U1–U3 preparation (`DiffuseUV`, weight transfer, `glamor` shape key, vertex-color Alpha outline, `_outline` double mesh, U3 contract gate, FBX export).
- `ue4_blender_visual_gate`: Render a 4-grid semantic layer-color (`Cyan=Body Skin`, `Pink=Costume`) clipping QA board PNG in headless Blender.
- `ue4_headless_cook`: Run headless `UE4Editor-Cmd.exe` FBX/Texture import → `Cook WindowsNoEditor` → strip `Base/` & `Material/` → `repak` + `.sig`.

### 3. RE-UE4SS Live Runtime Bridge (5)
- `ue4_runtime_status`: Check `RE-UE4SS` bridge installation (`bridge_installed`) and live game `heartbeat.json`.
- `ue4_camera_get`: Read live `PlayerCameraManager` location, rotation, and FOV.
- `ue4_camera_set`: Set live camera location, rotation, and FOV via SHA-256 guarded atomic file queue.
- `ue4_capture_screenshot`: Trigger in-game screenshot capture (`Shot`).
- `ue4_list_idols`: Enumerate loaded idol/costume `SkeletalMeshComponent` instances in memory.

## Running Manually

```powershell
python mcp/ue4-starlit-mcp/ue4_starlit_mcp.py --config ue4port.config.json
```
