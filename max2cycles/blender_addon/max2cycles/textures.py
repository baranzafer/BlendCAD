# -*- coding: utf-8 -*-
"""3ds Max / V-Ray / Corona map'lerinin Cycles node karşılıkları."""

import math
import os

from .context import MapOut, map_scalar, slot_color, slot_float
from .nodes import is_sock, as_color, as_float

HDR_EXT = {".exr", ".hdr", ".hdri", ".tx"}

MAPS = {}


def register(*classes):
    def deco(fn):
        for c in classes:
            MAPS[c.lower()] = fn
        return fn
    return deco


def convert_map(ctx, rec, purpose):
    cls = (rec.get("class") or "").lower()
    fn = MAPS.get(cls)
    from .package import Props
    p = Props(ctx.pkg, rec.get("props"))
    if fn is None:
        ctx.report.unsupported_class(rec.get("class"))
        return generic_map(ctx, p, rec, purpose)
    try:
        out = fn(ctx, p, rec, purpose)
    except Exception as e:  # tek map tüm materyali bozmasın
        import traceback
        traceback.print_exc()
        ctx.report.warn("%s (%s) çevrilemedi: %s" % (rec.get("name"), rec.get("class"), e))
        out = generic_map(ctx, p, rec, purpose)
    ctx.report.count("map: " + str(rec.get("class")))
    return out


# =====================================================================  UV / mapping

def _uv_params(p):
    """Bitmap / VRayBitmap / CoronaBitmap UV parametrelerini ortak biçime getirir."""
    c = p.obj("coords") or p
    res = {
        "channel": c.int("mapchannel", "map_channel", "uvwchannel", default=1),
        "u_off": c.num("u_offset", default=0.0), "v_off": c.num("v_offset", default=0.0),
        "u_tile": c.num("u_tiling", default=1.0), "v_tile": c.num("v_tiling", default=1.0),
        "angle": c.num("w_angle", "wangle", default=0.0),
        "u_wrap": c.bool("u_tile", default=True), "v_wrap": c.bool("v_tile", default=True),
        "u_mirror": c.bool("u_mirror", default=False), "v_mirror": c.bool("v_mirror", default=False),
        "real_world": c.bool("realworldscale", default=False),
        "rw_w": c.num("realworldwidth", default=1.0), "rw_h": c.num("realworldheight", default=1.0),
        "mapping": c.int("mapping", default=0),          # 0 = explicit UVW
        "mapping_type": c.int("mappingtype", default=0),  # 0 = texture, 1 = environment
    }
    # CoronaBitmap / bazı V-Ray map'leri: uvwOffset / uvwScale
    off = p.vec("uvwoffset")
    scl = p.vec("uvwscale")
    if off:
        res["u_off"], res["v_off"] = off[0], off[1]
    if scl:
        res["u_tile"], res["v_tile"] = scl[0], scl[1]
    if p.has("uvwangle"):
        a = p.vec("uvwangle")
        res["angle"] = a[2] if a else p.num("uvwangle")
    if p.has("tilingu", "tilingv"):
        res["u_wrap"] = p.int("tilingu", default=1) != 0
        res["v_wrap"] = p.int("tilingv", default=1) != 0
    if p.has("realworldscale") and c is not p:
        res["real_world"] = p.bool("realworldscale")
    return res


def uv_vector(ctx, p):
    """Bitmap için vektör soketi (None = varsayılan UV)."""
    if ctx.override is not None:
        return ctx.override["vector"]
    u = _uv_params(p)
    nb = ctx.nb
    tu, tv = u["u_tile"], u["v_tile"]
    ou, ov = u["u_off"], u["v_off"]
    if u["real_world"]:
        tu = 1.0 / u["rw_w"] if u["rw_w"] else 1.0
        tv = 1.0 / u["rw_h"] if u["rw_h"] else 1.0
    if u["mapping"] not in (0,):
        ctx.report.approximate("Bitmap 'planar/vertex color' eşlemesi -> UV")
    identity = (tu == 1.0 and tv == 1.0 and ou == 0.0 and ov == 0.0 and u["angle"] == 0.0)
    src = None
    if u["channel"] != 1 or not identity:
        src = ctx.uv_socket(u["channel"])
    if identity:
        return src
    # out = R*S*(uv - 0.5) + 0.5 + offset  (Max: döndürme ve döşeme doku merkezine göre)
    th = -math.radians(u["angle"])
    cs, sn = math.cos(th), math.sin(th)
    # R*S*(0.5,0.5)
    sx, sy = 0.5 * tu, 0.5 * tv
    rx, ry = cs * sx - sn * sy, sn * sx + cs * sy
    m = nb.node("ShaderNodeMapping", label="Max UVW", vector_type="POINT")
    nb.link(src, m.inputs["Vector"])
    m.inputs["Location"].default_value = (0.5 + ou - rx, 0.5 + ov - ry, 0.0)
    m.inputs["Rotation"].default_value = (0.0, 0.0, th)
    m.inputs["Scale"].default_value = (tu, tv, 1.0)
    return m.outputs["Vector"]


def _extension(p):
    u = _uv_params(p)
    if u["u_mirror"] or u["v_mirror"]:
        return "MIRROR"
    if not u["u_wrap"] and not u["v_wrap"]:
        return "CLIP"
    return "REPEAT"


def apply_output(ctx, col, out_props, alpha=None):
    """Max 'Output' alt nesnesi: RGB Level, RGB Offset, Output Amount, Invert."""
    if out_props is None:
        return col
    nb = ctx.nb
    level = out_props.num("rgb_level", default=1.0)
    offset = out_props.num("rgb_offset", default=0.0)
    amount = out_props.num("output_amount", default=1.0)
    if out_props.bool("invert", default=False):
        col = nb.invert_color(col)
    if level != 1.0:
        col = nb.scale_color(col, level)
    if offset != 0.0:
        col = nb.mix(1.0, col, (offset,) * 3, blend="ADD")
    if amount != 1.0:
        col = nb.scale_color(col, amount)
    if out_props.bool("clamp", default=False):
        col = nb.mix(0.0, col, col, clamp=True) if is_sock(col) else col
    return col


# =====================================================================  bitmap'ler

def _colorspace_for(ctx, p, rec, purpose, path):
    if purpose in ("data", "bump", "normal"):
        return "data"
    ext = os.path.splitext(path or "")[1].lower()
    cls = (rec.get("class") or "").lower()
    if cls in ("vraybitmap", "vrayhdri"):
        cs = p.int("color_space", default=3)
        if cs == 0:
            return "linear"
        if cs in (1, 2):
            return "srgb"
        g = p.num("gamma", default=1.0)
        if ext not in HDR_EXT and abs(g - 1.0) < 1e-3 and p.has("gamma") and cs != 3:
            return "linear"
    if cls == "coronabitmap":
        g = p.num("gamma", default=-1.0)
        if g > 0 and abs(g - 1.0) < 1e-3 and ext not in HDR_EXT:
            return "linear"
    if cls == "bitmaptexture":
        g = (rec.get("extra") or {}).get("gamma")
        if g is not None and abs(float(g) - 1.0) < 1e-3 and ext not in HDR_EXT:
            return "linear"
    if ext in HDR_EXT:
        return "linear"
    return "srgb"


def image_node(ctx, p, rec, purpose, asset, vector=None):
    nb = ctx.nb
    cs = _colorspace_for(ctx, p, rec, purpose, asset.get("path"))
    img = ctx.image(asset, cs)
    if img is None:
        return None
    t = nb.node("ShaderNodeTexImage", label=rec.get("name") or None)
    t.image = img
    t.extension = _extension(p)
    filt = p.int("filtering", "filtertype", default=0)
    t.interpolation = "Closest" if filt == 2 and (rec.get("class") or "").lower() == "bitmaptexture" \
        else ("Cubic" if purpose in ("bump",) else "Linear")
    if ctx.override is not None:
        t.projection = "BOX"
        t.projection_blend = ctx.override.get("blend", 0.2)
        vector = ctx.override["vector"]
    elif vector is None:
        vector = uv_vector(ctx, p)
    if vector is not None:
        nb.link(vector, t.inputs["Vector"])
    return t


@register("Bitmaptexture", "VRayBitmap", "VRayHDRI", "CoronaBitmap", "VRayImageFile")
def conv_bitmap(ctx, p, rec, purpose):
    asset = p.asset("filename", "hdrimapname", "bitmapname", "file", "filename_") or p.first_asset()
    if not asset or not asset.get("path"):
        ctx.report.warn("Bitmap dosyası yok: %s" % rec.get("name"))
        return MapOut((0.5, 0.5, 0.5))
    t = image_node(ctx, p, rec, purpose, asset)
    if t is None:
        return MapOut((0.5, 0.5, 0.5))
    nb = ctx.nb
    col = t.outputs["Color"]
    alpha = t.outputs["Alpha"]
    cls = (rec.get("class") or "").lower()
    # Çarpanlar
    mult = 1.0
    if cls in ("vraybitmap", "vrayhdri"):
        mult = p.num("multiplier", default=1.0) * p.num("rendermultiplier", "render_multiplier",
                                                         default=1.0)
        if p.bool("invert", default=False):
            col = nb.invert_color(col)
    elif cls == "coronabitmap":
        mult = p.num("brightness", "multiplier", default=1.0)
        if p.bool("invert", default=False):
            col = nb.invert_color(col)
    if mult != 1.0:
        col = nb.scale_color(col, mult)
    col = apply_output(ctx, col, p.obj("output"))
    mono_alpha = p.int("monooutput", default=0) == 1
    if p.int("alphasource", default=0) == 2:
        alpha = 1.0
    if p.int("rgboutput", default=0) == 1:           # RGB çıkışı = alfa
        col = alpha
    return MapOut(col, alpha, mono_alpha)


@register("OSLMap")
def conv_osl(ctx, p, rec, purpose):
    path = ((rec.get("extra") or {}).get("oslpath") or "").lower()
    asset = p.first_asset()
    if asset and asset.get("path"):
        # Uber Bitmap / Bitmap Lookup vb.
        t = image_node(ctx, p, rec, purpose, asset)
        if t is not None:
            scale = p.num("scale", default=1.0)
            if scale not in (0.0, 1.0) and ctx.override is None:
                m = ctx.nb.node("ShaderNodeMapping", vector_type="POINT")
                ctx.nb.link(ctx.texcoord().outputs["UV"], m.inputs["Vector"])
                m.inputs["Scale"].default_value = (1.0 / scale, 1.0 / scale, 1.0)
                ctx.nb.link(m.outputs["Vector"], t.inputs["Vector"])
            return MapOut(t.outputs["Color"], t.outputs["Alpha"])
    ctx.report.unsupported_class("OSLMap:" + os.path.basename(path))
    return generic_map(ctx, p, rec, purpose)


# =====================================================================  sabit renkler

@register("VRayColor")
def conv_vraycolor(ctx, p, rec, purpose):
    c = p.color("color", default=(0.5, 0.5, 0.5))
    if p.has("red", "green", "blue") and not p.has("color"):
        c = (p.num("red"), p.num("green"), p.num("blue"))
    m = p.num("rgb_multiplier", default=1.0)
    g = p.num("gamma_correction", "gamma", default=1.0)
    if g and g != 1.0:
        c = tuple(max(0.0, x) ** (1.0 / g) for x in c)
    return MapOut(tuple(x * m for x in c), p.num("alpha", default=1.0))


@register("CoronaColor")
def conv_coronacolor(ctx, p, rec, purpose):
    from . import colors
    method = p.int("method", default=0)
    if method == 2 or (p.has("temperature") and method == 2):
        c = colors.kelvin_to_rgb(p.num("temperature", default=6500))
    elif method == 1 and p.has("colorhdr"):
        c = p.color("colorhdr")
    else:
        c = p.color("color", default=(0.5, 0.5, 0.5))
    m = p.num("multiplier", default=1.0)
    return MapOut(tuple(x * m for x in c))


# =====================================================================  falloff / fresnel

@register("Falloff")
def conv_falloff(ctx, p, rec, purpose):
    nb = ctx.nb
    c1 = slot_color(ctx, p, ("color1",), ("map1",), ("map1on",), ("map1amount",), 100.0,
                    default=(0, 0, 0), purpose=purpose)
    c2 = slot_color(ctx, p, ("color2",), ("map2",), ("map2on",), ("map2amount",), 100.0,
                    default=(1, 1, 1), purpose=purpose)
    typ = p.int("type", default=0)
    if typ == 2:
        f = nb.node("ShaderNodeFresnel")
        nb.set(f, "IOR", p.num("ior", default=1.6))
        fac = f.outputs[0]
    else:
        lw = nb.node("ShaderNodeLayerWeight")
        nb.set(lw, "Blend", 0.5)
        fac = nb.out(lw, "Facing")
        if typ not in (0, 1):
            ctx.report.approximate("Falloff tipi %d -> Facing" % typ)
    return MapOut(nb.mix(fac, c1, c2))


@register("VRayFresnel", "CoronaFresnel")
def conv_vrayfresnel(ctx, p, rec, purpose):
    nb = ctx.nb
    f = nb.node("ShaderNodeFresnel")
    nb.set(f, "IOR", p.num("ior", "fresnel_ior", default=1.6))
    c1 = slot_color(ctx, p, ("white_color", "front_color", "colorperpendicular"),
                    ("texmap_white", "texmap_front"), default=(0, 0, 0), purpose=purpose)
    c2 = slot_color(ctx, p, ("black_color", "side_color", "colorparallel"),
                    ("texmap_black", "texmap_side"), default=(1, 1, 1), purpose=purpose)
    return MapOut(nb.mix(f.outputs[0], c1, c2))


# =====================================================================  karışımlar

def _amount01(v):
    return v / 100.0 if v > 1.0 else v


@register("Mix")
def conv_mix(ctx, p, rec, purpose):
    nb = ctx.nb
    c1 = slot_color(ctx, p, ("color1",), ("map1",), ("map1enabled",), purpose=purpose, default=(0, 0, 0))
    c2 = slot_color(ctx, p, ("color2",), ("map2",), ("map2enabled",), purpose=purpose, default=(1, 1, 1))
    fac = _amount01(p.num("mixamount", default=0.0))
    mid = p.ref("mask")
    if mid and p.bool("maskenabled", default=True):
        mo = ctx.map(mid, "data")
        if mo is not None:
            fac = map_scalar(ctx, mo)
    if p.bool("usecurve", default=False):
        fac = nb.map_range(fac, p.num("lower", default=0.3), p.num("upper", default=0.7), 0.0, 1.0)
    return MapOut(nb.mix(fac, c1, c2))


@register("CoronaMix")
def conv_coronamix(ctx, p, rec, purpose):
    nb = ctx.nb
    top = slot_color(ctx, p, ("colortop",), ("texmaptop",), ("texmaptopon",), purpose=purpose,
                     default=(1, 1, 1))
    bot = slot_color(ctx, p, ("colorbottom",), ("texmapbottom",), ("texmapbottomon",),
                     purpose=purpose, default=(0, 0, 0))
    fac = slot_float(ctx, p, ("mixamount",), ("texmapmix",), ("texmapmixon",), default=0.5)
    op = p.int("mixoperation", "operation", default=7)
    ops = {0: "ADD", 1: "SUBTRACT", 2: "MULTIPLY", 3: "DIVIDE", 4: "DARKEN", 5: "LIGHTEN",
           7: "MIX", 8: "DIFFERENCE"}
    blend = ops.get(op)
    if blend is None:
        ctx.report.approximate("CoronaMix işlemi %d -> Mix" % op)
        blend = "MIX"
    if blend == "MIX":
        return MapOut(nb.mix(fac, bot, top))
    return MapOut(nb.mix(1.0, bot, top, blend=blend))


@register("RGB_Multiply")
def conv_rgbmul(ctx, p, rec, purpose):
    c1 = slot_color(ctx, p, ("color1",), ("map1",), ("map1enabled",), purpose=purpose, default=(1, 1, 1))
    c2 = slot_color(ctx, p, ("color2",), ("map2",), ("map2enabled",), purpose=purpose, default=(1, 1, 1))
    return MapOut(ctx.nb.mul_color(c1, c2))


@register("VRayCompTex")
def conv_comptex(ctx, p, rec, purpose):
    nb = ctx.nb
    a = slot_color(ctx, p, ("color_a",), ("sourcea",), purpose=purpose, default=(0, 0, 0))
    b = slot_color(ctx, p, ("color_b",), ("sourceb",), purpose=purpose, default=(0, 0, 0))
    ops = {0: "ADD", 1: "SUBTRACT", 2: "DIFFERENCE", 3: "MULTIPLY", 4: "DIVIDE", 5: "DARKEN",
           6: "LIGHTEN"}
    return MapOut(nb.mix(1.0, a, b, blend=ops.get(p.int("operator", default=0), "ADD")))


COMPOSITE_BLEND = {
    0: "MIX", 1: "MIX", 2: "ADD", 3: "SUBTRACT", 4: "DARKEN", 5: "MULTIPLY", 6: "BURN",
    7: "LINEAR_LIGHT", 8: "LIGHTEN", 9: "SCREEN", 10: "DODGE", 11: "ADD", 14: "OVERLAY",
    15: "SOFT_LIGHT", 16: "LINEAR_LIGHT", 19: "DIFFERENCE", 20: "EXCLUSION", 21: "HUE",
    22: "SATURATION", 23: "COLOR", 24: "VALUE",
}


@register("CompositeTexturemap", "CompositeMap")
def conv_composite(ctx, p, rec, purpose):
    nb = ctx.nb
    maps = p.arr("maplist")
    masks = p.arr("mask")
    modes = p.arr("blendmode")
    opac = p.arr("opacity")
    en = p.arr("mapenabled")
    men = p.arr("maskenabled")
    res = None
    for i, m in enumerate(maps):
        if not (isinstance(m, dict) and m.get("t") == "ref"):
            continue
        if i < len(en) and en[i] is False:
            continue
        mo = ctx.map(m["id"], purpose)
        if mo is None:
            continue
        o = (opac[i] if i < len(opac) and isinstance(opac[i], (int, float)) else 100.0) / 100.0
        fac = nb.math("MULTIPLY", mo.alpha, o) if is_sock(mo.alpha) else o * as_float(mo.alpha)
        if i < len(masks) and isinstance(masks[i], dict) and masks[i].get("t") == "ref" \
                and (i >= len(men) or men[i] is not False):
            mk = ctx.map(masks[i]["id"], "data")
            if mk is not None:
                fac = nb.math("MULTIPLY", fac, map_scalar(ctx, mk))
        if res is None:
            res = mo.color
            continue
        mode = modes[i] if i < len(modes) and isinstance(modes[i], (int, float)) else 0
        blend = COMPOSITE_BLEND.get(int(mode))
        if blend is None:
            ctx.report.approximate("Composite karışım modu %d" % mode)
            blend = "MIX"
        res = nb.mix(fac, res, mo.color, blend=blend)
    return MapOut(res if res is not None else (0, 0, 0))


@register("VRayMultiSubTex", "CoronaMultiMap", "MultiTile")
def conv_multisub(ctx, p, rec, purpose):
    nb = ctx.nb
    items = p.arr("texmap", "texmaps", "items", "maps")
    cols = p.arr("texmap_color", "colors")
    vals = []
    for i, m in enumerate(items):
        if isinstance(m, dict) and m.get("t") == "ref":
            mo = ctx.map(m["id"], purpose)
            if mo is not None:
                vals.append(mo.color)
                continue
        if i < len(cols) and isinstance(cols[i], dict):
            vals.append(tuple(x / 255.0 for x in cols[i]["v"][:3]))
    if not vals:
        return generic_map(ctx, p, rec, purpose)
    if len(vals) == 1:
        return MapOut(vals[0])
    mode = p.int("id_gen_for", "mode", default=0)
    ctx.report.approximate("%s: mod %d -> nesne başına rastgele seçim" % (rec.get("class"), mode))
    oi = nb.node("ShaderNodeObjectInfo")
    idx = nb.math("FLOOR", nb.math("MULTIPLY", nb.out(oi, "Random"), float(len(vals))))
    res = vals[0]
    for i in range(1, len(vals)):
        res = nb.mix(nb.math("GREATER_THAN", idx, i - 0.5), res, vals[i])
    return MapOut(res)


@register("Output", "VRayTexOutput")
def conv_output(ctx, p, rec, purpose):
    mid = p.ref("map1", "texmap")
    mo = ctx.map(mid, purpose) if mid else None
    col = mo.color if mo else (0.5, 0.5, 0.5)
    return MapOut(apply_output(ctx, col, p.obj("output")), mo.alpha if mo else 1.0)


@register("CoronaFrontBack", "VRayFrontBack")
def conv_frontback(ctx, p, rec, purpose):
    nb = ctx.nb
    f = slot_color(ctx, p, ("frontcolor",), ("fronttexmap", "front"), purpose=purpose, default=(1, 1, 1))
    b = slot_color(ctx, p, ("backcolor",), ("backtexmap", "back"), purpose=purpose, default=(0, 0, 0))
    return MapOut(nb.mix(nb.out(ctx.geometry(), "Backfacing"), f, b))


@register("CoronaUvwRandomizer", "VRayUVWRandomizer", "CoronaTileMap", "MapOutputSelector")
def conv_passthrough(ctx, p, rec, purpose):
    if (rec.get("class") or "").lower() != "mapoutputselector":
        ctx.report.approximate("%s -> giriş map'i aynen kullanıldı" % rec.get("class"))
    mid = p.ref("input", "inputtexmap", "texmap", "sourcemap", "map") or p.first_ref()
    mo = ctx.map(mid, purpose) if mid else None
    return mo or MapOut((0.5, 0.5, 0.5))


# =====================================================================  renk düzeltme

def _color_correct(ctx, col, hue=0.0, sat=0.0, bright=0.0, contrast=0.0, gamma=1.0,
                   tint=None, tint_amt=0.0, invert=False, exposure=0.0):
    nb = ctx.nb
    if invert:
        col = nb.invert_color(col)
    if hue or sat:
        n = nb.node("ShaderNodeHueSaturation")
        nb.set(n, "Hue", 0.5 + hue)
        nb.set(n, "Saturation", max(0.0, 1.0 + sat))
        nb.set(n, "Color", col)
        col = n.outputs[0]
    if tint is not None and tint_amt:
        col = nb.mix(tint_amt, col, nb.mul_color(col, tint))
    if bright or contrast:
        n = nb.node("ShaderNodeBrightContrast")
        nb.set(n, "Color", col)
        nb.set(n, "Bright", bright)
        nb.set(n, "Contrast", contrast)
        col = n.outputs[0]
    if exposure:
        col = nb.scale_color(col, 2.0 ** exposure)
    if gamma and abs(gamma - 1.0) > 1e-4:
        n = nb.node("ShaderNodeGamma")
        nb.set(n, "Color", col)
        nb.set(n, "Gamma", 1.0 / gamma)
        col = n.outputs[0]
    return col


@register("Color_Correction")
def conv_colorcorrection(ctx, p, rec, purpose):
    col = slot_color(ctx, p, ("color",), ("map",), purpose=purpose)
    col = _color_correct(ctx, col, hue=p.num("hueshift") / 360.0, sat=p.num("saturation") / 100.0,
                         bright=p.num("brightness") / 100.0, contrast=p.num("contrast") / 100.0,
                         gamma=p.num("gammargb", default=1.0) if p.int("lightnessmode") == 1 else 1.0,
                         tint=p.color("tint"), tint_amt=p.num("tintstrength") / 100.0,
                         exposure=p.num("exposure") if p.int("exposuremode") else 0.0)
    return MapOut(col)


@register("CoronaColorCorrect", "VRayColorCorrection", "VRayColorCorrect")
def conv_corona_cc(ctx, p, rec, purpose):
    col = slot_color(ctx, p, ("inputcolor", "color"), ("inputtexmap", "texmap_map", "texmap",
                                                       "input"), purpose=purpose)
    hue = p.num("hueshift", "hue_shift", "hue")
    hue = hue / 360.0 if abs(hue) > 1.0 else hue
    sat = p.num("saturation")
    sat = sat / 100.0 if abs(sat) > 1.0 else sat
    col = _color_correct(ctx, col, hue=hue, sat=sat,
                         bright=p.num("brightness") / (100.0 if abs(p.num("brightness")) > 1 else 1.0),
                         contrast=p.num("contrast") / (100.0 if abs(p.num("contrast")) > 1 else 1.0),
                         gamma=p.num("gamma", "gamma_correction", default=1.0),
                         tint=p.color("tint", "tintcolor", "tint_color"),
                         tint_amt=p.num("tintamount", "tintstrength", "tint_strength"),
                         invert=p.bool("invert"), exposure=p.num("exposure"))
    return MapOut(col)


# =====================================================================  prosedürel

@register("Noise")
def conv_noise(ctx, p, rec, purpose):
    nb = ctx.nb
    c1 = slot_color(ctx, p, ("color1",), ("map1",), ("map1enabled",), purpose=purpose, default=(0, 0, 0))
    c2 = slot_color(ctx, p, ("color2",), ("map2",), ("map2enabled",), purpose=purpose, default=(1, 1, 1))
    size_m = max(1e-5, p.num("size", default=25.0) * ctx.u2m)
    n = nb.node("ShaderNodeTexNoise", label="Noise")
    c = p.obj("coords")
    src = ctx.texcoord().outputs["Object"]
    if c is not None and c.int("coordtype", default=0) == 2:   # UVW
        src = ctx.uv_socket(c.int("mapchannel", default=1))
        size_m = max(1e-5, p.num("size", default=25.0))
    nb.link(src, n.inputs["Vector"])
    nb.set(n, "Scale", 1.0 / size_m)
    typ = p.int("type", default=0)
    nb.set(n, "Detail", 0.0 if typ == 0 else min(15.0, p.num("levels", default=3.0)))
    fac = n.outputs["Fac"]
    if typ == 2:
        fac = nb.math("ABSOLUTE", nb.math("MULTIPLY", nb.math("SUBTRACT", fac, 0.5), 2.0))
    lo, hi = p.num("thresholdlow", default=0.0), p.num("thresholdhigh", default=1.0)
    if lo != 0.0 or hi != 1.0:
        fac = nb.map_range(fac, lo, hi, 0.0, 1.0)
    return MapOut(nb.mix(fac, c1, c2))


@register("Checker")
def conv_checker(ctx, p, rec, purpose):
    nb = ctx.nb
    c1 = slot_color(ctx, p, ("color1",), ("map1",), ("map1enabled",), purpose=purpose, default=(0, 0, 0))
    c2 = slot_color(ctx, p, ("color2",), ("map2",), ("map2enabled",), purpose=purpose, default=(1, 1, 1))
    n = nb.node("ShaderNodeTexChecker")
    v = uv_vector(ctx, p) or ctx.texcoord().outputs["UV"]
    nb.link(v, n.inputs["Vector"])
    nb.set(n, "Scale", 2.0)
    nb.set(n, "Color1", c2)
    nb.set(n, "Color2", c1)
    return MapOut(n.outputs["Color"])


@register("Gradient", "Gradient_Ramp", "VRayGradient")
def conv_gradient(ctx, p, rec, purpose):
    nb = ctx.nb
    c1 = slot_color(ctx, p, ("color1",), ("map1",), ("map1enabled",), purpose=purpose, default=(0, 0, 0))
    c2 = slot_color(ctx, p, ("color2",), ("map2",), ("map2enabled",), purpose=purpose, default=(.5, .5, .5))
    c3 = slot_color(ctx, p, ("color3",), ("map3",), ("map3enabled",), purpose=purpose, default=(1, 1, 1))
    pos = p.num("color2pos", default=0.5)
    v = uv_vector(ctx, p) or ctx.texcoord().outputs["UV"]
    sep = nb.node("ShaderNodeSeparateXYZ")
    nb.link(v, sep.inputs[0])
    t = sep.outputs["Y"]
    if p.int("gradienttype", default=0) == 1:     # radyal
        d = nb.node("ShaderNodeVectorMath", operation="DISTANCE")
        nb.link(v, d.inputs[0])
        d.inputs[1].default_value = (0.5, 0.5, 0.0)
        t = nb.math("SUBTRACT", 1.0, nb.math("MULTIPLY", d.outputs["Value"], 2.0), clamp=True)
    if (rec.get("class") or "").lower() != "gradient":
        ctx.report.approximate("%s -> 3 renkli doğrusal gradyan" % rec.get("class"))
    lo = nb.map_range(t, 0.0, max(1e-4, pos), 0.0, 1.0)
    hi = nb.map_range(t, pos, 1.0, 0.0, 1.0)
    # Max Gradient: color1 üstte (V=1), color3 altta (V=0)
    return MapOut(nb.mix(hi, nb.mix(lo, c3, c2), c1))


@register("VRayDirt", "CoronaAO")
def conv_ao(ctx, p, rec, purpose):
    nb = ctx.nb
    corona = (rec.get("class") or "").lower() == "coronaao"
    occ = slot_color(ctx, p, ("coloroccluded", "occluded_color"), ("texmapoccluded",
                     "texmap_occluded_color"), purpose=purpose, default=(0, 0, 0))
    un = slot_color(ctx, p, ("colorunoccluded", "unoccluded_color"), ("texmapunoccluded",
                    "texmap_unoccluded_color"), purpose=purpose, default=(1, 1, 1))
    ao = nb.node("ShaderNodeAmbientOcclusion")
    ao.samples = 16
    ao.inside = p.bool("invert", "invert_normal", default=False)
    nb.set(ao, "Distance", max(1e-4, p.num("maxdistance", "radius", default=10.0) * ctx.u2m))
    ctx.report.approximate("%s -> Ambient Occlusion node" % rec.get("class"))
    return MapOut(nb.mix(nb.out(ao, "AO"), occ, un))


@register("CoronaTriplanar", "VRayTriplanarTex")
def conv_triplanar(ctx, p, rec, purpose):
    nb = ctx.nb
    mid = p.ref("texmapx", "texmap", "texture_x", "texture")
    if not mid:
        return MapOut((0.5, 0.5, 0.5))
    size = p.num("size", "scale", "mapsize", default=0.0)
    corona = (rec.get("class") or "").lower() == "coronatriplanar"
    if corona and p.has("scale") and not p.has("size"):
        # Corona: scale = doku tekrarı / sistem birimi
        scl = p.num("scale", default=1.0) / ctx.u2m
    else:
        scl = 1.0 / max(1e-5, (size or 1.0 / ctx.u2m) * ctx.u2m)
    space = p.int("space", default=0)
    src = ctx.texcoord().outputs["Object"] if space == 0 else nb.out(ctx.geometry(), "Position")
    m = nb.node("ShaderNodeMapping", vector_type="POINT", label="Triplanar")
    nb.link(src, m.inputs["Vector"])
    off = p.vec("offset", "frame_offset")
    if off:
        m.inputs["Location"].default_value = tuple(x * ctx.u2m * scl for x in off[:3])
    rot = p.vec("rotation", "texture_rotation")
    if rot:
        m.inputs["Rotation"].default_value = tuple(math.radians(x) for x in rot[:3])
    m.inputs["Scale"].default_value = (scl, scl, scl)
    if p.ref("texmapy", "texture_y") or p.ref("texmapz", "texture_z"):
        ctx.report.approximate("Triplanar: eksen başına ayrı map -> tek map")
    old = ctx.override
    ctx.override = {"vector": m.outputs["Vector"], "blend": min(1.0, max(0.0, p.num("blend", default=0.2)))}
    try:
        mo = ctx.map(mid, purpose)
    finally:
        ctx.override = old
    return mo or MapOut((0.5, 0.5, 0.5))


# =====================================================================  normal / bump

def _flip_normal_color(ctx, col, flip_r, flip_g, swap):
    if not (flip_r or flip_g or swap):
        return col
    nb = ctx.nb
    r, g, b = nb.separate(col)
    if swap:
        r, g = g, r
    if flip_r:
        r = nb.invert(r)
    if flip_g:
        g = nb.invert(g)
    c = nb.node("ShaderNodeCombineColor")
    nb.link(r, c.inputs[0])
    nb.link(g, c.inputs[1])
    nb.link(b, c.inputs[2])
    return c.outputs[0]


def _normal_map_node(ctx, col, strength, channel=1, space=0):
    nb = ctx.nb
    n = nb.node("ShaderNodeNormalMap")
    n.space = {0: "TANGENT", 1: "OBJECT", 3: "WORLD"}.get(space, "TANGENT")
    if channel and channel != 1 and channel in ctx.uv_names:
        n.uv_map = ctx.uv_names[channel]
    elif channel == 1 and 1 in ctx.uv_names:
        n.uv_map = ctx.uv_names[1]
    nb.set(n, "Strength", strength)
    nb.set(n, "Color", col)
    return nb.out(n, "Normal")


def _extra_bump(ctx, normal, mid, amount):
    if not mid or not amount:
        return normal
    from .context import bump_from_map
    return bump_from_map(ctx, mid, amount, normal)


@register("VRayNormalMap")
def conv_vraynormal(ctx, p, rec, purpose):
    nb = ctx.nb
    normal = None
    mid = p.ref("normal_map")
    if mid and p.bool("normal_map_on", default=True):
        mo = ctx.map(mid, "normal")
        if mo is not None:
            col = _flip_normal_color(ctx, mo.color, p.bool("flip_red"), p.bool("flip_green"),
                                     p.bool("swap_red_and_green", "swap_red_green"))
            strength = p.num("normal_map_multiplier", default=1.0) * ctx.bump_strength
            normal = _normal_map_node(ctx, col, strength, p.int("map_channel", default=1),
                                      p.int("normal_map_type", default=0))
    if p.bool("bump_map_on", default=True):
        normal = _extra_bump(ctx, normal, p.ref("bump_map"), p.num("bump_map_multiplier", default=1.0))
    return MapOut((0.5, 0.5, 1.0), normal=normal)


@register("CoronaNormal")
def conv_coronanormal(ctx, p, rec, purpose):
    normal = None
    mid = p.ref("normalmap")
    if mid:
        mo = ctx.map(mid, "normal")
        if mo is not None:
            col = _flip_normal_color(ctx, mo.color, p.bool("flipred"), p.bool("flipgreen"),
                                     p.bool("swapredgreen"))
            normal = _normal_map_node(ctx, col, p.num("multiplier", default=1.0) * ctx.bump_strength,
                                      p.int("mapchannel", default=1))
    normal = _extra_bump(ctx, normal, p.ref("additionalbump"),
                         p.num("additionalbumpstrength", default=1.0))
    return MapOut((0.5, 0.5, 1.0), normal=normal)


@register("Normal_Bump")
def conv_normalbump(ctx, p, rec, purpose):
    normal = None
    mid = p.ref("normal_map")
    if mid and p.bool("map1on", default=True):
        mo = ctx.map(mid, "normal")
        if mo is not None:
            col = _flip_normal_color(ctx, mo.color, p.bool("flipred"), p.bool("flipgreen"),
                                     p.bool("swap_rg"))
            normal = _normal_map_node(ctx, col, p.num("mult_spin", default=1.0) * ctx.bump_strength,
                                      1, p.int("method", default=0))
    if p.bool("map2on", default=True):
        normal = _extra_bump(ctx, normal, p.ref("bump_map"), p.num("bump_spin", default=1.0))
    return MapOut((0.5, 0.5, 1.0), normal=normal)


@register("CoronaRoundEdges")
def conv_roundedges(ctx, p, rec, purpose):
    nb = ctx.nb
    b = nb.node("ShaderNodeBevel", label="Round Edges")
    b.samples = 8
    nb.set(b, "Radius", max(1e-5, p.num("radius", default=0.5) * ctx.u2m))
    normal = nb.out(b, "Normal")
    normal = _extra_bump(ctx, normal, p.ref("additionalbump", "texmapadditionalbump"),
                         p.num("additionalbumpstrength", default=1.0))
    return MapOut((0.5, 0.5, 1.0), normal=normal)


@register("VRayEdgesTex")
def conv_vrayedges(ctx, p, rec, purpose):
    nb = ctx.nb
    if purpose == "bump":
        b = nb.node("ShaderNodeBevel", label="Rounded corners")
        b.samples = 8
        nb.set(b, "Radius", max(1e-5, p.num("radius", "width", "worldwidth", default=0.5) * ctx.u2m))
        return MapOut((0.5, 0.5, 1.0), normal=nb.out(b, "Normal"))
    w = nb.node("ShaderNodeWireframe")
    w.use_pixel_size = p.int("widthtype", default=0) == 1
    nb.set(w, "Size", p.num("pixelwidth" if w.use_pixel_size else "worldwidth", default=1.0)
           * (1.0 if w.use_pixel_size else ctx.u2m))
    col = p.color("edgescolor", "edges_color", default=(1, 1, 1))
    return MapOut(nb.mix(w.outputs[0], (0, 0, 0), col))


# =====================================================================  yedek

def generic_map(ctx, p, rec, purpose):
    """Bilinmeyen map: dosya varsa resim, alt map varsa onu, renk varsa rengi kullan."""
    asset = p.first_asset()
    if asset and asset.get("path"):
        t = image_node(ctx, p, rec, purpose, asset)
        if t is not None:
            return MapOut(t.outputs["Color"], t.outputs["Alpha"])
    mid = p.first_ref()
    if not mid:
        for s in (rec.get("extra") or {}).get("subtexmaps", []):
            m = s.get("map")
            if isinstance(m, dict) and m.get("t") == "ref":
                mid = m["id"]
                break
    if mid:
        mo = ctx.map(mid, purpose)
        if mo is not None:
            return mo
    for k, v in p.d.items():
        if isinstance(v, dict) and v.get("t") == "color":
            return MapOut(p.color(k))
    return MapOut((0.5, 0.5, 0.5))
