"""BlendCAD görünüm işaretçilerinin genel anahtarı (v0.47.3).

Kullanıcı: "viewportta BlendCAD'den gelen tüm işaretçileri kapatıp açabileyim; objeyi ve
yüzeyindeki bozuklukları algılayamıyorum". Blender'ın Overlays menüsünde BlendCAD bölümü:
  İşaretçiler  kısıt simgeleri, uyarı halkaları, boolean / hata vurguları, hayalet fillet.
               Blender'ın kendi Overlays anahtarı kapalıysa bunlar da çizilmez.
  Tel kafes    gövdelerin tel kafes eğrilerini gizler / gösterir (yüzeyi çizgisiz görmek için).
Etkin bir çizim aracının kendi çizimleri (imleç, yakalama, önizleme) ve kullanıcının açıkça
açtığı yüzey analizi (zebra, eğrilik, tarak) bu anahtardan etkilenmez.
"""
import bpy


def markers_visible(context=None):
    """BlendCAD işaretçileri bu görünümde çizilsin mi?"""
    ctx = context or bpy.context
    sc = ctx.scene
    if sc is not None and not getattr(sc, "blendcad_show_markers", True):
        return False
    sp = getattr(ctx, "space_data", None)
    ov = getattr(sp, "overlay", None)
    if ov is not None and not getattr(ov, "show_overlays", True):
        return False
    return True


def _wire_objects(sc):
    from . import core
    out = []
    for ob in sc.objects:
        try:
            if ob.type == "MESH" and ob.cad.is_cad:
                out += [w for w in core.wire_objects(ob.cad) if w not in out]
        except Exception:
            continue
    return out


def _on_wires(self, context):
    show = bool(self.blendcad_show_wires)
    for w in _wire_objects(self):
        try:
            w.hide_set(not show)
        except Exception:
            pass


def _redraw(self, context):
    for win in context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def draw_overlay_menu(self, context):
    sc = context.scene
    if not hasattr(sc, "blendcad_show_markers"):
        return
    layout = self.layout
    layout.label(text="BlendCAD")
    row = layout.row(align=True)
    row.prop(sc, "blendcad_show_markers", text="İşaretçiler")
    row.prop(sc, "blendcad_show_wires", text="Tel kafes")


def register():
    S = bpy.types.Scene
    S.blendcad_show_markers = bpy.props.BoolProperty(
        name="BlendCAD İşaretçileri", description="Görünümdeki BlendCAD işaretçileri: kısıt "
        "simgeleri, uyarı halkaları, boolean / hata vurguları, hayalet fillet",
        default=True, update=_redraw)
    S.blendcad_show_wires = bpy.props.BoolProperty(
        name="Tel Kafes", description="Gövdelerin tel kafes eğrilerini göster / gizle",
        default=True, update=_on_wires)
    bpy.types.VIEW3D_PT_overlay.append(draw_overlay_menu)


def unregister():
    try:
        bpy.types.VIEW3D_PT_overlay.remove(draw_overlay_menu)
    except Exception:
        pass
    for p in ("blendcad_show_markers", "blendcad_show_wires"):
        try:
            delattr(bpy.types.Scene, p)
        except Exception:
            pass
