---
name: ue4-starlit-port
description: AI-assisted modding, camera/physics/DataTable patching, and costume/character porting (U0-U5) for THE IDOLM@STER STARLIT SEASON (UE 4.24) and compatible UE4 anime titles.
---

# UE4 Starlit Season Porting & Modding Skill

Use this skill when inspecting, patching, porting, or packaging mods for **THE IDOLM@STER STARLIT SEASON** (UE 4.24) inside `UE4-Anime-Port`.

## 1. Choose the Right Lane

- **Lane A (Camera / Physics / DataTable — No UE4 Editor needed)**
  - Targets: `S4UCameraConfig`, `S4UPhotoModeConfig`, `MD_PhysicsCharaBustParam`, `GPA_chr_body_cos*`, `CharacterModelDataTable`, `CharacterPartsHeightTable`, `CharacterCostume_chr0xxx_DataTable`.
  - Workflow:
    1. Inspect existing mod or game `.pak`: `python -m tools.ue4_mod_cli inspect <path>`
    2. Export `.uasset` to JSON via `UAssetGUI tojson ... VER_UE4_24`.
    3. Apply declarative patch spec via `python -m tools.ue4_mod_cli json-patch <in.json> --spec <patch.json> --out <out.json>`.
    4. Re-import via `UAssetGUI fromjson`, validate staging (`stage-check`), and pack (`pack`) with `.sig`.
- **Lane B (Costume / Character Model Porting — `U0–U5`)**
  - Follow `docs/costume-u0-u5/README.md`.
  - Mandatory Blender pre-export gate (`U3`): run `tools/blender_ue4_helpers/starlit_preflight.py` inside Blender and verify:
    - Armature named `Armature`
    - Unified UV map named `DiffuseUV`
    - `glamor` shape key present
    - Vertex color layer present (Alpha `0.35–0.55` for outline width)
    - `_outline` material slot assigned to duplicated outline mesh
  - Mandatory pre-pack gate (`U5`): run `python -m tools.ue4_mod_cli stage-check <staging_dir>` to confirm `Model/Character/Body/Base/` and `Model/Character/Body/Cos/<cos>/Material/` are excluded before packing.

## 2. Hard Safety & Hygiene Rules

- Never commit `.pak`, `.sig`, `.uasset`, `.uexp`, `.rar`, `.zip`, `.blend`, `.fbx`, or game directories to git.
- Run `python scripts/audit_open_source_hygiene.py` before any commit or push.
- Always pair every output `<mod>.pak` with a matching `<mod>.sig` when deploying to `StarlitSeason/Content/Paks/~mods/`.
