"""Entrypoint for `python -m tools.desktop_app`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

from .main_window import StarlitMakerWindow


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Launch UE4-Anime-Port Native Qt6 + OpenGL 3D Studio.")
    parser.add_argument("--config", default="ue4port.config.json", help="Path to ue4port.config.json")
    parser.add_argument("--self-test-screenshot", default="", help="Render real window + 3D OpenGL scene to PNG and exit.")
    parser.add_argument("--self-test-idol", default="", help="Optional idol ID (e.g. chr0106) to switch to during self-test.")
    parser.add_argument("--self-test-costume", default="", help="Optional official costume ID to preview during self-test.")
    parser.add_argument("--self-test-mod-pak", default="", help="Optional path to a ~mods .pak to preview during self-test.")
    parser.add_argument("--self-test-view", default="", help="Optional camera preset (full/upper/face/low/back) for self-test.")
    parser.add_argument("--self-test-tab", type=int, default=-1, help="Optional nav tab index (0..7) for self-test.")
    parser.add_argument("--prewarm-mod-thumbs", action="store_true", help="Pre-render 3D thumbnails for all local mod costume cards.")
    parser.add_argument("--prewarm-official-thumbs", action="store_true", help="Pre-render 3D thumbnails for official costumes lacking WDT icons.")
    args = parser.parse_args(argv)

    app = QApplication(sys.argv[:1])
    win = StarlitMakerWindow(Path(args.config))
    win.show()

    if args.self_test_tab >= 0:
        win.nav_rail.setCurrentRow(args.self_test_tab)
    if args.self_test_idol:
        win.load_retail_idol_3d(args.self_test_idol)
    if args.self_test_costume:
        win.load_official_costume_3d(args.self_test_costume)
    if args.self_test_mod_pak:
        win.load_costume_pak_3d(Path(args.self_test_mod_pak))
    if args.self_test_view:
        win.viewport.set_view_preset(args.self_test_view)

    if args.prewarm_mod_thumbs or args.prewarm_official_thumbs or args.self_test_screenshot:
        out_path = Path(args.self_test_screenshot) if args.self_test_screenshot else None
        if out_path:
            out_path.parent.mkdir(parents=True, exist_ok=True)

        def _snap_and_quit() -> None:
            if args.prewarm_mod_thumbs:
                cnt = win._generate_all_mod_thumbnails(silent=True)
                print(f"[PREWARM] Generated {cnt} real 3D mod costume thumbnails.")
                win.load_official_costume_3d("cos001A")
            if args.prewarm_official_thumbs:
                cnt2 = win._prewarm_missing_official_icons()
                print(f"[PREWARM] Generated {cnt2} real 3D official costume thumbnails.")
                win.costume_tabs.setCurrentIndex(1)
            win.viewport.update()
            app.processEvents()
            if out_path:
                pix = win.grab()
                pix.save(str(out_path), "PNG")
                print(f"[SELF-TEST] Saved full desktop window screenshot: {out_path} ({out_path.stat().st_size:,} bytes)")
            app.quit()

        QTimer.singleShot(900, _snap_and_quit)

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
