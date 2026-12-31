#!/usr/bin/env python3
"""Local HTTP server for the UE4-Anime-Port Koikatsu-Style 3D Maker & Mod Manager."""

from __future__ import annotations

import argparse
import base64
import json
import urllib.parse
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from tools.ue4_mod_cli.asset_db import (
    create_costume_mod_scaffold,
    enrich_catalog_with_mods,
)
from tools.ue4_mod_cli.card_codec import (
    embed_card_in_png,
    extract_card_from_png,
    list_saved_cards,
)
from tools.ue4_mod_cli.mod_catalog import (
    organize_mods_by_category,
    scan_mods_dir,
    toggle_mod,
)
from tools.ue4_mod_cli.param_builder import build_maker_param_pak

STATIC_INDEX = Path(__file__).resolve().parent / "index.html"


def load_toolbox_config(config_path: Path) -> dict[str, Any]:
    if not config_path.exists():
        return {}
    return json.loads(config_path.read_text(encoding="utf-8"))


class ToolboxState:
    def __init__(self, config_path: Path) -> None:
        self.config_path = config_path
        self.cfg = load_toolbox_config(config_path)

    def reload(self) -> None:
        self.cfg = load_toolbox_config(self.config_path)

    @property
    def repo_root(self) -> Path:
        return self.config_path.parent

    @property
    def mods_dir(self) -> Path:
        raw = self.cfg.get("game", {}).get("mods_dir", "")
        if not raw:
            raise ValueError("game.mods_dir is not configured in ue4port.config.json")
        return Path(raw)

    @property
    def work_dir(self) -> Path:
        raw = self.cfg.get("workspace", {}).get("work_dir", "./runs")
        p = Path(raw)
        if not p.is_absolute():
            p = self.repo_root / p
        return p

    @property
    def cards_dir(self) -> Path:
        return self.work_dir / "cards"

    @property
    def base_templates_dir(self) -> Path:
        return self.repo_root / "local_assets" / "base_templates"


def make_handler(state: ToolboxState):
    class ToolboxHandler(BaseHTTPRequestHandler):
        def _send_json(self, payload: Any, status: int = HTTPStatus.OK) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_bytes(self, data: bytes, content_type: str) -> None:
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def _read_json_body(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length", "0"))
            raw = self.rfile.read(length) if length > 0 else b"{}"
            return json.loads(raw.decode("utf-8"))

        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            try:
                parsed = urllib.parse.urlparse(self.path)
                path = parsed.path
                if path in {"/", "/index.html"}:
                    self._send_bytes(STATIC_INDEX.read_bytes(), "text/html; charset=utf-8")
                elif path == "/api/catalog":
                    state.reload()
                    data = scan_mods_dir(state.mods_dir)
                    tools_cfg = state.cfg.get("tools", {})
                    data["tools_ready"] = {
                        "uassetgui": bool(tools_cfg.get("uassetgui_cli_exe") and Path(tools_cfg["uassetgui_cli_exe"]).exists()),
                        "repak": bool(tools_cfg.get("repak_exe") and Path(tools_cfg["repak_exe"]).exists()),
                        "ue4_cmd": bool(tools_cfg.get("ue4_editor_cmd_exe") and Path(tools_cfg["ue4_editor_cmd_exe"]).exists()),
                        "ue4ss": bool(tools_cfg.get("ue4ss_dir") and Path(tools_cfg["ue4ss_dir"]).exists()),
                        "base_templates": (state.base_templates_dir / "camera" / "S4UPhotoModeConfig.json").exists(),
                    }
                    self._send_json(data)
                elif path == "/api/organize/preview":
                    state.reload()
                    self._send_json(organize_mods_by_category(state.mods_dir, apply=False))
                elif path == "/api/assets":
                    state.reload()
                    mods_data = scan_mods_dir(state.mods_dir) if state.cfg.get("game", {}).get("mods_dir") else None
                    self._send_json(enrich_catalog_with_mods(mods_data))
                elif path == "/api/cards":
                    self._send_json({"cards": list_saved_cards(state.cards_dir)})
                elif path.startswith("/api/cards/image/"):
                    fname = Path(urllib.parse.unquote(path[len("/api/cards/image/") :])).name
                    img_path = state.cards_dir / fname
                    if not img_path.exists():
                        self._send_json({"error": "Card image not found"}, HTTPStatus.NOT_FOUND)
                    else:
                        self._send_bytes(img_path.read_bytes(), "image/png")
                else:
                    self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
            except Exception as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.INTERNAL_SERVER_ERROR)

        def do_POST(self) -> None:
            try:
                body = self._read_json_body()
                state.reload()
                if self.path == "/api/mods/toggle":
                    res = toggle_mod(state.mods_dir, str(body["rel_path"]), bool(body["enable"]))
                    self._send_json(res)
                elif self.path == "/api/mods/keep-only":
                    keep_rel = str(body["keep_rel_path"])
                    disable_list = [str(x) for x in body.get("disable_rel_paths", []) if str(x) != keep_rel]
                    results = [toggle_mod(state.mods_dir, rel, False) for rel in disable_list]
                    self._send_json({"kept": keep_rel, "disabled": results})
                elif self.path == "/api/organize/apply":
                    self._send_json(organize_mods_by_category(state.mods_dir, apply=True))
                elif self.path == "/api/presets/save":
                    spec_name = str(body.get("name", "custom_params_spec")).strip() or "custom_params_spec"
                    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in spec_name)
                    out_dir = state.work_dir / "presets"
                    out_dir.mkdir(parents=True, exist_ok=True)
                    out_path = out_dir / f"{safe_name}.json"
                    out_path.write_text(json.dumps(body, indent=2, ensure_ascii=False), encoding="utf-8")
                    self._send_json({"status": "ok", "saved_path": str(out_path)})
                elif self.path == "/api/scaffold/costume":
                    costume_id = str(body["costume_id"])
                    mod_name = str(body.get("mod_name") or f"Custom_{costume_id}")
                    res = create_costume_mod_scaffold(state.work_dir, mod_name, costume_id)
                    self._send_json({"status": "ok", **res})
                elif self.path == "/api/cards/save":
                    card_data = body["card"]
                    png_b64 = str(body["png_base64"])
                    if "," in png_b64:
                        png_b64 = png_b64.split(",", 1)[1]
                    raw_png = base64.b64decode(png_b64)
                    card_png = embed_card_in_png(raw_png, card_data)
                    raw_name = str(card_data.get("name") or "IdolCard").strip()
                    safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in raw_name) or "IdolCard"
                    state.cards_dir.mkdir(parents=True, exist_ok=True)
                    out_path = state.cards_dir / f"{safe_name}.png"
                    out_path.write_bytes(card_png)
                    self._send_json({"status": "ok", "filename": out_path.name, "path": str(out_path)})
                elif self.path == "/api/cards/import":
                    png_b64 = str(body["png_base64"])
                    if "," in png_b64:
                        png_b64 = png_b64.split(",", 1)[1]
                    raw_png = base64.b64decode(png_b64)
                    card_data = extract_card_from_png(raw_png)
                    self._send_json({"status": "ok", "card": card_data})
                elif self.path == "/api/build-pak":
                    tools_cfg = state.cfg.get("tools", {})
                    game_cfg = state.cfg.get("game", {})
                    res = build_maker_param_pak(
                        params=body,
                        base_templates_dir=state.base_templates_dir,
                        work_dir=state.work_dir,
                        uassetgui_exe=Path(tools_cfg.get("uassetgui_cli_exe", "")),
                        repak_exe=Path(tools_cfg.get("repak_exe", "")),
                        template_sig=Path(game_cfg.get("template_sig_path", "")),
                        mods_dir=state.mods_dir,
                        deploy=bool(body.get("deploy", True)),
                    )
                    self._send_json(res)
                else:
                    self._send_json({"error": "Not found"}, HTTPStatus.NOT_FOUND)
            except Exception as exc:
                self._send_json({"error": str(exc)}, HTTPStatus.BAD_REQUEST)

    return ToolboxHandler


def run_server(config_path: Path, host: str = "127.0.0.1", port: int = 8765, open_browser: bool = False) -> None:
    state = ToolboxState(config_path.resolve())
    server = ThreadingHTTPServer((host, port), make_handler(state))
    url = f"http://{host}:{port}"
    print(f"UE4-Anime-Port 3D Maker running at {url}")
    print(f"Config: {state.config_path}")
    print("Press Ctrl+C to stop.")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nMaker stopped.")
    finally:
        server.server_close()


def main() -> int:
    parser = argparse.ArgumentParser(description="Launch UE4-Anime-Port local Maker UI.")
    parser.add_argument("--config", default="ue4port.config.json", help="Path to ue4port.config.json")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--open", action="store_true", help="Open browser automatically")
    args = parser.parse_args()
    run_server(Path(args.config), host=args.host, port=args.port, open_browser=args.open)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
