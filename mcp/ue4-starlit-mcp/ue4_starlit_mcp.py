#!/usr/bin/env python3
"""Stdio JSON-RPC 2.0 MCP server for UE4-Anime-Port (Starlit Season / UE 4.24).

Exposes 13 tools across 3 layers:
  1. Parameter & Pak Tooling (5): ue4_inspect_pak, ue4_mods_audit, ue4_stage_check, ue4_json_patch, ue4_build_category_paks
  2. Blender & UE 4.24 Headless Porting Pipeline (3): ue4_blender_auto_prep, ue4_blender_visual_gate, ue4_headless_cook
  3. RE-UE4SS Live Game Runtime Bridge (5): ue4_runtime_status, ue4_camera_get, ue4_camera_set, ue4_capture_screenshot, ue4_list_idols
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
import uuid
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.blender_ue4_helpers.runner import (
    invoke_blender_auto_prep,
    invoke_blender_visual_gate,
)
from tools.ue4_mod_cli.headless_cooker import run_headless_import_and_cook
from tools.ue4_mod_cli.mod_catalog import scan_mods_dir
from tools.ue4_mod_cli.pak_inspector import inspect_path
from tools.ue4_mod_cli.param_builder import build_maker_param_pak
from tools.ue4_mod_cli.staging import validate_staging_dir
from tools.ue4_mod_cli.uasset_patcher import patch_json_file

SERVER_INFO = {
    "name": "ue4-starlit-mcp",
    "version": "0.2.0",
}

TOOLS: list[dict[str, Any]] = [
    {
        "name": "ue4_inspect_pak",
        "description": "Inspect a UE4 .pak, .zip mod archive, or directory and classify asset paths.",
        "inputSchema": {
            "type": "object",
            "properties": {"target": {"type": "string", "description": "Path to .pak, .zip, or directory."}},
            "required": ["target"],
        },
    },
    {
        "name": "ue4_mods_audit",
        "description": "Scan Starlit Season ~mods across the 6 functional categories and detect asset conflicts.",
        "inputSchema": {
            "type": "object",
            "properties": {"mods_dir": {"type": "string", "description": "Optional ~mods override path."}},
        },
    },
    {
        "name": "ue4_stage_check",
        "description": "Validate a Starlit Season staging directory before repak/UnrealPak packing.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "staging_dir": {"type": "string"},
                "allow_material": {"type": "boolean", "default": False},
            },
            "required": ["staging_dir"],
        },
    },
    {
        "name": "ue4_json_patch",
        "description": "Apply a declarative JSON patch spec to a UAssetGUI-exported JSON file.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "input_json": {"type": "string"},
                "spec_json": {"type": "string"},
                "output_json": {"type": "string"},
            },
            "required": ["input_json", "spec_json"],
        },
    },
    {
        "name": "ue4_build_category_paks",
        "description": "Compile checked Maker categories (01_Camera, 02_Body_Skin, 03_Physics, 06_System_UI) into .pak + .sig.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {"type": "string", "default": "MCPBuild"},
                "deploy": {"type": "boolean", "default": False},
                "camera": {"type": "object"},
                "body": {"type": "object"},
                "physics": {"type": "object"},
                "system_ui": {"type": "object"},
            },
        },
    },
    {
        "name": "ue4_blender_auto_prep",
        "description": "Run headless Blender U1-U3 auto-prep (DiffuseUV, weights, glamor morph, outline vertex color, _outline double mesh, FBX export).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_spec": {"type": "object", "description": "Blender auto-prep job dictionary."},
                "blend_file": {"type": "string", "description": "Optional input .blend file path."},
            },
            "required": ["job_spec"],
        },
    },
    {
        "name": "ue4_blender_visual_gate",
        "description": "Render a 4-grid semantic layer-color (Cyan=Skin, Pink=Cloth) clipping inspection board PNG in headless Blender.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "out_board_png": {"type": "string"},
                "blend_file": {"type": "string"},
                "import_gltf": {"type": "string"},
                "import_fbx": {"type": "string"},
            },
            "required": ["out_board_png"],
        },
    },
    {
        "name": "ue4_headless_cook",
        "description": "Run headless UE 4.24 FBX/Texture import -> Cook WindowsNoEditor -> strip Base/Material -> repak + .sig.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "job_spec": {"type": "object"},
                "out_pak": {"type": "string"},
                "allow_material": {"type": "boolean", "default": False},
            },
            "required": ["job_spec", "out_pak"],
        },
    },
    {
        "name": "ue4_runtime_status",
        "description": "Inspect RE-UE4SS runtime bridge queue directory and heartbeat status.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "ue4_camera_get",
        "description": "Request live camera location/rotation/FOV from the RE-UE4SS bridge via file queue.",
        "inputSchema": {"type": "object", "properties": {}},
    },
    {
        "name": "ue4_camera_set",
        "description": "Set live camera location/rotation/FOV via the RE-UE4SS file queue.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "location": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3},
                "rotation": {"type": "array", "items": {"type": "number"}, "minItems": 3, "maxItems": 3},
                "fov": {"type": "number"},
            },
        },
    },
    {
        "name": "ue4_capture_screenshot",
        "description": "Trigger an in-game screenshot capture via the RE-UE4SS file queue.",
        "inputSchema": {
            "type": "object",
            "properties": {"tag": {"type": "string", "default": "qa"}},
        },
    },
    {
        "name": "ue4_list_idols",
        "description": "Enumerate loaded idol/character SkeletalMeshComponents via the RE-UE4SS file queue.",
        "inputSchema": {"type": "object", "properties": {}},
    },
]


class FileQueueBridge:
    """Atomic file-queue IPC client with SHA-256 envelope (mirrors OpenKK-AI-Port pattern)."""

    def __init__(self, queue_dir: Path | None, timeout_sec: float = 10.0) -> None:
        self.queue_dir = queue_dir
        self.timeout_sec = timeout_sec

    def status(self) -> dict[str, Any]:
        if not self.queue_dir:
            return {"connected": False, "reason": "queue_dir not configured"}
        hb = self.queue_dir / "heartbeat.json"
        bridge_lua = self.queue_dir.parent / "scripts" / "main.lua"
        if not hb.exists():
            return {
                "connected": False,
                "bridge_installed": bridge_lua.exists(),
                "queue_dir": str(self.queue_dir),
                "reason": "Game not running yet (heartbeat.json created when StarlitSeason launches with RE-UE4SS)",
            }
        data = json.loads(hb.read_text(encoding="utf-8"))
        return {"connected": True, "bridge_installed": bridge_lua.exists(), "queue_dir": str(self.queue_dir), "heartbeat": data}

    def enqueue(self, action: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.queue_dir:
            raise RuntimeError("Runtime bridge queue_dir is not configured. Set mcp.queue_dir in ue4port.config.json.")
        req_dir = self.queue_dir / "requests"
        res_dir = self.queue_dir / "responses"
        req_dir.mkdir(parents=True, exist_ok=True)
        res_dir.mkdir(parents=True, exist_ok=True)

        req_id = uuid.uuid4().hex[:12]
        body_bytes = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode("utf-8")
        envelope = {
            "id": req_id,
            "action": action,
            "timestamp": time.time(),
            "payload": payload,
            "payload_sha256": hashlib.sha256(body_bytes).hexdigest(),
        }

        tmp_file = req_dir / f"{req_id}.tmp"
        req_file = req_dir / f"{req_id}.json"
        tmp_file.write_text(json.dumps(envelope, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp_file.replace(req_file)

        res_file = res_dir / f"{req_id}.json"
        deadline = time.monotonic() + self.timeout_sec
        while time.monotonic() < deadline:
            if res_file.exists():
                return json.loads(res_file.read_text(encoding="utf-8"))
            time.sleep(0.1)

        return {
            "status": "timeout",
            "id": req_id,
            "message": f"No response from RE-UE4SS bridge within {self.timeout_sec}s (request left at {req_file}).",
        }


class UE4StarlitMCPServer:
    def __init__(
        self,
        queue_dir: Path | None = None,
        timeout_sec: float = 10.0,
        config: dict[str, Any] | None = None,
    ) -> None:
        self.bridge = FileQueueBridge(queue_dir=queue_dir, timeout_sec=timeout_sec)
        self.cfg = config or {}

    @property
    def _work_dir(self) -> Path:
        raw = self.cfg.get("workspace", {}).get("work_dir", str(REPO_ROOT / "runs"))
        p = Path(raw)
        return p if p.is_absolute() else (REPO_ROOT / p)

    def handle_tool_call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        tools_cfg = self.cfg.get("tools", {})
        game_cfg = self.cfg.get("game", {})

        if name == "ue4_inspect_pak":
            reports = inspect_path(Path(arguments["target"]))
            return {"reports": [r.to_dict() for r in reports]}
        if name == "ue4_mods_audit":
            mdir = Path(arguments.get("mods_dir") or game_cfg.get("mods_dir", ""))
            return scan_mods_dir(mdir)
        if name == "ue4_stage_check":
            res = validate_staging_dir(
                Path(arguments["staging_dir"]),
                allow_material=bool(arguments.get("allow_material", False)),
            )
            return res.to_dict()
        if name == "ue4_json_patch":
            in_p = Path(arguments["input_json"])
            spec_p = Path(arguments["spec_json"])
            out_p = Path(arguments.get("output_json") or in_p)
            changes = patch_json_file(in_p, spec_p, out_p)
            return {"output_json": str(out_p), "changes": changes}
        if name == "ue4_build_category_paks":
            return build_maker_param_pak(
                params=arguments,
                base_templates_dir=REPO_ROOT / "local_assets" / "base_templates",
                work_dir=self._work_dir,
                uassetgui_exe=Path(tools_cfg.get("uassetgui_cli_exe", "")),
                repak_exe=Path(tools_cfg.get("repak_exe", "")),
                template_sig=Path(game_cfg.get("template_sig_path", "")),
                mods_dir=Path(game_cfg["mods_dir"]) if game_cfg.get("mods_dir") else None,
                deploy=bool(arguments.get("deploy", False)),
            )
        if name == "ue4_blender_auto_prep":
            bf = Path(arguments["blend_file"]) if arguments.get("blend_file") else None
            return invoke_blender_auto_prep(
                blender_exe=Path(tools_cfg.get("blender_exe", "")),
                job_spec=arguments["job_spec"],
                work_dir=self._work_dir,
                blend_file=bf,
            )
        if name == "ue4_blender_visual_gate":
            return invoke_blender_visual_gate(
                blender_exe=Path(tools_cfg.get("blender_exe", "")),
                out_board_png=Path(arguments["out_board_png"]),
                work_dir=self._work_dir,
                blend_file=Path(arguments["blend_file"]) if arguments.get("blend_file") else None,
                import_gltf=Path(arguments["import_gltf"]) if arguments.get("import_gltf") else None,
                import_fbx=Path(arguments["import_fbx"]) if arguments.get("import_fbx") else None,
            )
        if name == "ue4_headless_cook":
            uproj_raw = tools_cfg.get("ue4_project_uproject", "")
            host_dir = Path(uproj_raw).parent if uproj_raw else (REPO_ROOT / "local_assets" / "UE4_CookProject")
            return run_headless_import_and_cook(
                job_spec=arguments["job_spec"],
                ue4_editor_cmd_exe=Path(tools_cfg.get("ue4_editor_cmd_exe", "")),
                host_project_dir=host_dir,
                work_dir=self._work_dir,
                out_pak=Path(arguments["out_pak"]),
                repak_exe=Path(tools_cfg["repak_exe"]) if tools_cfg.get("repak_exe") else None,
                template_sig=Path(game_cfg["template_sig_path"]) if game_cfg.get("template_sig_path") else None,
                allow_material=bool(arguments.get("allow_material", False)),
            )
        if name == "ue4_runtime_status":
            return self.bridge.status()
        if name in {"ue4_camera_get", "ue4_camera_set", "ue4_capture_screenshot", "ue4_list_idols"}:
            return self.bridge.enqueue(name, arguments)
        raise ValueError(f"Unknown tool: {name}")

    def handle_request(self, req: dict[str, Any]) -> dict[str, Any] | None:
        req_id = req.get("id")
        method = req.get("method", "")
        params = req.get("params") or {}

        if method == "notifications/initialized":
            return None

        try:
            if method == "initialize":
                result = {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": SERVER_INFO,
                }
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                tool_name = params["name"]
                tool_args = params.get("arguments") or {}
                data = self.handle_tool_call(tool_name, tool_args)
                result = {"content": [{"type": "text", "text": json.dumps(data, indent=2, ensure_ascii=False)}]}
            else:
                return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Unknown method: {method}"}}
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except Exception as exc:
            return {"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)}}


def main() -> int:
    parser = argparse.ArgumentParser(description="UE4-Anime-Port stdio MCP server.")
    parser.add_argument("--config", default="ue4port.config.json", help="Optional path to ue4port.config.json.")
    args = parser.parse_args()

    queue_dir: Path | None = None
    timeout_sec = 10.0
    cfg: dict[str, Any] = {}
    cfg_path = Path(args.config)
    if cfg_path.exists():
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        mcp_cfg = cfg.get("mcp", {})
        if mcp_cfg.get("queue_dir"):
            queue_dir = Path(mcp_cfg["queue_dir"])
        timeout_sec = float(mcp_cfg.get("request_timeout_sec", 10.0))

    server = UE4StarlitMCPServer(queue_dir=queue_dir, timeout_sec=timeout_sec, config=cfg)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        req = json.loads(line)
        resp = server.handle_request(req)
        if resp is not None:
            sys.stdout.write(json.dumps(resp, ensure_ascii=False) + "\n")
            sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
