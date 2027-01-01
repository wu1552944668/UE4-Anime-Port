"""Native Qt6 Koikatsu-style 3D Maker Desktop Window for UE4-Anime-Port."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from PySide6.QtCore import QBuffer, QIODevice, QPoint, QSize, Qt, QThread, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QGuiApplication, QIcon, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSlider,
    QSplitter,
    QStackedWidget,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from tools.ue4_mod_cli.asset_db import (
    create_costume_mod_scaffold,
    enrich_catalog_with_mods,
)
from tools.ue4_mod_cli.card_codec import (
    embed_card_in_png,
    extract_card_from_png,
    list_saved_cards,
)
from tools.ue4_mod_cli.costume_workspace import (
    MASTER_PAK_STEM,
    build_master_costume_pak,
    delete_workspace_entries,
    import_pak_into_workspace,
    load_workspace_manifest,
    rename_workspace_entry,
    set_workspace_entry_enabled,
)
from tools.ue4_mod_cli.graphics_tuner import GRAPHICS_PRESETS, apply_real_game_graphics_preset
from tools.ue4_mod_cli.koikatsu_asset_bridge import (
    KOIKATSU_HAIR_CATEGORIES,
    delete_koikatsu_hair_items,
    import_koikatsu_zipmod_hair,
    load_koikatsu_hair_index,
)
from tools.ue4_mod_cli.part_library import (
    FACE_MAKEUP_PRESETS,
    PART_CATEGORIES,
    STOCKING_PRESETS,
    bake_stocking_overlay_png,
    classify_primitive_layer,
    extract_submesh_gltf_part,
    load_part_library_index,
    split_gltf_into_anatomical_parts,
)
from tools.ue4_mod_cli.vroid_layer_baker import (
    EYE_COLOR_PRESETS,
    HAIR_COLOR_PRESETS,
    SKIN_TONE_PRESETS,
    recolor_face_eyebrow_png,
    recolor_hsv_png,
)
from tools.ue4_mod_cli.mod_catalog import (
    delete_mod,
    import_mod_pak,
    rename_mod,
    scan_mods_dir,
    toggle_mod,
)
from tools.ue4_mod_cli.camera_builder import LIVE_CAMERA_PRESETS, build_camera_master_pak
from tools.ue4_mod_cli.param_builder import build_maker_param_pak
from tools.ue4_mod_cli.bg_capture_launcher import run_direct_dx11_render, run_silent_background_capture
from tools.ue4_mod_cli.s4u_catalog import S4U_SONGS, S4U_STAGES
from tools.ue4_mod_cli.video_capture import (
    CAPTURE_PROFILES,
    capture_game_clip,
    launch_game_in_capture_profile,
    set_runtime_speed,
)

from .gl_viewport import StarlitGLViewport
from .gltf_loader import (
    LoadedModel,
    PakPreviewExtractor,
    apply_pose_to_model,
    load_gltf_model,
    merge_loaded_models,
)

DARK_QSS = """
QMainWindow, QWidget {
    background-color: #131622;
    color: #e9ecf5;
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    font-size: 13px;
}
QListWidget#navRail {
    background-color: #0e1019;
    border-right: 1px solid #262d42;
    outline: none;
    font-size: 13px;
    font-weight: 600;
}
QListWidget#navRail::item {
    padding: 11px 10px;
    margin: 3px 6px;
    border-radius: 8px;
    color: #9ba7c6;
}
QListWidget#navRail::item:selected {
    background-color: rgba(255, 111, 165, 0.22);
    border: 1px solid #ff6fa5;
    color: #ffffff;
}
QListWidget#navRail::item:hover:!selected {
    background-color: #1b2030;
    color: #ffffff;
}
QFrame#cardBox {
    background-color: #1a1f2e;
    border: 1px solid #2a324a;
    border-radius: 10px;
}
QLabel#secTitle {
    color: #ff6fa5;
    font-weight: bold;
    font-size: 13px;
    padding: 3px 0;
}
QPushButton {
    background-color: #22283a;
    border: 1px solid #323b56;
    border-radius: 7px;
    padding: 6px 10px;
    color: #eef1fa;
}
QPushButton:hover {
    border-color: #ff6fa5;
    background-color: #283046;
}
QPushButton#primaryBtn {
    background-color: #e94e89;
    border: 1px solid #ff6fa5;
    color: #ffffff;
    font-weight: bold;
    padding: 7px 14px;
}
QPushButton#primaryBtn:hover {
    background-color: #ff5c99;
}
QPushButton#cyanBtn {
    background-color: #2b7de9;
    border: 1px solid #56ccf2;
    color: #ffffff;
    font-weight: bold;
    padding: 6px 12px;
}
QLineEdit, QComboBox, QDoubleSpinBox, QListWidget {
    background-color: #0f121b;
    border: 1px solid #2c354d;
    border-radius: 6px;
    padding: 5px 7px;
    color: #eef1fa;
}
QListWidget#cardGrid {
    background-color: #0d1018;
    border: 1px solid #252c42;
    border-radius: 8px;
    padding: 4px;
    outline: none;
}
QListWidget#cardGrid::item {
    background-color: #171c2b;
    border: 1px solid #2a334d;
    border-radius: 8px;
    padding: 4px;
    margin: 3px;
    color: #e9ecf5;
    font-size: 11px;
}
QListWidget#cardGrid::item:selected {
    background-color: rgba(255, 111, 165, 0.22);
    border: 2px solid #ff6fa5;
    color: #ffffff;
}
QListWidget#cardGrid::item:hover:!selected {
    background-color: #20273b;
    border-color: #56ccf2;
}
QTabWidget::pane {
    border: 1px solid #262d42;
    border-radius: 8px;
    background-color: #131622;
}
QTabBar::tab {
    background-color: #181d2c;
    color: #9ba7c6;
    padding: 7px 14px;
    margin-right: 4px;
    border-top-left-radius: 7px;
    border-top-right-radius: 7px;
    font-weight: bold;
}
QTabBar::tab:selected {
    background-color: #262e46;
    color: #ffffff;
    border-bottom: 2px solid #ff6fa5;
}
QSlider::groove:horizontal {
    height: 6px;
    background: #283046;
    border-radius: 3px;
}
QSlider::sub-page:horizontal {
    background: #ff6fa5;
    border-radius: 3px;
}
QSlider::handle:horizontal {
    background: #ffffff;
    border: 2px solid #ff6fa5;
    width: 14px;
    margin: -5px 0;
    border-radius: 8px;
}
"""


class SliderRow(QFrame):
    """Koikatsu-style synced Slider + SpinBox + Reset button widget with zero text clipping."""

    def __init__(
        self,
        label: str,
        min_val: float,
        max_val: float,
        step: float,
        default_val: float,
        on_change,
        decimals: int = 2,
        tooltip: str = "",
    ) -> None:
        super().__init__()
        self.setObjectName("cardBox")
        self._default = default_val
        self._scale = round(1.0 / step) if step < 1.0 else 1
        self._on_change = on_change
        self._updating = False

        if tooltip:
            self.setToolTip(tooltip)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 8, 10, 8)
        lay.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(8)
        lbl = QLabel(label)
        lbl.setWordWrap(True)
        lbl.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        rst = QPushButton("重置")
        rst.setFixedWidth(54)
        rst.clicked.connect(lambda: self.set_value(self._default))
        top.addWidget(lbl, 1)
        top.addWidget(rst, 0)
        lay.addLayout(top)

        bot = QHBoxLayout()
        bot.setSpacing(8)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setMinimum(int(round(min_val * self._scale)))
        self.slider.setMaximum(int(round(max_val * self._scale)))
        self.spin = QDoubleSpinBox()
        self.spin.setDecimals(decimals)
        self.spin.setRange(min_val, max_val)
        self.spin.setSingleStep(step)
        self.spin.setMinimumWidth(88)
        self.spin.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

        self.slider.valueChanged.connect(self._from_slider)
        self.spin.valueChanged.connect(self._from_spin)
        bot.addWidget(self.slider, 1)
        bot.addWidget(self.spin, 0)
        lay.addLayout(bot)

        self.set_value(default_val, notify=False)

    def _from_slider(self, iv: int) -> None:
        if self._updating:
            return
        self._updating = True
        val = iv / self._scale
        self.spin.setValue(val)
        self._updating = False
        self._on_change(val)

    def _from_spin(self, val: float) -> None:
        if self._updating:
            return
        self._updating = True
        self.slider.setValue(int(round(val * self._scale)))
        self._updating = False
        self._on_change(val)

    def set_value(self, val: float, notify: bool = True) -> None:
        self._updating = True
        self.spin.setValue(val)
        self.slider.setValue(int(round(val * self._scale)))
        self._updating = False
        if notify:
            self._on_change(val)


def _configure_compact_combo(cb: QComboBox, min_chars: int = 12) -> None:
    """Prevent long QComboBox items from forcing parent scroll areas wider than the splitter."""
    cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    cb.setMinimumContentsLength(min_chars)


class _DraggableBarFrame(QFrame):
    """Allows dragging the window from any empty spot on the dark top/bottom studio bars."""

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            win = self.window()
            wh = win.windowHandle() if win else None
            if wh is not None:
                wh.startSystemMove()
                event.accept()
                return
        super().mousePressEvent(event)


class StarlitMakerWindow(QMainWindow):
    """Native Qt6 + OpenGL 3D Maker Desktop Studio for Starlit Season."""

    def __init__(self, config_path: Path) -> None:
        super().__init__()
        self.config_path = config_path.resolve()
        self.repo_root = self.config_path.parent
        self.cfg = json.loads(self.config_path.read_text(encoding="utf-8")) if self.config_path.exists() else {}

        self.setWindowTitle("UE4-Anime-Port Studio — 星耀季节原生 3D 捏人与 Mod 工具箱")
        self.setAcceptDrops(True)
        self.setStyleSheet(DARK_QSS)

        self.state: dict[str, Any] = {
            "name": "StarlitCustom",
            "idol_id": "chr0101",
            "active_costume_id": "cos001A",
            "active_costume_pak": "",
            "active_hair_pak": "",
            "camera": {
                "enabled": True,
                "limit_pitch_down": -100.0,
                "limit_pitch_up": 100.0,
                "limit_yaw": 360.0,
                "bottom_limit": -100.0,
                "limit_zoom_max": 250.0,
                "free_move_xy": 500.0,
                "free_move_height": 500.0,
                "focal_length": 50.0,
            },
            "body": {"enabled": True, "glamor_scale": 1.15},
            "physics": {"enabled": True, "mass_scale": 1.20, "damping_scale": 0.75, "max_velocity_scale": 1.20},
            "system_ui": {"enabled": False, "skip_logo": True, "unlock_stage": True, "extra_options": True},
        }

        self.sliders: dict[str, SliderRow] = {}
        self.catalog_data: dict[str, Any] = {}
        self.asset_db: dict[str, Any] = {}

        self._current_body_model: LoadedModel | None = None
        self._current_face_model: LoadedModel | None = None
        self._current_hair_model: LoadedModel | None = None
        self._current_skin_png: Path | None = None
        self._current_skin_lut_png: Path | None = None
        self._current_pose: str = "idol_idle"
        self._active_mod_pak_path: Path | None = None
        self._current_costume_label: str = ""
        self._shared_bank: dict[str, Path | None] = {}
        self._syncing_idol_ui = False
        self._syncing_submesh_ui = False

        tools_cfg = self.cfg.get("tools", {})
        game_cfg = self.cfg.get("game", {})
        repak_p = Path(tools_cfg.get("repak_exe") or (self.repo_root / "local_assets/tools/repak/repak.exe"))
        umodel_p = Path(tools_cfg.get("umodel_exe") or (self.repo_root / "local_assets/tools/umodel/umodel_64.exe"))
        paks_p = Path(game_cfg["paks_dir"]) if game_cfg.get("paks_dir") else None
        groot_p = Path(game_cfg["game_root"]) if game_cfg.get("game_root") else None
        dumpster_p = self.repo_root / "local_assets/tools/aesdumpster/AESDumpster-Win64.exe"
        cache_dir = self.repo_root / "local_assets" / "preview_cache"

        self.extractor = PakPreviewExtractor(
            repak_exe=repak_p,
            umodel_exe=umodel_p,
            cache_root=cache_dir,
            paks_dir=paks_p,
            aes_key=str(game_cfg.get("aes_key", "")),
            game_root=groot_p,
            aesdumpster_exe=dumpster_p,
        )

        self._build_ui()
        self._fit_to_active_screen()
        self._refresh_all_data()
        self._autoload_initial_3d_character()

    def _fit_to_active_screen(self) -> None:
        """Center window safely inside the active monitor's availableGeometry (accounting for title bar & HiDPI)."""
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if screen is None:
            self.resize(1200, 680)
            return
        avail = screen.availableGeometry()
        title_overhead = 42  # Reserve space for Windows native title bar above client geometry
        border_margin = 24
        client_w = min(max(960, avail.width() - border_margin * 2), 1420)
        client_h = min(max(540, avail.height() - title_overhead - border_margin), 840)
        client_x = avail.left() + max(8, (avail.width() - client_w) // 2)
        extra_y = max(0, (avail.height() - title_overhead - client_h) // 2)
        client_y = avail.top() + title_overhead + extra_y
        self.setGeometry(client_x, client_y, client_w, client_h)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        # Re-clamp if OS window manager pushed frameGeometry above screen top (e.g. stacked multi-monitor gap)
        screen = self.screen() or QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            fg = self.frameGeometry()
            nx, ny = fg.x(), fg.y()
            if fg.top() < avail.top() + 4:
                ny = avail.top() + 8
            if fg.left() < avail.left():
                nx = avail.left() + 8
            if (nx, ny) != (fg.x(), fg.y()):
                self.move(nx, ny)

    @property
    def mods_dir(self) -> Path:
        return Path(self.cfg["game"]["mods_dir"])

    @property
    def work_dir(self) -> Path:
        raw = self.cfg.get("workspace", {}).get("work_dir", "./runs")
        p = Path(raw)
        return p if p.is_absolute() else (self.repo_root / p)

    @property
    def cards_dir(self) -> Path:
        return self.work_dir / "cards"

    @property
    def costume_workspace_dir(self) -> Path:
        return self.repo_root / "local_assets" / "costume_workspace"

    @property
    def part_library_dir(self) -> Path:
        return self.repo_root / "local_assets" / "part_library"

    @property
    def koikatsu_hair_dir(self) -> Path:
        return self.repo_root / "local_assets" / "koikatsu_hair_lib"

    @property
    def custom_hairs_dir(self) -> Path:
        return self.repo_root / "local_assets" / "custom_hairs"

    def _is_unified_workspace_active(self) -> bool:
        return (self.costume_workspace_dir / "manifest.json").exists()

    # ------------------------------------------------------------------
    # UI Construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        central = QWidget()
        self.setCentralWidget(central)
        root_lay = QVBoxLayout(central)
        root_lay.setContentsMargins(0, 0, 0, 0)
        root_lay.setSpacing(0)

        # Top Status Header + Global Quick Idol Switcher (draggable anywhere on empty background)
        header = _DraggableBarFrame()
        header.setStyleSheet("background-color:#0e1019; border-bottom:1px solid #262d42;")
        h_lay = QHBoxLayout(header)
        h_lay.setContentsMargins(12, 6, 12, 6)
        h_lay.setSpacing(8)
        title_lbl = QLabel("✨ 星耀季节 3D 工具箱")
        title_lbl.setStyleSheet("font-weight:bold; font-size:14px; color:#ffffff;")
        h_lay.addWidget(title_lbl)

        h_lay.addSpacing(4)
        h_lay.addWidget(QLabel("当前偶像:"))
        self.header_idol_combo = QComboBox()
        _configure_compact_combo(self.header_idol_combo, 15)
        self.header_idol_combo.setMinimumWidth(235)
        self.header_idol_combo.currentIndexChanged.connect(self._on_header_idol_combo)
        h_lay.addWidget(self.header_idol_combo)

        btn_priv = QPushButton("👕 试穿私服")
        btn_priv.setToolTip("立即试穿当前选中偶像的原版专属私服")
        btn_priv.clicked.connect(self._tryon_current_idol_casual)
        h_lay.addWidget(btn_priv)

        h_lay.addStretch()
        self.mesh_info_lbl = QLabel("3D 模型: 加载中...")
        self.mesh_info_lbl.setStyleSheet("color:#3ddc84; font-size:12px;")
        self.status_lbl = QLabel("初始化中...")
        self.status_lbl.setStyleSheet("color:#56ccf2; font-size:12px;")
        h_lay.addWidget(self.mesh_info_lbl)
        h_lay.addSpacing(10)
        h_lay.addWidget(self.status_lbl)
        root_lay.addWidget(header)

        # Middle Body: Left Navigation Rail + Resizable QSplitter (Inspector | 3D OpenGL Stage)
        mid = QWidget()
        mid_lay = QHBoxLayout(mid)
        mid_lay.setContentsMargins(0, 0, 0, 0)
        mid_lay.setSpacing(0)

        self.nav_rail = QListWidget()
        self.nav_rail.setObjectName("navRail")
        self.nav_rail.setFixedWidth(136)
        self.nav_rail.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        nav_items = [
            "🎥 01 镜头",
            "🧍 02 身体",
            "✨ 03 物理",
            "👗 04 服装",
            "💇 05 脸发",
            "⚙️ 06 系统",
            "🃏 卡片库",
            "🧩 Mod管理",
        ]
        for label in nav_items:
            self.nav_rail.addItem(label)
        self.nav_rail.currentRowChanged.connect(self._on_nav_changed)
        mid_lay.addWidget(self.nav_rail)

        splitter = QSplitter(Qt.Orientation.Horizontal)
        self.stack = QStackedWidget()
        self.stack.setMinimumWidth(460)
        self.stack.setMaximumWidth(780)

        self.stack.addWidget(self._build_camera_page())
        self.stack.addWidget(self._wrap_scroll(self._build_body_page()))
        self.stack.addWidget(self._wrap_scroll(self._build_physics_page()))
        self.stack.addWidget(self._build_costumes_page())
        self.stack.addWidget(self._build_hair_face_page())
        self.stack.addWidget(self._wrap_scroll(self._build_system_page()))
        self.stack.addWidget(self._build_cards_page())
        self.stack.addWidget(self._build_mods_page())

        self.viewport = StarlitGLViewport()
        self.viewport.setMinimumWidth(360)
        splitter.addWidget(self.stack)
        splitter.addWidget(self.viewport)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([560, 520])

        mid_lay.addWidget(splitter, 1)
        root_lay.addWidget(mid, 1)

        # Bottom Action Toolbar (compact so 1280 logical px @ 200% DPI never clips any button; also draggable)
        footer = _DraggableBarFrame()
        footer.setStyleSheet("background-color:#0e1019; border-top:1px solid #262d42;")
        f_lay = QHBoxLayout(footer)
        f_lay.setContentsMargins(12, 7, 12, 7)
        f_lay.setSpacing(6)

        f_lay.addWidget(QLabel("机位:"))
        for lbl, mode in [("全身", "full"), ("半身", "upper"), ("特写", "face"), ("低角", "low"), ("背面", "back")]:
            b = QPushButton(lbl)
            b.clicked.connect(lambda _=False, m=mode: self.viewport.set_view_preset(m))
            f_lay.addWidget(b)

        self.pose_combo = QComboBox()
        self.pose_combo.setToolTip("切换 3D 骨骼站姿（实时线性蒙皮）")
        self.pose_combo.addItem("站姿: 偶像自然", "idol_idle")
        self.pose_combo.addItem("站姿: A-Pose", "a_pose")
        self.pose_combo.addItem("站姿: T-Pose", "t_pose")
        self.pose_combo.currentIndexChanged.connect(self._on_pose_changed)
        f_lay.addWidget(self.pose_combo)

        self.light_combo = QComboBox()
        self.light_combo.setToolTip("切换舞台光照与氛围")
        self.light_combo.addItem("灯光: 舞台暖光", "stage_warm")
        self.light_combo.addItem("灯光: 柔光棚", "studio_soft")
        self.light_combo.addItem("灯光: 自然光", "daylight")
        self.light_combo.currentIndexChanged.connect(self._on_light_changed)
        f_lay.addWidget(self.light_combo)

        self.chk_outline = QCheckBox("描边")
        self.chk_outline.setChecked(True)
        self.chk_outline.toggled.connect(self._toggle_outline)
        f_lay.addWidget(self.chk_outline)

        self.chk_grid = QCheckBox("网格")
        self.chk_grid.setChecked(True)
        self.chk_grid.toggled.connect(self._toggle_grid)
        f_lay.addWidget(self.chk_grid)

        f_lay.addStretch()

        btn_import_card = QPushButton("📂 读卡")
        btn_import_card.setToolTip("从 PNG 人物/方案卡片读取参数与角色配置")
        btn_import_card.clicked.connect(self._import_card_dialog)
        f_lay.addWidget(btn_import_card)

        btn_save_card = QPushButton("📸 存卡")
        btn_save_card.setObjectName("cyanBtn")
        btn_save_card.setToolTip("保存当前 3D 形象与参数为 PNG 人物卡片")
        btn_save_card.clicked.connect(self._save_png_card)
        f_lay.addWidget(btn_save_card)

        btn_launch_game = QPushButton("🚀 实机")
        btn_launch_game.setToolTip("一键启动本地全存档版《偶像大师 星耀季节》实机测试当前 Mod")
        btn_launch_game.clicked.connect(self._launch_local_game)
        f_lay.addWidget(btn_launch_game)

        self.btn_build = QPushButton("⚡ 生成并部署 .pak")
        self.btn_build.setObjectName("primaryBtn")
        self.btn_build.setToolTip("按已勾选分类独立编译 zz_01..zz_06 Mod 包并部署到 ~mods")
        self.btn_build.clicked.connect(self._build_and_deploy_paks)
        f_lay.addWidget(self.btn_build)

        root_lay.addWidget(footer)
        self.nav_rail.setCurrentRow(1)  # Open on 02 身体 & 角色切换 so idol + body controls are front and center

    def _wrap_scroll(self, inner: QWidget) -> QScrollArea:
        inner.setMinimumWidth(0)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sc.setFrameShape(QFrame.Shape.NoFrame)
        sc.setWidget(inner)
        return sc

    def _on_nav_changed(self, idx: int) -> None:
        if idx >= 0:
            self.stack.setCurrentIndex(idx)
            if idx == 6:
                self._reload_cards_list()

    # ------------------------------------------------------------------
    # Pages 01 - 06, Cards, Mods
    # ------------------------------------------------------------------
    def _build_camera_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        w = QWidget()
        w.setMinimumWidth(0)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(10)

        head = QHBoxLayout()
        t = QLabel("🎥 01 镜头与自动导播 (zz_01_Camera_P)")
        t.setObjectName("secTitle")
        self.chk_en_cam = QCheckBox("生成此分类包")
        self.chk_en_cam.setChecked(True)
        self.chk_en_cam.toggled.connect(lambda v: self.state["camera"].__setitem__("enabled", v))
        head.addWidget(t, 1)
        head.addWidget(self.chk_en_cam, 0)
        lay.addLayout(head)

        btn_apply_cam = QPushButton("⚡ 一键生成并应用 01 镜头实机包 (Pak V4 · 0冲突)")
        btn_apply_cam.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_apply_cam.setStyleSheet(
            "QPushButton { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #2563eb, stop:1 #7c3aed); "
            "color: #ffffff; font-weight: 700; font-size: 12px; padding: 8px 12px; border-radius: 8px; border: none; }"
            "QPushButton:hover { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 #3b82f6, stop:1 #8b5cf6); }"
        )
        btn_apply_cam.clicked.connect(self._on_apply_camera_pak)
        lay.addWidget(btn_apply_cam)

        # ---- Card 1: 3 Independent S4U Live Camera Slots (All Auto-Switching!) ----
        live_box = QFrame()
        live_box.setObjectName("cardBox")
        lb = QVBoxLayout(live_box)
        lb.setContentsMargins(10, 10, 10, 10)
        lb.setSpacing(7)
        lbl_l = QLabel("🎬 S4U Live 机位槽位配置（1 固定斜角仰拍 + 1 自动切镜 + 1 舞台全景）")
        lbl_l.setStyleSheet("color: #f472b6; font-weight: 700; font-size: 12px;")
        lbl_l.setWordWrap(True)
        lb.addWidget(lbl_l)

        tip_l = QLabel("说明：按 Tab 切到 FOLLOW 模式即进入参考图 01/02 的真斜角低仰拍（含降焦高表）；槽位 1 保留 1 个自动切镜。")
        tip_l.setWordWrap(True)
        tip_l.setStyleSheet("color: #9ba7c6; font-size: 11px;")
        lb.addWidget(tip_l)

        self.cam_slot_combos: dict[str, QComboBox] = {}
        slot_defs = [
            ("slot_normal", "机位槽 1 · 自动切镜槽 (NORMAL)", "orbit_side_auto"),
            ("slot_follow", "机位槽 2 · 真斜角低仰拍固定 (FOLLOW · 按Tab)", "diagonal_low_fixed"),
            ("slot_stage", "机位槽 3 · 舞台全景固定 (STAGE)", "stage_fixed_wide"),
        ]
        for skey, sname, default_style in slot_defs:
            row_w = QWidget()
            rlay = QVBoxLayout(row_w)
            rlay.setContentsMargins(0, 2, 0, 2)
            rlay.setSpacing(3)
            slbl = QLabel(sname)
            slbl.setStyleSheet("color: #dbe4ff; font-size: 11px; font-weight: 600;")
            cb = QComboBox()
            _configure_compact_combo(cb, 8)
            for pid, pdata in LIVE_CAMERA_PRESETS.items():
                cb.addItem(pdata["label"], pid)
            def_idx = cb.findData(default_style)
            if def_idx >= 0:
                cb.setCurrentIndex(def_idx)
            self.cam_slot_combos[skey] = cb
            rlay.addWidget(slbl)
            rlay.addWidget(cb)
            lb.addWidget(row_w)

        self.sliders["live_cut_interval"] = SliderRow(
            "3 槽位统一自动切镜间隔 (秒)", 1.5, 8.0, 0.5, 3.5,
            lambda v: self.state["camera"].__setitem__("live_cut_interval", v), decimals=1,
            tooltip="越小切镜越紧凑有活力（3.0~4.0s 最像自动导播）",
        )
        self.sliders["live_pitch_bias"] = SliderRow(
            "全局仰俯角微调 Pitch (°)", -20, 20, 1, 0,
            lambda v: self.state["camera"].__setitem__("live_pitch_bias", v), decimals=0,
            tooltip="在各槽位基础角度上整体微调（负值更低仰拍，正值更高俯拍）",
        )
        self.sliders["live_distance_mult"] = SliderRow(
            "全局机位距离倍率", 0.60, 1.50, 0.05, 1.00,
            lambda v: self.state["camera"].__setitem__("live_distance_mult", v), decimals=2,
            tooltip="整体拉近(<1.0)或拉远(>1.0)所有机位",
        )
        self.sliders["live_aperture"] = SliderRow(
            "全局景深光圈 (0=按槽位默认)", 0.0, 12.0, 0.2, 0.0,
            lambda v: self.state["camera"].__setitem__("live_aperture", v), decimals=1,
            tooltip="0 = 各槽位使用自身最佳光圈；>0 则统一强制光圈值",
        )
        for k in ("live_cut_interval", "live_pitch_bias", "live_distance_mult", "live_aperture"):
            lb.addWidget(self.sliders[k])
        lay.addWidget(live_box)

        # ---- Card 2: Route B Fast 720p / HD & 1x/2x/3x Video Capture Lab ----
        cap_box = QFrame()
        cap_box.setObjectName("cardBox")
        cb_lay = QVBoxLayout(cap_box)
        cb_lay.setContentsMargins(10, 10, 10, 10)
        cb_lay.setSpacing(6)
        lbl_cap = QLabel("🎞️ 路线 B · 引擎内 DX11 直出与实机快测")
        lbl_cap.setStyleSheet("color: #38bdf8; font-weight: 700; font-size: 12px;")
        cb_lay.addWidget(lbl_cap)

        def _shrink_combo(cb: QComboBox, min_chars: int = 5) -> None:
            cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
            cb.setMinimumContentsLength(min_chars)
            cb.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)

        cap_row1 = QHBoxLayout()
        cap_row1.setSpacing(5)
        self.cap_profile_combo = QComboBox()
        _configure_compact_combo(self.cap_profile_combo, 6)
        _shrink_combo(self.cap_profile_combo, 8)
        for pk, pinfo in CAPTURE_PROFILES.items():
            self.cap_profile_combo.addItem(pinfo["label"], pk)
        self.cap_speed_combo = QComboBox()
        _configure_compact_combo(self.cap_speed_combo, 6)
        _shrink_combo(self.cap_speed_combo, 5)
        for slbl, sval in [("1x 原速", 1.0), ("2x 快测", 2.0), ("3x 极速", 3.0)]:
            self.cap_speed_combo.addItem(slbl, sval)
        self.cap_speed_combo.setCurrentIndex(1)
        self.cap_dur_combo = QComboBox()
        _configure_compact_combo(self.cap_dur_combo, 6)
        _shrink_combo(self.cap_dur_combo, 5)
        for dlbl, dval in [("15秒", 15.0), ("30秒", 30.0), ("60秒", 60.0), ("120秒全曲", 120.0)]:
            self.cap_dur_combo.addItem(dlbl, dval)
        self.cap_dur_combo.setCurrentIndex(1)
        cap_row1.addWidget(self.cap_profile_combo, 3)
        cap_row1.addWidget(self.cap_speed_combo, 2)
        cap_row1.addWidget(self.cap_dur_combo, 2)
        cb_lay.addLayout(cap_row1)

        # S4U Direct Song / Stage / 5-Idol Unit Selector (2-row compact grid, zero horizontal overflow!)
        s4u_row_ss = QHBoxLayout()
        s4u_row_ss.setSpacing(5)
        self.cap_song_combo = QComboBox()
        _configure_compact_combo(self.cap_song_combo, 10)
        _shrink_combo(self.cap_song_combo, 8)
        for sid, slbl in S4U_SONGS:
            self.cap_song_combo.addItem(slbl, sid)
        self.cap_stage_combo = QComboBox()
        _configure_compact_combo(self.cap_stage_combo, 10)
        _shrink_combo(self.cap_stage_combo, 8)
        for stid, stlbl in S4U_STAGES:
            self.cap_stage_combo.addItem(stlbl, stid)
        s4u_row_ss.addWidget(self.cap_song_combo, 1)
        s4u_row_ss.addWidget(self.cap_stage_combo, 1)
        cb_lay.addLayout(s4u_row_ss)

        s4u_grid_idols = QGridLayout()
        s4u_grid_idols.setHorizontalSpacing(4)
        s4u_grid_idols.setVerticalSpacing(4)
        self.cap_idol_combos: list[QComboBox] = []
        for idx, slot_lbl in enumerate(["C位", "2号", "3号", "4号", "5号"]):
            cb_i = QComboBox()
            _configure_compact_combo(cb_i, 10)
            _shrink_combo(cb_i, 5)
            cb_i.addItem(f"{slot_lbl}:沿用", "")
            self.cap_idol_combos.append(cb_i)
            s4u_grid_idols.addWidget(cb_i, idx // 3, idx % 3)
        cb_lay.addLayout(s4u_grid_idols)

        self.chk_cap_final = QCheckBox("1:1 正式成品模式（存 output/，取消则存 tmp/）")
        self.chk_cap_final.setChecked(False)
        self.chk_cap_final.setStyleSheet("color: #cbd5e1; font-size: 11px;")
        cb_lay.addWidget(self.chk_cap_final)

        cap_row2 = QHBoxLayout()
        cap_row2.setSpacing(6)
        btn_launch_cap = QPushButton("🚀 按此画质启动")
        btn_launch_cap.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_launch_cap.clicked.connect(self._on_launch_capture_game)
        btn_grab_clip = QPushButton("🔴 抓取还原 MP4")
        btn_grab_clip.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_grab_clip.setStyleSheet(
            "QPushButton { background: #9f1239; color: #ffffff; font-weight: 700; "
            "border-radius: 7px; padding: 6px 8px; border: 1px solid #fb7185; }"
            "QPushButton:hover { background: #be123c; }"
        )
        btn_grab_clip.clicked.connect(self._on_capture_game_clip)
        cap_row2.addWidget(btn_launch_cap, 1)
        cap_row2.addWidget(btn_grab_clip, 1)
        cb_lay.addLayout(cap_row2)

        self.btn_silent_bg_cap = QPushButton("🎬 引擎内 DX11 直出 MP4（零掉帧 · 不抢鼠）")
        self.btn_silent_bg_cap.setToolTip(
            "专用后台 DX11 显存直取模式：自动选歌/舞台/5人编队、固定步长零掉帧、零窗口边框、不抢占鼠标与焦点"
        )
        self.btn_silent_bg_cap.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_silent_bg_cap.setStyleSheet(
            "QPushButton { background: #0f766e; color: #ffffff; font-weight: 700; "
            "border-radius: 7px; padding: 7px 10px; border: 1px solid #2dd4bf; }"
            "QPushButton:hover { background: #0d9488; }"
            "QPushButton:disabled { background: #334155; color: #94a3b8; border-color: #475569; }"
        )
        self.btn_silent_bg_cap.clicked.connect(self._on_silent_bg_capture)
        cb_lay.addWidget(self.btn_silent_bg_cap)

        cap_tip = QLabel("专用后台录制模式仅在点击绿色按钮时注入防抢鼠/防暂停钩子；平时玩游戏完全不加载。热键：F6=1x / F7=2x / F8=3x。")
        cap_tip.setWordWrap(True)
        cap_tip.setStyleSheet("color: #8ea0c8; font-size: 10.5px;")
        cb_lay.addWidget(cap_tip)
        lay.addWidget(cap_box)

        # ---- Compact Optional Photo Mode Unlock (kept minimal, out of the way) ----
        photo_box = QFrame()
        photo_box.setObjectName("cardBox")
        pb = QVBoxLayout(photo_box)
        pb.setContentsMargins(10, 8, 10, 8)
        pb.setSpacing(4)
        phead = QHBoxLayout()
        lbl_p = QLabel("📷 附带：自由拍照模式默认 360° 完全解锁")
        lbl_p.setStyleSheet("color: #8ea0c8; font-weight: 600; font-size: 11px;")
        self.chk_cam_no_hide = QCheckBox("贴脸不隐身")
        self.chk_cam_no_hide.setChecked(True)
        phead.addWidget(lbl_p, 1)
        phead.addWidget(self.chk_cam_no_hide, 0)
        pb.addLayout(phead)
        lay.addWidget(photo_box)

        # Hidden compatibility sliders so card save/load stays 100% compatible
        self.sliders["limit_pitch_down"] = SliderRow("最低俯仰角 (°)", -180, 0, 5, -180, lambda v: self._set_cam("limit_pitch_down", v), decimals=0)
        self.sliders["limit_pitch_up"] = SliderRow("最高仰角 (°)", 10, 180, 5, 180, lambda v: self._set_cam("limit_pitch_up", v), decimals=0)
        self.sliders["bottom_limit"] = SliderRow("最低机位高度", -300, 100, 10, -180, lambda v: self._set_cam("bottom_limit", v), decimals=0)
        self.sliders["limit_zoom_max"] = SliderRow("最大缩放距离", 100, 500, 10, 500, lambda v: self._set_cam("limit_zoom_max", v), decimals=0)
        self.sliders["focal_length"] = SliderRow("默认镜头焦距 (mm)", 20, 120, 2, 50, lambda v: self._set_cam("focal_length", v), decimals=0)
        self.sliders["photo_speed_scale"] = SliderRow("自由镜头移速倍率", 0.50, 2.50, 0.10, 1.00, lambda v: self.state["camera"].__setitem__("photo_speed_scale", v), decimals=1)

        lay.addStretch()
        scroll.setWidget(w)
        return scroll

    def _on_apply_camera_pak(self) -> None:
        repak = Path(self.cfg.get("tools", {}).get("repak_exe", ""))
        if not repak.exists():
            repak = self.repo_root / "local_assets" / "tools" / "repak" / "repak.exe"
        retail_tpl = self.repo_root / "local_assets" / "camera_templates" / "retail"
        s_norm = str(self.cam_slot_combos["slot_normal"].currentData())
        s_foll = str(self.cam_slot_combos["slot_follow"].currentData())
        s_stag = str(self.cam_slot_combos["slot_stage"].currentData())
        photo_cfg = {
            "disable_close_hide": self.chk_cam_no_hide.isChecked(),
            "pitch_limit": 180.0,
            "limit_bottom": -180.0,
            "zoom_max": 500.0,
        }
        live_cfg = {
            "slot_normal": s_norm,
            "slot_follow": s_foll,
            "slot_stage": s_stag,
            "cut_interval_sec": self.sliders["live_cut_interval"].value(),
            "pitch_bias": self.sliders["live_pitch_bias"].value(),
            "distance_mult": self.sliders["live_distance_mult"].value(),
            "aperture": self.sliders["live_aperture"].value(),
        }
        try:
            res = build_camera_master_pak(
                retail_template_dir=retail_tpl,
                mods_dir=self.mods_dir,
                repak_exe=repak,
                photo_cfg=photo_cfg,
                live_cfg=live_cfg,
                archive_old_dir=self.repo_root / "待移除" / "07_归档的旧镜头Mod",
            )
            self._refresh_all_data()
            ls = res["live_summary"]
            QMessageBox.information(
                self,
                "01 三槽位自动切镜包已生成 (Pak V4)",
                f"已部署：{res['out_pak']}\n\n"
                f"• 常规/定点槽 → {LIVE_CAMERA_PRESETS[s_norm]['label']}\n"
                f"• 跟随/直拍槽 → {LIVE_CAMERA_PRESETS[s_foll]['label']}\n"
                f"• 舞台移动槽 → {LIVE_CAMERA_PRESETS[s_stag]['label']}\n"
                f"• 自动切镜间隔：{ls['cut_interval_sec']:.1f}s（已修补 {ls['patched_rotators']} 组角度 + {ls['patched_floats']} 项参数）\n\n"
                f"重启游戏进 S4U Live，切换除「自动」外的 3 个机位即可实时体验 3 种不同角度的自动切镜！",
            )
        except Exception as exc:
            QMessageBox.warning(self, "生成镜头包失败", str(exc))

    def _on_launch_capture_game(self) -> None:
        game_exe = (
            self.repo_root
            / "local_assets"
            / "THE IDOLM@STER STARLIT SEASON"
            / "StarlitSeason"
            / "Binaries"
            / "Win64"
            / "StarlitSeason-Win64-Shipping.exe"
        )
        prof = str(self.cap_profile_combo.currentData() or "720p_window")
        try:
            launch_game_in_capture_profile(game_exe, prof, repo_root=self.repo_root, auto_s4u=True)
            self.status_lbl.setText(f"已启动游戏：{CAPTURE_PROFILES[prof]['label']}（自动进 S4U）")
        except Exception as exc:
            QMessageBox.warning(self, "启动游戏失败", str(exc))

    def _on_capture_game_clip(self) -> None:
        prof = str(self.cap_profile_combo.currentData() or "720p_window")
        spd = float(self.cap_speed_combo.currentData() or 2.0)
        dur = float(self.cap_dur_combo.currentData() or 30.0)
        wall = max(3.0, dur / spd)
        self.status_lbl.setText(f"正在抓取 {prof} ({spd:.0f}x 倍速，预计耗时 {wall:.0f}s)...")
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        QApplication.processEvents()
        try:
            res = capture_game_clip(
                repo_root=self.repo_root,
                live_duration_sec=dur,
                speed=spd,
                tag=prof,
            )
            self.status_lbl.setText(f"录制完成：{Path(res['out_mp4']).name} ({res['size_mb']} MB)")
            out_p = Path(res["out_mp4"])
            subprocess.Popen(["explorer", "/select,", str(out_p)])
            QMessageBox.information(
                self,
                "实机测试视频已生成",
                f"文件：{out_p.name} ({res['size_mb']} MB)\n"
                f"编码器：{res['encoder']} | 原速时长：~{res['live_duration_sec']:.0f}s（实际仅耗时 {res['wall_sec']:.1f}s！）\n"
                f"已自动还原游戏为 1.0x 原速，并为您打开视频所在文件夹。",
            )
        except Exception as exc:
            QMessageBox.warning(self, "抓取视频失败", str(exc))
        finally:
            QApplication.restoreOverrideCursor()

    def _on_silent_bg_capture(self) -> None:
        game_exe = (
            self.repo_root
            / "local_assets"
            / "THE IDOLM@STER STARLIT SEASON"
            / "StarlitSeason"
            / "Binaries"
            / "Win64"
            / "StarlitSeason-Win64-Shipping.exe"
        )
        prof = str(self.cap_profile_combo.currentData() or "720p_window")
        dur = float(self.cap_dur_combo.currentData() or 30.0)
        song_id = str(self.cap_song_combo.currentData() or "")
        stage_id = str(self.cap_stage_combo.currentData() or "")
        idol_ids = [str(cb.currentData() or "") for cb in self.cap_idol_combos]
        if not any(idol_ids):
            idol_ids = []
        is_final = self.chk_cap_final.isChecked()
        self.btn_silent_bg_cap.setEnabled(False)
        self.status_lbl.setText(
            f"DX11 引擎内直出渲染中（{prof} · {song_id or '原曲'} / {stage_id or '原舞台'} · "
            f"{'output/ 成品' if is_final else 'tmp/ 快测'}）..."
        )

        class _SilentCaptureWorker(QThread):
            done = Signal(object, str)

            def __init__(
                self,
                repo_root: Path,
                exe: Path,
                p: str,
                d: float,
                sng: str,
                stg: str,
                idols: list[str],
                final_flag: bool,
            ) -> None:
                super().__init__()
                self._repo_root = repo_root
                self._exe = exe
                self._p = p
                self._d = d
                self._sng = sng
                self._stg = stg
                self._idols = idols
                self._final = final_flag

            def run(self) -> None:
                try:
                    res = run_direct_dx11_render(
                        repo_root=self._repo_root,
                        game_exe=self._exe,
                        profile_key=self._p,
                        live_duration_sec=self._d,
                        target_fps=60,
                        use_fixed_timestep=True,
                        hide_hud=True,
                        tag_prefix="final_1x" if self._final else "dx11_direct",
                        s4u_song=self._sng,
                        s4u_stage=self._stg,
                        s4u_idols=self._idols,
                        is_final=self._final,
                    )
                    self.done.emit(res, "")
                except Exception as exc:
                    self.done.emit(None, str(exc))

        self._bg_cap_worker = _SilentCaptureWorker(
            self.repo_root, game_exe, prof, dur, song_id, stage_id, idol_ids, is_final
        )

        def _on_done(res: Any, err: str) -> None:
            self.btn_silent_bg_cap.setEnabled(True)
            if err or not res:
                self.status_lbl.setText("DX11 引擎内直出渲染失败")
                QMessageBox.warning(self, "DX11 引擎内直出渲染失败", err or "未生成视频文件")
                return
            out_p = Path(res["out_mp4"])
            self.status_lbl.setText(f"直出渲染完成：{out_p.name} ({res['size_mb']} MB · {res['speed_ratio']}x 实时)")
            subprocess.Popen(["explorer", "/select,", str(out_p)])
            QMessageBox.information(
                self,
                "DX11 引擎内直出渲染完成",
                f"文件：{out_p.name} ({res['size_mb']} MB)\n"
                f"纯无边框分辨率：{res['resolution']} @ {res['fps']}fps | 编码器：{res['encoder']}\n"
                f"渲染帧数：{res['frames']} 帧 ({res['live_duration_sec']:.1f}s 成片) · 实际仅耗时 {res['wall_sec']:.1f}s（{res['speed_ratio']}x 实时倍率）\n"
                f"全程 1.0x 原生精确物理、零掉帧、零窗口边框、未抢占鼠标与焦点。",
            )

        self._bg_cap_worker.done.connect(_on_done)
        self._bg_cap_worker.start()

    def _build_body_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        t0 = QLabel("方案与 3D 偶像角色切换")
        t0.setObjectName("secTitle")
        lay.addWidget(t0)

        info_box = QFrame()
        info_box.setObjectName("cardBox")
        ib_lay = QVBoxLayout(info_box)
        ib_lay.setContentsMargins(12, 10, 12, 10)
        ib_lay.setSpacing(6)
        ib_lay.addWidget(QLabel("方案 / 卡片名称:"))
        self.name_edit = QLineEdit("StarlitCustom")
        self.name_edit.textChanged.connect(lambda s: self.state.__setitem__("name", s.strip() or "StarlitCustom"))
        ib_lay.addWidget(self.name_edit)

        ib_lay.addWidget(QLabel("切换当前 3D 偶像 (实时加载原版真脸部 / 眼睛 / 发型):"))
        self.idol_combo = QComboBox()
        _configure_compact_combo(self.idol_combo, 14)
        self.idol_combo.currentIndexChanged.connect(self._on_idol_combo)
        ib_lay.addWidget(self.idol_combo)
        lay.addWidget(info_box)

        head = QHBoxLayout()
        t = QLabel("02 体型与胸围 (zz_02_Body_Skin)")
        t.setObjectName("secTitle")
        self.chk_en_body = QCheckBox("生成此分类包")
        self.chk_en_body.setChecked(True)
        self.chk_en_body.toggled.connect(lambda v: self.state["body"].__setitem__("enabled", v))
        head.addWidget(t, 1)
        head.addWidget(self.chk_en_body, 0)
        lay.addLayout(head)

        pgrid = QGridLayout()
        for idx, (lbl, val) in enumerate([
            ("纤细 (0.75x)", 0.75),
            ("原版标准 (1.0x)", 1.0),
            ("丰满 (1.35x)", 1.35),
            ("极致 (1.75x)", 1.75),
        ]):
            b = QPushButton(lbl)
            b.clicked.connect(lambda _=False, g=val: self.sliders["glamor_scale"].set_value(g))
            pgrid.addWidget(b, idx // 2, idx % 2)
        lay.addLayout(pgrid)

        self.sliders["glamor_scale"] = SliderRow(
            "胸围形态倍率 (glamor 实时 3D 变形)",
            0.40,
            2.20,
            0.05,
            1.15,
            self._on_glamor_changed,
            tooltip="写入 MD_BodyType.uasset 的 glamor 形态键倍率，并在右侧 3D 视口实时预览变形",
        )
        lay.addWidget(self.sliders["glamor_scale"])
        lay.addStretch()
        return w

    def _build_physics_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        head = QHBoxLayout()
        t = QLabel("03 胸部物理参数 (zz_03_Physics)")
        t.setObjectName("secTitle")
        self.chk_en_phys = QCheckBox("生成此分类包")
        self.chk_en_phys.setChecked(True)
        self.chk_en_phys.toggled.connect(lambda v: self.state["physics"].__setitem__("enabled", v))
        head.addWidget(t, 1)
        head.addWidget(self.chk_en_phys, 0)
        lay.addLayout(head)

        pgrid = QGridLayout()
        for idx, (lbl, vals) in enumerate([
            ("原版默认", (1.0, 1.0, 1.0)),
            ("自然柔和", (1.25, 0.75, 1.2)),
            ("强弹性晃动", (1.6, 0.50, 1.5)),
        ]):
            b = QPushButton(lbl)
            b.clicked.connect(lambda _=False, vs=vals: self._apply_phys_preset(*vs))
            pgrid.addWidget(b, idx // 2, idx % 2)
        btn_test = QPushButton("💓 测试 3D 弹性晃动")
        btn_test.setObjectName("cyanBtn")
        btn_test.clicked.connect(lambda: self.viewport.trigger_bounce(self.state["physics"]["max_velocity_scale"]))
        pgrid.addWidget(btn_test, 1, 1)
        lay.addLayout(pgrid)

        self.sliders["mass_scale"] = SliderRow(
            "质量惯性倍率 (Mass)", 0.4, 2.5, 0.05, 1.20, lambda v: self._set_phys("mass_scale", v)
        )
        self.sliders["damping_scale"] = SliderRow(
            "阻尼倍率 (越低晃动越持久)", 0.2, 2.0, 0.05, 0.75, lambda v: self._set_phys("damping_scale", v)
        )
        self.sliders["max_velocity_scale"] = SliderRow(
            "最大速度上限倍率", 0.5, 2.5, 0.05, 1.20, lambda v: self._set_phys("max_velocity_scale", v)
        )
        for k in ("mass_scale", "damping_scale", "max_velocity_scale"):
            lay.addWidget(self.sliders[k])
        lay.addStretch()
        return w

    def _build_costumes_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(6)

        self.costume_tabs = QTabWidget()

        # ---------------- Tab 1: Local Mod Costume Visual Card Wall ----------------
        mod_tab = QWidget()
        ml = QVBoxLayout(mod_tab)
        ml.setContentsMargins(8, 8, 8, 8)
        ml.setSpacing(6)

        mod_flt = QHBoxLayout()
        mod_flt.setSpacing(6)
        self.mod_cos_search = QLineEdit()
        self.mod_cos_search.setPlaceholderText("搜索统一服装库（支持 Ctrl/Shift 多选批量删减）...")
        self.mod_cos_search.textChanged.connect(self._populate_tryon_lists)
        self.mod_cos_filter = QComboBox()
        self.mod_cos_filter.addItems(["全部", "已启用", "已禁用", "单品替换", "300合集拆分"])
        self.mod_cos_filter.currentIndexChanged.connect(self._populate_tryon_lists)
        mod_flt.addWidget(self.mod_cos_search, 1)
        mod_flt.addWidget(self.mod_cos_filter, 0)
        ml.addLayout(mod_flt)

        bar = QHBoxLayout()
        bar.setSpacing(4)
        for txt, tip, fn, obj_name in [
            ("➕导入", "导入外部 .pak 或 .zip，自动拆包加入统一服装库", self._import_costume_mod, ""),
            ("✏️改名", "重命名选中服装条目", self._rename_selected_costume_mod, ""),
            ("👁️启停", "启用或禁用选中服装（同槽位自动互斥）", self._toggle_selected_costume_mod, ""),
            ("🗑️删除", "删除选中服装（支持多选批量，移入待移除可找回）", self._delete_selected_costume_mod, ""),
            ("🖼️刷图", "为当前列表缺少缩略图的服装批量生成 3D 预览图", self._generate_all_mod_thumbnails, ""),
            ("⚡同步单Pak", "将当前所有已启用服装合并打包为唯一 zz_04_Costumes_Master_P.pak", self._rebuild_master_costume_pak, "cyanBtn"),
        ]:
            b = QPushButton(txt)
            b.setToolTip(tip)
            if obj_name:
                b.setObjectName(obj_name)
                self.btn_sync_master_pak = b
            b.setStyleSheet("padding: 4px 7px; font-size: 12px;")
            b.clicked.connect(fn)
            bar.addWidget(b)
        ml.addLayout(bar)

        self.tryon_cos_list = QListWidget()
        self.tryon_cos_list.setObjectName("cardGrid")
        self.tryon_cos_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.tryon_cos_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.tryon_cos_list.setMovement(QListWidget.Movement.Static)
        self.tryon_cos_list.setWrapping(True)
        self.tryon_cos_list.setWordWrap(True)
        self.tryon_cos_list.setSpacing(2)
        self.tryon_cos_list.setIconSize(QSize(94, 126))
        self.tryon_cos_list.setGridSize(QSize(114, 170))
        self.tryon_cos_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.tryon_cos_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.tryon_cos_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tryon_cos_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tryon_cos_list.customContextMenuRequested.connect(self._on_costume_mod_context_menu)
        self.tryon_cos_list.itemClicked.connect(self._on_tryon_costume_clicked)
        ml.addWidget(self.tryon_cos_list, 1)

        sub_row = QHBoxLayout()
        sub_row.setSpacing(6)
        self.master_pak_status_lbl = QLabel("唯一服装包: 未合并")
        self.master_pak_status_lbl.setStyleSheet("color:#9ba7c6; font-size:11px;")
        self.submesh_combo = QComboBox()
        _configure_compact_combo(self.submesh_combo, 10)
        self.submesh_combo.setVisible(False)
        self.submesh_combo.currentIndexChanged.connect(self._on_submesh_combo_changed)
        btn_loc = QPushButton("📂 定位")
        btn_loc.setToolTip("在资源管理器中打开选中服装目录或唯一服装 .pak")
        btn_loc.setStyleSheet("padding: 4px 8px; font-size: 12px;")
        btn_loc.clicked.connect(self._reveal_selected_costume_mod)
        btn_ext_gltf = QPushButton("📦 外部glTF")
        btn_ext_gltf.setStyleSheet("padding: 4px 8px; font-size: 12px;")
        btn_ext_gltf.clicked.connect(self._open_external_gltf)
        sub_row.addWidget(self.master_pak_status_lbl, 1)
        sub_row.addWidget(self.submesh_combo, 0)
        sub_row.addWidget(btn_loc, 0)
        sub_row.addWidget(btn_ext_gltf, 0)
        ml.addLayout(sub_row)

        self.costume_tabs.addTab(mod_tab, "🧩 Mod库")

        # ---------------- Tab 2: Official 108 Costumes Visual Card Wall ----------------
        off_tab = QWidget()
        ol = QVBoxLayout(off_tab)
        ol.setContentsMargins(8, 8, 8, 8)
        ol.setSpacing(6)

        search_row = QHBoxLayout()
        search_row.setSpacing(4)
        self.cos_search = QLineEdit()
        self.cos_search.setPlaceholderText("搜索官方服装 (cos001, 私服, 泳装)...")
        self.cos_search.textChanged.connect(self._populate_official_costumes)
        self.cos_filter = QComboBox()
        self.cos_filter.addItems(["全部(去重)", "舞台服", "偶像私服", "含同模变体"])
        self.cos_filter.setToolTip("默认隐藏双叶杏11件同模字样T恤等重复变体；选“含同模变体”可查看全部原始槽位")
        self.cos_filter.currentIndexChanged.connect(self._populate_official_costumes)
        btn_off_thumb = QPushButton("🖼️ 补图")
        btn_off_thumb.setToolTip("为缺少官方图标的私服/原版服装自动渲染真实 3D 缩略图")
        btn_off_thumb.setStyleSheet("padding: 4px 7px; font-size: 12px;")
        btn_off_thumb.clicked.connect(self._on_prewarm_official_icons_btn)
        btn_scaf = QPushButton("🛠️ 脚手架")
        btn_scaf.setToolTip("为当前选中的官方服装槽位生成新 Mod 移植目录脚手架")
        btn_scaf.setStyleSheet("padding: 4px 7px; font-size: 12px;")
        btn_scaf.clicked.connect(self._on_create_scaffold_btn)
        search_row.addWidget(self.cos_search, 1)
        search_row.addWidget(self.cos_filter, 0)
        search_row.addWidget(btn_off_thumb, 0)
        search_row.addWidget(btn_scaf, 0)
        ol.addLayout(search_row)

        self.official_cos_list = QListWidget()
        self.official_cos_list.setObjectName("cardGrid")
        self.official_cos_list.setViewMode(QListWidget.ViewMode.IconMode)
        self.official_cos_list.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.official_cos_list.setMovement(QListWidget.Movement.Static)
        self.official_cos_list.setWrapping(True)
        self.official_cos_list.setWordWrap(True)
        self.official_cos_list.setSpacing(2)
        self.official_cos_list.setIconSize(QSize(94, 94))
        self.official_cos_list.setGridSize(QSize(114, 144))
        self.official_cos_list.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.official_cos_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.official_cos_list.itemClicked.connect(self._on_official_costume_clicked)
        ol.addWidget(self.official_cos_list, 1)

        self.costume_tabs.addTab(off_tab, "👗 原版")

        # ---------------- Tab 3: Koikatsu-Style Layered Wardrobe & Stockings & Zone Editor ----------------
        layer_scroll = QScrollArea()
        layer_scroll.setWidgetResizable(True)
        layer_scroll.setFrameShape(QFrame.Shape.NoFrame)
        layer_w = QWidget()
        ll = QVBoxLayout(layer_w)
        ll.setContentsMargins(8, 8, 8, 8)
        ll.setSpacing(8)

        # A. Stockings / Socks Overlay
        t_stk = QLabel("🧦 丝袜 / 过膝袜 / 渔网袜叠层（实时叠加任意服装）")
        t_stk.setObjectName("secTitle")
        ll.addWidget(t_stk)

        stk_box = QFrame()
        stk_box.setObjectName("cardBox")
        sl = QVBoxLayout(stk_box)
        sl.setContentsMargins(8, 8, 8, 8)
        sl.setSpacing(6)
        stk_grid = QGridLayout()
        stk_grid.setSpacing(4)
        for idx, (pkey, pmeta) in enumerate(STOCKING_PRESETS.items()):
            b = QPushButton(pmeta["label"].split(" (")[0])
            b.setToolTip(pmeta["label"])
            b.setStyleSheet("padding: 4px 6px; font-size: 11px;")
            b.clicked.connect(lambda _=False, k=pkey: self._apply_stocking_preset(k))
            stk_grid.addWidget(b, idx // 4, idx % 4)
        sl.addLayout(stk_grid)
        self.stk_opacity_slider = SliderRow("丝袜浓度 / 丹尼数 (Opacity)", 0.0, 0.96, 0.02, 0.0, self._on_stocking_opacity_changed)
        self.stk_height_slider = SliderRow("袜筒高度 (短袜→过膝→连裤)", 0.25, 0.95, 0.02, 0.78, self._on_stocking_height_changed)
        sl.addWidget(self.stk_opacity_slider)
        sl.addWidget(self.stk_height_slider)
        ll.addWidget(stk_box)

        # B. Current Costume Material Zone Controls + 1-Click Split to Part Library
        t_zn = QLabel("✂️ 当前服装材质分区（显隐 / 染色 / 半透明 / 拆件入库）")
        t_zn.setObjectName("secTitle")
        ll.addWidget(t_zn)

        zn_box = QFrame()
        zn_box.setObjectName("cardBox")
        zl = QVBoxLayout(zn_box)
        zl.setContentsMargins(8, 8, 8, 8)
        zl.setSpacing(6)
        self.zone_list = QListWidget()
        self.zone_list.setMaximumHeight(130)
        zl.addWidget(self.zone_list)
        zn_btns = QHBoxLayout()
        zn_btns.setSpacing(4)
        for txt, fn in [
            ("👁️ 显隐", self._toggle_selected_zone_hidden),
            ("🎨 染色", self._tint_selected_zone),
            ("💧 半透", self._cycle_selected_zone_alpha),
            ("✂️ 智能全拆", self._auto_split_current_costume_parts),
            ("↺ 重置", self._reset_all_zone_overrides),
        ]:
            b = QPushButton(txt)
            b.setStyleSheet("padding: 4px 6px; font-size: 11px;")
            b.clicked.connect(fn)
            zn_btns.addWidget(b)
        zl.addLayout(zn_btns)
        ll.addWidget(zn_box)

        # C. Koikatsu 7-Layer Visual 3D Part Card Wall
        t_asm = QLabel("🧩 恋活式 7 层自由叠穿部件墙（带 3D 缩略图 · 点选即叠穿）")
        t_asm.setObjectName("secTitle")
        ll.addWidget(t_asm)

        asm_box = QFrame()
        asm_box.setObjectName("cardBox")
        al = QVBoxLayout(asm_box)
        al.setContentsMargins(8, 8, 8, 8)
        al.setSpacing(6)

        self._active_part_cat = "tops"
        self._active_layer_parts: dict[str, dict[str, Any]] = {}
        self.part_cat_btns: dict[str, QPushButton] = {}
        cat_grid = QGridLayout()
        cat_grid.setSpacing(4)
        short_cats = [
            ("base_body", "🧍素体"),
            ("underwear", "👙内衣"),
            ("tops", "👕上衣"),
            ("outerwear", "🧥外套"),
            ("bottoms", "👗下装"),
            ("socks_shoes", "🧦袜鞋"),
            ("accessories", "🎀饰品"),
        ]
        for idx, (ck, clbl) in enumerate(short_cats):
            b = QPushButton(clbl)
            b.setCheckable(True)
            b.setChecked(ck == self._active_part_cat)
            b.setStyleSheet("padding: 4px 5px; font-size: 11px;")
            b.clicked.connect(lambda _=False, k=ck: self._select_part_category(k))
            self.part_cat_btns[ck] = b
            cat_grid.addWidget(b, idx // 4, idx % 4)
        btn_clr_lay = QPushButton("🧹清空")
        btn_clr_lay.setToolTip("清空当前所有叠穿层")
        btn_clr_lay.setStyleSheet("padding: 4px 5px; font-size: 11px;")
        btn_clr_lay.clicked.connect(self._clear_layered_wardrobe)
        cat_grid.addWidget(btn_clr_lay, 1, 3)
        al.addLayout(cat_grid)

        self.active_layers_lbl = QLabel("当前已穿: （点击下方部件卡片开始自由叠穿）")
        self.active_layers_lbl.setWordWrap(True)
        self.active_layers_lbl.setStyleSheet("color:#56ccf2; font-size:11px;")
        al.addWidget(self.active_layers_lbl)

        self.part_card_grid = QListWidget()
        self.part_card_grid.setObjectName("cardGrid")
        self.part_card_grid.setViewMode(QListWidget.ViewMode.IconMode)
        self.part_card_grid.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.part_card_grid.setMovement(QListWidget.Movement.Static)
        self.part_card_grid.setWrapping(True)
        self.part_card_grid.setWordWrap(True)
        self.part_card_grid.setSpacing(2)
        self.part_card_grid.setIconSize(QSize(84, 112))
        self.part_card_grid.setGridSize(QSize(102, 148))
        self.part_card_grid.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.part_card_grid.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.part_card_grid.setMinimumHeight(290)
        self.part_card_grid.itemClicked.connect(self._on_part_card_clicked)
        al.addWidget(self.part_card_grid, 1)

        asm_btns = QHBoxLayout()
        asm_btns.setSpacing(6)
        btn_part_thumbs = QPushButton("🖼️ 刷部件缩略图")
        btn_part_thumbs.clicked.connect(lambda: self._render_missing_part_thumbnails(silent=False))
        btn_bake_lay = QPushButton("⚡ Blender 合模导出 FBX")
        btn_bake_lay.setObjectName("cyanBtn")
        btn_bake_lay.clicked.connect(self._bake_layered_outfit_blender)
        asm_btns.addWidget(btn_part_thumbs, 1)
        asm_btns.addWidget(btn_bake_lay, 1)
        al.addLayout(asm_btns)
        ll.addWidget(asm_box)
        ll.addStretch()

        layer_scroll.setWidget(layer_w)
        self.costume_tabs.addTab(layer_scroll, "🎨 叠穿/袜子")

        lay.addWidget(self.costume_tabs, 1)
        return w

    def _build_hair_face_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        w = QWidget()
        w.setMinimumWidth(0)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        # 1. Cross-Idol 35-Hairstyle Swapper + True HSV Hair & Eye Recolor (VRoid-style real PNG baking!)
        t_hr = QLabel("💇 35 位偶像跨角色换发型 & 真·HSV 换发色 / 瞳色")
        t_hr.setObjectName("secTitle")
        t_hr.setWordWrap(True)
        lay.addWidget(t_hr)

        hr_box = QFrame()
        hr_box.setObjectName("cardBox")
        hl = QVBoxLayout(hr_box)
        hl.setContentsMargins(8, 8, 8, 8)
        hl.setSpacing(6)

        swap_row = QHBoxLayout()
        swap_row.addWidget(QLabel("套用发型:"))
        self.cross_hair_combo = QComboBox()
        _configure_compact_combo(self.cross_hair_combo, 12)
        self.cross_hair_combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cross_hair_combo.setMinimumContentsLength(10)
        self.cross_hair_combo.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.cross_hair_combo.currentIndexChanged.connect(self._on_cross_hair_changed)
        swap_row.addWidget(self.cross_hair_combo, 1)
        hl.addLayout(swap_row)

        hl.addWidget(QLabel("发色重绘（真 HSV 贴图烘焙，自动配眉色）:"))
        hgrid = QGridLayout()
        hgrid.setSpacing(4)
        for idx, (hk, hm) in enumerate(HAIR_COLOR_PRESETS.items()):
            b = QPushButton(hm["label"])
            b.setStyleSheet("padding: 4px 5px; font-size: 11px;")
            b.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            b.clicked.connect(lambda _=False, k=hk: self._apply_real_hair_color(k))
            hgrid.addWidget(b, idx // 4, idx % 4)
        hl.addLayout(hgrid)

        hl.addWidget(QLabel("瞳色重绘（保留原版星光高光）:"))
        egrid = QGridLayout()
        egrid.setSpacing(4)
        for idx, (ek, em) in enumerate(EYE_COLOR_PRESETS.items()):
            b = QPushButton(em["label"])
            b.setStyleSheet("padding: 4px 5px; font-size: 11px;")
            b.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            b.clicked.connect(lambda _=False, k=ek: self._apply_real_eye_color(k))
            egrid.addWidget(b, idx // 4, idx % 4)
        hl.addLayout(egrid)

        skin_row = QHBoxLayout()
        skin_row.setSpacing(4)
        for sk, sm in SKIN_TONE_PRESETS.items():
            b = QPushButton(sm["label"])
            b.setStyleSheet("padding: 4px 5px; font-size: 11px;")
            b.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            b.clicked.connect(lambda _=False, rgb=sm["rgb"]: self._apply_skin_tone(rgb))
            skin_row.addWidget(b, 1)
        hl.addLayout(skin_row)

        blush_row = QHBoxLayout()
        self.blush_slider = SliderRow("🌸 腮红浓淡", 0.0, 1.0, 0.02, 0.44, self._on_blush_changed)
        self.chk_tears = QCheckBox("💧 泪光")
        self.chk_tears.toggled.connect(self._on_tears_toggled)
        blush_row.addWidget(self.blush_slider, 1)
        blush_row.addWidget(self.chk_tears, 0)
        hl.addLayout(blush_row)

        btn_exp_custom = QPushButton("🔥 导出当前偶像发色/瞳色/妆容贴图包")
        btn_exp_custom.setObjectName("cyanBtn")
        btn_exp_custom.clicked.connect(self._export_idol_custom_textures)
        hl.addWidget(btn_exp_custom)
        lay.addWidget(hr_box)

        # 2. Unified Hairstyle Wall: 35 Starlit Original Hairs + Koikatsu Modular 4-Layer Hair Wall
        t_kk = QLabel("🎀 发型库与模块化拼装墙（35款原版 · 支持多选删除）")
        t_kk.setObjectName("secTitle")
        t_kk.setWordWrap(True)
        lay.addWidget(t_kk)

        kk_box = QFrame()
        kk_box.setObjectName("cardBox")
        kl = QVBoxLayout(kk_box)
        kl.setContentsMargins(8, 8, 8, 8)
        kl.setSpacing(6)

        self._active_kk_hair_cat = "starlit"
        self._active_kk_hair_parts: dict[str, dict[str, Any]] = {}
        self.kk_hair_cat_btns: dict[str, QPushButton] = {}
        kk_cat_row = QGridLayout()
        kk_cat_row.setSpacing(4)
        all_hair_cats = [("starlit", "⭐原版")] + list(KOIKATSU_HAIR_CATEGORIES)
        for idx, (ck, clbl) in enumerate(all_hair_cats):
            b = QPushButton(clbl)
            b.setCheckable(True)
            b.setChecked(ck == self._active_kk_hair_cat)
            b.setStyleSheet("padding: 4px 5px; font-size: 11px;")
            b.clicked.connect(lambda _=False, k=ck: self._select_kk_hair_cat(k))
            self.kk_hair_cat_btns[ck] = b
            kk_cat_row.addWidget(b, idx // 4, idx % 4)
        btn_kk_del = QPushButton("🗑️删除")
        btn_kk_del.setToolTip("删除选中的恋活发型卡片（支持 Ctrl/Shift 多选）")
        btn_kk_del.setStyleSheet("padding: 4px 5px; font-size: 11px;")
        btn_kk_del.clicked.connect(self._delete_selected_kk_hairs)
        kk_cat_row.addWidget(btn_kk_del, 1, 1)
        btn_kk_imp = QPushButton("➕导入zipmod")
        btn_kk_imp.setToolTip("导入外部恋活 .zipmod 发型包")
        btn_kk_imp.setStyleSheet("padding: 4px 5px; font-size: 11px;")
        btn_kk_imp.clicked.connect(self._import_kk_zipmod_btn)
        kk_cat_row.addWidget(btn_kk_imp, 1, 2)
        btn_kk_rst = QPushButton("↺原版发")
        btn_kk_rst.setStyleSheet("padding: 4px 5px; font-size: 11px;")
        btn_kk_rst.clicked.connect(self._reset_kk_hair)
        kk_cat_row.addWidget(btn_kk_rst, 1, 3)
        kl.addLayout(kk_cat_row)

        self.kk_hair_status_lbl = QLabel("当前发型组合: （点击下方星耀原版或恋活前/后/侧/呆毛）")
        self.kk_hair_status_lbl.setWordWrap(True)
        self.kk_hair_status_lbl.setStyleSheet("color:#56ccf2; font-size:11px;")
        kl.addWidget(self.kk_hair_status_lbl)

        self.kk_hair_grid = QListWidget()
        self.kk_hair_grid.setObjectName("cardGrid")
        self.kk_hair_grid.setViewMode(QListWidget.ViewMode.IconMode)
        self.kk_hair_grid.setResizeMode(QListWidget.ResizeMode.Adjust)
        self.kk_hair_grid.setMovement(QListWidget.Movement.Static)
        self.kk_hair_grid.setWrapping(True)
        self.kk_hair_grid.setWordWrap(True)
        self.kk_hair_grid.setSpacing(2)
        self.kk_hair_grid.setIconSize(QSize(84, 84))
        self.kk_hair_grid.setGridSize(QSize(102, 122))
        self.kk_hair_grid.setTextElideMode(Qt.TextElideMode.ElideRight)
        self.kk_hair_grid.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.kk_hair_grid.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.kk_hair_grid.setMinimumHeight(240)
        self.kk_hair_grid.itemClicked.connect(self._on_kk_hair_card_clicked)
        kl.addWidget(self.kk_hair_grid, 1)

        self.kk_hair_y_slider = SliderRow("发型高低微调 (Y)", -0.08, 0.08, 0.005, 0.0, self._on_hair_offset_y)
        self.kk_hair_z_slider = SliderRow("发型前后微调 (Z)", -0.08, 0.08, 0.005, 0.0, self._on_hair_offset_z)
        kl.addWidget(self.kk_hair_y_slider)
        kl.addWidget(self.kk_hair_z_slider)
        lay.addWidget(kk_box)

        t2 = QLabel("🎤 切换当前偶像（35 位原版偶像）")
        t2.setObjectName("secTitle")
        lay.addWidget(t2)

        self.idol_search = QLineEdit()
        self.idol_search.setPlaceholderText("搜索偶像 (如 天海春香, 菊地真, 雪歩, chr0106)...")
        self.idol_search.textChanged.connect(self._populate_idols_list)
        lay.addWidget(self.idol_search)

        self.idols_list = QListWidget()
        self.idols_list.setMinimumHeight(140)
        self.idols_list.itemClicked.connect(self._on_idol_list_clicked)
        lay.addWidget(self.idols_list, 1)

        t1 = QLabel("💇 本地 ~mods 发型替换包 — 单击叠加试戴 Mod 发型")
        t1.setObjectName("secTitle")
        lay.addWidget(t1)

        self.tryon_hair_list = QListWidget()
        self.tryon_hair_list.setMaximumHeight(96)
        self.tryon_hair_list.itemClicked.connect(self._on_tryon_hair_clicked)
        lay.addWidget(self.tryon_hair_list)

        scroll.setWidget(w)
        return scroll

    def _build_system_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(10)

        head = QHBoxLayout()
        t = QLabel("06 系统与舞台解锁 (zz_06_System_UI)")
        t.setObjectName("secTitle")
        self.chk_en_sys = QCheckBox("生成此分类包")
        self.chk_en_sys.setChecked(False)
        self.chk_en_sys.toggled.connect(lambda v: self.state["system_ui"].__setitem__("enabled", v))
        head.addWidget(t, 1)
        head.addWidget(self.chk_en_sys, 0)
        lay.addLayout(head)

        for key, title in [
            ("skip_logo", "跳过启动片头 Logo 与提示 (WBP_Logo)"),
            ("unlock_stage", "解锁全部舞台与组曲限制 (MD_StageLocation)"),
            ("extra_options", "扩展游戏设置隐藏参数 (MD_OptionSet)"),
        ]:
            box = QFrame()
            box.setObjectName("cardBox")
            bl = QHBoxLayout(box)
            cb = QCheckBox(title)
            cb.setChecked(True)
            cb.toggled.connect(lambda v, k=key: self.state["system_ui"].__setitem__(k, v))
            bl.addWidget(cb)
            lay.addWidget(box)

        # Real-game Graphics & HiDPI 1-click tuner
        t_gfx = QLabel("🖥️ 实机画质超分与 200% 高 DPI 修复 (Engine.ini / GameUserSettings.ini)")
        t_gfx.setObjectName("secTitle")
        t_gfx.setWordWrap(True)
        lay.addWidget(t_gfx)

        gfx_box = QFrame()
        gfx_box.setObjectName("cardBox")
        gl = QVBoxLayout(gfx_box)
        gl.setContentsMargins(10, 10, 10, 10)
        gl.setSpacing(8)
        desc = QLabel("修复高分屏缩放导致游戏锁死 1280×800 发糊的问题，强制解锁原生 2560×1600、独显高性能及 4K 超采样：")
        desc.setWordWrap(True)
        desc.setStyleSheet("color:#9ba7c6; font-size:12px;")
        gl.addWidget(desc)

        for pkey, pmeta in GRAPHICS_PRESETS.items():
            btn = QPushButton(f"⚡ 应用：{pmeta['label']}")
            if pkey == "rtx_4k_ultra":
                btn.setObjectName("cyanBtn")
            btn.clicked.connect(lambda _=False, k=pkey: self._apply_real_game_graphics(k))
            gl.addWidget(btn)
        lay.addWidget(gfx_box)

        lay.addStretch()
        return w

    def _apply_real_game_graphics(self, preset_key: str) -> None:
        try:
            groot = Path(self.cfg.get("game", {}).get("game_root", ""))
            res = apply_real_game_graphics_preset(
                preset_key=preset_key,
                width=2560,
                height=1600,
                extra_game_root=groot if groot.exists() else None,
            )
            QMessageBox.information(
                self,
                "实机画质配置已更新",
                f"已应用预设: {res['preset_label']}\n"
                f"目标分辨率: {res['resolution']} (已写入高 DPI 与独显标记)\n"
                f"已配置程序数: {len(res['executables_patched'])}\n"
                f"Engine.ini: {res['engine_ini']}\n\n"
                "重启游戏即可立即生效！",
            )
        except Exception as exc:
            QMessageBox.warning(self, "应用失败", str(exc))

    def _build_cards_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(14, 14, 14, 14)
        lay.setSpacing(8)

        top = QHBoxLayout()
        t = QLabel("🃏 PNG 人物卡片库（双击读卡，或拖入 .png）")
        t.setObjectName("secTitle")
        btn_ref = QPushButton("刷新")
        btn_ref.clicked.connect(self._reload_cards_list)
        top.addWidget(t, 1)
        top.addWidget(btn_ref, 0)
        lay.addLayout(top)

        self.cards_list = QListWidget()
        self.cards_list.setIconSize(QSize(96, 128))
        self.cards_list.itemDoubleClicked.connect(self._on_card_item_activated)
        lay.addWidget(self.cards_list, 1)
        return w

    def _build_mods_page(self) -> QWidget:
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 10, 10, 10)
        lay.setSpacing(8)

        # Header row: title + live stats + quick import/refresh
        top = QHBoxLayout()
        top.setSpacing(6)
        self.mod_mgr_title = QLabel("🧩 Mod 分类管理")
        self.mod_mgr_title.setObjectName("secTitle")
        self.mod_mgr_stats = QLabel("启用 0/0")
        self.mod_mgr_stats.setStyleSheet(
            "color: #9ba7c6; font-size: 11px; background: #1a2035; "
            "border: 1px solid #2b3554; border-radius: 9px; padding: 2px 8px;"
        )
        btn_imp = QPushButton("➕导入")
        btn_imp.setStyleSheet("padding: 4px 8px; font-size: 11px;")
        btn_imp.clicked.connect(self._import_costume_mod)
        btn_ref = QPushButton("🔄刷新")
        btn_ref.setStyleSheet("padding: 4px 8px; font-size: 11px;")
        btn_ref.clicked.connect(self._refresh_all_data)
        top.addWidget(self.mod_mgr_title)
        top.addWidget(self.mod_mgr_stats)
        top.addStretch(1)
        top.addWidget(btn_imp)
        top.addWidget(btn_ref)
        lay.addLayout(top)

        # 2-row Category Filter Pills
        self._active_mod_cat = "ALL"
        self._mod_cat_buttons: dict[str, QPushButton] = {}
        cat_rows = [
            [("ALL", "全部"), ("01_Camera", "🎥镜头"), ("02_Body_Skin", "🧍身体"), ("03_Physics", "✨物理")],
            [("04_Costumes", "👗服装"), ("05_Hair_Face", "💇脸发"), ("06_System_UI", "⚙️系统"), ("CONFLICTS", "⚠️冲突")],
        ]
        for row_defs in cat_rows:
            r = QHBoxLayout()
            r.setSpacing(4)
            for key, lbl in row_defs:
                btn = QPushButton(lbl)
                btn.setCheckable(True)
                btn.setChecked(key == "ALL")
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.clicked.connect(lambda _chk=False, k=key: self._select_mod_category_filter(k))
                self._mod_cat_buttons[key] = btn
                r.addWidget(btn, 1)
            lay.addLayout(r)
        self._style_mod_cat_buttons()

        # Search + 1-click batch enable / vanilla restore for current filter
        flt = QHBoxLayout()
        flt.setSpacing(4)
        self.mod_search = QLineEdit()
        self.mod_search.setPlaceholderText("🔍 搜索 Mod 名称或中文用途...")
        self.mod_search.textChanged.connect(self._populate_mods_list)
        btn_en_all = QPushButton("✅全启")
        btn_en_all.setToolTip("启用当前筛选列表中的全部 Mod")
        btn_en_all.setStyleSheet("padding: 4px 8px; font-size: 11px;")
        btn_en_all.clicked.connect(lambda: self._batch_set_filtered_mods(True))
        btn_dis_all = QPushButton("⏸还原原版")
        btn_dis_all.setToolTip("停用当前筛选列表中的全部 Mod（一键还原游戏原版，随时可点全启恢复）")
        btn_dis_all.setStyleSheet(
            "padding: 4px 8px; font-size: 11px; color: #ffd08a; "
            "background: #2b2333; border: 1px solid #594466; border-radius: 6px;"
        )
        btn_dis_all.clicked.connect(lambda: self._batch_set_filtered_mods(False))
        flt.addWidget(self.mod_search, 1)
        flt.addWidget(btn_en_all)
        flt.addWidget(btn_dis_all)
        lay.addLayout(flt)

        # Clean 2-line Card List (zero horizontal scrollbar!)
        self.mods_list = QListWidget()
        self.mods_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.mods_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.mods_list.setSpacing(5)
        self.mods_list.setStyleSheet(
            "QListWidget { background: transparent; border: none; outline: none; }"
            "QListWidget::item { background: transparent; border: none; padding: 0px; }"
            "QListWidget::item:selected { background: transparent; }"
        )
        self.mods_list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.mods_list.customContextMenuRequested.connect(self._on_manager_mod_context_menu)
        lay.addWidget(self.mods_list, 1)
        return w

    def _style_mod_cat_buttons(self) -> None:
        for k, btn in self._mod_cat_buttons.items():
            active = k == self._active_mod_cat
            btn.setChecked(active)
            if active:
                bg = "#4b2338" if k == "CONFLICTS" else "#3a2444"
                bd = "#ff6b8b" if k == "CONFLICTS" else "#e85d9e"
                fg = "#ffffff"
            else:
                bg = "#171c2d"
                bd = "#26304d"
                fg = "#b4c0dc"
            btn.setStyleSheet(
                f"QPushButton {{ background: {bg}; border: 1px solid {bd}; color: {fg}; "
                "border-radius: 7px; padding: 4px 4px; font-size: 11px; font-weight: 600; }"
                "QPushButton:hover { border-color: #7c8fc4; color: #ffffff; }"
            )

    def _select_mod_category_filter(self, cat_key: str) -> None:
        self._active_mod_cat = cat_key
        self._style_mod_cat_buttons()
        self._populate_mods_list()

    def _get_filtered_mods(self) -> list[dict[str, Any]]:
        q = self.mod_search.text().strip().lower() if hasattr(self, "mod_search") else ""
        cat = getattr(self, "_active_mod_cat", "ALL")
        result: list[dict[str, Any]] = []
        for m in self.catalog_data.get("mods", []):
            if cat == "CONFLICTS":
                if not m.get("conflicts"):
                    continue
            elif cat != "ALL":
                rel = str(m.get("rel_path", "")).replace("\\", "/")
                if not rel.startswith(cat + "/") and m.get("category_key") != cat:
                    continue
            hay = f"{m.get('rel_path', '')} {m.get('name', '')} {m.get('summary_zh', '')} {m.get('category_label', '')}".lower()
            if q and q not in hay:
                continue
            result.append(m)
        return result

    def _batch_set_filtered_mods(self, enable: bool) -> None:
        mods = self._get_filtered_mods()
        targets = [m for m in mods if bool(m.get("enabled")) != enable]
        if not targets:
            QMessageBox.information(
                self,
                "无需切换",
                "当前筛选列表中的所有 Mod 已经是" + ("启用状态。" if enable else "停用状态（已还原原版）。"),
            )
            return
        action_txt = "启用" if enable else "停用（还原游戏原版）"
        reply = QMessageBox.question(
            self,
            f"批量{action_txt}",
            f"确定将当前筛选的 {len(targets)} 个 Mod 全部{action_txt}吗？\n\n（无损切换，重启游戏后生效，可随时一键恢复）",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        for m in targets:
            try:
                toggle_mod(self.mods_dir, m["rel_path"], enable)
            except Exception:
                continue
        self._refresh_all_data()

    # ------------------------------------------------------------------
    # Data Loading & Real 3D Idol + Costume Extraction
    # ------------------------------------------------------------------
    def _refresh_all_data(self) -> None:
        if not self.mods_dir.exists():
            return
        self.catalog_data = scan_mods_dir(self.mods_dir)
        self.asset_db = enrich_catalog_with_mods(self.catalog_data)

        self.status_lbl.setText(
            f"~mods 启用 {self.catalog_data['enabled_mods']}/{self.catalog_data['total_mods']} | "
            f"冲突 {self.catalog_data['conflict_count']}"
        )

        self._syncing_idol_ui = True
        self.idol_combo.clear()
        self.header_idol_combo.clear()
        if hasattr(self, "cross_hair_combo"):
            self.cross_hair_combo.clear()
            self.cross_hair_combo.addItem("本尊原版发型", "")
        prev_cap_idols = [str(cb.currentData() or "") for cb in getattr(self, "cap_idol_combos", [])]
        for idx, cb_i in enumerate(getattr(self, "cap_idol_combos", [])):
            slot_lbl = ["C位", "2号", "3号", "4号", "5号"][idx]
            cb_i.clear()
            cb_i.addItem(f"{slot_lbl}:沿用", "")
        for idol in self.asset_db["idols"]:
            label = f"{idol['name_jp']} ({idol['id']}) — {idol['group']}"
            self.idol_combo.addItem(label, idol["id"])
            self.header_idol_combo.addItem(label, idol["id"])
            if hasattr(self, "cross_hair_combo"):
                self.cross_hair_combo.addItem(f"{idol['name_jp']} 的发型 ({idol['id']})", idol["id"])
            for idx, cb_i in enumerate(getattr(self, "cap_idol_combos", [])):
                slot_lbl = ["C位", "2号", "3号", "4号", "5号"][idx]
                cb_i.addItem(f"{slot_lbl}:{idol['name_jp']}", idol["id"])
        for idx, cb_i in enumerate(getattr(self, "cap_idol_combos", [])):
            if idx < len(prev_cap_idols) and prev_cap_idols[idx]:
                ci = cb_i.findData(prev_cap_idols[idx])
                if ci >= 0:
                    cb_i.setCurrentIndex(ci)
        self._syncing_idol_ui = False

        self._populate_tryon_lists()
        self._populate_official_costumes()
        self._populate_part_library_combos()
        self._populate_kk_hair_grid()
        self._populate_idols_list()
        self._populate_mods_list()
        self._reload_cards_list()

    def _mod_thumbs_dir(self) -> Path:
        d = self.extractor.cache_root / "mod_thumbs"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _mod_thumb_path(self, pak_path: Path) -> Path:
        sz = pak_path.stat().st_size if pak_path.exists() else 0
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in pak_path.stem)
        return self._mod_thumbs_dir() / f"{safe}_{sz}.png"

    def _placeholder_card_icon(self, badge: str, size: tuple[int, int] = (102, 136)) -> QIcon:
        w, h = size
        img = QImage(w, h, QImage.Format.Format_RGBA8888)
        img.fill(QColor("#1a2034"))
        p = QPainter(img)
        p.setPen(QPen(QColor("#333d5c"), 2))
        p.drawRoundedRect(2, 2, w - 4, h - 4, 8, 8)
        p.setPen(QColor("#ff6fa5"))
        p.setFont(QFont("Microsoft YaHei UI", 18, QFont.Weight.Bold))
        p.drawText(img.rect().adjusted(0, -14, 0, 0), Qt.AlignmentFlag.AlignCenter, "👗")
        p.setPen(QColor("#9ba7c6"))
        p.setFont(QFont("Segoe UI", 8))
        p.drawText(img.rect().adjusted(4, 34, -4, -4), Qt.AlignmentFlag.AlignCenter, badge[:14])
        p.end()
        return QIcon(QPixmap.fromImage(img))

    def _capture_current_viewport_thumb(self, out_path: Path) -> None:
        self.viewport.update()
        QApplication.processEvents()
        snap = self.viewport.capture_card_qimage()
        if snap.isNull() or snap.width() < 20 or snap.height() < 20:
            return
        sw, sh = snap.width(), snap.height()
        crop_w = min(sw, int(sh * 0.72))
        cropped = snap.copy((sw - crop_w) // 2, 0, crop_w, sh).scaled(
            144, 192, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation
        )
        cropped.save(str(out_path), "PNG")

    def _ws_thumb_path(self, entry: dict[str, Any]) -> Path:
        tdir = self.extractor.cache_root / "ws_thumbs"
        tdir.mkdir(parents=True, exist_ok=True)
        p = tdir / f"{entry['entry_id']}.png"
        if p.exists():
            return p
        # Reuse previously rendered mod_thumbs if this entry came from a single-mod pak
        if entry.get("group") == "single_mod":
            src_stem = Path(str(entry.get("source_pak", ""))).stem
            safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in src_stem)
            if safe:
                for cand in self._mod_thumbs_dir().glob(f"{safe}_*.png"):
                    return cand
        return p

    def _generate_all_mod_thumbnails(self, silent: bool = False, max_items: int = 0) -> int:
        """Render real 3D OpenGL portrait thumbnails for currently listed costume cards lacking one."""
        prev_pose = self._current_pose
        prev_view = (self.viewport.yaw, self.viewport.pitch, self.viewport.dist, self.viewport.target.copy())
        self._current_pose = "idol_idle"
        self.viewport.set_view_preset("full")
        generated = 0
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for row in range(self.tryon_cos_list.count()):
                if max_items > 0 and generated >= max_items:
                    break
                it = self.tryon_cos_list.item(row)
                m = it.data(Qt.ItemDataRole.UserRole)
                if not isinstance(m, dict):
                    continue
                if m.get("_kind") == "ws_entry":
                    tpath = self._ws_thumb_path(m)
                    if tpath.exists():
                        continue
                    try:
                        self.load_workspace_entry_3d(m, auto_thumb=False)
                        QApplication.processEvents()
                        out_p = self.extractor.cache_root / "ws_thumbs" / f"{m['entry_id']}.png"
                        self._capture_current_viewport_thumb(out_p)
                        if out_p.exists():
                            it.setIcon(QIcon(QPixmap(str(out_p))))
                            generated += 1
                    except Exception:
                        continue
                else:
                    pak_path = Path(m["abs_path"])
                    if not pak_path.exists():
                        continue
                    tpath = self._mod_thumb_path(pak_path)
                    sk_hint = [s for s in m.get("sk_body_meshes", []) if s.lower().startswith("sk_chr_body_")]
                    try:
                        self.load_costume_pak_3d(pak_path, sk_stems_hint=sk_hint)
                        QApplication.processEvents()
                        self._capture_current_viewport_thumb(tpath)
                        if tpath.exists():
                            it.setIcon(QIcon(QPixmap(str(tpath))))
                            generated += 1
                    except Exception:
                        continue
        finally:
            self._current_pose = prev_pose
            self.viewport.yaw, self.viewport.pitch, self.viewport.dist = prev_view[0], prev_view[1], prev_view[2]
            self.viewport.target[:] = prev_view[3]
            QApplication.restoreOverrideCursor()
        if not silent:
            QMessageBox.information(self, "缩略图刷新完成", f"本次共为 {generated} 套服装生成了 3D 实时缩略图！")
        return generated

    def _populate_tryon_lists(self) -> None:
        self.tryon_cos_list.clear()
        self.tryon_hair_list.clear()
        q = self.mod_cos_search.text().strip().lower() if hasattr(self, "mod_cos_search") else ""
        flt_idx = self.mod_cos_filter.currentIndex() if hasattr(self, "mod_cos_filter") else 0

        # Always populate hair try-on list from ~mods
        for m in self.catalog_data.get("mods", []):
            sk_hairs = m.get("sk_hair_meshes", [])
            if sk_hairs:
                size_mb = m["size_bytes"] / 1e6
                it = QListWidgetItem(f"💇 {Path(m['rel_path']).stem} ({size_mb:.1f} MB) — {m['summary_zh']}")
                it.setData(Qt.ItemDataRole.UserRole, (m["abs_path"], sk_hairs))
                self.tryon_hair_list.addItem(it)

        # Unified Costume Workspace Mode (all multi-packs unpacked into individual editable entries)
        if self._is_unified_workspace_active():
            manifest = load_workspace_manifest(self.costume_workspace_dir)
            all_entries = manifest.get("entries", [])
            en_cnt = sum(1 for e in all_entries if e.get("enabled"))
            dirty_mark = " *" if manifest.get("dirty") else ""
            self.costume_tabs.setTabText(0, f"🧩 Mod库({en_cnt}/{len(all_entries)})")
            if hasattr(self, "btn_sync_master_pak"):
                self.btn_sync_master_pak.setText(f"⚡同步单Pak{dirty_mark}")
            if hasattr(self, "master_pak_status_lbl"):
                mpak = self.mods_dir / "04_Costumes" / f"{MASTER_PAK_STEM}.pak"
                sz_txt = f"{mpak.stat().st_size / 1048576:.0f} MB" if mpak.exists() else "未生成"
                state_txt = "有修改待同步" if manifest.get("dirty") else "已同步"
                self.master_pak_status_lbl.setText(f"唯一Pak: {MASTER_PAK_STEM}.pak ({sz_txt} · {state_txt})")

            for e in all_entries:
                if flt_idx == 1 and not e.get("enabled"):
                    continue
                if flt_idx == 2 and e.get("enabled"):
                    continue
                if flt_idx == 3 and e.get("group") != "single_mod":
                    continue
                if flt_idx == 4 and e.get("group") != "pack300":
                    continue
                hay = f"{e['entry_id']} {e['display_name']} {e['target_slot']} {e['source_pak']}".lower()
                if q and q not in hay:
                    continue
                st = "🟢" if e.get("enabled") else "⚪"
                clean_disp = str(e["display_name"]).replace("_", " ").strip()
                short_name = clean_disp if len(clean_disp) <= 18 else (clean_disp[:17] + "…")
                it = QListWidgetItem(f"{st}{short_name}")
                it.setToolTip(
                    f"名称: {e['display_name']}\n"
                    f"目标槽位: {e['target_slot']}\n"
                    f"来源: {e['source_pak']} ({e.get('file_count', 0)} 文件)\n"
                    f"状态: {'已启用 (写入唯一Pak)' if e.get('enabled') else '已禁用'}\n\n"
                    "单击立即 3D 试穿并自动截缩略图 · 右键可改名/启停/删除"
                )
                payload = dict(e)
                payload["_kind"] = "ws_entry"
                it.setData(Qt.ItemDataRole.UserRole, payload)
                tpath = self._ws_thumb_path(e)
                if tpath.exists():
                    it.setIcon(QIcon(QPixmap(str(tpath))))
                else:
                    it.setIcon(self._placeholder_card_icon(short_name))
                if not e.get("enabled"):
                    it.setForeground(QColor("#78829e"))
                self.tryon_cos_list.addItem(it)
            return

        # Fallback: legacy per-pak ~mods mode
        for m in self.catalog_data.get("mods", []):
            size_mb = m["size_bytes"] / 1e6
            if size_mb > 300:
                continue
            sk_bodies = [s for s in m.get("sk_body_meshes", []) if s.lower().startswith("sk_chr_body_")]
            if sk_bodies:
                if flt_idx == 1 and not m["enabled"]:
                    continue
                if flt_idx == 2 and m["enabled"]:
                    continue
                hay = f"{m['rel_path']} {m['name']} {m['summary_zh']}".lower()
                if q and q not in hay:
                    continue
                st = "🟢" if m["enabled"] else "⚪"
                stem = Path(m["name"]).stem
                if stem.lower().endswith(".pak"):
                    stem = stem[:-4]
                clean_disp = stem.replace("_", " ").strip()
                short_name = clean_disp if len(clean_disp) <= 18 else (clean_disp[:17] + "…")
                it = QListWidgetItem(f"{st}{short_name}")
                it.setToolTip(f"{m['rel_path']} ({size_mb:.1f} MB)\n{m['summary_zh']}\n\n单击 3D 试穿 · 右键重命名/删除/启停")
                it.setData(Qt.ItemDataRole.UserRole, m)
                tpath = self._mod_thumb_path(Path(m["abs_path"]))
                if tpath.exists():
                    it.setIcon(QIcon(QPixmap(str(tpath))))
                else:
                    it.setIcon(self._placeholder_card_icon(short_name))
                if not m["enabled"]:
                    it.setForeground(QColor("#78829e"))
                self.tryon_cos_list.addItem(it)

    def _idol_display_name(self, idol_id: str) -> str:
        for idol in self.asset_db.get("idols", []):
            if idol["id"].lower() == idol_id.lower():
                return f"{idol['name_jp']} ({idol['id']})"
        return idol_id

    def _update_viewport_scene(self) -> None:
        apply_pose_to_model(self._current_body_model, self._current_pose)
        use_bridge = self._current_face_model is None
        self.viewport.set_scene_models(
            body_model=self._current_body_model,
            hair_model=self._current_hair_model,
            face_model=self._current_face_model,
            add_head_bridge=use_bridge,
            cache_dir=self.extractor.cache_root,
        )
        b_verts = sum(len(p.positions) for p in (self._current_body_model.primitives if self._current_body_model else []) if not p.is_outline)
        f_verts = sum(len(p.positions) for p in (self._current_face_model.primitives if self._current_face_model else []) if not p.is_outline)
        h_verts = sum(len(p.positions) for p in (self._current_hair_model.primitives if self._current_hair_model else []) if not p.is_outline)
        idol_txt = self._idol_display_name(self.state["idol_id"])
        cos_txt = self._current_costume_label or "未加载"
        self.mesh_info_lbl.setText(f"3D 实时渲染: {idol_txt} + {cos_txt} ({b_verts + f_verts + h_verts:,} 顶点)")
        self._refresh_zone_list()

    # ------------------------------------------------------------------
    # Koikatsu-Style Face Makeup, Stockings, Material Zones & 7-Layer Wardrobe
    # ------------------------------------------------------------------
    def _apply_face_makeup_preset(self, preset_key: str) -> None:
        pm = FACE_MAKEUP_PRESETS.get(preset_key)
        if not pm:
            return
        self.viewport.iris_tint = tuple(pm["iris_tint"])
        self.viewport.eyebrow_tint = tuple(pm["eyebrow_tint"])
        self.viewport.eyelash_tint = tuple(pm["eyelash_tint"])
        self.viewport.hair_tint = tuple(pm["hair_tint"])
        self.viewport.skin_tint = tuple(pm["skin_tint"])
        self.viewport.blush_strength = float(pm["blush_strength"])
        self.viewport.show_tears = bool(pm["show_tears"])
        if hasattr(self, "blush_slider"):
            self.blush_slider.set_value(self.viewport.blush_strength)
        if hasattr(self, "chk_tears"):
            self.chk_tears.setChecked(self.viewport.show_tears)
        self.viewport.update()

    def _pick_viewport_tint(self, attr_name: str, label: str) -> None:
        cur = getattr(self.viewport, attr_name, (1.0, 1.0, 1.0))
        init = QColor(int(min(255, cur[0] * 255)), int(min(255, cur[1] * 255)), int(min(255, cur[2] * 255)))
        chosen = QColorDialog.getColor(init, self, f"选择 {label} 染色")
        if not chosen.isValid():
            return
        setattr(self.viewport, attr_name, (chosen.redF(), chosen.greenF(), chosen.blueF()))
        self.viewport.update()

    def _on_hair_offset_y(self, val: float) -> None:
        self.viewport.hair_offset_y = float(val)
        self._update_viewport_scene()

    def _on_hair_offset_z(self, val: float) -> None:
        self.viewport.hair_offset_z = float(val)
        self._update_viewport_scene()

    def _select_kk_hair_cat(self, cat_key: str) -> None:
        self._active_kk_hair_cat = cat_key
        for k, b in self.kk_hair_cat_btns.items():
            b.setChecked(k == cat_key)
        self._populate_kk_hair_grid()

    def _reset_kk_hair(self) -> None:
        self._active_kk_hair_parts.clear()
        self.viewport.hair_offset_y = 0.0
        self.viewport.hair_offset_z = 0.0
        if hasattr(self, "kk_hair_y_slider"):
            self.kk_hair_y_slider.set_value(0.0)
            self.kk_hair_z_slider.set_value(0.0)
        self._populate_kk_hair_grid()
        self.load_retail_idol_3d(str(self.state.get("idol_id", "chr0101")))

    def _populate_kk_hair_grid(self) -> None:
        if not hasattr(self, "kk_hair_grid"):
            return
        idx = load_koikatsu_hair_index(self.koikatsu_hair_dir)
        by_cat: dict[str, list[dict[str, Any]]] = {}
        for it in idx.get("items", []):
            by_cat.setdefault(it["category"], []).append(it)

        labels = {"starlit": "⭐原版/精品", **dict(KOIKATSU_HAIR_CATEGORIES)}
        idols = self.asset_db.get("idols", [])
        custom_hairs: list[dict[str, Any]] = []
        if self.custom_hairs_dir.exists():
            for mf in sorted(self.custom_hairs_dir.glob("*/hair_meta.json")):
                try:
                    custom_hairs.append(json.loads(mf.read_text(encoding="utf-8")))
                except Exception:
                    continue
        for k, b in self.kk_hair_cat_btns.items():
            cnt = (len(idols) + len(custom_hairs)) if k == "starlit" else len(by_cat.get(k, []))
            dot = "●" if k in self._active_kk_hair_parts else ""
            b.setText(f"{labels.get(k, k)}({cnt}){dot}")
            b.setChecked(k == self._active_kk_hair_cat)

        if self._active_kk_hair_parts:
            txt = " + ".join(p["display_name"] for p in self._active_kk_hair_parts.values())
            self.kk_hair_status_lbl.setText(f"当前恋活发型 ({len(self._active_kk_hair_parts)}件): {txt}")
        else:
            self.kk_hair_status_lbl.setText("当前发型: 星耀季节原版 / 精修定制发型（点击卡片即刻换发）")

        self.kk_hair_grid.clear()
        if self._active_kk_hair_cat == "starlit":
            # Show custom handcrafted studio hairs FIRST!
            for ch in custom_hairs:
                disp = str(ch.get("display_name", "定制发型"))
                it = QListWidgetItem(f"✨{disp}")
                it.setToolTip(f"精修定制 3D 发型: {disp}\nFBX: {ch.get('fbx_path', '')}")
                it.setData(Qt.ItemDataRole.UserRole, {"_custom_studio_hair": ch})
                tp = Path(ch.get("thumb_path", "")) if ch.get("thumb_path") else None
                if tp and tp.exists():
                    it.setIcon(QIcon(QPixmap(str(tp))))
                else:
                    it.setIcon(self._placeholder_card_icon(disp, size=(84, 84)))
                self.kk_hair_grid.addItem(it)
            icon_root = self.extractor.cache_root / "official_icons"
            for idol in idols:
                cid = str(idol["id"]).lower()
                disp = f"{idol['name_jp']}"
                it = QListWidgetItem(f"{disp}\n{cid}")
                it.setToolTip(f"星耀季节原版发型: {idol['name_jp']} ({cid})")
                it.setData(Qt.ItemDataRole.UserRole, {"_starlit_idol_hair": cid, "display_name": disp})
                priv_thumb = icon_root / f"priv_001_{cid}_a_01.png"
                if priv_thumb.exists():
                    it.setIcon(QIcon(QPixmap(str(priv_thumb))))
                else:
                    it.setIcon(self._placeholder_card_icon(disp, size=(84, 84)))
                self.kk_hair_grid.addItem(it)
            return

        none_it = QListWidgetItem("🚫 去掉此层")
        none_it.setData(Qt.ItemDataRole.UserRole, None)
        none_it.setIcon(self._placeholder_card_icon("去掉此层", size=(84, 84)))
        self.kk_hair_grid.addItem(none_it)

        cur = self._active_kk_hair_parts.get(self._active_kk_hair_cat)
        for p in by_cat.get(self._active_kk_hair_cat, []):
            sel = bool(cur and cur.get("item_id") == p["item_id"])
            disp = str(p["display_name"])
            short = disp if len(disp) <= 13 else (disp[:12] + "…")
            it = QListWidgetItem(f"{'✅' if sel else ''}{short}")
            it.setToolTip(f"{disp}\n来源: {p.get('source_bundle', '')} ({p.get('vertex_count', 0):,} 顶点)")
            it.setData(Qt.ItemDataRole.UserRole, p)
            tp = Path(p.get("thumb_path", "")) if p.get("thumb_path") else None
            if tp and tp.exists():
                it.setIcon(QIcon(QPixmap(str(tp))))
            else:
                it.setIcon(self._placeholder_card_icon(short, size=(84, 84)))
            self.kk_hair_grid.addItem(it)
            if sel:
                self.kk_hair_grid.setCurrentItem(it)

    def _delete_selected_kk_hairs(self) -> None:
        if self._active_kk_hair_cat == "starlit":
            QMessageBox.information(self, "提示", "星耀季节原版 35 位偶像发型为只读资产，不支持删除。")
            return
        ids: list[str] = []
        for it in self.kk_hair_grid.selectedItems():
            d = it.data(Qt.ItemDataRole.UserRole)
            if isinstance(d, dict) and d.get("item_id"):
                ids.append(str(d["item_id"]))
        if not ids:
            QMessageBox.information(self, "提示", "请先选中一个或多个要删除的恋活发型卡片（支持 Ctrl/Shift 多选）。")
            return
        reply = QMessageBox.question(
            self,
            "确认删除发型",
            f"确定从本地恋活发型库中永久移除选中的 {len(ids)} 个发型卡片吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        delete_koikatsu_hair_items(self.koikatsu_hair_dir, ids)
        for k, v in list(self._active_kk_hair_parts.items()):
            if v.get("item_id") in ids:
                del self._active_kk_hair_parts[k]
        self._populate_kk_hair_grid()

    def _import_kk_zipmod_btn(self) -> None:
        fp, _ = QFileDialog.getOpenFileName(
            self, "导入恋活 .zipmod 发型包", str(self.repo_root), "Koikatsu Zipmod (*.zipmod *.zip)"
        )
        if not fp:
            return
        cat = self._active_kk_hair_cat if self._active_kk_hair_cat in ("front", "back", "side", "ahoge") else "back"
        try:
            added = import_koikatsu_zipmod_hair(Path(fp), self.koikatsu_hair_dir, category=cat)
            self._populate_kk_hair_grid()
            QMessageBox.information(self, "导入成功", f"已从 {Path(fp).name} 导入 {len(added)} 件恋活发型到 [{cat}] 分类！")
        except Exception as exc:
            QMessageBox.warning(self, "导入失败", str(exc))

    def _on_kk_hair_card_clicked(self, item: QListWidgetItem) -> None:
        data = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(data, dict) and data.get("_custom_studio_hair"):
            ch = data["_custom_studio_hair"]
            gp = Path(ch["gltf_path"])
            if gp.exists():
                mdl = load_gltf_model(gp, fallback_skin_png=self._current_skin_png, retail_extractor=self.extractor)
                tp = Path(ch.get("texture_path", "")) if ch.get("texture_path") else None
                lp = Path(ch.get("lut_path", "")) if ch.get("lut_path") else None
                for prim in mdl.primitives:
                    prim.is_hair = True
                    prim.is_skin = False
                    if tp and tp.exists():
                        prim.texture_path = tp
                    if lp and lp.exists():
                        prim.lut_texture_path = lp
                self._active_kk_hair_parts.clear()
                self._current_hair_model = mdl
                self._capture_orig_hair_textures()
                self._update_viewport_scene()
            return
        if isinstance(data, dict) and data.get("_starlit_idol_hair"):
            cid = str(data["_starlit_idol_hair"])
            self._active_kk_hair_parts.clear()
            idx_cb = self.cross_hair_combo.findData(cid)
            if idx_cb >= 0:
                self.cross_hair_combo.setCurrentIndex(idx_cb)
            self._populate_kk_hair_grid()
            return
        if data is None:
            self._active_kk_hair_parts.pop(self._active_kk_hair_cat, None)
        elif isinstance(data, dict):
            self._active_kk_hair_parts[self._active_kk_hair_cat] = data
        self._populate_kk_hair_grid()
        if not self._active_kk_hair_parts:
            self._reset_kk_hair()
            return
        loaded: list[LoadedModel] = []
        for k, _ in KOIKATSU_HAIR_CATEGORIES:
            p = self._active_kk_hair_parts.get(k)
            if not p:
                continue
            gp = Path(p["gltf_path"])
            if not gp.exists():
                continue
            mdl = load_gltf_model(gp, fallback_skin_png=self._current_skin_png, retail_extractor=self.extractor)
            tp = Path(p.get("texture_path", "")) if p.get("texture_path") else None
            for prim in mdl.primitives:
                prim.is_hair = True
                prim.is_skin = False
                if tp and tp.exists():
                    prim.texture_path = tp
            loaded.append(mdl)
        if loaded:
            self._current_hair_model = merge_loaded_models(loaded)
            self._capture_orig_hair_textures()
            # Re-apply active hair color preset if user already picked one
            cur_preset = str(self.state.get("hair_color_preset", "original"))
            if cur_preset != "original":
                self._apply_real_hair_color(cur_preset)
            else:
                self._update_viewport_scene()

    def _apply_skin_tone(self, rgb: tuple[float, float, float]) -> None:
        self.viewport.skin_tint = tuple(rgb)
        self.viewport.update()

    def _on_cross_hair_changed(self, idx: int) -> None:
        if self._syncing_idol_ui or idx < 0:
            return
        hair_cid = str(self.cross_hair_combo.itemData(idx) or "").strip().lower()
        target_cid = hair_cid or str(self.state.get("idol_id", "chr0101")).lower()
        if not self.extractor.can_read_retail_paks:
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            info = self.extractor.extract_retail_idol(target_cid)
            if info.get("hair_gltf"):
                self._current_hair_model = load_gltf_model(
                    info["hair_gltf"],
                    fallback_skin_png=self._current_skin_png,
                    fallback_skin_lut_png=self._current_skin_lut_png,
                )
                self._capture_orig_hair_textures()
                self.state["active_hair_idol"] = hair_cid
                self._update_viewport_scene()
        finally:
            QApplication.restoreOverrideCursor()

    def _capture_orig_face_textures(self) -> None:
        self._orig_face_tex_map: dict[int, Path] = {}
        self._orig_eye_tex_map: dict[int, Path] = {}
        if not self._current_face_model:
            return
        for idx, p in enumerate(self._current_face_model.primitives):
            mlow = p.material_name.lower()
            if p.texture_path and p.texture_path.exists():
                if "iris" in mlow:
                    self._orig_eye_tex_map[idx] = p.texture_path
                elif "face_base" in mlow or "eyebrow" in mlow:
                    self._orig_face_tex_map[idx] = p.texture_path

    def _capture_orig_hair_textures(self) -> None:
        self._orig_hair_tex_map: dict[int, tuple[Path | None, Path | None]] = {}
        if not self._current_hair_model:
            return
        for idx, p in enumerate(self._current_hair_model.primitives):
            self._orig_hair_tex_map[idx] = (p.texture_path, p.lut_texture_path)

    def _apply_real_hair_color(self, preset_key: str) -> None:
        pm = HAIR_COLOR_PRESETS.get(preset_key)
        if not pm or not self._current_hair_model:
            return
        if not hasattr(self, "_orig_hair_tex_map") or not self._orig_hair_tex_map:
            self._capture_orig_hair_textures()
        live_dir = self.extractor.cache_root / "live_custom"
        live_dir.mkdir(parents=True, exist_ok=True)
        cid = str(self.state.get("idol_id", "chr0101"))
        self.state["hair_color_preset"] = preset_key

        for idx, p in enumerate(self._current_hair_model.primitives):
            orig_tex, orig_lut = self._orig_hair_tex_map.get(idx, (p.texture_path, p.lut_texture_path))
            if not pm["enabled"]:
                p.texture_path = orig_tex
                p.lut_texture_path = orig_lut
            else:
                if orig_tex and orig_tex.exists():
                    out_t = live_dir / f"{orig_tex.stem}_{preset_key}.png"
                    recolor_hsv_png(orig_tex, out_t, pm["hue"], pm["sat"], pm["val"], preserve_white_highlights=False)
                    p.texture_path = out_t
                if orig_lut and orig_lut.exists():
                    out_l = live_dir / f"{orig_lut.stem}_{preset_key}.png"
                    recolor_hsv_png(orig_lut, out_l, pm["hue"], pm["sat"], min(1.85, pm["val"]), preserve_white_highlights=False)
                    p.lut_texture_path = out_l

        # Auto-match eyebrow UV island on face texture
        if self._current_face_model:
            if not hasattr(self, "_orig_face_tex_map") or not self._orig_face_tex_map:
                self._capture_orig_face_textures()
            for idx, orig_fp in self._orig_face_tex_map.items():
                if idx < len(self._current_face_model.primitives):
                    p = self._current_face_model.primitives[idx]
                    if not pm["enabled"]:
                        p.texture_path = orig_fp
                    else:
                        out_f = live_dir / f"{orig_fp.stem}_brow_{preset_key}.png"
                        recolor_face_eyebrow_png(orig_fp, out_f, pm["hue"], pm["sat"], min(1.75, pm["val"]))
                        p.texture_path = out_f

        self._update_viewport_scene()

    def _apply_real_eye_color(self, preset_key: str) -> None:
        pm = EYE_COLOR_PRESETS.get(preset_key)
        if not pm or not self._current_face_model:
            return
        if not hasattr(self, "_orig_eye_tex_map") or not self._orig_eye_tex_map:
            self._capture_orig_face_textures()
        live_dir = self.extractor.cache_root / "live_custom"
        live_dir.mkdir(parents=True, exist_ok=True)
        self.state["eye_color_preset"] = preset_key

        for idx, orig_ep in self._orig_eye_tex_map.items():
            if idx < len(self._current_face_model.primitives):
                p = self._current_face_model.primitives[idx]
                if not pm["enabled"]:
                    p.texture_path = orig_ep
                else:
                    out_e = live_dir / f"{orig_ep.stem}_{preset_key}.png"
                    recolor_hsv_png(orig_ep, out_e, pm["hue"], pm["sat"], pm["val"], preserve_white_highlights=True)
                    p.texture_path = out_e
        self._update_viewport_scene()

    def _export_idol_custom_textures(self) -> None:
        cid = str(self.state.get("idol_id", "chr0101"))
        out_dir = self.work_dir / "idol_custom" / cid / "StarlitSeason" / "Content" / "Model" / "Character" / "Chr" / cid / "Texture"
        out_dir.mkdir(parents=True, exist_ok=True)
        exported: list[str] = []
        if self._current_hair_model:
            for p in self._current_hair_model.primitives:
                if p.texture_path and p.texture_path.exists() and "live_custom" in str(p.texture_path):
                    dst = out_dir / f"T_chr_{cid}_hair.png"
                    shutil.copy2(p.texture_path, dst)
                    exported.append(dst.name)
                if p.lut_texture_path and p.lut_texture_path.exists() and "live_custom" in str(p.lut_texture_path):
                    dst = out_dir / f"T_chr_{cid}_hair_lut.png"
                    shutil.copy2(p.lut_texture_path, dst)
                    exported.append(dst.name)
        if self._current_face_model:
            for p in self._current_face_model.primitives:
                if p.texture_path and p.texture_path.exists() and "live_custom" in str(p.texture_path):
                    tname = f"T_chr_{cid}_face_eye.png" if "iris" in p.material_name.lower() else f"T_chr_{cid}_face.png"
                    dst = out_dir / tname
                    shutil.copy2(p.texture_path, dst)
                    exported.append(dst.name)
        if self.viewport.stocking_mode > 0 and self._current_skin_png and self._current_skin_png.exists():
            dst = out_dir / f"T_chr_{cid}_skin_stocking.png"
            bake_stocking_overlay_png(
                self._current_skin_png,
                dst,
                self.viewport.stocking_mode,
                self.viewport.stocking_color,
                self.viewport.stocking_opacity,
                self.viewport.stocking_height,
            )
            exported.append(dst.name)
        exported = sorted(set(exported))
        recipe = {
            "idol_id": cid,
            "active_hair_idol": self.state.get("active_hair_idol", ""),
            "hair_color_preset": self.state.get("hair_color_preset", "original"),
            "eye_color_preset": self.state.get("eye_color_preset", "original"),
            "blush_strength": self.viewport.blush_strength,
            "show_tears": self.viewport.show_tears,
            "stocking_mode": self.viewport.stocking_mode,
            "exported_textures": exported,
        }
        (out_dir.parent / "idol_custom_recipe.json").write_text(json.dumps(recipe, ensure_ascii=False, indent=2), encoding="utf-8")
        QMessageBox.information(
            self,
            "偶像定制贴图包已导出",
            f"已按 UE4 星耀季节标准路径导出 {len(exported)} 张高清定制 PNG 贴图:\n"
            + ("\n".join(f"• {x}" for x in exported) if exported else "• （当前为原版默认，请先切换发色/瞳色/丝袜）")
            + f"\n\n目录:\n{out_dir}",
        )

    def _on_blush_changed(self, val: float) -> None:
        self.viewport.blush_strength = float(val)
        self.viewport.update()

    def _on_tears_toggled(self, checked: bool) -> None:
        self.viewport.show_tears = bool(checked)
        self.viewport.update()

    def _apply_stocking_preset(self, preset_key: str) -> None:
        pm = STOCKING_PRESETS.get(preset_key)
        if not pm:
            return
        self.viewport.stocking_mode = int(pm["mode"])
        self.viewport.stocking_color = tuple(pm["color"])
        self.viewport.stocking_opacity = float(pm["opacity"])
        self.viewport.stocking_height = float(pm["height"])
        self.stk_opacity_slider.set_value(self.viewport.stocking_opacity)
        self.stk_height_slider.set_value(self.viewport.stocking_height)
        self.viewport.update()

    def _on_stocking_opacity_changed(self, val: float) -> None:
        self.viewport.stocking_opacity = float(val)
        if val > 0.01 and self.viewport.stocking_mode == 0:
            self.viewport.stocking_mode = 1
        elif val <= 0.01:
            self.viewport.stocking_mode = 0
        self.viewport.update()

    def _on_stocking_height_changed(self, val: float) -> None:
        self.viewport.stocking_height = float(val)
        self.viewport.update()

    def _refresh_zone_list(self) -> None:
        if not hasattr(self, "zone_list"):
            return
        self.zone_list.clear()
        mdl = self._current_body_model
        if not mdl:
            return
        seen: set[str] = set()
        for prim in mdl.primitives:
            if prim.is_outline:
                continue
            mname = prim.material_name or "default"
            if mname in seen:
                continue
            seen.add(mname)
            ov = self.viewport.material_overrides.get(mname, {})
            hid = bool(ov.get("hidden", False))
            alpha = float(ov.get("alpha", 1.0))
            st = "🙈隐藏" if hid else (f"💧{int(alpha * 100)}%" if alpha < 0.99 else "👁️显示")
            tag = "皮肤" if prim.is_skin else "布料"
            it = QListWidgetItem(f"[{st}] [{tag}] {mname}")
            it.setData(Qt.ItemDataRole.UserRole, mname)
            if hid:
                it.setForeground(QColor("#78829e"))
            self.zone_list.addItem(it)

    def _selected_zone_name(self) -> str:
        it = self.zone_list.currentItem()
        return str(it.data(Qt.ItemDataRole.UserRole) or "") if it else ""

    def _toggle_selected_zone_hidden(self) -> None:
        mname = self._selected_zone_name()
        if not mname:
            return
        ov = dict(self.viewport.material_overrides.get(mname, {}))
        ov["hidden"] = not bool(ov.get("hidden", False))
        self.viewport.material_overrides[mname] = ov
        self._refresh_zone_list()
        self.viewport.update()

    def _tint_selected_zone(self) -> None:
        mname = self._selected_zone_name()
        if not mname:
            return
        chosen = QColorDialog.getColor(QColor(255, 255, 255), self, f"为 {mname} 选择染色")
        if not chosen.isValid():
            return
        ov = dict(self.viewport.material_overrides.get(mname, {}))
        ov["tint"] = (chosen.redF(), chosen.greenF(), chosen.blueF())
        self.viewport.material_overrides[mname] = ov
        self.viewport.update()

    def _cycle_selected_zone_alpha(self) -> None:
        mname = self._selected_zone_name()
        if not mname:
            return
        ov = dict(self.viewport.material_overrides.get(mname, {}))
        cur = float(ov.get("alpha", 1.0))
        ov["alpha"] = 0.55 if cur > 0.8 else (0.28 if cur > 0.4 else 1.0)
        self.viewport.material_overrides[mname] = ov
        self._refresh_zone_list()
        self.viewport.update()

    def _reset_all_zone_overrides(self) -> None:
        self.viewport.material_overrides.clear()
        self._refresh_zone_list()
        self.viewport.update()

    def _auto_split_current_costume_parts(self) -> None:
        mdl = self._current_body_model
        if not mdl or not mdl.gltf_path.exists():
            QMessageBox.information(self, "提示", "请先穿上一套服装，再点击智能拆件。")
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            created = split_gltf_into_anatomical_parts(mdl.gltf_path, self.part_library_dir, self._current_costume_label or mdl.name)
            self._populate_part_library_combos()
            names = "\n".join(f"• {c['display_name']} ({c['category']})" for c in created)
            QMessageBox.information(self, "智能拆件完成", f"已按 3D 几何部位自动拆出 {len(created)} 件独立服装部件：\n\n{names}")
        except Exception as exc:
            QMessageBox.warning(self, "拆件失败", str(exc))
        finally:
            QApplication.restoreOverrideCursor()

    def _extract_selected_zone_part(self) -> None:
        mname = self._selected_zone_name()
        mdl = self._current_body_model
        if not mname or not mdl or not mdl.gltf_path.exists():
            QMessageBox.information(self, "提示", "请先选中当前服装的一个材质分区。")
            return
        cat_labels = [lbl for _, lbl in PART_CATEGORIES]
        cat_keys = [k for k, _ in PART_CATEGORIES]
        picked_lbl, ok = QInputDialog.getItem(self, "拆出部件入库", f"将材质分区 [{mname}] 归类到哪个叠穿层？", cat_labels, 2, False)
        if not ok:
            return
        cat_key = cat_keys[cat_labels.index(picked_lbl)]
        default_name = f"{self._current_costume_label}_{mname.split('_')[-1]}"
        disp_name, ok2 = QInputDialog.getText(self, "命名部件", "输入部件显示名称:", text=default_name)
        if not ok2 or not disp_name.strip():
            return
        try:
            entry = extract_submesh_gltf_part(
                source_gltf=mdl.gltf_path,
                keep_material_names=[mname],
                category=cat_key,
                display_name=disp_name.strip(),
                lib_dir=self.part_library_dir,
                source_label=self._current_costume_label,
            )
            self._populate_part_library_combos()
            QMessageBox.information(self, "拆件入库成功", f"已将 [{entry['display_name']}] 拆入 {picked_lbl} 部件库，现在可在下方叠穿拼装台自由搭配！")
        except Exception as exc:
            QMessageBox.warning(self, "拆件失败", str(exc))

    def _select_part_category(self, cat_key: str) -> None:
        self._active_part_cat = cat_key
        for k, btn in self.part_cat_btns.items():
            btn.setChecked(k == cat_key)
        self._populate_part_library_combos()

    def _clear_layered_wardrobe(self) -> None:
        self._active_layer_parts.clear()
        self._populate_part_library_combos()
        self.load_official_costume_3d("cos001A")

    def _populate_part_library_combos(self) -> None:
        if not hasattr(self, "part_card_grid"):
            return
        idx = load_part_library_index(self.part_library_dir)
        by_cat: dict[str, list[dict[str, Any]]] = {}
        for p in idx.get("parts", []):
            by_cat.setdefault(p["category"], []).append(p)

        short_names = {
            "base_body": "🧍素体",
            "underwear": "👙内衣",
            "tops": "👕上衣",
            "outerwear": "🧥外套",
            "bottoms": "👗下装",
            "socks_shoes": "🧦袜鞋",
            "accessories": "🎀饰品",
        }
        for k, btn in self.part_cat_btns.items():
            cnt = len(by_cat.get(k, []))
            mark = "●" if k in self._active_layer_parts else ""
            btn.setText(f"{short_names.get(k, k)}({cnt}){mark}")
            btn.setChecked(k == self._active_part_cat)

        if self._active_layer_parts:
            worn = " + ".join(p["display_name"] for p in self._active_layer_parts.values())
            self.active_layers_lbl.setText(f"当前已穿 ({len(self._active_layer_parts)}层): {worn}")
        else:
            self.active_layers_lbl.setText("当前已穿: （点击下方部件缩略图开始自由叠穿）")

        self.part_card_grid.clear()
        cur_part = self._active_layer_parts.get(self._active_part_cat)

        # First card: Remove / None for this category
        none_it = QListWidgetItem("🚫 不穿此层")
        none_it.setData(Qt.ItemDataRole.UserRole, None)
        none_it.setIcon(self._placeholder_card_icon("不穿此层", size=(84, 112)))
        self.part_card_grid.addItem(none_it)

        for p in by_cat.get(self._active_part_cat, []):
            is_sel = bool(cur_part and cur_part.get("part_id") == p["part_id"])
            disp = str(p["display_name"])
            short = disp if len(disp) <= 13 else (disp[:12] + "…")
            it = QListWidgetItem(f"{'✅' if is_sel else ''}{short}")
            it.setToolTip(f"{disp}\n分类: {p['category']} | 来源: {p.get('source_label', '')}")
            it.setData(Qt.ItemDataRole.UserRole, p)
            tp = Path(p.get("thumb_path", "")) if p.get("thumb_path") else (Path(p["gltf_path"]).parent / "thumb.png")
            if tp.exists():
                it.setIcon(QIcon(QPixmap(str(tp))))
            else:
                it.setIcon(self._placeholder_card_icon(short, size=(84, 112)))
            self.part_card_grid.addItem(it)
            if is_sel:
                self.part_card_grid.setCurrentItem(it)

    def _on_part_card_clicked(self, item: QListWidgetItem) -> None:
        data = item.data(Qt.ItemDataRole.UserRole)
        if data is None:
            self._active_layer_parts.pop(self._active_part_cat, None)
        elif isinstance(data, dict):
            self._active_layer_parts[self._active_part_cat] = data
        self._populate_part_library_combos()
        if self._active_layer_parts:
            self._preview_layered_wardrobe()

    def _load_single_part_model(self, p: dict[str, Any]) -> LoadedModel | None:
        gp = Path(p["gltf_path"])
        if not gp.exists():
            return None
        mdl = load_gltf_model(
            gp,
            fallback_skin_png=self._current_skin_png or self._shared_bank.get("skin_png"),
            fallback_skin_lut_png=self._current_skin_lut_png,
            retail_extractor=self.extractor,
        )
        if p.get("category") == "base_body":
            for prim in mdl.primitives:
                if not prim.is_outline:
                    prim.is_skin = True
                    if self._current_skin_png:
                        prim.texture_path = self._current_skin_png
                    if self._current_skin_lut_png:
                        prim.lut_texture_path = self._current_skin_lut_png
        return mdl

    def _preview_layered_wardrobe(self) -> None:
        # Always auto-ensure Base Body is worn underneath layered parts so the idol never becomes a floating head!
        if "base_body" not in self._active_layer_parts and self._active_layer_parts:
            idx = load_part_library_index(self.part_library_dir)
            base_cands = [p for p in idx.get("parts", []) if p["category"] == "base_body"]
            if base_cands:
                self._active_layer_parts["base_body"] = base_cands[0]

        ordered_keys = [k for k, _ in PART_CATEGORIES if k in self._active_layer_parts]
        selected_parts = [self._active_layer_parts[k] for k in ordered_keys]
        if not selected_parts:
            QMessageBox.information(self, "提示", "请先点击部件墙中的任意部件开始叠穿。")
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            loaded = [m for m in (self._load_single_part_model(p) for p in selected_parts) if m is not None]
            if not loaded:
                return
            self._current_body_model = merge_loaded_models(loaded)
            self._current_costume_label = f"叠穿组合 ({len(loaded)}层)"
            self._update_viewport_scene()
            self._populate_part_library_combos()
        finally:
            QApplication.restoreOverrideCursor()

    def _render_missing_part_thumbnails(self, silent: bool = False) -> int:
        """Render real 3D thumbnails for every part in `part_library` (worn on base body so each piece is crystal clear)."""
        idx = load_part_library_index(self.part_library_dir)
        parts = idx.get("parts", [])
        base_cands = [p for p in parts if p["category"] == "base_body"]
        base_mdl = self._load_single_part_model(base_cands[0]) if base_cands else None
        prev_stk = self.viewport.stocking_mode
        self.viewport.stocking_mode = 0
        self._current_pose = "idol_idle"
        generated = 0
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            for p in parts:
                tp = Path(p.get("thumb_path", "")) if p.get("thumb_path") else (Path(p["gltf_path"]).parent / "thumb.png")
                if tp.exists():
                    continue
                try:
                    pm = self._load_single_part_model(p)
                    if pm is None:
                        continue
                    layers = [base_mdl, pm] if (base_mdl is not None and p["category"] != "base_body") else [pm]
                    self._current_body_model = merge_loaded_models(layers)
                    self._update_viewport_scene()
                    # Smart camera framing per category!
                    cat = p["category"]
                    if cat == "socks_shoes":
                        self.viewport.yaw, self.viewport.pitch, self.viewport.dist = 0.20, -0.05, 1.42
                        self.viewport.target[:] = [0.0, 0.36, 0.0]
                    elif cat in ("tops", "outerwear", "underwear"):
                        self.viewport.yaw, self.viewport.pitch, self.viewport.dist = 0.16, 0.03, 1.48
                        self.viewport.target[:] = [0.0, 1.04, 0.0]
                    elif cat == "bottoms":
                        self.viewport.yaw, self.viewport.pitch, self.viewport.dist = 0.16, 0.02, 1.52
                        self.viewport.target[:] = [0.0, 0.78, 0.0]
                    else:
                        self.viewport.set_view_preset("full")
                    self._capture_current_viewport_thumb(tp)
                    if tp.exists():
                        generated += 1
                except Exception:
                    continue
        finally:
            self.viewport.stocking_mode = prev_stk
            self.viewport.set_view_preset("full")
            QApplication.restoreOverrideCursor()
        self._populate_part_library_combos()
        if not silent:
            QMessageBox.information(self, "部件缩略图已刷新", f"共生成 {generated} 张 3D 部件缩略图！")
        return generated

    def _bake_layered_outfit_blender(self) -> None:
        ordered_keys = [k for k, _ in PART_CATEGORIES if k in self._active_layer_parts]
        selected_parts = [self._active_layer_parts[k] for k in ordered_keys]
        if not selected_parts:
            QMessageBox.information(self, "提示", "请先在 7 层部件墙中选择要合并的部件。")
            return
        blender_exe = Path(self.cfg.get("tools", {}).get("blender_exe", ""))
        if not blender_exe.exists():
            QMessageBox.warning(self, "未找到 Blender", f"请在 ue4port.config.json 中配置有效的 blender_exe:\n{blender_exe}")
            return
        name, ok = QInputDialog.getText(self, "命名叠穿新服装", "输入合模导出名称:", text="CustomLayeredOutfit")
        if not ok or not name.strip():
            return
        safe_name = "".join(c if c.isalnum() or c in "-_" else "_" for c in name.strip()) or "CustomLayeredOutfit"
        out_dir = self.work_dir / "layered_outfits" / safe_name
        out_dir.mkdir(parents=True, exist_ok=True)
        out_fbx = out_dir / f"SK_chr_body_{safe_name}.fbx"
        rep_json = out_dir / "assembly_report.json"
        job_json = out_dir / "assembly_job.json"
        hidden_mats = [k for k, v in self.viewport.material_overrides.items() if isinstance(v, dict) and v.get("hidden")]

        # Bake stocking overlay onto skin PNG if active
        baked_skin = ""
        if self.viewport.stocking_mode > 0 and self._current_skin_png and self._current_skin_png.exists():
            skin_out = out_dir / f"T_chr_body_{safe_name}_skin_stocking.png"
            bake_stocking_overlay_png(
                self._current_skin_png,
                skin_out,
                self.viewport.stocking_mode,
                self.viewport.stocking_color,
                self.viewport.stocking_opacity,
                self.viewport.stocking_height,
            )
            baked_skin = str(skin_out)

        job_payload = {
            "mesh_name": f"SK_chr_body_{safe_name}",
            "output_fbx": str(out_fbx),
            "report_json": str(rep_json),
            "hidden_materials": hidden_mats,
            "baked_skin_png": baked_skin,
            "layers": [{"category": p["category"], "gltf_path": p["gltf_path"], "part_id": p["part_id"]} for p in selected_parts],
        }
        job_json.write_text(json.dumps(job_payload, ensure_ascii=False, indent=2), encoding="utf-8")

        script = self.repo_root / "tools" / "blender_ue4_helpers" / "starlit_part_assembler.py"
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            proc = subprocess.run(
                [str(blender_exe), "--background", "--python", str(script), "--", "--job", str(job_json)],
                capture_output=True,
                text=True,
                check=False,
            )
            if proc.returncode != 0 or not out_fbx.exists():
                QMessageBox.warning(self, "Blender 合模失败", (proc.stderr or proc.stdout)[-800:])
                return
            rep = json.loads(rep_json.read_text(encoding="utf-8")) if rep_json.exists() else {}
            QMessageBox.information(
                self,
                "叠穿合模导出成功",
                f"已通过 Blender 无头自动合模 + 防穿模处理！\n\n"
                f"导出 FBX: {out_fbx}\n"
                f"合并层数: {rep.get('layers_merged', len(selected_parts))} 层 | 顶点数: {rep.get('vertex_count', '?'):,}\n"
                + (f"已烘焙丝袜皮肤贴图: {baked_skin}\n" if baked_skin else ""),
            )
        finally:
            QApplication.restoreOverrideCursor()

    def _on_pose_changed(self, idx: int) -> None:
        if idx >= 0:
            self._current_pose = str(self.pose_combo.itemData(idx) or "idol_idle")
            self._update_viewport_scene()

    def _on_light_changed(self, idx: int) -> None:
        if idx >= 0:
            self.viewport.set_lighting_preset(str(self.light_combo.itemData(idx) or "stage_warm"))

    def _autoload_initial_3d_character(self) -> None:
        """Load real 3D Haruka Amami (chr0101) face/eyes/hair + Colorful Session (cos001A) stage dress on startup."""
        try:
            if self.extractor.can_read_retail_paks:
                self.load_retail_idol_3d("chr0101", refresh_scene=False)
                self.load_official_costume_3d("cos001A")
                return

            self._shared_bank = self.extractor.ensure_shared_skin_and_hair(self.mods_dir)
            self._current_skin_png = self._shared_bank.get("skin_png")
            if self._shared_bank.get("hair_gltf"):
                self._current_hair_model = load_gltf_model(
                    self._shared_bank["hair_gltf"],
                    uasset_path=self._shared_bank.get("hair_uasset"),
                    fallback_skin_png=self._current_skin_png,
                )
            if self.tryon_cos_list.count() > 0:
                m = self.tryon_cos_list.item(0).data(Qt.ItemDataRole.UserRole)
                first_pak = Path(m["abs_path"] if isinstance(m, dict) else m[0])
                self.load_costume_pak_3d(first_pak)
        except Exception as exc:
            self.mesh_info_lbl.setText(f"3D 预加载提示: {exc}")

    def _sync_idol_selectors(self, idol_id: str) -> None:
        self._syncing_idol_ui = True
        try:
            for cb in (self.idol_combo, self.header_idol_combo):
                idx = cb.findData(idol_id)
                if idx >= 0 and cb.currentIndex() != idx:
                    cb.setCurrentIndex(idx)
            for row in range(self.idols_list.count()):
                it = self.idols_list.item(row)
                if it.data(Qt.ItemDataRole.UserRole) == idol_id:
                    self.idols_list.setCurrentRow(row)
                    break
        finally:
            self._syncing_idol_ui = False

    def load_retail_idol_3d(self, idol_id: str, refresh_scene: bool = True) -> None:
        """Extract & bind an idol's real 3D face, eyes, hair, and body skin tone + LUT from retail Paks."""
        cid = idol_id.strip().lower()
        self.state["idol_id"] = cid
        self._sync_idol_selectors(cid)
        if not self.extractor.can_read_retail_paks:
            return

        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            info = self.extractor.extract_retail_idol(cid)
            self._current_skin_png = info.get("skin_png")
            self._current_skin_lut_png = info.get("skin_lut_png")
            if info.get("face_gltf"):
                self._current_face_model = load_gltf_model(
                    info["face_gltf"],
                    fallback_skin_png=self._current_skin_png,
                    fallback_skin_lut_png=self._current_skin_lut_png,
                )
                self._capture_orig_face_textures()
            if info.get("hair_gltf"):
                self._current_hair_model = load_gltf_model(
                    info["hair_gltf"],
                    fallback_skin_png=self._current_skin_png,
                    fallback_skin_lut_png=self._current_skin_lut_png,
                )
                self._capture_orig_hair_textures()
                self.state["active_hair_pak"] = ""
                if hasattr(self, "cross_hair_combo"):
                    self._syncing_idol_ui = True
                    self.cross_hair_combo.setCurrentIndex(0)
                    self._syncing_idol_ui = False
            if self._current_body_model and self._current_skin_png:
                for prim in self._current_body_model.primitives:
                    if prim.is_skin:
                        prim.texture_path = self._current_skin_png
                        if self._current_skin_lut_png:
                            prim.lut_texture_path = self._current_skin_lut_png
            if refresh_scene:
                cur_cos = str(self.state.get("active_costume_id", ""))
                if cur_cos.startswith("priv_001_chr") and cid not in cur_cos:
                    cand_priv = f"priv_001_{cid}_a_01"
                    if any(c["id"] == cand_priv for c in self.asset_db.get("costumes", [])):
                        self.load_official_costume_3d(cand_priv)
                        return
                self._update_viewport_scene()
        finally:
            QApplication.restoreOverrideCursor()

    def load_official_costume_3d(self, costume_id: str) -> None:
        """Extract & render any of the 108 official stage or casual costumes from retail Paks (including dual-mesh cos008)."""
        if not self.extractor.can_read_retail_paks:
            QMessageBox.information(self, "提示", "当前未检测到原版 Paks 密钥配置，请点击本地 ~mods 服装包进行 3D 试穿。")
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            info = self.extractor.extract_retail_costume(costume_id)
            target_gltfs = info.get("body_gltfs") or ([info["body_gltf"]] if info.get("body_gltf") else [])
            if not target_gltfs:
                QMessageBox.warning(self, "未找到网格", f"未在原版包中找到服装槽位 {costume_id} 的 3D 网格。")
                return
            loaded_parts = [
                load_gltf_model(
                    g,
                    fallback_skin_png=self._current_skin_png,
                    fallback_skin_lut_png=self._current_skin_lut_png,
                    variant_letter=info.get("variant_letter", ""),
                    retail_extractor=self.extractor,
                )
                for g in target_gltfs
            ]
            self._current_body_model = merge_loaded_models(loaded_parts)
            self._active_mod_pak_path = None
            self._set_submesh_choices([])
            self.state["active_costume_id"] = costume_id
            self.state["active_costume_pak"] = ""
            cos_meta = next((c for c in self.asset_db.get("costumes", []) if c["id"] == costume_id), None)
            self._current_costume_label = f"{costume_id} {cos_meta['name_jp']}" if cos_meta else costume_id
            self._update_viewport_scene()
        finally:
            QApplication.restoreOverrideCursor()

    def _set_submesh_choices(self, stems: list[str], active_stem: str = "") -> None:
        if not hasattr(self, "submesh_combo"):
            return
        self._syncing_submesh_ui = True
        self.submesh_combo.clear()
        if not stems:
            self.submesh_combo.addItem("（单网格 / 官方原版）", "")
            self.submesh_combo.setEnabled(False)
        else:
            for s in stems:
                self.submesh_combo.addItem(s, s)
            self.submesh_combo.setEnabled(len(stems) > 1)
            if active_stem:
                idx = self.submesh_combo.findData(active_stem)
                if idx >= 0:
                    self.submesh_combo.setCurrentIndex(idx)
        self._syncing_submesh_ui = False

    def _on_submesh_combo_changed(self, idx: int) -> None:
        if self._syncing_submesh_ui or idx < 0 or not self._active_mod_pak_path:
            return
        stem = str(self.submesh_combo.itemData(idx) or "")
        if stem and self._active_mod_pak_path.exists():
            self.load_costume_pak_3d(self._active_mod_pak_path, preferred_stem=stem)

    def load_costume_pak_3d(
        self,
        pak_path: Path,
        sk_stems_hint: list[str] | None = None,
        preferred_stem: str = "",
    ) -> None:
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            only_stems: list[str] | None = None
            if preferred_stem:
                base_prefix = preferred_stem.replace("_inner", "")
                if sk_stems_hint:
                    only_stems = [s for s in sk_stems_hint if s.lower().startswith(base_prefix.lower())] or [preferred_stem]
                else:
                    only_stems = [preferred_stem]
            elif sk_stems_hint and pak_path.stat().st_size > 45_000_000:
                cid = str(self.state.get("idol_id", "chr0101")).lower()
                idol_matches = [s for s in sk_stems_hint if cid in s.lower()]
                picked = idol_matches[0] if idol_matches else sk_stems_hint[0]
                base_prefix = picked.replace("_inner", "")
                only_stems = [s for s in sk_stems_hint if s.lower().startswith(base_prefix.lower())]

            info = self.extractor.extract_pak_to_cache(pak_path, only_stems=only_stems)
            body_gltfs = [g for g in info["gltfs"] if g.stem.lower().startswith("sk_chr_body_")]
            if not body_gltfs:
                body_gltfs = [g for g in info["gltfs"] if "body" in g.stem.lower() or "cos" in g.stem.lower() or "priv" in g.stem.lower()]
            if not body_gltfs:
                QMessageBox.information(self, "未找到 3D 网格", f"{pak_path.name} 中不包含可预览的 SK_ 服装骨骼网格。")
                return

            cid = str(self.state.get("idol_id", "chr0101")).lower()
            if preferred_stem:
                pref_matches = [g for g in body_gltfs if g.stem.lower() == preferred_stem.lower()]
                primary = pref_matches[0] if pref_matches else body_gltfs[0]
            else:
                idol_gltfs = [g for g in body_gltfs if cid in g.stem.lower()]
                primary = idol_gltfs[0] if idol_gltfs else body_gltfs[0]

            primary_folder = primary.parent
            base_stem = primary.stem.lower().replace("_inner", "")
            companion_gltfs = [
                g
                for g in body_gltfs
                if g.parent == primary_folder and (g.stem.lower() == base_stem or g.stem.lower().startswith(base_stem + "_"))
            ]
            target_gltfs = companion_gltfs or [primary]

            loaded_parts = [
                load_gltf_model(
                    g,
                    uasset_path=info["uasset_map"].get(g.stem),
                    fallback_skin_png=self._current_skin_png or self._shared_bank.get("skin_png"),
                    fallback_skin_lut_png=self._current_skin_lut_png,
                    retail_extractor=self.extractor,
                )
                for g in target_gltfs
            ]
            self._current_body_model = merge_loaded_models(loaded_parts)
            self._active_mod_pak_path = pak_path
            all_stems = sk_stems_hint if sk_stems_hint else [g.stem for g in body_gltfs]
            self._set_submesh_choices(all_stems, active_stem=primary.stem)
            self.state["active_costume_pak"] = pak_path.name
            self.state["active_costume_id"] = ""
            self._current_costume_label = f"Mod:{pak_path.stem}"
            self._update_viewport_scene()
        finally:
            QApplication.restoreOverrideCursor()

    def _tryon_current_idol_casual(self) -> None:
        cid = str(self.state.get("idol_id", "chr0101")).lower()
        target_priv = f"priv_001_{cid}_a_01"
        if any(c["id"] == target_priv for c in self.asset_db.get("costumes", [])):
            self.load_official_costume_3d(target_priv)

    def _on_official_costume_clicked(self, item: QListWidgetItem) -> None:
        cid = item.data(Qt.ItemDataRole.UserRole)
        if cid:
            self.load_official_costume_3d(str(cid))

    def load_workspace_entry_3d(self, entry: dict[str, Any], auto_thumb: bool = True, item: QListWidgetItem | None = None) -> None:
        entry_id = str(entry["entry_id"])
        entry_dir = self.costume_workspace_dir / "entries" / entry_id
        if not entry_dir.exists():
            QMessageBox.warning(self, "目录不存在", f"未找到拆包目录:\n{entry_dir}")
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            info = self.extractor.extract_workspace_entry_to_cache(entry_dir, entry_id)
            body_gltfs = [g for g in info["gltfs"] if g.stem.lower().startswith("sk_chr_body_")]
            if not body_gltfs:
                body_gltfs = [g for g in info["gltfs"] if "body" in g.stem.lower() or "cos" in g.stem.lower() or "priv" in g.stem.lower()]
            if not body_gltfs:
                QMessageBox.information(self, "未找到 3D 网格", f"{entry['display_name']} 中不包含可预览的 SK_ 服装骨骼网格。")
                return
            cid = str(self.state.get("idol_id", "chr0101")).lower()
            idol_gltfs = [g for g in body_gltfs if cid in g.stem.lower()]
            primary = idol_gltfs[0] if idol_gltfs else body_gltfs[0]
            base_stem = primary.stem.lower().replace("_inner", "")
            companion = [
                g for g in body_gltfs
                if g.parent == primary.parent and (g.stem.lower() == base_stem or g.stem.lower().startswith(base_stem + "_"))
            ]
            loaded_parts = [
                load_gltf_model(
                    g,
                    uasset_path=info["uasset_map"].get(g.stem),
                    fallback_skin_png=self._current_skin_png or self._shared_bank.get("skin_png"),
                    fallback_skin_lut_png=self._current_skin_lut_png,
                    retail_extractor=self.extractor,
                )
                for g in (companion or [primary])
            ]
            self._current_body_model = merge_loaded_models(loaded_parts)
            self._active_mod_pak_path = None
            self.state["active_costume_pak"] = entry_id
            self.state["active_costume_id"] = ""
            self._current_costume_label = str(entry["display_name"])
            self._update_viewport_scene()

            if auto_thumb:
                out_p = self.extractor.cache_root / "ws_thumbs" / f"{entry_id}.png"
                if not out_p.exists():
                    out_p.parent.mkdir(parents=True, exist_ok=True)
                    QApplication.processEvents()
                    self._capture_current_viewport_thumb(out_p)
                    if out_p.exists() and item is not None:
                        item.setIcon(QIcon(QPixmap(str(out_p))))
        finally:
            QApplication.restoreOverrideCursor()

    def _on_tryon_costume_clicked(self, item: QListWidgetItem) -> None:
        m = item.data(Qt.ItemDataRole.UserRole)
        if isinstance(m, dict) and m.get("_kind") == "ws_entry":
            self.load_workspace_entry_3d(m, auto_thumb=True, item=item)
            return
        if isinstance(m, dict):
            pak_path = Path(m["abs_path"])
            sk_hint = [s for s in m.get("sk_body_meshes", []) if s.lower().startswith("sk_chr_body_")]
        else:
            pak_path = Path(m[0] if isinstance(m, tuple) else m)
            sk_hint = m[1] if isinstance(m, tuple) else None
        if pak_path.exists():
            self.load_costume_pak_3d(pak_path, sk_stems_hint=sk_hint)

    # ------------------------------------------------------------------
    # Costume & Mod File CRUD (Import / Rename / Toggle / Delete / Reveal)
    # ------------------------------------------------------------------
    def _selected_costume_mod_entry(self) -> dict[str, Any] | None:
        it = self.tryon_cos_list.currentItem()
        if not it:
            return None
        data = it.data(Qt.ItemDataRole.UserRole)
        return data if isinstance(data, dict) else None

    def _selected_manager_mod_entry(self) -> dict[str, Any] | None:
        it = self.mods_list.currentItem()
        if not it:
            return None
        rel_path, _ = it.data(Qt.ItemDataRole.UserRole)
        return next((m for m in self.catalog_data.get("mods", []) if m["rel_path"] == rel_path), None)

    def _import_costume_mod(self) -> None:
        fp, _ = QFileDialog.getOpenFileName(
            self, "导入服装 / Mod 包 (.pak 或 .zip)", str(self.repo_root), "Mod Files (*.pak *.zip)"
        )
        if not fp:
            return
        try:
            if self._is_unified_workspace_active():
                repak = Path(self.cfg["tools"]["repak_exe"])
                added = import_pak_into_workspace(self.costume_workspace_dir, Path(fp), repak)
                self._populate_tryon_lists()
                QMessageBox.information(
                    self,
                    "已拆包加入统一服装库",
                    f"共拆包导入 {len(added)} 套独立服装。\n请点击【⚡同步单Pak】写入唯一 {MASTER_PAK_STEM}.pak。",
                )
                return
            sig = Path(self.cfg.get("game", {}).get("template_sig_path", ""))
            res = import_mod_pak(Path(fp), self.mods_dir, category="04_Costumes", template_sig=sig if sig.exists() else None)
            self._refresh_all_data()
            QMessageBox.information(self, "导入成功", "已导入到 ~mods/04_Costumes:\n" + "\n".join(res["imported"]))
        except Exception as exc:
            QMessageBox.warning(self, "导入失败", str(exc))

    def _rebuild_master_costume_pak(self) -> None:
        if not self._is_unified_workspace_active():
            QMessageBox.information(self, "提示", "当前未启用统一服装工作区。")
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            repak = Path(self.cfg["tools"]["repak_exe"])
            sig = Path(self.cfg.get("game", {}).get("template_sig_path", ""))
            res = build_master_costume_pak(
                self.costume_workspace_dir,
                self.mods_dir,
                repak,
                sig_source=sig if sig.exists() else None,
                archive_old_paks_dir=self.repo_root / "待移除" / "05_已拆包合并的旧服装Mod",
            )
            self._refresh_all_data()
            QMessageBox.information(
                self,
                "唯一服装 Pak 同步完成",
                f"已打包合并为唯一服装包:\n{res['master_pak']}\n\n"
                f"已启用服装: {res['enabled_costumes']} / {res['total_costumes']} 套\n"
                f"打包文件数: {res['packed_files']:,}  |  压缩后体积: {res['size_mb']:.1f} MB",
            )
        except Exception as exc:
            QMessageBox.warning(self, "同步失败", str(exc))
        finally:
            QApplication.restoreOverrideCursor()

    def _rename_mod_entry(self, entry: dict[str, Any] | None) -> None:
        if not entry:
            QMessageBox.information(self, "提示", "请先选中一个 Mod 项。")
            return
        cur_stem = entry["name"][:-4] if entry["name"].lower().endswith(".pak") else Path(entry["name"]).stem
        new_name, ok = QInputDialog.getText(self, "重命名 Mod", "输入新的 Mod 名称（不含 .pak，将自动同步重命名 .sig）:", text=cur_stem)
        if not ok or not new_name.strip() or new_name.strip() == cur_stem:
            return
        try:
            rename_mod(self.mods_dir, entry["rel_path"], new_name.strip())
            self._refresh_all_data()
        except Exception as exc:
            QMessageBox.warning(self, "重命名失败", str(exc))

    def _toggle_mod_entry(self, entry: dict[str, Any] | None) -> None:
        if not entry:
            QMessageBox.information(self, "提示", "请先选中一个 Mod 项。")
            return
        try:
            toggle_mod(self.mods_dir, entry["rel_path"], not entry["enabled"])
            self._refresh_all_data()
        except Exception as exc:
            QMessageBox.warning(self, "操作失败", str(exc))

    def _delete_mod_entry(self, entry: dict[str, Any] | None) -> None:
        if not entry:
            QMessageBox.information(self, "提示", "请先选中一个 Mod 项。")
            return
        reply = QMessageBox.question(
            self,
            "确认删除 Mod",
            f"确定删除该 Mod 及其配套 .sig 文件吗？\n\n{entry['rel_path']}\n\n（文件会安全移入 待移除\\04_手动删除的Mod\\，可随时找回）",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        try:
            trash = self.repo_root / "待移除" / "04_手动删除的Mod"
            delete_mod(self.mods_dir, entry["rel_path"], trash_dir=trash)
            self._refresh_all_data()
        except Exception as exc:
            QMessageBox.warning(self, "删除失败", str(exc))

    def _reveal_mod_entry(self, entry: dict[str, Any] | None) -> None:
        if not entry:
            return
        p = Path(entry["abs_path"])
        if p.exists():
            subprocess.Popen(["explorer", "/select,", str(p)])

    def _rename_selected_costume_mod(self) -> None:
        e = self._selected_costume_mod_entry()
        if not e:
            QMessageBox.information(self, "提示", "请先选中一个服装卡片。")
            return
        if e.get("_kind") == "ws_entry":
            new_name, ok = QInputDialog.getText(self, "重命名服装", "输入新的显示名称:", text=str(e["display_name"]))
            if not ok or not new_name.strip():
                return
            rename_workspace_entry(self.costume_workspace_dir, e["entry_id"], new_name.strip())
            self._populate_tryon_lists()
            return
        self._rename_mod_entry(e)

    def _selected_costume_mod_entries(self) -> list[dict[str, Any]]:
        entries: list[dict[str, Any]] = []
        for it in self.tryon_cos_list.selectedItems():
            data = it.data(Qt.ItemDataRole.UserRole)
            if isinstance(data, dict):
                entries.append(data)
        if not entries:
            cur = self._selected_costume_mod_entry()
            if cur:
                entries.append(cur)
        return entries

    def _toggle_selected_costume_mod(self) -> None:
        entries = self._selected_costume_mod_entries()
        if not entries:
            QMessageBox.information(self, "提示", "请先选中一个或多个服装卡片。")
            return
        if entries[0].get("_kind") == "ws_entry":
            for e in entries:
                set_workspace_entry_enabled(self.costume_workspace_dir, e["entry_id"], not e.get("enabled"))
            self._populate_tryon_lists()
            return
        for e in entries:
            try:
                toggle_mod(self.mods_dir, e["rel_path"], not e["enabled"])
            except Exception:
                continue
        self._refresh_all_data()

    def _delete_selected_costume_mod(self) -> None:
        entries = self._selected_costume_mod_entries()
        if not entries:
            QMessageBox.information(self, "提示", "请先选中一个或多个服装卡片。")
            return
        if entries[0].get("_kind") == "ws_entry":
            names = "\n".join(f"• {e['display_name']} ({e['target_slot']})" for e in entries[:10])
            if len(entries) > 10:
                names += f"\n... 共 {len(entries)} 套"
            reply = QMessageBox.question(
                self,
                "确认删除服装",
                f"确定从统一服装库删除选中的 {len(entries)} 套服装吗？\n\n{names}\n\n"
                "（文件将安全移入 待移除\\04_手动删除的Mod\\workspace_entries\\，删除后点【⚡同步单Pak】即生效）",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if reply != QMessageBox.StandardButton.Yes:
                return
            trash = self.repo_root / "待移除" / "04_手动删除的Mod" / "workspace_entries"
            delete_workspace_entries(self.costume_workspace_dir, [e["entry_id"] for e in entries], trash)
            self._populate_tryon_lists()
            return
        if len(entries) == 1:
            self._delete_mod_entry(entries[0])
            return
        names = "\n".join(f"• {e['rel_path']}" for e in entries[:10])
        if len(entries) > 10:
            names += f"\n... 共 {len(entries)} 项"
        reply = QMessageBox.question(
            self,
            "确认批量删除服装 Mod",
            f"确定批量删除选中的 {len(entries)} 个服装 Mod 及其配套 .sig 吗？\n\n{names}\n\n（均安全移入 待移除\\04_手动删除的Mod\\ 可找回）",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        trash = self.repo_root / "待移除" / "04_手动删除的Mod"
        for e in entries:
            try:
                delete_mod(self.mods_dir, e["rel_path"], trash_dir=trash)
            except Exception:
                continue
        self._refresh_all_data()

    def _reveal_selected_costume_mod(self) -> None:
        e = self._selected_costume_mod_entry()
        if e and e.get("_kind") == "ws_entry":
            p = self.costume_workspace_dir / "entries" / e["entry_id"]
            if p.exists():
                subprocess.Popen(["explorer", str(p)])
                return
        mpak = self.mods_dir / "04_Costumes" / f"{MASTER_PAK_STEM}.pak"
        if self._is_unified_workspace_active() and mpak.exists():
            subprocess.Popen(["explorer", "/select,", str(mpak)])
            return
        self._reveal_mod_entry(e)

    def _rename_selected_manager_mod(self) -> None:
        self._rename_mod_entry(self._selected_manager_mod_entry())

    def _toggle_selected_manager_mod(self) -> None:
        self._toggle_mod_entry(self._selected_manager_mod_entry())

    def _delete_selected_manager_mod(self) -> None:
        self._delete_mod_entry(self._selected_manager_mod_entry())

    def _reveal_selected_manager_mod(self) -> None:
        self._reveal_mod_entry(self._selected_manager_mod_entry())

    def _on_costume_mod_context_menu(self, pos: QPoint) -> None:
        item = self.tryon_cos_list.itemAt(pos)
        if not item:
            return
        self.tryon_cos_list.setCurrentItem(item)
        entry = self._selected_costume_mod_entry()
        if not entry:
            return
        menu = QMenu(self)
        act_try = menu.addAction("👗 立即 3D 试穿")
        act_tog = menu.addAction("⚪ 禁用此 Mod" if entry["enabled"] else "🟢 启用此 Mod")
        act_ren = menu.addAction("✏️ 重命名...")
        act_rev = menu.addAction("📂 在资源管理器中打开")
        menu.addSeparator()
        act_del = menu.addAction("🗑️ 删除（移入待移除）")
        chosen = menu.exec(self.tryon_cos_list.mapToGlobal(pos))
        if chosen == act_try:
            self._on_tryon_costume_clicked(item)
        elif chosen == act_tog:
            self._toggle_selected_costume_mod()
        elif chosen == act_ren:
            self._rename_selected_costume_mod()
        elif chosen == act_rev:
            self._reveal_selected_costume_mod()
        elif chosen == act_del:
            self._delete_selected_costume_mod()

    def _on_manager_mod_context_menu(self, pos: QPoint) -> None:
        item = self.mods_list.itemAt(pos)
        if not item:
            return
        self.mods_list.setCurrentItem(item)
        entry = self._selected_manager_mod_entry()
        if not entry:
            return
        menu = QMenu(self)
        act_tog = menu.addAction("⚪ 禁用此 Mod" if entry["enabled"] else "🟢 启用此 Mod")
        act_ren = menu.addAction("✏️ 重命名...")
        act_rev = menu.addAction("📂 在资源管理器中打开")
        menu.addSeparator()
        act_del = menu.addAction("🗑️ 删除（移入待移除）")
        chosen = menu.exec(self.mods_list.mapToGlobal(pos))
        if chosen == act_tog:
            self._toggle_mod_entry(entry)
        elif chosen == act_ren:
            self._rename_mod_entry(entry)
        elif chosen == act_rev:
            self._reveal_mod_entry(entry)
        elif chosen == act_del:
            self._delete_mod_entry(entry)

    def _on_tryon_hair_clicked(self, item: QListWidgetItem) -> None:
        payload = item.data(Qt.ItemDataRole.UserRole)
        pak_path = Path(payload[0] if isinstance(payload, tuple) else payload)
        if not pak_path.exists():
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            info = self.extractor.extract_pak_to_cache(pak_path)
            hair_gltfs = [g for g in info["gltfs"] if "hair" in g.stem.lower()]
            if not hair_gltfs:
                return
            hg = hair_gltfs[0]
            self._current_hair_model = load_gltf_model(
                hg,
                uasset_path=info["uasset_map"].get(hg.stem),
                fallback_skin_png=self._current_skin_png or self._shared_bank.get("skin_png"),
                retail_extractor=self.extractor,
            )
            self.state["active_hair_pak"] = pak_path.name
            self._update_viewport_scene()
        finally:
            QApplication.restoreOverrideCursor()

    def _open_external_gltf(self) -> None:
        fp, _ = QFileDialog.getOpenFileName(self, "选择外部 glTF 3D 模型", str(self.repo_root), "glTF Model (*.gltf)")
        if not fp:
            return
        mdl = load_gltf_model(Path(fp), fallback_skin_png=self._current_skin_png)
        self._current_body_model = mdl
        self._current_costume_label = Path(fp).name
        self.viewport.set_scene_models(mdl, None, face_model=None, add_head_bridge=False)
        self.mesh_info_lbl.setText(f"外部 3D 模型: {Path(fp).name}")

    # ------------------------------------------------------------------
    # List Populators & Parameter Callbacks
    # ------------------------------------------------------------------
    def _populate_official_costumes(self) -> None:
        self.official_cos_list.clear()
        q = self.cos_search.text().strip().lower()
        icon_root = self.extractor.cache_root / "official_icons"
        icon_map: dict[str, Path] = {}
        if icon_root.exists():
            for p in icon_root.rglob("*.png"):
                icon_map[p.stem.lower()] = p

        # Show stage costumes (cos*) first, followed by personal casual outfits (priv_*)
        flt_mode = self.cos_filter.currentIndex() if hasattr(self, "cos_filter") else 0
        ordered = sorted(
            self.asset_db.get("costumes", []),
            key=lambda c: (1 if str(c["id"]).lower().startswith("priv_") else 0, str(c["id"]).lower()),
        )

        seen_ids: set[str] = set()
        for c in ordered:
            cid = str(c["id"])
            clow = cid.lower()
            if clow in seen_ids:
                continue
            seen_ids.add(clow)
            is_priv = clow.startswith("priv_")
            is_redundant_variant = is_priv and "_b" in clow
            if flt_mode == 0 and is_redundant_variant and not q:
                continue
            if flt_mode == 1 and is_priv:
                continue
            if flt_mode == 2 and (not is_priv or is_redundant_variant):
                continue
            hay = f"{cid} {c['name_jp']} {c['name_en']} {c['ue4_folder']}".lower()
            if q and q not in hay:
                continue
            short_jp = c["name_jp"] if len(c["name_jp"]) <= 8 else (c["name_jp"][:7] + "…")
            short_id = cid if not is_priv else clow.replace("priv_001_", "").replace("_a_01", "")
            it = QListWidgetItem(f"{short_jp}\n{short_id}")
            it.setToolTip(f"{cid} | {c['name_jp']} ({c['name_en']})\n槽位路径: {c['ue4_content_path']}")
            it.setData(Qt.ItemDataRole.UserRole, cid)
            ip = (
                icon_map.get(clow)
                or icon_map.get(f"wdt_{clow}")
                or icon_map.get(f"wdt_{clow[:6]}a")
                or icon_map.get(f"wdt_{clow[:6]}")
            )
            if ip and ip.exists():
                it.setIcon(QIcon(QPixmap(str(ip))))
            else:
                it.setIcon(self._placeholder_card_icon(short_jp, size=(94, 94)))
            self.official_cos_list.addItem(it)
        if hasattr(self, "costume_tabs"):
            self.costume_tabs.setTabText(1, f"👗 原版({self.official_cos_list.count()})")

    def _prewarm_missing_official_icons(self) -> int:
        """Render real 3D thumbnails for any official costumes (e.g. 35 casual outfits) lacking WDT_ game icons."""
        icon_root = self.extractor.cache_root / "official_icons"
        icon_root.mkdir(parents=True, exist_ok=True)
        existing = {p.stem.lower() for p in icon_root.rglob("*.png")}
        generated = 0
        self._current_pose = "idol_idle"
        self.viewport.set_view_preset("full")
        for c in self.asset_db.get("costumes", []):
            cid = str(c["id"])
            clow = cid.lower()
            if clow.startswith("priv_") and "_b" in clow:
                continue
            if clow in existing or f"wdt_{clow}" in existing or f"wdt_{clow[:6]}a" in existing or f"wdt_{clow[:6]}" in existing:
                continue
            out_p = icon_root / f"{clow}.png"
            try:
                # For priv_001_chrXXXX_a_01, switch to that idol so the thumbnail shows her in her own casual outfit!
                if clow.startswith("priv_001_chr"):
                    idol_id = clow.split("_")[2]
                    self.load_retail_idol_3d(idol_id, refresh_scene=False)
                self.load_official_costume_3d(cid)
                QApplication.processEvents()
                self._capture_current_viewport_thumb(out_p)
                if out_p.exists():
                    generated += 1
            except Exception:
                continue
        self.load_retail_idol_3d("chr0101", refresh_scene=False)
        self.load_official_costume_3d("cos001A")
        self._populate_official_costumes()
        return generated

    def _on_prewarm_official_icons_btn(self) -> None:
        self.lbl_3d_status.setText("正在为缺少官方图标的原版/私服渲染真实 3D 缩略图...")
        QApplication.processEvents()
        cnt = self._prewarm_missing_official_icons()
        QMessageBox.information(self, "官方缩略图已补全", f"本次共渲染补全了 {cnt} 张官方/私服 3D 缩略图。")

    def _populate_idols_list(self) -> None:
        self.idols_list.clear()
        q = self.idol_search.text().strip().lower()
        for i in self.asset_db.get("idols", []):
            hay = f"{i['id']} {i['name_jp']} {i['name_en']} {i['group']}".lower()
            if q and q not in hay:
                continue
            it = QListWidgetItem(f"🎤 {i['id']} | {i['name_jp']} ({i['name_en']}) — {i['group']}")
            it.setData(Qt.ItemDataRole.UserRole, i["id"])
            self.idols_list.addItem(it)

    def _populate_mods_list(self) -> None:
        self.mods_list.clear()
        all_mods = self.catalog_data.get("mods", [])

        # Update category pill counts and live stats badge
        counts: dict[str, int] = {
            "ALL": len(all_mods),
            "01_Camera": 0,
            "02_Body_Skin": 0,
            "03_Physics": 0,
            "04_Costumes": 0,
            "05_Hair_Face": 0,
            "06_System_UI": 0,
            "CONFLICTS": 0,
        }
        for m in all_mods:
            rel = str(m.get("rel_path", "")).replace("\\", "/")
            top_dir = rel.split("/", 1)[0] if "/" in rel else ""
            if top_dir in counts:
                counts[top_dir] += 1
            if m.get("conflicts"):
                counts["CONFLICTS"] += 1

        short_labels = {
            "ALL": "全部",
            "01_Camera": "🎥镜头",
            "02_Body_Skin": "🧍身体",
            "03_Physics": "✨物理",
            "04_Costumes": "👗服装",
            "05_Hair_Face": "💇脸发",
            "06_System_UI": "⚙️系统",
            "CONFLICTS": "⚠️冲突",
        }
        for k, btn in getattr(self, "_mod_cat_buttons", {}).items():
            btn.setText(f"{short_labels[k]}({counts.get(k, 0)})")

        if hasattr(self, "mod_mgr_stats"):
            self.mod_mgr_stats.setText(
                f"启用 {self.catalog_data.get('enabled_mods', 0)}/{len(all_mods)}"
            )

        cat_badge_colors = {
            "01_Camera": ("镜头", "#233657", "#7cc4ff"),
            "02_Body_Skin": ("身体", "#38254a", "#d7a6ff"),
            "03_Physics": ("物理", "#3f2e1d", "#ffd080"),
            "04_Costumes": ("服装", "#422038", "#ff9ec8"),
            "05_Hair_Face": ("脸发", "#1d3d3c", "#74f2ce"),
            "06_System_UI": ("系统", "#252d42", "#b4c2e0"),
        }

        filtered = self._get_filtered_mods()
        for m in filtered:
            enabled = bool(m.get("enabled"))
            has_conf = bool(m.get("conflicts"))
            rel = str(m.get("rel_path", "")).replace("\\", "/")
            top_dir = rel.split("/", 1)[0] if "/" in rel else ""
            badge_txt, badge_bg, badge_fg = cat_badge_colors.get(
                top_dir, (str(m.get("category_label", "其他"))[:2], "#252d42", "#b4c2e0")
            )
            size_bytes = int(m.get("size_bytes", 0) or 0)
            if size_bytes <= 0 and m.get("abs_path") and Path(m["abs_path"]).exists():
                size_bytes = Path(m["abs_path"]).stat().st_size
            size_mb = size_bytes / (1024.0 * 1024.0)
            if size_mb >= 100.0:
                size_str = f"{size_mb:.0f}M"
            elif size_mb >= 1.0:
                size_str = f"{size_mb:.1f}M"
            else:
                size_str = f"{max(1, size_bytes // 1024)}K"
            stem = Path(m.get("name", rel)).name
            if stem.lower().endswith(".disabled"):
                stem = stem[:-9]
            if stem.lower().endswith(".pak"):
                stem = stem[:-4]

            card = QFrame()
            bg = "#171d2f" if enabled else "#121623"
            bd = "#663242" if has_conf else ("#2c3a5c" if enabled else "#20263a")
            card.setStyleSheet(
                f"QFrame {{ background: {bg}; border: 1px solid {bd}; border-radius: 10px; }}"
            )
            vlay = QVBoxLayout(card)
            vlay.setContentsMargins(9, 7, 9, 7)
            vlay.setSpacing(4)

            # Row 1: Toggle pill + Display Name + Badges + Icon Actions
            r1 = QHBoxLayout()
            r1.setSpacing(6)

            btn_tog = QPushButton("● 启用" if enabled else "○ 停用")
            btn_tog.setCursor(Qt.CursorShape.PointingHandCursor)
            btn_tog.setFixedHeight(22)
            if enabled:
                btn_tog.setStyleSheet(
                    "QPushButton { background: #173c2e; border: 1px solid #2ea674; color: #7ef7c2; "
                    "border-radius: 11px; padding: 0px 8px; font-size: 11px; font-weight: 700; }"
                    "QPushButton:hover { background: #1f4f3d; }"
                )
            else:
                btn_tog.setStyleSheet(
                    "QPushButton { background: #1e2334; border: 1px solid #39425e; color: #8c97b5; "
                    "border-radius: 11px; padding: 0px 8px; font-size: 11px; font-weight: 600; }"
                    "QPushButton:hover { border-color: #6b7ba6; color: #dce3f7; }"
                )
            btn_tog.clicked.connect(lambda _chk=False, entry=m: self._toggle_mod_entry(entry))
            r1.addWidget(btn_tog, 0)

            lbl_cat = QLabel(badge_txt)
            lbl_cat.setStyleSheet(
                f"background: {badge_bg}; color: {badge_fg}; border: none; "
                "border-radius: 5px; padding: 1px 6px; font-size: 10px; font-weight: 600;"
            )
            r1.addWidget(lbl_cat, 0)

            lbl_name = QLabel(stem)
            lbl_name.setToolTip(rel)
            name_col = "#f1f5ff" if enabled else "#7d88a8"
            lbl_name.setStyleSheet(
                f"color: {name_col}; border: none; background: transparent; font-size: 12px; font-weight: 700;"
            )
            lbl_name.setMinimumWidth(60)
            r1.addWidget(lbl_name, 1)

            lbl_sz = QLabel(size_str)
            lbl_sz.setStyleSheet(
                "color: #8895b8; border: none; background: transparent; font-size: 10px;"
            )
            r1.addWidget(lbl_sz, 0)

            if has_conf:
                lbl_cf = QLabel(f"⚠️{len(m['conflicts'])}")
                lbl_cf.setToolTip("存在资产路径冲突，右键可查看详情")
                lbl_cf.setStyleSheet(
                    "background: #4a1e2a; color: #ff8e9e; border: none; "
                    "border-radius: 5px; padding: 1px 5px; font-size: 10px; font-weight: 700;"
                )
                r1.addWidget(lbl_cf, 0)

            icon_btn_css = (
                "QPushButton { background: transparent; border: 1px solid transparent; color: #9aa7c9; "
                "border-radius: 5px; padding: 1px 4px; font-size: 11px; }"
                "QPushButton:hover { background: #263150; border-color: #3d4f7d; color: #ffffff; }"
            )
            for ico, tip, fn in [
                ("✏️", "重命名", lambda _c=False, entry=m: self._rename_mod_entry(entry)),
                ("📂", "在文件夹中定位", lambda _c=False, entry=m: self._reveal_mod_entry(entry)),
                ("🗑️", "移入待移除", lambda _c=False, entry=m: self._delete_mod_entry(entry)),
            ]:
                ib = QPushButton(ico)
                ib.setToolTip(tip)
                ib.setFixedSize(22, 22)
                ib.setCursor(Qt.CursorShape.PointingHandCursor)
                ib.setStyleSheet(icon_btn_css)
                ib.clicked.connect(fn)
                r1.addWidget(ib, 0)

            vlay.addLayout(r1)

            # Row 2: Clean readable Chinese summary (no horizontal cutoff!)
            summary = str(m.get("summary_zh", "") or "自定义 Mod 资源包")
            lbl_desc = QLabel(summary)
            lbl_desc.setWordWrap(True)
            desc_col = "#a6b3d4" if enabled else "#626d8a"
            lbl_desc.setStyleSheet(
                f"color: {desc_col}; border: none; background: transparent; font-size: 11px;"
            )
            vlay.addWidget(lbl_desc)

            it = QListWidgetItem()
            it.setData(Qt.ItemDataRole.UserRole, (m["rel_path"], enabled))
            it.setSizeHint(QSize(0, 68))
            self.mods_list.addItem(it)
            self.mods_list.setItemWidget(it, card)

    def _on_toggle_mod_item(self, item: QListWidgetItem) -> None:
        rel_path, enabled = item.data(Qt.ItemDataRole.UserRole)
        toggle_mod(self.mods_dir, rel_path, not enabled)
        self._refresh_all_data()

    def _on_create_scaffold_btn(self) -> None:
        item = self.official_cos_list.currentItem()
        if not item:
            QMessageBox.information(self, "请先选择槽位", "请先在下方官方 108 套服装列表中单击选中一个目标槽位。")
            return
        cid = str(item.data(Qt.ItemDataRole.UserRole))
        res = create_costume_mod_scaffold(self.work_dir, f"Custom_{cid}", cid)
        QMessageBox.information(self, "新服装脚手架已创建", f"槽位: {cid}\n目录:\n{res['staging_root']}")

    def _on_idol_combo(self, idx: int) -> None:
        if self._syncing_idol_ui or idx < 0:
            return
        cid = str(self.idol_combo.itemData(idx))
        if cid:
            self.load_retail_idol_3d(cid)

    def _on_header_idol_combo(self, idx: int) -> None:
        if self._syncing_idol_ui or idx < 0:
            return
        cid = str(self.header_idol_combo.itemData(idx))
        if cid:
            self.load_retail_idol_3d(cid)

    def _on_idol_list_clicked(self, item: QListWidgetItem) -> None:
        if self._syncing_idol_ui:
            return
        cid = str(item.data(Qt.ItemDataRole.UserRole) or "")
        if cid:
            self.load_retail_idol_3d(cid)

    def _on_glamor_changed(self, val: float) -> None:
        self.state["body"]["glamor_scale"] = val
        self.viewport.glamor_scale = val
        self.viewport.update()

    def _set_cam(self, key: str, val: float) -> None:
        self.state["camera"][key] = val
        if key == "focal_length":
            self.viewport.focal_length = val
            self.viewport.update()

    def _apply_cam_preset(self, pd: float, pu: float, bl: float, zm: float, fl: float, view_mode: str) -> None:
        self.sliders["limit_pitch_down"].set_value(pd)
        self.sliders["limit_pitch_up"].set_value(pu)
        self.sliders["bottom_limit"].set_value(bl)
        self.sliders["limit_zoom_max"].set_value(zm)
        self.sliders["focal_length"].set_value(fl)
        self.viewport.set_view_preset(view_mode)

    def _set_phys(self, key: str, val: float) -> None:
        self.state["physics"][key] = val
        if key == "mass_scale":
            self.viewport.mass_scale = val
        elif key == "damping_scale":
            self.viewport.damping_scale = val
        self.viewport.trigger_bounce(self.state["physics"]["max_velocity_scale"])

    def _apply_phys_preset(self, m: float, d: float, v: float) -> None:
        self.sliders["mass_scale"].set_value(m)
        self.sliders["damping_scale"].set_value(d)
        self.sliders["max_velocity_scale"].set_value(v)

    def _launch_local_game(self) -> None:
        groot = Path(self.cfg.get("game", {}).get("game_root", ""))
        exe = groot / "StarlitSeason.exe"
        if not exe.exists():
            exe = groot / "StarlitSeason" / "Binaries" / "Win64" / "StarlitSeason-Win64-Shipping.exe"
        if not exe.exists():
            QMessageBox.warning(self, "未找到游戏程序", f"未找到:\n{exe}")
            return
        subprocess.Popen([str(exe)], cwd=str(exe.parent))
        self.status_lbl.setText("已启动本地版星耀季节实机测试！")

    def _toggle_outline(self, checked: bool) -> None:
        self.viewport.show_outline = checked
        self.viewport.update()

    def _toggle_grid(self, checked: bool) -> None:
        self.viewport.show_grid = checked
        self.viewport.update()

    # ------------------------------------------------------------------
    # PNG Character Card Save / Load / Drag-Drop
    # ------------------------------------------------------------------
    def _compose_card_cover_png(self) -> bytes:
        snap = self.viewport.capture_card_qimage()
        sw, sh = snap.width(), snap.height()
        target_w = min(sw, int(sh * 0.75))
        cropped = snap.copy((sw - target_w) // 2, 0, target_w, sh).scaled(
            420, 560, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation
        )
        card_img = QImage(420, 560, QImage.Format.Format_RGBA8888)
        p = QPainter(card_img)
        p.drawImage(0, 0, cropped)
        p.fillRect(0, 476, 420, 84, QColor(14, 16, 25, 218))
        p.setPen(QPen(QColor("#ff6fa5"), 5))
        p.drawRect(2, 2, 416, 556)
        p.setPen(QColor("#ff6fa5"))
        p.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        p.drawText(16, 498, "UE4-ANIME-PORT // STARLIT IDOL CARD")
        p.setPen(QColor("#ffffff"))
        p.setFont(QFont("Microsoft YaHei UI", 15, QFont.Weight.Bold))
        p.drawText(16, 526, self.state["name"])
        p.setPen(QColor("#98a4c2"))
        p.setFont(QFont("Segoe UI", 9))
        p.drawText(16, 546, f"Idol: {self.state['idol_id']}  |  glamor: {self.state['body']['glamor_scale']:.2f}x")
        p.end()

        buf = QBuffer()
        buf.open(QIODevice.OpenModeFlag.WriteOnly)
        card_img.save(buf, "PNG")
        return bytes(buf.data())

    def _save_png_card(self) -> None:
        raw_png = self._compose_card_cover_png()
        card_bytes = embed_card_in_png(raw_png, self.state)
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in self.state["name"]) or "StarlitCard"
        self.cards_dir.mkdir(parents=True, exist_ok=True)
        out = self.cards_dir / f"{safe}.png"
        out.write_bytes(card_bytes)
        self._reload_cards_list()
        QMessageBox.information(self, "存卡成功", f"已保存 PNG 人物/方案卡:\n{out}")

    def _reload_cards_list(self) -> None:
        self.cards_list.clear()
        for item in list_saved_cards(self.cards_dir):
            it = QListWidgetItem(QIcon(QPixmap(item["path"])), f"{item['card'].get('name', item['filename'])}\n双击读取还原")
            it.setData(Qt.ItemDataRole.UserRole, item["card"])
            self.cards_list.addItem(it)

    def _apply_loaded_card(self, card: dict[str, Any]) -> None:
        if "name" in card:
            self.name_edit.setText(str(card["name"]))
        if "idol_id" in card and card["idol_id"]:
            self.load_retail_idol_3d(str(card["idol_id"]))
        if card.get("active_costume_id"):
            self.load_official_costume_3d(str(card["active_costume_id"]))
        for sec in ("camera", "body", "physics", "system_ui"):
            if sec in card and isinstance(card[sec], dict):
                self.state[sec].update(card[sec])
        self.chk_en_cam.setChecked(bool(self.state["camera"].get("enabled", True)))
        self.chk_en_body.setChecked(bool(self.state["body"].get("enabled", True)))
        self.chk_en_phys.setChecked(bool(self.state["physics"].get("enabled", True)))
        self.chk_en_sys.setChecked(bool(self.state["system_ui"].get("enabled", False)))

        for k in ("limit_pitch_down", "limit_pitch_up", "bottom_limit", "limit_zoom_max", "focal_length"):
            if k in self.state["camera"]:
                self.sliders[k].set_value(float(self.state["camera"][k]))
        if "glamor_scale" in self.state["body"]:
            self.sliders["glamor_scale"].set_value(float(self.state["body"]["glamor_scale"]))
        for k in ("mass_scale", "damping_scale", "max_velocity_scale"):
            if k in self.state["physics"]:
                self.sliders[k].set_value(float(self.state["physics"][k]))

    def _on_card_item_activated(self, item: QListWidgetItem) -> None:
        self._apply_loaded_card(item.data(Qt.ItemDataRole.UserRole))

    def _import_card_dialog(self) -> None:
        fp, _ = QFileDialog.getOpenFileName(self, "读取 PNG 人物/方案卡", str(self.cards_dir), "PNG Card (*.png)")
        if fp:
            self._import_card_path(Path(fp))

    def _import_card_path(self, p: Path) -> None:
        try:
            card = extract_card_from_png(p.read_bytes())
            self._apply_loaded_card(card)
            QMessageBox.information(self, "读卡成功", f"已还原卡片参数: {card.get('name', p.name)}")
        except Exception as exc:
            QMessageBox.warning(self, "读卡失败", f"{p.name} 不是有效的 UE4-Anime-Port PNG 卡片:\n{exc}")

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        for url in event.mimeData().urls():
            p = Path(url.toLocalFile())
            if p.suffix.lower() == ".png":
                self._import_card_path(p)
                break
            if p.suffix.lower() == ".gltf":
                mdl = load_gltf_model(p, fallback_skin_png=self._current_skin_png)
                self._current_body_model = mdl
                self.viewport.set_scene_models(mdl, None, face_model=None, add_head_bridge=False)
                break

    # ------------------------------------------------------------------
    # Build & Deploy Independent Category .pak Files
    # ------------------------------------------------------------------
    def _build_and_deploy_paks(self) -> None:
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            tools_cfg = self.cfg.get("tools", {})
            game_cfg = self.cfg.get("game", {})
            res = build_maker_param_pak(
                params=self.state,
                base_templates_dir=self.repo_root / "local_assets" / "base_templates",
                work_dir=self.work_dir,
                uassetgui_exe=Path(tools_cfg.get("uassetgui_cli_exe", "")),
                repak_exe=Path(tools_cfg.get("repak_exe", "")),
                template_sig=Path(game_cfg.get("template_sig_path", "")),
                mods_dir=self.mods_dir,
                deploy=True,
            )
            lines = [f"• [{p['category']}] {p['pak_name']} ({p['pak_size_bytes'] / 1024:.1f} KB)" for p in res["packages"]]
            self._refresh_all_data()
            QMessageBox.information(
                self,
                "生成并部署成功",
                f"已成功编译并部署 {res['package_count']} 个独立分类 Mod 包到 ~mods:\n\n" + "\n".join(lines),
            )
        except Exception as exc:
            QMessageBox.critical(self, "生成失败", str(exc))
        finally:
            QApplication.restoreOverrideCursor()
