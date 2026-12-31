# Live Runtime QA via RE-UE4SS & MCP (`UE4AnimePortBridge`)

## 1. Deployment Layout

- **RE-UE4SS** (`dwmapi.dll` + `ue4ss/`) is installed under:
  `<GAME_ROOT>/StarlitSeason/Binaries/Win64/`
- **Lua Bridge Mod** (`UE4AnimePortBridge`) lives at:
  `<GAME_ROOT>/StarlitSeason/Binaries/Win64/ue4ss/Mods/UE4AnimePortBridge/`
  - `enabled.txt` + `Mods/mods.txt` entry (`UE4AnimePortBridge : 1`)
  - `scripts/main.lua`
  - `queue/heartbeat.json`
  - `queue/requests/<id>.json` -> `queue/responses/<id>.json`

## 2. Runtime Verification Sequence

1. Start the game (`StarlitSeason.exe`) and enter Stage For You (`S4U`) / Photo Mode.
2. Call MCP `ue4_runtime_status` -> verify `"connected": true` and fresh `heartbeat.timestamp`.
3. Call MCP `ue4_list_idols` -> confirm active `SK_chr_body_cos*` and `SK_chr_chr0*` meshes loaded in memory.
4. Sweep 3–4 camera angles (`ue4_camera_set` -> `ue4_capture_screenshot`) to verify:
   - Outline thickness matches stock head/arms (`Col` vertex alpha `0.35–0.55`).
   - `glamor` bust morph & skirt `GPA_*` physics deform cleanly in motion without clipping.
