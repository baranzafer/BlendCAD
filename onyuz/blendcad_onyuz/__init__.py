# SPDX-License-Identifier: GPL-3.0-or-later
"""BlendCAD Önyüz — BlendCAD araçlarının Surface Mesh tasarım diliyle görünüm içi paneli.

Yalnızca önyüz: düğmeler etkin aracı, alt tür seçimini ve aç/kapa durumlarını
değiştirir; hiçbir modelleme işlevi çalıştırmaz. Panel motoru (motor.py)
Surface Mesh 1.0.9'dan (GPL-3.0-or-later, 3Dartmodeling) uyarlanmıştır.
"""

import bpy

from . import motor, veri


# ---------------------------------------------------------------------------
# Ayarlar
# ---------------------------------------------------------------------------

def _redraw(self, context):
    motor._ui_redraw(context)


_CORNERS = {
    "BOTTOM_LEFT": (0.0, 0.0),
    "BOTTOM_RIGHT": (1.0, 0.0),
    "TOP_LEFT": (0.0, 1.0),
    "TOP_RIGHT": (1.0, 1.0),
}


def _on_snap(self, context):
    pos = _CORNERS.get(self.toolbar_corner)
    if pos is not None and tuple(self.toolbar_pos) != pos:
        self.toolbar_pos = pos
    if self.toolbar_tucked != "NONE":
        self.toolbar_tucked = "NONE"
    if pos is not None:
        want = bool(self.toolbar_bottom_row) and pos[1] == 0.0
        if self.toolbar_horizontal != want:
            self.toolbar_horizontal = want
    _redraw(self, context)


def _on_bottom_row(self, context):
    want = bool(self.toolbar_bottom_row) and float(self.toolbar_pos[1]) <= 1e-6
    if self.toolbar_horizontal != want:
        self.toolbar_horizontal = want
    _redraw(self, context)


def _on_tab(self, context):
    self.flyout = ""
    _redraw(self, context)


def _tab_items(self, context):
    return _TAB_ITEMS


_TAB_ITEMS = veri.tab_items()


def _props_class():
    ann = {
        "toolbar_show": bpy.props.BoolProperty(
            name="Görünüm paneli", default=True, update=_redraw,
            description="BlendCAD araç panelini 3B görünümün içinde göster"),
        "toolbar_corner": bpy.props.EnumProperty(
            name="Köşeye yasla", default="TOP_RIGHT", update=_on_snap,
            description="Paneli görünümün bir köşesine taşır (başlığından sürükleyerek "
                        "her yere konabilir; bu, kaybolduğunda geri getirmenin yolu)",
            items=[("BOTTOM_LEFT", "Sol alt", ""), ("BOTTOM_RIGHT", "Sağ alt", ""),
                   ("TOP_LEFT", "Sol üst", ""), ("TOP_RIGHT", "Sağ üst", "")]),
        "toolbar_pos": bpy.props.FloatVectorProperty(
            name="Panel konumu", size=2, default=(1.0, 1.0), min=0.0, max=1.0,
            update=_redraw),
        "toolbar_tucked": bpy.props.EnumProperty(
            name="Kenara saklı", default="NONE", update=_redraw,
            items=[("NONE", "Görünür", ""), ("LEFT", "Sol", ""), ("RIGHT", "Sağ", ""),
                   ("BOTTOM", "Alt", ""), ("TOP", "Üst", "")]),
        "toolbar_bottom_row": bpy.props.BoolProperty(
            name="Altta satır", default=True, update=_on_bottom_row,
            description="Panel görünümün altına bırakılınca yatay bir şerit olur"),
        "toolbar_row_cap": bpy.props.FloatProperty(
            name="Satır yüksekliği", default=0.0, min=0.0, max=4000.0, update=_redraw),
        "toolbar_col_height": bpy.props.FloatProperty(
            name="Panel yüksekliği", default=0.0, min=0.0, max=8000.0, update=_redraw),
        "toolbar_horizontal": bpy.props.BoolProperty(
            name="Satır düzeni", default=False, update=_redraw),
        "panel_scale": bpy.props.FloatProperty(
            name="Panel ölçeği", default=0.8, min=0.7, max=1.0, update=_redraw),
        "tab": bpy.props.EnumProperty(
            name="Sekme", items=_tab_items, update=_on_tab),
        "active_tool": bpy.props.StringProperty(name="Etkin araç", update=_redraw),
        "flyout": bpy.props.StringProperty(name="Açık alt tür listesi", update=_redraw),
        "variants": bpy.props.StringProperty(name="Seçili alt türler", update=_redraw),
        "folded": bpy.props.StringProperty(name="Kapalı bölümler", update=_redraw),
    }
    for ident, prop, b in veri.toggles():
        ann[prop] = bpy.props.BoolProperty(
            name=b["title"], description=b["desc"], default=False, update=_redraw)
    return type("BCUI_Props", (bpy.types.PropertyGroup,), {"__annotations__": ann})


BCUI_Props = _props_class()


# ---------------------------------------------------------------------------
# Operatörler (arka uç yok)
# ---------------------------------------------------------------------------

def _header(context, text):
    for area in getattr(context.screen, "areas", ()):
        if area.type == "VIEW_3D":
            try:
                area.header_text_set(text)
            except Exception:
                pass


class BCUI_OT_tool(bpy.types.Operator):
    """BlendCAD aracını seç"""

    bl_idname = "bcui.tool"
    bl_label = "BlendCAD aracı"
    bl_options = {"REGISTER"}

    ident: bpy.props.StringProperty()
    parent: bpy.props.StringProperty()

    @classmethod
    def description(cls, context, properties):
        try:
            p = context.scene.bcui_props
            ident = properties.ident
            if not properties.parent:
                ident = veri.resolve(p, ident)
            return veri.tooltip(ident) or ident
        except Exception:
            return "BlendCAD aracı"

    def execute(self, context):
        p = context.scene.bcui_props
        ident = self.ident
        if self.parent:
            veri.set_choice(p, self.parent, ident)
        else:
            ident = veri.resolve(p, ident)
        x = veri.find(ident)
        if x is None:
            return {"CANCELLED"}
        p.flyout = ""
        if p.active_tool == ident and not self.parent:
            p.active_tool = ""
            _header(context, None)
            return {"FINISHED"}
        p.active_tool = ident
        steps = x.get("steps") or ()
        _header(context, f"{x['title']}" + (f"  —  {steps[0]}" if steps else ""))
        self.report({"INFO"}, f"Önyüz: “{x['title']}” seçildi — işlev henüz bağlı değil")
        return {"FINISHED"}


class BCUI_OT_flyout(bpy.types.Operator):
    """Bu düğmenin alt türlerini göster"""

    bl_idname = "bcui.flyout"
    bl_label = "Alt türler"
    bl_options = {"REGISTER"}

    ident: bpy.props.StringProperty()

    def execute(self, context):
        p = context.scene.bcui_props
        p.flyout = "" if p.flyout == self.ident else self.ident
        return {"FINISHED"}


class BCUI_OT_drop(bpy.types.Operator):
    """Etkin aracı bırak, açık listeyi kapat"""

    bl_idname = "bcui.drop"
    bl_label = "Aracı bırak"
    bl_options = {"REGISTER"}

    @classmethod
    def poll(cls, context):
        p = getattr(context.scene, "bcui_props", None)
        return bool(p and (p.flyout or p.active_tool))

    def execute(self, context):
        p = context.scene.bcui_props
        if p.flyout:
            p.flyout = ""
        elif p.active_tool:
            p.active_tool = ""
            _header(context, None)
        return {"FINISHED"}


# ---------------------------------------------------------------------------
# Kenar çubuğu (N)
# ---------------------------------------------------------------------------

class BCUI_PT_sidebar(bpy.types.Panel):
    bl_label = "BlendCAD Önyüz"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "BlendCAD"

    def draw(self, context):
        layout = self.layout
        p = context.scene.bcui_props
        box = layout.box()
        row = box.row()
        row.scale_y = 1.4
        row.prop(p, "toolbar_show", icon="VIEW3D")
        if p.toolbar_show and motor._gizmos_off(context):
            col = box.column(align=True)
            col.alert = True
            col.label(text="Bu görünümde Gizmo kapalı:", icon="ERROR")
            col.label(text="panel görünür ama tıklanamaz.")
            col.prop(context.space_data, "show_gizmo", text="Gizmo'yu aç")
        if p.toolbar_show:
            sub = box.column(align=True)
            sub.prop(p, "tab", text="")
            sub.separator()
            sub.label(text="Başlıktan sürükle: taşı")
            sub.label(text="Kenar tutamağından sürükle: boyutla")
            sub.prop(p, "toolbar_corner", text="")
            sub.prop(p, "panel_scale")
            sub.prop(p, "toolbar_bottom_row")
            if p.toolbar_horizontal:
                sub.prop(p, "toolbar_row_cap", text="Satır yüksekliği (0 = oto)")
            else:
                sub.prop(p, "toolbar_col_height", text="Panel yüksekliği (0 = oto)")
            if p.toolbar_tucked != "NONE":
                box.operator("bcui.ui_untuck", icon="TRIA_RIGHT")
            if motor._TB_SETUP_ERRORS:
                err = box.column(align=True)
                err.alert = True
                err.label(text="Panel sorunları:", icon="ERROR")
                for line in motor._TB_SETUP_ERRORS[:4]:
                    err.label(text=line[:58])
        if p.active_tool:
            x = veri.find(p.active_tool)
            if x:
                b = layout.box()
                b.label(text=x["title"], icon="TOOL_SETTINGS")
                b.operator("bcui.drop", text="Aracı bırak", icon="X")
        layout.label(text="Önyüz sürümü: işlevler bağlı değil", icon="INFO")


# ---------------------------------------------------------------------------
# Kayıt
# ---------------------------------------------------------------------------

_CLASSES = (
    BCUI_Props,
    BCUI_OT_tool,
    BCUI_OT_flyout,
    BCUI_OT_drop,
    motor.BCUI_OT_ui_toggle,
    motor.BCUI_OT_ui_fold,
    motor.BCUI_OT_ui_set_enum,
    motor.BCUI_OT_ui_slider,
    motor.BCUI_OT_ui_drag_panel,
    motor.BCUI_OT_ui_resize_panel,
    motor.BCUI_OT_ui_untuck,
    motor.BCUI_GGT_panel,
    BCUI_PT_sidebar,
)

_KEYMAPS = []


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    bpy.types.Scene.bcui_props = bpy.props.PointerProperty(type=BCUI_Props)
    motor._toolbar_start()
    kc = bpy.context.window_manager.keyconfigs.addon
    if kc:
        km = kc.keymaps.new(name="3D View", space_type="VIEW_3D")
        kmi = km.keymap_items.new("bcui.drop", "ESC", "PRESS")
        _KEYMAPS.append((km, kmi))


def unregister():
    for km, kmi in _KEYMAPS:
        try:
            km.keymap_items.remove(kmi)
        except Exception:
            pass
    _KEYMAPS.clear()
    motor._toolbar_stop()
    del bpy.types.Scene.bcui_props
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
