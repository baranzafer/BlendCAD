# -*- coding: utf-8 -*-
"""V-Ray / Corona / 3ds Max materyallerinin Cycles (Principled BSDF v2) karşılıkları."""

import math

from . import colors
from .context import (ShaderOut, slot_color, slot_float, bump_slot, gloss_to_rough, map_scalar,
                      bump_from_map)
from .nodes import is_sock, as_color, as_float
from .package import Props

MTLS = {}


def register(*classes):
    def deco(fn):
        for c in classes:
            MTLS[c.lower()] = fn
        return fn
    return deco


def convert_material(ctx, rec):
    cls = (rec.get("class") or "").lower()
    p = Props(ctx.pkg, rec.get("props"))
    fn = MTLS.get(cls)
    if fn is None:
        ctx.report.unsupported_class(rec.get("class"))
        return generic_material(ctx, p, rec)
    try:
        out = fn(ctx, p, rec)
    except Exception as e:
        import traceback
        traceback.print_exc()
        ctx.report.warn("%s (%s) çevrilemedi: %s" % (rec.get("name"), rec.get("class"), e))
        out = generic_material(ctx, p, rec)
    ctx.report.count("materyal: " + str(rec.get("class")))
    return out


# =====================================================================  Principled kurucu

class PBR(object):
    """Principled BSDF parametre toplayıcı."""

    FIELDS = {
        "base_color": "Base Color", "metallic": "Metallic", "roughness": "Roughness", "ior": "IOR",
        "alpha": "Alpha", "normal": "Normal", "thin_wall": "Thin Wall",
        "diffuse_roughness": "Diffuse Roughness",
        "sss_weight": "Subsurface Weight", "sss_radius": "Subsurface Radius",
        "sss_scale": "Subsurface Scale",
        "spec_level": "Specular IOR Level", "spec_tint": "Specular Tint",
        "aniso": "Anisotropic", "aniso_rot": "Anisotropic Rotation", "tangent": "Tangent",
        "transmission": "Transmission Weight",
        "dispersion_scale": "Transmission Dispersion Scale",
        "abbe": "Transmission Dispersion Abbe Number",
        "coat_weight": "Coat Weight", "coat_roughness": "Coat Roughness", "coat_ior": "Coat IOR",
        "coat_tint": "Coat Tint", "coat_normal": "Coat Normal",
        "sheen_weight": "Sheen Weight", "sheen_roughness": "Sheen Roughness",
        "sheen_tint": "Sheen Tint",
        "emission_color": "Emission Color", "emission_strength": "Emission Strength",
        "thin_film": "Thin Film Thickness", "thin_film_ior": "Thin Film IOR",
    }

    def __init__(self, **kw):
        self.v = {}
        self.v.update(kw)

    def __setitem__(self, k, val):
        self.v[k] = val

    def get(self, k, d=None):
        return self.v.get(k, d)

    def build(self, ctx, label=None):
        nb = ctx.nb
        n = nb.node("ShaderNodeBsdfPrincipled", label=label)
        try:
            n.subsurface_method = "RANDOM_WALK"
            n.distribution = "MULTI_GGX"
        except Exception:
            pass
        # Blender varsayılanları Max'ten farklı olanlar
        nb.set(n, "Emission Strength", 0.0)
        for k, val in self.v.items():
            if val is None:
                continue
            name = self.FIELDS.get(k)
            if name is None:
                continue
            if k == "thin_wall":
                val = 1.0 if (val is True or (not is_sock(val) and as_float(val) > 0.5)) else (
                    val if is_sock(val) else 0.0)
            if k in ("base_color", "spec_tint", "coat_tint", "sheen_tint", "emission_color",
                     "sss_radius") and not is_sock(val):
                val = as_color(val)
            if not nb.set(n, name, val):
                ctx.report.approximate("Principled girişi yok: " + name)
        if self.v.get("aniso") not in (None, 0.0) and self.v.get("tangent") is None:
            t = nb.node("ShaderNodeTangent", direction_type="UV_MAP")
            if 1 in ctx.uv_names:
                t.uv_map = ctx.uv_names[1]
            nb.set(n, "Tangent", nb.out(t, "Tangent"))
        return nb.out(n, "BSDF")


def mix_shader(ctx, fac, a, b, label=None):
    """fac=0 -> a, fac=1 -> b (ShaderOut)."""
    if a is None:
        return b
    if b is None:
        return a
    nb = ctx.nb
    if not is_sock(fac):
        f = as_float(fac)
        if f <= 0.0:
            return a
        if f >= 1.0 and b.coverage is None:
            return b
    if b.coverage is not None:
        fac = nb.math("MULTIPLY", fac, b.coverage)
    m = nb.node("ShaderNodeMixShader", label=label)
    nb.set(m, "Fac", as_float(fac) if not is_sock(fac) else fac)
    nb.link(a.surface, m.inputs[1])
    nb.link(b.surface, m.inputs[2])
    vol = None
    if a.volume is not None and b.volume is not None:
        mv = nb.node("ShaderNodeMixShader", label="Volume mix")
        nb.set(mv, "Fac", fac)
        nb.link(a.volume, mv.inputs[1])
        nb.link(b.volume, mv.inputs[2])
        vol = mv.outputs[0]
    else:
        vol = a.volume or b.volume
    out = ShaderOut(m.outputs[0], vol, a.displacement or b.displacement)
    out.flags = a.flags | b.flags
    return out


def add_shader(ctx, a, b, scale=1.0):
    nb = ctx.nb
    if b.coverage is not None:
        scale = nb.math("MULTIPLY", scale, b.coverage)
    bs = b.surface
    if is_sock(scale) or as_float(scale) != 1.0:
        m = nb.node("ShaderNodeMixShader")
        nb.set(m, "Fac", scale)
        tr = nb.node("ShaderNodeBsdfTransparent")
        nb.set(tr, "Color", (0, 0, 0))
        nb.link(tr.outputs[0], m.inputs[1])
        nb.link(b.surface, m.inputs[2])
        bs = m.outputs[0]
    n = nb.node("ShaderNodeAddShader")
    nb.link(a.surface, n.inputs[0])
    nb.link(bs, n.inputs[1])
    out = ShaderOut(n.outputs[0], a.volume or b.volume, a.displacement or b.displacement)
    out.flags = a.flags | b.flags
    return out


# =====================================================================  ortak yardımcılar

def _split_tint(ctx, c):
    """(ton, şiddet): sabitler için normalize, soketler için (soket, 1)."""
    if is_sock(c):
        return c, 1.0
    t, s = colors.normalize_color(as_color(c))
    return t, s


def _amount(ctx, c):
    """Renk -> skaler şiddet (en büyük bileşen / parlaklık)."""
    if is_sock(c):
        return ctx.nb.to_bw(c)
    return colors.max_comp(as_color(c))


def _is_black(c):
    return (not is_sock(c)) and colors.max_comp(as_color(c)) <= 1e-6


def ior_from_f0(f0):
    s = math.sqrt(max(0.0, min(0.99, f0)))
    return (1.0 + s) / (1.0 - s)


def fog_to_volume(ctx, fog_color, dist_m):
    """'dist_m mesafede ışık fog_color olur' -> Volume Absorption (renk, yoğunluk)."""
    k = [(-math.log(max(1e-4, min(1.0, c))) / max(1e-6, dist_m)) for c in fog_color]
    sigma = max(k)
    if sigma <= 1e-8:
        return None, 0.0
    col = tuple(1.0 - ki / sigma for ki in k)
    return col, sigma


def apply_fog(ctx, pbr, fog_color, dist_m, thin):
    """Cam sisi: kapalı hacimlerde Volume Absorption, ince/açık yüzeylerde renk tonu."""
    if fog_color is None or min(fog_color) >= 0.999:
        return None
    mode = ctx.s.fog_mode
    if mode == "OFF":
        return None
    if mode == "AUTO":
        mode = "TINT" if (thin or not ctx.closed_mesh) else "VOLUME"
    if mode == "VOLUME" and not thin:
        col, dens = fog_to_volume(ctx, fog_color, dist_m)
        if col is None:
            return None
        nb = ctx.nb
        v = nb.node("ShaderNodeVolumeAbsorption", label="Fog")
        nb.set(v, "Color", col)
        nb.set(v, "Density", dens)
        return v.outputs[0]
    # TINT: varsayılan cam kalınlığı için geçirgenlik
    thk = getattr(ctx.s, "glass_thickness", 0.004)
    tint = tuple(max(0.0, c) ** (thk / max(1e-6, dist_m)) for c in fog_color)
    bc = pbr.get("base_color")
    pbr["base_color"] = ctx.nb.mul_color(bc if bc is not None else (1, 1, 1), tint)
    ctx.report.approximate("Sis rengi -> cam tonu (ince/açık geometri)")
    return None


def _emission(ctx, pbr, col, strength):
    if _is_black(col) or (not is_sock(strength) and as_float(strength) == 0.0):
        return
    pbr["emission_color"] = col
    pbr["emission_strength"] = strength


# =====================================================================  V-Ray

@register("VRayMtl", "VRayMtl2")
def conv_vraymtl(ctx, p, rec):
    nb = ctx.nb
    P = 100.0
    pbr = PBR()
    diffuse = slot_color(ctx, p, ("diffuse",), ("texmap_diffuse",), ("texmap_diffuse_on",),
                         ("texmap_diffuse_multiplier",), P)
    refl = slot_color(ctx, p, ("reflection",), ("texmap_reflection",), ("texmap_reflection_on",),
                      ("texmap_reflection_multiplier",), P, default=(0, 0, 0))
    use_rough = p.bool("brdf_useroughness", default=False)
    gloss = slot_float(ctx, p, ("reflection_glossiness",),
                       ("texmap_reflectionglossiness", "texmap_reflection_glossiness"),
                       ("texmap_reflectionglossiness_on", "texmap_reflection_glossiness_on"),
                       ("texmap_reflectionglossiness_multiplier",
                        "texmap_reflection_glossiness_multiplier"), P, default=1.0)
    rough = gloss_to_rough(ctx, gloss, use_rough)
    brdf = p.int("brdf_type", default=4)
    if brdf in (0, 1, 2):
        ctx.report.approximate("V-Ray BRDF Phong/Blinn/Ward -> GGX")
    metal = slot_float(ctx, p, ("reflection_metalness",), ("texmap_metalness",),
                       ("texmap_metalness_on",), ("texmap_metalness_multiplier",), P, default=0.0)
    refr_ior = slot_float(ctx, p, ("refraction_ior",), ("texmap_refractionior", "texmap_refraction_ior"),
                          ("texmap_refractionior_on", "texmap_refraction_ior_on"),
                          ("texmap_refractionior_multiplier",), P, default=1.6)
    if p.bool("reflection_lockior", default=True):
        refl_ior = refr_ior
    else:
        refl_ior = slot_float(ctx, p, ("reflection_ior",),
                              ("texmap_reflectionior", "texmap_reflection_ior"),
                              ("texmap_reflectionior_on", "texmap_reflection_ior_on"),
                              ("texmap_reflectionior_multiplier",), P, default=1.6)
    refr = slot_color(ctx, p, ("refraction",), ("texmap_refraction",), ("texmap_refraction_on",),
                      ("texmap_refraction_multiplier",), P, default=(0, 0, 0))
    refr_gloss = slot_float(ctx, p, ("refraction_glossiness",),
                            ("texmap_refractionglossiness", "texmap_refraction_glossiness"),
                            ("texmap_refractionglossiness_on", "texmap_refraction_glossiness_on"),
                            ("texmap_refractionglossiness_multiplier",), P, default=1.0)

    # --- yansıma
    fresnel = p.bool("reflection_fresnel", default=True)
    tint, amt = _split_tint(ctx, refl)
    pbr["spec_tint"] = tint
    if is_sock(refl):
        pbr["spec_level"] = 0.5
    else:
        pbr["spec_level"] = 0.5 * amt
    pbr["ior"] = refl_ior if not is_sock(refl_ior) else refl_ior
    pbr["metallic"] = metal
    pbr["roughness"] = rough
    pbr["diffuse_roughness"] = slot_float(ctx, p, ("diffuse_roughness",), ("texmap_roughness",),
                                          ("texmap_roughness_on",), ("texmap_roughness_multiplier",),
                                          P, default=0.0)

    # --- kırılma
    thin = p.bool("refraction_thinwalled", "option_thinwalled", "thin_walled", default=False)
    has_refr = not _is_black(refr)
    base = diffuse
    if has_refr:
        rt, ra = _split_tint(ctx, refr)
        trans = _amount(ctx, refr)
        pbr["transmission"] = trans
        base = nb.mix(trans, diffuse, rt)
        if not is_sock(refr_gloss) and not is_sock(gloss) and abs(refr_gloss - gloss) > 0.02:
            ctx.report.approximate("Ayrı yansıma/kırılma pürüzlülüğü -> tek roughness")
            if as_float(trans) >= 0.5:
                pbr["roughness"] = gloss_to_rough(ctx, refr_gloss, use_rough)
        elif is_sock(refr_gloss) and not is_sock(trans) and trans >= 0.5:
            pbr["roughness"] = gloss_to_rough(ctx, refr_gloss, use_rough)
        if thin:
            pbr["thin_wall"] = True
        if p.bool("refraction_dispersion_on", default=False):
            pbr["dispersion_scale"] = 1.0
            pbr["abbe"] = max(1.0, p.num("refraction_dispersion", default=50.0))
    pbr["base_color"] = base

    # --- sis (fog)
    volume = None
    if has_refr:
        fog = p.color("refraction_fogcolor", default=(1, 1, 1))
        if fog is not None and min(fog) < 0.999:
            mult = max(1e-6, p.num("refraction_fogmult", default=1.0))
            depth = p.num("refraction_fogdepth", default=1.0) if p.has("refraction_fogdepth") else 1.0
            dist = depth * ctx.u2m / mult
            if p.ref("texmap_refraction_fog"):
                ctx.report.approximate("Fog rengi map'i -> sabit renk")
            volume = apply_fog(ctx, pbr, fog, dist, thin)

    # --- yarı saydamlık / SSS
    trmode = p.int("translucency_on", default=0)
    if trmode:
        sc = p.color("translucency_color", "sss_color", default=(1, 1, 1))
        fog = p.color("refraction_fogcolor", default=(1, 1, 1))
        pbr["sss_weight"] = 1.0
        pbr["sss_radius"] = tuple(max(0.05, c) for c in (sc if sc else fog))
        pbr["sss_scale"] = max(1e-4, p.num("refraction_fogdepth", "translucency_thickness",
                                           default=1.0) * ctx.u2m)
        ctx.report.approximate("V-Ray translucency -> Subsurface")

    # --- opaklık
    op = slot_float(ctx, p, (), ("texmap_opacity",), ("texmap_opacity_on",),
                    ("texmap_opacity_multiplier",), P, default=1.0)
    pbr["alpha"] = op

    # --- bump / normal
    normal = bump_slot(ctx, p, ("texmap_bump",), ("texmap_bump_on",), ("texmap_bump_multiplier",),
                       P, default_amount=0.3)
    pbr["normal"] = normal

    # --- self-illumination
    si = slot_color(ctx, p, ("selfillumination",), ("texmap_self_illumination",),
                    ("texmap_self_illumination_on",), ("texmap_self_illumination_multiplier",), P,
                    default=(0, 0, 0))
    _emission(ctx, pbr, si, p.num("selfillumination_multiplier", default=1.0))

    # --- coat (V-Ray 6+)
    coat = slot_float(ctx, p, ("coat_amount",), ("texmap_coat_amount",), ("texmap_coat_amount_on",),
                      ("texmap_coat_amount_multiplier",), P, default=0.0)
    if is_sock(coat) or coat > 0.0:
        pbr["coat_weight"] = coat
        pbr["coat_tint"] = slot_color(ctx, p, ("coat_color",), ("texmap_coat_color",),
                                      ("texmap_coat_color_on",), ("texmap_coat_color_multiplier",),
                                      P, default=(1, 1, 1))
        cg = slot_float(ctx, p, ("coat_glossiness",), ("texmap_coat_glossiness",),
                        ("texmap_coat_glossiness_on",), ("texmap_coat_glossiness_multiplier",), P,
                        default=1.0)
        pbr["coat_roughness"] = gloss_to_rough(ctx, cg, use_rough)
        pbr["coat_ior"] = p.num("coat_ior", default=1.6)
        if not p.bool("coat_bump_lock", default=False):
            pbr["coat_normal"] = bump_slot(ctx, p, ("texmap_coat_bump",), ("texmap_coat_bump_on",),
                                           ("coat_bump_amount", "texmap_coat_bump_multiplier"), 1.0)
        else:
            pbr["coat_normal"] = normal

    # --- sheen
    sheen = slot_color(ctx, p, ("sheen_color",), ("texmap_sheen",), ("texmap_sheen_on",),
                       ("texmap_sheen_multiplier",), P, default=(0, 0, 0))
    if not _is_black(sheen):
        st, sa = _split_tint(ctx, sheen)
        pbr["sheen_weight"] = min(1.0, sa) if not is_sock(sheen) else 1.0
        pbr["sheen_tint"] = st
        sg = slot_float(ctx, p, ("sheen_glossiness",), ("texmap_sheen_glossiness",),
                        ("texmap_sheen_glossiness_on",), ("texmap_sheen_glossiness_multiplier",), P,
                        default=0.8)
        pbr["sheen_roughness"] = gloss_to_rough(ctx, sg)

    # --- anizotropi
    an = slot_float(ctx, p, ("anisotropy",), ("texmap_anisotropy",), ("texmap_anisotropy_on",),
                    ("texmap_anisotropy_multiplier",), P, default=0.0)
    if is_sock(an) or an != 0.0:
        rot = p.num("anisotropy_rotation", default=0.0) / 360.0
        if not is_sock(an) and an < 0:
            an, rot = -an, rot + 0.25
        pbr["aniso"] = an
        pbr["aniso_rot"] = rot % 1.0
        rmid = p.ref("texmap_anisotropy_rotation")
        if rmid:
            mo = ctx.map(rmid, "data")
            if mo:
                pbr["aniso_rot"] = map_scalar(ctx, mo)

    # --- ince film
    if p.bool("thinfilm_on", default=False):
        tmin = p.num("thinfilm_thicknessmin", default=250.0)
        tmax = p.num("thinfilm_thicknessmax", default=400.0)
        th = slot_float(ctx, p, (), ("texmap_thinfilm_thickness",), ("texmap_thinfilm_thickness_on",),
                        default=0.0)
        pbr["thin_film"] = nb.math("ADD", tmin, nb.math("MULTIPLY", th, tmax - tmin))
        pbr["thin_film_ior"] = p.num("thinfilm_ior", default=1.47)

    surf = pbr.build(ctx, label=rec.get("name"))
    out = ShaderOut(surf, volume)

    # Fresnel kapalı: V-Ray'de yansıma = ayna karışımı (fresnel'siz)
    if not fresnel and not _is_black(refl):
        ctx.report.approximate("V-Ray Fresnel kapalı -> metal katman karışımı")
        mp = PBR(base_color=tint, metallic=1.0, roughness=pbr.get("roughness"), normal=normal)
        mirror = ShaderOut(mp.build(ctx, label="No-fresnel reflection"))
        out = mix_shader(ctx, nb.math("MINIMUM", amt if not is_sock(refl) else nb.to_bw(refl), 1.0),
                         out, mirror)
    return out


def _flakes(ctx, cell_m, density, size, orientation, seed=0, uv=False, uv_scale=1.0):
    """Metalik pul (flake) maskesi ve normali. (mask, normal, random_color) döndürür."""
    nb = ctx.nb
    cell_m = max(ctx.s.flake_min_cell, cell_m)
    vor = nb.node("ShaderNodeTexVoronoi", label="Flakes", voronoi_dimensions="3D", feature="F1",
                  distance="EUCLIDEAN")
    src = ctx.texcoord().outputs["Object"]
    scale = 1.0 / cell_m
    if uv:
        src = ctx.texcoord().outputs["UV"]
        scale = uv_scale
    if seed:
        m = nb.node("ShaderNodeMapping", vector_type="POINT")
        nb.link(src, m.inputs["Vector"])
        m.inputs["Location"].default_value = (seed * 0.731, seed * 1.37, seed * 0.519)
        src = m.outputs["Vector"]
    nb.link(src, vor.inputs["Vector"])
    nb.set(vor, "Scale", scale)
    nb.set(vor, "Randomness", 1.0)
    rc = nb.out(vor, "Color")
    _, _, b = nb.separate(rc)
    mask = nb.math("LESS_THAN", b, max(0.0, min(1.0, density)))
    in_size = nb.math("LESS_THAN", nb.out(vor, "Distance"), max(0.02, min(1.0, size)) * 0.7)
    mask = nb.math("MULTIPLY", mask, in_size)
    v = nb.node("ShaderNodeVectorMath", operation="MULTIPLY_ADD")
    nb.link(rc, v.inputs[0])
    v.inputs[1].default_value = (2.0, 2.0, 2.0)
    v.inputs[2].default_value = (-1.0, -1.0, -1.0)
    sc = nb.node("ShaderNodeVectorMath", operation="SCALE")
    nb.link(v.outputs[0], sc.inputs[0])
    nb.set(sc, "Scale", max(0.0, orientation))
    ad = nb.node("ShaderNodeVectorMath", operation="ADD")
    nb.link(nb.out(ctx.geometry(), "Normal"), ad.inputs[0])
    nb.link(sc.outputs[0], ad.inputs[1])
    nr = nb.node("ShaderNodeVectorMath", operation="NORMALIZE")
    nb.link(ad.outputs[0], nr.inputs[0])
    return mask, nr.outputs[0], rc


@register("VRayCarPaintMtl", "VRayCarPaintMtl2")
def conv_carpaint(ctx, p, rec):
    nb = ctx.nb
    P = 100.0
    base_col = slot_color(ctx, p, ("base_color",), ("texmap_base_color",), ("texmap_base_color_on",),
                          ("texmap_base_color_multiplier",), P, default=(0.3, 0.0, 0.0))
    base_refl = slot_float(ctx, p, ("base_reflection",), ("texmap_base_reflection",),
                           ("texmap_base_reflection_on",), ("texmap_base_reflection_multiplier",),
                           P, default=0.5)
    base_gl = slot_float(ctx, p, ("base_glossiness",), ("texmap_base_glossiness",),
                         ("texmap_base_glossiness_on",), ("texmap_base_glossiness_multiplier",),
                         P, default=0.6)
    normal = bump_slot(ctx, p, ("texmap_base_bump",), ("texmap_base_bump_on",),
                       ("base_bump_amount", "texmap_base_bump_multiplier"), 1.0)

    coat_col = slot_color(ctx, p, ("coat_color",), ("texmap_coat_color",), ("texmap_coat_color_on",),
                          ("texmap_coat_color_multiplier",), P, default=(1, 1, 1))
    if p.has("coat_ior"):
        coat_ior = p.num("coat_ior", default=1.5)
    else:
        coat_ior = ior_from_f0(p.num("coat_strength", default=0.05))
    coat_gl = slot_float(ctx, p, ("coat_glossiness",), ("texmap_coat_glossiness",),
                         ("texmap_coat_glossiness_on",), ("texmap_coat_glossiness_multiplier",),
                         P, default=1.0)
    coat_w = slot_float(ctx, p, ("coat_amount",), ("texmap_coat_amount",), default=1.0)
    coat_normal = bump_slot(ctx, p, ("texmap_coat_bump",), ("texmap_coat_bump_on",),
                            ("coat_bump_amount", "texmap_coat_bump_multiplier"), 1.0)

    common = dict(coat_weight=coat_w, coat_tint=coat_col, coat_ior=coat_ior,
                  coat_roughness=gloss_to_rough(ctx, coat_gl), coat_normal=coat_normal)
    base = PBR(base_color=base_col, roughness=gloss_to_rough(ctx, base_gl),
               spec_level=nb.math("MINIMUM", base_refl, 1.0), normal=normal, **common)
    base_out = ShaderOut(base.build(ctx, label="Car paint base"))

    flake_col = slot_color(ctx, p, ("flake_color",), ("texmap_flake_color",),
                           ("texmap_flake_color_on",), ("texmap_flake_color_multiplier",), P,
                           default=(0.3, 0.4, 0.8))
    density = p.num("flake_density", default=0.5)
    if density <= 0.0:
        return base_out
    cell = p.num("flake_scale", default=0.01) * ctx.u2m
    uv = p.int("flake_mapping_type", default=1) == 0
    if uv:
        ctx.report.approximate("Car paint flake UV eşlemesi -> nesne uzayı")
        uv = False
    mask, fnormal, rc = _flakes(ctx, cell, density, p.num("flake_size", default=0.5),
                                p.num("flake_orientation", default=0.3), p.int("flake_seed", default=0))
    fg = slot_float(ctx, p, ("flake_glossiness",), ("texmap_flake_glossiness",),
                    ("texmap_flake_glossiness_on",), ("texmap_flake_glossiness_multiplier",), P,
                    default=0.8)
    if p.has("flake_random_color") and p.num("flake_random_color") > 0:
        flake_col = nb.mix(p.num("flake_random_color"), flake_col, rc)
    flake = PBR(base_color=flake_col, metallic=1.0, roughness=gloss_to_rough(ctx, fg),
                normal=fnormal, **common)
    flake_out = ShaderOut(flake.build(ctx, label="Car paint flakes"))
    ctx.report.approximate("Car paint flakes -> Voronoi tabanlı metalik pullar")
    return mix_shader(ctx, mask, base_out, flake_out, label="Flakes")


@register("VRayFlakesMtl", "VRayFlakesMtl2")
def conv_flakesmtl(ctx, p, rec):
    nb = ctx.nb
    col = slot_color(ctx, p, ("flake_color",), ("texmap_flake_color",), default=(0.9, 0.9, 0.9))
    mask, fnormal, rc = _flakes(ctx, p.num("flake_scale", default=0.01) * ctx.u2m,
                                p.num("flake_density", default=0.5), p.num("flake_size", default=0.5),
                                p.num("flake_orientation", default=0.3), p.int("flake_seed", default=0))
    pb = PBR(base_color=col, metallic=1.0,
             roughness=gloss_to_rough(ctx, p.num("flake_glossiness", default=0.9)), normal=fnormal)
    out = ShaderOut(pb.build(ctx, label="Flakes"))
    out.coverage = mask
    return out


@register("VRayBlendMtl")
def conv_vrayblend(ctx, p, rec):
    nb = ctx.nb
    res = ctx.material(p.ref("basemtl"))
    if res is None:
        res = ShaderOut(PBR(base_color=(0.5, 0.5, 0.5)).build(ctx))
    coats = p.arr("coatmtl")
    blends = p.arr("blend")
    maps = p.arr("texmap_blend")
    mults = p.arr("texmap_blend_multiplier")
    ens = p.arr("coatmtl_enable")
    additive = p.bool("additivemode", default=False)
    for i, c in enumerate(coats):
        if not (isinstance(c, dict) and c.get("t") == "ref"):
            continue
        if i < len(ens) and ens[i] is False:
            continue
        layer = ctx.material(c["id"])
        if layer is None:
            continue
        fac = 0.0
        if i < len(blends) and isinstance(blends[i], dict):
            bc = tuple(colors.srgb_to_linear(x / 255.0) if ctx.pkg.colors_srgb else x / 255.0
                       for x in blends[i]["v"][:3])
            fac = colors.max_comp(bc)
        if i < len(maps) and isinstance(maps[i], dict) and maps[i].get("t") == "ref":
            mo = ctx.map(maps[i]["id"], "data")
            if mo is not None:
                amt = (mults[i] if i < len(mults) and isinstance(mults[i], (int, float)) else 100.0) / 100.0
                fac = nb.math("ADD", nb.math("MULTIPLY", fac, 1.0 - amt),
                              nb.math("MULTIPLY", map_scalar(ctx, mo), amt))
        if additive:
            res = add_shader(ctx, res, layer, fac)
        else:
            res = mix_shader(ctx, fac, res, layer, label="Blend %d" % (i + 1))
    return res


@register("VRay2SidedMtl", "DoubleSided")
def conv_2sided(ctx, p, rec):
    nb = ctx.nb
    front = ctx.material(p.ref("frontmtl", "material1"))
    back_id = p.ref("backmtl", "material2")
    back = ctx.material(back_id) if back_id and p.bool("backmtlon", "map2on", default=True) else None
    if front is None:
        front = ShaderOut(PBR().build(ctx))
    tr = slot_color(ctx, p, ("translucency",), ("texmap_translucency",), ("texmap_translucency_on",),
                    ("texmap_translucency_multiplier",), 100.0, default=(0.5, 0.5, 0.5))
    if (rec.get("class") or "").lower() == "doublesided":
        tr = (p.num("translucency", default=0.0) / 100.0,) * 3
    fac = nb.math("MULTIPLY", _amount(ctx, tr), p.num("mult", default=1.0))
    ctx.report.approximate("2 taraflı materyal -> Translucent karışımı")
    tb = nb.node("ShaderNodeBsdfTranslucent")
    if back is not None:
        out = mix_shader(ctx, nb.out(ctx.geometry(), "Backfacing"), front, back)
    else:
        out = front
    nb.set(tb, "Color", (1, 1, 1))
    tl = ShaderOut(tb.outputs[0])
    return mix_shader(ctx, nb.math("MINIMUM", fac, 1.0), out, tl, label="Translucency")


@register("VRayLightMtl")
def conv_vraylightmtl(ctx, p, rec):
    nb = ctx.nb
    col = slot_color(ctx, p, ("color",), ("texmap",), ("texmap_on",), (), 1.0, default=(1, 1, 1))
    e = nb.node("ShaderNodeEmission")
    nb.set(e, "Color", col)
    nb.set(e, "Strength", p.num("multiplier", default=1.0))
    out = ShaderOut(e.outputs[0])
    om = p.ref("opacity_texmap")
    if om:
        mo = ctx.map(om, "data")
        if mo:
            tr = ShaderOut(nb.node("ShaderNodeBsdfTransparent").outputs[0])
            out = mix_shader(ctx, map_scalar(ctx, mo), tr, out)
    return out


@register("VRayMtlWrapper")
def conv_wrapper(ctx, p, rec):
    out = ctx.material(p.ref("basemtl")) or ShaderOut(PBR().build(ctx))
    if p.bool("matte_surface", default=False):
        # V-Ray matte yüzeyi RGB'de arka planı (backplate) gösterir; Cycles'taki karşılığı
        # shadow catcher'dır (holdout siyah delik açar, bu yüzden kullanılmaz).
        out.flags.add("shadow_catcher")
        if not p.bool("shadows", default=False):
            ctx.report.approximate("VRayMtlWrapper matte (gölgesiz) -> shadow catcher")
    return out


@register("VRayOverrideMtl", "CoronaRaySwitchMtl")
def conv_override(ctx, p, rec):
    nb = ctx.nb
    base = ctx.material(p.ref("basemtl", "directmtl", "gimtl"))
    if base is None:
        base = ShaderOut(PBR().build(ctx))
    lp = nb.node("ShaderNodeLightPath")
    out = base
    gi = ctx.material(p.ref("gimtl")) if p.bool("gimtl_on", "gimtlon", default=True) else None
    refl = ctx.material(p.ref("reflectmtl")) if p.bool("reflectmtl_on", "reflectmtlon", default=True) else None
    refr = ctx.material(p.ref("refractmtl")) if p.bool("refractmtl_on", "refractmtlon", default=True) else None
    direct = ctx.material(p.ref("directmtl"))
    # Kamera ışını -> base/direct, diğerleri -> gi, glossy -> reflect, transmission -> refract
    other = gi or base
    if refl is not None:
        other = mix_shader(ctx, nb.out(lp, "Is Glossy Ray"), other, refl)
    if refr is not None:
        other = mix_shader(ctx, nb.out(lp, "Is Transmission Ray"), other, refr)
    cam = direct or base
    return mix_shader(ctx, nb.out(lp, "Is Camera Ray"), other, cam, label="Ray switch")


# =====================================================================  Corona

@register("CoronaPhysicalMtl")
def conv_coronaphysical(ctx, p, rec):
    nb = ctx.nb
    pbr = PBR()
    base = slot_color(ctx, p, ("basecolor",), ("basetexmap",), ("basetexmapon",), ("basemapamount",),
                      1.0, level_keys=("baselevel",))
    rmode = p.int("roughnessmode", default=0)
    r = slot_float(ctx, p, ("baseroughness",), ("baseroughnesstexmap",), ("baseroughnesstexmapon",),
                   ("baseroughnessmapamount",), 1.0, default=0.0)
    pbr["roughness"] = nb.invert(r) if rmode == 1 else r
    pbr["metallic"] = slot_float(ctx, p, ("metalnessmode",), ("metalnesstexmap",),
                                 ("metalnesstexmapon",), ("metalnessmapamount",), 1.0, default=0.0)
    ior_mode = p.int("iormode", default=0)
    pbr["ior"] = slot_float(ctx, p, ("ior", "baseior"), ("iortexmap", "baseiortexmap"),
                            ("iortexmapon", "baseiortexmapon"), ("iormapamount", "baseiormapamount"),
                            1.0, default=1.5)
    if ior_mode == 1:
        ctx.report.approximate("Corona IOR modu F0 -> IOR")
        pbr["ior"] = 1.5
    edge = p.color("edgecolor", "basetailcolor", default=None)
    if edge is not None and (pbr.get("metallic") != 0.0):
        pbr["spec_tint"] = slot_color(ctx, p, ("edgecolor", "basetailcolor"),
                                      ("edgecolortexmap", "basetailcolortexmap"), default=edge)
    level = p.num("baselevel", default=1.0)

    # kırılma
    refr = slot_float(ctx, p, ("refractionamount",), ("refractiontexmap", "refractionamounttexmap"),
                      ("refractiontexmapon",), ("refractionmapamount",), 1.0, default=0.0)
    thin = p.bool("usethinmode", "thinmode", "thinabsorption", default=False)
    volume = None
    if is_sock(refr) or refr > 0.0:
        pbr["transmission"] = refr
        if thin:
            pbr["thin_wall"] = True
        if p.bool("usedispersion", "dispersionenable", "dispersion", default=False):
            pbr["dispersion_scale"] = 1.0
            pbr["abbe"] = max(1.0, p.num("abbenumber", "dispersionabbe", default=40.0))
        if p.has("refractionroughness") or p.ref("refractionroughnesstexmap"):
            ctx.report.approximate("Corona ayrı kırılma pürüzlülüğü -> tek roughness")
    pbr["base_color"] = base

    # hacim / emilim
    att = p.color("attenuationcolor", "volumetricabsorptioncolor", "absorptioncolor", default=None)
    if att is not None and min(att) < 0.999 and (is_sock(refr) or refr > 0.0):
        dist = p.num("attenuationdist", "attenuationdistance", "absorptiondistance",
                     default=1.0 / ctx.u2m) * ctx.u2m
        volume = apply_fog(ctx, pbr, att, dist, thin)

    # SSS
    sss = slot_float(ctx, p, ("sssamount",), ("sssamounttexmap",), ("sssamounttexmapon",), (),
                     default=0.0)
    if is_sock(sss) or sss > 0.0:
        pbr["sss_weight"] = sss
        sc = p.color("sssscattercolor", "volumetricscatteringcolor", default=(1, 1, 1))
        pbr["sss_radius"] = tuple(max(0.05, c) for c in sc)
        pbr["sss_scale"] = max(1e-4, p.num("sssradius", default=1.0) * ctx.u2m)

    # opaklık
    op = slot_float(ctx, p, ("opacitylevel",), ("opacitytexmap",), ("opacitytexmapon",),
                    ("opacitymapamount",), 1.0, default=1.0)
    if p.has("opacitycolor") and not p.ref("opacitytexmap"):
        op = colors.luminance(p.color("opacitycolor", default=(1, 1, 1))) * p.num("opacitylevel", default=1.0)
    pbr["alpha"] = op

    # bump
    normal = bump_slot(ctx, p, ("basebumptexmap",), ("basebumptexmapon",), ("basebumpmapamount",),
                       1.0, default_amount=1.0)
    pbr["normal"] = normal

    # clearcoat
    cc = slot_float(ctx, p, ("clearcoatamount",), ("clearcoatamounttexmap",),
                    ("clearcoatamounttexmapon",), ("clearcoatamountmapamount",), 1.0, default=0.0)
    if is_sock(cc) or cc > 0.0:
        pbr["coat_weight"] = cc
        pbr["coat_ior"] = slot_float(ctx, p, ("clearcoatior",), ("clearcoatiortexmap",), default=1.5)
        cr = slot_float(ctx, p, ("clearcoatroughness",), ("clearcoatroughnesstexmap",),
                        ("clearcoatroughnesstexmapon",), ("clearcoatroughnessmapamount",), 1.0,
                        default=0.0)
        pbr["coat_roughness"] = nb.invert(cr) if rmode == 1 else cr
        ab = p.color("clearcoatabsorptioncolor", default=None)
        if ab is not None:
            pbr["coat_tint"] = slot_color(ctx, p, ("clearcoatabsorptioncolor",),
                                          ("clearcoatabsorptiontexmap",), default=ab)
        cn = bump_slot(ctx, p, ("clearcoatbumptexmap",), ("clearcoatbumptexmapon",),
                       ("clearcoatbumpmapamount",), 1.0, default_amount=1.0)
        pbr["coat_normal"] = cn

    # sheen
    sh = slot_float(ctx, p, ("sheenamount",), ("sheenamounttexmap",), ("sheenamounttexmapon",), (),
                    default=0.0)
    if is_sock(sh) or sh > 0.0:
        pbr["sheen_weight"] = sh
        pbr["sheen_tint"] = slot_color(ctx, p, ("sheencolor",), ("sheencolortexmap",),
                                       ("sheencolortexmapon",), default=(1, 1, 1))
        pbr["sheen_roughness"] = slot_float(ctx, p, ("sheenroughness",), ("sheenroughnesstexmap",),
                                            default=0.3)

    # self-illum
    si = slot_color(ctx, p, ("selfillumcolor",), ("selfillumtexmap",), ("selfillumtexmapon",),
                    ("selfillummapamount",), 1.0, default=(0, 0, 0))
    _emission(ctx, pbr, si, p.num("selfillumlevel", default=0.0))

    # anizotropi
    an = slot_float(ctx, p, ("baseanisotropy", "anisotropy"), ("baseanisotropytexmap",), default=0.0)
    if is_sock(an) or an != 0.0:
        rot = p.num("baseanisorotation", "anisotropyrotation", default=0.0) / 360.0
        if not is_sock(an) and an < 0:
            an, rot = -an, rot + 0.25
        pbr["aniso"] = an
        pbr["aniso_rot"] = rot % 1.0

    # ince film (Corona 12+)
    tf = p.num("thinfilmamount", default=0.0) if p.has("thinfilmamount") else (
        1.0 if p.bool("usethinfilm", "thinfilmon", default=False) else 0.0)
    if tf > 0.0:
        pbr["thin_film"] = p.num("thinfilmthickness", default=500.0)
        pbr["thin_film_ior"] = p.num("thinfilmior", default=1.5)

    out = ShaderOut(pbr.build(ctx, label=rec.get("name")), volume)
    out.displacement = _corona_displacement(ctx, p)
    return out


def _corona_displacement(ctx, p):
    if not ctx.s.use_displacement:
        return None
    mid = p.ref("displacementtexmap", "displacementmap")
    if not mid or not p.bool("displacementtexmapon", default=True):
        return None
    mo = ctx.map(mid, "data")
    if mo is None:
        return None
    nb = ctx.nb
    lo = p.num("displacementminimum", "displacementmin", default=0.0) * ctx.u2m
    hi = p.num("displacementmaximum", "displacementmax", default=1.0) * ctx.u2m
    wl = p.num("displacementwaterlevel", default=-1.0)
    d = nb.node("ShaderNodeDisplacement")
    nb.set(d, "Height", map_scalar(ctx, mo))
    nb.set(d, "Scale", hi - lo)
    nb.set(d, "Midlevel", (-lo / (hi - lo)) if hi != lo else 0.0)
    ctx.report.approximate("Corona displacement -> Cycles Displacement (Displacement and Bump)")
    return nb.out(d, "Displacement")


@register("CoronaLegacyMtl", "CoronaMtl")
def conv_coronalegacy(ctx, p, rec):
    nb = ctx.nb
    pbr = PBR()
    diffuse = slot_color(ctx, p, ("colordiffuse",), ("texmapdiffuse",), ("texmapondiffuse",),
                         ("mapamountdiffuse",), 1.0, level_keys=("leveldiffuse",))
    refl = slot_color(ctx, p, ("colorreflect",), ("texmapreflect",), ("texmaponreflect",),
                      ("mapamountreflect",), 1.0, default=(1, 1, 1))
    refl_lvl = slot_float(ctx, p, ("levelreflect",), ("texmapreflectlevel",), default=0.0)
    gloss = slot_float(ctx, p, ("reflectglossiness",), ("texmapreflectglossiness",),
                       ("texmaponreflectglossiness",), ("mapamountreflectglossiness",), 1.0, default=1.0)
    pbr_mode = p.bool("pbrmode", default=True)
    if not pbr_mode:
        ctx.report.approximate("Corona Legacy non-PBR glossiness eğrisi")
    pbr["roughness"] = gloss_to_rough(ctx, gloss)
    pbr["ior"] = slot_float(ctx, p, ("fresnelior",), ("texmapfresnelior",), ("texmaponfresnelior",),
                            ("mapamountfresnelior",), 1.0, default=1.52)
    if p.has("metalnessmode") or p.ref("texmapmetalness"):
        pbr["metallic"] = slot_float(ctx, p, ("metalnessmode",), ("texmapmetalness",), default=0.0)
    tint, _ = _split_tint(ctx, refl)
    pbr["spec_tint"] = tint
    pbr["spec_level"] = nb.math("MULTIPLY", refl_lvl, 0.5)
    refr = slot_color(ctx, p, ("colorrefract",), ("texmaprefract",), ("texmaponrefract",),
                      ("mapamountrefract",), 1.0, default=(1, 1, 1))
    refr_lvl = slot_float(ctx, p, ("levelrefract",), ("texmaprefractlevel",), default=0.0)
    base = diffuse
    volume = None
    thin = p.bool("thin", "twosidedrefraction", "thinmode", default=False)
    if is_sock(refr_lvl) or refr_lvl > 0.0:
        pbr["transmission"] = refr_lvl
        rt, _ = _split_tint(ctx, refr)
        base = nb.mix(refr_lvl, diffuse, rt)
        pbr["ior"] = slot_float(ctx, p, ("ior",), ("texmapior",), default=1.52)
        if thin:
            pbr["thin_wall"] = True
        att = p.color("absorptioncolor", default=None)
        if att is not None and min(att) < 0.999:
            volume = apply_fog(ctx, pbr, att,
                               p.num("absorptiondistance", default=1.0 / ctx.u2m) * ctx.u2m, thin)
    pbr["base_color"] = base
    op = slot_float(ctx, p, ("levelopacity",), ("texmapopacity",), ("texmaponopacity",),
                    ("mapamountopacity",), 1.0, default=1.0)
    pbr["alpha"] = op
    pbr["normal"] = bump_slot(ctx, p, ("texmapbump",), ("texmaponbump",), ("mapamountbump",), 1.0,
                              default_amount=1.0)
    si = slot_color(ctx, p, ("colorselfillum",), ("texmapselfillum",), ("texmaponselfillum",),
                    ("mapamountselfillum",), 1.0, default=(0, 0, 0))
    _emission(ctx, pbr, si, p.num("levelselfillum", default=0.0))
    an = p.num("anisotropy", default=0.0)
    if an:
        pbr["aniso"] = abs(an)
        pbr["aniso_rot"] = (p.num("anisotropyrotation", default=0.0) / 360.0 + (0.25 if an < 0 else 0)) % 1
    sss = p.num("levelsss", default=0.0)
    if sss > 0:
        pbr["sss_weight"] = sss
        pbr["sss_radius"] = tuple(max(0.05, c) for c in p.color("sssscattercolor", default=(1, 1, 1)))
        pbr["sss_scale"] = max(1e-4, p.num("sssradius", default=1.0) * ctx.u2m)
    out = ShaderOut(pbr.build(ctx, label=rec.get("name")), volume)
    out.displacement = _corona_displacement(ctx, p)
    return out


@register("CoronaLayeredMtl")
def conv_coronalayered(ctx, p, rec):
    nb = ctx.nb
    res = ctx.material(p.ref("basemtl")) or ShaderOut(PBR().build(ctx))
    layers = p.arr("layers")
    amounts = p.arr("amounts")
    masks = p.arr("mixmaps", "masks")
    ons = p.arr("layerson", "layerenabled")
    for i, l in enumerate(layers):
        if not (isinstance(l, dict) and l.get("t") == "ref"):
            continue
        if i < len(ons) and ons[i] is False:
            continue
        sh = ctx.material(l["id"])
        if sh is None:
            continue
        a = amounts[i] if i < len(amounts) and isinstance(amounts[i], (int, float)) else 1.0
        fac = a
        if i < len(masks) and isinstance(masks[i], dict) and masks[i].get("t") == "ref":
            mo = ctx.map(masks[i]["id"], "data")
            if mo is not None:
                fac = nb.math("MULTIPLY", map_scalar(ctx, mo), a)
        res = mix_shader(ctx, fac, res, sh, label="Layer %d" % (i + 1))
    return res


@register("CoronaLightMtl")
def conv_coronalightmtl(ctx, p, rec):
    nb = ctx.nb
    col = slot_color(ctx, p, ("color",), ("texmap",), ("texmapon",), (), 1.0, default=(1, 1, 1))
    e = nb.node("ShaderNodeEmission")
    nb.set(e, "Color", col)
    nb.set(e, "Strength", p.num("intensity", default=1.0))
    out = ShaderOut(e.outputs[0])
    om = p.ref("opacitytexmap")
    if om:
        mo = ctx.map(om, "data")
        if mo:
            tr = ShaderOut(nb.node("ShaderNodeBsdfTransparent").outputs[0])
            out = mix_shader(ctx, map_scalar(ctx, mo), tr, out)
    return out


@register("CoronaShadowCatcherMtl")
def conv_shadowcatcher(ctx, p, rec):
    out = ShaderOut(PBR(base_color=(0.8, 0.8, 0.8), roughness=1.0, spec_level=0.0).build(ctx))
    out.flags.add("shadow_catcher")
    return out


@register("CoronaSkinMtl", "VRayFastSSS2", "VRaySkinMtl", "VRayALSurfaceMtl")
def conv_sss(ctx, p, rec):
    pbr = PBR()
    pbr["base_color"] = slot_color(ctx, p, ("diffuse_color", "sss_color", "overall_color", "diffuse",
                                            "color", "skincolor", "diffuse_color1"),
                                   ("texmap_diffuse_color", "texmap_sss_color", "texmap_diffuse",
                                    "skincolortexmap"))
    pbr["sss_weight"] = 1.0
    pbr["sss_scale"] = max(1e-4, p.num("scatter_radius", "sss1_radius", "scale", default=1.0) * ctx.u2m)
    pbr["roughness"] = 1.0 - p.num("specular_glossiness", "reflection_glossiness", "reflect1_glossiness",
                                   default=0.6)
    ctx.report.approximate("%s -> Principled Subsurface" % rec.get("class"))
    return ShaderOut(pbr.build(ctx, label=rec.get("name")))


# =====================================================================  3ds Max yerleşik

@register("PhysicalMaterial")
def conv_physical(ctx, p, rec):
    nb = ctx.nb
    pbr = PBR()
    bw = p.num("base_weight", default=1.0)
    pbr["base_color"] = slot_color(ctx, p, ("base_color",), ("base_color_map",), ("base_color_map_on",),
                                   level_keys=("base_weight",) if bw != 1.0 else ())
    r = slot_float(ctx, p, ("roughness",), ("roughness_map",), ("roughness_map_on",), default=0.0)
    pbr["roughness"] = nb.invert(r) if p.bool("roughness_inv") else r
    pbr["metallic"] = slot_float(ctx, p, ("metalness",), ("metalness_map",), ("metalness_map_on",))
    pbr["ior"] = p.num("trans_ior", default=1.52)
    rc = slot_color(ctx, p, ("refl_color",), ("refl_color_map",), ("refl_color_map_on",), default=(1, 1, 1))
    pbr["spec_tint"] = rc
    pbr["spec_level"] = 0.5 * p.num("reflectivity", default=1.0)
    tr = slot_float(ctx, p, ("transparency",), ("transparency_map",), ("transparency_map_on",))
    if is_sock(tr) or tr > 0:
        pbr["transmission"] = tr
        tc = slot_color(ctx, p, ("trans_color",), ("trans_color_map",), default=(1, 1, 1))
        pbr["base_color"] = nb.mix(tr, pbr.get("base_color"), tc)
        if p.bool("thin_walled"):
            pbr["thin_wall"] = True
    co = slot_float(ctx, p, ("coating",), ("coat_map",), ("coat_map_on",))
    if is_sock(co) or co > 0:
        pbr["coat_weight"] = co
        pbr["coat_tint"] = p.color("coat_color", default=(1, 1, 1))
        cr = p.num("coat_roughness", default=0.0)
        pbr["coat_roughness"] = 1 - cr if p.bool("coat_roughness_inv") else cr
        pbr["coat_ior"] = p.num("coat_ior", default=1.5)
    em = slot_color(ctx, p, ("emit_color",), ("emit_color_map",), ("emit_color_map_on",), default=(0, 0, 0))
    _emission(ctx, pbr, em, p.num("emission", default=0.0) * p.num("emit_luminance", default=1500) / 1500.0)
    pbr["alpha"] = slot_float(ctx, p, (), ("cutout_map",), ("cutout_map_on",), default=1.0)
    pbr["normal"] = bump_slot(ctx, p, ("bump_map",), ("bump_map_on",), ("bump_map_amt",), 1.0,
                              default_amount=0.3)
    an = p.num("anisotropy", default=1.0)
    if an != 1.0:
        pbr["aniso"] = max(0.0, min(1.0, 1.0 - an))
        pbr["aniso_rot"] = (p.num("aniso_angle", default=0.0)) % 1.0
    return ShaderOut(pbr.build(ctx, label=rec.get("name")))


@register("Standardmaterial", "StandardMaterial")
def conv_standard(ctx, p, rec):
    pbr = PBR()
    pbr["base_color"] = slot_color(ctx, p, ("diffuse",), ("diffusemap",), ("diffusemapenable",),
                                   ("diffusemapamount",), 100.0)
    pbr["roughness"] = 1.0 - min(1.0, p.num("glossiness", default=10.0) / 100.0)
    pbr["spec_level"] = min(1.0, p.num("specularlevel", default=0.0) / 100.0)
    pbr["alpha"] = slot_float(ctx, p, ("opacity",), ("opacitymap",), ("opacitymapenable",),
                              ("opacitymapamount",), 100.0, default=100.0,
                              transform=lambda v: ctx.nb.math("DIVIDE", v, 100.0)
                              if not is_sock(v) else v)
    pbr["normal"] = bump_slot(ctx, p, ("bumpmap",), ("bumpmapenable",), ("bumpmapamount",), 100.0,
                              default_amount=0.3)
    if p.bool("useselfillumcolor"):
        _emission(ctx, pbr, p.color("selfillumcolor", default=(0, 0, 0)), 1.0)
    ctx.report.approximate("Standard materyal -> Principled")
    return ShaderOut(pbr.build(ctx, label=rec.get("name")))


@register("Blend")
def conv_blend(ctx, p, rec):
    a = ctx.material(p.ref("map1"))
    b = ctx.material(p.ref("map2"))
    fac = p.num("mixamount", default=0.0) / 100.0
    mid = p.ref("mask")
    if mid and p.bool("maskenabled", default=True):
        mo = ctx.map(mid, "data")
        if mo:
            fac = map_scalar(ctx, mo)
    return mix_shader(ctx, fac, a, b) or ShaderOut(PBR().build(ctx))


@register("Shellac")
def conv_shellac(ctx, p, rec):
    a = ctx.material(p.ref("shellacmtl1"))
    b = ctx.material(p.ref("shellacmtl2"))
    if a is None or b is None:
        return a or b or ShaderOut(PBR().build(ctx))
    return add_shader(ctx, a, b, p.num("shellaccolorblend", default=100.0) / 100.0)


@register("Multimaterial", "MultiSubMaterial")
def conv_multi(ctx, p, rec):
    # Normalde FBX her alt materyali ayrı slot yapar; iç içe kullanımlarda ilkini al.
    for s in (rec.get("extra") or {}).get("submtls", []):
        m = s.get("mtl")
        if isinstance(m, dict) and m.get("t") == "ref":
            ctx.report.approximate("İç içe Multi/Sub-Object -> ilk alt materyal")
            return ctx.material(m["id"])
    return ShaderOut(PBR().build(ctx))


@register("MatteShadow", "VRayMatteMtl")
def conv_matte(ctx, p, rec):
    out = ShaderOut(PBR(base_color=(0.8, 0.8, 0.8), roughness=1.0, spec_level=0.0).build(ctx))
    out.flags.add("shadow_catcher")
    return out


# =====================================================================  yedek

COLOR_HINTS = ("diffuse", "basecolor", "base_color", "colordiffuse", "color", "albedo")


def generic_material(ctx, p, rec):
    """Bilinmeyen materyal: en makul renk / map / alt materyali bul."""
    for s in (rec.get("extra") or {}).get("submtls", []):
        m = s.get("mtl")
        if isinstance(m, dict) and m.get("t") == "ref":
            sub = ctx.material(m["id"])
            if sub is not None:
                return sub
    col = None
    for k in COLOR_HINTS:
        c = p.color(k)
        if c is not None:
            col = c
            break
    if col is None:
        for k, v in p.d.items():
            if isinstance(v, dict) and v.get("t") == "color" and ("diff" in k or "base" in k or "col" in k):
                col = p.color(k)
                break
    mapped = None
    for k in ("texmap_diffuse", "basetexmap", "texmapdiffuse", "diffusemap", "base_color_map",
              "diffuse_map", "texmap"):
        mid = p.ref(k)
        if mid:
            mo = ctx.map(mid, "color")
            if mo:
                mapped = mo.color
                break
    pbr = PBR(base_color=mapped if mapped is not None else (col or (0.5, 0.5, 0.5)), roughness=0.5)
    return ShaderOut(pbr.build(ctx, label=rec.get("name")))
