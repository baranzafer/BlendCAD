"""v0.53.0: Ana Yüzey (eğri ağından tek yüzey) ve Oyuk — GERÇEK OCC ile ölçülür.
    /tmp/bpyenv/bin/python devkit/tools/occ_network_check.py <eklenti klasörü>

A) Paraboloit z = 0.3x² − 0.2y² üzerinde 3 × 3 eğri ağı: tek yüz, yüzeyden sapma, eğriler
   üstünde sapma, iç bölgede eğriliğin sürekliliği (G2: dikiş yok).
B) Tampon benzeri ağ (4 × 3, kavisli) + köşeleri yuvarlatılmış oyuk ağzı (önden, X
   doğrultusunda izdüşüm): delikli yüz geçerli, duvar + taban, dikiş sonrası serbest kenar
   yalnız dış sınır, dudak yuvarlatılmış.
C) Hatalı ağlar açıklayıcı hata verir (eksik kesişim, iki yönlü olmayan ağ)."""
import math, os, sys, tempfile, time
import numpy as np
_src = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "/home/claude/blendcad")
_pkg = tempfile.mkdtemp()
os.makedirs(os.path.join(_pkg, "mc"))
open(os.path.join(_pkg, "mc", "__init__.py"), "w").close()
for _f in ("geometry.py", "errors.py", "quadpatch.py", "netmath.py", "netsurf.py"):
    os.symlink(os.path.join(_src, _f), os.path.join(_pkg, "mc", _f))
sys.path.insert(0, _pkg)
from mc import geometry as g
from mc import netsurf as ns
from mc.errors import CadError
from OCP.BRep import BRep_Tool
from OCP.BRepCheck import BRepCheck_Analyzer
from OCP.GeomLProp import GeomLProp_SLProps
from OCP.TopAbs import TopAbs_FACE
from OCP.TopExp import TopExp_Explorer

fails = []


def check(ok, msg):
    print(("  ok  " if ok else "  HATA ") + msg)
    if not ok:
        fails.append(msg)


def faces_of(shape):
    out, ex = [], TopExp_Explorer(shape, TopAbs_FACE)
    while ex.More():
        out.append(ex.Current())
        ex.Next()
    return out


def surf_of(face):
    from OCP.TopoDS import TopoDS
    f = getattr(TopoDS, "Face_s", None) or TopoDS.Face
    return BRep_Tool.Surface_s(f(face))


def bez_fn(fn, p0, p1, n=2):
    """fn(t) → nokta; p0..p1 arası n parçalı kübik Hermite (bezier) segmentleri."""
    segs = []
    ts = np.linspace(0, 1, n + 1)
    h = 1e-5
    for a, b in zip(ts, ts[1:]):
        A, B = fn(a), fn(b)
        dA = (fn(a + h) - fn(a - h)) / (2 * h) if 0 < a else (fn(a + h) - fn(a)) / h
        dB = (fn(b + h) - fn(b - h)) / (2 * h) if b < 1 else (fn(b) - fn(b - h)) / h
        k = (b - a) / 3
        segs.append({"p": [tuple(A), tuple(A + k * dA), tuple(B - k * dB), tuple(B)]})
    return segs


# ---------------------------------------------------------------- A
print("A) paraboloit 3 × 3")
f = lambda x, y: 0.3 * x * x - 0.2 * y * y
segs = []
for y in (0.0, 0.45, 1.0):
    segs += bez_fn(lambda t, y=y: np.array([t, y, f(t, y)]), 0, 1, n=3)
for x in (0.0, 0.55, 1.0):
    segs += bez_fn(lambda t, x=x: np.array([x, t, f(x, t)]), 0, 1, n=3)
t0 = time.time()
faces, label, lips = ns.network_faces(segs, {}, False, 1e-6)
print("   ", label, f"{(time.time() - t0) * 1000:.0f} ms")
check(len(faces) == 1, "tek yüz")
S = surf_of(faces[0])
err = 0.0
for u in np.linspace(0, 1, 21):
    for v in np.linspace(0, 1, 21):
        p = S.Value(u, v)
        err = max(err, abs(p.Z() - f(p.X(), p.Y())))
check(err < 1e-4, f"paraboloitten sapma {err:.2e}")
ks = []
for u in np.linspace(0.02, 0.98, 97):
    pr = GeomLProp_SLProps(S, u, 0.5, 2, 1e-9)
    ks.append(pr.MeanCurvature())
jump = float(np.max(np.abs(np.diff(ks))))
check(jump < 0.02, f"orta çizgide eğrilik sıçraması yok (en büyük adım {jump:.4f}, G2)")

# ---------------------------------------------------------------- B
print("B) tampon ağı + oyuk")
W, H, D = 1.6, 0.35, 0.18          # genişlik (y), yükseklik (z), kavis (x)
bump = lambda y, z: 0.5 + D * (1 - (2 * y / W) ** 2) * (1 - 0.3 * (z / H - 0.5) ** 2)
segs = []
for z in (0.0, 0.12, 0.25, H):
    segs += bez_fn(lambda t, z=z: np.array([bump(-W / 2 + W * t, z), -W / 2 + W * t, z]),
                   0, 1, n=4)
for y in (-W / 2, 0.0, W / 2):
    segs += bez_fn(lambda t, y=y: np.array([bump(y, H * t), y, H * t]), 0, 1, n=2)
# oyuk ağzı: önden (x = 1.0 düzleminde) köşeleri yuvarlatılmış dikdörtgen, merkez y=0.35
cy, cz, hw, hh, r = 0.35, 0.12, 0.18, 0.05, 0.025
pts = []
k = 4 / 3 * math.tan(math.pi / 8)


def arcseg(c, a0):
    a1 = a0 + math.pi / 2
    P0 = c + r * np.array([0, math.cos(a0), math.sin(a0)])
    P3 = c + r * np.array([0, math.cos(a1), math.sin(a1)])
    T0 = np.array([0, -math.sin(a0), math.cos(a0)])
    T1 = np.array([0, -math.sin(a1), math.cos(a1)])
    return {"p": [tuple(P0), tuple(P0 + k * r * T0), tuple(P3 - k * r * T1), tuple(P3)]}


X0 = 1.0
cs = [np.array([X0, cy + hw - r, cz - hh + r]), np.array([X0, cy + hw - r, cz + hh - r]),
      np.array([X0, cy - hw + r, cz + hh - r]), np.array([X0, cy - hw + r, cz - hh + r])]
mouth = []
for i, a0 in enumerate((-math.pi / 2, 0.0, math.pi / 2, math.pi)):
    s = arcseg(cs[i], a0)
    mouth.append(s)
    nxt = arcseg(cs[(i + 1) % 4], a0 + math.pi / 2)
    mouth.append({"p": [s["p"][3], nxt["p"][0]]})
opts = {"dir": "X", "depth": 0.04, "draft": 4.0, "floor": True, "lip": 0.006}
t0 = time.time()
faces, label, lips = ns.network_faces(segs + mouth, opts, False, 1e-6)
print("   ", label, f"{(time.time() - t0) * 1000:.0f} ms")
check(BRepCheck_Analyzer(faces[0]).IsValid(), "delikli ana yüz geçerli")
check(len(faces) == 1 + 8 + 1, f"ana yüz + 8 duvar + taban ({len(faces)})")
shape, info = g.assemble(faces, [], 1e-4, False)
print("   ", info)
from OCP.BRepBuilderAPI import BRepBuilderAPI_Sewing
sew = BRepBuilderAPI_Sewing(1e-4)
for fc in faces:
    sew.Add(fc)
sew.Perform()
check(sew.NbFreeEdges() == 4, f"serbest kenar yalnız dış sınır ({sew.NbFreeEdges()})")
# oyuk derinliği: tabanın x'i ağızdan derinde (içe = -X: ön yüz +X'e bakıyor)
fl = faces[-1]
from OCP.BRepBndLib import BRepBndLib
from OCP.Bnd import Bnd_Box
bb = Bnd_Box()
(getattr(BRepBndLib, "Add_s", None) or BRepBndLib.Add)(fl, bb)
xmin, ymin, zmin, xmax, ymax, zmax = bb.Get()
top_x = bump(cy, cz)
check(xmax < top_x - 0.03, f"taban içeride (taban x {xmax:.3f} < ağız x {top_x:.3f})")
check(len(lips) == 1, "dudak kaydı")
t0 = time.time()
out, ok = ns.apply_lips(shape, lips, [], 1e-6, g.fillet_edges)
print(f"    dudak {(time.time() - t0) * 1000:.0f} ms")
check(ok and len(faces_of(out)) > len(faces_of(shape)),
      f"dudak yuvarlandı ({len(faces_of(shape))} → {len(faces_of(out))} yüz)")
check(BRepCheck_Analyzer(out).IsValid(), "yuvarlanmış gövde geçerli")

# aynalı: y=0 düzlemine göre; dudak iki tarafta da
shape2, info2 = g.assemble(faces, [((0, 0, 0), (0, 1, 0))], 1e-4, False)
out2, ok2 = ns.apply_lips(shape2, lips, [((0, 0, 0), (0, 1, 0))], 1e-6, g.fillet_edges)
check(ok2 and len(faces_of(out2)) >= len(faces_of(shape2)) + 2,
      f"aynada iki dudak ({len(faces_of(shape2))} → {len(faces_of(out2))} yüz)")

# önizleme
t0 = time.time()
pf, plab, _ = ns.network_faces(segs + mouth, opts, True, 1e-6)
check(len(pf) == 10, f"önizleme {(time.time() - t0) * 1000:.0f} ms")

# ---------------------------------------------------------------- C
print("C) hatalı ağlar")
bad = segs[:8] + bez_fn(lambda t: np.array([bump(-W / 2, 0.12 * t), -W / 2, 0.12 * t]), 0, 1) \
    + bez_fn(lambda t: np.array([bump(W / 2, 0.12 * t), W / 2, 0.12 * t]), 0, 1) \
    + bez_fn(lambda t: np.array([bump(0, 0.06 * t), 0, 0.06 * t]), 0, 1, n=1)
try:
    ns.network_faces(bad, {}, False, 1e-6)
    check(False, "eksik ağ reddedilmeli")
except CadError as e:
    check("eksik" in str(e) or "dokunmayan" in str(e) or "kesmiyor" in str(e),
          f"eksik ağ: {e}")
try:
    ns.network_faces(segs[:8], {}, False, 1e-6)
    check(False, "tek yönlü ağ reddedilmeli")
except CadError as e:
    check(True, f"tek yönlü: {e}")

print("SONUÇ:", "tamam" if not fails else f"{len(fails)} hata")
sys.exit(1 if fails else 0)
