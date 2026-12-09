# v0.48.0: dörtgen yamalara bölme (quadpatch, Alias gibi) — OCC gerektirmez
# Küre üzerindeki büyük çember yamalarında merkez kürede, kollar kürede, alt yamalar kapalı
# 4 kenarlı döngü; içbükey (Y biçimli) döngüde kolların hepsi içeride kalır ya da açıkça
# reddedilir; kenar bölme yay uzunluğunun ortasından / segment birleşimine yakınsa oradan.
import sys, types, importlib, math
import numpy as np
pkg = types.ModuleType("blendcad"); pkg.__path__ = ["/home/claude/blendcad"]; sys.modules["blendcad"] = pkg
qp = importlib.import_module("blendcad.quadpatch")
fails = 0
def check(ok, msg):
    global fails
    print(("  ok  " if ok else "  HATA ") + msg)
    if not ok: fails += 1


def arc(a, b):
    """Birim küre üzerinde a → b büyük çember yayı (kübik bezier)."""
    a, b = np.array(a, float), np.array(b, float)
    th = math.acos(np.clip(a @ b, -1, 1))
    k = 4 / 3 * math.tan(th / 4)
    n = np.cross(a, b); n /= np.linalg.norm(n)
    ta = np.cross(n, a); tb = np.cross(n, b)
    return {"p": [tuple(a), tuple(a + k * ta), tuple(b - k * tb), tuple(b)]}


def sphere_sides(n, lat_deg):
    lat = math.radians(lat_deg)
    V = [(math.cos(lat) * math.cos(2 * math.pi * k / n), math.cos(lat) * math.sin(2 * math.pi * k / n),
          math.sin(lat)) for k in range(n)]
    return [[arc(V[k], V[(k + 1) % n])] for k in range(n)]


def sphere_normal(sd):
    """Kürede normal = nokta (kenarın yay oranındaki nokta)."""
    def f(i, s):
        side = sd[i]
        P = qp._cubic4(side[0]["p"])
        ts = np.linspace(0, 1, 201)
        Q = np.array([qp._bez(P, t) for t in ts])
        L = np.concatenate([[0], np.cumsum(np.linalg.norm(np.diff(Q, axis=0), axis=1))])
        t = float(np.interp(s * L[-1], L, ts))
        q = qp._bez(P, t)
        return q / np.linalg.norm(q)
    return f


print("A) Küre: 3, 5, 6, 7 kenarlı yamalar")
for n, lat in ((3, 25), (5, 20), (6, 20), (7, 30)):
    sd = sphere_sides(n, lat)
    d = qp.decompose(sd, sphere_normal(sd))
    C = d["center"]
    check(abs(np.linalg.norm(C) - 1) < 5e-3, f"{n} kenar: merkez kürede (|C| = {np.linalg.norm(C):.4f})")
    check(float(np.dot(d["cnormal"], C / np.linalg.norm(C))) > 0.999, f"{n} kenar: merkez normali küre normali")
    worst = max(abs(np.linalg.norm(sp.X, axis=1) - 1).max() for sp in d["spokes"])
    check(worst < 0.01, f"{n} kenar: kollar küreye yakın (en büyük sapma {worst:.4f})")
    check(d["quality"] > 40, f"{n} kenar: merkezde açılar dengeli ({d['quality']:.0f}°)")
    ok = len(d["quads"]) == n
    for quad in d["quads"]:
        ok &= len(quad) == 4
        pts = [(np.array(s[0]["p"][0]), np.array(s[-1]["p"][-1])) for s in quad]
        for k in range(4):
            ok &= np.linalg.norm(pts[k][1] - pts[(k + 1) % 4][0]) < 1e-9
    check(ok, f"{n} kenar: {n} alt yama, her biri kapalı 4 kenarlı döngü")
    # kol normali: M'de kenar normali, C'de merkez normali, arada küre normaline yakın
    sp = d["spokes"][0]
    nn = max(math.degrees(math.acos(min(1, abs(float(sp.normal_at(x) @ (x / np.linalg.norm(x)))))))
             for x in sp.X)
    check(nn < 2.0, f"{n} kenar: kol boyunca normal küre normaline yakın ({nn:.2f}°)")

print("B) Kenar bölme")
side = [{"p": [(0, 0, 0), (1, 0, 0)]}, {"p": [(1, 0, 0), (3, 0, 0)]}]
a, b, m, T = qp.split_side(side)
check(np.allclose(m, (1.5, 0, 0)) and len(a) == 2 and len(b) == 1,
      f"yay ortası 1.5'te, ikinci segment bölündü ({m})")
check(np.allclose(a[-1]["p"][-1], m) and np.allclose(b[0]["p"][0], m) and len(a[-1]["p"]) == 2,
      "düz segment düz kalır, yarılar ortada buluşur")
side = [{"p": [(0, 0, 0), (1.1, 0, 0)]}, {"p": [(1.1, 0, 0), (2, 0, 0)]}]
a, b, m, T = qp.split_side(side)
check(np.allclose(m, (1.1, 0, 0)) and len(a) == 1 and len(b) == 1,
      "segment birleşimi ortaya yakınsa oradan bölünür (yeni düğüm yok)")

print("C) İçbükey (Y biçimli) döngü: kollar sınırı kesmez ya da açıkça reddedilir")
def L(a, b): return {"p": [tuple(map(float, a)), tuple(map(float, b))]}
# düzlemsel L biçimi (6 köşe) — merkez bulunursa bütün kollar içeride
P = [(0, 0, 0), (2, 0, 0), (2, 0.5, 0), (0.5, 0.5, 0), (0.5, 2, 0), (0, 2, 0)]
sd = [[L(P[k], P[(k + 1) % 6])] for k in range(6)]
flat = lambda i, s: np.array([0.0, 0.0, 1.0])
try:
    d = qp.decompose(sd, flat)
    poly = np.array(P)[:, :2]
    inside = all(qp._inside_all(poly, sp.X[1:-1, :2]) for sp in d["spokes"])
    check(inside, f"L biçimi: merkez bulundu ({d['quality']:.0f}°), kollar içeride")
    check(abs(d["center"][2]) < 1e-9, "düzlemsel döngüde merkez düzlemde")
except ValueError as e:
    check(True, f"L biçimi reddedildi: {e}")
# kendini kesen izdüşüm reddedilir
P = [(0, 0, 0), (1, 1, 0), (1, 0, 0), (0, 1, 0)]
sd = [[L(P[k], P[(k + 1) % 4])] for k in range(4)]
try:
    qp.decompose(sd, flat)
    check(False, "kelebek döngü reddedilmeli")
except ValueError:
    check(True, "kelebek (kendini kesen) döngü reddedildi")

print("SONUÇ:", "tamam" if not fails else f"{fails} hata")
sys.exit(1 if fails else 0)
