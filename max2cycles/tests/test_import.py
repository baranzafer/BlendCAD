# -*- coding: utf-8 -*-
"""Örnek paketleri Blender'a aktarır, sonuçları doğrular ve küçük bir render alır.

Kullanım:  python test_import.py <paket klasörleri kökü> [--render]
"""
import os
import sys

import bpy

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "blender_addon"))
import max2cycles  # noqa: E402
from max2cycles import scene as m2c_scene  # noqa: E402

FAIL = []


def check(cond, msg):
    print(("  OK   " if cond else "  FAIL ") + msg)
    if not cond:
        FAIL.append(msg)


def nodes_of(mat, idname):
    return [n for n in mat.node_tree.nodes if n.bl_idname == idname]


def run(pkg_dir, render):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    try:
        max2cycles.register()
    except ValueError:
        pass
    print("\n=== %s ===" % os.path.basename(pkg_dir))
    rep = m2c_scene.import_package(pkg_dir)
    sc = bpy.context.scene
    mats = {m.name: m for m in bpy.data.materials}
    for name in ("CarPaint_Red", "Chrome", "Glass_Tinted", "Glass_Thin", "Rubber", "Rim_Blend",
                 "Ground_Matte", "Headlight_Emit"):
        check(name in mats, "materyal var: " + name)
    body = bpy.data.objects.get("Body")
    check(body is not None and [s.material.name for s in body.material_slots] == ["CarPaint_Red", "Chrome"],
          "Body slotları doğru")
    for m in mats.values():
        out = nodes_of(m, "ShaderNodeOutputMaterial")
        if out:
            check(out[0].inputs["Surface"].is_linked, "yüzey bağlı: " + m.name)
    check(bpy.data.objects["Ground"].is_shadow_catcher, "zemin shadow catcher")
    check(sc.camera is not None and sc.camera.name == "PhysCam", "aktif kamera")
    check(sc.render.engine == "CYCLES", "Cycles")
    check(sc.world is not None and len(sc.world.node_tree.nodes) > 2, "dünya node'ları")
    imgs = [i for i in bpy.data.images if i.source in ("FILE", "TILED")]
    check(len(imgs) >= 2, "dokular yüklendi (%d)" % len(imgs))
    for i in imgs:
        check(i.has_data or os.path.isfile(bpy.path.abspath(i.filepath)), "doku dosyası: " + i.name)
    print("  view: %s exposure %.2f" % (sc.view_settings.view_transform, sc.view_settings.exposure))
    print("  istatistik:", rep.stats)
    print("  uyarı:", len(rep.warnings))
    if "vray" in pkg_dir:
        g = mats["Glass_Tinted"]
        check(g.node_tree.nodes["Material Output"].inputs["Volume"].is_linked,
              "kapalı cam -> Volume Absorption")
        t = mats["Glass_Thin"]
        check(not t.node_tree.nodes["Material Output"].inputs["Volume"].is_linked,
              "ince cam -> hacim yok")
        check(len(nodes_of(mats["CarPaint_Red"], "ShaderNodeTexVoronoi")) == 1, "car paint flakes")
        check(len(nodes_of(mats["Rubber"], "ShaderNodeNormalMap")) == 1, "normal map")
        check(any(l.data.type == "AREA" for l in bpy.data.objects if l.type == "LIGHT"), "alan ışığı")
    else:
        check(len(nodes_of(sc.world, "ShaderNodeTexSky")) == 1, "gökyüzü")
    if render:
        sc.cycles.samples = 24
        sc.cycles.device = "CPU"
        sc.render.resolution_percentage = 100
        sc.render.filepath = os.path.join(pkg_dir, "test_render.png")
        bpy.ops.render.render(write_still=True)
        print("  render:", sc.render.filepath)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(pkg_dir, "converted.blend"))


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    root = args[0] if args else "sample_packages"
    for d in sorted(os.listdir(root)):
        p = os.path.join(root, d)
        if os.path.isfile(os.path.join(p, "scene.m2c.json")):
            run(p, "--render" in sys.argv)
    print("\nSONUÇ:", "BAŞARILI" if not FAIL else "%d HATA" % len(FAIL))
    sys.exit(1 if FAIL else 0)
