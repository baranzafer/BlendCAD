"""v0.53.0: Ana Yüzey ve Oyuk — OCC tarafı (bpy'siz).

network_faces(segs, opts, preview, tol) → (yüzler, açıklama, dudaklar)
  * Ağ eğrilerinden Gordon ızgarası (netmath) → tek B-spline yüzey (izoparametrik uydurma).
  * Kimseye dokunmayan kapalı döngüler oyuk ağzıdır: yüzeye izdüşürülür (en yakın nokta ya
    da eksen doğrultusu), yüzey UV uzayında kırpılır (iç tel; yüzeyin yapısı değişmez).
  * Derinlik > 0 ise ağızdan içeri duvar (eğim açılı, regle yüzeyler) ve isteğe bağlı taban.
  * Dudak yarıçapı > 0 ise ağız kenarları gövde birleştikten sonra yuvarlanır
    (apply_lips; aynalı kopyalar dahil).
Önbellek: aynı girdi aynı yüzleri döndürür (ortak kenarlar tura göre yeniden dikilir)."""
import math

import numpy as np

from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepBuilderAPI import (BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace,
                                BRepBuilderAPI_MakeVertex, BRepBuilderAPI_MakeWire)
from OCP.BRepLib import BRepLib
from OCP.GeomAPI import (GeomAPI_IntCS, GeomAPI_Interpolate,
                         GeomAPI_ProjectPointOnSurf)
from OCP.Geom2dAPI import Geom2dAPI_Interpolate
from OCP.Geom import Geom_BSplineSurface, Geom_Line
from OCP.GeomFill import GeomFill
from OCP.GeomLProp import GeomLProp_SLProps
from OCP.TColgp import TColgp_Array2OfPnt, TColgp_HArray1OfPnt, TColgp_HArray1OfPnt2d
from OCP.TColStd import TColStd_Array1OfInteger, TColStd_Array1OfReal, TColStd_HArray1OfReal
from OCP.TopAbs import TopAbs_EDGE
from OCP.TopExp import TopExp
from OCP.TopTools import TopTools_IndexedMapOfShape
from OCP.TopoDS import TopoDS
from OCP.gp import gp_Dir, gp_Lin, gp_Pnt, gp_Pnt2d

from .errors import CadError
from . import netmath as nm

_cache = {}
AXES = {"X": (1.0, 0.0, 0.0), "Y": (0.0, 1.0, 0.0), "Z": (0.0, 0.0, 1.0)}
DEFAULTS = {"dir": "NORMAL", "flip": False, "depth": 0.0, "draft": 3.0, "floor": False,
            "lip": 0.0}


def _s(cls, name):
    return getattr(cls, name + "_s", None) or getattr(cls, name)


def _pnt(v):
    return gp_Pnt(float(v[0]), float(v[1]), float(v[2]))


def _key(segs, opts, preview, tol):
    pts = tuple(tuple(round(float(c), 7) for q in s["p"] for c in q) for s in segs)
    return (pts, tuple(sorted(opts.items())), bool(preview), round(float(tol), 9))


def fit_surface(S, tol3d, u=None, v=None):
    """Izgarayı (nv, nu, 3) kübik (C2) B-spline yüzeye uydurur: düzgün düğümler, en küçük
    kareler + hafif düzgünleştirme (OCC'nin noktalardan geçen yüksek dereceli uydurması
    kontrol noktalarını savuruyordu). (yüzey, en büyük sapma)."""
    nv, nu = S.shape[:2]
    u = np.linspace(0.0, 1.0, nu) if u is None else u
    v = np.linspace(0.0, 1.0, nv) if v is None else v
    P, ku, kv, err = nm.fit_grid(S, u, v, tol3d)
    cu, cv = P.shape[:2]
    poles = TColgp_Array2OfPnt(1, cu, 1, cv)
    for i in range(cu):
        for j in range(cv):
            poles.SetValue(i + 1, j + 1, _pnt(P[i, j]))

    def kn(k):
        uk = np.unique(k)
        a = TColStd_Array1OfReal(1, len(uk))
        m = TColStd_Array1OfInteger(1, len(uk))
        for n, x in enumerate(uk):
            a.SetValue(n + 1, float(x))
            m.SetValue(n + 1, int(np.sum(np.isclose(k, x))))
        return a, m
    uk, um = kn(ku)
    vk, vm = kn(kv)
    try:
        surf = Geom_BSplineSurface(poles, uk, vk, um, vm, 3, 3)
    except Exception as e:
        raise CadError(f"Ana yüzey kurulamadı: {e}")
    return surf, err


def _normal(surf, u, v):
    pr = GeomLProp_SLProps(surf, float(u), float(v), 1, 1e-9)
    if not pr.IsNormalDefined():
        return np.zeros(3)
    n = pr.Normal()
    return np.array([n.X(), n.Y(), n.Z()])


def _project(surf, p, axis, guess=None):
    """Noktanın yüzeydeki (u, v)'si: eksen doğrultusunda (en yakın kesişim) ya da en yakın
    nokta. Bulunamazsa None."""
    if axis is not None:
        try:
            ic = GeomAPI_IntCS(Geom_Line(gp_Lin(_pnt(p), gp_Dir(*axis))), surf)
            if ic.IsDone() and ic.NbPoints() > 0:
                best = None
                for k in range(1, ic.NbPoints() + 1):
                    u, v, w = ic.Parameters(k)
                    if best is None or abs(w) < best[2]:
                        best = (u, v, abs(w))
                return best[0], best[1]
        except Exception:
            pass
    pj = GeomAPI_ProjectPointOnSurf(_pnt(p), surf)
    if pj.NbPoints() == 0:
        return None
    u, v = pj.LowerDistanceParameters()
    return u, v


def _area2(uv):
    x, y = uv[:, 0], uv[:, 1]
    return 0.5 * float(np.sum(x * np.roll(y, -1) - np.roll(x, -1) * y))


def _interp3(pts, params):
    arr = TColgp_HArray1OfPnt(1, len(pts))
    for k, p in enumerate(pts):
        arr.SetValue(k + 1, _pnt(p))
    pr = TColStd_HArray1OfReal(1, len(params))
    for k, t in enumerate(params):
        pr.SetValue(k + 1, float(t))
    it = GeomAPI_Interpolate(arr, pr, False, 1e-9)
    it.Perform()
    if not it.IsDone():
        raise CadError("Oyuk kenar eğrisi kurulamadı")
    return it.Curve()


def _interp2(uv, params):
    arr = TColgp_HArray1OfPnt2d(1, len(uv))
    for k, q in enumerate(uv):
        arr.SetValue(k + 1, gp_Pnt2d(float(q[0]), float(q[1])))
    pr = TColStd_HArray1OfReal(1, len(params))
    for k, t in enumerate(params):
        pr.SetValue(k + 1, float(t))
    it = Geom2dAPI_Interpolate(arr, pr, False, 1e-12)
    it.Perform()
    if not it.IsDone():
        raise CadError("Oyuk ağzı yüzeye izdüşürülemedi")
    return it.Curve()


def _hole(surf, face, loop, axis, K):
    """Ağız döngüsünü yüzeye izdüşürüp yüzü kırpar. (yeni yüz, üst noktalar [segment
    başına (K+1, 3)], ortalama normal)."""
    ts = np.linspace(0.0, 1.0, K + 1)
    uv_segs = []
    guess = None
    for P in loop:
        pts = nm.bez(P, ts)
        row = []
        for p in pts:
            r = _project(surf, p, axis, guess)
            if r is None:
                raise CadError("Oyuk ağzı yüzeye izdüşürülemedi (eğri yüzeyin dışında mı?)")
            row.append(r)
            guess = r
        uv_segs.append(np.array(row))
    for k in range(len(uv_segs)):                 # ortak köşe: aynı (u, v)
        uv_segs[k][-1] = uv_segs[(k + 1) % len(uv_segs)][0]
    allu = np.vstack([q[:-1] for q in uv_segs])
    if allu.min() < 1e-4 or allu.max() > 1 - 1e-4:
        raise CadError("Oyuk ağzı ana yüzeyin sınırına taşıyor (ağzı yüzeyin içine çiz)")
    ccw = _area2(allu) > 0
    verts = [BRepBuilderAPI_MakeVertex(surf.Value(*q[0])).Vertex() for q in uv_segs]
    mw = BRepBuilderAPI_MakeWire()
    tops = []
    for k, q in enumerate(uv_segs):
        c2 = _interp2(q, ts)
        me = BRepBuilderAPI_MakeEdge(c2, surf, verts[k], verts[(k + 1) % len(verts)])
        if not me.IsDone():
            raise CadError("Oyuk kenarı kurulamadı")
        e = me.Edge()
        _s(BRepLib, "BuildCurves3d")(e)
        mw.Add(e)
        tops.append(np.array([[surf.Value(*r).X(), surf.Value(*r).Y(), surf.Value(*r).Z()]
                              for r in q]))
    if not mw.IsDone():
        raise CadError("Oyuk ağzı kapalı bir tel oluşturmuyor")
    w = mw.Wire()
    if ccw:                                    # delik dış sınırın tersi yönde dönmeli
        w = _s(TopoDS, "Wire")(w.Reversed())
    mf = BRepBuilderAPI_MakeFace(face, w)
    if not mf.IsDone():
        raise CadError("Oyuk ağzı yüzeyden kesilemedi")
    nrm = np.mean([_normal(surf, *r) for q in uv_segs for r in q[::max(1, K // 4)]], axis=0)
    return mf.Face(), tops, nrm


def _walls(tops, d, depth, draft, floor, K):
    """Duvar (her ağız segmenti için regle yüzey) ve taban yüzleri."""
    ring = np.vstack([t[:-1] for t in tops])
    bot, _pl = nm.pocket_bottom(ring, d, depth, draft)
    n = len(tops)
    bots = [np.vstack([bot[k * K:(k + 1) * K], bot[((k + 1) % n) * K][None]])
            for k in range(n)]
    ts = np.linspace(0.0, 1.0, K + 1)
    faces, bedges = [], []
    for t3, b3 in zip(tops, bots):
        ct, cb = _interp3(t3, ts), _interp3(b3, ts)
        rs = _s(GeomFill, "Surface")(ct, cb)
        mf = BRepBuilderAPI_MakeFace(rs, 1e-7)
        if not mf.IsDone():
            raise CadError("Oyuk duvarı kurulamadı")
        faces.append(mf.Face())
        bedges.append(cb)
    if floor:
        mw = BRepBuilderAPI_MakeWire()
        vs = [BRepBuilderAPI_MakeVertex(_pnt(b[0])).Vertex() for b in bots]
        for k, cb in enumerate(bedges):
            me = BRepBuilderAPI_MakeEdge(cb, vs[k], vs[(k + 1) % n])
            if me.IsDone():
                mw.Add(me.Edge())
        if mw.IsDone():
            mf = BRepBuilderAPI_MakeFace(mw.Wire(), True)
            if mf.IsDone():
                faces.append(mf.Face())
    return faces


def network_faces(segs, opts, preview, tol):
    """Ana yüzey (+ oyuklar). (yüzler, açıklama, dudaklar [(çember noktaları, yarıçap)])."""
    o = dict(DEFAULTS)
    o.update(opts or {})
    key = _key(segs, o, preview, tol)
    hit = _cache.get(key)
    if hit is not None:
        return hit
    cs = [nm.cubic(s["p"]) for s in segs]
    try:
        S, gu, gv, holes, info = nm.network_grid(cs, max(float(tol), 1e-7),
                                                 per=6 if preview else 12)
    except nm.NetError as e:
        raise CadError(str(e))
    size = float(np.linalg.norm(np.ptp(S.reshape(-1, 3), axis=0)))
    tol3d = max(size * (3e-4 if preview else 5e-5), 1e-7)
    surf, ferr = fit_surface(S, tol3d, gu, gv)
    info["fit"] = ferr
    face = BRepBuilderAPI_MakeFace(surf, 1e-7).Face()
    faces_extra, lips = [], []
    K = 10 if preview else 24
    axis = AXES.get(o["dir"])
    for loop in holes:
        face, tops, nrm = _hole(surf, face, loop, axis, K)
        nn = float(np.linalg.norm(nrm))
        nrm = nrm / nn if nn > 1e-12 else np.array([0.0, 0.0, 1.0])
        if axis is not None:
            d = np.array(axis) * (-1.0 if float(np.dot(axis, nrm)) > 0 else 1.0)
        else:
            d = -nrm
        if o["flip"]:
            d = -d
        if o["depth"] > 1e-9:
            faces_extra += _walls(tops, d, float(o["depth"]), float(o["draft"]),
                                  bool(o["floor"]), K)
            if o["lip"] > 1e-9:
                lips.append((np.vstack([t[:-1] for t in tops]), float(o["lip"])))
    label = (f"Ana yüzey · {info['nv']} × {info['nu']} eğri ağı"
             + (f" · {len(holes)} oyuk" if holes else "")
             + (f" · ağ açıklığı {info['mismatch'] * 1000:.2g} mm"
                if info["mismatch"] > 5e-5 else "")
             + (f" · uydurma sapması {ferr * 1000:.2g} mm" if ferr > tol3d else "")
             + (f" · {info['note']}" if info.get("note") else ""))
    res = ([face] + faces_extra, label, lips)
    if len(_cache) > 32:
        _cache.clear()
    _cache[key] = res
    return res


def _mirror_pts(P, mirrors):
    out = [P]
    for origin, normal in mirrors:
        o = np.asarray(origin, float)
        n = np.asarray(normal, float)
        n = n / np.linalg.norm(n)
        out += [Q - 2.0 * np.outer((Q - o) @ n, n) for Q in out]
    return out


def _poly_dist(pts, ring):
    """Noktaların kapalı çokgene (ring) uzaklığı."""
    A = ring
    B = np.roll(ring, -1, axis=0)
    AB = B - A
    L2 = np.maximum((AB * AB).sum(1), 1e-30)
    out = []
    for p in pts:
        t = np.clip(((p - A) * AB).sum(1) / L2, 0.0, 1.0)
        out.append(float(np.min(np.linalg.norm(A + AB * t[:, None] - p, axis=1))))
    return np.array(out)


def apply_lips(shape, lips, mirrors, tol, fillet_edges):
    """Oyuk dudaklarını yuvarlar. (gövde, başarılı mı)."""
    if not lips:
        return shape, True
    ok = True
    for ring, r in lips:
        rings = _mirror_pts(ring, mirrors)
        lim = max(20.0 * tol, 1e-3 * float(np.linalg.norm(np.ptp(ring, axis=0))), r * 0.05)
        edges = []
        emap = TopTools_IndexedMapOfShape()
        _s(TopExp, "MapShapes")(shape, TopAbs_EDGE, emap)
        for k in range(1, emap.Extent() + 1):
            e = _s(TopoDS, "Edge")(emap.FindKey(k))
            try:
                c = BRepAdaptor_Curve(e)
                a, b = c.FirstParameter(), c.LastParameter()
                pts = np.array([[c.Value(t).X(), c.Value(t).Y(), c.Value(t).Z()]
                                for t in np.linspace(a, b, 5)])
            except Exception:
                continue
            if any(_poly_dist(pts, R).max() <= lim for R in rings):
                edges.append(e)
        if not edges:
            ok = False
            continue
        out = fillet_edges(shape, edges, r)
        if out is None:
            ok = False
            continue
        shape = out
    return shape, ok
