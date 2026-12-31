"""Unit tests for UE4-Anime-Port Phase 1 CLI, Blender preflight, and MCP server."""

from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from tools.blender_ue4_helpers.starlit_auto_pipeline import parse_blender_cli_args
from tools.blender_ue4_helpers.starlit_preflight import (
    MeshContractInput,
    evaluate_starlit_contract,
)
from tools.blender_ue4_helpers.starlit_visual_gate import stitch_four_grid_png
from tools.desktop_app.gltf_loader import resolve_primitive_textures
from tools.ue4_mod_cli.asset_db import (
    costume_ue4_folder,
    create_costume_mod_scaffold,
    enrich_catalog_with_mods,
)
from tools.ue4_mod_cli.card_codec import (
    embed_card_in_png,
    extract_card_from_png,
)
from tools.ue4_mod_cli.headless_cooker import (
    ensure_starlit_host_project,
    harvest_cooked_to_staging,
)
from tools.ue4_mod_cli.mod_catalog import (
    organize_mods_by_category,
    scan_mods_dir,
    toggle_mod,
)
from tools.ue4_mod_cli.pak_inspector import inspect_path
from tools.ue4_mod_cli.staging import deploy_mod, validate_staging_dir
from tools.ue4_mod_cli.uasset_patcher import apply_patch_ops

REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_mcp_module():
    mod_path = REPO_ROOT / "mcp" / "ue4-starlit-mcp" / "ue4_starlit_mcp.py"
    spec = importlib.util.spec_from_file_location("ue4_starlit_mcp", mod_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestPakInspector(unittest.TestCase):
    def test_inspect_zip_with_camera_pak_and_sig(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            zp = Path(td) / "camera_test.zip"
            fake_pak = b"\x00\x01Config/S4U/S4UCameraConfig.uasset\x00Config/S4U/S4UPhotoModeConfig.uexp\x00"
            with zipfile.ZipFile(zp, "w") as zf:
                zf.writestr("mod/camera_test.pak", fake_pak)
                zf.writestr("mod/camera_test.sig", b"SIG")

            reports = inspect_path(zp)
            self.assertEqual(len(reports), 1)
            r = reports[0]
            self.assertTrue(r.has_sig)
            self.assertIn("camera", r.categories)
            self.assertIn("Config/S4U/S4UCameraConfig.uasset", r.assets)


class TestStagingValidation(unittest.TestCase):
    def test_rejects_base_and_material_folders(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            base_mesh = root / "StarlitSeason" / "Content" / "Model" / "Character" / "Body" / "Base" / "S_chr_body_base.uasset"
            mat_file = root / "StarlitSeason" / "Content" / "Model" / "Character" / "Body" / "Cos" / "chr_body_cos019" / "Material" / "MI_test.uasset"
            base_mesh.parent.mkdir(parents=True)
            mat_file.parent.mkdir(parents=True)
            base_mesh.write_bytes(b"a")
            base_mesh.with_suffix(".uexp").write_bytes(b"b")
            mat_file.write_bytes(b"c")
            mat_file.with_suffix(".uexp").write_bytes(b"d")

            res = validate_staging_dir(root)
            self.assertFalse(res.ok)
            self.assertTrue(any("Base skeleton" in e for e in res.errors))
            self.assertTrue(any("Costume Material" in e for e in res.errors))

    def test_passes_clean_camera_staging(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            cam = root / "StarlitSeason" / "Content" / "Config" / "S4U" / "S4UCameraConfig.uasset"
            cam.parent.mkdir(parents=True)
            cam.write_bytes(b"a")
            cam.with_suffix(".uexp").write_bytes(b"b")

            res = validate_staging_dir(root)
            self.assertTrue(res.ok, res.errors)
            self.assertEqual(res.asset_count, 2)


class TestUAssetJsonPatcher(unittest.TestCase):
    def test_set_and_scale_properties(self) -> None:
        doc = {
            "Exports": [
                {
                    "Data": [
                        {"Name": "MinPitchAngle", "Value": -15.0},
                        {"Name": "MaxZoomDistance", "Value": 300.0},
                    ]
                }
            ]
        }
        ops = [
            {"op": "set_property", "name": "MinPitchAngle", "value": -65.0},
            {"op": "scale_property", "name": "MaxZoomDistance", "factor": 1.5},
        ]
        patched, log = apply_patch_ops(doc, ops)
        self.assertEqual(patched["Exports"][0]["Data"][0]["Value"], -65.0)
        self.assertEqual(patched["Exports"][0]["Data"][1]["Value"], 450.0)
        self.assertEqual(len(log), 2)


class TestBlenderPreflight(unittest.TestCase):
    def test_preflight_pass_and_fail(self) -> None:
        good_mesh = MeshContractInput(
            name="CostumeMesh",
            uv_layers=["DiffuseUV"],
            shape_keys=["Basis", "glamor"],
            color_attributes=["Col"],
            material_slots=["MI_cos019_A", "MI_cos019_A_outline"],
            parent_armature="Armature",
        )
        ok_res = evaluate_starlit_contract(["Armature"], [good_mesh])
        self.assertTrue(ok_res.ok, ok_res.errors)

        bad_mesh = MeshContractInput(
            name="BrokenMesh",
            uv_layers=["UVMap"],
            shape_keys=["Basis"],
            color_attributes=[],
            material_slots=["MI_cos019_A"],
            parent_armature="Rig_001",
        )
        bad_res = evaluate_starlit_contract(["Rig_001"], [bad_mesh])
        self.assertFalse(bad_res.ok)
        self.assertGreaterEqual(len(bad_res.errors), 3)


class TestMCPProtocol(unittest.TestCase):
    def test_initialize_list_and_status(self) -> None:
        mod = _load_mcp_module()
        srv = mod.UE4StarlitMCPServer(queue_dir=None)

        init_resp = srv.handle_request({"jsonrpc": "2.0", "id": 1, "method": "initialize"})
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "ue4-starlit-mcp")

        list_resp = srv.handle_request({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        tool_names = [t["name"] for t in list_resp["result"]["tools"]]
        self.assertIn("ue4_inspect_pak", tool_names)
        self.assertIn("ue4_camera_set", tool_names)

        status_resp = srv.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "ue4_runtime_status", "arguments": {}},
            }
        )
        payload = json.loads(status_resp["result"]["content"][0]["text"])
        self.assertFalse(payload["connected"])

    def test_file_queue_heartbeat_and_list_idols(self) -> None:
        mod = _load_mcp_module()
        with tempfile.TemporaryDirectory() as td:
            qdir = Path(td)
            (qdir / "heartbeat.json").write_text(
                json.dumps({"mod": "UE4AnimePortBridge", "version": "0.1.0"}),
                encoding="utf-8",
            )
            srv = mod.UE4StarlitMCPServer(queue_dir=qdir, timeout_sec=0.3)
            st = srv.handle_tool_call("ue4_runtime_status", {})
            self.assertTrue(st["connected"])
            self.assertEqual(st["heartbeat"]["mod"], "UE4AnimePortBridge")

            res = srv.handle_tool_call("ue4_list_idols", {})
            self.assertEqual(res["status"], "timeout")
            req_files = list((qdir / "requests").glob("*.json"))
            self.assertEqual(len(req_files), 1)
            envelope = json.loads(req_files[0].read_text(encoding="utf-8"))
            self.assertEqual(envelope["action"], "ue4_list_idols")
            self.assertEqual(len(envelope["payload_sha256"]), 64)


class TestDeployMod(unittest.TestCase):
    def test_deploy_zip_into_mods_dir(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            td_p = Path(td)
            zp = td_p / "cam.zip"
            with zipfile.ZipFile(zp, "w") as zf:
                zf.writestr("sub/LowAngle.pak", b"PAKDATA")
                zf.writestr("sub/LowAngle.sig", b"SIGDATA")
            mods_dir = td_p / "~mods"
            deployed = deploy_mod(zp, mods_dir)
            self.assertEqual(len(deployed), 2)
            self.assertTrue((mods_dir / "LowAngle.pak").exists())
            self.assertTrue((mods_dir / "LowAngle.sig").exists())


class TestModCatalogAndOrganizer(unittest.TestCase):
    def test_scan_conflicts_toggle_and_organize(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            mods = Path(td)
            (mods / "a_cam.pak").write_bytes(b"\x00Config/S4U/S4UPhotoModeConfig.uasset\x00")
            (mods / "a_cam.sig").write_bytes(b"SIG")
            (mods / "z_cam.pak").write_bytes(b"\x00S4UPhotoModeConfig.uexp\x00")
            (mods / "z_cam.sig").write_bytes(b"SIG")
            (mods / "body_edit.pak").write_bytes(b"\x00MD/Animation/MD_BodyType.uasset\x00")
            (mods / "body_edit.sig").write_bytes(b"SIG")

            cat = scan_mods_dir(mods)
            self.assertEqual(cat["total_mods"], 3)
            self.assertEqual(cat["conflict_count"], 1)
            self.assertEqual(cat["conflicts"][0]["asset_key"], "S4UPhotoModeConfig")
            self.assertEqual(cat["conflicts"][0]["winner"], "z_cam.pak")

            # Disable a_cam.pak -> conflict disappears
            t = toggle_mod(mods, "a_cam.pak", False)
            self.assertEqual(t["status"], "ok")
            cat2 = scan_mods_dir(mods)
            self.assertEqual(cat2["conflict_count"], 0)

            # Organize dry-run & apply
            plan = organize_mods_by_category(mods, apply=False)
            self.assertEqual(plan["move_count"], 3)
            done = organize_mods_by_category(mods, apply=True)
            self.assertTrue(done["applied"])
            self.assertTrue((mods / "01_Camera" / "z_cam.pak").exists())
            self.assertTrue((mods / "01_Camera" / "z_cam.sig").exists())
            self.assertTrue((mods / "02_Body_Skin" / "body_edit.pak").exists())


class TestAssetDatabaseAndScaffold(unittest.TestCase):
    def test_catalog_enrichment_and_scaffold(self) -> None:
        self.assertEqual(costume_ue4_folder("cos019A"), "chr_body_cos019")
        self.assertEqual(costume_ue4_folder("priv_001_chr0101_a_01"), "chr_body_priv001_chr0101")

        enriched = enrich_catalog_with_mods({"mods": [{"rel_path": "cos019_test.pak", "asset_keys": ["SK_chr_body_cos019_a_01"]}]})
        self.assertEqual(enriched["counts"]["idols"], 35)
        self.assertEqual(enriched["counts"]["costumes"], 108)
        self.assertEqual(enriched["counts"]["songs"], 29)
        cos019 = next(c for c in enriched["costumes"] if c["id"].lower().startswith("cos019"))
        self.assertIn("cos019_test.pak", cos019["matched_mods"])

        with tempfile.TemporaryDirectory() as td:
            res = create_costume_mod_scaffold(Path(td), "MyNewDress", "cos019A")
            self.assertTrue(Path(res["mesh_dir"]).exists())
            self.assertTrue(Path(res["texture_dir"]).exists())
            self.assertTrue((Path(res["staging_root"]) / "scaffold_manifest.json").exists())


class TestPngCardCodec(unittest.TestCase):
    def test_embed_and_extract_roundtrip(self) -> None:
        # Minimal valid 1x1 transparent PNG
        import base64

        minimal_png = base64.b64decode(
            "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg=="
        )
        card = {"name": "HarukaCard", "idol_id": "chr0101", "body": {"glamor_scale": 1.35}}
        encoded = embed_card_in_png(minimal_png, card)
        decoded = extract_card_from_png(encoded)
        self.assertEqual(decoded["name"], "HarukaCard")
        self.assertEqual(decoded["body"]["glamor_scale"], 1.35)

        # Re-embedding updates without duplicating chunks
        card2 = {"name": "MikiCard", "idol_id": "chr0102", "body": {"glamor_scale": 1.6}}
        encoded2 = embed_card_in_png(encoded, card2)
        decoded2 = extract_card_from_png(encoded2)
        self.assertEqual(decoded2["name"], "MikiCard")
        self.assertEqual(decoded2["body"]["glamor_scale"], 1.6)


class TestGltfTextureResolver(unittest.TestCase):
    def test_outline_and_skin_mapping(self) -> None:
        mats = ["MI_cos021_a_skin", "MI_cos021_a_01_A", "MI_cos021_a_01_outline"]
        texs = [Path("T_chr_body_cos021_a_01.png"), Path("T_chr_body_cos021_a_01_nml.png")]
        mapped = resolve_primitive_textures(
            3, [5890, 2122, 8012], mats, texs, prim_x_spans=[1.34, 0.52, 1.34], prim_y_maxs=[1.368, 1.30, 1.368]
        )
        self.assertTrue(mapped[0][3])  # is_skin
        self.assertEqual(mapped[1][1], Path("T_chr_body_cos021_a_01.png"))
        self.assertTrue(mapped[2][2])  # is_outline

    def test_dummy_material_slot_recovery_and_gpa_filtering(self) -> None:
        from tools.desktop_app.gltf_loader import _resolve_dummy_material_slots
        from tools.ue4_mod_cli.mod_catalog import extract_previewable_sk_meshes

        # 1. GPA skirt physics uassets must never be listed as previewable 3D SK_ meshes
        sk_body, sk_hair = extract_previewable_sk_meshes(
            [
                "StarlitSeason/Content/Model/Character/Body/Cos/chr_body_cos001/Mesh/GPA_chr_body_cos001_a_01.uasset",
                "StarlitSeason/Content/Model/Character/Chr/chr0101/Texture/T_chr_chr0101_skin.uasset",
            ],
            authoritative=True,
        )
        self.assertEqual(sk_body, [])
        self.assertEqual(sk_hair, [])

        # 2. Exact recovery of UModel dummy_material_K via dump_mats + LODMaterialMap (8_Translucent_Shirt pattern)
        dump_mats = [
            "MI_chr_body_cos021_a_skin",
            "MI_chr_body_cos021_a_nail",
            "MI_chr_body_cos021_a_01_A",
            "MI_chr_body_cos021_a_01_B",
            "MI_chr_body_cos021_a_01_C",
            "MI_chr_body_cos021_skin_outline",
            "MI_chr_body_cos021_a_01_outline",
        ]
        lod_map = [-1, -1, -1, -1, -1, 1, 0, 0, 5]
        raw_mats = [
            "MI_chr_body_cos021_a_skin",
            "MI_chr_body_cos021_a_01_A",
            "dummy_material_2",
            "dummy_material_3",
            "dummy_material_4",
            "dummy_material_5",
            "MI_chr_body_cos021_a_skin",
            "MI_chr_body_cos021_a_skin",
            "dummy_material_8",
        ]
        recovered = _resolve_dummy_material_slots(raw_mats, dump_mats, lod_map, [])
        self.assertEqual(recovered[2], "MI_chr_body_cos021_a_01_B")
        self.assertEqual(recovered[3], "MI_chr_body_cos021_a_01_C")
        self.assertEqual(recovered[4], "MI_chr_body_cos021_a_01_outline")
        self.assertEqual(recovered[5], "MI_chr_body_cos021_a_nail")
        self.assertEqual(recovered[8], "MI_chr_body_cos021_skin_outline")

    def test_mod_rename_delete_and_import(self) -> None:
        from tools.ue4_mod_cli.mod_catalog import delete_mod, import_mod_pak, rename_mod

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            mods_dir = root / "~mods"
            trash_dir = root / "trash"
            ext_pak = root / "NewDress.pak"
            ext_pak.write_bytes(b"FAKEPAK_SK_chr_body_cos019_a_01")
            tpl_sig = root / "template.sig"
            tpl_sig.write_bytes(b"FAKESIG")

            imp = import_mod_pak(ext_pak, mods_dir, category="04_Costumes", template_sig=tpl_sig)
            self.assertEqual(imp["imported"], ["04_Costumes/NewDress.pak"])
            self.assertTrue((mods_dir / "04_Costumes" / "NewDress.sig").exists())

            ren = rename_mod(mods_dir, "04_Costumes/NewDress.pak", "MyFavoriteDress")
            self.assertEqual(ren["new_rel_path"], "04_Costumes/MyFavoriteDress.pak")
            self.assertTrue((mods_dir / "04_Costumes" / "MyFavoriteDress.sig").exists())

            rem = delete_mod(mods_dir, "04_Costumes/MyFavoriteDress.pak", trash_dir=trash_dir)
            self.assertEqual(rem["removed_count"], 2)
            self.assertFalse((mods_dir / "04_Costumes" / "MyFavoriteDress.pak").exists())
            self.assertTrue((trash_dir / "MyFavoriteDress.pak").exists())

    def test_graphics_tuner_ini_roundtrip(self) -> None:
        from tools.ue4_mod_cli.graphics_tuner import update_engine_ini_preset, update_game_user_settings_ini

        with tempfile.TemporaryDirectory() as td:
            cfg_dir = Path(td)
            gus = update_game_user_settings_ini(cfg_dir, width=2560, height=1600, fullscreen_mode=1)
            gus_txt = gus.read_text(encoding="utf-8")
            self.assertIn("ResolutionSizeX=2560", gus_txt)
            self.assertIn("ResolutionSizeY=1600", gus_txt)

            eng = update_engine_ini_preset(cfg_dir, "rtx_4k_ultra")
            eng_txt = eng.read_text(encoding="utf-8")
            self.assertIn("r.ScreenPercentage=150", eng_txt)
            self.assertIn("r.Shadow.MaxResolution=4096", eng_txt)

            eng_reset = update_engine_ini_preset(cfg_dir, "vanilla_default")
            self.assertNotIn("r.ScreenPercentage=150", eng_reset.read_text(encoding="utf-8"))


class TestHeadlessCookerAndVisualGate(unittest.TestCase):
    def test_host_uproject_and_harvest_stripping(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            uproj = ensure_starlit_host_project(root / "CookHost")
            self.assertEqual(uproj.name, "StarlitSeason.uproject")
            data = json.loads(uproj.read_text(encoding="utf-8"))
            plugin_names = [p["Name"] for p in data["Plugins"] if p["Enabled"]]
            self.assertIn("PythonScriptPlugin", plugin_names)

            cooked = root / "CookedContent"
            for rel in [
                "Model/Character/Body/Base/chr_body_base/Mesh/S_chr_body_base.uasset",
                "Model/Character/Body/Cos/chr_body_cos019/Material/MI_cos019_A.uasset",
                "Model/Character/Body/Cos/chr_body_cos019/Mesh/SK_chr_body_cos019_a_01.uasset",
                "Model/Character/Body/Cos/chr_body_cos019/Mesh/SK_chr_body_cos019_a_01.uexp",
                "Model/Character/Body/Cos/chr_body_cos019/Texture/T_chr_body_cos019_a_01.uasset",
                "Model/Character/Body/Cos/chr_body_cos019/Texture/T_chr_body_cos019_a_01.uexp",
            ]:
                p = cooked / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(b"COOKED")

            stage = root / "stage"
            harvested = harvest_cooked_to_staging(
                cooked_content_dir=cooked,
                staging_dir=stage,
                include_subpaths=["Model/Character/Body"],
                allow_material=False,
            )
            self.assertEqual(len(harvested), 4)
            self.assertFalse(any("Base/" in h for h in harvested))
            self.assertFalse(any("Material/" in h for h in harvested))

    def test_four_grid_stitch_and_cli_args(self) -> None:
        from PIL import Image

        parsed = parse_blender_cli_args(["blender", "--background", "--", "--job", "my_job.json"])
        self.assertEqual(parsed["job"], "my_job.json")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tiles = []
            for i in range(4):
                tp = root / f"t{i}.png"
                Image.new("RGBA", (64, 64), (40 * i, 120, 200, 255)).save(tp)
                tiles.append((f"View {i}", tp))
            out = stitch_four_grid_png(tiles, root / "board.png", cell_size=120)
            self.assertTrue(out.exists())
            with Image.open(out) as im:
                self.assertEqual(im.size, (240, 240))

    def test_mcp_exposes_13_full_pipeline_tools(self) -> None:
        mod = _load_mcp_module()
        srv = mod.UE4StarlitMCPServer(queue_dir=None)
        resp = srv.handle_request({"jsonrpc": "2.0", "id": 10, "method": "tools/list"})
        names = {t["name"] for t in resp["result"]["tools"]}
        self.assertEqual(len(names), 13)
        for expected in ("ue4_blender_auto_prep", "ue4_blender_visual_gate", "ue4_headless_cook", "ue4_mods_audit"):
            self.assertIn(expected, names)

    def test_costume_workspace_crud_and_exclusive_slot(self) -> None:
        from tools.ue4_mod_cli.costume_workspace import (
            delete_workspace_entries,
            load_workspace_manifest,
            rename_workspace_entry,
            save_workspace_manifest,
            set_workspace_entry_enabled,
        )

        with tempfile.TemporaryDirectory() as td:
            ws = Path(td) / "ws"
            trash = Path(td) / "trash"
            (ws / "entries" / "a_cos004").mkdir(parents=True)
            (ws / "entries" / "b_cos004").mkdir(parents=True)
            save_workspace_manifest(
                ws,
                {
                    "version": 1,
                    "dirty": False,
                    "entries": [
                        {"entry_id": "a_cos004", "display_name": "Mod A", "target_slot": "chr_body_cos004", "enabled": True},
                        {"entry_id": "b_cos004", "display_name": "Mod B", "target_slot": "chr_body_cos004", "enabled": False},
                    ],
                },
            )
            rename_workspace_entry(ws, "a_cos004", "Swimsuit A")
            _, disabled = set_workspace_entry_enabled(ws, "b_cos004", True, exclusive_slot=True)
            self.assertEqual(disabled, ["Swimsuit A"])
            removed = delete_workspace_entries(ws, ["a_cos004"], trash)
            self.assertEqual(removed, 1)
            self.assertTrue((trash / "a_cos004").exists())
            m = load_workspace_manifest(ws)
            self.assertEqual(len(m["entries"]), 1)
            self.assertEqual(m["entries"][0]["entry_id"], "b_cos004")

    def test_part_library_split_classify_and_stocking_baker(self) -> None:
        from PIL import Image
        from tools.blender_ue4_helpers.starlit_part_assembler import parse_assembly_args
        from tools.ue4_mod_cli.part_library import (
            bake_stocking_overlay_png,
            classify_primitive_layer,
            extract_submesh_gltf_part,
        )

        self.assertEqual(classify_primitive_layer("MI_body_skin", 0.0, 1.4, True), "base_body")
        self.assertEqual(classify_primitive_layer("MI_skirt_a", 0.5, 0.9, False), "bottoms")
        self.assertEqual(classify_primitive_layer("MI_jacket_outer", 0.9, 1.4, False), "outerwear")
        self.assertEqual(parse_assembly_args(["blender", "--", "--job", "a.json"])["job"], "a.json")

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            gltf = root / "sample.gltf"
            (root / "sample.bin").write_bytes(b"\x00" * 32)
            gltf.write_text(
                json.dumps(
                    {
                        "asset": {"version": "2.0"},
                        "buffers": [{"uri": "sample.bin", "byteLength": 32}],
                        "materials": [{"name": "MI_top"}, {"name": "MI_skirt"}],
                        "meshes": [{"primitives": [{"material": 0}, {"material": 1}]}],
                    }
                ),
                encoding="utf-8",
            )
            entry = extract_submesh_gltf_part(gltf, ["MI_top"], "tops", "Test Top", root / "lib")
            self.assertEqual(entry["prim_count"], 1)
            self.assertTrue(Path(entry["gltf_path"]).exists())

            skin_in = root / "skin.png"
            skin_out = root / "skin_stk.png"
            Image.new("RGBA", (64, 64), (245, 220, 205, 255)).save(skin_in)
            bake_stocking_overlay_png(skin_in, skin_out, mode=1, color_rgb=(0.05, 0.05, 0.07), opacity=0.75, height_ratio=0.8)
            self.assertTrue(skin_out.exists())

    def test_vroid_hsv_hair_eye_and_eyebrow_baker(self) -> None:
        from PIL import Image
        from tools.ue4_mod_cli.vroid_layer_baker import recolor_face_eyebrow_png, recolor_hsv_png

        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            src_h = root / "hair.png"
            out_h = root / "hair_pink.png"
            Image.new("RGBA", (32, 32), (110, 55, 45, 255)).save(src_h)
            recolor_hsv_png(src_h, out_h, target_hue_deg=338.0, sat_scale=0.72, val_scale=1.85, preserve_white_highlights=False)
            with Image.open(out_h) as im:
                px = im.getpixel((16, 16))
                self.assertGreater(px[0], 150)  # Actually lifted from dark brown to bright sakura pink!

            src_f = root / "face.png"
            out_f = root / "face_brow.png"
            Image.new("RGBA", (64, 64), (245, 220, 205, 255)).save(src_f)
            recolor_face_eyebrow_png(src_f, out_f, target_hue_deg=205.0, sat_scale=0.85, val_scale=1.2)
            self.assertTrue(out_f.exists())

    def test_koikatsu_obj_to_gltf_and_head_alignment(self) -> None:
        from tools.ue4_mod_cli.koikatsu_asset_bridge import (
            _normalize_kk_hair_mesh,
            _parse_obj_text,
            write_simple_gltf,
        )

        obj = "v 0.1 1.60 0.05\nv -0.1 1.60 0.05\nv 0.0 1.72 0.05\nvt 0.0 0.0\nvt 1.0 0.0\nvt 0.5 1.0\nvn 0.0 0.0 1.0\nf 1/1/1 2/2/1 3/3/1\n"
        parsed = _parse_obj_text(obj)
        self.assertIsNotNone(parsed)
        pos, nrm, uv, idx = parsed
        aligned = _normalize_kk_hair_mesh(pos)
        self.assertLess(float(aligned[:, 1].max()), 0.30)  # Normalized from ~1.72m into head-local space!
        with tempfile.TemporaryDirectory() as td:
            out_g = write_simple_gltf(Path(td) / "kk_hair.gltf", aligned, nrm, uv, idx)
            self.assertTrue(out_g.exists())
            self.assertTrue(out_g.with_suffix(".bin").exists())


if __name__ == "__main__":
    unittest.main()
