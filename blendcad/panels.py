"""N paneli (CAD sekmesi): açılır kapanır modüller ve kompakt listeler.

Bağımsız, "BlendCAD: ..." ön ekli paneller (her biri ayrı açılır/kapanır):
  Gövde · Seçim ve Tel Kafes · Yüzeyler · Simetri [☑] · Boolean [☑] · Fillet [☑] ·
  Profil Süpürme · İşlem Sırası · Ayarlar · Export
"""

import textwrap

import bpy

from . import core, kernel
from .ui import draw_kernel_box, get_target, BOOL_NAMES

CATEGORY = "CAD"


def _status_icon(text):
    if text.startswith(("Tamam", "Önizleme")):
        return "ERROR" if "Hatalı" in text else "CHECKMARK"
    return "ERROR"


def _ready():
    return kernel.kernel_available()


# v0.26.0: başarısızlığın kaynağı (geometry.SOURCE_TEXT ile aynı metinler)
SOURCES = (("Model kaynaklı", "USER",
            "Model / tel kafes / seçim kaynaklı: düzeltilebilir"),
           ("Geometrik olarak mümkün değil", "MESH_ICOSPHERE",
            "Ölçü bu geometriye sığmıyor: hiçbir CAD çekirdeği yapamaz"),
           ("Ölçü sınırı", "DRIVER_DISTANCE",
            "Küçük ölçüyle oluyor, istenen ölçüyle olmuyor"),
           ("Çekirdek sınırı (OCC)", "SYSTEM",
            "Geometri uygun, OCC çekirdeği çözemedi (Inventor / SolidWorks çoğu zaman yapar)"))


def _chars(context):
    try:
        w = context.region.width / max(context.preferences.system.ui_scale, 0.5)
    except Exception:
        w = 300
    return max(28, int((w - 40) / 6.2))


def draw_info(layout, context, f, index):
    """İşlem bilgisini satırlara bölerek gösterir; başarısızsa kaynağı başlık yapar ve
    'Ayrıntılı Teşhis' düğmesi koyar (tek satırlık etikette uzun metin kesiliyordu)."""
    txt = (f.info or "").strip()
    if not txt:
        return
    box = layout.box()
    col = box.column(align=True)
    col.scale_y = 0.85
    width = _chars(context)
    src = next((sv for sv in SOURCES if sv[0] + ":" in txt), None)
    if src is not None:
        head = txt.split(src[0] + ":", 1)
        pre = head[0].strip().rstrip(":").strip(" ·")
        txt = head[1].strip()
        row = box.row()
        row.alert = not f.ok and src[0] != "Ölçü sınırı"
        row.label(text=f"Kaynak: {src[0]}", icon=src[1])
        box.label(text=src[2])
        if pre and pre != "Hesaplanamadı":
            col.label(text=pre, icon="ERROR" if not f.ok else "NONE")
    first = src is None
    for part in txt.split(" · "):
        for k, line in enumerate(textwrap.wrap(part, width) or [""]):
            icon = "NONE"
            if first:
                icon = "CHECKMARK" if f.ok else "ERROR"
                first = False
            col.label(text=("" if k == 0 else "   ") + line, icon=icon)
    if not f.ok:
        op = box.operator("blendcad.diagnose_feature", icon="VIEWZOOM")
        op.index = index


# ================================================================ listeler

class BLENDCAD_UL_patches(bpy.types.UIList):
    def draw_item(self, context, layout, data, item, icon, active_data, active_propname,
                  index):
        row = layout.row(align=True)
        row.prop(item, "enabled", text="")
        row.prop(item, "name", text="", emboss=False,
                 icon="CHECKMARK" if item.ok else "ERROR")
        sub = row.row(align=True)
        sub.scale_x = 0.8
        sub.prop(item, "method", text="")


class BLENDCAD_UL_features(bpy.types.UIList):
    """Aynı koleksiyonu üç yerde gösterir: list_id 'bools', 'bevels' ya da 'order'."""

    def draw_item(self, context, layout, data, item, icon, active_data, active_propname,
                  index):
        row = layout.row(align=True)
        row.prop(item, "enabled", text="")
        is_bool = item.op == "BOOLEAN"
        if self.list_id == "order":
            row.label(text=f"{index + 1}.")
        row.prop(item, "name", text="", emboss=False,
                 icon="MOD_BOOLEAN" if is_bool else
                 "CURVE_PATH" if item.op == "SWEEP" else "MOD_BEVEL")
        if item.op == "HOLE":
            row.label(text=f"Delik · {len(item.hole_pts)} yer")
        elif item.op == "SWEEP":
            prof = item.profile.name if item.profile else "—"
            row.label(text=f"{BOOL_NAMES.get(item.bool_type, '')} · {prof}")
        elif is_bool:
            tool = item.tool.name if item.tool else "—"
            row.label(text=f"{BOOL_NAMES.get(item.bool_type, '')} · {tool}")
        else:
            kind = "Fillet" if item.kind == "FILLET" else "Pah"
            n_geo = len(item.geo_edges)
            row.label(text=f"{kind} {core.fmt_len(item.size)}" +
                      (f" · +{n_geo} gövde" if n_geo else ""))
        row.label(text="", icon="CHECKMARK" if item.ok else "ERROR")

    def filter_items(self, context, data, propname):
        items = getattr(data, propname)
        flags = []
        for f in items:
            if self.list_id == "bools":
                show = f.op == "BOOLEAN"
            elif self.list_id == "bevels":
                show = core.is_bevel(f)
            elif self.list_id == "sweeps":
                show = f.op == "SWEEP"
            else:
                show = True
            flags.append(self.bitflag_filter_item if show else 0)
        return flags, []


# ================================================================ ana panel

class BLENDCAD_PT_main(bpy.types.Panel):
    bl_label = "BlendCAD: Gövde"
    bl_idname = "BLENDCAD_PT_main"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = CATEGORY
    bl_order = 0

    @classmethod
    def poll(cls, context):
        from . import blendcad
        return blendcad.legacy_panels()

    def draw(self, context):
        layout = self.layout
        _record_row(layout, context)
        if not _ready():
            draw_kernel_box(layout)
            return
        row = layout.row(align=True)
        row.prop(context.scene, "blendcad_target", text="Gövde")
        row.operator("blendcad.set_target_active", text="", icon="RESTRICT_SELECT_OFF")
        t = get_target(context)
        if t is None:
            layout.label(text="Seçim modunda kenarları seç, Ctrl+Enter: yeni gövde", icon="INFO")
            return
        p = t.cad
        if core.frozen(p):
            layout.label(text="Çizim düzenleniyor: yüzeyler Bitir / Çizimi Kapat ile güncellenir",
                         icon="GREASEPENCIL")
        elif p.status:
            layout.label(text=p.status, icon=_status_icon(p.status))
        row = layout.row(align=True)
        st = core._stats
        row.label(text=f"Hesaplama {st['count']}", icon="TIME")
        row.operator("blendcad.rebuild", text="Yenile", icon="FILE_REFRESH")


def _record_row(layout, context):
    from . import recorder
    row = layout.row(align=True)
    if recorder.is_recording():
        row.alert = True
        row.operator("blendcad.record", text=f"Kaydediliyor… {recorder.remaining():.1f} sn "
                                            "(bitir)", icon="REC")
    else:
        row.operator("blendcad.record", text="Kayıt → Claude (Ctrl+Alt+R)", icon="REC")
    sub = row.row(align=True)
    sub.scale_x = 0.55
    sub.prop(context.scene, "blendcad_rec_seconds", text="")
    row.prop(context.scene, "blendcad_rec_shot", text="", icon="IMAGE_DATA")
    from . import session_rec                      # v0.54.0: sürekli oturum kaydı
    row = layout.row(align=True)
    if session_rec.active():
        row.alert = True
        row.operator("blendcad.session_rec", icon="RECORD_ON",
                     text=f"Oturum kaydediliyor · {session_rec.elapsed() / 60:.0f} dk · "
                          f"{session_rec._S['errors']} hata (bitir ve paketle)")
    else:
        row.operator("blendcad.session_rec", icon="RECORD_OFF",
                     text="Oturum kaydını başlat (Ctrl+Alt+Shift+R)")


class _Sub:
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = CATEGORY

    @classmethod
    def poll(cls, context):
        from . import blendcad
        return blendcad.legacy_panels() and _ready() and get_target(context) is not None


# ================================================================ seçim ve tel kafes

class BLENDCAD_PT_select(_Sub, bpy.types.Panel):
    bl_label = "BlendCAD: Seçim ve Tel Kafes"
    bl_idname = "BLENDCAD_PT_select"
    bl_order = 1

    @classmethod
    def poll(cls, context):
        from . import blendcad
        return blendcad.legacy_panels() and _ready()

    def draw(self, context):
        layout = self.layout
        from . import pick
        from . import draw
        big = layout.row(align=True)
        big.scale_y = 1.5
        if pick.is_running():
            sub = big.row(align=True)
            sub.alert = True
            sub.operator("blendcad.pick_edges", text="Seçimi Kapat", icon="CANCEL")
        else:
            big.operator("blendcad.pick_edges", text="Kenar Seç", icon="RESTRICT_SELECT_OFF")
        if draw.is_running():
            sub = big.row(align=True)
            sub.alert = True
            sub.operator("blendcad.draw", text="Çizimi Kapat", icon="CANCEL")
        else:
            big.operator("blendcad.draw", text="Çiz", icon="CURVE_BEZCURVE")
        act = context.active_object
        if act is not None and act.type == "CURVE":
            row = layout.row(align=True)
            row.operator("blendcad.edit_sketch", text=f"Çizimi Düzenle: {act.name}",
                         icon="GREASEPENCIL")
        from . import split
        row = layout.row(align=True)
        if split.is_running():
            row.alert = True
            row.operator("blendcad.split_surface", text="Yüzeyi Böl: Kapat", icon="CANCEL")
        else:
            row.operator("blendcad.split_surface", text="Yüzeyi Böl", icon="MOD_EDGESPLIT")
        col = layout.column(align=True)
        col.scale_y = 0.8
        col.label(text="Tık: zincir · Alt+tık: tek parça")
        col.label(text="Enter: yüzey · Ctrl+Enter: yeni gövde")
        col.label(text="B: fillet · Backspace: temizle · Esc: çık")
        col.label(text="Sarı kenarlar: boolean kenarları (tek tek seçip B)")
        if draw.is_running():
            box = layout.box()
            box.scale_y = 0.8
            box.label(text="Araçlar 3D görünümdeki Çizim penceresinde", icon="CURVE_BEZCURVE")
            box.label(text="Tık: nokta · sağ tık/Enter: çizgiyi taslağa ekle")
            box.label(text="Ctrl+Enter / Bitir: taslağı eğriye kaydet")
            box.label(text="Taslak nokta / tutamaç: sürükle (X/Y/Z eksen kilidi)")
            box.label(text="Tıklanan noktada pivot: oklarından eksende taşı")
            box.label(text="Ctrl+Z / Ctrl+Shift+Z: taslakta geri al / yinele")
            box.label(text="T: iz ile başlangıç noktası (eksen boyunca adım adım)")
            box.prop(context.scene, "blendcad_draw_target", expand=True)
            box.label(text="Esc: duraklat (Seç) · ikinci Esc: kapat")
            box.label(text="Rakam yaz: ölçü · Tab: sonraki alan · C: kapat · F: yüzey")
            box.label(text="W seç · L doğru · A teğet yay · E 3 nokta yay · M merkezli")
            box.label(text="O daire · R dikdörtgen · S/K spline · P kalem · Q önceki araç")
            box.label(text="X/Y/Z eksen kilidi · Shift+X/Y/Z, V düzlem · G geçici zemin")
            box.label(text="Shift+Q düzlem seç · I ızgara · Shift 15°")
            box.label(text="F5 nokta · F6 kenar · F7 kılavuz · F8 tüm yakalama · Ctrl: geçici yok")
            box.label(text="Seç (W): kutu / Shift+tık çoklu seçim · sağ tık: birleştir · V: tutamaç")
            box.label(text="Virgül: pivot yönelimi · Shift+K: Kes (çizgiyle böl)")
            box.label(text="F9: yüzeyde çiz (model köşe / kenarlarına yapış)")
            if hasattr(context.scene, "blendcad_snap_radius"):
                row = box.row(align=True)
                row.prop(context.scene, "blendcad_snap_points", text="Nokta", toggle=True)
                row.prop(context.scene, "blendcad_snap_edges", text="Kenar", toggle=True)
                row.prop(context.scene, "blendcad_snap_guides", text="Kılavuz", toggle=True)
                row.prop(context.scene, "blendcad_grid_snap", text="Izgara", toggle=True)
                box.prop(context.scene, "blendcad_snap_radius")
            if hasattr(context.scene, "blendcad_autogrid"):
                box.prop(context.scene, "blendcad_autogrid")
                from .draw_surface import METHOD_NAMES, method_current
                box.menu("BLENDCAD_MT_surf_method", icon="SNAP_FACE",
                         text="Çizim metodu: " + METHOD_NAMES[method_current(context)])
            if hasattr(context.scene, "blendcad_orient"):
                box.prop(context.scene, "blendcad_orient")
            if hasattr(context.scene, "blendcad_drag_relative"):
                box.prop(context.scene, "blendcad_drag_relative")
            if hasattr(context.scene, "blendcad_grid_show"):
                box.prop(context.scene, "blendcad_grid_show")
            box.prop(context.scene, "blendcad_grid_alpha", slider=True)
            if hasattr(context.scene, "blendcad_grid_fade"):
                box.prop(context.scene, "blendcad_grid_fade", slider=True)
                box.prop(context.scene, "blendcad_grid_size")
            if hasattr(context.scene, "blendcad_surf_grid"):
                box.prop(context.scene, "blendcad_surf_grid")
                box.prop(context.scene, "blendcad_plane_alpha", slider=True)

        box = layout.box()
        row = box.row(align=True)
        row.prop(context.scene, "blendcad_poly_smooth")
        sub = row.row(align=True)
        sub.active = context.scene.blendcad_poly_smooth
        sub.prop(context.scene, "blendcad_poly_corner", text="")
        if context.mode == "EDIT_MESH":
            r = box.row()
            r.scale_y = 1.3
            r.operator("blendcad.mesh_to_wire", icon="CURVE_BEZCURVE")
        else:
            box.label(text="Mesh → tel kafes: mesh edit modunda kenar seç", icon="INFO")


# ================================================================ kısıtlar

class BLENDCAD_PT_constraints(_Sub, bpy.types.Panel):
    bl_label = "BlendCAD: Kısıtlar"
    bl_idname = "BLENDCAD_PT_constraints"
    bl_order = 2
    bl_options = {"DEFAULT_CLOSED"}

    @classmethod
    def poll(cls, context):
        from . import blendcad
        return blendcad.legacy_panels() and _ready()

    def draw(self, context):
        from . import constraints
        layout = self.layout
        sc = context.scene
        row = layout.row(align=True)
        row.prop(sc, "blendcad_auto_constraints", toggle=True)
        row.prop(sc, "blendcad_show_constraints", toggle=True)
        row = layout.row(align=True)
        row.operator("blendcad.constraint_solve", text="Çöz", icon="CON_TRACKTO")
        op = row.operator("blendcad.constraint_clear", text="Otomatikleri Sil", icon="X")
        op.auto_only = True
        op = row.operator("blendcad.constraint_clear", text="", icon="TRASH")
        op.auto_only = False
        items = list(constraints.all_constraints(sc))
        if not items:
            layout.label(text="Kısıt yok · Çiz penceresinden KISIT araçlarını kullan",
                         icon="INFO")
            return
        bad = sum(1 for _, _, c in items if c.enabled and not c.ok)
        layout.label(text=f"{len(items)} kısıt" + (f" · {bad} sağlanamadı" if bad else ""),
                     icon="ERROR" if bad else "CHECKMARK")
        col = layout.column(align=True)
        for ob, i, c in items[:60]:
            r = col.row(align=True)
            r.prop(c, "enabled", text="")
            name = constraints.NAMES.get(c.kind, c.kind)
            if c.kind == "AXIS":
                name += " " + "XYZ"[c.axis]
            r.label(text=f"{name}{' (oto)' if c.auto else ''}",
                    icon="CHECKMARK" if c.ok or not c.enabled else "ERROR")
            if c.kind in ("DISTANCE", "PTLINE", "LINEDIST", "CENTERDIST", "RADIUS", "ANGLE"):
                r.prop(c, "driven", text="", icon="HIDE_OFF" if c.driven else "LINKED")
            if c.kind in ("DISTANCE", "PTLINE", "LINEDIST", "CENTERDIST"):
                r.prop(c, "length", text="")
            elif c.kind == "RADIUS":
                r.prop(c, "length", text="Ø/2" if c.axis == 1 else "R")
            elif c.kind == "ANGLE":
                r.prop(c, "angle", text="")
            else:
                r.label(text=constraints.describe(c))
            op = r.operator("blendcad.constraint_remove", text="", icon="X")
            op.obj, op.index = ob.name, i
        if len(items) > 60:
            col.label(text=f"… {len(items) - 60} kısıt daha")
        lks = [(ob, i, lk) for ob in context.scene.objects if ob.type == "CURVE"
               for i, lk in enumerate(ob.cad.links)]
        if lks:                                    # ilişkisel desen / yansıtma (v0.21)
            box = layout.box()
            box.label(text=f"İlişkiler ({len(lks)})", icon="LINKED")
            for ob, i, lk in lks[:30]:
                r = box.row(align=True)
                r.prop(lk, "enabled", text="")
                name = {"RPAT": "Dikdörtgen desen", "CPAT": "Dairesel desen",
                        "PROJ": "Yansıtma"}[lk.kind]
                r.label(text=f"{ob.name}: {name}", icon="ERROR" if lk.info else "NONE")
                if lk.kind == "RPAT":
                    r.prop(lk, "n1", text="")
                    r.prop(lk, "s1", text="")
                    if lk.n2 > 1:
                        r.prop(lk, "n2", text="")
                        r.prop(lk, "s2", text="")
                elif lk.kind == "CPAT":
                    r.prop(lk, "n1", text="")
                    r.prop(lk, "angle", text="")
                op = r.operator("blendcad.link_remove", text="", icon="X")
                op.obj, op.index = ob.name, i
                if lk.info:
                    box.label(text=lk.info, icon="ERROR")


# ================================================================ yüzeyler

class BLENDCAD_PT_surfaces(_Sub, bpy.types.Panel):
    bl_label = "BlendCAD: Yüzeyler"
    bl_idname = "BLENDCAD_PT_surfaces"
    bl_order = 2

    def draw_header(self, context):
        t = get_target(context)
        self.layout.label(text=f"({len(t.cad.patches)})")

    def draw(self, context):
        layout = self.layout
        p = get_target(context).cad
        layout.template_list("BLENDCAD_UL_patches", "", p, "patches", p, "active_patch", rows=4)
        i = p.active_patch
        if 0 <= i < len(p.patches):
            patch = p.patches[i]
            box = layout.box()
            if patch.info:
                box.label(text=patch.info, icon="NONE" if patch.ok else "ERROR")
            row = box.row(align=True)
            op = row.operator("blendcad.select_patch_curves", text="Eğrilerini Seç",
                              icon="RESTRICT_SELECT_OFF")
            op.index = i
            op = row.operator("blendcad.remove_patch", text="Sil", icon="TRASH")
            op.index = i
            if patch.method == "NETWORK":     # v0.53.0: ana yüzeyin oyukları
                col = box.column(align=True)
                col.label(text="Oyuk (ağa dokunmayan kapalı eğriler)")
                col.prop(patch, "pocket_dir")
                row = col.row(align=True)
                row.prop(patch, "pocket_depth")
                row.prop(patch, "pocket_flip", toggle=True)
                sub = col.column(align=True)
                sub.active = patch.pocket_depth > 0
                sub.prop(patch, "pocket_draft")
                sub.prop(patch, "pocket_lip")
                sub.prop(patch, "pocket_floor")
            else:
                box.prop(patch, "blend")
            eff = p.surface_blend if patch.blend == "BODY" else patch.blend
            if patch.method == "NETWORK":
                eff = "SHARP"
            if eff == "TANGENT":
                row = box.row(align=True)
                row.prop(patch, "own_weight", text="", icon="DECORATE_OVERRIDE")
                sub = row.row(align=True)
                sub.active = patch.own_weight
                sub.prop(patch, "tangent_weight")
        layout.prop(p, "surface_blend")
        if p.surface_blend == "TANGENT" or any(
                pt.blend == "TANGENT" for pt in p.patches):
            layout.prop(p, "tangent_weight", slider=True)
        layout.prop(p, "make_solid")
        sc = context.scene                                  # v0.47.0: yüzey analizi
        row = layout.row(align=True)                        # v0.47.3: görünüm anahtarları
        row.prop(sc, "blendcad_show_markers", text="İşaretçiler", toggle=True)
        row.prop(sc, "blendcad_show_wires", text="Tel kafes", toggle=True)
        layout.prop(sc, "blendcad_analysis", expand=True)
        if sc.blendcad_analysis == "ZEBRA":
            row = layout.row(align=True)
            row.prop(sc, "blendcad_zebra_count")
            row.prop(sc, "blendcad_zebra_axis", text="")
        row = layout.row(align=True)                        # v0.47.1: tel kalitesi
        row.prop(sc, "blendcad_comb", toggle=True)
        sub = row.row(align=True)
        sub.active = sc.blendcad_comb
        sub.prop(sc, "blendcad_comb_scale", text="Ölçek")
        layout.operator("blendcad.fair_curves", icon="SMOOTHCURVE").scope = "BODY"


# ================================================================ simetri

class BLENDCAD_PT_mirror(_Sub, bpy.types.Panel):
    bl_label = "BlendCAD: Simetri"
    bl_idname = "BLENDCAD_PT_mirror"
    bl_order = 3
    bl_options = {"DEFAULT_CLOSED"}

    def draw_header(self, context):
        self.layout.prop(get_target(context).cad, "use_mirror", text="")

    def draw(self, context):
        layout = self.layout
        p = get_target(context).cad
        layout.active = p.use_mirror
        row = layout.row(align=True)
        row.prop(p, "mirror_x", toggle=True)
        row.prop(p, "mirror_y", toggle=True)
        row.prop(p, "mirror_z", toggle=True)
        layout.prop(p, "mirror_center")


# ================================================================ boolean

class BLENDCAD_PT_boolean(_Sub, bpy.types.Panel):
    bl_label = "BlendCAD: Boolean"
    bl_idname = "BLENDCAD_PT_boolean"
    bl_order = 4
    bl_options = {"DEFAULT_CLOSED"}

    def draw_header(self, context):
        self.layout.prop(get_target(context).cad, "use_booleans", text="")

    def draw(self, context):
        layout = self.layout
        sc = context.scene
        t = get_target(context)
        p = t.cad
        layout.operator("blendcad.rebuild", text="Yenile (baştan hesapla)", icon="FILE_REFRESH")
        layout.active = p.use_booleans

        box = layout.box()
        split = box.row(align=True)
        col = split.column(align=True)
        r = col.row(align=True)
        r.label(text="", icon="COLORSET_04_VEC")
        r.prop(sc, "blendcad_target", text="Gövde")
        r.operator("blendcad.set_target_active", text="", icon="RESTRICT_SELECT_OFF")
        r = col.row(align=True)
        r.label(text="", icon="COLORSET_02_VEC")
        r.prop(sc, "blendcad_bool_tool", text="İkincil")
        r.operator("blendcad.pick_bool_tool", text="", icon="RESTRICT_SELECT_OFF")
        sw = split.column(align=True)
        sw.prop(sc, "blendcad_bool_highlight", text="", emboss=False,
                icon="HIDE_OFF" if sc.blendcad_bool_highlight else "HIDE_ON")
        sw.operator("blendcad.swap_bool", text="", icon="UV_SYNC_SELECT")

        box.row(align=True).prop(sc, "blendcad_bool_type", expand=True)
        rr = box.row()
        rr.scale_y = 1.2
        rr.operator("blendcad.add_boolean", icon="ADD")
        tool = sc.blendcad_bool_tool
        if tool is not None and tool.cad.is_cad and "Kapalı katı" not in tool.cad.status:
            box.label(text="İkincil gövde kapalı katı değil", icon="ERROR")
        if "Kapalı katı" not in p.status:
            col = box.column(align=True)
            col.scale_y = 0.8
            col.label(text="Ana gövde açık kabuk (yüzey):", icon="INFO")
            col.label(text="Kesim yüzeyi deler, Kesişim içte kalanı bırakır; Birleşim olmaz")

        if not any(f.op == "BOOLEAN" for f in p.features):
            return
        layout.template_list("BLENDCAD_UL_features", "bools", p, "features", p, "active_bool",
                             rows=3)
        i = p.active_bool
        if 0 <= i < len(p.features) and p.features[i].op == "BOOLEAN":
            f = p.features[i]
            box = layout.box()
            box.row(align=True).prop(f, "bool_type", expand=True)
            box.prop(f, "tool")
            row = box.row(align=True)
            row.prop(f, "edge_size")
            if f.edge_size > 0:
                row.prop(f, "edge_mode", text="")
            if p.use_mirror and (p.mirror_x or p.mirror_y or p.mirror_z):
                box.prop(f, "mirror_tool")
            draw_info(box, context, f, i)
            row = box.row(align=True)
            op = row.operator("blendcad.swap_existing_bool", text="Gövde ⇄ İkincil",
                              icon="UV_SYNC_SELECT")
            op.index = i
            op = row.operator("blendcad.remove_feature", text="Sil", icon="TRASH")
            op.index = i
        else:
            layout.label(text="Ayrıntı için listeden bir boolean seç")


# ================================================================ fillet

class BLENDCAD_PT_fillet(_Sub, bpy.types.Panel):
    bl_label = "BlendCAD: Fillet"
    bl_idname = "BLENDCAD_PT_fillet"
    bl_order = 5
    bl_options = {"DEFAULT_CLOSED"}

    def draw_header(self, context):
        self.layout.prop(get_target(context).cad, "use_bevels", text="")

    def draw(self, context):
        layout = self.layout
        p = get_target(context).cad
        layout.operator("blendcad.rebuild", text="Yenile (baştan hesapla)", icon="FILE_REFRESH")
        layout.active = p.use_bevels
        col = layout.column(align=True)
        col.prop(p, "corner_mode", text="Köşe")
        if p.corner_mode == "TRANSITION":
            col.prop(p, "transition_factor")
        if p.corner_mode != "EDGEWISE":
            col.prop(p, "smooth_corners")
        layout.prop(p, "default_bevel", text="Yeni fillet ölçüsü")
        row = layout.row(align=True)
        row.prop(p, "ghost_bevel", icon="GHOST_ENABLED")
        row.prop(p, "preview_bevel", text="Önizlemede gerçek")

        if not any(core.is_bevel(f) for f in p.features):
            layout.label(text="Kenar seçiminde kenarları seç, B'ye bas", icon="INFO")
            return
        layout.template_list("BLENDCAD_UL_features", "bevels", p, "features", p, "active_bevel",
                             rows=4)
        i = p.active_bevel
        if 0 <= i < len(p.features) and core.is_bevel(p.features[i]):
            f = p.features[i]
            box = layout.box()
            row = box.row(align=True)
            row.prop(f, "kind", text="")
            row.prop(f, "size")
            if len(f.geo_edges):
                box.label(text=f"{len(f.segs)} tel kafes + {len(f.geo_edges)} gövde kenarı "
                               "(boolean'dan)", icon="EDGESEL")
            draw_info(box, context, f, i)
            op = box.operator("blendcad.remove_feature", text="Fillet'i Sil", icon="TRASH")
            op.index = i
        else:
            layout.label(text="Ayrıntı için listeden bir fillet seç")


# ================================================================ profil süpürme (v0.26.0)

class BLENDCAD_PT_sweep(_Sub, bpy.types.Panel):
    bl_label = "BlendCAD: Profil Süpürme"
    bl_idname = "BLENDCAD_PT_sweep"
    bl_order = 6
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        sc = context.scene
        p = get_target(context).cad
        from . import pick
        box = layout.box()
        col = box.column(align=True)
        col.scale_y = 0.85
        col.label(text="Bir profili bir yol boyunca süpürüp gövdeden", icon="INFO")
        col.label(text="çıkarır / ekler (Inventor Süpür): fillet'in")
        col.label(text="kuramadığı kenara pah, yay, kıvrım, oluk.")
        box.separator()
        col = box.column(align=True)
        col.label(text="1) Profil: XY'de çiz — orijin = kenar,", icon="CURVE_BEZCURVE")
        col.label(text="    +Y = dışarı (gövde -Y tarafında)")
        box.prop(sc, "blendcad_sweep_profile", text="Profil")
        box.row(align=True).prop(sc, "blendcad_sweep_type", expand=True)
        col = box.column(align=True)
        col.label(text="2) Kenar Seç'te yol kenarlarını seç → P", icon="EDGESEL")
        rr = box.row()
        rr.scale_y = 1.2
        running = pick.is_running()
        rr.enabled = running and sc.blendcad_sweep_profile is not None
        rr.operator("blendcad.add_sweep", icon="ADD")
        if not running:
            box.label(text="Kenar Seç kapalı (Seçim ve Tel Kafes paneli)", icon="DOT")

        if not any(f.op == "SWEEP" for f in p.features):
            return
        layout.template_list("BLENDCAD_UL_features", "sweeps", p, "features", p,
                             "active_sweep", rows=3)
        i = p.active_sweep
        if not (0 <= i < len(p.features) and p.features[i].op == "SWEEP"):
            layout.label(text="Ayrıntı için listeden bir süpürme seç")
            return
        f = p.features[i]
        box = layout.box()
        box.row(align=True).prop(f, "bool_type", expand=True)
        box.prop(f, "profile")
        row = box.row(align=True)
        row.label(text=f"Yol: {len(f.segs)} tel kafes + {len(f.geo_edges)} gövde kenarı",
                  icon="CURVE_PATH")
        op = row.operator("blendcad.sweep_set_path", text="Seçimi Yol Yap", icon="EDGESEL")
        op.index = i
        box.label(text="Yerleşim:")
        box.row(align=True).prop(f, "sw_place", expand=True)
        if f.sw_place == "AUTO":
            box.row(align=True).prop(f, "sw_ref", expand=True)
            col = box.column(align=True)
            col.prop(f, "sw_angle")
            row = col.row(align=True)
            row.prop(f, "sw_off_x")
            row.prop(f, "sw_off_y")
            row = col.row(align=True)
            row.prop(f, "sw_scale")
            row.prop(f, "sw_flip", toggle=True)
        box.label(text="Açık profil:")
        box.row(align=True).prop(f, "sw_close", expand=True)
        row = box.row(align=True)
        row.prop(f, "sw_reverse", toggle=True)
        row.prop(f, "sw_extend_auto", toggle=True)
        if f.sw_extend_auto:
            box.prop(f, "sw_extend")
        row = box.row(align=True)
        row.prop(f, "edge_size")
        if f.edge_size > 0:
            row.prop(f, "edge_mode", text="")
        if p.use_mirror and (p.mirror_x or p.mirror_y or p.mirror_z):
            box.prop(f, "mirror_tool")
        draw_info(box, context, f, i)
        op = box.operator("blendcad.remove_feature", text="Süpürmeyi Sil", icon="TRASH")
        op.index = i


# ================================================================ işlem sırası

class BLENDCAD_PT_order(_Sub, bpy.types.Panel):
    bl_label = "BlendCAD: İşlem Sırası"
    bl_idname = "BLENDCAD_PT_order"
    bl_order = 7
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        p = get_target(context).cad
        if not len(p.features):
            layout.label(text="Henüz fillet ya da boolean yok")
            return
        layout.label(text="Yukarıdan aşağı uygulanır (ör. fillet → kesim → fillet)")
        row = layout.row()
        row.template_list("BLENDCAD_UL_features", "order", p, "features", p, "active_order",
                          rows=4)
        col = row.column(align=True)
        i = p.active_order
        op = col.operator("blendcad.move_feature", text="", icon="TRIA_UP")
        op.index, op.direction = i, -1
        op = col.operator("blendcad.move_feature", text="", icon="TRIA_DOWN")
        op.index, op.direction = i, 1
        col.separator()
        op = col.operator("blendcad.remove_feature", text="", icon="X")
        op.index = i


# ================================================================ ayarlar

class BLENDCAD_PT_settings(_Sub, bpy.types.Panel):
    bl_label = "BlendCAD: Ayarlar"
    bl_idname = "BLENDCAD_PT_settings"
    bl_order = 8
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        p = get_target(context).cad
        col = layout.column(align=True)
        col.prop(p, "live")
        col.prop(p, "preview")
        col.prop(p, "preview_bevel")
        col.prop(p, "ghost_bevel")
        if hasattr(context.scene, "blendcad_grid_alpha"):
            col.prop(context.scene, "blendcad_grid_alpha", slider=True)
            if hasattr(context.scene, "blendcad_grid_fade"):
                col.prop(context.scene, "blendcad_grid_fade", slider=True)
                col.prop(context.scene, "blendcad_grid_size")
        col = layout.column(align=True)
        col.prop(p, "lin_defl")
        col.prop(p, "ang_defl")
        col.prop(p, "join_tol")
        box = layout.box()
        c = core._client()
        try:
            prefs = context.preferences.addons[__package__].preferences
            box.prop(prefs, "background")
        except Exception:
            pass
        box.label(text=c.describe(), icon="CHECKMARK" if c.mode == "process" else "INFO")
        layout.operator("blendcad.diag", icon="INFO")


# ================================================================ export

class BLENDCAD_PT_export(_Sub, bpy.types.Panel):
    bl_label = "BlendCAD: Export"
    bl_idname = "BLENDCAD_PT_export"
    bl_order = 9
    bl_options = {"DEFAULT_CLOSED"}

    def draw(self, context):
        layout = self.layout
        r = layout.row()
        r.scale_y = 1.3
        r.operator("blendcad.export_step", icon="EXPORT")
        layout.label(text="Bevel ve boolean'lar dahil, birim: mm")


classes = (
    BLENDCAD_UL_patches,
    BLENDCAD_UL_features,
    BLENDCAD_PT_main,
    BLENDCAD_PT_select,
    BLENDCAD_PT_constraints,
    BLENDCAD_PT_surfaces,
    BLENDCAD_PT_mirror,
    BLENDCAD_PT_boolean,
    BLENDCAD_PT_fillet,
    BLENDCAD_PT_sweep,
    BLENDCAD_PT_order,
    BLENDCAD_PT_settings,
    BLENDCAD_PT_export,
)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
