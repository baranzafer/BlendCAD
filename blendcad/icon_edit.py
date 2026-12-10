"""Simge düzenleyici (v0.49.0): şeritteki bir simgeyi Blender içinde eğri olarak düzenle.

Şerit düğmesine sağ tık -> "Simgeyi düzenle": geçici, boş bir sahne açılır (asıl sahneye
dokunulmaz, dış görünümde yalnızca simge vardır). Sınır kutusu zemine serilir, simge kutunun
içinde Bézier eğrisi olarak durur. Eğriler, ağ (mesh) kenarları, yazı ve Grease Pencil
çizgileri serbestçe düzenlenir / eklenir; "Kaydet" denince kutunun içindeki her şey yeni simge
olur ve simge dosyasına (SVG) yazılır. Sol altta simge, şeritteki boylarında canlı görünür.

Simge dosyası dışarıdan da düzenlenebilir (Inkscape vb.); kaydedilince şerit kendini yeniler.
"""

import os

import bpy
from mathutils import Vector, geometry

from . import icon_raster, icon_svg, ribbon_data, ribbon_icons

K = 1.0                         # simge kutusunun yarı boyu (sahne birimi): kutu 2×2
REACH = 1.6                     # bunun dışındaki çizgiler simgeye girmez (kutu = 1.0)
FRAME = "Simge sınırı"
PROP = "blendcad_icon_edit"
BACK = "blendcad_icon_back"
FILE_NAME = "blendcad_icons.svg"

_STATE = {"handle": None, "segs": None, "ver": 0}


# ---------------------------------------------------------------- tercihler / dosya

def _prefs():
    try:
        a = bpy.context.preferences.addons.get(__package__)
        return a.preferences if a else None
    except Exception:
        return None


def default_path():
    try:
        d = bpy.utils.extension_path_user(__package__, path="", create=True)
    except Exception:
        d = bpy.utils.user_resource("CONFIG", path="blendcad", create=True)
    return os.path.join(d, FILE_NAME)


def file_path():
    p = _prefs()
    custom = getattr(p, "icon_file", "") if p else ""
    return bpy.path.abspath(custom) if custom else default_path()


def sync_prefs(*_args):
    """Tercihlerdeki kalınlığı ve dosya yolunu etkinleştir."""
    p = _prefs()
    ribbon_icons.STROKE = float(getattr(p, "icon_stroke", 0.8)) if p else 0.8
    icon_svg.set_path(file_path())
    icon_raster.clear()
    _redraw()


def _redraw():
    try:
        for w in bpy.context.window_manager.windows:
            for a in w.screen.areas:
                if a.type == "VIEW_3D":
                    a.tag_redraw()
    except Exception:
        pass


def export_file(path=None, keep_user=True):
    """Bütün simge setini dosyaya yaz; keep_user: dosyada değiştirilmiş simgeler korunur."""
    path = path or file_path()
    user = {}
    if keep_user and os.path.exists(path):
        try:
            user = {k: v[0] for k, v in icon_svg.parse(path).items() if v[1]}
        except Exception:
            user = {}
    entries = []
    for name, label in ribbon_icons.catalog():
        if name in user:
            entries.append((name, label, user[name], False))
        else:
            entries.append((name, label, ribbon_icons.builtin_lines(name), True))
    icon_svg.write(path, entries)
    icon_raster.clear()
    return path


def ensure_file():
    path = file_path()
    if not os.path.exists(path):
        export_file(path, keep_user=False)
    icon_svg.set_path(path)
    return path


def _title(name):
    for n, label in ribbon_icons.catalog():
        if n == name:
            return label
    return name


# ---------------------------------------------------------------- sahne <-> çizgiler

def _edit_scene(context=None):
    sc = (context or bpy.context).scene
    return sc if sc is not None and sc.get(PROP) else None


def _chains(segs, eps=1e-6):
    return icon_svg.chains(segs, eps)


def _build_curve(name, segs):
    cu = bpy.data.curves.new("Simge " + name, "CURVE")
    cu.dimensions = "3D"
    cu.resolution_u = 12
    for ch in _chains(segs):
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


def _build_frame():
    me = bpy.data.meshes.new(FRAME)
    v = [(-K, -K, 0), (K, -K, 0), (K, K, 0), (-K, K, 0)]
    # köşe imleri: kutunun dörtte biri (yerleşim için kılavuz)
    t = K * 0.08
    ticks = [(0, -K - t, 0), (0, -K + t, 0), (0, K - t, 0), (0, K + t, 0),
             (-K - t, 0, 0), (-K + t, 0, 0), (K - t, 0, 0), (K + t, 0, 0)]
    verts = v + ticks
    edges = [(0, 1), (1, 2), (2, 3), (3, 0), (4, 5), (6, 7), (8, 9), (10, 11)]
    me.from_pydata(verts, edges, [])
    return me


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


def scene_segs(scene, depsgraph):
    """Kutunun çevresindeki bütün görünür çizgiler, [-1,1]² biriminde. (parçalar, dışarıda)"""
    out, outside = [], 0
    for ob in scene.objects:
        if ob.name.startswith(FRAME) or not ob.visible_get():
            continue
        for i, xy in enumerate(_object_segs(ob, depsgraph)):
            out.append((xy[0] / K, xy[1] / K))
    keep = []
    for i in range(0, len(out) - 1, 2):
        a, b = out[i], out[i + 1]
        if max(abs(a[0]), abs(a[1]), abs(b[0]), abs(b[1])) > REACH:
            outside += 1
            continue
        if abs(a[0] - b[0]) + abs(a[1] - b[1]) < 1e-6:
            continue
        keep += [(round(a[0], 4), round(a[1], 4)), (round(b[0], 4), round(b[1], 4))]
    return keep, outside


# ---------------------------------------------------------------- canlı önizleme

def _refresh_preview(scene, depsgraph):
    try:
        _STATE["segs"] = scene_segs(scene, depsgraph)[0]
    except Exception:
        _STATE["segs"] = []
    _STATE["ver"] = _STATE.get("ver", 0) + 1


@bpy.app.handlers.persistent
def _on_depsgraph(scene, depsgraph=None):
    # önizleme burada hesaplanır, çizimde değil (çizim sırasında depsgraph değerlendirilmez)
    if scene is not None and scene.get(PROP) and depsgraph is not None:
        _refresh_preview(scene, depsgraph)


def _draw_overlay():
    ctx = bpy.context
    sc = _edit_scene(ctx)
    if sc is None or ctx.region is None:
        return
    import blf
    from . import ribbon
    from .blendcad import GPUPainter
    name = sc[PROP]
    segs = _STATE["segs"] or []
    s = ctx.preferences.system.ui_scale or 1.0
    p = GPUPainter(ctx.region.width, ctx.region.height)
    import gpu
    gpu.state.blend_set("ALPHA")
    sizes = (16, 20, 26, 34, 48)
    pad = 12 * s
    w = sum(sz * s for sz in sizes) + pad * (len(sizes) + 1)
    h = 48 * s + 2 * pad + 18 * s
    x0, y0 = 14 * s, 14 * s
    p.rect(x0 + 2 * s, y0 - 3 * s, x0 + w + 2 * s, y0 + h - 3 * s, ribbon.COL_SHADOW, 8 * s)
    p.rect(x0, y0, x0 + w, y0 + h, ribbon.COL_BG, 8 * s)
    p.outline(x0, y0, x0 + w, y0 + h, ribbon.COL_BORDER, 8 * s, 1.0)
    p.text(x0 + pad, y0 + h - 16 * s, f"Önizleme · {_title(name)} ({name})", ribbon.COL_TEXT_DIM,
           int(9 * s))
    x = x0 + pad
    cy = y0 + pad + 24 * s
    tag = ("__edit__", _STATE["ver"])
    for sz in sizes:
        d = sz * s
        icon_raster.draw(tag, x + d / 2, cy, d, ribbon.COL_ICON, 1.5 * ribbon_icons.STROKE * (
            1.0 if sz < 30 else sz / 30.0), segs=segs)
        x += d + pad
    # üstte yönerge
    blf.size(0, int(11 * s))
    blf.color(0, 0.92, 0.92, 0.94, 1.0)
    txt = (f"Simge düzenleme: {_title(name)}  —  kutunun içini çiz / düzenle,  "
           "N paneli › BlendCAD: Kaydet / Vazgeç")
    blf.position(0, 20 * s, ctx.region.height - 70 * s, 0)
    blf.draw(0, txt)
    gpu.state.blend_set("NONE")


def _handler_on():
    if _STATE["handle"] is None:
        _STATE["handle"] = bpy.types.SpaceView3D.draw_handler_add(
            _draw_overlay, (), "WINDOW", "POST_PIXEL")
    if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)


def _handler_off():
    if _STATE["handle"] is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_STATE["handle"], "WINDOW")
        _STATE["handle"] = None
    if _on_depsgraph in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph)


# ---------------------------------------------------------------- aç / kapat

def _view_top(context):
    from mathutils import Quaternion
    for area in context.screen.areas:
        if area.type != "VIEW_3D":
            continue
        sp = area.spaces.active
        r3 = sp.region_3d
        r3.view_perspective = "ORTHO"
        r3.view_rotation = Quaternion((1.0, 0.0, 0.0, 0.0))
        r3.view_location = (0.0, 0.0, 0.0)
        r3.view_distance = 3.2 * K
        sp.show_region_ui = True
        area.tag_redraw()


def open_editor(context, name):
    if _edit_scene(context) is not None:
        return "Zaten bir simge düzenleniyor: önce Kaydet ya da Vazgeç"
    if context.mode != "OBJECT":
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
        except Exception:
            pass
    ensure_file()
    win = context.window
    back = win.scene
    sc = bpy.data.scenes.new(f"BlendCAD simge · {name}")
    sc[PROP] = name
    sc[BACK] = back.name
    sc.unit_settings.system = "NONE"
    fr = bpy.data.objects.new(FRAME, _build_frame())
    fr.hide_select = True
    fr.show_in_front = True
    sc.collection.objects.link(fr)
    cu = _build_curve(name, ribbon_icons.icon_lines(name))
    ob = bpy.data.objects.new(f"Simge {name}", cu)
    sc.collection.objects.link(ob)
    win.scene = sc
    for o in sc.objects:
        o.select_set(False)
    ob.select_set(True)
    sc.view_layers[0].objects.active = ob
    _STATE["segs"] = ribbon_icons.icon_lines(name)
    _STATE["ver"] += 1
    _handler_on()
    _view_top(context)
    return None


def close_editor(context, save):
    sc = _edit_scene(context)
    if sc is None:
        return "Düzenlenen simge yok"
    name = sc[PROP]
    msg = None
    if context.mode != "OBJECT":
        try:
            bpy.ops.object.mode_set(mode="OBJECT")
        except Exception:
            pass
    if save:
        segs, outside = scene_segs(sc, context.evaluated_depsgraph_get())
        path = ensure_file()
        try:
            icon_svg.replace(path, name, segs)
        except KeyError:
            export_file(path)
            icon_svg.replace(path, name, segs)
        icon_raster.clear()
        msg = f"Simge kaydedildi: {_title(name)}"
        if outside:
            msg += f" ({outside} çizgi kutunun çok dışında kaldı, alınmadı)"
    back = bpy.data.scenes.get(sc.get(BACK, "")) or next(
        (s for s in bpy.data.scenes if s != sc), None)
    if back is not None:
        context.window.scene = back
    _remove_scene(sc)
    if not any(s.get(PROP) for s in bpy.data.scenes):
        _handler_off()
    _redraw()
    return msg or "Simge düzenleme bırakıldı"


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
    path = ensure_file()
    try:
        icon_svg.replace(path, name, ribbon_icons.builtin_lines(name), builtin=True)
    except KeyError:
        export_file(path)
    icon_raster.clear()
    _redraw()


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

    def folder():
        bpy.ops.blendcad.icon_file("EXEC_DEFAULT", action="FOLDER")

    items = [
        {"head": f"Simge · {icon}"},
        {"id": "icon_edit", "text": "Simgeyi düzenle…", "icon": "PEN", "fn": edit},
        {"id": "icon_reset", "text": "Varsayılan simgeye dön", "icon": "SK_UNDO", "fn": reset,
         "enabled": icon_svg.overridden(icon)},
        {"sep": True},
        {"id": "icon_folder", "text": "Simge dosyasını göster", "icon": "SKETCH_NEW",
         "fn": folder},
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


class BLENDCAD_OT_icon_save(bpy.types.Operator):
    """Kutunun içindeki çizgileri yeni simge olarak kaydet ve asıl sahneye dön"""
    bl_idname = "blendcad.icon_save"
    bl_label = "Simgeyi kaydet"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return _edit_scene(context) is not None

    def execute(self, context):
        self.report({"INFO"}, close_editor(context, True))
        return {"FINISHED"}


class BLENDCAD_OT_icon_cancel(bpy.types.Operator):
    """Değişiklikleri kaydetmeden asıl sahneye dön"""
    bl_idname = "blendcad.icon_cancel"
    bl_label = "Vazgeç"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        return _edit_scene(context) is not None

    def execute(self, context):
        self.report({"INFO"}, close_editor(context, False))
        return {"FINISHED"}


class BLENDCAD_OT_icon_reset(bpy.types.Operator):
    """Simgeyi BlendCAD'in varsayılan çizimine döndür"""
    bl_idname = "blendcad.icon_reset"
    bl_label = "Varsayılan simge"
    bl_options = {"REGISTER"}

    name: bpy.props.StringProperty(name="Simge")

    def execute(self, context):
        sc = _edit_scene(context)
        if sc is not None and not self.name:
            # düzenleyicide: eğriyi varsayılana çevir
            name = sc[PROP]
            for ob in list(sc.objects):
                if not ob.name.startswith(FRAME):
                    bpy.data.objects.remove(ob)
            ob = bpy.data.objects.new(f"Simge {name}",
                                      _build_curve(name, ribbon_icons.builtin_lines(name)))
            sc.collection.objects.link(ob)
            return {"FINISHED"}
        reset_icon(self.name)
        self.report({"INFO"}, f"Varsayılan simge: {_title(self.name)}")
        return {"FINISHED"}


class BLENDCAD_OT_icon_file(bpy.types.Operator):
    """Simge dosyası (SVG): klasörde göster, yeniden oluştur ya da yeniden yükle"""
    bl_idname = "blendcad.icon_file"
    bl_label = "Simge dosyası"
    bl_options = {"REGISTER"}

    action: bpy.props.EnumProperty(items=[
        ("FOLDER", "Klasörde göster", "Simge dosyasının klasörünü aç (yoksa oluşturur)"),
        ("EXPORT", "Dosyayı yenile", "Eksik simgeleri ekleyerek dosyayı yeniden yaz; "
         "değiştirdiğin simgeler korunur"),
        ("RESET", "Bütün simgeleri sıfırla", "Dosyayı varsayılan simgelerle baştan yaz"),
        ("RELOAD", "Yeniden yükle", "Dosyayı hemen yeniden oku"),
    ])

    def execute(self, context):
        if self.action == "FOLDER":
            path = ensure_file()
            bpy.ops.wm.path_open(filepath=os.path.dirname(path))
        elif self.action == "EXPORT":
            path = export_file()
            self.report({"INFO"}, f"Simge dosyası yazıldı: {path}")
        elif self.action == "RESET":
            path = export_file(keep_user=False)
            self.report({"INFO"}, f"Bütün simgeler varsayılana döndü: {path}")
        else:
            icon_svg.invalidate()
            icon_raster.clear()
        sync_prefs()
        if icon_svg.last_error():
            self.report({"WARNING"}, icon_svg.last_error())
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
        name = _edit_scene(context)[PROP]
        lay.label(text=_title(name), icon="GREASEPENCIL")
        lay.label(text=name)
        row = lay.row(align=True)
        row.scale_y = 1.5
        row.operator("blendcad.icon_save", text="Kaydet", icon="CHECKMARK")
        row.operator("blendcad.icon_cancel", text="Vazgeç", icon="X")
        lay.operator("blendcad.icon_reset", text="Varsayılan çizime dön",
                     icon="LOOP_BACK").name = ""
        p = _prefs()
        if p is not None:
            lay.separator()
            lay.prop(p, "icon_stroke", slider=True)
        col = lay.column(align=True)
        col.scale_y = 0.8
        col.label(text="Kutu ±1: simgenin sınırı", icon="INFO")
        col.label(text="Eğri, ağ kenarı, yazı ve")
        col.label(text="Grease Pencil çizgileri alınır")
        col.label(text="Kalınlık / dolgu alınmaz")


def draw_prefs(layout, prefs):
    box = layout.box()
    box.label(text="Simgeler", icon="BRUSHES_ALL")
    box.prop(prefs, "icon_stroke", slider=True)
    box.prop(prefs, "icon_file")
    col = box.column(align=True)
    col.label(text="Dosya: " + file_path())
    if icon_svg.last_error():
        col.alert = True
        col.label(text=icon_svg.last_error()[:120], icon="ERROR")
    row = box.row(align=True)
    row.operator("blendcad.icon_file", text="Klasörde göster", icon="FILE_FOLDER").action = \
        "FOLDER"
    row.operator("blendcad.icon_file", text="Dosyayı yenile", icon="FILE_REFRESH").action = \
        "EXPORT"
    row.operator("blendcad.icon_file", text="Sıfırla", icon="LOOP_BACK").action = "RESET"
    box.label(text="Şeritte bir düğmeye sağ tık › Simgeyi düzenle", icon="INFO")


classes = (
    BLENDCAD_OT_icon_edit,
    BLENDCAD_OT_icon_save,
    BLENDCAD_OT_icon_cancel,
    BLENDCAD_OT_icon_reset,
    BLENDCAD_OT_icon_file,
    BLENDCAD_PT_icon_edit,
)


def _late_sync():
    sync_prefs()
    if any(s.get(PROP) for s in bpy.data.scenes):
        _handler_on()
    return None


@bpy.app.handlers.persistent
def _on_load(*_args):
    _late_sync()


def register():
    for c in classes:
        bpy.utils.register_class(c)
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
    icon_svg.set_path(None)
    icon_raster.clear()
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
