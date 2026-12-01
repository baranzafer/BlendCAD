# -*- coding: utf-8 -*-
"""Cycles ışık ölçümleri: calibration.py'deki sabitleri doğrular / yeniden ölçer.

Ölçülenler (beyaz Lambert düzlem, Standard görünüm, pozlama 0):
  1) Alan ışığı  P = L*pi*A  -> piksel ~ L
  2) Güneş lambası  S = pi    -> piksel ~ 1
  3) MULTIPLE_SCATTERING gökyüzü, güneş 60°  -> BLENDER_SKY_WHITE_RADIANCE
Kullanım: python calibrate.py   (bpy modülü gerekir)
"""
import math
import os
import tempfile

import bpy
import numpy as np

TMP = tempfile.mkdtemp()
_n = [0]


def setup():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.engine = "CYCLES"
    sc.cycles.samples = 64
    sc.cycles.device = "CPU"
    sc.cycles.use_denoising = False
    sc.render.resolution_x = sc.render.resolution_y = 32
    sc.view_settings.view_transform = "Standard"
    sc.view_settings.exposure = 0
    me = bpy.data.meshes.new("p")
    me.from_pydata([(-50, -50, 0), (50, -50, 0), (50, 50, 0), (-50, 50, 0)], [], [(0, 1, 2, 3)])
    o = bpy.data.objects.new("p", me)
    sc.collection.objects.link(o)
    m = bpy.data.materials.new("w")
    pr = m.node_tree.nodes["Principled BSDF"]
    pr.inputs["Base Color"].default_value = (1, 1, 1, 1)
    pr.inputs["Specular IOR Level"].default_value = 0
    pr.inputs["Roughness"].default_value = 1
    me.materials.append(m)
    cd = bpy.data.cameras.new("c")
    cd.type = "ORTHO"
    cd.ortho_scale = 0.5
    c = bpy.data.objects.new("c", cd)
    c.location = (0, 0, 0.3)
    sc.collection.objects.link(c)
    sc.camera = c
    w = bpy.data.worlds.new("w")
    sc.world = w
    return sc, w


def measure(sc):
    _n[0] += 1
    p = os.path.join(TMP, "m%d.exr" % _n[0])
    sc.render.image_settings.file_format = "OPEN_EXR"
    sc.render.filepath = p
    bpy.ops.render.render(write_still=True)
    im = bpy.data.images.load(p)
    a = np.array(im.pixels[:]).reshape(-1, 4)[:, :3].mean(0)
    return a, 0.2126 * a[0] + 0.7152 * a[1] + 0.0722 * a[2]


def light(sc, kind, energy, **kw):
    d = bpy.data.lights.new("l", kind)
    d.energy = energy
    for k, v in kw.items():
        setattr(d, k, v)
    o = bpy.data.objects.new("l", d)
    o.location = (0, 0, 1.0)
    sc.collection.objects.link(o)


sc, w = setup()
w.node_tree.nodes["Background"].inputs[1].default_value = 0
light(sc, "AREA", math.pi * 200 * 200, size=200)
print("Alan ışığı L=1      :", measure(sc))
sc, w = setup()
w.node_tree.nodes["Background"].inputs[1].default_value = 0
light(sc, "SUN", math.pi)
print("Güneş lambası S=pi  :", measure(sc))
sc, w = setup()
nt = w.node_tree
sky = nt.nodes.new("ShaderNodeTexSky")
sky.sky_type = "MULTIPLE_SCATTERING"
sky.sun_elevation = math.radians(60)
nt.links.new(sky.outputs[0], nt.nodes["Background"].inputs[0])
print("Gökyüzü (güneş 60°) :", measure(sc), " -> BLENDER_SKY_WHITE_RADIANCE")
