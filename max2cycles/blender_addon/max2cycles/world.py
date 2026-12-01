# -*- coding: utf-8 -*-
"""Ortam (HDRI, backplate, V-Ray/Corona override'ları, gökyüzü + güneş) ve render ayarları."""

import math
import os

import bpy

from . import calibration as cal
from . import colors
from .context import Ctx
from .nodes import is_sock, as_color
from .package import Props

SKY_CLASSES = {"vraysky", "coronasky", "vraysunsky", "physical_sun___sky_environment",
               "physicalsunskyenvironment"}


def _sky_type_items():
    try:
        return [i.identifier for i in bpy.types.ShaderNodeTexSky.bl_rna.properties["sky_type"].enum_items]
    except Exception:
        return []


def _sun_angles(d):
    """Yön (güneşe doğru) -> Blender sky (elevation, rotation).
    Blender: rotation=0 iken güneş -Y yönünde; dir = (cos e sin r, -cos e cos r, sin e)."""
    elev = math.asin(max(-1.0, min(1.0, d.z)))
    rot = math.atan2(d.x, -d.y)
    return elev, rot


class WorldBuilder(object):

    def __init__(self, pkg, report, settings, images, lights_res, scene):
        self.pkg = pkg
        self.report = report
        self.s = settings
        self.lights = lights_res
        self.scene = scene
        w = bpy.data.worlds.new("Max2Cycles World")
        try:
            w.use_nodes = True
        except Exception:
            pass
        scene.world = w
        self.world = w
        nt = w.node_tree
        for n in list(nt.nodes):
            nt.nodes.remove(n)
        self.ctx = Ctx(pkg, nt, report, settings, images, mtl_name="World")
        self.nb = self.ctx.nb
        self.out = self.nb.node("ShaderNodeOutputWorld")
        self.rot_nodes = []

    # ------------------------------------------------------------ kaynaklar
    def _rotation_mapping(self, extra_deg=0.0):
        nb = self.nb
        tc = self.ctx.texcoord()
        m = nb.node("ShaderNodeMapping", vector_type="POINT", label="Max2Cycles rotation")
        nb.link(tc.outputs["Generated"], m.inputs["Vector"])
        m["m2c_base_deg"] = extra_deg
        m.inputs["Rotation"].default_value = (0.0, 0.0, math.radians(self.s.env_rotation_offset + extra_deg))
        self.rot_nodes.append(m)
        return m.outputs["Vector"]

    def source_from_map(self, mid, mult=1.0, extra_rot=0.0):
        """Map -> renk değeri (çarpan dahil)."""
        rec = self.pkg.node(mid)
        if rec is None:
            return None
        cls = (rec.get("class") or "").lower()
        p = Props(self.pkg, rec.get("props"))
        self.report.context("Ortam: %s" % rec.get("name"))
        nb = self.nb
        if cls in SKY_CLASSES:
            return self.sky(p, cls, mult)
        asset = p.asset("filename", "hdrimapname", "bitmapname") if cls in (
            "bitmaptexture", "vraybitmap", "vrayhdri", "coronabitmap") else None
        if asset and asset.get("path"):
            ext = os.path.splitext(asset["path"])[1].lower()
            img = self.ctx.image(asset, "linear" if ext in (".exr", ".hdr", ".hdri") else "srgb")
            if img is None:
                return None
            # eşleme türü
            screen = False
            rot = 0.0
            if cls == "bitmaptexture":
                c = p.obj("coords")
                if c is not None:
                    screen = c.int("mapping", default=0) == 3
                    rot = c.num("u_offset", default=0.0) * 360.0
            elif cls in ("vraybitmap", "vrayhdri"):
                mt = p.int("maptype", "mapping_type", default=2)
                screen = mt == 5
                rot = p.num("horizontalrotation", "horizontal_rotation", default=0.0)
                if mt not in (2, 4, 5):
                    self.report.approximate("VRayBitmap ortam eşlemesi %d -> küresel" % mt)
                mult *= p.num("multiplier", default=1.0) * p.num("rendermultiplier", default=1.0)
            elif cls == "coronabitmap":
                em = p.int("environmentmappingtype", "environmentmode", "envmode", default=0)
                screen = em == 1
                off = p.vec("uvwoffset")
                rot = (off[0] * 360.0) if off else 0.0
                rot += p.num("uvwangle", default=0.0) if not p.vec("uvwangle") else 0.0
                mult *= p.num("brightness", "multiplier", default=1.0)
            if screen:
                t = nb.node("ShaderNodeTexImage", label="Backplate")
                t.image = img
                t.extension = "EXTEND"
                nb.link(self.ctx.texcoord().outputs["Window"], t.inputs["Vector"])
                col = t.outputs["Color"]
                self.report.info("Backplate (ekran eşlemesi): %s" % img.name)
            else:
                t = nb.node("ShaderNodeTexEnvironment", label=rec.get("name"))
                t.image = img
                t.projection = "EQUIRECTANGULAR"
                nb.link(self._rotation_mapping(extra_rot - rot), t.inputs["Vector"])
                col = t.outputs["Color"]
                if p.bool("horizontalflip", default=False):
                    self.report.approximate("HDRI yatay çevirme")
            return nb.scale_color(col, mult) if mult != 1.0 else col
        mo = self.ctx.map(mid, "color")
        if mo is None:
            return None
        return nb.scale_color(mo.color, mult) if mult != 1.0 else mo.color

    def sky(self, p, cls, mult=1.0):
        nb = self.nb
        sun = self.lights.sun
        sky = nb.node("ShaderNodeTexSky", label="Sky")
        items = _sky_type_items()
        for t in ("MULTIPLE_SCATTERING", "NISHITA", "SINGLE_SCATTERING", "HOSEK_WILKIE"):
            if t in items:
                sky.sky_type = t
                break
        renderer = "corona" if "corona" in cls else "vray"
        inten = 1.0
        if sun is not None:
            elev, rot = _sun_angles(sun["direction"])
            renderer = sun.get("renderer", renderer)
            inten = sun["intensity"]
            for a, v in (("sun_elevation", elev), ("sun_rotation", rot),
                         ("sun_size", math.radians(0.545 * max(0.01, sun["size"]))),
                         ("sun_disc", True)):
                try:
                    setattr(sky, a, v)
                except Exception:
                    pass
            if sky.sky_type in ("HOSEK_WILKIE", "PREETHAM"):
                try:
                    sky.turbidity = max(1.7, min(10.0, sun.get("turbidity", 2.5)))
                except Exception:
                    pass
            self._sky_has_sun = True
        else:
            self.report.approximate("Güneşsiz gökyüzü -> varsayılan güneş açısı")
        if hasattr(sky, "ozone_density") and sun is not None:
            sky.ozone_density = max(0.0, sun.get("ozone", 0.35) / 0.35)
        target = (cal.CORONA_SUN_WHITE_RADIANCE if renderer == "corona" else cal.VRAY_SUN_WHITE_RADIANCE)
        k = target / cal.BLENDER_SKY_WHITE_RADIANCE * inten * mult
        sky_mult = p.num("sky_intensity", "intensity", "skyintensity", default=1.0)
        self.report.approximate("Fiziksel gökyüzü -> Blender %s (kalibrasyon sabitleri)" % sky.sky_type)
        return nb.scale_color(sky.outputs["Color"], k * sky_mult)

    def sun_lamp(self, collection):
        """Gökyüzü map'i olmadan kullanılan güneş -> Blender Sun ışığı."""
        sun = self.lights.sun
        if sun is None or getattr(self, "_sky_has_sun", False):
            return None
        data = bpy.data.lights.new(sun.get("name", "Sun"), "SUN")
        obj = bpy.data.objects.new(sun.get("name", "Sun"), data)
        collection.objects.link(obj)
        d = sun["direction"]
        obj.rotation_euler = d.to_track_quat("Z", "Y").to_euler()
        target = (cal.CORONA_SUN_WHITE_RADIANCE if sun["renderer"] == "corona"
                  else cal.VRAY_SUN_WHITE_RADIANCE)
        data.energy = math.pi * target * sun["intensity"] * self.s.light_multiplier
        data.angle = math.radians(0.545 * max(0.01, sun["size"]))
        self.report.info("Güneş -> Blender Sun ışığı (%.1f W/m2)" % data.energy)
        return obj

    # ------------------------------------------------------------ ana
    def build(self, collection):
        pkg, nb = self.pkg, self.nb
        env = pkg.data.get("environment", {})
        rend = pkg.data.get("render", {})
        rcls = (rend.get("renderer_class") or "").lower()
        rp = Props(pkg, rend.get("renderer_props"))
        bgc = Props(pkg, {"c": env.get("background_color")}).color("c", default=(0, 0, 0))

        max_env = None
        if env.get("use_map", True) and isinstance(env.get("map"), dict) and env["map"].get("t") == "ref":
            max_env = self.source_from_map(env["map"]["id"])
        if max_env is None:
            max_env = bgc
        gi = refl = refr = cam = max_env

        dome = self.lights.dome
        if dome is not None:
            dp = dome["props"]
            m = dome["matrix"]
            zrot = math.degrees(m.to_euler().z)
            src = None
            if dome.get("map"):
                src = self.source_from_map(dome["map"], dome["multiplier"], extra_rot=zrot)
            if src is None:
                src = tuple(c * dome["multiplier"] for c in dome["color"])
            gi = refl = refr = src
            cam = src if not dp.bool("invisible", default=False) else max_env
            self.report.info("Dome ışığı -> dünya ortamı")

        if "v_ray" in rcls or "vray" in rcls:
            if rp.bool("environment_gi_on", default=False):
                gi = self._override(rp, "environment_gi_map", "environment_gi_color",
                                    "environment_gi_color_multiplier", gi)
            if rp.bool("environment_rr_on", default=False):
                refl = refr = self._override(rp, "environment_rr_map", "environment_rr_color",
                                             "environment_rr_color_multiplier", refl)
            if rp.bool("environment_refract_on", default=False):
                refr = self._override(rp, "environment_refract_map", "environment_refract_color",
                                      "environment_refract_color_multiplier", refr)
        if "corona" in rcls:
            if rp.bool("bg_overridereflect", default=False):
                refl = self._override(rp, "bg_texmapreflect", "bg_colorreflect", None, refl)
            if rp.bool("bg_overriderefract", default=False):
                refr = self._override(rp, "bg_texmaprefract", "bg_colorrefract", None, refr)
            if rp.bool("bg_overridedirect", default=False):
                cam = self._override(rp, "bg_texmapdirect", "bg_colordirect", None, cam)

        res = gi
        lp = None

        def lightpath():
            nonlocal lp
            if lp is None:
                lp = nb.node("ShaderNodeLightPath")
            return lp
        if refl is not gi:
            res = nb.mix(nb.out(lightpath(), "Is Glossy Ray"), res, refl)
        if refr is not refl and refr is not gi:
            res = nb.mix(nb.out(lightpath(), "Is Transmission Ray"), res, refr)
        if cam is not gi:
            # Shadow catcher / alfa kesimi içinden geçen ışınlar da kamera ortamını görmeli
            # (V-Ray matte / Corona shadow catcher davranışı)
            lpn = lightpath()
            # Shadow catcher arkasını sorgulayan ışın "kamera ışını" sayılmaz ama difüz/parlak/
            # kırılma ışını da değildir (Cycles 5.3'te ölçüldü). Bu yüzden: hiçbiri değilse kamera.
            other = nb.math("MAXIMUM", nb.math("MAXIMUM", nb.out(lpn, "Is Diffuse Ray"),
                                               nb.out(lpn, "Is Glossy Ray")),
                            nb.out(lpn, "Is Transmission Ray"))
            camfac = nb.math("SUBTRACT", 1.0, other)
            res = nb.mix(camfac, res, cam)
            self.report.info("Kameranın gördüğü ortam ayrı (backplate/override)")
        bg = nb.node("ShaderNodeBackground")
        nb.set(bg, "Color", res)
        nb.set(bg, "Strength", 1.0)
        nb.link(bg.outputs[0], self.out.inputs["Surface"])
        self.report.context("")
        self.sun_lamp(collection)
        nb.layout(self.out)
        return self.world

    def _override(self, rp, map_key, color_key, mult_key, fallback):
        mid = rp.ref(map_key)
        mult = rp.num(mult_key, default=1.0) if mult_key else 1.0
        if mid:
            v = self.source_from_map(mid, mult)
            if v is not None:
                return v
        c = rp.color(color_key)
        if c is not None:
            return tuple(x * mult for x in c)
        return fallback


def set_env_rotation(world, offset_deg):
    if world is None or world.node_tree is None:
        return
    for n in world.node_tree.nodes:
        if n.bl_idname == "ShaderNodeMapping" and "m2c_base_deg" in n.keys():
            n.inputs["Rotation"].default_value[2] = math.radians(offset_deg + n["m2c_base_deg"])


# =====================================================================  render ayarları

def _enum_items(struct, prop):
    try:
        return [i.identifier for i in struct.bl_rna.properties[prop].enum_items]
    except Exception:
        return []


def setup_render(pkg, report, settings, scene, exposure_stops):
    rend = pkg.data.get("render", {})
    rcls = (rend.get("renderer_class") or "").lower()
    rp = Props(pkg, rend.get("renderer_props"))
    r = scene.render
    r.engine = "CYCLES"
    r.resolution_x = int(rend.get("width", 1920))
    r.resolution_y = int(rend.get("height", 1080))
    r.resolution_percentage = 100
    pa = float(rend.get("pixel_aspect", 1.0) or 1.0)
    r.pixel_aspect_x, r.pixel_aspect_y = (pa, 1.0) if pa >= 1 else (1.0, 1.0 / pa)
    c = scene.cycles
    c.use_adaptive_sampling = True
    thr = 0.01
    if "corona" in rcls:
        nl = rp.num("progressive_noiselevellimit", "progressive_noiselimit", default=0.0)
        if nl > 0:
            thr = nl / 100.0
    else:
        thr = rp.num("progressive_noise_threshold", "imagesampler_noisethreshold",
                     "twolevel_adaptivethreshold", default=0.01) or 0.01
    c.adaptive_threshold = max(0.004, min(0.05, thr))
    c.samples = settings.max_samples
    c.use_denoising = True
    try:
        c.denoiser = "OPENIMAGEDENOISE"
    except TypeError:
        pass
    c.caustics_reflective = True
    c.caustics_refractive = True
    c.max_bounces = 16
    c.glossy_bounces = 8
    c.transmission_bounces = 16
    c.transparent_max_bounces = 16
    # GPU varsa kullan
    try:
        prefs = bpy.context.preferences.addons["cycles"].preferences
        if prefs.compute_device_type not in ("NONE", ""):
            c.device = "GPU"
    except Exception:
        pass

    # Renk yönetimi
    vs = scene.view_settings
    tonemap = settings.view_transform
    if tonemap == "AUTO":
        tonemap = "Standard"
        if "corona" in rcls:
            hc = rp.num("colormap_highlightcompression", default=1.0)
            if hc > 1.0 or rp.num("colormap_filmichighlights", default=0.0) > 0:
                tonemap = "AgX"
        else:
            cm = rp.int("colormapping_type", default=6)
            burn = rp.num("colormapping_burnvalue", default=1.0)
            if cm not in (0, 4, 6) or (cm == 6 and burn < 1.0):
                tonemap = "AgX"
    try:
        vs.view_transform = tonemap
    except TypeError:
        report.warn("Görünüm dönüşümü '%s' yok, AgX kullanıldı" % tonemap)
        try:
            vs.view_transform = "AgX"
        except TypeError:
            pass
        tonemap = vs.view_transform
    vs.exposure = exposure_stops + settings.exposure_offset
    report.info("Render: %dx%d, adaptive %.3f, görünüm %s, pozlama %.2f stop"
                % (r.resolution_x, r.resolution_y, c.adaptive_threshold, tonemap, vs.exposure))
