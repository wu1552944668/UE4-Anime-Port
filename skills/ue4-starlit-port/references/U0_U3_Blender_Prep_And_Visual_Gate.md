# U0–U3: Blender Automated Preparation & 4-Grid Layer-Color Visual Gate

## 1. Stage Contracts

- **U0 (Base Extraction)**:
  - Base body skeleton & mesh: `Game/Model/Character/Body/Base/chr_body_base/SK_chr_body_base` (contains `glamor` bust morph).
  - Target costume physics skeleton: export target `SK_chr_body_cosXXX_a_01` as `.psk` (import into Blender with **`Reorient bones = OFF`** and **`Scale down = OFF`**).
- **U1–U2 (Fitting & Skin Weights)**:
  - Fit garment over `SK_chr_body_base`; transfer weights (`POLYINTERP_NEAREST`) and limit bone influences to 4.
  - Run the **4-Grid Semantic Layer-Color Visual Gate** (`tools/blender_ue4_helpers/starlit_visual_gate.py`):
    - Body skin renders in **Neon Cyan (`#1FD1F0`)**; costume renders in **Coral Pink (`#FA578F`)**; hair/accessories render in **Amber (`#F5BF38`)**.
    - Inspect all 4 quadrants (`1. FRONT`, `2. SIDE PROFILE`, `3. BACK VIEW`, `4. LOW-ANGLE CLIPPING CHECK`) via `read_file` before advancing to U3.
- **U3 (Automated Starlit Season Polish & FBX Export)**:
  - Run `tools/blender_ue4_helpers/starlit_auto_pipeline.py` via `invoke_blender_auto_prep` or MCP `ue4_blender_auto_prep`:
    1. Unifies primary UV map name to **`DiffuseUV`** across all meshes prior to merging.
    2. Fills vertex color layer `Col` RGBA (`0.52` baseline Alpha controlling Starlit Season outline thickness).
    3. Duplicates garment geometry, runs `Merge by Distance` (`0.0002m`), and assigns `*_outline` material slot.
    4. Ensures **`glamor`** Shape Key exists and resets its value to `0.0`.
    5. Renames root rig to **`Armature`**, runs `evaluate_starlit_contract`, and exports FBX (`add_leaf_bones=False`, `bake_anim=False`).

## 2. Example Job JSON (`starlit_auto_pipeline.py`)

```json
{
  "name": "cos019_custom_dress",
  "base_body_mesh": "SK_chr_body_base",
  "transfer_weights": true,
  "outline_alpha": 0.52,
  "outline_merge_distance": 0.0002,
  "generate_outline_mesh": true,
  "export_fbx": "runs/cos019/SK_chr_body_cos019_a_01.fbx",
  "save_blend": "runs/cos019/cos019_u3_accepted.blend"
}
```
