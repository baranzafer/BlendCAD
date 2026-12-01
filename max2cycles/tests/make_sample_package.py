# -*- coding: utf-8 -*-
"""Test için 3ds Max dışa aktarıcısının üreteceği biçimde örnek paketler oluşturur.

Gerçek 3ds Max olmadan Blender eklentisini uçtan uca sınamak içindir:
geometri Blender'da kurulup FBX'e yazılır, materyal/ışık/kamera grafiği ise
max2cycles_export.py'nin JSON biçimiyle elle hazırlanır.

Kullanım:  python make_sample_package.py <çıkış klasörü>   (bpy modülü gerekir)
"""

import json
import math
import os
import sys

import bpy
import numpy as np


def C(r, g, b):
    return {"t": "color", "v": [r, g, b, 0]}


def P3(x, y, z):
    return {"t": "p3", "v": [x, y, z]}


def R(i):
    return {"t": "ref", "id": i}


def A(path):
    return {"t": "asset", "orig": "D:\\proje\\maps\\" + os.path.basename(path), "path": path,
            "exists": True, "udim": False}


def ARR(*v):
    return {"t": "arr", "v": list(v)}


def rows(loc=(0, 0, 0), rot_z=0.0, rot_x=0.0):
    """Max Matrix3 satırları (önce X sonra Z dönüşü)."""
    cz, sz = math.cos(rot_z), math.sin(rot_z)
    cx, sx = math.cos(rot_x), math.sin(rot_x)
    # Max satır vektörü: satırlar = yerel eksenlerin dünya karşılığı
    x = [cz, sz, 0]
    y = [-sz * cx, cz * cx, sx]
    z = [sz * sx, -cz * sx, cx]
    return [x, y, z, list(loc)]


def look_at_rows(eye, target):
    from mathutils import Vector
    e, t = Vector(eye), Vector(target)
    f = (t - e).normalized()          # kamera -Z yönüne bakar
    zax = -f
    xax = Vector((0, 0, 1)).cross(zax).normalized()
    yax = zax.cross(xax)
    return [list(xax), list(yax), list(zax), list(e)]


def save_img(path, arr, float_=False):
    h, w = arr.shape[:2]
    img = bpy.data.images.new(os.path.basename(path), w, h, alpha=True, float_buffer=float_)
    px = np.ones((h, w, 4), dtype=np.float32)
    px[..., :arr.shape[2]] = arr
    img.pixels.foreach_set(px.ravel())
    img.filepath_raw = path
    img.file_format = "OPEN_EXR" if float_ else ("JPEG" if path.endswith(".jpg") else "PNG")
    img.save()
    bpy.data.images.remove(img)


def make_textures(tex):
    os.makedirs(tex, exist_ok=True)
    yy, xx = np.mgrid[0:256, 0:256] / 255.0
    # lastik dokusu
    rub = np.stack([0.08 + 0.04 * np.sin(xx * 60)] * 3, -1)
    save_img(os.path.join(tex, "rubber_diffuse.png"), rub)
    # normal map (dalgalı)
    nx = 0.5 + 0.3 * np.sin(xx * 40)
    nrm = np.stack([nx, np.full_like(nx, 0.5), np.full_like(nx, 1.0)], -1)
    save_img(os.path.join(tex, "tread_normal.png"), nrm)
    # roughness
    save_img(os.path.join(tex, "rough.png"), np.stack([0.3 + 0.4 * yy] * 3, -1))
    # HDRI (gökyüzü gradyanı + parlak güneş lekesi)
    h, w = 128, 256
    v, u = np.mgrid[0:h, 0:w]
    sky = np.zeros((h, w, 3), np.float32)
    t = 1 - v / h
    sky[..., 0] = 0.4 + 0.6 * t
    sky[..., 1] = 0.5 + 0.5 * t
    sky[..., 2] = 0.9
    sky[v > h / 2] = 0.15
    d = ((u - 64) ** 2 + (v - 30) ** 2) < 20
    sky[d] = 60.0
    save_img(os.path.join(tex, "studio.exr"), sky, float_=True)
    # backplate
    bp = np.stack([0.2 + 0.6 * yy, 0.3 + 0.4 * yy, 0.35 + 0.2 * xx], -1)
    save_img(os.path.join(tex, "backplate.jpg"), bp)


def build_geometry(out):
    bpy.ops.wm.read_factory_settings(use_empty=True)

    def mat(name):
        return bpy.data.materials.get(name) or bpy.data.materials.new(name)

    # Gövde: 2 slotlu (boya + krom şerit)
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0, 0, 0.8))
    body = bpy.context.object
    body.name = "Body"
    body.scale = (4, 1.8, 0.9)
    bpy.ops.object.transform_apply(scale=True)
    body.data.materials.append(mat("CarPaint_Red"))
    body.data.materials.append(mat("Chrome"))
    for i, p in enumerate(body.data.polygons):
        p.material_index = 1 if p.normal.z < -0.5 else 0
    # Kapalı cam (kalınlıklı)
    bpy.ops.mesh.primitive_cube_add(size=1, location=(0.3, 0, 1.45))
    g = bpy.context.object
    g.name = "SideWindow"
    g.scale = (1.8, 1.7, 0.4)
    bpy.ops.object.transform_apply(scale=True)
    g.data.materials.append(mat("Glass_Tinted"))
    # Tek yüzey ön cam
    bpy.ops.mesh.primitive_plane_add(size=1, location=(1.6, 0, 1.45), rotation=(0, math.radians(60), 0))
    w = bpy.context.object
    w.name = "Windshield"
    w.scale = (0.8, 1.6, 1)
    w.data.materials.append(mat("Glass_Thin"))
    # Lastikler
    for i, (x, y) in enumerate(((1.3, 0.95), (-1.3, 0.95), (1.3, -0.95), (-1.3, -0.95))):
        bpy.ops.mesh.primitive_torus_add(location=(x, y, 0.38), rotation=(math.radians(90), 0, 0),
                                         major_radius=0.28, minor_radius=0.11)
        t = bpy.context.object
        t.name = "Tire_%d" % i
        t.data.materials.append(mat("Rubber"))
        bpy.ops.mesh.primitive_cylinder_add(location=(x, y * 1.02, 0.38),
                                            rotation=(math.radians(90), 0, 0), radius=0.2, depth=0.1)
        r = bpy.context.object
        r.name = "Rim_%d" % i
        r.data.materials.append(mat("Rim_Blend"))
    # Zemin (shadow catcher)
    bpy.ops.mesh.primitive_plane_add(size=30, location=(0, 0, 0))
    gnd = bpy.context.object
    gnd.name = "Ground"
    gnd.data.materials.append(mat("Ground_Matte"))
    # Far (emisyon)
    bpy.ops.mesh.primitive_uv_sphere_add(radius=0.12, location=(2.0, 0.6, 0.9))
    hl = bpy.context.object
    hl.name = "Headlight"
    hl.data.materials.append(mat("Headlight_Emit"))
    # Isim kontrolü: Max'te aynı isimli materyal -> farklı nesneler
    for o in bpy.data.objects:
        if o.type == "MESH" and not o.data.uv_layers:
            o.data.uv_layers.new(name="UVChannel_1")
        elif o.type == "MESH":
            o.data.uv_layers[0].name = "UVChannel_1"
    bpy.ops.export_scene.fbx(filepath=os.path.join(out, "geometry.fbx"), use_selection=False,
                             apply_unit_scale=True, bake_space_transform=False,
                             path_mode="STRIP", object_types={"MESH"})


def vray_nodes():
    n = {}
    n["map_rubber"] = {"kind": "texmap", "class": "Bitmaptexture", "name": "rubber_diffuse",
                       "props": {"filename": A("textures/rubber_diffuse.png"),
                                 "coords": {"t": "obj", "class": "StandardUVGen", "props": {
                                     "u_tiling": 4.0, "v_tiling": 1.0, "u_offset": 0.0, "v_offset": 0.0,
                                     "w_angle": 0.0, "mapchannel": 1, "u_tile": True, "v_tile": True}},
                                 "output": {"t": "obj", "class": "StandardTextureOutput",
                                            "props": {"rgb_level": 1.0, "output_amount": 1.0}},
                                 "monooutput": 0, "alphasource": 0},
                       "extra": {"gamma": 2.2}}
    n["map_nrm_bmp"] = {"kind": "texmap", "class": "VRayBitmap", "name": "tread_nrm",
                        "props": {"hdrimapname": A("textures/tread_normal.png"), "color_space": 0,
                                  "multiplier": 1.0}}
    n["map_nrm"] = {"kind": "texmap", "class": "VRayNormalMap", "name": "VRayNormalMap",
                    "props": {"normal_map": R("map_nrm_bmp"), "normal_map_on": True,
                              "normal_map_multiplier": 1.0, "flip_green": True, "bump_map_on": False}}
    n["map_rough"] = {"kind": "texmap", "class": "CoronaBitmap", "name": "rough",
                      "props": {"filename": A("textures/rough.png"), "uvwscale": P3(2, 2, 1),
                                "uvwoffset": P3(0, 0, 0)}}
    n["map_falloff"] = {"kind": "texmap", "class": "Falloff", "name": "rim_falloff",
                        "props": {"color1": C(255, 255, 255), "color2": C(0, 0, 0), "type": 2,
                                  "ior": 1.6}}
    n["map_dirt"] = {"kind": "texmap", "class": "VRayDirt", "name": "rim_dirt",
                     "props": {"radius": 5.0, "occluded_color": C(0, 0, 0),
                               "unoccluded_color": C(255, 255, 255)}}
    n["map_unknown"] = {"kind": "texmap", "class": "SomePluginMap", "name": "plugin",
                        "props": {"tint": C(200, 100, 50)}}

    n["mtl_paint"] = {"kind": "material", "class": "VRayCarPaintMtl2", "name": "CarPaint_Red",
                      "props": {"base_color": C(160, 10, 12), "base_reflection": 0.5,
                                "base_glossiness": 0.6, "flake_color": C(230, 120, 110),
                                "flake_glossiness": 0.85, "flake_orientation": 0.3,
                                "flake_density": 0.5, "flake_scale": 0.02, "flake_size": 0.6,
                                "flake_mapping_type": 1, "coat_color": C(255, 255, 255),
                                "coat_strength": 0.05, "coat_glossiness": 1.0}}
    n["mtl_chrome"] = {"kind": "material", "class": "VRayMtl", "name": "Chrome",
                       "props": {"diffuse": C(230, 230, 230), "reflection": C(255, 255, 255),
                                 "reflection_glossiness": 0.95, "reflection_metalness": 1.0,
                                 "reflection_fresnel": True, "reflection_lockior": True,
                                 "refraction_ior": 1.6, "brdf_type": 4,
                                 "texmap_bump_multiplier": 30.0}}
    n["mtl_glass"] = {"kind": "material", "class": "VRayMtl", "name": "Glass_Tinted",
                      "props": {"diffuse": C(0, 0, 0), "reflection": C(255, 255, 255),
                                "reflection_glossiness": 1.0, "refraction": C(255, 255, 255),
                                "refraction_glossiness": 1.0, "refraction_ior": 1.52,
                                "refraction_fogcolor": C(120, 170, 150), "refraction_fogmult": 1.0,
                                "refraction_fogdepth": 10.0, "reflection_fresnel": True,
                                "reflection_lockior": True}}
    n["mtl_rubber"] = {"kind": "material", "class": "VRayMtl", "name": "Rubber",
                       "props": {"diffuse": C(20, 20, 20), "texmap_diffuse": R("map_rubber"),
                                 "texmap_diffuse_on": True, "texmap_diffuse_multiplier": 100.0,
                                 "reflection": C(90, 90, 90), "reflection_glossiness": 0.55,
                                 "texmap_reflectionglossiness": R("map_rough"),
                                 "texmap_reflectionglossiness_on": True,
                                 "texmap_reflectionglossiness_multiplier": 50.0,
                                 "texmap_bump": R("map_nrm"), "texmap_bump_on": True,
                                 "texmap_bump_multiplier": 80.0, "reflection_fresnel": True,
                                 "refraction_ior": 1.5, "brdf_useroughness": False}}
    n["mtl_rim_base"] = {"kind": "material", "class": "VRayMtl", "name": "Rim_Base",
                         "props": {"diffuse": C(60, 60, 65), "reflection": C(255, 255, 255),
                                   "reflection_glossiness": 0.8, "reflection_metalness": 1.0,
                                   "refraction_ior": 2.5}}
    n["mtl_rim_coat"] = {"kind": "material", "class": "SomeUnknownMtl", "name": "Rim_Coat",
                         "props": {"diffuse_color": C(20, 20, 20)}}
    n["mtl_rim"] = {"kind": "material", "class": "VRayBlendMtl", "name": "Rim_Blend",
                    "props": {"basemtl": R("mtl_rim_base"),
                              "coatmtl": ARR(R("mtl_rim_coat"), None),
                              "blend": ARR(C(128, 128, 128), C(0, 0, 0)),
                              "texmap_blend": ARR(R("map_dirt"), None),
                              "texmap_blend_multiplier": ARR(100.0, 100.0),
                              "coatmtl_enable": ARR(True, False), "additivemode": False}}
    n["mtl_ground"] = {"kind": "material", "class": "VRayMtlWrapper", "name": "Ground_Matte",
                       "props": {"basemtl": R("mtl_rim_coat"), "matte_surface": True,
                                 "shadows": True, "alpha_contribution": -1.0}}
    n["mtl_head"] = {"kind": "material", "class": "VRayLightMtl", "name": "Headlight_Emit",
                     "props": {"color": C(255, 240, 220), "multiplier": 8.0, "twosided": False}}
    n["mtl_thin"] = {"kind": "material", "class": "CoronaPhysicalMtl", "name": "Glass_Thin",
                     "props": {"basecolor": C(255, 255, 255), "baselevel": 1.0, "baseroughness": 0.0,
                               "roughnessmode": 0, "ior": 1.52, "refractionamount": 1.0,
                               "usethinmode": True, "attenuationcolor": C(100, 140, 120),
                               "attenuationdist": 5.0, "basebumptexmap": R("map_unknown"),
                               "basebumpmapamount": 0.2}}
    n["map_hdr"] = {"kind": "texmap", "class": "VRayBitmap", "name": "studio_hdr",
                    "props": {"hdrimapname": A("textures/studio.exr"), "maptype": 2,
                              "horizontalrotation": 45.0, "multiplier": 1.0, "color_space": 0}}
    n["map_bp"] = {"kind": "texmap", "class": "Bitmaptexture", "name": "backplate",
                   "props": {"filename": A("textures/backplate.jpg"),
                             "coords": {"t": "obj", "class": "StandardUVGen",
                                        "props": {"mappingtype": 1, "mapping": 3}}}}
    return n


def write_vray(out):
    os.makedirs(out, exist_ok=True)
    make_textures(os.path.join(out, "textures"))
    build_geometry(out)
    objects = []
    mats = {"Body": "mtl_paint", "SideWindow": "mtl_glass", "Windshield": "mtl_thin",
            "Ground": "mtl_ground", "Headlight": "mtl_head"}
    for o in ["Body", "SideWindow", "Windshield", "Ground", "Headlight"] + \
             ["Tire_%d" % i for i in range(4)] + ["Rim_%d" % i for i in range(4)]:
        m = mats.get(o, "mtl_rubber" if o.startswith("Tire") else "mtl_rim")
        objects.append({"name": o, "class": "Editable_Poly", "superclass": "GeometryClass",
                        "material": R(m), "flags": {"renderable": True, "primaryvisibility": True,
                                                    "castshadows": True}, "modifiers": []})
    data = {
        "format": "max2cycles", "version": 1,
        "source": {"max_version": [29000, 0, 0], "scene_file": "D:\\proje\\araba.max",
                   "units_to_meters": 0.01, "exported": "2026-12-01"},
        "geometry": {"file": "geometry.fbx", "format": "fbx"},
        "objects": objects,
        "nodes": vray_nodes(),
        "lights": [
            {"name": "VRayLight_Top", "class": "VRayLight",
             "transform": rows((0, 0, 4.0)),
             "props": {"on": True, "type": 0, "multiplier": 6.0, "normalizecolor": 0,
                       "color_mode": 0, "color": C(255, 255, 255), "size0": 100.0, "size1": 50.0,
                       "invisible": True, "doublesided": False}},
            {"name": "VRayLight_Sphere", "class": "VRayLight",
             "transform": rows((-3.0, -2.0, 2.0)),
             "props": {"on": True, "type": 2, "multiplier": 1500.0, "normalizecolor": 1,
                       "color_mode": 1, "color_temperature": 3200.0, "size0": 10.0}},
            {"name": "VRayLight_Dome", "class": "VRayLight", "transform": rows((0, 0, 0)),
             "props": {"on": True, "type": 1, "multiplier": 1.0, "texmap": R("map_hdr"),
                       "texmap_on": True, "invisible": True}},
        ],
        "cameras": [
            {"name": "PhysCam", "class": "Physical",
             "transform": look_at_rows((6.5, -5.0, 1.8), (0, 0, 0.7)), "fov": 40.0,
             "target_distance_m": 8.0,
             "props": {"film_width_mm": 36.0, "focal_length_mm": 50.0, "specify_fov": False,
                       "use_dof": False, "f_number": 8.0, "exposure_gain_type": 1,
                       "exposure_value": 9.5, "iso": 100.0}},
        ],
        "active_camera": "PhysCam",
        "environment": {"use_map": True, "map": R("map_bp"), "background_color": C(0, 0, 0),
                        "exposure_control": {"class": "Physical_Camera_Exposure_Control",
                                             "props": {"use_physical_camera_controls": True,
                                                       "global_ev": 6.0}}},
        "render": {"width": 640, "height": 360, "pixel_aspect": 1.0,
                   "renderer_class": "V_Ray_7__update_5",
                   "renderer_props": {"progressive_noise_threshold": 0.01,
                                      "colormapping_type": 6, "colormapping_burnvalue": 1.0}},
        "assets": [], "warnings": [],
    }
    with open(os.path.join(out, "scene.m2c.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    return out


def write_corona(out):
    """Corona: Sun + Sky, Layered materyal, Corona ışıkları."""
    os.makedirs(out, exist_ok=True)
    make_textures(os.path.join(out, "textures"))
    build_geometry(out)
    n = vray_nodes()
    n["mtl_paint"] = {"kind": "material", "class": "CoronaLayeredMtl", "name": "CarPaint_Red",
                      "props": {"basemtl": R("mtl_paint_base"), "layers": ARR(R("mtl_paint_coat")),
                                "amounts": ARR(1.0), "mixmaps": ARR(R("map_falloff"))}}
    n["mtl_paint_base"] = {"kind": "material", "class": "CoronaPhysicalMtl", "name": "paint_base",
                           "props": {"basecolor": C(20, 40, 160), "baselevel": 1.0,
                                     "baseroughness": 0.35, "metalnessmode": 0, "ior": 1.5,
                                     "clearcoatamount": 1.0, "clearcoatior": 1.5,
                                     "clearcoatroughness": 0.02}}
    n["mtl_paint_coat"] = {"kind": "material", "class": "CoronaPhysicalMtl", "name": "paint_metal",
                           "props": {"basecolor": C(180, 180, 200), "metalnessmode": 1,
                                     "baseroughness": 0.25, "roughnessmode": 0}}
    n["mtl_rubber"]["class"] = "CoronaLegacyMtl"
    n["mtl_rubber"]["props"] = {"colordiffuse": C(25, 25, 25), "leveldiffuse": 1.0,
                                "texmapdiffuse": R("map_rubber"), "texmapondiffuse": True,
                                "mapamountdiffuse": 1.0, "levelreflect": 0.4,
                                "reflectglossiness": 0.5, "fresnelior": 1.5,
                                "texmapbump": R("map_cn"), "mapamountbump": 1.0, "pbrmode": True}
    n["map_cn"] = {"kind": "texmap", "class": "CoronaNormal", "name": "cnormal",
                   "props": {"normalmap": R("map_nrm_bmp"), "multiplier": 1.0, "flipgreen": False}}
    n["map_sky"] = {"kind": "texmap", "class": "CoronaSky", "name": "CoronaSky",
                    "props": {"intensity": 1.0}}
    data = json.load(open(os.path.join(write_vray(out + "_tmp"), "scene.m2c.json")))
    import shutil
    shutil.rmtree(out + "_tmp")
    data["nodes"] = n
    data["lights"] = [
        {"name": "CoronaSun001", "class": "CoronaSun", "transform": rows((50.0, -40.0, 60.0)),
         "target_pos": [0, 0, 0], "props": {"on": True, "intensity": 1.0, "sizemultiplier": 1.0}},
        {"name": "CoronaLight_Rect", "class": "CoronaLight", "transform": rows((0, -3, 2.5), 0,
                                                                                math.radians(-40)),
         "props": {"on": True, "shape": 1, "intensity": 20.0, "intensityunits": 0,
                   "width": 200.0, "height": 100.0, "colormode": 1, "blackbodytemp": 5000.0,
                   "visibledirectly": False}},
    ]
    data["environment"] = {"use_map": True, "map": R("map_sky"), "background_color": C(0, 0, 0)}
    data["cameras"][0]["class"] = "CoronaCam"
    data["cameras"][0]["props"] = {"filmwidth": 36.0}
    data["render"]["renderer_class"] = "CoronaRenderer"
    data["render"]["renderer_props"] = {"colormap_simpleexposure": 0.0,
                                        "colormap_highlightcompression": 2.0,
                                        "progressive_noiselevellimit": 3.0}
    with open(os.path.join(out, "scene.m2c.json"), "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    return out


if __name__ == "__main__":
    base = sys.argv[-1] if len(sys.argv) > 1 else "sample_packages"
    write_vray(os.path.join(base, "vray_car_m2c"))
    write_corona(os.path.join(base, "corona_car_m2c"))
    print("OK", base)
