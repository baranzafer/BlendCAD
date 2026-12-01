# -*- coding: utf-8 -*-
"""3ds Max olmadan dışa aktarıcının serileştirme mantığını sahte bir pymxs ile sınar.

Gerçek Max davranışının birebir taklidi değildir; amaç JSON üretim yolundaki
Python hatalarını (tip dönüşümleri, referanslar, asset paketleme) yakalamaktır.
Kullanım: python test_exporter_mock.py
"""
import json
import os
import sys
import tempfile
import types


class Cls(object):
    def __init__(self, name):
        self.name = name

    def __str__(self):
        return self.name


class MaxObj(object):
    _h = [100]

    def __init__(self, cls, sup, name="", **props):
        self._cls, self._sup = Cls(cls), Cls(sup)
        self.name = name
        self._props = props
        MaxObj._h[0] += 1
        self._handle = MaxObj._h[0]


class Color(object):
    def __init__(self, r, g, b, a=0):
        self.r, self.g, self.b, self.a = r, g, b, a


class Name(object):
    def __init__(self, s):
        self.s = s

    def __str__(self):
        return "#" + self.s


def classOf(v):
    if isinstance(v, MaxObj):
        return v._cls
    if isinstance(v, Color):
        return Cls("Color")
    if isinstance(v, Name):
        return Cls("Name")
    if isinstance(v, list):
        return Cls("Array")
    return Cls(type(v).__name__)


def superClassOf(v):
    return v._sup if isinstance(v, MaxObj) else Cls("Value")


rt = types.SimpleNamespace(
    classOf=classOf, superClassOf=superClassOf, Name=Name,
    getPropNames=lambda o: [Name(k) for k in o._props] if isinstance(o, MaxObj) else None,
    getProperty=lambda o, n: o._props[str(n)[1:]],
    getHandleByAnim=lambda o: o._handle,
    getNumSubTexmaps=lambda o: 0, getNumSubMtls=lambda o: 0,
    mapPaths=types.SimpleNamespace(getFullFilePath=lambda p: ""),
    maxFilePath="", maxFileName="test.max",
)
sys.modules["pymxs"] = types.SimpleNamespace(runtime=rt)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "max_exporter"))
import max2cycles_export as ex  # noqa: E402

tmp = tempfile.mkdtemp()
tex = os.path.join(tmp, "src", "wood.jpg")
os.makedirs(os.path.dirname(tex))
open(tex, "wb").write(b"x")

uv = MaxObj("StandardUVGen", "UVGenClass", U_Tiling=2.0, mapChannel=1)
bmp = MaxObj("Bitmaptexture", "textureMap", "wood", filename=tex, coords=uv, monoOutput=0)
missing = MaxObj("Bitmaptexture", "textureMap", "gone", filename="C:\\yok\\gone.png")
mtl = MaxObj("VRayMtl", "material", "Paint", diffuse=Color(255, 0, 0), texmap_diffuse=bmp,
             reflection_glossiness=0.8, brdf_type=4, option_flag=True, nan_val=float("nan"),
             texmap_bump=missing, layers=[bmp, None, 1.5], mode=Name("abc"))
loop = MaxObj("Mix", "textureMap", "loop")
loop._props["map1"] = loop       # döngüsel referans

e = ex.Exporter(os.path.join(tmp, "out"))
e.units_to_m = 0.01
rid = e.add_node(mtl, "mtl")
lid = e.add_node(loop, "map")
n = e.nodes[rid]
p = n["props"]
assert p["diffuse"] == {"t": "color", "v": [255.0, 0.0, 0.0, 0.0]}, p["diffuse"]
assert p["texmap_diffuse"]["t"] == "ref"
bm = e.nodes[p["texmap_diffuse"]["id"]]
assert bm["props"]["filename"]["path"] == "textures/wood.jpg", bm["props"]["filename"]
assert bm["props"]["coords"]["props"]["u_tiling"] == 2.0
assert os.path.isfile(os.path.join(tmp, "out", "textures", "wood.jpg"))
assert p["nan_val"] is None
assert p["mode"] == "abc"
assert p["layers"]["t"] == "arr" and p["layers"]["v"][1] is None
assert e.nodes[lid]["props"]["map1"] == {"t": "ref", "id": lid}
assert any("gone.png" in w for w in e.warnings)
json.dumps(e.nodes)
print("exporter mock: OK (%d düğüm, %d asset, %d uyarı)" % (len(e.nodes), len(e.assets), len(e.warnings)))
