# U4–U5: UE 4.24 Headless Import, Cook, Stripping & `.pak + .sig` Packaging

## 1. Why the Host Project Must Be Named `StarlitSeason.uproject`

`tools/ue4_mod_cli/headless_cooker.py` automatically creates `local_assets/UE4_CookProject/StarlitSeason.uproject` with `PythonScriptPlugin` and `EditorScriptingUtilities` enabled. Naming the project `StarlitSeason` ensures UE 4.24 cooks packages under `/StarlitSeason/Content/...`, matching the retail game's internal package mount root without manual binary header rewriting.

## 2. DirectX AppLocal Dependency Injection

On clean Windows 10/11 machines lacking legacy June 2010 DirectX (`xinput1_3.dll`, `d3dcompiler_43.dll`), `headless_cooker.py` automatically prepends UE 4.24's bundled `Engine/Binaries/ThirdParty/{AppLocalDependencies/Win64/DirectX, CEF3/Win64, Windows/DirectX/x64}` directories to `PATH` before spawning `UE4Editor-Cmd.exe`.

## 3. Five Texture Slot Semantics (`ue4_editor_import_worker.py`)

| Suffix | `kind` | Compression / sRGB Rule | Fallback if Unused |
| --- | --- | --- | --- |
| *(none)* | `diffuse` | Default (`DXT1/DXT5`, `sRGB=True`); Alpha controls mask/translucency | Required |
| `_nml` | `normal` | Auto-set to `TC_NORMALMAP`, `sRGB=False` | Game `dummy_normal` |
| `_ref` | `ref` | Reflection map (`sRGB=False` optional) | `T_chr_comn_black_dmy` |
| `_lut` | `lut` | Toon shading ramp lookup table | Copy stock costume `_lut` |
| `_sdw` | `sdw` | `R`=Rim, `G`=Emissive, `B`=SSS, `A`=Painted Shadow | Solid red `(255,0,0)` 32x32 TGA |

## 4. Example Headless Cook Job (`python -m tools.ue4_mod_cli headless-cook --job job.json --out mod.pak`)

```json
{
  "name": "Custom_Cos019",
  "harvest_subpaths": ["Model/Character/Body/Cos/chr_body_cos019"],
  "skeletons": [
    {
      "fbx": "runs/base/S_chr_body_base.fbx",
      "dest_path": "/Game/Model/Character/Body/Base/chr_body_base/Mesh",
      "skeleton_name": "S_chr_body_base",
      "keep_skeleton_only": true
    }
  ],
  "meshes": [
    {
      "fbx": "runs/cos019/SK_chr_body_cos019_a_01.fbx",
      "dest_path": "/Game/Model/Character/Body/Cos/chr_body_cos019/Mesh",
      "dest_name": "SK_chr_body_cos019_a_01",
      "skeleton_asset": "/Game/Model/Character/Body/Base/chr_body_base/Mesh/S_chr_body_base",
      "import_morphs": true
    }
  ],
  "textures": [
    {
      "file": "runs/cos019/T_chr_body_cos019_a_01.tga",
      "dest_path": "/Game/Model/Character/Body/Cos/chr_body_cos019/Texture",
      "dest_name": "T_chr_body_cos019_a_01",
      "kind": "diffuse"
    },
    {
      "file": "runs/cos019/T_chr_body_cos019_a_01_nml.tga",
      "dest_path": "/Game/Model/Character/Body/Cos/chr_body_cos019/Texture",
      "dest_name": "T_chr_body_cos019_a_01_nml",
      "kind": "normal"
    }
  ]
}
```

## 5. Mandatory U5 Stripping Rules

`harvest_cooked_to_staging` and `validate_staging_dir` automatically strip and forbid:
1. `Model/Character/Body/Base/` (never ship duplicate base skeleton).
2. `Model/Character/Body/Cos/<cos_id>/Material/` (keep the game's original anime cel-shader Material Instances unless `--allow-material` is explicitly required).
3. Every output `<mod>.pak` is automatically paired with `<mod>.sig` from `game.template_sig_path`.
