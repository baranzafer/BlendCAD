# -*- coding: utf-8 -*-
"""V-Ray / Corona / 3ds Max ışıklarının Blender karşılıkları."""

import math

import bpy
from mathutils import Matrix, Vector

from . import calibration as cal
from . import colors
from .package import Props


def max_matrix(rows):
    """Max Matrix3 satırları -> Blender Matrix (öteleme zaten metre)."""
    r1, r2, r3, t = rows
    return Matrix(((r1[0], r2[0], r3[0], t[0]),
                   (r1[1], r2[1], r3[1], t[1]),
                   (r1[2], r2[2], r3[2], t[2]),
                   (0.0, 0.0, 0.0, 1.0)))


def unscaled(rows):
    """(ölçeksiz matris, ölçek vektörü)."""
    m = max_matrix(rows)
    loc, rot, scl = m.decompose()
    return Matrix.Translation(loc) @ rot.to_matrix().to_4x4(), scl


class LightResult(object):
    def __init__(self):
        self.objects = []
        self.sun = None        # dict(direction, intensity, size, renderer) - world.py kullanır
        self.dome = None       # dict(map_id, color, multiplier, props) - world.py kullanır


def _new_light(name, ltype, collection, matrix):
    data = bpy.data.lights.new(name, ltype)
    obj = bpy.data.objects.new(name, data)
    collection.objects.link(obj)
    obj.matrix_world = matrix
    return obj, data


def _set_color(data, p, mode_keys, color_keys, temp_keys, kelvin_mode=1):
    mode = p.int(*mode_keys, default=0)
    if mode == kelvin_mode and p.has(*temp_keys):
        k = p.num(*temp_keys, default=6500.0)
        if hasattr(data, "use_temperature"):
            data.use_temperature = True
            data.temperature = k
            data.color = (1, 1, 1)
        else:
            data.color = colors.kelvin_to_rgb(k)
        return
    c = p.color(*color_keys, default=(1, 1, 1))
    tint, s = colors.normalize_color(c)
    data.color = tint
    return s


def _visibility(obj, camera=True, diffuse=True, glossy=True, transmission=True, shadow=True):
    for attr, v in (("visible_camera", camera), ("visible_diffuse", diffuse),
                    ("visible_glossy", glossy), ("visible_transmission", transmission)):
        if hasattr(obj, attr):
            setattr(obj, attr, v)
    if hasattr(obj.data, "use_shadow"):
        obj.data.use_shadow = shadow


def _ies(ctx_report, data, pkg, asset):
    if not asset or not asset.get("path"):
        return
    path = pkg.abspath(asset["path"])
    data.use_nodes = True
    nt = data.node_tree
    em = next((n for n in nt.nodes if n.bl_idname == "ShaderNodeEmission"), None)
    if em is None:
        return
    ies = nt.nodes.new("ShaderNodeTexIES")
    ies.mode = "EXTERNAL"
    ies.filepath = path
    ies.location = (em.location.x - 250, em.location.y)
    nt.links.new(ies.outputs[0], em.inputs["Strength"])
    ctx_report.approximate("IES -> Blender IES Texture (şiddet ölçeği yaklaşık)")


def convert_lights(pkg, report, settings, collection, mesh_objects_by_name):
    res = LightResult()
    u2m = pkg.units_to_m
    gmul = settings.light_multiplier
    for rec in pkg.data.get("lights", []):
        p = Props(pkg, rec.get("props"))
        cls = (rec.get("class") or "").lower()
        name = rec.get("name", "Light")
        report.context(name)
        if not p.bool("on", "enabled", default=True):
            report.info("Kapalı ışık atlandı: %s" % name)
            continue
        try:
            m, scl = unscaled(rec["transform"])
            if cls == "vraylight":
                _vraylight(pkg, report, p, rec, m, scl, collection, res, gmul, mesh_objects_by_name)
            elif cls == "coronalight":
                _coronalight(pkg, report, p, rec, m, scl, collection, res, gmul)
            elif cls in ("vraysun", "coronasun"):
                _sun(pkg, report, p, rec, cls, res)
            elif cls in ("vrayies",):
                _vrayies(pkg, report, p, rec, m, collection, res, gmul)
            elif cls in ("free_light", "target_light", "free_area", "target_area", "free_point",
                         "target_point", "free_linear", "target_linear", "free_disc", "target_disc",
                         "free_sphere", "target_sphere", "free_cylinder", "target_cylinder"):
                _photometric(pkg, report, p, rec, m, scl, collection, res, gmul)
            elif cls in ("omnilight", "targetspot", "freespot", "directionallight",
                         "targetdirectionallight"):
                _standard(pkg, report, p, rec, cls, m, collection, res, gmul)
            elif cls in ("skylight", "ies_sky", "ies_sun", "sunlight", "daylight"):
                report.approximate("%s -> ortam/güneş olarak çevrilmedi" % rec.get("class"))
            else:
                report.unsupported_class(rec.get("class"))
        except Exception as e:  # tek ışık tüm içe aktarmayı bozmasın
            import traceback
            traceback.print_exc()
            report.warn("Işık çevrilemedi: %s" % e)
    report.context("")
    return res


def _finish(obj, res, report):
    res.objects.append(obj)
    report.count("ışık")


def _vraylight(pkg, report, p, rec, m, scl, coll, res, gmul, meshes):
    u2m = pkg.units_to_m
    typ = p.int("type", default=0)
    mult = p.num("multiplier", default=30.0)
    units = p.int("normalizecolor", "units", default=0)
    if typ == 1:     # dome
        res.dome = {"map": p.ref("texmap") if p.bool("texmap_on", default=True) else None,
                    "color": p.color("color", default=(1, 1, 1)),
                    "multiplier": mult, "props": p, "matrix": m}
        return
    if typ == 3:     # mesh light
        report.approximate("VRayLight mesh -> ilgili nesneye emission materyali")
        src = p.raw("node", "mesh_source", "meshsource")
        target = None
        if isinstance(src, dict) and src.get("t") == "node":
            target = meshes.get(src["name"])
        if target is not None:
            mat = bpy.data.materials.new(rec["name"] + "_light")
            mat.use_nodes = True
            nt = mat.node_tree
            for n in list(nt.nodes):
                nt.nodes.remove(n)
            out = nt.nodes.new("ShaderNodeOutputMaterial")
            em = nt.nodes.new("ShaderNodeEmission")
            em.location = (-250, 0)
            em.inputs["Color"].default_value = tuple(p.color("color", default=(1, 1, 1))) + (1.0,)
            em.inputs["Strength"].default_value = mult * gmul if units in (0, 4) else mult / cal.LM_PER_W
            nt.links.new(em.outputs[0], out.inputs["Surface"])
            target.data.materials.clear()
            target.data.materials.append(mat)
        else:
            report.warn("Mesh ışığının kaynak nesnesi bulunamadı")
        return
    s0 = abs(p.num("size0", default=10.0)) * u2m
    s1 = abs(p.num("size1", default=10.0)) * u2m
    if typ == 2:     # küre
        r = s0 * max(scl)
        obj, data = _new_light(rec["name"], "POINT", coll, m)
        data.shadow_soft_size = r
        area_f = lambda L: cal.sphere_power(L, r)
    else:
        obj, data = _new_light(rec["name"], "AREA", coll, m)
        if typ == 4:
            r = s0 * max(scl[0], scl[1])
            data.shape = "DISK"
            data.size = 2 * r
            A = math.pi * r * r
        else:
            w, h = 2 * s0 * scl[0], 2 * s1 * scl[1]
            data.shape = "RECTANGLE"
            data.size, data.size_y = w, h
            A = w * h
        area_f = lambda L: cal.area_power(L, A)
        directional = p.num("lightdistribution", "directional", default=0.0)
        if directional > 0 and hasattr(data, "spread"):
            data.spread = max(math.radians(1.0), math.pi * (1.0 - directional))
            report.approximate("VRayLight directional -> Blender spread")
    s = _set_color(data, p, ("color_mode",), ("color",), ("color_temperature",)) or 1.0
    if units == 0 or units == 4:              # image / radiance
        P = area_f(mult * s)
    elif units == 2:                          # luminance (lm/m2/sr)
        P = area_f(mult * s / cal.LM_PER_W)
    elif units == 1:                          # lümen
        P = mult * s / cal.LM_PER_W
    else:                                     # radyant güç W
        P = mult * s
    data.energy = P * gmul
    _visibility(obj, camera=not p.bool("invisible", default=False),
                diffuse=p.bool("affect_diffuse", default=True),
                glossy=p.bool("affect_specular", default=True) or p.bool("affect_reflections",
                                                                         default=True),
                shadow=p.bool("castshadows", default=True))
    if p.bool("skylightportal", default=False):
        if hasattr(data, "cycles"):
            try:
                data.cycles.is_portal = True
            except Exception:
                pass
        report.approximate("Skylight portal -> Cycles portal")
    if p.bool("doublesided", default=False) and typ in (0, 4):
        m2 = m @ Matrix.Rotation(math.pi, 4, "X")
        o2, d2 = _new_light(rec["name"] + "_back", "AREA", coll, m2)
        for a in ("shape", "size", "size_y", "energy", "color"):
            setattr(d2, a, getattr(data, a))
        if hasattr(data, "use_temperature"):
            d2.use_temperature, d2.temperature = data.use_temperature, data.temperature
        _finish(o2, res, report)
    if p.ref("texmap") and p.bool("texmap_on", default=False):
        report.approximate("VRayLight dokusu -> düz renk")
    _finish(obj, res, report)


def _coronalight(pkg, report, p, rec, m, scl, coll, res, gmul):
    u2m = pkg.units_to_m
    shape = p.int("shape", default=0)
    inten = p.num("intensity", default=1.0)
    units = p.int("intensityunits", "intensityunit", default=0)
    w = abs(p.num("width", default=10.0)) * u2m
    h = abs(p.num("height", default=10.0)) * u2m
    if shape == 0:
        r = w * max(scl)
        obj, data = _new_light(rec["name"], "POINT", coll, m)
        data.shadow_soft_size = r
        area = 4 * math.pi * r * r
        power = lambda L: cal.sphere_power(L, r)
    elif shape == 3:
        r = w * max(scl[0], scl[1])
        L_ = h * scl[2]
        obj, data = _new_light(rec["name"], "POINT", coll, m)
        data.shadow_soft_size = r
        area = 2 * math.pi * r * L_
        power = lambda L: L * math.pi * area
        report.approximate("Corona silindir ışık -> nokta ışık")
    else:
        obj, data = _new_light(rec["name"], "AREA", coll, m)
        if shape == 2:
            r = w * max(scl[0], scl[1])
            data.shape = "DISK"
            data.size = 2 * r
            area = math.pi * r * r
        else:
            data.shape = "RECTANGLE"
            data.size, data.size_y = w * scl[0], h * scl[1]
            area = data.size * data.size_y
        power = lambda L: cal.area_power(L, area)
        d = p.num("directionality", default=0.0)
        if d > 0 and hasattr(data, "spread"):
            data.spread = max(math.radians(1.0), math.pi * (1.0 - d))
            report.approximate("Corona directionality -> Blender spread")
    s = _set_color(data, p, ("colormode",), ("color",), ("blackbodytemp", "temperature")) or 1.0
    if units == 0:
        P = power(inten * s)
    elif units == 1:      # cd
        P = (4 * math.pi if shape in (0, 3) else math.pi) * inten * s / cal.LM_PER_W
    else:                 # lm / lx
        P = inten * s / cal.LM_PER_W
        if units == 3:
            report.approximate("Corona lux birimi -> lümen gibi")
    data.energy = P * gmul
    _visibility(obj, camera=p.bool("visibledirectly", default=True),
                glossy=p.bool("visiblereflections", "visiblerefl", default=True),
                transmission=p.bool("visiblerefractions", "visiblerefr", default=True),
                shadow=True)
    if p.bool("ieson", default=False):
        _ies(report, data, pkg, p.asset("iesfile"))
    if p.bool("twosided", default=False) and shape in (1, 2):
        m2 = m @ Matrix.Rotation(math.pi, 4, "X")
        o2, d2 = _new_light(rec["name"] + "_back", "AREA", coll, m2)
        for a in ("shape", "size", "size_y", "energy", "color"):
            setattr(d2, a, getattr(data, a))
        _finish(o2, res, report)
    _finish(obj, res, report)


def _sun(pkg, report, p, rec, cls, res):
    t = rec["transform"][3]
    tgt = rec.get("target_pos")
    if tgt:
        d = Vector(t) - Vector(tgt)
    else:
        m = max_matrix(rec["transform"])
        d = m.to_3x3() @ Vector((0, 0, 1))
    if d.length < 1e-9:
        d = Vector((0, 0, 1))
    d.normalize()
    if cls == "vraysun":
        res.sun = {"direction": d, "renderer": "vray",
                   "intensity": p.num("intensity_multiplier", default=1.0),
                   "size": p.num("size_multiplier", default=1.0),
                   "turbidity": p.num("turbidity", default=2.5),
                   "ozone": p.num("ozone", default=0.35),
                   "name": rec["name"]}
    else:
        res.sun = {"direction": d, "renderer": "corona",
                   "intensity": p.num("intensity", default=1.0),
                   "size": p.num("sizemultiplier", "size", default=1.0),
                   "turbidity": p.num("turbidity", default=2.5), "ozone": 0.35,
                   "name": rec["name"]}
    report.info("Güneş: %s yükseklik %.1f°" % (rec["name"], math.degrees(math.asin(max(-1, min(1, d.z))))))


def _vrayies(pkg, report, p, rec, m, coll, res, gmul):
    obj, data = _new_light(rec["name"], "POINT", coll, m)
    data.shadow_soft_size = 0.0
    s = _set_color(data, p, ("color_mode",), ("color",), ("color_temperature",)) or 1.0
    power = p.num("power", "intensity_value", default=1700.0)
    if p.int("intensity_type", default=0) == 1:
        power = power * 4 * math.pi
    data.energy = power * s / cal.LM_PER_W * gmul
    _ies(report, data, pkg, p.asset("ies_file"))
    _finish(obj, res, report)


def _photometric(pkg, report, p, rec, m, scl, coll, res, gmul):
    u2m = pkg.units_to_m
    typ = p.int("type", "shape", default=0)
    if typ in (2, 3):
        obj, data = _new_light(rec["name"], "AREA", coll, m)
        if typ == 3:
            data.shape = "DISK"
            data.size = 2 * p.num("light_radius", default=10.0) * u2m
        else:
            data.shape = "RECTANGLE"
            data.size = p.num("light_length", default=10.0) * u2m
            data.size_y = p.num("light_width", default=10.0) * u2m
    else:
        obj, data = _new_light(rec["name"], "POINT", coll, m)
        data.shadow_soft_size = p.num("light_radius", default=0.0) * u2m
    if p.bool("usekelvin", default=False) and hasattr(data, "use_temperature"):
        data.use_temperature = True
        data.temperature = p.num("kelvin", default=3600.0)
    c = p.color("rgbfilter", "rgb", default=(1, 1, 1))
    data.color, s = colors.normalize_color(c)
    it = p.int("intensitytype", default=1)
    I = p.num("intensity", default=1500.0)
    if it == 0:     # lm
        P = I / cal.LM_PER_W
    elif it == 1:   # cd
        P = I * (math.pi if typ in (2, 3) else 4 * math.pi) / cal.LM_PER_W
    else:
        P = I / cal.LM_PER_W
        report.approximate("Fotometrik lux şiddeti -> lümen gibi")
    data.energy = P * s * gmul
    if p.asset("webfile"):
        _ies(report, data, pkg, p.asset("webfile"))
    _finish(obj, res, report)


def _standard(pkg, report, p, rec, cls, m, coll, res, gmul):
    report.approximate("Standart Max ışığı -> fiziksel olmayan ölçek")
    mult = p.num("multiplier", default=1.0)
    c = p.color("rgb", "color", default=(1, 1, 1))
    if "directional" in cls:
        obj, data = _new_light(rec["name"], "SUN", coll, m)
        data.energy = mult * 3.0 * gmul
    elif "spot" in cls:
        obj, data = _new_light(rec["name"], "SPOT", coll, m)
        data.spot_size = math.radians(p.num("falloff", default=45.0))
        hs = p.num("hotspot", default=43.0)
        data.spot_blend = max(0.0, min(1.0, 1.0 - hs / max(1e-3, p.num("falloff", default=45.0))))
        data.energy = mult * 1000.0 * gmul
    else:
        obj, data = _new_light(rec["name"], "POINT", coll, m)
        data.energy = mult * 1000.0 * gmul
    data.color = colors.normalize_color(c)[0]
    _finish(obj, res, report)
