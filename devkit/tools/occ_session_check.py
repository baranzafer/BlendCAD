"""v0.55.0: oturum kaydı (2026-12-11, Civic tampon köşesi) başarısız girdileri GERÇEK OCC ile.
    python devkit/tools/occ_session_check.py <eklenti klasörü>

Girdiler devkit/ornekler/oturum_20261211/*.json (session_rec'in yazdığı biçim). Beklenen:
  * Dörtgen yamalar (6 ve 5 kenarlı, ince kuyruklu döngü): merkez bulunamaz, tek kesitle iki
    dörtgen kurulur; kesit boyunca iki alt yama G1 (kırılma < 1°).
  * Coons 3 kenar: kurulur ("Coons (3 kenar)", Otomatik'teki gibi).
  * Coons 6 kenar (birleşecek köşe 71°): ne yapılacağını söyleyen hata.
  * Ana yüzey'e yalnız dış döngü: ne yapılacağını söyleyen hata.
  * Düzlem, düzlemsel olmayan döngüde: sapmayı (mm) söyleyen hata."""
import glob, json, math, os, shutil, sys, tempfile
import numpy as np

_src = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "/home/claude/blendcad")
_here = os.path.dirname(os.path.abspath(__file__))
_pkg = tempfile.mkdtemp()
os.makedirs(os.path.join(_pkg, "mc"))
open(os.path.join(_pkg, "mc", "__init__.py"), "w").close()
for _f in ("geometry.py", "errors.py", "quadpatch.py", "netmath.py", "netsurf.py"):
    shutil.copy(os.path.join(_src, _f), os.path.join(_pkg, "mc", _f))
sys.path.insert(0, _pkg)
from mc import geometry as g, quadpatch as q   # noqa: E402
from mc.errors import CadError                 # noqa: E402

fails = []


def check(ok, msg):
    print(("  ok  " if ok else "  HATA ") + msg)
    if not ok:
        fails.append(msg)


def load(n):
    path = os.path.join(_here, "..", "ornekler", "oturum_20261211", f"{n:03d}_CAD_Govde.001.json")
    return json.load(open(path, encoding="utf-8"))


def build(p, method=None):
    b = g.Builder()
    try:
        return b.face(p["chain"], p["sides"], method or p["method"], False)[1], None
    except CadError as e:
        return None, str(e)


def cut_break(p):
    """Kurulan kesitin boyunca iki alt yüzün normal farkı (derece, en büyük)."""
    sd, _C, normal = g.nsided_normals(p["sides"])
    comp, _lbl = g.Builder().face(p["chain"], p["sides"], "QUAD", False)
    faces = g._sub_faces(comp)
    best = None
    for dec in q.decompose_cut(sd, normal):
        P = np.array(dec["spoke_segs"][0]["p"])
        worst = 0.0
        hit = True
        for t in np.linspace(0.05, 0.95, 19):
            x = q._bez(P, t)
            ns = []
            for f in faces:
                if g._face_near(f, x) is None:
                    continue
                v = g._face_normal(f, x)
                c = g._static(g.BRep_Tool, "Surface")(f)
                ns.append((float(np.linalg.norm(x - _closest(c, x))), v / np.linalg.norm(v)))
            ns.sort(key=lambda a: a[0])
            if len(ns) < 2 or ns[1][0] > 1e-4:
                hit = False
                break
            worst = max(worst, math.degrees(math.acos(min(1.0, abs(float(ns[0][1] @ ns[1][1]))))))
        if hit:
            best = worst
            break
    return best


def _closest(surf, x):
    from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
    pr = GeomAPI_ProjectPointOnSurf(g._pnt(x), surf)
    p = pr.NearestPoint()
    return np.array([p.X(), p.Y(), p.Z()])


print("A) Dörtgen yamalar: ince kuyruklu döngüler")
for n in (1, 8):
    p = load(n)["patches"][0]
    lbl, err = build(p, "QUAD")
    check(lbl is not None and "tek kesit" in lbl, f"{len(p['sides'])} kenar: {lbl or err}")
    lbl, err = build(p, "AUTO")
    check(lbl is not None and "Dörtgen yamalar" in lbl, f"{len(p['sides'])} kenar Otomatik: {lbl or err}")
    br = cut_break(p)
    check(br is not None and br < 1.0, f"{len(p['sides'])} kenar: kesitte G1 (kırılma "
                                       f"{'?' if br is None else f'{br:.2f}'}°)")

print("B) Coons")
p = load(10)["patches"][0]
lbl, err = build(p)
check(lbl == "Coons (3 kenar)", f"3 kenar: {lbl or err}")
p = load(3)["patches"][0]
lbl, err = build(p)
check(lbl is None and "Dörtgen yamalar" in err and "keskin" in err, f"6 kenar: {err}")

print("C) Ana yüzey'e yalnız dış döngü")
p = load(2)["patches"][0]
try:
    g.network_faces(p["segs"], p.get("net") or {}, False, 1e-3)
    check(False, "hata bekleniyordu")
except CadError as e:
    check("yalnız dış sınır" in str(e) and "Dörtgen yamalar" in str(e), str(e))

print("D) Düzlem")
p = load(4)["patches"][0]
lbl, err = build(p)
check(lbl is None and "mm" in err and "Otomatik" in err, f"{err}")

print("SONUÇ:", "tamam" if not fails else f"{len(fails)} hata")
sys.exit(1 if fails else 0)
