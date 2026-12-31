# RE-UE4SS Runtime Bridge (`UE4AnimePortBridge`)

Lua mod for **[RE-UE4SS](https://github.com/UE4SS-RE/RE-UE4SS)** that connects a live **THE IDOLM@STER STARLIT SEASON** (or compatible UE4 anime game) session to `mcp/ue4-starlit-mcp/ue4_starlit_mcp.py` via an atomic file-queue IPC protocol.

## Installation

1. Download and extract **RE-UE4SS** into:
   `D:\game\THE IDOLM@STER STARLIT SEASON\StarlitSeason\Binaries\Win64\`
2. Copy the `UE4AnimePortBridge/` folder into:
   `D:\game\THE IDOLM@STER STARLIT SEASON\StarlitSeason\Binaries\Win64\ue4ss\Mods\UE4AnimePortBridge\`
3. Ensure `UE4AnimePortBridge/enabled.txt` exists (or add `UE4AnimePortBridge : 1` to `mods.txt`).
4. Set `mcp.queue_dir` in `ue4port.config.json` to:
   `D:/game/THE IDOLM@STER STARLIT SEASON/StarlitSeason/Binaries/Win64/ue4ss/Mods/UE4AnimePortBridge/queue`

## Supported Actions

| Action | Description |
| --- | --- |
| `ue4_camera_get` | Reads active `PlayerCameraManager` location, rotation (`Pitch`, `Yaw`, `Roll`), and `FOV`. |
| `ue4_camera_set` | Updates camera `FOV` and optional `ViewTarget`/location/rotation overrides. |
| `ue4_capture_screenshot` | Triggers UE4 console `Shot` / `HighResShot 1` screenshot capture. |
| `ue4_list_idols` | Lists loaded character `SkeletalMeshComponent` instances matching `chr` / `SK_` patterns. |
