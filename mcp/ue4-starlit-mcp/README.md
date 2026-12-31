# UE4 Starlit MCP Server (`mcp/ue4-starlit-mcp`)

Stdio JSON-RPC 2.0 MCP server for **UE4-Anime-Port**, modeled after `OpenKK-AI-Port`'s `kk-maker-me-mcp`.

## Exposed Tools (7)

### Offline Modding Tools (Ready in Phase 1)
- `ue4_inspect_pak`: Scan a `.pak`, `.zip`, or mod directory and classify embedded UE4 assets (`camera`, `physics`, `datatable`, `costume_mesh`, etc.).
- `ue4_stage_check`: Validate a `StarlitSeason/Content/...` staging directory against packing rules (forbids `Base/` and costume `Material/`).
- `ue4_json_patch`: Apply declarative `set_property` / `scale_property` / `set_path` operations to a UAssetGUI-exported JSON file.

### Runtime Bridge Tools (Phase 2 — `RE-UE4SS` File Queue IPC)
- `ue4_runtime_status`: Check queue directory & `RE-UE4SS` bridge heartbeat (`heartbeat.json`).
- `ue4_camera_get`: Queue a read request for live camera transform & FOV.
- `ue4_camera_set`: Queue a camera transform / FOV update with SHA-256 payload guard.
- `ue4_capture_screenshot`: Queue an in-game screenshot capture request.

## Running Manually

```powershell
python mcp/ue4-starlit-mcp/ue4_starlit_mcp.py --config ue4port.config.json
```
