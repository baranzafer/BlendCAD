"""GERÇEK Blender + OCC: Ana yüzey (v0.53.0) — tampon benzeri eğri ağı + oyuk, baştan sona.

Kullanım: xvfb-run -a python bpy_network_check.py <blendcad'in üst klasörü> [çıktı.png]

Ağ: 4 yatay × 3 dikey kavisli kesit (Blender bezier eğrileri), ön yüzde köşeleri
yuvarlatılmış kanal ağzı (ayrı kapalı eğri, X doğrultusunda izdüşürülür).
  * Shift+Enter yolu (ui.apply_surface, method NETWORK) yeni gövde kurar
  * oyuk ayarları (derinlik / eğim / taban / dudak) yeniden hesaplatır, mesh büyür
  * Y simetrisiyle iki oyuk
  * ağ eksikse yüzey eklenmez, sebep yazılır
PNG verilirse matcap (araba boyası) ile ön görünüş çizilir (yansıma düzgünlüğü)."""
import math
import sys

PNG = sys.argv[-1] if sys.argv[-1].endswith(".png") else None
ROOT = sys.argv[-2] if PNG else sys.argv[-1]
sys.path.insert(0, ROOT)
import bpy  # noqa: E402
import addon_utils  # noqa: E402
import numpy as np  # noqa: E402

fails = []


def check(ok, msg):
    print(("  ok  " if ok else "  HATA ") + msg)
    if not ok:
        fails.append(msg)


def _raise(e):
    raise e


addon_utils.enable("blendcad", default_set=True, handle_error=_raise)
from blendcad import core, ui  # noqa: E402

C = bpy.context
sc = C.scene
C.preferences.addons["blendcad"].preferences.background = False
for o in list(sc.objects):
    bpy.data.objects.remove(o)

W, H, D = 1.6, 0.35, 0.18
bump = lambda y, z: 0.5 + D * (1 - (2 * y / W) ** 2) * (1 - 0.3 * (z / H - 0.5) ** 2)


def hermite(fn, n):
    ts = np.linspace(0, 1, n + 1)
    h = 1e-5
    pts, hl, hr = [], [], []
    for k, t in enumerate(ts):
        P = fn(t)
        d = (fn(min(t + h, 1)) - fn(max(t - h, 0))) / (min(t + h, 1) - max(t - h, 0))
        pts.append(P)
        hl.append(P - d / (3 * n))
        hr.append(P + d / (3 * n))
    return pts, hl, hr


def curve_obj(name, splines, cyclic=False):
    cu = bpy.data.curves.new(name, "CURVE")
    cu.dimensions = "3D"
    for pts, hl, hr in splines:
        sp = cu.splines.new("BEZIER")
        sp.bezier_points.add(len(pts) - 1)
        for bp, p, a, b in zip(sp.bezier_points, pts, hl, hr):
            bp.handle_left_type = bp.handle_right_type = "FREE"
            bp.co, bp.handle_left, bp.handle_right = p, a, b
        sp.use_cyclic_u = cyclic
    ob = bpy.data.objects.new(name, cu)
    sc.collection.objects.link(ob)
    return ob


splines = []
for z in (0.0, 0.12, 0.25, H):
    splines.append(hermite(lambda t, z=z: np.array([bump(-W / 2 + W * t, z), -W / 2 + W * t, z]),
                           4))
for y in (-W / 2, 0.0, W / 2):
    splines.append(hermite(lambda t, y=y: np.array([bump(y, H * t), y, H * t]), 2))
net = curve_obj("Ag", splines)

# kanal ağzı: x = 1 düzleminde, köşe yarıçapı r
cy, cz, hw, hh, r = 0.35, 0.12, 0.18, 0.05, 0.025
k = 4 / 3 * math.tan(math.pi / 8) * r
X0 = 1.0
corners = [(cy + hw - r, cz - hh + r), (cy + hw - r, cz + hh - r), (cy - hw + r, cz + hh - r),
           (cy - hw + r, cz - hh + r)]
pts, hl, hr = [], [], []
for i, a0 in enumerate((-math.pi / 2, 0.0, math.pi / 2, math.pi)):
    c = np.array([X0, *corners[i]])
    a1 = a0 + math.pi / 2
    for a, first in ((a0, True), (a1, False)):
        p = c + r * np.array([0, math.cos(a), math.sin(a)])
        t = np.array([0, -math.sin(a), math.cos(a)])
        pts.append(p)
        hl.append(p - k * t if not first else p)            # düz kenar tarafı: tutamaç yok
        hr.append(p + k * t if first else p)
mouth = curve_obj("Agiz", [(pts, hl, hr)], cyclic=True)

refs = [(net, si, i) for si, sp in enumerate(net.data.splines)
        for i in range(len(sp.bezier_points) - 1)]
refs_m = [(mouth, 0, i) for i in range(len(mouth.data.splines[0].bezier_points))]
ok, msg = ui.apply_surface(C, "segs", refs + refs_m, new_body=True, method="NETWORK")
print("   ", msg)
body = sc.blendcad_target
check(ok and body is not None, "Ana yüzey: yeni gövde")
pt = body.cad.patches[0]
check(pt.method == "NETWORK" and pt.ok, f"yüzey: {pt.info}")
check("1 oyuk" in pt.info, "ağız oyuk olarak tanındı")
n0 = len(body.data.polygons)
check(n0 > 100, f"mesh {n0} üçgen")

pt.pocket_dir = "X"
pt.pocket_depth = 0.04
pt.pocket_draft = 4.0
pt.pocket_floor = True
pt.pocket_lip = 0.006
core.rebuild(body)
print("   ", body.cad.status, "|", pt.info)
check(pt.ok, f"oyuk: {pt.info}")
n1 = len(body.data.polygons)
check(n1 > n0, f"oyuk duvarı + dudak mesh'te ({n0} → {n1})")
check("yuvarlatılamadı" not in body.cad.status, "dudak yuvarlandı")
V = np.array([tuple(v.co) for v in body.data.vertices])
inside = V[(abs(V[:, 1] - cy) < hw + 0.01) & (abs(V[:, 2] - cz) < hh + 0.01)]
check(len(inside) and inside[:, 0].min() < bump(cy, cz) - 0.03,
      f"oyuk tabanı içeride (ağız önünde en küçük x {inside[:, 0].min():.3f}, "
      f"yüzey {bump(cy, cz):.3f})")

body.cad.use_mirror = True
body.cad.mirror_y = True
core.rebuild(body)
print("   ", body.cad.status)
ys = np.array([v.co[1] for v in body.data.vertices])
check(ys.min() < -0.5 and pt.ok, "simetri: iki taraf")

# eksik ağ: bir dikey kesit kısa
bad = curve_obj("Eksik", [hermite(lambda t: np.array([bump(0.4, 0.1 * t), 0.4, 0.1 * t]), 1)])
splines2 = [s for s in splines[:4]] + [splines[4], splines[6]]
net2 = curve_obj("Ag2", splines2)
refs2 = [(net2, si, i) for si, sp in enumerate(net2.data.splines)
         for i in range(len(sp.bezier_points) - 1)] + [(bad, 0, 0)]
npatch = len(body.cad.patches)
ok2, msg2 = ui.apply_surface(C, "segs", refs2, method="NETWORK")
print("   ", msg2)
check(not ok2 and len(body.cad.patches) == npatch and "kesmiyor" in msg2,
      "eksik ağ eklenmedi, sebep yazıldı")

if PNG:
    body.cad.use_mirror = False            # tam genişlikte ağ: aynası kendisiyle çakışır
    core.rebuild(body)
    for o in (net, mouth, bad, net2):
        o.hide_render = True
    sc.render.engine = "BLENDER_WORKBENCH"
    sh = sc.display.shading
    sh.light = "MATCAP"
    sh.studio_light = "metal_carpaint.exr"
    sh.color_type = "SINGLE"
    sc.render.resolution_x, sc.render.resolution_y = 1400, 700
    cam_d = bpy.data.cameras.new("K")
    cam_d.type = "ORTHO"
    cam_d.ortho_scale = 1.25
    cam = bpy.data.objects.new("K", cam_d)
    sc.collection.objects.link(cam)
    from mathutils import Vector
    cam.location = Vector((2.4, 1.35, 0.95))
    look = Vector((0.6, 0.2, 0.17)) - cam.location
    cam.rotation_euler = look.to_track_quat("-Z", "Y").to_euler()
    sc.camera = cam
    sc.render.filepath = PNG
    bpy.ops.render.render(write_still=True)
    print("   görüntü:", PNG)

print("SONUÇ:", "tamam" if not fails else f"{len(fails)} hata")
sys.exit(1 if fails else 0)
