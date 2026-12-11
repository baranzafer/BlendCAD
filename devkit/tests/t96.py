# v0.55.0: oturum kaydından gelen yüzey hataları — OCC gerektirmez
# A) İnce kuyruklu 6 kenarlı döngü (Civic tampon köşesi): merkezli bölme merkez bulamaz,
#    tek kesit (köşe → karşı köşe) iki kapalı 4 kenarlı alt yama verir.
# B) 5 kenarlı döngü: köşe → karşı kenar; kesit ucu o kenarın üstünde.
# C) Kesit normali: birim, kesite dik, uçlarda köşe normali.
# D) Ana yüzey'e yalnız dış döngü: keskin fazla köşe varsa açıklayıcı ret, yumuşaksa 4 eğri.
import sys, types, importlib, math
import numpy as np
pkg = types.ModuleType("blendcad"); pkg.__path__ = ["/home/claude/blendcad"]; sys.modules["blendcad"] = pkg
qp = importlib.import_module("blendcad.quadpatch")
nm = importlib.import_module("blendcad.netmath")
fails = 0
def check(ok, msg):
    global fails
    print(("  ok  " if ok else "  HATA ") + msg)
    if not ok: fails += 1

# oturum_20261211_103539 / geometri 001, 008 (yamanın kenarları), 002 (Ana yüzey segmentleri)
L001 = [[[[0.43754,-2.50061,0.58884],[0.41978,-2.51096,0.57588],[0.40202,-2.5213,0.56292],[0.38426,-2.53165,0.54996]]],[[[0.38426,-2.53165,0.54996],[0.47436,-2.50765,0.56221],[0.57166,-2.47607,0.57886],[0.64205,-2.44425,0.59294]],[[0.64205,-2.44425,0.59294],[0.70926,-2.41387,0.60637],[0.77462,-2.3725,0.62071],[0.80738,-2.35314,0.62137]],[[0.80738,-2.35314,0.62137],[0.84014,-2.33378,0.62203],[0.84969,-2.32894,0.61678],[0.86668,-2.31385,0.60049]],[[0.86668,-2.31385,0.60049],[0.88192,-2.30032,0.58588],[0.88988,-2.28495,0.55013],[0.90197,-2.26362,0.50302]],[[0.90197,-2.26362,0.50302],[0.92093,-2.23014,0.4291],[0.94102,-2.20783,0.35336],[0.95801,-2.18648,0.27556]]],[[[0.95801,-2.18648,0.27556],[0.96687,-2.15451,0.27646],[0.97573,-2.12254,0.27736],[0.98459,-2.09056,0.27827]]],[[[0.98459,-2.09056,0.27827],[0.96893,-2.09597,0.34909],[0.98473,-2.1044,0.50809],[0.99943,-1.99722,0.66476]]],[[[0.99943,-1.99722,0.66476],[0.97803,-2.02674,0.69779],[0.95663,-2.05626,0.73082],[0.93523,-2.08579,0.76386]]],[[[0.93523,-2.08579,0.76386],[0.91553,-2.14382,0.73199],[0.89127,-2.20363,0.70138],[0.85153,-2.25452,0.67937]],[[0.85153,-2.25452,0.67937],[0.81448,-2.30195,0.65886],[0.76278,-2.33801,0.6473],[0.70892,-2.36954,0.63562]],[[0.70892,-2.36954,0.63562],[0.70762,-2.3703,0.63534],[0.54372,-2.46853,0.60784],[0.43754,-2.50061,0.58884]]]]
L008 = [[[[0.93523,-2.08579,0.76386],[0.95663,-2.05626,0.73082],[0.97803,-2.02674,0.69779],[0.99943,-1.99722,0.66476]]],[[[0.99943,-1.99722,0.66476],[0.99344,-2.01219,0.65948],[0.98725,-2.02704,0.65411],[0.98101,-2.04187,0.64872]],[[0.98101,-2.04187,0.64872],[0.97358,-2.05953,0.6423],[0.96637,-2.07734,0.63598],[0.95803,-2.09442,0.62915]],[[0.95803,-2.09442,0.62915],[0.95118,-2.10843,0.62354],[0.94407,-2.12225,0.61782],[0.93723,-2.13627,0.61222]],[[0.93723,-2.13627,0.61222],[0.93037,-2.15036,0.6066],[0.92305,-2.16417,0.60077],[0.91699,-2.17876,0.59551]],[[0.91699,-2.17876,0.59551],[0.90946,-2.19688,0.58897],[0.90149,-2.21483,0.58222],[0.89638,-2.23413,0.57682]],[[0.89638,-2.23413,0.57682],[0.89156,-2.25232,0.57173],[0.88909,-2.27133,0.56779],[0.88783,-2.2905,0.56448]]],[[[0.88783,-2.2905,0.56448],[0.8813,-2.29909,0.58095],[0.8743,-2.30708,0.59319],[0.86668,-2.31385,0.60049]],[[0.86668,-2.31385,0.60049],[0.84969,-2.32894,0.61678],[0.84014,-2.33378,0.62203],[0.80738,-2.35314,0.62137]],[[0.80738,-2.35314,0.62137],[0.77462,-2.3725,0.62071],[0.70926,-2.41387,0.60637],[0.64205,-2.44425,0.59294]],[[0.64205,-2.44425,0.59294],[0.57166,-2.47607,0.57886],[0.47436,-2.50765,0.56221],[0.38426,-2.53165,0.54996]]],[[[0.38426,-2.53165,0.54996],[0.40202,-2.5213,0.56292],[0.41978,-2.51096,0.57588],[0.43754,-2.50061,0.58884]]],[[[0.43754,-2.50061,0.58884],[0.54372,-2.46853,0.60784],[0.70762,-2.3703,0.63534],[0.70892,-2.36954,0.63562]],[[0.70892,-2.36954,0.63562],[0.76278,-2.33801,0.6473],[0.81448,-2.30195,0.65886],[0.85153,-2.25452,0.67937]],[[0.85153,-2.25452,0.67937],[0.89127,-2.20363,0.70138],[0.91553,-2.14382,0.73199],[0.93523,-2.08579,0.76386]]]]
N002 = [[[0.85153,-2.25452,0.67937],[0.81448,-2.30195,0.65886],[0.76278,-2.33801,0.6473],[0.70892,-2.36954,0.63562]],[[0.70892,-2.36954,0.63562],[0.70762,-2.3703,0.63534],[0.54372,-2.46853,0.60784],[0.43754,-2.50061,0.58884]],[[0.93523,-2.08579,0.76386],[0.91553,-2.14382,0.73199],[0.89127,-2.20363,0.70138],[0.85153,-2.25452,0.67937]],[[0.86668,-2.31385,0.60049],[0.84969,-2.32894,0.61678],[0.84014,-2.33378,0.62203],[0.80738,-2.35314,0.62137]],[[0.80738,-2.35314,0.62137],[0.77462,-2.3725,0.62071],[0.70926,-2.41387,0.60637],[0.64205,-2.44425,0.59294]],[[0.64205,-2.44425,0.59294],[0.57166,-2.47607,0.57886],[0.47436,-2.50765,0.56221],[0.38426,-2.53165,0.54996]],[[0.90197,-2.26362,0.50302],[0.88988,-2.28495,0.55013],[0.88192,-2.30032,0.58588],[0.86668,-2.31385,0.60049]],[[0.95801,-2.18648,0.27556],[0.94102,-2.20783,0.35336],[0.92093,-2.23014,0.4291],[0.90197,-2.26362,0.50302]],[[0.38426,-2.53165,0.54996],[0.40202,-2.5213,0.56292],[0.41978,-2.51096,0.57588],[0.43754,-2.50061,0.58884]],[[0.98459,-2.09056,0.27827],[0.97573,-2.12254,0.27736],[0.96687,-2.15451,0.27646],[0.95801,-2.18648,0.27556]],[[0.99943,-1.99722,0.66476],[0.98473,-2.1044,0.50809],[0.96893,-2.09597,0.34909],[0.98459,-2.09056,0.27827]],[[0.93523,-2.08579,0.76386],[0.95663,-2.05626,0.73082],[0.97803,-2.02674,0.69779],[0.99943,-1.99722,0.66476]]]


def as_sides(L):
    return [[{"p": [tuple(q) for q in sg]} for sg in side] for side in L]


def flat_normal(sd):
    P = np.array([qp._cubic4(sg["p"])[0] for side in sd for sg in side])
    o = P.mean(axis=0)
    a = sum(np.cross(P[k] - o, P[(k + 1) % len(P)] - o) for k in range(len(P)))
    a = a / np.linalg.norm(a)
    return lambda i, s: a


def closed(quad, tol=1e-9):
    for k in range(4):
        e = np.array(quad[k][-1]["p"][-1]); s = np.array(quad[(k + 1) % 4][0]["p"][0])
        if np.linalg.norm(e - s) > tol:
            return False
    return True


print("A) 6 kenarlı, ince kuyruklu döngü")
sd = as_sides(L001)
f = flat_normal(sd)
try:
    qp.decompose(sd, f)
    check(False, "merkezli bölme bu döngüde başarısız olmalı (kayıttaki hata)")
except ValueError as e:
    check("merkez" in str(e), f"merkezli bölme reddediyor: {e}")
cuts = qp.decompose_cut(sd, f)
d = cuts[0]
check(d["cut"] == (2, 5), f"kesit köşe 2 → köşe 5 (kuyruğu gövdeden ayırır): {d['cut']}")
check(len(d["quads"]) == 2 and all(len(q) == 4 for q in d["quads"]), "iki alt yama, her biri 4 kenar")
check(all(closed(q) for q in d["quads"]), "alt yamalar kapalı döngü")
check(d["quality"] >= qp.CUT_MIN_SPLIT, f"kesitin sınırla açısı ≥ {qp.CUT_MIN_SPLIT}° ({d['quality']:.0f}°)")
P = np.array(d["spoke_segs"][0]["p"])
c2, c5 = np.array(sd[2][0]["p"][0]), np.array(sd[5][0]["p"][0])
check(np.linalg.norm(P[0] - c2) < 1e-9 and np.linalg.norm(P[-1] - c5) < 1e-9, "kesit uçları köşelerde")
o, z, e1, e2, poly, NB, B = qp._frame(sd, f)
Q = qp._bez_many(P, 24)
Q2 = np.stack([(Q - o) @ e1, (Q - o) @ e2], axis=1)
check(qp._inside_all(poly, Q2[1:-1]), "kesit bölgenin içinde")

print("B) 5 kenarlı döngü (kesit köşeden karşı kenara)")
sd5 = as_sides(L008)
f5 = flat_normal(sd5)
cuts5 = qp.decompose_cut(sd5, f5)
d5 = cuts5[0]
i, j = d5["cut"]
check(j == (i + 2) % 5, f"karşı kenar: köşe {i} → kenar {j}")
check(all(closed(q) for q in d5["quads"]) and all(len(q) == 4 for q in d5["quads"]),
      "iki kapalı 4 kenarlı alt yama")
h1, h2 = d5["halves"][j]
check(len(h1) > 0 and len(h2) > 0, "karşı kenar ikiye bölündü")
end = np.array(d5["spoke_segs"][0]["p"][-1])
check(np.linalg.norm(end - np.array(h1[-1]["p"][-1])) < 1e-9, "kesit ucu bölme noktasında")
check(len(cuts5) > 1 and all(cuts5[k]["quality"] >= cuts5[k + 1]["quality"] - qp.CUT_OFFMID
                             for k in range(len(cuts5) - 1)),
      f"adaylar iyiden kötüye ({len(cuts5)} aday; kurulumda katlanan atlanır)")

print("C) Kesit normali")
sp = d["spokes"][0]
T = [qp._unit(qp._bez_d(sp.P, t)) for t in np.linspace(0, 1, len(sp.X))]
check(np.allclose(np.linalg.norm(sp.N, axis=1), 1.0), "birim normaller")
check(max(abs(float(n @ t)) for n, t in zip(sp.N, T)) < 1e-9, "kesite dik")
nA = f(2, 0.0)
check(abs(float(sp.N[0] @ nA)) > 0.999, "başta köşe normali")

print("D) Ana yüzey: yalnız dış döngü")
got = nm.loop_four(N002, 1e-3)
check(got is not None and got[0] is None and got[1] == 5,
      f"keskin fazla köşeli döngü reddedilir (5 köşe): {got and got[1]}")
try:
    nm.network_grid(N002, 1e-3)
    check(False, "network_grid açıklayıcı hata vermeli")
except nm.NetError as e:
    check("yalnız dış sınır" in str(e), "hata mesajı ne yapılacağını söyler")
# köşesiz (yuvarlak) döngü: 8 yay, tek kapalı eğri — yay boyunca eşit aralıklı 4 kenara bölünür
def arc8(k):
    a0, a1 = 2 * math.pi * k / 8, 2 * math.pi * (k + 1) / 8
    h = 4 / 3 * math.tan((a1 - a0) / 4)
    p0 = np.array([math.cos(a0), math.sin(a0), 0.0]); p1 = np.array([math.cos(a1), math.sin(a1), 0.0])
    t0 = np.array([-math.sin(a0), math.cos(a0), 0.0]); t1 = np.array([-math.sin(a1), math.cos(a1), 0.0])
    return [tuple(p0), tuple(p0 + h * t0), tuple(p1 - h * t1), tuple(p1)]
circ = [arc8(k) for k in range(8)]
got = nm.loop_four(circ, 1e-6)
check(got is not None and got[0] is not None and got[1] == 0, "köşesiz döngü: 4 eğri")
if got and got[0]:
    Ls = sorted(c.length for c in got[0])
    check(Ls[0] > 0.9 * Ls[-1], f"4 kenar eşit boyda ({Ls[0]:.3f}..{Ls[-1]:.3f})")
try:
    S, u, v, holes, info = nm.network_grid(circ, 1e-6)
    check("dış sınır" in info.get("note", "") and info["nu"] == 2 and info["nv"] == 2,
          f"Gordon 2 × 2 kuruldu, not: {info.get('note')}")
    r = np.linalg.norm(S[..., :2], axis=-1)
    check(float(r.max()) <= 1.0 + 1e-3, f"yüzey döngünün içinde (en büyük yarıçap {r.max():.4f})")
except nm.NetError as e:
    check(False, f"yuvarlak döngü kurulmalı: {e}")

print("SONUÇ:", "tamam" if not fails else f"{fails} hata")
sys.exit(1 if fails else 0)
