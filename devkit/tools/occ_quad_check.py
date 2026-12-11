"""v0.48.0: dörtgen yamalar (Alias gibi N kenarlı → N × 4 kenarlı) GERÇEK OCC ile ölçülür.
    python3 -m venv /tmp/occ && /tmp/occ/bin/pip install "cadquery-ocp-novtk>=7.9.3,<8" numpy
    /tmp/occ/bin/python devkit/tools/occ_quad_check.py <eklenti klasörü>

A) Küre üzerinde büyük çember yamaları (3, 5, 6, 7 kenar): Otomatik (dörtgen yamalar) ile
   Dolgu / N-kenarlı karşılaştırılır; küreden sapma ve normal hatası.
B) Kapalı gövde: 5 kenarlı kubbe + 5 duvar + taban. Kubbenin kenar ortalarından bölünmesi
   komşu duvarlarla T birleşimi yapar; dikiş bunu kesip kapatmalı (Kapalı katı). Teğet'te
   kubbe–duvar kenarının ortasında kırılma küçük olmalı.
C) Sivri köşeli üçgen (koni köşe yaması) bölünmez, tek dörtgen kalır."""
import math, os, sys, tempfile, time
import numpy as np
_src = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "/home/claude/blendcad")
_pkg = tempfile.mkdtemp()
os.makedirs(os.path.join(_pkg, "mc"))
open(os.path.join(_pkg, "mc", "__init__.py"), "w").close()
for _f in ("geometry.py", "errors.py", "quadpatch.py", "netmath.py"):
    os.symlink(os.path.join(_src, _f), os.path.join(_pkg, "mc", _f))
sys.path.insert(0, _pkg)
from mc import geometry as g

fails = []


def check(ok, msg):
    print(("  ok  " if ok else "  HATA ") + msg)
    if not ok:
        fails.append(msg)


def arc(a, b):
    a, b = np.array(a, float), np.array(b, float)
    R = np.linalg.norm(a)
    th = math.acos(np.clip(a @ b / (R * R), -1, 1))
    k = 4 / 3 * math.tan(th / 4) * R
    n = np.cross(a, b); n /= np.linalg.norm(n)
    ta = np.cross(n, a); ta /= np.linalg.norm(ta)
    tb = np.cross(n, b); tb /= np.linalg.norm(tb)
    return {"p": [tuple(a), tuple(a + k * ta), tuple(b - k * tb), tuple(b)]}


def line(a, b):
    return {"p": [tuple(map(float, a)), tuple(map(float, b))]}


def ngon(n, lat_deg):
    lat = math.radians(lat_deg)
    return [np.array((math.cos(lat) * math.cos(2 * math.pi * k / n),
                      math.cos(lat) * math.sin(2 * math.pi * k / n), math.sin(lat)))
            for k in range(n)]


def build(patches, blend="SHARP", preview=False):
    for p in patches:
        p["blend"] = blend
    b = g.Builder()
    order = g.blend_order(patches) if blend != "SHARP" else patches
    if blend != "SHARP":
        g.blend_prepare(b, order)
    built, info = {}, {}
    for p in order:
        kw = {"blend": blend} if blend != "SHARP" else {}
        f, lab = b.face(p["chain"], p["sides"], p["method"], preview, **kw)
        built[p["idx"]], info[p["idx"]] = f, lab
    return built, info


def sphere_err(face):
    from OCP.BRepMesh import BRepMesh_IncrementalMesh
    from OCP.TopLoc import TopLoc_Location
    BRepMesh_IncrementalMesh(face, 0.002, False, 0.2, True)
    de = dn = 0.0
    for f in g._sub_faces(face):
        tri = g._TRIANGULATION(f, TopLoc_Location())
        for i in range(1, tri.NbNodes() + 1):
            q = tri.Node(i)
            p = np.array([q.X(), q.Y(), q.Z()])
            de = max(de, abs(np.linalg.norm(p) - 1.0))
            nv = g._face_normal(f, p)
            if nv is not None:
                c = abs(float(nv @ p) / np.linalg.norm(nv) / np.linalg.norm(p))
                dn = max(dn, math.degrees(math.acos(min(1.0, c))))
    return de, dn


print("A) Küre yamaları (küreden sapma % / normal hatası °)")
for n, lat in ((3, 25), (5, 20), (6, 20), (7, 30)):
    V = ngon(n, lat)
    ch = [arc(V[k], V[(k + 1) % n]) for k in range(n)]
    row = {}
    for m in ("AUTO", "FILL", "NSIDED"):
        p = {"idx": 0, "name": "k", "chain": ch, "sides": [[s] for s in ch], "method": m}
        t0 = time.perf_counter()
        built, info = build([p])
        dt = time.perf_counter() - t0
        de, dn = sphere_err(built[0])
        row[m] = (de, dn)
        print(f"   {n} kenar {m:6s} {info[0][:34]:34s} %{de * 100:6.3f}  {dn:5.2f}°  {dt:.2f} sn")
    # tek yamalı gövde: bütün alt yamalar gövdede (v0.48.0: "Tek yüzey" kısa yolu yalnız
    # ilk alt yüzü alıyordu)
    p = {"idx": 0, "name": "k", "chain": ch, "sides": [[s] for s in ch], "method": "AUTO"}
    built, _i = build([p])
    shape, _s = g.assemble([built[0]], [], 1e-6, False)
    check(len(g._sub_faces(shape)) == n, f"{n} kenar: tek yamalı gövdede {n} alt yüz "
          f"({len(g._sub_faces(shape))})")
    check(info is not None and row["AUTO"][0] < 0.015 and row["AUTO"][1] < 2.5,
          f"{n} kenar: dörtgen yamalar küreye yakın (%{row['AUTO'][0] * 100:.2f}, "
          f"{row['AUTO'][1]:.2f}°)")
    check(row["AUTO"][0] < row["FILL"][0] and row["AUTO"][0] <= row["NSIDED"][0] + 1e-4,
          f"{n} kenar: Dolgu / N-kenarlı'dan doğru")

print("B) Kapalı gövde: kubbe (5) + duvarlar + taban")
n = 5
V = ngon(n, 20)
W = [v * np.array([1, 1, 0]) + np.array([0, 0, -0.6]) for v in V]
top = [arc(V[k], V[(k + 1) % n]) for k in range(n)]
P = [{"idx": 0, "name": "kubbe", "chain": top, "sides": [[s] for s in top], "method": "AUTO"}]
for k in range(n):
    ch = [top[k], line(V[(k + 1) % n], W[(k + 1) % n]), line(W[(k + 1) % n], W[k]), line(W[k], V[k])]
    P.append({"idx": len(P), "name": f"duvar{k}", "chain": ch, "sides": [[s] for s in ch],
              "method": "AUTO"})
bot = [line(W[k], W[(k + 1) % n]) for k in range(n)]
P.append({"idx": len(P), "name": "taban", "chain": bot, "sides": [[s] for s in bot], "method": "AUTO"})
for blend in ("SHARP", "TANGENT"):
    t0 = time.perf_counter()
    built, info = build(P, blend)
    shape, sinfo = g.assemble([built[i] for i in range(len(P))], [], 1e-6, True)
    dt = time.perf_counter() - t0
    mid = 0.0
    for k in range(n):
        Pk = g._np(top[k]["p"])
        for t in np.linspace(0.25, 0.75, 11):
            q = g._bez(Pk, t)
            na, nb = g._face_normal(built[0], q), g._face_normal(built[1 + k], q)
            if na is None or nb is None:
                continue
            mid = max(mid, math.degrees(math.acos(min(1, abs(na @ nb) / np.linalg.norm(na) /
                                                       np.linalg.norm(nb)))))
    print(f"   [{blend}] {dt:.2f} sn · {sinfo} · kubbe: {info[0]} · kenar ortasında kırılma {mid:.2f}°")
    check("Dörtgen yamalar" in info[0], f"{blend}: kubbe dörtgen yamalarla")
    check(sinfo.startswith("Kapalı katı"), f"{blend}: T birleşimleri dikildi, gövde kapalı ({sinfo})")
    if blend == "TANGENT":
        check(mid < 1.5, f"TANGENT: kubbe–duvar kenar ortasında teğet ({mid:.2f}°)")
    check(not any("katlanıyor" in x for x in info.values()), f"{blend}: katlanan yüzey yok")

print("C) Sivri köşeli üçgen (koni) bölünmez")
c = (1.0, 1.0, 0.0)
t0, t1 = (0.6, 0.0, 1.0), (0.0, 0.6, 1.0)
K = 0.5522847498 * 0.6
ch = [line(c, t0), {"p": [t0, (0.6, K, 1.0), (K, 0.6, 1.0), t1]}, line(t1, c)]
built, info = build([{"idx": 0, "name": "koni", "chain": ch, "sides": [[s] for s in ch],
                      "method": "AUTO"}])
check("Dörtgen yamalar" not in info[0] and "bölünemedi" not in info[0],
      f"koni köşe yaması tek dörtgen: {info[0]}")

print("SONUÇ:", "dörtgen yamalar doğru" if not fails else f"{len(fails)} hata")
sys.exit(1 if fails else 0)
