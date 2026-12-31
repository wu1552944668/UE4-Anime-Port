"""Starlit Season (UE 4.24) Blender U3 Pre-Export Contract Checker & Helper.

Can be imported outside Blender for pure-Python contract validation tests,
or executed inside Blender (`blender --background file.blend --python starlit_preflight.py`)
to audit a costume/character scene before FBX export.
"""

from __future__ import annotations

import json
import sys
from dataclasses import asdict, dataclass, field
from typing import Any


EXPECTED_ARMATURE_NAME = "Armature"
EXPECTED_UV_NAME = "DiffuseUV"
EXPECTED_GLAMOR_MORPH = "glamor"


@dataclass
class MeshContractInput:
    name: str
    uv_layers: list[str]
    shape_keys: list[str]
    color_attributes: list[str]
    material_slots: list[str]
    parent_armature: str | None = None
    scale: tuple[float, float, float] = (1.0, 1.0, 1.0)


@dataclass
class PreflightResult:
    ok: bool
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def evaluate_starlit_contract(
    armature_names: list[str],
    meshes: list[MeshContractInput],
    require_glamor: bool = True,
    require_outline_material: bool = True,
) -> PreflightResult:
    """Validate Starlit Season U3 export rules against scene metadata."""
    errors: list[str] = []
    warnings: list[str] = []

    if not armature_names:
        errors.append("No Armature object found in scene.")
    elif EXPECTED_ARMATURE_NAME not in armature_names:
        errors.append(
            f"Expected armature named '{EXPECTED_ARMATURE_NAME}', found: {armature_names}. "
            "UE4 import frequently fails or mismatches skeleton when armature is not named 'Armature'."
        )

    if not meshes:
        errors.append("No Mesh objects found in scene.")
        return PreflightResult(ok=False, errors=errors, warnings=warnings)

    all_materials: list[str] = []
    all_shape_keys: set[str] = set()

    for m in meshes:
        if not m.uv_layers:
            errors.append(f"Mesh '{m.name}' has no UV maps (expected '{EXPECTED_UV_NAME}').")
        elif EXPECTED_UV_NAME not in m.uv_layers:
            errors.append(
                f"Mesh '{m.name}' UV layers {m.uv_layers} missing '{EXPECTED_UV_NAME}'. "
                "Merging meshes with mismatched UV names breaks textures in Starlit Season."
            )

        if not m.color_attributes:
            warnings.append(
                f"Mesh '{m.name}' has no vertex color layer; Starlit Season uses Alpha channel (0.35-0.55) for outline width."
            )

        if m.parent_armature != EXPECTED_ARMATURE_NAME:
            warnings.append(
                f"Mesh '{m.name}' parent armature is {m.parent_armature!r} (expected '{EXPECTED_ARMATURE_NAME}')."
            )

        all_materials.extend(m.material_slots)
        all_shape_keys.update(m.shape_keys)

    if require_glamor and EXPECTED_GLAMOR_MORPH not in all_shape_keys:
        errors.append(
            f"Missing '{EXPECTED_GLAMOR_MORPH}' shape key across meshes. "
            "Costumes require 'glamor' morph to adapt to idol bust parameters."
        )

    if require_outline_material and not any("outline" in mat.lower() for mat in all_materials):
        warnings.append(
            "No material slot containing 'outline' found. Verify duplicated outline mesh & '_outline' material assignment."
        )

    return PreflightResult(ok=len(errors) == 0, errors=errors, warnings=warnings)


def run_in_blender() -> int:
    import bpy  # type: ignore

    armatures = [obj.name for obj in bpy.data.objects if obj.type == "ARMATURE"]
    mesh_inputs: list[MeshContractInput] = []
    for obj in bpy.data.objects:
        if obj.type != "MESH":
            continue
        mesh = obj.data
        uvs = [uv.name for uv in mesh.uv_layers]
        skeys = [kb.name for kb in mesh.shape_keys.key_blocks] if mesh.shape_keys else []
        vcols = [ca.name for ca in getattr(mesh, "color_attributes", [])] or [
            vc.name for vc in getattr(mesh, "vertex_colors", [])
        ]
        mats = [slot.material.name for slot in obj.material_slots if slot.material]
        parent_arm = obj.parent.name if obj.parent and obj.parent.type == "ARMATURE" else None
        mesh_inputs.append(
            MeshContractInput(
                name=obj.name,
                uv_layers=uvs,
                shape_keys=skeys,
                color_attributes=vcols,
                material_slots=mats,
                parent_armature=parent_arm,
                scale=tuple(round(v, 4) for v in obj.scale),
            )
        )

    res = evaluate_starlit_contract(armatures, mesh_inputs)
    print(json.dumps(res.to_dict(), indent=2, ensure_ascii=False))
    return 0 if res.ok else 1


if __name__ == "__main__":
    if "bpy" in sys.modules:
        raise SystemExit(run_in_blender())
    print("Run inside Blender: blender --background <file.blend> --python starlit_preflight.py")
