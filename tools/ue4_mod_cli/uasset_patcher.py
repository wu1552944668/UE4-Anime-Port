"""Declarative JSON patcher for UAssetAPI / UAssetGUI JSON round-trip workflows."""

from __future__ import annotations

import copy
import json
import subprocess
from pathlib import Path
from typing import Any


def apply_patch_ops(document: Any, ops: list[dict[str, Any]]) -> tuple[Any, list[str]]:
    """Apply declarative patch operations to a parsed UAssetGUI JSON document.

    Supported op types:
      - {"op": "set_property", "name": "<PropName>", "value": <new_val>, "export_index": <optional int>}
        Finds every UAssetAPI property dict with {"Name": name, "Value": ...} and updates Value.
      - {"op": "scale_property", "name": "<PropName>", "factor": <float>, "export_index": <optional int>}
        Multiplies numeric Value by factor.
      - {"op": "set_path", "path": "Exports.0.Data.2.Value", "value": <new_val>}
        Sets an exact dot-separated path (integers index lists).
    """
    doc = copy.deepcopy(document)
    changelog: list[str] = []

    def _walk_and_apply(node: Any, op_type: str, target_name: str, payload: Any, prefix: str = "") -> int:
        hits = 0
        if isinstance(node, dict):
            if node.get("Name") == target_name and "Value" in node:
                old_val = node["Value"]
                if op_type == "set_property":
                    node["Value"] = payload
                    changelog.append(f"{prefix}.Value ({target_name}): {old_val!r} -> {payload!r}")
                    hits += 1
                elif op_type == "scale_property":
                    if isinstance(old_val, (int, float)):
                        new_val = round(old_val * float(payload), 6)
                        node["Value"] = new_val
                        changelog.append(f"{prefix}.Value ({target_name}): {old_val!r} -> {new_val!r} (x{payload})")
                        hits += 1
            for k, v in node.items():
                hits += _walk_and_apply(v, op_type, target_name, payload, f"{prefix}.{k}" if prefix else k)
        elif isinstance(node, list):
            for idx, item in enumerate(node):
                hits += _walk_and_apply(item, op_type, target_name, payload, f"{prefix}[{idx}]")
        return hits

    for i, op in enumerate(ops):
        kind = op.get("op")
        if kind in {"set_property", "scale_property"}:
            name = op["name"]
            payload = op["value"] if kind == "set_property" else op["factor"]
            export_idx = op.get("export_index")
            if export_idx is not None:
                exports = doc.get("Exports", [])
                if not (0 <= export_idx < len(exports)):
                    raise IndexError(f"Op #{i}: export_index {export_idx} out of range (len={len(exports)})")
                hits = _walk_and_apply(exports[export_idx], kind, name, payload, f"Exports[{export_idx}]")
            else:
                hits = _walk_and_apply(doc, kind, name, payload)
            if hits == 0 and not op.get("optional", False):
                raise KeyError(f"Op #{i}: property '{name}' not found in UAsset JSON")
        elif kind == "set_path":
            parts = str(op["path"]).split(".")
            cur = doc
            for part in parts[:-1]:
                cur = cur[int(part)] if isinstance(cur, list) else cur[part]
            last = parts[-1]
            if isinstance(cur, list):
                idx = int(last)
                old_val = cur[idx]
                cur[idx] = op["value"]
            else:
                old_val = cur.get(last)
                cur[last] = op["value"]
            changelog.append(f"{op['path']}: {old_val!r} -> {op['value']!r}")
        else:
            raise ValueError(f"Op #{i}: unsupported op '{kind}'")

    return doc, changelog


def uasset_to_json(uassetgui_exe: Path, uasset_path: Path, out_json: Path, ue_version: str = "VER_UE4_24") -> Path:
    """Invoke UAssetGUI CLI to export a .uasset into JSON."""
    if not uassetgui_exe.exists():
        raise FileNotFoundError(f"UAssetGUI executable not found: {uassetgui_exe}")
    out_json.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [str(uassetgui_exe), "tojson", str(uasset_path), str(out_json), ue_version],
        check=True,
    )
    return out_json


def json_to_uasset(uassetgui_exe: Path, json_path: Path, out_uasset: Path) -> Path:
    """Invoke UAssetGUI CLI to compile a patched JSON back into .uasset/.uexp."""
    if not uassetgui_exe.exists():
        raise FileNotFoundError(f"UAssetGUI executable not found: {uassetgui_exe}")
    out_uasset.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [str(uassetgui_exe), "fromjson", str(json_path), str(out_uasset)],
        check=True,
    )
    return out_uasset


def patch_json_file(input_json: Path, spec_json: Path, output_json: Path) -> list[str]:
    doc = json.loads(input_json.read_text(encoding="utf-8"))
    spec = json.loads(spec_json.read_text(encoding="utf-8"))
    ops = spec.get("ops", spec) if isinstance(spec, dict) else spec
    patched, changelog = apply_patch_ops(doc, ops)
    output_json.parent.mkdir(parents=True, exist_ok=True)
    output_json.write_text(json.dumps(patched, indent=2, ensure_ascii=False), encoding="utf-8")
    return changelog
