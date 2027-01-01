# -*- coding: utf-8 -*-
"""UE 4.24 Editor Python worker for headless FBX (Skeleton / SkeletalMesh) and Texture2D import.

Compatible with both Python 2.7 (UE 4.24 default PythonScriptPlugin) and Python 3.x.
Invoked by headless_cooker.py via:
  UE4Editor-Cmd.exe StarlitSeason.uproject -ExecutePythonScript=ue4_editor_import_worker.py ...
with environment variable UE4_IMPORT_JOB_JSON pointing to the job specification JSON.
"""

from __future__ import print_function

import codecs
import json
import os
import sys

import unreal


def _load_job():
    job_path = os.environ.get("UE4_IMPORT_JOB_JSON", "")
    for arg in sys.argv:
        if arg.startswith("--job="):
            job_path = arg.split("=", 1)[1]
    if not job_path or not os.path.exists(job_path):
        raise RuntimeError("UE4_IMPORT_JOB_JSON not set or file missing: %s" % job_path)
    with codecs.open(job_path, "r", encoding="utf-8") as f:
        return json.load(f)


def _make_base_task(filename, dest_path, dest_name, options=None):
    task = unreal.AssetImportTask()
    task.set_editor_property("filename", filename)
    task.set_editor_property("destination_path", dest_path)
    if dest_name:
        task.set_editor_property("destination_name", dest_name)
    task.set_editor_property("replace_existing", True)
    task.set_editor_property("automated", True)
    task.set_editor_property("save", True)
    if options is not None:
        task.set_editor_property("options", options)
    return task


def _import_skeleton_fbx(entry):
    fbx_path = entry["fbx"]
    dest_path = entry["dest_path"]
    dest_name = entry.get("dest_name", "")

    opts = unreal.FbxImportUI()
    opts.set_editor_property("import_mesh", True)
    opts.set_editor_property("import_as_skeletal", True)
    opts.set_editor_property("import_materials", False)
    opts.set_editor_property("import_textures", False)
    opts.set_editor_property("import_animations", False)
    opts.set_editor_property("create_physics_asset", False)
    opts.skeletal_mesh_import_data.set_editor_property("import_morph_targets", False)

    task = _make_base_task(fbx_path, dest_path, dest_name, opts)
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    paths = [str(p) for p in task.get_editor_property("imported_object_paths")]

    # If target skeleton_name requested (e.g. S_chr_body_base), locate generated Skeleton asset
    skel_name = entry.get("skeleton_name", "S_chr_body_base")
    assets_in_dir = unreal.EditorAssetLibrary.list_assets(dest_path, recursive=False)
    skel_path = ""
    for a in assets_in_dir:
        obj = unreal.EditorAssetLibrary.load_asset(a)
        if obj and obj.get_class().get_name() == "Skeleton":
            target_p = "%s/%s" % (dest_path.rstrip("/"), skel_name)
            if a.split(".")[0] != target_p:
                unreal.EditorAssetLibrary.rename_asset(a, target_p)
                skel_path = target_p
            else:
                skel_path = a.split(".")[0]
        elif obj and obj.get_class().get_name() in ("SkeletalMesh", "PhysicsAsset") and entry.get("keep_skeleton_only", True):
            unreal.EditorAssetLibrary.delete_asset(a)
    return {"imported": paths, "skeleton_asset": skel_path}


def _import_skeletal_mesh_fbx(entry):
    fbx_path = entry["fbx"]
    dest_path = entry["dest_path"]
    dest_name = entry.get("dest_name", "")
    skel_asset_path = entry.get("skeleton_asset", "")

    opts = unreal.FbxImportUI()
    opts.set_editor_property("import_mesh", True)
    opts.set_editor_property("import_as_skeletal", True)
    opts.set_editor_property("mesh_type_to_import", unreal.FBXImportType.FBXIT_SKELETAL_MESH)
    opts.set_editor_property("import_materials", bool(entry.get("import_materials", False)))
    opts.set_editor_property("import_textures", False)
    opts.set_editor_property("import_animations", False)
    opts.set_editor_property("create_physics_asset", False)

    if skel_asset_path and unreal.EditorAssetLibrary.does_asset_exist(skel_asset_path):
        skel_obj = unreal.EditorAssetLibrary.load_asset(skel_asset_path)
        opts.set_editor_property("skeleton", skel_obj)

    sm_data = opts.skeletal_mesh_import_data
    sm_data.set_editor_property("import_morph_targets", bool(entry.get("import_morphs", True)))
    sm_data.set_editor_property("import_mesh_lo_ds", False)
    sm_data.set_editor_property(
        "normal_import_method",
        unreal.FBXNormalImportMethod.FBXNIM_IMPORT_NORMALS_AND_TANGENTS,
    )

    task = _make_base_task(fbx_path, dest_path, dest_name, opts)
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    imported_paths = [str(p) for p in task.get_editor_property("imported_object_paths")]

    # Assign exact retail Material / MaterialInstanceConstant asset path
    # (e.g. /Game/Model/Character/Chr/chr0101/Material/MI_chr_chr0101_hair)
    mat_overrides = entry.get("material_overrides") or []
    if mat_overrides and imported_paths:
        sm_obj = unreal.EditorAssetLibrary.load_asset(imported_paths[0])
        if sm_obj and sm_obj.get_class().get_name() == "SkeletalMesh":
            mat_factory = unreal.MaterialFactoryNew()
            mic_factory = unreal.MaterialInstanceConstantFactoryNew()
            asset_tools = unreal.AssetToolsHelpers.get_asset_tools()
            new_mats = list(sm_obj.get_editor_property("materials"))
            for idx, mpath in enumerate(mat_overrides):
                pkg_dir = mpath.rsplit("/", 1)[0]
                mat_name = mpath.rsplit("/", 1)[1]
                want_mic = mat_name.startswith("MI_")
                want_cls = unreal.MaterialInstanceConstant if want_mic else unreal.Material
                want_cls_name = "MaterialInstanceConstant" if want_mic else "Material"
                if unreal.EditorAssetLibrary.does_asset_exist(mpath):
                    existing = unreal.EditorAssetLibrary.load_asset(mpath)
                    if existing and existing.get_class().get_name() != want_cls_name:
                        unreal.EditorAssetLibrary.delete_asset(mpath)
                if not unreal.EditorAssetLibrary.does_asset_exist(mpath):
                    asset_tools.create_asset(
                        mat_name,
                        pkg_dir,
                        want_cls,
                        mic_factory if want_mic else mat_factory,
                    )
                mat_obj = unreal.EditorAssetLibrary.load_asset(mpath)
                if mat_obj and idx < len(new_mats):
                    new_mats[idx].set_editor_property("material_interface", mat_obj)
            sm_obj.set_editor_property("materials", new_mats)
            unreal.EditorAssetLibrary.save_loaded_asset(sm_obj, only_if_is_dirty=False)
    return imported_paths


def _import_texture(entry):
    tex_file = entry["file"]
    dest_path = entry["dest_path"]
    dest_name = entry.get("dest_name", "")
    kind = entry.get("kind", "diffuse").lower()

    task = _make_base_task(tex_file, dest_path, dest_name, None)
    unreal.AssetToolsHelpers.get_asset_tools().import_asset_tasks([task])
    imported = [str(p) for p in task.get_editor_property("imported_object_paths")]

    for asset_path in imported:
        tex_obj = unreal.EditorAssetLibrary.load_asset(asset_path)
        if not tex_obj:
            continue
        low_name = asset_path.lower()
        if kind == "normal" or low_name.endswith("_nml"):
            tex_obj.set_editor_property("compression_settings", unreal.TextureCompressionSettings.TC_NORMALMAP)
            tex_obj.set_editor_property("srgb", False)
            tex_obj.set_editor_property("flip_green_channel", bool(entry.get("flip_green", False)))
        elif kind in ("sdw", "ref") or low_name.endswith("_sdw") or low_name.endswith("_ref"):
            if "srgb" in entry:
                tex_obj.set_editor_property("srgb", bool(entry["srgb"]))
        elif "srgb" in entry:
            tex_obj.set_editor_property("srgb", bool(entry["srgb"]))
        unreal.EditorAssetLibrary.save_loaded_asset(tex_obj, only_if_is_dirty=False)

    return imported


def main():
    job = _load_job()
    report = {"status": "ok", "skeletons": [], "meshes": [], "textures": []}

    for sk in job.get("skeletons", []):
        unreal.log("[UE4AnimePort] Importing skeleton FBX: %s" % sk["fbx"])
        report["skeletons"].append(_import_skeleton_fbx(sk))

    for m in job.get("meshes", []):
        unreal.log("[UE4AnimePort] Importing SkeletalMesh FBX: %s" % m["fbx"])
        report["meshes"].extend(_import_skeletal_mesh_fbx(m))

    for t in job.get("textures", []):
        unreal.log("[UE4AnimePort] Importing Texture2D: %s" % t["file"])
        report["textures"].extend(_import_texture(t))

    unreal.EditorAssetLibrary.save_directory("/Game/", only_if_is_dirty=False, recursive=True)

    result_path = job.get("result_json", "")
    if result_path:
        with codecs.open(result_path, "w", encoding="utf-8") as f:
            json.dump(report, f, indent=2)
    unreal.log("[UE4AnimePort] Import job completed successfully.")


if __name__ == "__main__":
    main()
