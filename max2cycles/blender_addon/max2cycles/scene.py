# -*- coding: utf-8 -*-
"""Paketin tamamını içe aktarır: geometri, materyaller, ışıklar, kameralar, ortam, render."""

import os
import re
import time

import bpy

from . import cameras, lights, world
from .context import Ctx, Settings
from .package import Package, Props
from .report import Report

SUFFIX = re.compile(r"\.\d{3}$")


def _base(name):
    return SUFFIX.sub("", name)


# =====================================================================  geometri

def import_geometry(pkg, report, settings):
    path = pkg.geometry_file
    if not path or not os.path.isfile(path):
        report.warn("Geometri dosyası yok: %s" % path)
        return []
    before = set(bpy.data.objects)
    ext = os.path.splitext(path)[1].lower()
    ok = False
    if ext == ".fbx":
        if settings.fbx_importer in ("AUTO", "PYTHON") and hasattr(bpy.ops.import_scene, "fbx"):
            try:
                bpy.ops.import_scene.fbx(filepath=path, use_custom_normals=True,
                                         use_image_search=False, use_custom_props=True,
                                         ignore_leaf_bones=False, automatic_bone_orientation=False)
                ok = True
            except Exception as e:
                report.warn("Python FBX içe aktarıcı başarısız (%s), C++ deneniyor" % e)
        if not ok and hasattr(bpy.ops.wm, "fbx_import"):
            bpy.ops.wm.fbx_import(filepath=path)
            ok = True
    elif ext in (".usd", ".usda", ".usdc", ".usdz"):
        bpy.ops.wm.usd_import(filepath=path)
        ok = True
    elif ext == ".abc":
        bpy.ops.wm.alembic_import(filepath=path)
        ok = True
    if not ok:
        report.warn("Geometri içe aktarılamadı: %s" % path)
    new = [o for o in bpy.data.objects if o not in before]
    report.info("Geometri: %d nesne (%s)" % (len(new), os.path.basename(path)))
    return new


# =====================================================================  mesh analizi

def _uv_names(mesh):
    """Max kanal numarası -> UV katman adı."""
    out = {}
    for i, uv in enumerate(mesh.uv_layers):
        m = re.search(r"(\d+)$", uv.name)
        ch = int(m.group(1)) if m and ("chan" in uv.name.lower() or uv.name.lower().startswith("map")
                                        or uv.name.lower().startswith("uv")) else i + 1
        out.setdefault(ch, uv.name)
        out.setdefault(i + 1, uv.name)
    return out


def _closed_for_slot(mesh, slot_index):
    """Bu slotu kullanan yüzler kapalı (manifold) bir hacim oluşturuyor mu?"""
    try:
        import numpy as np
        np_ = len(mesh.polygons)
        if np_ == 0:
            return False
        mi = np.empty(np_, dtype=np.int32)
        mesh.polygons.foreach_get("material_index", mi)
        ls = np.empty(np_, dtype=np.int32)
        lt = np.empty(np_, dtype=np.int32)
        mesh.polygons.foreach_get("loop_start", ls)
        mesh.polygons.foreach_get("loop_total", lt)
        le = np.empty(len(mesh.loops), dtype=np.int32)
        mesh.loops.foreach_get("edge_index", le)
        sel = np.nonzero(mi == slot_index)[0]
        if len(sel) == 0:
            return None
        if len(sel) == np_:
            edges = le
        else:
            idx = np.concatenate([np.arange(ls[i], ls[i] + lt[i]) for i in sel])
            edges = le[idx]
        cnt = np.bincount(edges)
        used = cnt[cnt > 0]
        return bool(np.all(used == 2))
    except Exception:
        return None


# =====================================================================  materyaller

class MaterialConverter(object):

    def __init__(self, pkg, report, settings):
        self.pkg = pkg
        self.report = report
        self.s = settings
        self.images = {}
        self.done = {}          # nid -> (bpy material, flags)

    def build(self, nid, uv_names, closed):
        if nid in self.done:
            return self.done[nid]
        rec = self.pkg.node(nid)
        name = rec.get("name") or nid
        self.report.context(name)
        mat = bpy.data.materials.new(name)
        try:
            mat.use_nodes = True
        except Exception:
            pass
        nt = mat.node_tree
        for n in list(nt.nodes):
            nt.nodes.remove(n)
        ctx = Ctx(self.pkg, nt, self.report, self.s, self.images, name, uv_names, closed)
        out = ctx.nb.node("ShaderNodeOutputMaterial")
        out.target = "ALL"
        res = ctx.material(nid)
        flags = set()
        if res is not None:
            ctx.nb.link(res.surface, out.inputs["Surface"])
            if res.volume is not None:
                ctx.nb.link(res.volume, out.inputs["Volume"])
            if res.displacement is not None:
                ctx.nb.link(res.displacement, out.inputs["Displacement"])
                try:
                    mat.displacement_method = "BOTH"
                except Exception:
                    pass
            flags = res.flags
        ctx.nb.layout(out)
        mat["max2cycles_class"] = rec.get("class", "")
        mat["max2cycles_id"] = nid
        self._viewport_color(mat)
        self.done[nid] = (mat, flags)
        self.report.count("çevrilen materyal")
        self.report.context("")
        return self.done[nid]

    @staticmethod
    def _viewport_color(mat):
        for n in mat.node_tree.nodes:
            if n.bl_idname == "ShaderNodeBsdfPrincipled":
                s = n.inputs["Base Color"]
                if not s.is_linked:
                    mat.diffuse_color = tuple(s.default_value)
                mat.roughness = n.inputs["Roughness"].default_value
                mat.metallic = n.inputs["Metallic"].default_value
                break


def assign_materials(pkg, report, settings, objs):
    conv = MaterialConverter(pkg, report, settings)
    obj_recs = {o["name"].lower(): o for o in pkg.data.get("objects", [])}
    # 1) slot -> materyal id ve kullanıcı listesi
    users = {}      # nid -> [(obj, slot_index)]
    unmatched = set()
    for o in objs:
        if o.type not in ("MESH", "CURVE", "SURFACE", "META", "FONT"):
            continue
        slots = o.material_slots
        if len(slots) == 0:
            orec = obj_recs.get(_base(o.name).lower())
            mid = (orec or {}).get("material")
            if isinstance(mid, dict) and mid.get("t") == "ref":
                o.data.materials.append(None)
                users.setdefault(mid["id"], []).append((o, 0))
            continue
        for i, s in enumerate(slots):
            if s.material is None:
                continue
            nm = _base(s.material.name).lower()
            nid = pkg.mtl_by_name.get(nm)
            if nid is None:
                orec = obj_recs.get(_base(o.name).lower())
                mid = (orec or {}).get("material")
                if len(slots) == 1 and isinstance(mid, dict) and mid.get("t") == "ref":
                    nid = mid["id"]
            if nid is None:
                unmatched.add(s.material.name)
                continue
            users.setdefault(nid, []).append((o, i))
    for nm in sorted(unmatched):
        report.warn("FBX materyali pakette bulunamadı: %s" % nm)

    # 2) FBX'ten gelen yer tutucu materyallerin adını boşalt (yeni materyal temiz adı alsın)
    for nid, lst in users.items():
        for o, i in lst:
            m = o.material_slots[i].material
            if m is not None and not m.name.endswith("__fbx"):
                m.name = _base(m.name) + "__fbx"
    # 3) her materyali bir kez çevir, slotlara ata
    old_mats = set()
    flagged = {}
    for nid, lst in users.items():
        o0 = lst[0][0]
        uvn = _uv_names(o0.data) if o0.type == "MESH" else {}
        closed = None
        if settings.fog_mode == "AUTO":
            vals = [_closed_for_slot(o.data, i) for o, i in lst if o.type == "MESH"]
            vals = [v for v in vals if v is not None]
            closed = bool(vals) and all(vals)
        mat, flags = conv.build(nid, uvn, closed)
        for o, i in lst:
            slot = o.material_slots[i]
            if slot.material is not None and slot.material != mat:
                old_mats.add(slot.material)
            if slot.link == "OBJECT":
                slot.material = mat
            else:
                o.data.materials[i] = mat
            for f in flags:
                flagged.setdefault(f, set()).add(o)
    for m in old_mats:
        if m.users == 0:
            bpy.data.materials.remove(m)
    for f, os_ in flagged.items():
        for o in os_:
            if f == "shadow_catcher":
                o.is_shadow_catcher = True
            elif f == "holdout":
                o.is_holdout = True
        report.info("%s: %d nesne" % (f, len(os_)))
    return conv


# =====================================================================  nesne özellikleri

def apply_object_flags(pkg, report, settings, objs):
    recs = {o["name"].lower(): o for o in pkg.data.get("objects", [])}
    for o in objs:
        r = recs.get(_base(o.name).lower())
        if not r:
            continue
        fl = r.get("flags", {})
        o["max2cycles_class"] = r.get("class", "")
        if fl.get("renderable") is False:
            o.hide_render = True
        if fl.get("primaryvisibility") is False:
            o.visible_camera = False
        if fl.get("secondaryvisibility") is False:
            o.visible_diffuse = o.visible_glossy = o.visible_transmission = False
        if fl.get("castshadows") is False:
            o.visible_shadow = False
        v = fl.get("visibility")
        if isinstance(v, (int, float)) and v < 0.999:
            report.approximate("Nesne görünürlüğü (visibility < 1) -> yok sayıldı")
        for md in r.get("modifiers", []):
            if md.get("class") in ("VRayDisplacementMod", "CoronaDisplacementMod") and md.get("enabled", True):
                _displacement_modifier(pkg, report, settings, o, md)


def _displacement_modifier(pkg, report, settings, o, md):
    if not settings.use_displacement or o.type != "MESH":
        return
    p = Props(pkg, md.get("props"))
    mid = p.ref("texmap", "displacementmap")
    rec = pkg.node(mid) if mid else None
    if rec is None:
        return
    asset = Props(pkg, rec.get("props")).first_asset()
    if not asset or not asset.get("path"):
        report.approximate("Displacement map'i dosya değil -> atlandı")
        return
    path = pkg.abspath(asset["path"])
    if not os.path.isfile(path):
        return
    img = bpy.data.images.load(path, check_existing=True)
    try:
        img.colorspace_settings.name = "Non-Color"
    except TypeError:
        pass
    tex = bpy.data.textures.new(o.name + "_disp", "IMAGE")
    tex.image = img
    sub = o.modifiers.new("Max2Cycles Subdiv", "SUBSURF")
    sub.subdivision_type = "SIMPLE" if p.int("type", default=0) != 2 else "CATMULL_CLARK"
    sub.levels = 1
    sub.render_levels = settings.displacement_subdiv
    d = o.modifiers.new("Max2Cycles Displace", "DISPLACE")
    d.texture = tex
    d.texture_coords = "UV"
    if o.data.uv_layers:
        ch = p.int("map_channel", "mapchannel", default=1)
        d.uv_layer = o.data.uv_layers[min(len(o.data.uv_layers), max(1, ch)) - 1].name
    amount = p.num("amount", "levelmax", default=1.0) * pkg.units_to_m
    shift = p.num("shift", "levelmin", default=0.0) * pkg.units_to_m
    d.strength = amount
    d.mid_level = -shift / amount if amount else 0.0
    report.approximate("Displacement modifier -> Subdivision + Displace")


# =====================================================================  ana giriş

def import_package(path, **opts):
    t0 = time.time()
    settings = Settings(**opts)
    report = Report()
    pkg = Package(path, colors_srgb=settings.colors_srgb)
    src = pkg.data.get("source", {})
    report.info("Paket: %s (3ds Max %s, birim %.4f m)" % (pkg.path, src.get("max_version"),
                                                           pkg.units_to_m))
    for w in pkg.data.get("warnings", []):
        report.warn("[Max] " + w)
    scene = bpy.context.scene
    name = os.path.basename(pkg.base) or "Max2Cycles"
    coll = bpy.data.collections.new(name)
    scene.collection.children.link(coll)

    # Geometri FBX ile sahneye gelir; sonra koleksiyona taşınır
    objs = import_geometry(pkg, report, settings) if settings.import_geometry else []
    for o in objs:
        for c in list(o.users_collection):
            c.objects.unlink(o)
        coll.objects.link(o)
    mesh_by_name = {_base(o.name): o for o in objs if o.type == "MESH"}

    conv = assign_materials(pkg, report, settings, objs)
    apply_object_flags(pkg, report, settings, objs)

    # Sahnede kullanılmayan ama pakette olan materyaller (kütüphane)
    if settings.convert_unused:
        for nid, n in pkg.nodes.items():
            if n.get("kind") == "material" and nid not in conv.done and \
                    (n.get("class") or "").lower() not in ("multimaterial", "multisubmaterial"):
                mat, _ = conv.build(nid, {}, None)
                mat.use_fake_user = True

    lcoll = bpy.data.collections.new(name + "_Lights")
    coll.children.link(lcoll)
    lres = lights.convert_lights(pkg, report, settings, lcoll, mesh_by_name) if settings.import_lights \
        else lights.LightResult()
    cam_obj, cam_rec = cameras.convert_cameras(pkg, report, settings, coll, scene) \
        if settings.import_cameras else (None, None)
    if settings.import_world:
        wb = world.WorldBuilder(pkg, report, settings, conv.images, lres, scene)
        wb.build(lcoll)
    if settings.setup_render:
        ev = cameras.scene_exposure(pkg, cam_rec, report)
        world.setup_render(pkg, report, settings, scene, ev)

    missing = [a for a in pkg.data.get("assets", []) if not a.get("exists")]
    if missing:
        report.count("Max'te eksik asset", len(missing))
    report.info("Bitti: %.1f sn" % (time.time() - t0))
    rpath = report.write(pkg.base)
    scene["max2cycles_package"] = pkg.path
    scene["max2cycles_report"] = rpath or ""
    if settings.pack_images:
        for img in conv.images.values():
            if img is not None and not img.packed_file:
                try:
                    img.pack()
                except RuntimeError:
                    pass
    return report
