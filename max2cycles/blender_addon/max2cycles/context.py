# -*- coding: utf-8 -*-
"""Materyal dönüşüm bağlamı: tek bir Blender materyalinin node ağacı kurulurken
paylaşılan durum (önbellek, UV isimleri, raporlama) ve yuva (slot) yardımcıları."""

import math
import os

import bpy

from . import colors
from .nodes import NodeBuilder, is_sock, as_color, as_float


class MapOut(object):
    """Bir map'in Blender karşılığı.

    color : renk değeri (sabit ya da soket)
    alpha : alfa değeri
    mono_alpha : skaler yuvalarda alfa mı kullanılmalı (Max 'Mono Output = Alpha')
    normal : normal-map / yuvarlak kenar gibi map'lerde hazır normal vektörü
    """

    def __init__(self, color, alpha=1.0, mono_alpha=False, normal=None):
        self.color = color
        self.alpha = alpha
        self.mono_alpha = mono_alpha
        self.normal = normal


class ShaderOut(object):
    """Bir materyalin Blender karşılığı (yüzey + isteğe bağlı hacim / yer değiştirme)."""

    def __init__(self, surface, volume=None, displacement=None):
        self.surface = surface
        self.volume = volume
        self.displacement = displacement
        self.flags = set()           # örn. "shadow_catcher", "holdout"
        self.coverage = None         # flakes gibi kısmi katmanlar: karışımda kapsama maskesi


class Settings(object):
    def __init__(self, **kw):
        self.bump_distance = 0.01            # m, Bump node 'Distance'
        self.fog_mode = "AUTO"               # AUTO | VOLUME | TINT | OFF
        self.glass_thickness = 0.004         # m, açık/ince camlarda sis tonu için
        self.use_displacement = True
        self.displacement_subdiv = 3
        self.flake_min_cell = 2e-5           # m
        self.colors_srgb = True
        self.env_rotation_offset = 90.0      # derece (Max küresel ortam merkezi -> Blender)
        self.light_multiplier = 1.0
        self.exposure_offset = 0.0
        self.view_transform = "AUTO"
        self.max_samples = 1024
        self.import_geometry = True
        self.import_lights = True
        self.import_cameras = True
        self.import_world = True
        self.setup_render = True
        self.convert_unused = False
        self.pack_images = False
        self.fbx_importer = "AUTO"
        for k, v in kw.items():
            setattr(self, k, v)


class Ctx(object):

    MAX_DEPTH = 40

    def __init__(self, pkg, tree, report, settings, images, mtl_name="", uv_names=None,
                 closed_mesh=None):
        self.pkg = pkg
        self.nb = NodeBuilder(tree, report)
        self.report = report
        self.s = settings
        self.images = images              # paylaşılan resim önbelleği: (yol, renk uzayı) -> Image
        self.mtl_name = mtl_name
        self.uv_names = uv_names or {}    # Max kanal -> Blender UV katman adı
        self.closed_mesh = closed_mesh    # bu materyali kullanan mesh'ler kapalı mı (None = bilinmiyor)
        self.cache = {}
        self.stack = []
        self.override = None              # triplanar vb. için vektör geçersiz kılma
        self.bump_strength = 1.0
        self._texcoord = None
        self._geometry = None

    @property
    def u2m(self):
        return self.pkg.units_to_m

    # ------------------------------------------------------------ ortak giriş node'ları
    def texcoord(self):
        if self._texcoord is None:
            self._texcoord = self.nb.node("ShaderNodeTexCoord")
        return self._texcoord

    def geometry(self):
        if self._geometry is None:
            self._geometry = self.nb.node("ShaderNodeNewGeometry")
        return self._geometry

    def uv_socket(self, channel):
        channel = int(channel or 1)
        if channel <= 1 and channel not in self.uv_names:
            return self.texcoord().outputs["UV"]
        name = self.uv_names.get(channel)
        if not name:
            name = "UVChannel_%d" % channel
            self.report.approximate("UV kanalı %d bulunamadı -> varsayılan" % channel)
        n = self.nb.node("ShaderNodeUVMap", label="UV %d" % channel)
        n.uv_map = name
        return n.outputs["UV"]

    # ------------------------------------------------------------ map dönüşümü
    def map(self, mid, purpose="color"):
        """mid: map düğüm id'si. purpose: color | data | bump | normal"""
        if not mid:
            return None
        key = (mid, purpose, id(self.override) if self.override else 0, round(self.bump_strength, 4))
        if key in self.cache:
            return self.cache[key]
        rec = self.pkg.node(mid)
        if rec is None:
            return None
        if mid in self.stack or len(self.stack) > self.MAX_DEPTH:
            self.report.warn("Döngüsel map referansı: %s" % rec.get("name"))
            return None
        self.stack.append(mid)
        try:
            from . import textures
            out = textures.convert_map(self, rec, purpose)
        finally:
            self.stack.pop()
        self.cache[key] = out
        return out

    def material(self, mid):
        if not mid:
            return None
        rec = self.pkg.node(mid)
        if rec is None:
            return None
        key = ("mtl", mid)
        if key in self.cache:
            return self.cache[key]
        if mid in self.stack or len(self.stack) > self.MAX_DEPTH:
            self.report.warn("Döngüsel materyal referansı: %s" % rec.get("name"))
            return None
        self.stack.append(mid)
        try:
            from . import materials
            out = materials.convert_material(self, rec)
        finally:
            self.stack.pop()
        self.cache[key] = out
        return out

    # ------------------------------------------------------------ resimler
    def colorspace_names(self):
        if not hasattr(self, "_csn"):
            try:
                items = [i.identifier for i in bpy.types.ColorManagedInputColorspaceSettings
                         .bl_rna.properties["name"].enum_items]
            except Exception:
                items = []
            def pick(*cands):
                for c in cands:
                    if c in items:
                        return c
                return cands[0]
            self._csn = {
                "srgb": pick("sRGB", "sRGB EOTF", "srgb_tx"),
                "data": pick("Non-Color", "Raw", "Generic Data"),
                "linear": pick("Linear Rec.709", "Linear", "Linear Rec.709 (sRGB)", "scene_linear"),
            }
        return self._csn

    def image(self, asset, colorspace):
        path = self.pkg.abspath(asset.get("path"))
        if not path:
            return None
        cs = self.colorspace_names()[colorspace]
        key = (path, cs)
        if key in self.images:
            return self.images[key]
        img = None
        try:
            if asset.get("udim") or "<UDIM>" in path:
                folder, pattern = os.path.split(path)
                pre, _, post = pattern.partition("<UDIM>")
                tiles = sorted(f for f in (os.listdir(folder) if os.path.isdir(folder) else [])
                               if f.startswith(pre) and f.endswith(post)
                               and f[len(pre):len(f) - len(post)].isdigit())
                if tiles:
                    img = bpy.data.images.load(os.path.join(folder, tiles[0]), check_existing=False)
                    img.source = "TILED"
                    img.filepath = path
            elif os.path.isfile(path):
                img = bpy.data.images.load(path, check_existing=False)
        except RuntimeError as e:
            self.report.warn("Resim yüklenemedi %s: %s" % (path, e))
            img = None
        if img is None:
            self.report.warn("Eksik doku: %s" % asset.get("orig") or path)
            self.report.count("eksik doku")
            self.images[key] = None
            return None
        try:
            img.colorspace_settings.name = cs
        except TypeError:
            pass
        if colorspace == "data":
            img.alpha_mode = "CHANNEL_PACKED"
        self.images[key] = img
        self.report.count("yüklenen resim")
        return img


# ---------------------------------------------------------------- yuva (slot) yardımcıları

def slot_color(ctx, p, color_keys, map_keys=(), on_keys=(), amount_keys=(), amount_scale=1.0,
               default=(0.5, 0.5, 0.5), purpose="color", level_keys=()):
    """Max'in "renk + map + map açık + map miktarı" kalıbı -> tek değer."""
    base = p.color(*color_keys, default=default) if color_keys else default
    if base is None:
        base = default
    if level_keys:
        base = tuple(c * p.num(*level_keys, default=1.0) for c in base)
    mid = p.ref(*map_keys) if map_keys else None
    if mid and (not on_keys or p.bool(*on_keys, default=True)):
        amt = (p.num(*amount_keys, default=amount_scale) / amount_scale) if amount_keys else 1.0
        mo = ctx.map(mid, purpose)
        if mo is not None and amt != 0.0:
            col = mo.color
            if level_keys:
                col = ctx.nb.scale_color(col, p.num(*level_keys, default=1.0))
            return ctx.nb.mix(min(1.0, amt), base, col)
    return base


def map_scalar(ctx, mo):
    if mo is None:
        return None
    if mo.mono_alpha:
        return mo.alpha
    return ctx.nb.to_bw(mo.color)


def slot_float(ctx, p, value_keys, map_keys=(), on_keys=(), amount_keys=(), amount_scale=1.0,
               default=0.0, purpose="data", transform=None):
    """Skaler yuva. transform: map değerine uygulanacak fonksiyon (örn. glossiness -> roughness)
    sabit değer için de aynı fonksiyon kullanılır."""
    base = p.num(*value_keys, default=default) if value_keys else default
    mid = p.ref(*map_keys) if map_keys else None
    val = base
    if mid and (not on_keys or p.bool(*on_keys, default=True)):
        amt = (p.num(*amount_keys, default=amount_scale) / amount_scale) if amount_keys else 1.0
        mo = ctx.map(mid, purpose)
        if mo is not None and amt != 0.0:
            m = map_scalar(ctx, mo)
            if amt >= 1.0:
                val = m
            else:
                val = ctx.nb.math("ADD", ctx.nb.math("MULTIPLY", base, 1.0 - amt),
                                  ctx.nb.math("MULTIPLY", m, amt))
    if transform is not None:
        val = transform(val)
    return val


def bump_slot(ctx, p, map_keys, on_keys=(), amount_keys=(), amount_scale=1.0, default_amount=1.0,
              normal_in=None):
    """Bump / normal yuvası -> normal soketi (ya da normal_in / None)."""
    mid = p.ref(*map_keys)
    if not mid or (on_keys and not p.bool(*on_keys, default=True)):
        return normal_in
    amt = (p.num(*amount_keys, default=default_amount * amount_scale) / amount_scale) \
        if amount_keys else default_amount
    if amt == 0.0:
        return normal_in
    return bump_from_map(ctx, mid, amt, normal_in)


def bump_from_map(ctx, mid, amount, normal_in=None):
    old = ctx.bump_strength
    ctx.bump_strength = abs(amount)
    try:
        mo = ctx.map(mid, "bump")
    finally:
        ctx.bump_strength = old
    if mo is None:
        return normal_in
    nb = ctx.nb
    if mo.normal is not None:
        return mo.normal
    b = nb.node("ShaderNodeBump", label="Bump")
    b.invert = amount < 0
    nb.set(b, "Strength", min(1.0, abs(amount)))
    nb.set(b, "Distance", ctx.s.bump_distance * max(1.0, abs(amount)))
    nb.set(b, "Height", map_scalar(ctx, mo))
    if normal_in is not None:
        nb.set(b, "Normal", normal_in)
    return nb.out(b, "Normal")


def gloss_to_rough(ctx, v, use_roughness=False):
    """V-Ray/Corona glossiness -> GGX roughness. İki motorda da GGX alpha = (1-g)^2,
    Blender'da alpha = r^2 olduğundan r = 1 - g birebir karşılıktır."""
    if use_roughness:
        return v
    return ctx.nb.invert(v)


def deg2rad(d):
    return math.radians(float(d))
