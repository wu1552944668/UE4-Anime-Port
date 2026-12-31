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
    args = parser.parse_args(argv)

    app = QApplication(sys.argv[:1])
    win = StarlitMakerWindow(Path(args.config))
    win.show()

    if args.self_test_screenshot:
        out_path = Path(args.self_test_screenshot)
        out_path.parent.mkdir(parents=True, exist_ok=True)

        def _snap_and_quit() -> None:
            win.viewport.update()
            app.processEvents()
            pix = win.grab()
            pix.save(str(out_path), "PNG")
            print(f"[SELF-TEST] Saved full desktop window screenshot: {out_path} ({out_path.stat().st_size:,} bytes)")
            app.quit()

        QTimer.singleShot(900, _snap_and_quit)

    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
