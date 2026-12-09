"""Viewport çizimleri.

Boolean vurgusu: Gövde mavi, İkincil turuncu kenar çizgileriyle viewport'ta gösterilir.
Hayalet fillet: sürüklerken gerçek fillet yerine yarı saydam mor bir şerit çizilir.

CAD gövdelerinde mesh üçgenleri değil, gerçek CAD kenarları çizilir (temiz dış hat).
Vurgu yalnızca İkincil alanı doluyken görünür.
"""

import bpy
import gpu
from gpu_extras.batch import batch_for_shader

from . import core, kernel, overlay

COL_BODY = (0.25, 0.62, 1.0, 0.95)    # mavi
COL_TOOL = (1.0, 0.55, 0.10, 0.95)    # turuncu
WIDTH = 2.5

_cache = {}        # obje adı -> (anahtar, çizgi koordinatları)
_handles = []


def _pairs(polys):
    coords = []
    for pts in polys:
        for k in range(len(pts) - 1):
            coords.append(tuple(pts[k]))
            coords.append(tuple(pts[k + 1]))
    return coords


def _cad_lines(ob):
    """CAD gövdesinin kenar çizgileri: hesap sürecinin son tam kalite sonucundan gelir
    (Blender tarafında OCC şekline dokunulmaz)."""
    edges = core._display.get(ob.name, {}).get("edges")
    if not edges:
        return []
    key = ("cad", id(edges))
    hit = _cache.get(ob.name)
    if hit is not None and hit[0] == key:
        return hit[1]
    lines = _pairs(edges)
    _cache[ob.name] = (key, lines)
    return lines


def _mesh_lines(ob):
    mw = ob.matrix_world
    try:
        sig = core.mesh_signature(ob)
    except Exception:
        sig = None
    key = ("mesh", sig, tuple(round(x, 6) for row in mw for x in row))
    hit = _cache.get(ob.name)
    if hit is not None and hit[0] == key:
        return hit[1]
    me = ob.data
    co = [mw @ v.co for v in me.vertices]
    lines = []
    for e in me.edges:
        a, b = e.vertices
        lines.append(tuple(co[a]))
        lines.append(tuple(co[b]))
    _cache[ob.name] = (key, lines)
    return lines


def _draw_sweep(ctx, body):
    """v0.26.0: listede seçili Profil Süpürme'nin araç katısı (turuncu tel): profilin nereye
    oturduğu görülür, açı / kaydırma buna göre ayarlanır."""
    try:
        if body is None or not body.cad.is_cad:
            return
        p = body.cad
        i = p.active_sweep
        if not (0 <= i < len(p.features)) or p.features[i].op != "SWEEP" or \
                not p.features[i].enabled:
            return
        polys = core._display.get(body.name, {}).get("sweeps", {}).get(p.features[i].uid)
        if not polys:
            return
        lines = []
        for P in polys:
            for k in range(len(P) - 1):
                lines.append(tuple(P[k]))
                lines.append(tuple(P[k + 1]))
        if not lines:
            return
        shader = gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR")
        gpu.state.blend_set("ALPHA")
        gpu.state.depth_test_set("NONE")
        batch = batch_for_shader(shader, "LINES", {"pos": lines})
        shader.bind()
        shader.uniform_float("viewportSize", (ctx.region.width, ctx.region.height))
        shader.uniform_float("lineWidth", WIDTH)
        shader.uniform_float("color", COL_TOOL)
        batch.draw(shader)
        gpu.state.blend_set("NONE")
    except Exception as e:
        print("[BlendCAD] süpürme çizilemedi:", e)


def _draw():
    try:
        ctx = bpy.context
        sc = ctx.scene
        if not getattr(sc, "blendcad_bool_highlight", False) or not overlay.markers_visible(ctx):
            return
        body, tool = sc.blendcad_target, sc.blendcad_bool_tool
        if tool is None and body is not None and body.cad.is_cad:
            # Alan boşsa: listede seçili uygulanmış boolean'ın ikincil parçası
            p = body.cad
            i = p.active_bool
            if 0 <= i < len(p.features) and p.features[i].op == "BOOLEAN" and \
                    p.features[i].enabled and p.use_booleans:
                tool = p.features[i].tool
        _draw_sweep(ctx, body)
        if tool is None or not kernel.kernel_available():
            return
        region = ctx.region
        shader = gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR")
        gpu.state.blend_set("ALPHA")
        gpu.state.depth_test_set("NONE")
        for ob, col in ((body, COL_BODY), (tool, COL_TOOL)):
            if ob is None or ob.name not in sc.objects:
                continue
            try:
                if not ob.visible_get():
                    continue
            except Exception:
                pass
            lines = _cad_lines(ob) if ob.cad.is_cad else _mesh_lines(ob)
            if not lines:
                continue
            batch = batch_for_shader(shader, "LINES", {"pos": lines})
            shader.bind()
            shader.uniform_float("viewportSize", (region.width, region.height))
            shader.uniform_float("lineWidth", WIDTH)
            shader.uniform_float("color", col)
            batch.draw(shader)
        gpu.state.blend_set("NONE")
    except Exception as e:
        print("[BlendCAD] boolean vurgusu çizilemedi:", e)


COL_GHOST = (0.85, 0.4, 1.0, 0.30)
COL_GHOST_RIM = (0.95, 0.6, 1.0, 0.95)
_ghost_cache = {}  # obje adı -> (anahtar, tris batch, lines batch)


def _draw_ghosts():
    try:
        ctx = bpy.context
        if not overlay.markers_visible(ctx):
            return
        region = ctx.region
        sc = ctx.scene
        items = [(name, d.get("ghost")) for name, d in list(core._display.items())
                 if d.get("ghost") is not None]
        if not items:
            return
        tri_sh = gpu.shader.from_builtin("UNIFORM_COLOR")
        line_sh = gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR")
        gpu.state.blend_set("ALPHA")
        gpu.state.depth_test_set("NONE")
        gpu.state.depth_mask_set(False)
        for name, g in items:
            ob = sc.objects.get(name)
            if ob is None:
                continue
            try:
                if not ob.visible_get():
                    continue
            except Exception:
                pass
            key = id(g)
            hit = _ghost_cache.get(name)
            if hit is None or hit[0] != key:
                tb = batch_for_shader(tri_sh, "TRIS", {"pos": g["verts"].tolist()},
                                      indices=g["tris"].tolist())
                lb = batch_for_shader(line_sh, "LINES", {"pos": g["lines"].tolist()}) \
                    if len(g["lines"]) else None
                hit = (key, tb, lb)
                _ghost_cache[name] = hit
            _, tb, lb = hit
            tri_sh.bind()
            tri_sh.uniform_float("color", COL_GHOST)
            tb.draw(tri_sh)
            if lb is not None:
                line_sh.bind()
                line_sh.uniform_float("viewportSize", (region.width, region.height))
                line_sh.uniform_float("lineWidth", 1.5)
                line_sh.uniform_float("color", COL_GHOST_RIM)
                lb.draw(line_sh)
        gpu.state.depth_mask_set(True)
        gpu.state.blend_set("NONE")
    except Exception as e:
        print("[BlendCAD] hayalet fillet çizilemedi:", e)


COL_ERR = (1.0, 0.38, 0.32, 1.0)
COL_ERR_BG = (0.0, 0.0, 0.0, 0.55)


def error_lines(scene, limit=5):
    """Görünür CAD gövdelerinde başarısız yüzey / işlemler: ['gövde · ad: sebep'] (v0.25.4).
    Önce bu hatalar yalnızca panelde ve durum satırında yazıyordu, gözden kaçıyordu."""
    out = []
    for ob in getattr(scene, "objects", ()):
        try:
            props = ob.cad
            if not props.is_cad or not ob.visible_get():
                continue
        except Exception:
            continue
        for p in props.patches:
            if p.enabled and (not p.ok or "UYARI" in (p.info or "")):
                info = p.info if not p.ok else p.info[p.info.index("UYARI"):]
                out.append(f"{ob.name} · {p.name}: {info}")
        for f in props.features:
            if f.enabled and not f.ok:
                out.append(f"{ob.name} · {f.name}: {short_error(f.info)}")
    if len(out) > limit:
        out = out[:limit - 1] + [f"… ve {len(out) - limit + 1} hata daha (N paneli)"]
    return [t if len(t) <= 140 else t[:137] + "…" for t in out]


SOURCE_LABELS = ("Model kaynaklı", "Geometrik olarak mümkün değil", "Ölçü sınırı",
                 "Çekirdek sınırı (OCC)")


def short_error(info):
    """Görünüm uyarısı için kısa biçim: önce kaynak (v0.26.0), sonra ilk cümle — uzun teşhis
    metni 140 karakterde kesilince kaynak görünmüyordu."""
    info = info or ""
    for src in SOURCE_LABELS:
        if src + ":" in info:
            pre, post = info.split(src + ":", 1)
            pre = pre.replace("Hesaplanamadı", "").strip(" ·:")
            first = post.strip().split(" · ")[0]
            return f"[{src}] " + (pre + " — " if pre else "") + first
    return info


def _draw_errors():
    try:
        if not overlay.markers_visible():
            return
        import blf
        region = bpy.context.region
        lines = error_lines(bpy.context.scene)
        if not lines or region is None:
            return
        sc = bpy.context.preferences.system.ui_scale
        size = int(13 * sc)
        x = 20 * sc
        y = region.height - 70 * sc
        blf.size(0, size)
        w = max(blf.dimensions(0, "⚠ " + t)[0] for t in lines) + 16 * sc
        h = (len(lines) + 1) * size * 1.45
        try:
            sh = gpu.shader.from_builtin("UNIFORM_COLOR")
            co = [(x - 8 * sc, y + size * 1.2), (x - 8 * sc + w, y + size * 1.2),
                  (x - 8 * sc + w, y - h + size), (x - 8 * sc, y - h + size)]
            gpu.state.blend_set("ALPHA")
            b = batch_for_shader(sh, "TRI_FAN", {"pos": co})
            sh.bind()
            sh.uniform_float("color", COL_ERR_BG)
            b.draw(sh)
        except Exception:
            pass
        blf.color(0, *COL_ERR)
        blf.position(0, x, y, 0)
        blf.draw(0, "BlendCAD: hata / uyarı")
        for i, t in enumerate(lines):
            blf.position(0, x, y - (i + 1) * size * 1.45, 0)
            blf.draw(0, "⚠ " + t)
        gpu.state.blend_set("NONE")
    except Exception as e:
        print("[BlendCAD] hata uyarısı çizilemedi:", e)


def register():
    _handles.append(bpy.types.SpaceView3D.draw_handler_add(_draw, (), "WINDOW", "POST_VIEW"))
    # v0.30.0: hata / uyarılar BlendCAD bildirim merkezinde (sol alt); sol üst liste kalktı
    _handles.append(bpy.types.SpaceView3D.draw_handler_add(_draw_ghosts, (), "WINDOW",
                                                           "POST_VIEW"))


def unregister():
    while _handles:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_handles.pop(), "WINDOW")
        except Exception:
            pass
    _cache.clear()
    _ghost_cache.clear()
