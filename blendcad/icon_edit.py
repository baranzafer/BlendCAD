"""Simge düzenleyici (v0.50.0): şeritteki bir simgeyi Blender içinde düzenle.

Şerit düğmesine sağ tık -> "Simgeyi düzenle": geçici, boş bir sahne açılır (asıl sahneye
dokunulmaz). Simge, sınır kutusunun (±1) içinde zemine serili Bézier eğrileri olarak durur;
her eğri bir katmandır ve kendi rengi / kalınlığı olabilir. Görünümde altta her zaman görünen
bir araç çubuğu vardır: Kaydet (anında şeride işler, düzenleyici açık kalır), Kaydet ve çık,
Vazgeç, yeni çizgi, varsayılana dön, kalınlık −/+ ve renkler (seçili çizgilere; seçim yoksa
hepsine). Sol altta simge şeritteki boylarında, normal / seçili / sönük zeminlerde canlı
görünür. Aynı denetimler N paneli › BlendCAD sekmesinde de var.

Eğriler, ağ kenarları, yazı ve Grease Pencil çizgileri alınır. Değiştirilen simgeler
icon_store (JSON) dosyasına yazılır; değişmeyenler koddan gelir.
"""

import os
import time

import bpy
from mathutils import Vector, geometry

from . import icon_raster, icon_store, ribbon_data, ribbon_icons

K = 1.0                         # simge kutusunun yarı boyu (sahne birimi): kutu 2×2
REACH = 1.6                     # bunun dışındaki çizgiler simgeye girmez (kutu = 1.0)
FRAME = "Simge sınırı"          # (v0.49.0 sahneleri için: bu adla başlayan nesne alınmaz)
PROP = "blendcad_icon_edit"
BACK = "blendcad_icon_back"
FILE_NAME = "blendcad_icons.json"
REF_PX = 24.0                   # düzenleyicide kalınlığın gösterildiği simge boyu (px)
GRAY = (0.90, 0.90, 0.92)       # şerit rengi katmanların düzenleyicideki rengi
BG = (0.135, 0.135, 0.145)

SWATCHES = (
    (None, "Şerit rengi (duruma göre açık / sönük / seçili)"),
    ((0.97, 0.66, 0.22), "Turuncu"),
    ((0.33, 0.60, 0.98), "Mavi"),
    ((0.35, 0.78, 0.48), "Yeşil"),
    ((0.93, 0.33, 0.31), "Kırmızı"),
    ((0.98, 0.85, 0.25), "Sarı"),
    ((1.0, 1.0, 1.0), "Beyaz"),
)

_STATE = {"draw": None, "view": None, "layers": None, "ver": 0, "shading": {},
          "bar": [], "hover": None, "flash": None, "modal": False}


# ---------------------------------------------------------------- tercihler / dosya

def _prefs():
    try:
        a = bpy.context.preferences.addons.get(__package__)
        return a.preferences if a else None
    except Exception:
        return None


PATH_OVERRIDE = [None]          # testler için


def file_path():
    if PATH_OVERRIDE[0]:
        return PATH_OVERRIDE[0]
    try:
        d = bpy.utils.extension_path_user(__package__, path="", create=True)
    except Exception:
        d = bpy.utils.user_resource("CONFIG", path="blendcad", create=True)
    return os.path.join(d, FILE_NAME)


def stroke():
    p = _prefs()
    return float(getattr(p, "icon_stroke", 0.8)) if p else 0.8


def sync_prefs(*_args):
    ribbon_icons.STROKE = stroke()
    icon_store.set_path(file_path())
    icon_raster.clear()
    sc = _edit_scene()
    if sc is not None:
        for ob in sc.objects:
            _style(ob)
    redraw_all()


def redraw_all():
    """Bütün pencerelerdeki 3B görünümler (şerit, N paneli dahil) yeniden çizilsin."""
    try:
        for w in bpy.context.window_manager.windows:
            for a in w.screen.areas:
                a.tag_redraw()
    except Exception:
        pass


def _title(name):
    for n, label in ribbon_icons.catalog():
        if n == name:
            return label
    return name


def _edit_scene(context=None):
    try:
        sc = (context or bpy.context).scene
    except Exception:
        return None
    return sc if sc is not None and sc.get(PROP) else None


# ---------------------------------------------------------------- katman özellikleri

def _on_stroke(self, context):
    ob = self.id_data
    _style(ob)
    _touch()


class BLENDCAD_IconStroke(bpy.types.PropertyGroup):
    use_color: bpy.props.BoolProperty(
        name="Özel renk", default=False, update=_on_stroke,
        description="Kapalı: şeridin simge rengi (duruma göre açık / sönük / seçili). "
        "Açık: bu çizgi hep aşağıdaki renkte")
    color: bpy.props.FloatVectorProperty(
        name="Renk", subtype="COLOR", size=3, min=0.0, max=1.0,
        default=(0.97, 0.66, 0.22), update=_on_stroke)
    width: bpy.props.FloatProperty(
        name="Kalınlık", description="Bu çizginin kalınlık çarpanı (genel kalınlığın üstüne)",
        default=1.0, min=0.3, max=3.0, step=10, precision=2, update=_on_stroke)


def _style(ob):
    """Katmanın düzenleyicideki görünüşü: eğri kalınlığı ve rengi simgedeki gibi."""
    st = getattr(ob, "blendcad_icon", None)
    if st is None or ob.name.startswith(FRAME):
        return
    col = tuple(st.color) if st.use_color else GRAY
    try:
        ob.color = col + (1.0,)
    except Exception:
        pass
    if ob.type == "CURVE":
        px = 2.0 * K / REF_PX                          # bir pikselin sahne boyu
        ob.data.bevel_depth = 0.5 * 1.5 * stroke() * st.width * px
        ob.data.bevel_resolution = 3
        ob.data.use_fill_caps = True


def _touch():
    sc = _edit_scene()
    if sc is not None:
        _refresh_preview(sc, None)
    redraw_all()


# ---------------------------------------------------------------- sahne <-> simge

def _build_curve(label, pairs):
    cu = bpy.data.curves.new(label, "CURVE")
    cu.dimensions = "3D"
    cu.resolution_u = 12
    for ch in _chains(pairs):
        pts = [Vector((x * K, y * K, 0.0)) for x, y in ch]
        closed = len(pts) > 2 and (pts[0] - pts[-1]).length < 1e-5
        if closed:
            pts = pts[:-1]
        sp = cu.splines.new("BEZIER")
        sp.bezier_points.add(len(pts) - 1)
        for bp, co in zip(sp.bezier_points, pts):
            bp.co = co
            bp.handle_left_type = bp.handle_right_type = "VECTOR"
        sp.use_cyclic_u = closed
    return cu


def _chains(segs, eps=1e-6):
    out = []
    for i in range(0, len(segs) - 1, 2):
        a, b = segs[i], segs[i + 1]
        if out and abs(out[-1][-1][0] - a[0]) < eps and abs(out[-1][-1][1] - a[1]) < eps:
            out[-1].append(b)
        else:
            out.append([a, b])
    return out


def _add_layer(sc, pairs, color=None, width=1.0, label=None):
    n = sum(1 for o in sc.objects if not o.name.startswith(FRAME)) + 1
    label = label or f"Çizgi {n}"
    ob = bpy.data.objects.new(label, _build_curve(label, pairs))
    sc.collection.objects.link(ob)
    st = ob.blendcad_icon
    st.use_color = color is not None
    if color is not None:
        st.color = color
    st.width = width
    _style(ob)
    return ob


def _fill_scene(sc, name, builtin=False):
    for ob in list(sc.objects):
        if not ob.name.startswith(FRAME):
            data = ob.data
            bpy.data.objects.remove(ob)
            if data is not None and data.users == 0 and isinstance(data, bpy.types.Curve):
                bpy.data.curves.remove(data)
    layers = [(ribbon_icons.builtin_lines(name), None, 1.0)] if builtin else \
        ribbon_icons.icon_layers(name)
    obs = [_add_layer(sc, pairs, col, w) for pairs, col, w in layers if pairs]
    return obs


def _bezier_points(sp, mw, res):
    bps = list(sp.bezier_points)
    pairs = list(zip(bps, bps[1:]))
    if sp.use_cyclic_u and len(bps) > 1:
        pairs.append((bps[-1], bps[0]))
    out = []
    for a, b in pairs:
        if a.handle_right_type == "VECTOR" and b.handle_left_type == "VECTOR":
            seg = [a.co, b.co]
        else:
            seg = geometry.interpolate_bezier(a.co, a.handle_right, b.handle_left, b.co, res + 1)
        q = [mw @ Vector(p) for p in seg]
        out.append(q)
    return out


def _poly(pts):
    segs = []
    for a, b in zip(pts, pts[1:]):
        segs += [(a.x, a.y), (b.x, b.y)]
    return segs


def _object_segs(ob, depsgraph):
    """Bir nesnenin çizgileri (dünya XY), nokta çiftleri."""
    mw = ob.matrix_world
    segs = []
    t = ob.type
    if t == "CURVE":
        res = max(4, ob.data.resolution_u)
        for sp in ob.data.splines:
            if sp.type == "BEZIER":
                for q in _bezier_points(sp, mw, res):
                    segs += _poly(q)
            else:
                pts = [mw @ Vector(p.co[:3]) for p in sp.points]
                if sp.use_cyclic_u and len(pts) > 2:
                    pts.append(pts[0])
                segs += _poly(pts)
        if segs:
            return segs
    if t in ("CURVE", "MESH", "FONT", "SURFACE"):
        ev = ob.evaluated_get(depsgraph)
        try:
            me = ev.to_mesh()
        except Exception:
            me = None
        if me is not None:
            use = {}
            for poly in me.polygons:
                for ek in poly.edge_keys:
                    use[ek] = use.get(ek, 0) + 1
            for e in me.edges:
                if use.get(e.key, 0) <= 1:            # tel ya da sınır kenarı
                    a = mw @ me.vertices[e.vertices[0]].co
                    b = mw @ me.vertices[e.vertices[1]].co
                    segs += [(a.x, a.y), (b.x, b.y)]
            ev.to_mesh_clear()
        return segs
    if t == "GREASEPENCIL":                           # Blender 4.3+
        for layer in ob.data.layers:
            if layer.hide:
                continue
            fr = layer.current_frame()
            if fr is None:
                continue
            for st in fr.drawing.strokes:
                pts = [mw @ Vector(p.position) for p in st.points]
                if st.cyclic and len(pts) > 2:
                    pts.append(pts[0])
                segs += _poly(pts)
    if t == "GPENCIL":                                # eski Grease Pencil
        for layer in ob.data.layers:
            if layer.hide or layer.active_frame is None:
                continue
            for st in layer.active_frame.strokes:
                pts = [mw @ Vector(p.co) for p in st.points]
                if st.use_cyclic and len(pts) > 2:
                    pts.append(pts[0])
                segs += _poly(pts)
    return segs


def _clip_pairs(pairs):
    keep, outside = [], 0
    for i in range(0, len(pairs) - 1, 2):
        a = (pairs[i][0] / K, pairs[i][1] / K)
        b = (pairs[i + 1][0] / K, pairs[i + 1][1] / K)
        if max(abs(a[0]), abs(a[1]), abs(b[0]), abs(b[1])) > REACH:
            outside += 1
            continue
        if abs(a[0] - b[0]) + abs(a[1] - b[1]) < 1e-6:
            continue
        keep.append([round(a[0], 4), round(a[1], 4), round(b[0], 4), round(b[1], 4)])
    return keep, outside


def scene_icon(scene, depsgraph):
    """Sahnedeki görünür çizgiler -> (simge sözlüğü, kutunun dışında kalan parça sayısı)."""
    strokes, outside = [], 0
    for ob in scene.objects:
        if ob.name.startswith(FRAME) or not ob.visible_get():
            continue
        segs, out = _clip_pairs(_object_segs(ob, depsgraph))
        outside += out
        if not segs:
            continue
        st = getattr(ob, "blendcad_icon", None)
        strokes.append({"segs": segs,
                        "color": list(st.color) if st is not None and st.use_color else None,
                        "width": float(st.width) if st is not None else 1.0})
    return {"strokes": strokes}, outside


def scene_segs(scene, depsgraph):
    """Uyumluluk: düz nokta çiftleri ve dışarıda kalan sayısı."""
    icon, outside = scene_icon(scene, depsgraph)
    return icon_store.flat(icon), outside


def _layers_of(icon):
    return [(icon_store.flat({"strokes": [st]}), st["color"], st["width"])
            for st in icon["strokes"]]


# ---------------------------------------------------------------- canlı önizleme

def _refresh_preview(scene, depsgraph):
    try:
        dg = depsgraph or bpy.context.evaluated_depsgraph_get()
        _STATE["layers"] = _layers_of(scene_icon(scene, dg)[0])
    except Exception:
        _STATE["layers"] = []
    _STATE["ver"] += 1


@bpy.app.handlers.persistent
def _on_depsgraph(scene, depsgraph=None):
    # önizleme burada hesaplanır, çizimde değil (çizim sırasında depsgraph değerlendirilmez)
    if scene is not None and scene.get(PROP) and depsgraph is not None:
        _refresh_preview(scene, depsgraph)


# ---------------------------------------------------------------- görünüm: kutu ve ızgara

def _draw_view():
    ctx = bpy.context
    if _edit_scene(ctx) is None or ctx.region is None:
        return
    import gpu
    from gpu_extras.batch import batch_for_shader
    sh = gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR")

    def lines(pts, col, w):
        b = batch_for_shader(sh, "LINES", {"pos": pts})
        sh.bind()
        sh.uniform_float("viewportSize", (ctx.region.width, ctx.region.height))
        sh.uniform_float("lineWidth", w)
        sh.uniform_float("color", col)
        b.draw(sh)
    gpu.state.blend_set("ALPHA")
    grid = []
    for k in range(-3, 4):
        t = k * K / 4
        grid += [(t, -K, 0), (t, K, 0), (-K, t, 0), (K, t, 0)]
    lines(grid, (1, 1, 1, 0.06), 1.0)
    lines([(0, -K, 0), (0, K, 0), (-K, 0, 0), (K, 0, 0)], (1, 1, 1, 0.12), 1.0)
    box = [(-K, -K, 0), (K, -K, 0), (K, -K, 0), (K, K, 0), (K, K, 0), (-K, K, 0),
           (-K, K, 0), (-K, -K, 0)]
    lines(box, (0.33, 0.60, 0.98, 0.9), 1.6)
    gpu.state.blend_set("NONE")


# ---------------------------------------------------------------- görünüm: araç çubuğu + önizleme

def _targets(sc):
    obs = [o for o in sc.objects if not o.name.startswith(FRAME)]
    sel = [o for o in obs if o.select_get()]
    return sel or obs


def _bar_items(sc):
    """(tür, kimlik, metin / renk, ipucu) öğeleri; '|' ayraç."""
    act = sc.view_layers[0].objects.active if sc.view_layers else None
    st = getattr(act, "blendcad_icon", None) if act else None
    w = st.width if st is not None else 1.0
    items = [
        ("btn", "save", "Kaydet", "Simgeyi kaydet, şeritte hemen görünsün (düzenleyici açık kalır)"),
        ("btn", "save_exit", "Kaydet ve çık", "Kaydet ve asıl sahneye dön"),
        ("btn", "cancel", "Vazgeç", "Kaydetmeden asıl sahneye dön"),
        ("sep",), ("btn", "add", "+ Çizgi", "Yeni çizgi katmanı (Bézier) ekle"),
        ("btn", "default", "Varsayılan", "Kodun varsayılan çizimine dön (kaydedince geçer)"),
        ("sep",), ("lbl", None, "Kalınlık", None),
        ("btn", "w-", "−", "Seçili çizgileri incelt (seçim yoksa hepsini)"),
        ("val", None, f"{w:.2f}", None),
        ("btn", "w+", "+", "Seçili çizgileri kalınlaştır (seçim yoksa hepsini)"),
        ("sep",), ("lbl", None, "Renk", None),
    ]
    for k, (col, tip) in enumerate(SWATCHES):
        items.append(("sw", k, col, tip))
    return items


def _paint_bar(p, region, s, sc):
    from . import ribbon
    items = _bar_items(sc)
    fs = int(10 * s)
    H = 28 * s
    pad = 6 * s
    widths = []
    for it in items:
        if it[0] == "sep":
            widths.append(9 * s)
        elif it[0] == "sw":
            widths.append(H)
        elif it[0] in ("lbl", "val"):
            widths.append(p.measure(it[2], fs)[0] + 6 * s)
        else:
            widths.append(max(H, p.measure(it[2], fs)[0] + 18 * s))
    W = sum(widths) + pad * (len(items) + 1)
    x0 = max(8 * s, (region.width - W) / 2)
    y0 = 14 * s
    y1 = y0 + H + 2 * pad
    p.rect(x0 + 2 * s, y0 - 3 * s, x0 + W + 2 * s, y1 - 3 * s, ribbon.COL_SHADOW, 8 * s)
    p.rect(x0, y0, x0 + W, y1, ribbon.COL_BG, 8 * s)
    p.outline(x0, y0, x0 + W, y1, ribbon.COL_BORDER, 8 * s, 1.0)
    name = sc[PROP]
    flash = _STATE["flash"]
    head = f"Simge düzenleme · {_title(name)} ({name})"
    if flash and time.monotonic() - flash[1] < 2.5:
        head = flash[0]
    p.text(x0 + 4 * s, y1 + 8 * s, head, ribbon.COL_TEXT, int(11 * s), bold=True)
    rects = []
    x = x0 + pad
    by0, by1 = y0 + pad, y1 - pad
    cy = (by0 + by1) / 2
    for it, w in zip(items, widths):
        kind = it[0]
        r = (x, by0, x + w, by1)
        hov = kind in ("btn", "sw") and _STATE["hover"] == (kind, it[1])
        if kind == "sep":
            p.rect(x + w / 2, by0 + 3 * s, x + w / 2 + 1, by1 - 3 * s, ribbon.COL_SEP, 0)
        elif kind in ("lbl", "val"):
            p.text(x + 3 * s, cy - 4 * s, it[2], ribbon.COL_TEXT if kind == "val" else
                   ribbon.COL_TEXT_DIM, fs)
        elif kind == "sw":
            col = it[2]
            c = (col + (1.0,)) if col else (0.30, 0.30, 0.33, 1.0)
            m = 3 * s
            p.rect(r[0] + m, r[1] + m, r[2] - m, r[3] - m, c, (w - 2 * m) / 2)
            if col is None:
                p.text(r[0] + w / 2 - 3 * s, cy - 4 * s, "Ş", ribbon.COL_TEXT, int(9 * s))
            p.outline(r[0] + 1, r[1] + 1, r[2] - 1, r[3] - 1,
                      ribbon.COL_ACCENT if hov else ribbon.COL_BORDER, w / 2, 1.2)
            rects.append((r, it))
        else:
            main = it[1] in ("save", "save_exit")
            bg = ribbon.COL_ACTIVE if main else (ribbon.COL_HOVER if hov else (0.19, 0.19, 0.21, 1))
            if main and hov:
                bg = (0.26, 0.50, 0.86, 1.0)
            p.rect(r[0], r[1], r[2], r[3], bg, 5 * s)
            if hov:
                p.outline(r[0], r[1], r[2], r[3], ribbon.COL_ACCENT, 5 * s, 1.0)
            tw = p.measure(it[2], fs)[0]
            p.text((r[0] + r[2]) / 2 - tw / 2, cy - 4 * s, it[2], ribbon.COL_TEXT, fs)
            rects.append((r, it))
        x += w + pad
    # ipucu
    hv = _STATE["hover"]
    for r, it in rects:
        if hv == (it[0], it[1]) and it[3]:
            p.text(x0 + 4 * s, y0 - 14 * s if y0 > 20 * s else y1 + 26 * s, it[3],
                   ribbon.COL_TEXT_DIM, int(9 * s))
    return (x0, y0, x0 + W, y1), rects


def _paint_preview(p, s, top):
    from . import ribbon
    layers = _STATE["layers"] or []
    sizes = (16, 20, 26, 34, 48)
    pad = 10 * s
    rows = (("Normal", ribbon.COL_BG, ribbon.COL_ICON),
            ("Seçili", ribbon.COL_ACTIVE, ribbon.COL_TEXT),
            ("Sönük", ribbon.COL_BG, ribbon.COL_ICON_DIM))
    rh = 62 * s
    lw = 46 * s
    w = lw + sum(sz * s for sz in sizes) + pad * (len(sizes) + 1)
    h = rh * len(rows) + pad + 18 * s
    x0, y0 = 14 * s, top + 48 * s
    p.rect(x0 + 2 * s, y0 - 3 * s, x0 + w + 2 * s, y0 + h - 3 * s, ribbon.COL_SHADOW, 8 * s)
    p.rect(x0, y0, x0 + w, y0 + h, ribbon.COL_CARD, 8 * s)
    p.outline(x0, y0, x0 + w, y0 + h, ribbon.COL_BORDER, 8 * s, 1.0)
    p.text(x0 + pad, y0 + h - 15 * s, "Önizleme (şeritteki boylar)", ribbon.COL_TEXT_DIM,
           int(9 * s))
    tag = ("__edit__", _STATE["ver"])
    for i, (label, bg, col) in enumerate(rows):
        ry0 = y0 + pad / 2 + (len(rows) - 1 - i) * rh
        cy = ry0 + rh / 2
        p.text(x0 + pad, cy - 4 * s, label, ribbon.COL_TEXT_DIM, int(9 * s))
        x = x0 + lw + pad
        for sz in sizes:
            d = sz * s
            p.rect(x - 4 * s, cy - d / 2 - 4 * s, x + d + 4 * s, cy + d / 2 + 4 * s, bg, 4 * s)
            icon_raster.draw(tag, x + d / 2, cy, d, col,
                             1.5 * stroke() * max(1.0, sz / 30.0), layers=layers)
            x += d + pad


def _draw_overlay():
    ctx = bpy.context
    sc = _edit_scene(ctx)
    region = ctx.region
    if sc is None or region is None:
        return
    import gpu
    from .blendcad import GPUPainter
    s = ctx.preferences.system.ui_scale or 1.0
    p = GPUPainter(region.width, region.height)
    gpu.state.blend_set("ALPHA")
    try:
        box, rects = _paint_bar(p, region, s, sc)
        _paint_preview(p, s, box[3])
        bar = [((r[0] + region.x, r[1] + region.y, r[2] + region.x, r[3] + region.y), it)
               for r, it in rects]
        key = region.as_pointer()
        _STATE["bar"] = [b for b in _STATE["bar"] if b[0] != key] + [(key, bar)]
    except Exception as e:  # pragma: no cover
        print("[BlendCAD] simge düzenleyici çizilemedi:", e)
    gpu.state.blend_set("NONE")


def _bar_hit(mx, my):
    for _key, bar in _STATE["bar"]:
        for r, it in bar:
            if r[0] <= mx <= r[2] and r[1] <= my <= r[3]:
                return it
    return None


def _handler_on():
    if _STATE["draw"] is None:
        _STATE["draw"] = bpy.types.SpaceView3D.draw_handler_add(
            _draw_overlay, (), "WINDOW", "POST_PIXEL")
        _STATE["view"] = bpy.types.SpaceView3D.draw_handler_add(
            _draw_view, (), "WINDOW", "POST_VIEW")
    if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)


def _handler_off():
    if _STATE["draw"] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_STATE["draw"], "WINDOW")
        bpy.types.SpaceView3D.draw_handler_remove(_STATE["view"], "WINDOW")
        _STATE["draw"] = _STATE["view"] = None
    _STATE["bar"] = []
    if _on_depsgraph in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph)


# ---------------------------------------------------------------- eylemler

def act(context, action, arg=None):
    """Araç çubuğu / N paneli eylemleri. Dönüş: bildirim metni ya da None."""
    sc = _edit_scene(context)
    if sc is None:
        return None
    if action == "save":
        return save_icon(context)
    if action == "save_exit":
        msg = save_icon(context)
        close_editor(context, False)
        return msg
    if action == "cancel":
        return close_editor(context, False)
    if action == "add":
        _mode_object(context)
        for o in sc.objects:
            o.select_set(False)
        ob = _add_layer(sc, [(-0.5, 0.0), (0.5, 0.0)])
        ob.select_set(True)
        sc.view_layers[0].objects.active = ob
        _touch()
        return "Yeni çizgi eklendi: Tab ile düzenle"
    if action == "default":
        _mode_object(context)
        _fill_scene(sc, sc[PROP], builtin=True)
        _touch()
        return "Varsayılan çizim yüklendi (Kaydet ile geçerli olur)"
    if action in ("w-", "w+"):
        d = 0.1 if action == "w+" else -0.1
        for ob in _targets(sc):
            st = ob.blendcad_icon
            st.width = max(0.3, min(3.0, round(st.width + d, 2)))
        return None
    if action == "color":
        col = SWATCHES[arg][0]
        for ob in _targets(sc):
            st = ob.blendcad_icon
            st.use_color = col is not None
            if col is not None:
                st.color = col
        return None
    return None


def _flash(text):
    _STATE["flash"] = (text, time.monotonic())


def _mode_object(context):
    if context.mode != "OBJECT":
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
        except Exception:
            pass


def save_icon(context):
    sc = _edit_scene(context)
    if sc is None:
        return "Düzenlenen simge yok"
    name = sc[PROP]
    _mode_object(context)
    icon, outside = scene_icon(sc, context.evaluated_depsgraph_get())
    if not icon["strokes"]:
        _flash("Simge boş: kaydedilmedi")
        return "Simge boş: kaydedilmedi (kutunun içine çizgi çiz)"
    icon_store.set_path(file_path())
    same = _same_as_builtin(name, icon)
    icon_store.put(name, None if same else icon)
    icon_raster.clear()
    msg = f"Kaydedildi: {_title(name)}" + (" (varsayılanla aynı)" if same else "")
    if outside:
        msg += f" · {outside} parça kutunun çok dışında, alınmadı"
    _flash("✓ " + msg)
    redraw_all()
    return msg


def _same_as_builtin(name, icon):
    if len(icon["strokes"]) != 1:
        return False
    st = icon["strokes"][0]
    if st["color"] is not None or abs(st["width"] - 1.0) > 1e-6:
        return False
    a = sorted(tuple(round(v, 3) for v in s) for s in st["segs"])
    b = icon_store.from_pairs(ribbon_icons.builtin_lines(name))["strokes"][0]["segs"]
    b = sorted(tuple(round(v, 3) for v in s) for s in b
               if abs(s[0] - s[2]) + abs(s[1] - s[3]) > 1e-9)
    if len(a) != len(b):
        return False
    return all(max(abs(u - v) for u, v in zip(x, y)) < 2e-3 for x, y in zip(a, b))


# ---------------------------------------------------------------- aç / kapat

def _setup_views(context):
    from mathutils import Quaternion
    for area in context.screen.areas:
        if area.type != "VIEW_3D":
            continue
        sp = area.spaces.active
        sh = sp.shading
        key = sp.as_pointer()
        if key not in _STATE["shading"]:
            _STATE["shading"][key] = (sh.type, sh.light, sh.color_type, sh.background_type,
                                      tuple(sh.background_color), sp.overlay.show_floor,
                                      sp.overlay.show_axis_x, sp.overlay.show_axis_y)
        sh.type = "SOLID"
        sh.light = "FLAT"
        sh.color_type = "OBJECT"
        sh.background_type = "VIEWPORT"
        sh.background_color = BG
        sp.overlay.show_floor = False
        sp.overlay.show_axis_x = sp.overlay.show_axis_y = False
        r3 = sp.region_3d
        r3.view_perspective = "ORTHO"
        r3.view_rotation = Quaternion((1.0, 0.0, 0.0, 0.0))
        r3.view_location = (0.0, 0.0, 0.0)
        r3.view_distance = 3.4 * K
        area.tag_redraw()


def _restore_views(context):
    for area in context.screen.areas:
        if area.type != "VIEW_3D":
            continue
        sp = area.spaces.active
        old = _STATE["shading"].pop(sp.as_pointer(), None)
        if old is None:
            continue
        sh = sp.shading
        try:
            (sh.type, sh.light, sh.color_type, sh.background_type, bgc,
             sp.overlay.show_floor, sp.overlay.show_axis_x, sp.overlay.show_axis_y) = old
            sh.background_color = bgc
        except Exception:
            pass
        area.tag_redraw()


def start_bar(context, win=None):
    """Araç çubuğunun tıklamalarını alan modal (görünümdeki bir alanda başlatılır)."""
    if _STATE["modal"] or bpy.app.background:
        return
    win = win or context.window
    for area in win.screen.areas:
        if area.type == "VIEW_3D":
            region = next((r for r in area.regions if r.type == "WINDOW"), None)
            if region is None:
                continue
            with context.temp_override(window=win, area=area, region=region):
                bpy.ops.blendcad.icon_bar("INVOKE_DEFAULT")
            return


def open_editor(context, name):
    if _edit_scene(context) is not None:
        return "Zaten bir simge düzenleniyor: önce Kaydet ya da Vazgeç"
    _mode_object(context)
    icon_store.set_path(file_path())
    win = context.window
    back = win.scene
    sc = bpy.data.scenes.new(f"BlendCAD simge · {name}")
    sc[PROP] = name
    sc[BACK] = back.name
    sc.unit_settings.system = "NONE"
    obs = _fill_scene(sc, name)
    win.scene = sc
    for o in sc.objects:
        o.select_set(False)
    if obs:
        sc.view_layers[0].objects.active = obs[0]
    _STATE["layers"] = ribbon_icons.icon_layers(name)
    _STATE["ver"] += 1
    _STATE["flash"] = None
    _handler_on()
    _setup_views(context)
    try:
        start_bar(context)
    except Exception as e:  # pragma: no cover
        print("[BlendCAD] simge araç çubuğu hemen başlatılamadı:", e)
    if not _STATE["modal"]:
        win_ptr = win.as_pointer()

        def later():
            for w in bpy.context.window_manager.windows:
                if w.as_pointer() == win_ptr:
                    try:
                        start_bar(bpy.context, w)
                    except Exception as e:  # pragma: no cover
                        print("[BlendCAD] simge araç çubuğu başlatılamadı:", e)
            return None
        bpy.app.timers.register(later, first_interval=0.05)
    return None


def close_editor(context, save):
    sc = _edit_scene(context)
    if sc is None:
        return "Düzenlenen simge yok"
    msg = save_icon(context) if save else "Simge düzenleme bırakıldı"
    _mode_object(context)
    back = bpy.data.scenes.get(sc.get(BACK, "")) or next(
        (s for s in bpy.data.scenes if s != sc and not s.get(PROP)), None)
    if back is not None:
        context.window.scene = back
    _restore_views(context)
    _remove_scene(sc)
    if not any(s.get(PROP) for s in bpy.data.scenes):
        _handler_off()
    redraw_all()
    return msg


def _remove_scene(sc):
    obs = list(sc.objects)
    datas = [o.data for o in obs if o.data is not None]
    for o in obs:
        if len(o.users_scene) <= 1:
            bpy.data.objects.remove(o)
    colls = [getattr(bpy.data, n, None) for n in
             ("curves", "meshes", "grease_pencils", "grease_pencils_v3")]
    for d in datas:
        if d.users:
            continue
        for coll in colls:
            if coll is not None and coll.get(d.name) == d:
                try:
                    coll.remove(d)
                except Exception:
                    pass
                break
    bpy.data.scenes.remove(sc)


def reset_icon(name):
    icon_store.set_path(file_path())
    icon_store.remove(name)
    icon_raster.clear()
    redraw_all()


# ---------------------------------------------------------------- şerit sağ tık menüsü

def ribbon_menu(rb, kind, ident):
    """Şerit düğmesi / türü için (başlık, simge, öğeler) ya da None."""
    if kind == "btn":
        b = rb._btn(ident)
        cur = rb.current(b) if b else None
    elif kind == "fly":
        cur = ribbon_data.find(ident)
    else:
        return None
    if not cur:
        return None
    icon = cur["icon"]

    def edit():
        bpy.ops.blendcad.icon_edit("EXEC_DEFAULT", name=icon)

    def reset():
        bpy.ops.blendcad.icon_reset("EXEC_DEFAULT", name=icon)

    items = [
        {"head": f"Simge · {icon}"},
        {"id": "icon_edit", "text": "Simgeyi düzenle…", "icon": "PEN", "fn": edit},
        {"id": "icon_reset", "text": "Varsayılan simgeye dön", "icon": "SK_UNDO", "fn": reset,
         "enabled": icon_store.get(icon) is not None},
    ]
    return cur["title"], icon, items


# ---------------------------------------------------------------- operatörler

class BLENDCAD_OT_icon_edit(bpy.types.Operator):
    """Simgeyi boş bir sahnede eğri olarak düzenle; Kaydet ile şeride işler"""
    bl_idname = "blendcad.icon_edit"
    bl_label = "Simgeyi düzenle"
    bl_options = {"REGISTER"}

    name: bpy.props.StringProperty(name="Simge")

    def execute(self, context):
        if not self.name:
            return {"CANCELLED"}
        err = open_editor(context, self.name)
        if err:
            self.report({"WARNING"}, err)
            return {"CANCELLED"}
        return {"FINISHED"}


class BLENDCAD_OT_icon_bar(bpy.types.Operator):
    """Simge düzenleyicinin görünümdeki araç çubuğu"""
    bl_idname = "blendcad.icon_bar"
    bl_label = "Simge araç çubuğu"
    bl_options = {"INTERNAL"}

    def invoke(self, context, event):
        if _STATE["modal"] or _edit_scene(context) is None:
            return {"CANCELLED"}
        _STATE["modal"] = True
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def _end(self):
        _STATE["modal"] = False
        _STATE["hover"] = None
        return {"FINISHED"}

    def modal(self, context, event):
        if _edit_scene(context) is None:
            return self._end()
        et = event.type
        if et in ("MOUSEMOVE", "INBETWEEN_MOUSEMOVE"):
            it = _bar_hit(event.mouse_x, event.mouse_y)
            h = (it[0], it[1]) if it else None
            if h != _STATE["hover"]:
                _STATE["hover"] = h
                redraw_all()
            return {"PASS_THROUGH"}
        if et == "LEFTMOUSE":
            it = _bar_hit(event.mouse_x, event.mouse_y)
            if it is None:
                return {"PASS_THROUGH"}
            if event.value == "PRESS":
                if it[0] == "sw":
                    msg = act(context, "color", it[1])
                else:
                    msg = act(context, it[1])
                if msg:
                    self.report({"INFO"}, msg)
                redraw_all()
                if _edit_scene(context) is None:
                    return self._end()
            return {"RUNNING_MODAL"}
        return {"PASS_THROUGH"}


class BLENDCAD_OT_icon_act(bpy.types.Operator):
    """Simge düzenleyici eylemi"""
    bl_idname = "blendcad.icon_act"
    bl_label = "Simge"
    bl_options = {"REGISTER", "UNDO"}

    action: bpy.props.StringProperty()
    arg: bpy.props.IntProperty(default=0)

    @classmethod
    def description(cls, context, props):
        return {"save": "Simgeyi kaydet, şeritte hemen görünsün",
                "save_exit": "Kaydet ve asıl sahneye dön",
                "cancel": "Kaydetmeden asıl sahneye dön",
                "add": "Yeni çizgi katmanı ekle",
                "default": "Kodun varsayılan çizimine dön",
                "color": SWATCHES[props.arg][1] if 0 <= props.arg < len(SWATCHES) else "",
                "bar": "Görünümdeki araç çubuğunu yeniden başlat"}.get(props.action, "")

    @classmethod
    def poll(cls, context):
        return _edit_scene(context) is not None

    def execute(self, context):
        if self.action == "bar":
            _STATE["modal"] = False
            start_bar(context)
            return {"FINISHED"}
        msg = act(context, self.action, self.arg)
        if msg:
            self.report({"INFO"}, msg)
        return {"FINISHED"}


class BLENDCAD_OT_icon_reset(bpy.types.Operator):
    """Simgeyi BlendCAD'in varsayılan çizimine döndür"""
    bl_idname = "blendcad.icon_reset"
    bl_label = "Varsayılan simge"
    bl_options = {"REGISTER"}

    name: bpy.props.StringProperty(name="Simge")
    all: bpy.props.BoolProperty(name="Hepsi", default=False)

    def execute(self, context):
        icon_store.set_path(file_path())
        if self.all:
            icon_store.reset_all()
            icon_raster.clear()
            redraw_all()
            self.report({"INFO"}, "Bütün simgeler varsayılana döndü")
            return {"FINISHED"}
        reset_icon(self.name)
        self.report({"INFO"}, f"Varsayılan simge: {_title(self.name)}")
        return {"FINISHED"}


class BLENDCAD_PT_icon_edit(bpy.types.Panel):
    bl_label = "Simge düzenleme"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "BlendCAD"
    bl_order = 0

    @classmethod
    def poll(cls, context):
        return _edit_scene(context) is not None

    def draw(self, context):
        lay = self.layout
        sc = _edit_scene(context)
        name = sc[PROP]
        lay.label(text=f"{_title(name)} ({name})", icon="GREASEPENCIL")
        row = lay.row(align=True)
        row.scale_y = 1.4
        row.operator("blendcad.icon_act", text="Kaydet", icon="CHECKMARK").action = "save"
        row.operator("blendcad.icon_act", text="Kaydet ve çık", icon="EXPORT").action = \
            "save_exit"
        lay.operator("blendcad.icon_act", text="Vazgeç", icon="X").action = "cancel"
        row = lay.row(align=True)
        row.operator("blendcad.icon_act", text="Çizgi ekle", icon="ADD").action = "add"
        row.operator("blendcad.icon_act", text="Varsayılan", icon="LOOP_BACK").action = \
            "default"
        p = _prefs()
        if p is not None:
            lay.prop(p, "icon_stroke", text="Genel kalınlık (bütün simgeler)", slider=True)
        ob = context.object
        box = lay.box()
        if ob is not None and hasattr(ob, "blendcad_icon") and not ob.name.startswith(FRAME):
            box.label(text=f"Katman: {ob.name}", icon="CURVE_BEZCURVE")
            st = ob.blendcad_icon
            box.prop(st, "width", slider=True)
            box.prop(st, "use_color")
            r = box.row()
            r.enabled = st.use_color
            r.prop(st, "color", text="")
            sw = box.row(align=True)
            for k, (col, _tip) in enumerate(SWATCHES):
                op = sw.operator("blendcad.icon_act", text=_tip[:3])
                op.action, op.arg = "color", k
        else:
            box.label(text="Bir çizgi seç: rengi / kalınlığı", icon="INFO")
        col = lay.column(align=True)
        col.scale_y = 0.8
        col.label(text="Mavi kutu: simgenin sınırı (±1)")
        col.label(text="Eğri, ağ, yazı, Grease Pencil alınır")
        col.label(text="Renk / kalınlık seçili çizgilere")
        lay.operator("blendcad.icon_act", text="Araç çubuğu görünmüyorsa",
                     icon="FILE_REFRESH").action = "bar"


def draw_prefs(layout, prefs):
    box = layout.box()
    box.label(text="Simgeler", icon="BRUSHES_ALL")
    box.prop(prefs, "icon_stroke", slider=True)
    icon_store.set_path(file_path())
    n = len(icon_store.all_icons())
    col = box.column(align=True)
    col.label(text=f"Değiştirilmiş simge: {n}")
    col.label(text="Kayıt: " + file_path())
    if icon_store.last_error():
        col.alert = True
        col.label(text=icon_store.last_error()[:120], icon="ERROR")
    row = box.row()
    row.enabled = n > 0
    row.operator("blendcad.icon_reset", text="Bütün simgeleri varsayılana döndür",
                 icon="LOOP_BACK").all = True
    box.label(text="Şeritte bir düğmeye sağ tık › Simgeyi düzenle", icon="INFO")


classes = (
    BLENDCAD_IconStroke,
    BLENDCAD_OT_icon_edit,
    BLENDCAD_OT_icon_bar,
    BLENDCAD_OT_icon_act,
    BLENDCAD_OT_icon_reset,
    BLENDCAD_PT_icon_edit,
)


def _late_sync():
    sync_prefs()
    if any(s.get(PROP) for s in bpy.data.scenes):
        _handler_on()
    return None


@bpy.app.handlers.persistent
def _on_load(*_args):
    _STATE["modal"] = False
    _late_sync()


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Object.blendcad_icon = bpy.props.PointerProperty(type=BLENDCAD_IconStroke)
    bpy.app.handlers.load_post.append(_on_load)
    try:
        sync_prefs()
    except Exception:
        pass
    bpy.app.timers.register(_late_sync, first_interval=0.5)


def unregister():
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
    _handler_off()
    icon_store.set_path(None)
    icon_raster.clear()
    del bpy.types.Object.blendcad_icon
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
