#!/usr/bin/env python3
"""Stdio JSON-RPC 2.0 MCP server for UE4-Anime-Port (Starlit Season / UE 4.24)."""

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

from tools.ue4_mod_cli.pak_inspector import inspect_path
from tools.ue4_mod_cli.staging import validate_staging_dir
from tools.ue4_mod_cli.uasset_patcher import patch_json_file

SERVER_INFO = {
    "name": "ue4-starlit-mcp",
    "version": "0.1.0",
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
        if not hb.exists():
            return {"connected": False, "queue_dir": str(self.queue_dir), "reason": "heartbeat.json not found"}
        data = json.loads(hb.read_text(encoding="utf-8"))
        return {"connected": True, "queue_dir": str(self.queue_dir), "heartbeat": data}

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
    def __init__(self, queue_dir: Path | None = None, timeout_sec: float = 10.0) -> None:
        self.bridge = FileQueueBridge(queue_dir=queue_dir, timeout_sec=timeout_sec)

    def handle_tool_call(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if name == "ue4_inspect_pak":
            reports = inspect_path(Path(arguments["target"]))
            return {"reports": [r.to_dict() for r in reports]}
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
    cfg_path = Path(args.config)
    if cfg_path.exists():
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
        mcp_cfg = cfg.get("mcp", {})
        if mcp_cfg.get("queue_dir"):
            queue_dir = Path(mcp_cfg["queue_dir"])
        timeout_sec = float(mcp_cfg.get("request_timeout_sec", 10.0))

    server = UE4StarlitMCPServer(queue_dir=queue_dir, timeout_sec=timeout_sec)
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
