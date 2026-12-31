# UE4-Anime-Port Architecture (Phase 1)

## 1. Design Philosophy

Borrowed and adapted from `OpenKK-AI-Port` for Unreal Engine 4 anime games (first target: **THE IDOLM@STER STARLIT SEASON**, UE 4.24):

1. **Dual-Lane Pipeline (Fast Data Lane vs. Full 3D Asset Lane)**:
   - **Lane A (Parameter / Camera / Physics / DataTable)**: Never touches UE4 Editor. Uses `UAssetAPI` JSON round-tripping + `repak` + `.sig` pairing to go from parameter edit to testable `.pak` in seconds.
   - **Lane B (Costume / Character Mesh Porting, `U0–U5`)**: Immutable stage outputs with explicit Blender contract checks (skeleton naming, `DiffuseUV`, `glamor` morph, vertex-color outline channel, 5-texture slot verification) before headless UE 4.24 cooking.
2. **Human-in-the-Loop Visual Gates**:
   - Automated validators catch structural bugs (wrong armature name, missing `DiffuseUV`, wrong scale, missing `.sig`, unreferenced material folder).
   - Human visual review (Blender multi-angle stress pose + live game screenshots via MCP) remains the final appearance authority.
3. **File-Queue IPC for Runtime Control**:
   - `mcp/ue4-starlit-mcp` communicates with an in-game `RE-UE4SS` Lua bridge via atomic JSON request/response files under `<queue_dir>`, with request IDs and payload SHA-256 verification.

---

## 2. Starlit Season Known Asset Map

Confirmed from community mod inspection and official game layout:

| Category | Asset Path Pattern (inside `StarlitSeason/Content/`) | Modding Method |
| --- | --- | --- |
| Live Camera Config | `Config/S4U/S4UCameraConfig.uasset` | Lane A (`UAssetAPI` JSON patch) |
| Photo Mode Camera | `Config/S4U/S4UPhotoModeConfig.uasset` | Lane A (`UAssetAPI` JSON patch) |
| Character Height Table | `MD/CharacterModel/CharacterPartsHeightTable.uasset` | Lane A (`UAssetAPI` JSON patch) |
| Character Model Table | `MD/CharacterModel/CharacterModelDataTable.uasset` | Lane A (`UAssetAPI` JSON patch) |
| Character Costume Table | `MD/CharacterModel/CharacterCostume/CharacterCostume_chr0xxx_DataTable.uasset` | Lane A (`UAssetAPI` JSON patch) |
| Bust Physics Params | `MD/Physics/MD_PhysicsCharaBustParam.uasset` | Lane A (`UAssetAPI` JSON patch) |
| Costume Skirt Physics | `Model/Character/Body/Cos/chr_body_cosXXX/Mesh/GPA_chr_body_cosXXX_*.uasset` | Lane A (`UAssetAPI` JSON patch) |
| Base Body Skeleton | `Model/Character/Body/Base/chr_body_base/Mesh/SK_chr_body_base` (`S_chr_body_base`) | Lane B (Reference skeleton, excluded from final `.pak`) |
| Costume Mesh & Textures | `Model/Character/Body/Cos/chr_body_cosXXX/{Mesh,Texture}/` | Lane B (Blender → UE 4.24 Cook → strip `Base/` & `Material/` → `repak` + `.sig`) |

---

## 3. Packaging & Deployment Rules (`~mods`)

1. All custom `.pak` files must mount under `StarlitSeason/Content/...` and be placed in:
   `<GAME_ROOT>/StarlitSeason/Content/Paks/~mods/`
2. Every `<mod_name>.pak` **must** have a companion `<mod_name>.sig` file in the same directory (copied from the game's or a working mod's `.sig` file).
3. Cooked costume packs **must exclude**:
   - `Model/Character/Body/Base/` (do not ship duplicate `S_chr_body_base`)
   - `Model/Character/Body/Cos/<cos_id>/Material/` (keep the game's original Material Instances so anime shaders work natively)

---

## 4. Roadmap

- **Phase 1 (Current)**:
  - Repo skeleton, strict `.gitignore`, hygiene audit, env checker.
  - `ue4-mod-cli`: `.pak` / `.zip` asset inspector, staging directory validator (checks `Base/` & `Material/` exclusion), `repak`/`UnrealPak` + `.sig` packager, `UAssetGUI` JSON export/import wrapper.
  - `blender-ue4-helpers`: Starlit Season contract checker & outline/UV/Armature prep script.
  - `mcp/ue4-starlit-mcp`: Stdio JSON-RPC 2.0 MCP server skeleton + file-queue client + unit tests.
- **Phase 2**:
  - `RE-UE4SS` Lua bridge mod for live camera control, idol/costume inspection, and screenshot capture.
  - Preset library for `S4UCameraConfig` / `S4UPhotoModeConfig` (low-angle, fancam, free-bounds) via JSON patch specs.
- **Phase 3**:
  - Automated `UE4Editor-Cmd.exe -run=Cook` headless cooker + `Robust Weight Transfer` Blender batch integration.
  - Headmod / facial Morph Target alignment workflow (`H01–H10`).
