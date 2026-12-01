# -*- coding: utf-8 -*-
"""Max2Cycles: 3ds Max (V-Ray / Corona) sahnelerini Blender Cycles'a dönüştürür."""

bl_info = {
    "name": "Max2Cycles (V-Ray / Corona -> Cycles)",
    "author": "Max2Cycles",
    "version": (1, 0, 0),
    "blender": (4, 2, 0),
    "location": "File > Import > Max2Cycles Package (.m2c.json) ; 3D View > N panel > Max2Cycles",
    "description": "3ds Max V-Ray / Corona sahnelerini materyal, doku, ışık, kamera ve render "
                   "ayarlarıyla Cycles'a çevirir",
    "category": "Import-Export",
}

if "bpy" in locals():
    import importlib
    for _m in ("colors", "package", "nodes", "report", "context", "textures", "materials",
               "calibration", "lights", "cameras", "world", "scene"):
        if _m in locals():
            importlib.reload(locals()[_m])

import os

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, IntProperty, StringProperty
from bpy_extras.io_utils import ImportHelper

from . import colors, package, nodes, report, context, textures, materials, calibration, \
    lights, cameras, world, scene


class M2C_OT_import(bpy.types.Operator, ImportHelper):
    """3ds Max'ten Max2Cycles dışa aktarıcı ile çıkarılmış paketi içe aktar"""
    bl_idname = "import_scene.max2cycles"
    bl_label = "Max2Cycles Paketini İçe Aktar"
    bl_options = {"REGISTER", "UNDO", "PRESET"}

    filename_ext = ".json"
    filter_glob: StringProperty(default="*.m2c.json", options={"HIDDEN"})

    import_geometry: BoolProperty(name="Geometri", default=True)
    import_lights: BoolProperty(name="Işıklar", default=True)
    import_cameras: BoolProperty(name="Kameralar", default=True)
    import_world: BoolProperty(name="Ortam (HDRI / Sky)", default=True)
    setup_render: BoolProperty(name="Render ayarları", default=True)
    convert_unused: BoolProperty(name="Kullanılmayan materyaller de", default=False,
                                 description="Sahnede atanmamış materyalleri de (fake user ile) çevir")
    pack_images: BoolProperty(name="Dokuları .blend'e göm", default=False)
    fbx_importer: EnumProperty(name="FBX okuyucu", default="AUTO", items=[
        ("AUTO", "Otomatik", ""), ("PYTHON", "Python (import_scene.fbx)", ""),
        ("CPP", "C++ (wm.fbx_import)", "")])
    colors_srgb: BoolProperty(name="Renk değerleri sRGB", default=True,
                              description="Max renk kutuları gamma 2.2/sRGB olarak saklanır "
                                          "(Max 2014+ varsayılanı)")
    fog_mode: EnumProperty(name="Cam sisi", default="AUTO", items=[
        ("AUTO", "Otomatik", "Kapalı hacimlerde Volume Absorption, açık/ince yüzeylerde renk tonu"),
        ("VOLUME", "Volume Absorption", ""), ("TINT", "Renk tonu", ""), ("OFF", "Kapalı", "")])
    glass_thickness: FloatProperty(name="İnce cam kalınlığı (m)", default=0.004, min=0.0001,
                                   max=0.1, precision=4)
    use_displacement: BoolProperty(name="Displacement", default=True)
    displacement_subdiv: IntProperty(name="Displacement alt bölüm", default=3, min=0, max=6)
    bump_distance: FloatProperty(name="Bump mesafesi (m)", default=0.01, min=0.0, max=1.0,
                                 precision=4)
    light_multiplier: FloatProperty(name="Işık çarpanı", default=1.0, min=0.0)
    exposure_offset: FloatProperty(name="Pozlama düzeltmesi (stop)", default=0.0)
    env_rotation_offset: FloatProperty(name="Ortam dönüş düzeltmesi (°)", default=90.0)
    view_transform: EnumProperty(name="Görünüm dönüşümü", default="AUTO", items=[
        ("AUTO", "Otomatik", "Kaynak renderer'ın tonlamasına göre"),
        ("Standard", "Standard", ""), ("AgX", "AgX", ""),
        ("Khronos PBR Neutral", "Khronos PBR Neutral", "")])
    max_samples: IntProperty(name="En fazla örnek", default=1024, min=16)

    def draw(self, context):
        l = self.layout
        b = l.box()
        b.label(text="İçerik")
        for p in ("import_geometry", "import_lights", "import_cameras", "import_world",
                  "setup_render", "convert_unused", "pack_images"):
            b.prop(self, p)
        b = l.box()
        b.label(text="Dönüşüm")
        for p in ("colors_srgb", "fog_mode", "glass_thickness", "use_displacement",
                  "displacement_subdiv", "bump_distance", "fbx_importer"):
            b.prop(self, p)
        b = l.box()
        b.label(text="Işık / Pozlama")
        for p in ("light_multiplier", "exposure_offset", "env_rotation_offset", "view_transform",
                  "max_samples"):
            b.prop(self, p)

    def execute(self, context):
        opts = {k: getattr(self, k) for k in (
            "import_geometry", "import_lights", "import_cameras", "import_world", "setup_render",
            "convert_unused", "pack_images", "fbx_importer", "colors_srgb", "fog_mode",
            "glass_thickness", "use_displacement", "displacement_subdiv", "bump_distance",
            "light_multiplier", "exposure_offset", "env_rotation_offset", "view_transform",
            "max_samples")}
        try:
            rep = scene.import_package(self.filepath, **opts)
        except Exception as e:
            import traceback
            traceback.print_exc()
            self.report({"ERROR"}, "Max2Cycles: %s" % e)
            return {"CANCELLED"}
        n = rep.stats.get("çevrilen materyal", 0)
        w = len(rep.warnings)
        self.report({"WARNING" if w else "INFO"},
                    "Max2Cycles: %d materyal, %d ışık, %d uyarı (import_report.txt)"
                    % (n, rep.stats.get("ışık", 0), w))
        return {"FINISHED"}


class M2C_OT_open_report(bpy.types.Operator):
    """Son dönüşüm raporunu Text Editor'de aç"""
    bl_idname = "max2cycles.open_report"
    bl_label = "Raporu Aç"

    def execute(self, context):
        path = context.scene.get("max2cycles_report", "")
        if not path or not os.path.isfile(path):
            self.report({"WARNING"}, "Rapor bulunamadı")
            return {"CANCELLED"}
        txt = bpy.data.texts.load(path)
        for area in context.screen.areas if context.screen else []:
            if area.type == "TEXT_EDITOR":
                area.spaces.active.text = txt
                break
        self.report({"INFO"}, "Rapor Text Editor'e yüklendi: %s" % txt.name)
        return {"FINISHED"}


def _rot_update(self, context):
    world.set_env_rotation(context.scene.world, self.max2cycles_env_rotation)


class M2C_PT_panel(bpy.types.Panel):
    bl_label = "Max2Cycles"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Max2Cycles"

    def draw(self, context):
        l = self.layout
        sc = context.scene
        l.operator(M2C_OT_import.bl_idname, icon="IMPORT")
        if sc.get("max2cycles_package"):
            l.label(text=os.path.basename(os.path.dirname(sc["max2cycles_package"])), icon="PACKAGE")
            l.operator(M2C_OT_open_report.bl_idname, icon="TEXT")
            l.prop(sc, "max2cycles_env_rotation")
            l.prop(sc.view_settings, "exposure", text="Pozlama")
            l.prop(sc.view_settings, "view_transform", text="Görünüm")


def menu_func(self, context):
    self.layout.operator(M2C_OT_import.bl_idname, text="Max2Cycles Package (.m2c.json)")


CLASSES = (M2C_OT_import, M2C_OT_open_report, M2C_PT_panel)


def register():
    for c in CLASSES:
        bpy.utils.register_class(c)
    bpy.types.TOPBAR_MT_file_import.append(menu_func)
    bpy.types.Scene.max2cycles_env_rotation = FloatProperty(
        name="Ortam dönüşü (°)", default=90.0, update=_rot_update,
        description="HDRI yönünü Max ile eşleştirmek için düzeltme")


def unregister():
    bpy.types.TOPBAR_MT_file_import.remove(menu_func)
    for c in reversed(CLASSES):
        bpy.utils.unregister_class(c)
    del bpy.types.Scene.max2cycles_env_rotation
