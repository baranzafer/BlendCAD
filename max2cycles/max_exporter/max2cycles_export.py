# -*- coding: utf-8 -*-
"""
Max2Cycles - 3ds Max dışa aktarıcı (3ds Max 2027, pymxs / Python 3)

Sahneyi Blender'daki "Max2Cycles" eklentisinin okuyacağı bir pakete dönüştürür:

    <paket>/
        scene.m2c.json      materyal/map grafiği, ışıklar, kameralar, ortam, render ayarları
        geometry.fbx        tüm geometri (Material ID'ler, UV kanalları, instance'lar)
        textures/           sahnede kullanılan tüm bitmap / HDRI / IES dosyaları
        proxies/            Alembic proxy dosyaları (varsa)
        export_log.txt      dışa aktarma raporu

Kullanım:  Scripting > Run Script... > bu dosya
           ya da max2cycles_macro.ms ile araç çubuğuna düğme ekleyin.

Materyal ve map'ler sınıfa özel sabit kodlanmış listelerle değil, MAXScript'in
getPropNames() ile verdiği TÜM parametreleriyle yazılır; böylece V-Ray / Corona
sürüm farklarında veri kaybı olmaz. Eşleştirme Blender tarafında yapılır.
"""

import json
import os
import re
import shutil
import time
import traceback

from pymxs import runtime as rt

FORMAT_VERSION = 1

ASSET_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".tga", ".tif", ".tiff", ".bmp", ".exr", ".hdr",
    ".hdri", ".dds", ".psd", ".tx", ".gif", ".webp", ".ies", ".abc", ".vrmesh",
    ".cgeo", ".tex",
}
UDIM_TAGS = ("<UDIM>", "<udim>", "<UVTILE>", "<uvtile>", "$(UDIM)", "<UVTile>")

MAX_WRAPPER_DEPTH = 3          # StandardUVGen, Output gibi alt nesnelerin derinliği
SKIP_PROPS = {"bitmap", "delegate", "parent", "children", "mesh", "baseobject"}


# --------------------------------------------------------------------------- yardımcılar

def _cls(v):
    try:
        return str(rt.classOf(v))
    except Exception:
        return ""


def _super(v):
    try:
        return str(rt.superClassOf(v))
    except Exception:
        return ""


def _name(v):
    s = str(v)
    return s[1:] if s.startswith("#") else s


def _safe_name(s):
    s = re.sub(r"[^A-Za-z0-9_\-\. ]", "_", str(s)).strip()
    return s or "unnamed"


def _matrix_rows(tm, scale):
    """Max Matrix3 (satır vektörü) -> 4 satır [x,y,z]; öteleme metreye çevrilir."""
    rows = []
    for i, r in enumerate((tm.row1, tm.row2, tm.row3, tm.row4)):
        f = scale if i == 3 else 1.0
        rows.append([float(r.x) * f, float(r.y) * f, float(r.z) * f])
    return rows


class Exporter(object):

    def __init__(self, out_dir, options=None):
        self.out_dir = out_dir
        self.opt = {
            "export_hidden": False,
            "copy_assets": True,
            "export_fbx": True,
            "convert_proxies": True,
            "selected_only": False,
        }
        self.opt.update(options or {})
        self.nodes = {}            # id -> düğüm verisi (materyal / texmap)
        self._ids = {}             # anim handle -> id
        self.assets = {}           # orijinal yol -> kayıt
        self.warnings = []
        self.log_lines = []
        self.units_to_m = 1.0
        self._restore = []         # (fonksiyon) -> dışa aktarma sonunda geri alma
        self._used_names = set()

    # ------------------------------------------------------------------ log
    def log(self, msg):
        self.log_lines.append(msg)
        print("[Max2Cycles] " + msg)

    def warn(self, msg):
        self.warnings.append(msg)
        self.log("UYARI: " + msg)

    # ------------------------------------------------------------------ birimler
    def _detect_units(self):
        try:
            per_meter = float(rt.units.decodeValue("1m"))
            self.units_to_m = 1.0 / per_meter if per_meter else 1.0
        except Exception:
            self.units_to_m = 0.01
            self.warn("Sistem birimi okunamadı, santimetre varsayıldı.")

    # ------------------------------------------------------------------ id
    def _id_for(self, v, prefix):
        try:
            h = int(rt.getHandleByAnim(v))
        except Exception:
            h = id(v)
        if h not in self._ids:
            self._ids[h] = "%s_%d" % (prefix, len(self._ids) + 1)
        return self._ids[h]

    # ------------------------------------------------------------------ assetler
    def _resolve_path(self, path):
        if not path:
            return None
        for tag in UDIM_TAGS:
            if tag in path:
                return path  # UDIM: dosya kümesi ayrıca toplanır
        if os.path.isfile(path):
            return path
        try:
            full = str(rt.mapPaths.getFullFilePath(path))
            if full and os.path.isfile(full):
                return full
        except Exception:
            pass
        try:
            base = os.path.basename(path)
            maxdir = str(rt.maxFilePath)
            for cand in (os.path.join(maxdir, base), os.path.join(maxdir, "maps", base)):
                if os.path.isfile(cand):
                    return cand
        except Exception:
            pass
        return None

    def _pack_asset(self, path):
        if path in self.assets:
            return self.assets[path]
        sub = "textures"
        ext = os.path.splitext(path)[1].lower()
        if ext in (".abc", ".vrmesh", ".cgeo"):
            sub = "proxies"
        rec = {"original": path, "path": None, "exists": False, "udim": False}
        resolved = self._resolve_path(path)
        udim_tag = next((t for t in UDIM_TAGS if t in path), None)
        if udim_tag:
            rec["udim"] = True
            folder, pattern = os.path.split(path)
            rx = re.compile("^" + re.escape(pattern).replace(re.escape(udim_tag), r"(\d{4})") + "$")
            files = [f for f in (os.listdir(folder) if os.path.isdir(folder) else []) if rx.match(f)]
            if files:
                rec["exists"] = True
                if self.opt["copy_assets"]:
                    dst_dir = os.path.join(self.out_dir, sub)
                    os.makedirs(dst_dir, exist_ok=True)
                    for f in files:
                        shutil.copy2(os.path.join(folder, f), os.path.join(dst_dir, f))
                    rec["path"] = sub + "/" + pattern.replace(udim_tag, "<UDIM>")
                else:
                    rec["path"] = path.replace(udim_tag, "<UDIM>")
            else:
                self.warn("UDIM dosyaları bulunamadı: " + path)
        elif resolved:
            rec["exists"] = True
            if self.opt["copy_assets"]:
                dst_dir = os.path.join(self.out_dir, sub)
                os.makedirs(dst_dir, exist_ok=True)
                base = os.path.basename(resolved)
                stem, e = os.path.splitext(base)
                dst = os.path.join(dst_dir, base)
                n = 1
                # Aynı isimli farklı dosyaları ayır
                while os.path.exists(dst) and not _same_file(dst, resolved):
                    dst = os.path.join(dst_dir, "%s_%d%s" % (stem, n, e))
                    n += 1
                if not os.path.exists(dst):
                    shutil.copy2(resolved, dst)
                rec["path"] = sub + "/" + os.path.basename(dst)
            else:
                rec["path"] = resolved
        else:
            self.warn("Eksik dosya: " + path)
        self.assets[path] = rec
        return rec

    # ------------------------------------------------------------------ değer serileştirme
    def ser(self, v, depth=0):
        if v is None:
            return None
        if isinstance(v, bool):
            return v
        if isinstance(v, (int, float)):
            f = float(v)
            if f != f or f in (float("inf"), float("-inf")):
                return None
            return v
        if isinstance(v, str):
            ext = os.path.splitext(v)[1].lower()
            if ext in ASSET_EXTENSIONS and len(v) < 1024:
                rec = self._pack_asset(v)
                return {"t": "asset", "orig": v, "path": rec["path"], "exists": rec["exists"],
                        "udim": rec["udim"]}
            return v
        c = _cls(v)
        if c == "UndefinedClass" or c == "":
            return None
        if c == "Name":
            return _name(v)
        if c == "Color":
            return {"t": "color", "v": [float(v.r), float(v.g), float(v.b), float(v.a)]}
        if c == "Point3":
            return {"t": "p3", "v": [float(v.x), float(v.y), float(v.z)]}
        if c == "Point4":
            return {"t": "p4", "v": [float(v.x), float(v.y), float(v.z), float(v.w)]}
        if c == "Point2":
            return {"t": "p2", "v": [float(v.x), float(v.y)]}
        if c in ("Array", "ArrayParameter"):
            return {"t": "arr", "v": [self.ser(x, depth) for x in v]}
        if c == "Matrix3":
            return {"t": "m3", "v": _matrix_rows(v, 1.0)}
        if c == "BooleanClass":
            return bool(v)
        if c in ("Integer", "Float", "Double", "Integer64", "Time"):
            try:
                return float(v)
            except Exception:
                return None
        if c == "String":
            return self.ser(str(v), depth)
        sc = _super(v)
        if sc == "textureMap":
            return {"t": "ref", "id": self.add_node(v, "map")}
        if sc == "material":
            return {"t": "ref", "id": self.add_node(v, "mtl")}
        if sc in ("GeometryClass", "shape", "light", "camera", "helper"):
            try:
                return {"t": "node", "name": str(v.name)}
            except Exception:
                return None
        if c == "BitMap":
            try:
                return self.ser(str(v.filename), depth)
            except Exception:
                return None
        if depth < MAX_WRAPPER_DEPTH:
            props = self.dump_props(v, depth + 1)
            if props is not None:
                return {"t": "obj", "class": c, "props": props}
        return None

    def dump_props(self, v, depth=0):
        try:
            names = rt.getPropNames(v)
        except Exception:
            return None
        if names is None:
            return None
        out = {}
        for n in names:
            key = _name(n)
            if key.lower() in SKIP_PROPS:
                continue
            try:
                val = rt.getProperty(v, n)
            except Exception:
                continue
            try:
                out[key.lower()] = self.ser(val, depth)
            except Exception as e:  # tek bir parametre tüm materyali bozmasın
                self.log("Parametre okunamadı %s.%s: %s" % (_cls(v), key, e))
        return out

    # ------------------------------------------------------------------ materyal / map düğümleri
    def add_node(self, v, prefix):
        nid = self._id_for(v, prefix)
        if nid in self.nodes:
            return nid
        rec = {"kind": "material" if prefix == "mtl" else "texmap",
               "class": _cls(v), "name": "", "props": {}}
        self.nodes[nid] = rec          # önce kaydet: döngüsel referanslara karşı
        try:
            rec["name"] = str(v.name)
        except Exception:
            pass
        rec["props"] = self.dump_props(v) or {}
        rec["extra"] = self._extra_info(v, rec["class"])
        return nid

    def _extra_info(self, v, cls):
        """getPropNames ile gelmeyen ama dönüşüm için gerekli bilgiler."""
        extra = {}
        if cls == "Bitmaptexture":
            try:
                bm = v.bitmap
                if bm is not None:
                    try:
                        extra["gamma"] = float(bm.gamma)
                    except Exception:
                        pass
                    for attr in ("colorSpace", "colorspace"):
                        try:
                            extra["colorspace"] = str(getattr(bm, attr))
                            break
                        except Exception:
                            pass
            except Exception:
                pass
        if cls == "OSLMap":
            for attr in ("OSLPath", "OSLCode"):
                try:
                    extra[attr.lower()] = str(getattr(v, attr))[:2000]
                except Exception:
                    pass
        # Alt map dizisi (getPropNames'te görünmeyen eklenti map'leri için)
        try:
            n = int(rt.getNumSubTexmaps(v))
            subs = []
            for i in range(1, n + 1):
                t = rt.getSubTexmap(v, i)
                slot = ""
                try:
                    slot = str(rt.getSubTexmapSlotName(v, i))
                except Exception:
                    pass
                subs.append({"slot": slot, "map": self.ser(t)})
            if subs:
                extra["subtexmaps"] = subs
        except Exception:
            pass
        if _super(v) == "material":
            try:
                n = int(rt.getNumSubMtls(v))
                subs = []
                for i in range(1, n + 1):
                    m = rt.getSubMtl(v, i)
                    slot = ""
                    try:
                        slot = str(rt.getSubMtlSlotName(v, i))
                    except Exception:
                        pass
                    subs.append({"slot": slot, "mtl": self.ser(m)})
                if subs:
                    extra["submtls"] = subs
            except Exception:
                pass
        if cls == "Multimaterial":
            try:
                extra["material_ids"] = [int(i) for i in v.materialIDList]
            except Exception:
                pass
        return extra

    # ------------------------------------------------------------------ isim tekilleştirme
    def _unique_rename(self, obj, kind):
        """FBX'te isimle eşleşme yapılacağı için isimleri tekil ve güvenli yap
        (dışa aktarma bitince eski isimler geri yüklenir)."""
        try:
            old = str(obj.name)
        except Exception:
            return None
        base = _safe_name(old)
        new = base
        n = 1
        while (kind, new.lower()) in self._used_names:
            new = "%s_m2c%d" % (base, n)
            n += 1
        self._used_names.add((kind, new.lower()))
        if new != old:
            try:
                obj.name = new
                self._restore.append((obj, old))
            except Exception:
                return old
        return new

    def _restore_names(self):
        for obj, old in reversed(self._restore):
            try:
                obj.name = old
            except Exception:
                pass
        self._restore = []

    # ------------------------------------------------------------------ sahne nesneleri
    def _scene_nodes(self):
        objs = list(rt.selection) if self.opt["selected_only"] else list(rt.objects)
        return objs

    def _is_exportable(self, o):
        if not self.opt["export_hidden"]:
            try:
                if o.isHiddenInVpt and not o.renderable:
                    return False
                if not o.renderable:
                    return False
                if o.isHiddenInVpt:
                    return False
            except Exception:
                pass
        return True

    def _collect_materials(self, objs):
        seen = set()
        mats = []

        def walk(m):
            if m is None:
                return
            h = self._id_for(m, "mtl")
            if h in seen:
                return
            seen.add(h)
            mats.append(m)
            try:
                for i in range(1, int(rt.getNumSubMtls(m)) + 1):
                    walk(rt.getSubMtl(m, i))
            except Exception:
                pass

        for o in objs:
            try:
                walk(o.material)
            except Exception:
                pass
        return mats

    def _object_record(self, o):
        rec = {"name": str(o.name), "class": _cls(o), "superclass": _super(o)}
        try:
            rec["material"] = self.ser(o.material)
        except Exception:
            rec["material"] = None
        flags = {}
        for p in ("renderable", "primaryVisibility", "secondaryVisibility", "castShadows",
                  "receiveShadows", "visibility", "isHidden", "inheritVisibility",
                  "applyAtmospherics", "motionBlurOn"):
            try:
                flags[p.lower()] = self.ser(getattr(o, p))
            except Exception:
                pass
        rec["flags"] = flags
        # V-Ray / Corona nesne özellikleri (user prop buffer)
        try:
            rec["user_props"] = str(rt.getUserPropBuffer(o))[:4000]
        except Exception:
            pass
        try:
            rec["transform"] = _matrix_rows(o.transform, self.units_to_m)
        except Exception:
            pass
        mods = []
        try:
            for m in o.modifiers:
                md = {"class": _cls(m), "enabled": True}
                try:
                    md["enabled"] = bool(m.enabled)
                except Exception:
                    pass
                if _cls(m) in ("VRayDisplacementMod", "CoronaDisplacementMod", "Displace"):
                    md["props"] = self.dump_props(m)
                mods.append(md)
        except Exception:
            pass
        rec["modifiers"] = mods
        return rec

    # ------------------------------------------------------------------ ışıklar
    def _light_record(self, o):
        rec = {"name": str(o.name), "class": _cls(o),
               "transform": _matrix_rows(o.transform, self.units_to_m),
               "props": self.dump_props(o) or {}}
        try:
            if o.target is not None:
                rec["target_pos"] = [float(o.target.pos.x) * self.units_to_m,
                                     float(o.target.pos.y) * self.units_to_m,
                                     float(o.target.pos.z) * self.units_to_m]
        except Exception:
            pass
        # Mesh ışıkları: hangi nesneler ışık kaynağı?
        try:
            nodes = rec["props"].get("node") or rec["props"].get("nodes")
            if nodes:
                rec["mesh_nodes"] = nodes
        except Exception:
            pass
        return rec

    # ------------------------------------------------------------------ kameralar
    def _camera_record(self, o):
        rec = {"name": str(o.name), "class": _cls(o),
               "transform": _matrix_rows(o.transform, self.units_to_m),
               "props": self.dump_props(o) or {}}
        try:
            rec["fov"] = float(o.fov)
        except Exception:
            pass
        try:
            rec["target_distance_m"] = float(o.targetDistance) * self.units_to_m
        except Exception:
            pass
        return rec

    # ------------------------------------------------------------------ ortam / render
    def _environment(self):
        env = {}
        try:
            env["use_map"] = bool(rt.useEnvironmentMap)
        except Exception:
            env["use_map"] = True
        try:
            env["map"] = self.ser(rt.environmentMap)
        except Exception:
            env["map"] = None
        try:
            env["background_color"] = self.ser(rt.backgroundColor)
        except Exception:
            pass
        try:
            ec = rt.SceneExposureControl.exposureControl
            if ec is not None:
                env["exposure_control"] = {"class": _cls(ec), "props": self.dump_props(ec) or {}}
        except Exception:
            pass
        return env

    def _render(self):
        r = {}
        try:
            r["width"] = int(rt.renderWidth)
            r["height"] = int(rt.renderHeight)
            r["pixel_aspect"] = float(rt.renderPixelAspect)
        except Exception:
            pass
        try:
            cur = rt.renderers.current
            r["renderer_class"] = _cls(cur)
            r["renderer_props"] = self.dump_props(cur) or {}
        except Exception:
            r["renderer_class"] = ""
        try:
            r["gamma"] = {"enabled": bool(rt.IDisplayGamma.colorCorrectionMode != rt.Name("none")),
                          "gamma": float(rt.IDisplayGamma.gamma),
                          "file_in_gamma": float(rt.fileInGamma)}
        except Exception:
            pass
        return r

    # ------------------------------------------------------------------ proxy
    def _prepare_proxies(self, objs):
        """VRayProxy / CoronaProxy: tam mesh göster ki FBX gerçek geometriyi alsın."""
        for o in objs:
            c = _cls(o)
            if c == "VRayProxy":
                try:
                    old = o.display
                    o.display = 4   # whole mesh
                    self._restore_attr(o, "display", old)
                except Exception:
                    self.warn("VRayProxy tam mesh moduna alınamadı: %s" % o.name)
                try:
                    self._pack_asset(str(o.fileName))
                except Exception:
                    pass
            elif c == "CoronaProxy":
                try:
                    old = o.previzType
                    o.previzType = 3   # full mesh
                    self._restore_attr(o, "previzType", old)
                except Exception:
                    self.warn("CoronaProxy tam mesh moduna alınamadı: %s" % o.name)
                try:
                    self._pack_asset(str(o.filename))
                except Exception:
                    pass
            elif c in ("Forest_Pro", "Forest_Lite", "ChaosScatter", "CoronaScatter",
                       "VRayScatter", "RailClone_Pro", "RailClone_Lite"):
                self.warn("Dağıtım nesnesi (%s: %s) FBX'e tek mesh olarak çıkar; "
                          "gerekirse dışa aktarmadan önce mesh'e çevirin." % (c, o.name))

    def _restore_attr(self, obj, attr, old):
        class _R(object):
            pass
        r = _R()
        r.obj, r.attr, r.old = obj, attr, old
        self._attr_restore.append(r)

    # ------------------------------------------------------------------ FBX
    def _export_fbx(self, path, objs):
        p = rt.FBXExporterSetParam
        settings = [
            ("ResetExport", None), ("Animation", False), ("Cameras", False), ("Lights", False),
            ("EmbedTextures", False), ("SmoothingGroups", True), ("NormalsPerPoly", False),
            ("TangentSpaceExport", True), ("Triangulate", False), ("PreserveInstances", True),
            ("SmoothMeshExport", False), ("GeomAsBone", False), ("Skin", True),
            ("Shape", True), ("UpAxis", "Z"), ("ScaleFactor", 1.0), ("ConvertUnit", "m"),
            ("FileVersion", "FBX202000"), ("ASCII", False), ("ShowWarnings", False),
        ]
        for k, v in settings:
            try:
                if v is None:
                    p(k)
                else:
                    p(k, v)
            except Exception:
                pass
        old_sel = list(rt.selection)
        try:
            rt.select(objs)
            rt.exportFile(path, rt.Name("noPrompt"), selectedOnly=True, using=rt.FBXEXP)
        finally:
            try:
                rt.select(old_sel) if old_sel else rt.clearSelection()
            except Exception:
                pass

    # ------------------------------------------------------------------ ana akış
    def run(self):
        t0 = time.time()
        os.makedirs(self.out_dir, exist_ok=True)
        self._attr_restore = []
        self._detect_units()
        self.log("3ds Max %s, sistem birimi = %.6f m" % (rt.maxVersion()[0], self.units_to_m))

        all_objs = [o for o in self._scene_nodes() if self._is_exportable(o)]
        geo, lights, cams = [], [], []
        for o in all_objs:
            sc = _super(o)
            if sc == "light":
                lights.append(o)
            elif sc == "camera":
                cams.append(o)
            elif sc in ("GeometryClass", "shape"):
                if sc == "shape":
                    try:
                        if not (o.render_renderable or o.render_displayRenderMesh):
                            continue
                    except Exception:
                        continue
                if _cls(o) == "Targetobject":
                    continue
                geo.append(o)

        data = {"format": "max2cycles", "version": FORMAT_VERSION}
        try:
            # 1) isimleri tekil yap (FBX eşleşmesi için)
            for o in geo:
                self._unique_rename(o, "obj")
            mats = self._collect_materials(geo)
            for m in mats:
                self._unique_rename(m, "mtl")

            # 2) materyal grafiği
            objects = [self._object_record(o) for o in geo]
            self.log("%d nesne, %d materyal" % (len(objects), len(mats)))

            # 3) ışık / kamera / ortam / render
            light_recs = []
            for o in lights:
                try:
                    light_recs.append(self._light_record(o))
                except Exception as e:
                    self.warn("Işık okunamadı %s: %s" % (o.name, e))
            cam_recs = []
            for o in cams:
                try:
                    cam_recs.append(self._camera_record(o))
                except Exception as e:
                    self.warn("Kamera okunamadı %s: %s" % (o.name, e))
            active_cam = None
            try:
                vc = rt.viewport.getCamera()
                if vc is not None:
                    active_cam = str(vc.name)
            except Exception:
                pass
            if active_cam is None and cam_recs:
                active_cam = cam_recs[0]["name"]

            data.update({
                "source": {
                    "max_version": list(rt.maxVersion())[:3],
                    "scene_file": os.path.join(str(rt.maxFilePath), str(rt.maxFileName)),
                    "units_to_meters": self.units_to_m,
                    "exported": time.strftime("%Y-%m-%d %H:%M:%S"),
                },
                "geometry": {"file": "geometry.fbx", "format": "fbx"},
                "objects": objects,
                "nodes": self.nodes,
                "lights": light_recs,
                "cameras": cam_recs,
                "active_camera": active_cam,
                "environment": self._environment(),
                "render": self._render(),
            })

            # 4) geometri
            if self.opt["export_fbx"]:
                if self.opt["convert_proxies"]:
                    self._prepare_proxies(geo)
                fbx_path = os.path.join(self.out_dir, "geometry.fbx")
                self._export_fbx(fbx_path, geo)
                if not os.path.isfile(fbx_path):
                    self.warn("FBX dosyası oluşturulamadı!")
        finally:
            for r in reversed(self._attr_restore):
                try:
                    setattr(r.obj, r.attr, r.old)
                except Exception:
                    pass
            self._restore_names()

        data["assets"] = list(self.assets.values())
        data["warnings"] = self.warnings
        with open(os.path.join(self.out_dir, "scene.m2c.json"), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        missing = [a for a in self.assets.values() if not a["exists"]]
        self.log("Tamamlandı: %.1f sn, %d asset (%d eksik), %d uyarı"
                 % (time.time() - t0, len(self.assets), len(missing), len(self.warnings)))
        with open(os.path.join(self.out_dir, "export_log.txt"), "w", encoding="utf-8") as f:
            f.write("\n".join(self.log_lines))
        return data


def _same_file(a, b):
    try:
        return os.path.getsize(a) == os.path.getsize(b)
    except Exception:
        return False


def export_scene(out_dir, **options):
    """Programatik kullanım: export_scene(r"D:\\paket\\araba", selected_only=False)"""
    return Exporter(out_dir, options).run()


def main():
    folder = rt.getSavePath(caption="Max2Cycles: paket klasörünü seçin (boş bir klasör önerilir)")
    if folder is None:
        return
    name = os.path.splitext(str(rt.maxFileName) or "scene")[0] or "scene"
    out_dir = os.path.join(str(folder), name + "_m2c")
    sel_only = False
    if rt.selection.count > 0:
        sel_only = bool(rt.queryBox("Yalnızca seçili nesneler mi aktarılsın?\n"
                                    "(Hayır = tüm sahne)", title="Max2Cycles"))
    try:
        data = export_scene(out_dir, selected_only=sel_only)
        msg = "Paket hazır:\n%s\n\n%d nesne, %d materyal/map, %d asset\n%d uyarı (export_log.txt)" % (
            out_dir, len(data.get("objects", [])), len(data.get("nodes", {})),
            len(data.get("assets", [])), len(data.get("warnings", [])))
        rt.messageBox(msg, title="Max2Cycles")
    except Exception:
        tb = traceback.format_exc()
        print(tb)
        rt.messageBox("Dışa aktarma başarısız:\n" + tb[-1500:], title="Max2Cycles")


if __name__ == "__main__":
    main()
