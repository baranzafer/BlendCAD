"""OpenCASCADE ile geometri işlemleri. Bu modül sadece çekirdek yüklüyken içe aktarılır.

Boolean, mesh→katı, yön/onarım ve fillet koruma katmanlarının bir kısmı FORGE
eklentisinden uyarlanmıştır: Copyright (C) 2026 Paul Ogunsola / RenderCraftStudio,
GPL-3.0-or-later (kernel/brep.py: _safe_bool, heal_if_invalid, orient_outward,
mesh_to_solid, fillet_edges_by_index). Bu dosya da GPL-3.0-or-later lisanslıdır.

Temel ilke: tel kafesteki her segmentten TEK bir OCC kenarı, her köşeden TEK bir OCC
köşesi üretilir; o kenarı paylaşan bütün yüzeyler aynı nesneyi kullanır (gerçek ortak
topoloji). Düz segmentler gerçek doğru, düzlemsel döngüler gerçek düzlem olur. Böylece
fillet motoru analitik ve toleranssız geometriyle çalışır.

Segment formatı: {"p": [Vector...], "tag": (...), "ref": (...)}; 'p' 2 nokta (doğru)
veya 4 nokta (kübik bezier).
"""

import bisect
import importlib
import math

import numpy as np

from OCP.BRep import BRep_Builder, BRep_Tool
from OCP.BRepBuilderAPI import (BRepBuilderAPI_Copy, BRepBuilderAPI_MakeEdge,
                                BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeSolid,
                                BRepBuilderAPI_MakeVertex, BRepBuilderAPI_MakeWire,
                                BRepBuilderAPI_Sewing, BRepBuilderAPI_Transform)
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeFilling
from OCP.Geom import Geom_BezierCurve, Geom_BSplineCurve
from OCP.GeomAbs import GeomAbs_C0
from OCP.TopAbs import (TopAbs_EDGE, TopAbs_FACE, TopAbs_REVERSED, TopAbs_SHELL,
                        TopAbs_SOLID, TopAbs_VERTEX)
from OCP.TopExp import TopExp, TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS, TopoDS_Compound
from OCP.gp import gp_Ax2, gp_Dir, gp_Pln, gp_Pnt, gp_Trsf

from .errors import CadError
from . import quadpatch


# ================================================================ uyumluluk

def _static(cls, name):
    """OCP statik metotları bazı sürümlerde '_s' son ekiyle, bazılarında eksiz."""
    fn = getattr(cls, name + "_s", None) or getattr(cls, name, None)
    if fn is None:
        raise CadError(f"OCP uyumsuzluğu: {cls.__name__}.{name} bulunamadı")
    return fn


def _optional(modname, clsname):
    try:
        return getattr(importlib.import_module(modname), clsname)
    except Exception:
        return None


_FACE_CAST = _static(TopoDS, "Face")
_SHELL_CAST = _static(TopoDS, "Shell")
_EDGE_CAST = _static(TopoDS, "Edge")
_TRIANGULATION = _static(BRep_Tool, "Triangulation")

_PntArray = _optional("OCP.TColgp", "TColgp_Array1OfPnt")
_RealArray = _optional("OCP.TColStd", "TColStd_Array1OfReal")
_IntArray = _optional("OCP.TColStd", "TColStd_Array1OfInteger")
_GeomFill_BSplineCurves = _optional("OCP.GeomFill", "GeomFill_BSplineCurves")
# v0.25.1: Coons yüzeyi için OCC'nin "StretchStyle"ı (doğrusal harmanlama = klasik Coons).
# "CoonsStyle" adına rağmen kübik harmanlama kullanıyor: yüzey kenarlardan sıfır eğimle ayrılıp
# S biçimli oluyordu (iki kemer + iki düz kenar: düz çizgili yüzeyden 0.12 sapma → 0.0004)
_GeomFill_CoonsStyle = _optional("OCP.GeomFill", "GeomFill_StretchStyle")
_ToolTri = _optional("OCP.BRepLib", "BRepLib_ToolTriangulatedShape")
_BRepLib = _optional("OCP.BRepLib", "BRepLib")
_ShapeFix_Face = _optional("OCP.ShapeFix", "ShapeFix_Face")
_BRepCheck_Analyzer = _optional("OCP.BRepCheck", "BRepCheck_Analyzer")
_BRepAdaptor_Curve = _optional("OCP.BRepAdaptor", "BRepAdaptor_Curve")
_MakeFillet = _optional("OCP.BRepFilletAPI", "BRepFilletAPI_MakeFillet")
_MakeChamfer = _optional("OCP.BRepFilletAPI", "BRepFilletAPI_MakeChamfer")
_IndexedMap = _optional("OCP.TopTools", "TopTools_IndexedMapOfShape")
_DataMapAnc = _optional("OCP.TopTools", "TopTools_IndexedDataMapOfShapeListOfShape")
_ListIter = _optional("OCP.TopTools", "TopTools_ListIteratorOfListOfShape")
_GeomAbs_G1 = _optional("OCP.GeomAbs", "GeomAbs_G1")
_STEPWriter = _optional("OCP.STEPControl", "STEPControl_Writer")
_STEP_AsIs = _optional("OCP.STEPControl", "STEPControl_AsIs")
_RetDone = _optional("OCP.IFSelect", "IFSelect_RetDone")
_BOOL_ALGOS = {
    "CUT": _optional("OCP.BRepAlgoAPI", "BRepAlgoAPI_Cut"),
    "UNION": _optional("OCP.BRepAlgoAPI", "BRepAlgoAPI_Fuse"),
    "INTERSECT": _optional("OCP.BRepAlgoAPI", "BRepAlgoAPI_Common"),
}
_Unify = _optional("OCP.ShapeUpgrade", "ShapeUpgrade_UnifySameDomain")
_DistSS = _optional("OCP.BRepExtrema", "BRepExtrema_DistShapeShape")
_MakePolygon = _optional("OCP.BRepBuilderAPI", "BRepBuilderAPI_MakePolygon")
_GTrsf = _optional("OCP.gp", "gp_GTrsf")
_GTransform = _optional("OCP.BRepBuilderAPI", "BRepBuilderAPI_GTransform")
_GProps = _optional("OCP.GProp", "GProp_GProps")
_ShapeList = _optional("OCP.TopTools", "TopTools_ListOfShape")
_TopoIter = _optional("OCP.TopoDS", "TopoDS_Iterator")
_Pnt2Array = _optional("OCP.TColgp", "TColgp_Array2OfPnt")
_BezierSurface = _optional("OCP.Geom", "Geom_BezierSurface")
_SurfAdaptor = _optional("OCP.BRepAdaptor", "BRepAdaptor_Surface")
_SLProps = _optional("OCP.GeomLProp", "GeomLProp_SLProps")
_ChFi3d_FilletShape = _optional("OCP.ChFi3d", "ChFi3d_FilletShape")
_TopAbs_COMPOUND = _optional("OCP.TopAbs", "TopAbs_COMPOUND")
_BRepGProp = _optional("OCP.BRepGProp", "BRepGProp")
_Pnt2dArray = _optional("OCP.TColgp", "TColgp_Array1OfPnt2d")
_gp_Pnt2d = _optional("OCP.gp", "gp_Pnt2d")
_SA_Surface = _optional("OCP.ShapeAnalysis", "ShapeAnalysis_Surface")
_PointsToBSpline = _optional("OCP.GeomAPI", "GeomAPI_PointsToBSpline")
_GeomFill = _optional("OCP.GeomFill", "GeomFill")
_GeomAbs_C2 = _optional("OCP.GeomAbs", "GeomAbs_C2")
_PointsToBSplineSurface = _optional("OCP.GeomAPI", "GeomAPI_PointsToBSplineSurface")
_ProjectPointOnSurf = _optional("OCP.GeomAPI", "GeomAPI_ProjectPointOnSurf")
_Approx_IsoParametric = _optional("OCP.Approx", "Approx_IsoParametric")

if _PntArray is None:
    raise CadError("OCP: TColgp_Array1OfPnt bulunamadı (OCP 7.9 gerekli)")


def _pnt(v):
    return gp_Pnt(float(v[0]), float(v[1]), float(v[2]))


def _pnt_array(points):
    arr = _PntArray(1, len(points))
    for i, p in enumerate(points):
        arr.SetValue(i + 1, _pnt(p))
    return arr


def _cubic(pts):
    """2 noktalı doğruyu kübik bezier kontrol noktalarına yükselt."""
    if len(pts) == 4:
        return pts
    a, b = pts
    return [a, a + (b - a) / 3.0, a + (b - a) * (2.0 / 3.0), b]


def _np(pts):
    return np.array([tuple(p) for p in pts], dtype=np.float64)


def _pkey(p):
    return (round(p[0], 7), round(p[1], 7), round(p[2], 7))


def _ekey(pts):
    """Yönden bağımsız segment anahtarı."""
    a = tuple(_pkey(p) for p in pts)
    b = tuple(reversed(a))
    return min(a, b)


def is_straight(pts):
    """Bezier tutamaçları uç noktaları birleştiren doğru üzerindeyse True."""
    if len(pts) == 2:
        return True
    P = _np(pts)
    d = P[3] - P[0]
    L = float(np.linalg.norm(d))
    if L < 1e-12:
        return False
    d /= L
    tol = 1e-7 + 1e-6 * L
    for k in (1, 2):
        v = P[k] - P[0]
        if np.linalg.norm(v - np.dot(v, d) * d) > tol:
            return False
        t = np.dot(v, d)
        if t < -tol or t > L + tol:   # tutamaç doğru üzerinde ama dışarı taşıyor
            return False
    return True


def plane_of(chain):
    """Döngünün bütün kontrol noktaları bir düzlemdeyse (merkez, normal), değilse None."""
    P = np.vstack([_np(s["p"]) for s in chain])
    c = P.mean(axis=0)
    size = float(np.linalg.norm(P.max(axis=0) - P.min(axis=0)))
    if size < 1e-12:
        return None
    _, sv, vt = np.linalg.svd(P - c)
    n = vt[2]
    dev = float(np.abs((P - c) @ n).max())
    if dev > 1e-7 + 1e-6 * size:
        return None
    return c, n


# ================================================================ yüzey üreticileri

FILL_FINAL = dict(degree=3, nbpts=15, nbiter=2, maxdeg=8, maxseg=9)
FILL_PREVIEW = dict(degree=3, nbpts=8, nbiter=1, maxdeg=6, maxseg=4)

# Yüzey birleşimi: komşu yüzlerle ortak kenarda süreklilik (Keskin = G0, yalnızca konum)
# (OCC 7.9 dolgu aracı kenar kısıtında G2'yi kabul etmiyor: yalnızca G1)
BLEND_LABELS = {"TANGENT": "teğet (G1)", "TANGENT_FREE": "teğet (G1, serbest)"}

# v0.24.0: Teğet (G1) 4 kenarlı yamada Hermite-Coons SINIR YÜZEYİ olarak kurulur (mühendislik
# programlarındaki gibi gergin; teğetlik yapı gereği, teğet ağırlığı ayarlanır). Kurulamazsa
# ya da yama 4 kenarlı değilse dolgu; 4 kenarlıda dolgu Coons yüzeyinden başlar.
# Serbest: eski davranış (boş plakadan dolgu), dışa "balon" gibi taşabilir.
BLEND_SEEDED = {"TANGENT"}
# örnekleme (tam, önizleme). 25'te ağırlık 2'de uydurma kenar yakınındaki türevi kaçırıyordu
# (kenar ortasında 6°); 33'te ≤ 0.5° (41: ≤ 0.2° ama süre 2 katı)
HERMITE_GRID = {False: 33, True: 17}
# v0.55.0: dörtgen alt yamada kesin kenar türevli B-spline; hücre ortası sapma sınırı (boy oranı)
HERMITE_EXACT_DEV = 5e-3
# v0.48.0: Otomatik'te 4 kenarlı olmayan eğri döngüler dörtgen alt yamalara bölünür (Alias gibi)
QUAD_AUTO = True
# alt yamanın ızgarası (tam, önizleme); örnekler kenarlara doğru sıklaşır (_hermite grid=)
QUAD_GRID = {False: 33, True: 17}
# kenara sıklaştırma payı (0: eşit aralık, 1: kosinüs; 1 kenarda üst üste örnek verip katlıyor)
QUAD_CLUSTER = 0.3
# serbest (komşusuz) dış kenarlarda alt yamalar sınır eğrilerinden türetilen teğet düzlemine
# bağlanır (False: doğrusal Coons çapraz türevi, kenar ortasında kol yönüyle çelişebilir)
QUAD_FREE_PLANES = True
# 3 kenarlı döngüde en kısa kenar ikinci kısanın bu oranından kısaysa (şerit) bölünmez
QUAD_SLIVER = 0.25
# 3 kenarlı döngüde bir iç açı bundan küçükse (sivri köşe: koni / köşe yaması) bölünmez
QUAD_TRI_APEX = 65.0
# merkezde iki kol arasındaki en küçük açı bundan darsa bölme kötü sayılır (içbükey / dallı
# döngü: L, Y biçimleri); Otomatik eski yönteme döner ve ipucu yazar
QUAD_MIN_ANGLE = 25.0


def _blend_order(blend):
    return {"TANGENT": _GeomAbs_G1, "TANGENT_FREE": _GeomAbs_G1}.get(blend)


def _is_anchor(p):
    """Kaynaşmada sabit kalan yama: keskin, düzlemsel ya da açıkça Düzlem / Coons."""
    if p.get("blend", "SHARP") not in BLEND_LABELS or p["method"] in ("PLANE", "COONS"):
        return True
    return p["method"] == "AUTO" and plane_of(p["chain"]) is not None


def blend_prepare(builder, patches):
    """v0.23.1: iki kaynaşan (sabit olmayan) yamanın ortak kenarları. Bu kenarlarda yamalar
    birbirine sırayla değil, ortak bir TEĞET ŞERİDİNE (iki yamanın keskin hâllerinin
    ortalama teğet düzlemi) G1 bağlanır: sonuç kurma sırasından bağımsız olur. Eskiden
    ilk kurulan (kısıtsız) dolgu komşusuna kötü bir destek olabiliyor, teğetlik
    sağlanamıyordu (yuvarlatılmış dikdörtgen → daire modelinde 35°)."""
    owners = {}
    for p in patches:
        if p.get("holes") or p.get("blend", "SHARP") not in BLEND_LABELS or _is_anchor(p):
            continue
        for k in {_ekey(s["p"]) for s in p["chain"]}:
            owners.setdefault(k, []).append(p)
    builder.ribbon_pairs = {k: [(q["chain"], q["sides"], q["method"]) for q in v]
                            for k, v in owners.items() if len(v) == 2}


def blend_order(patches):
    """Kurma sırası: önce sabit yamalar, sonra kaynaşacaklar (onlar komşularına uyar).
    Aynı gruptaki sıra korunur."""
    return sorted(patches, key=lambda p: 0 if _is_anchor(p) else 1)


def coons_available():
    return None not in (_GeomFill_BSplineCurves, _GeomFill_CoonsStyle, _RealArray, _IntArray)


def _bspline_from_side(side, pieces=None):
    """Bir kenar grubundaki ardışık segmentleri tek kübik BSpline'a çevirir. pieces
    (`_side_params` çıktısı) verilirse düğümler oradaki parametrelerdir: geometri aynı,
    yalnızca eğri boyunca parametre dağılımı (karşı kenarla eşleşme) değişir."""
    if pieces is None:
        pieces = [(_np(_cubic(seg["p"])), float(i), float(i + 1), i)
                  for i, seg in enumerate(side)]
    poles = []
    for i, pc in enumerate(pieces):
        c = [tuple(q) for q in pc[0]]
        poles += c if i == 0 else c[1:]
    nseg = len(pieces)
    knots = _RealArray(1, nseg + 1)
    mults = _IntArray(1, nseg + 1)
    for i in range(nseg + 1):
        knots.SetValue(i + 1, float(pieces[i][1] if i < nseg else pieces[-1][2]))
        mults.SetValue(i + 1, 4 if i in (0, nseg) else 3)
    return Geom_BSplineCurve(_pnt_array(poles), knots, mults, 3)


# ---------------------------------------------------------------- kenar parametreleri
# v0.25.8: karşılıklı kenarların eşleşmesi. Önce her segment parametrede eşit pay alıyordu
# (3 segmentli kenarın 1. segmenti, karşıdaki 2 segmentli kenarın ilk %33'üyle eşleşirdi) ve
# segment içinde bezier parametresi kullanılıyordu. Kullanıcı: damla profilli tüp, iki uçtaki
# profilin parçaları farklı → yüzey çapraz kırışıyor / katlanıyor; Inventor'da sorun yok.
# Artık eşleşme yay uzunluğuna göre (Inventor sınır yüzeyi gibi); iki kenarın segment sayısı
# aynı ve köşeleri yaklaşık aynı yerdeyse köşe köşeye eşlenir.

PARAM_SPEED_RATIO = 1.25      # segment içi hız (en büyük / en küçük) bundan fazlaysa bölünür
PARAM_JOINT_TOL = 0.15        # köşeler bu kadar (yay uzunluğu oranı) yakınsa köşe köşeye
PARAM_KNOT_SNAP = 0.02        # karşı kenarın parça sınırına bu kadar yakın sınır oraya çekilir


def _snap_opposite(pa, pb):
    """v0.43.0: karşılıklı iki kenarın parça sınırlarını (düğümler) hizalar. Birbirine çok
    yakın ama eşit olmayan sınırlar (ör. 0.25 / 0.2519) OCC'nin Coons yüzeyinde çok dar bir
    düğüm aralığı açıyor, yüzey orada kısa bir kıvrımla kendi üzerine katlanıyordu (kullanıcı:
    tampon köşesi, 4 kenarlı yüzeyde "katlanıyor" uyarısı). pb'nin sınırı pa'nınkine çekilir;
    pb ters yönde ilerler (s ↔ 1 − s). Geometri değişmez, yalnızca parametre dağılımı."""
    if len(pa) < 2 or len(pb) < 2:
        return pb
    ya = np.array([pc[1] for pc in pa[1:]])
    xb = [1.0 - pc[1] for pc in pb[1:]]           # pb'nin iç sınırları, pa'nın yönünde
    new = [pc[1] for pc in pb]                    # pb'nin parça başları (kendi yönünde)
    for k, x in enumerate(xb):
        y = float(ya[np.argmin(np.abs(ya - x))])
        if not 0.0 < abs(y - x) <= PARAM_KNOT_SNAP:
            continue
        t = 1.0 - y
        lo = new[k] if k >= 0 else 0.0            # önceki parçanın başı
        hi = pb[k + 1][2]                         # bu sınırdan sonraki parçanın sonu
        if lo + 1e-6 < t < hi - 1e-6:
            new[k + 1] = t
    out = []
    for i, pc in enumerate(pb):
        s0 = new[i]
        s1 = new[i + 1] if i + 1 < len(pb) else pc[2]
        out.append((pc[0], s0, s1, pc[3]))
    return out


def _bez_split(P, t):
    """Kübik bezieri t'de ikiye böler (de Casteljau; geometri aynen)."""
    a, b, c, d = P
    ab, bc, cd = a + (b - a) * t, b + (c - b) * t, c + (d - c) * t
    abc, bcd = ab + (bc - ab) * t, bc + (cd - bc) * t
    m = abc + (bcd - abc) * t
    return np.array([a, ab, abc, m]), np.array([m, bcd, cd, d])


def _bez_arc(P, m=48):
    """(parametreler, birikimli uzunluk, hız oranı en büyük / en küçük)."""
    ts = np.linspace(0.0, 1.0, m + 1)
    Q = np.array([_bez(P, float(t)) for t in ts])
    cum = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(Q, axis=0), axis=1))])
    sp = np.array([np.linalg.norm(_bez_d(P, float(t))) for t in ts])
    hi = float(sp.max())
    ratio = hi / float(sp.min()) if float(sp.min()) > 1e-12 * max(hi, 1e-300) else np.inf
    return ts, cum, ratio


def _arc_pieces(P):
    """Segmenti, parametresi yay uzunluğuna yakın parçalara böler: [(P, uzunluk)]. Hızı
    zaten düzgün olan segment (doğru, daire yayı) bölünmez."""
    ts, cum, ratio = _bez_arc(P)
    L = float(cum[-1])
    if L < 1e-12 or ratio <= PARAM_SPEED_RATIO:
        return [(P, L)]
    K = 4 if ratio <= 3.0 else 8
    cuts = [float(np.interp(L * k / K, cum, ts)) for k in range(1, K)]
    out, rest, t_prev = [], P, 0.0
    for t in cuts:
        a, rest = _bez_split(rest, (t - t_prev) / max(1.0 - t_prev, 1e-12))
        out.append((a, L / K))
        t_prev = t
    out.append((rest, L / K))
    return out


def _loop_sides(sides):
    """Kenarları döngü yönünde sıralar (side[i] sonu = side[i+1] başı); kopya döner."""
    sd = [[{"p": [tuple(map(float, q)) for q in sg["p"]]} for sg in side] for side in sides]

    def ends(side):
        return np.array(side[0]["p"][0]), np.array(side[-1]["p"][-1])

    def rev(side):
        return [{"p": list(reversed(sg["p"]))} for sg in reversed(side)]
    a0, b0 = ends(sd[0])
    a1, b1 = ends(sd[1])
    if min(np.linalg.norm(a0 - a1), np.linalg.norm(a0 - b1)) < \
            min(np.linalg.norm(b0 - a1), np.linalg.norm(b0 - b1)):
        sd[0] = rev(sd[0])
    for i in range(1, len(sd)):
        prev_end = ends(sd[i - 1])[1]
        a, b = ends(sd[i])
        if np.linalg.norm(b - prev_end) < np.linalg.norm(a - prev_end):
            sd[i] = rev(sd[i])
    return sd


COONS_KINK = 20.0         # v0.55.0: 4'ten çok kenarlı döngü Coons'ta birleşen köşede en çok kırılma


def _sides_to_four(sides):
    """v0.55.0: 4'ten çok kenarlı döngüde en keskin 4 köşe kalır, aradaki kenarlar birleşir:
    (4 kenar | None, birleşen köşelerdeki en büyük kırılma °). Birleşen bir köşe COONS_KINK'ten
    keskinse kenarlar None (o köşeden geçen yüzeyde kırışık kalırdı)."""
    sd = _loop_sides(sides)
    n = len(sd)

    def tan(sg, end):
        P = _np(_cubic(_np(sg["p"])))
        d = _bez_d(P, 1.0 if end else 0.0)
        if np.linalg.norm(d) < 1e-12:
            d = P[3] - P[0]
        return d / max(float(np.linalg.norm(d)), 1e-300)
    kink = []
    for k in range(n):
        c = float(np.dot(tan(sd[k - 1][-1], 1), tan(sd[k][0], 0)))
        kink.append(math.degrees(math.acos(min(1.0, max(-1.0, c)))))
    order = sorted(range(n), key=lambda k: -kink[k])
    worst = kink[order[4]] if n > 4 else 0.0
    if worst > COONS_KINK:
        return None, worst
    cs = sorted(order[:4])
    out = []
    for m in range(4):
        a, b = cs[m], cs[(m + 1) % 4]
        idx = list(range(a, b)) if b > a else list(range(a, n)) + list(range(0, b))
        out.append([sg for k in idx for sg in sd[k]])
    return out, worst


def _side_params(sd):
    """Döngü yönünde sıralı 4 kenar için parça listeleri: her kenar
    [(P 4×3, t0, t1, asıl segment indeksi)], t kenar boyunca 0..1. Karşılıklı kenarlar
    (0-2, 1-3) aynı parametrede karşılıklı noktalara denk gelecek biçimde:
    yay uzunluğuna göre; segment sayıları eşit ve köşeleri yakınsa köşe köşeye."""
    raw = []                      # kenar başına: (parçalar [(P, L, seg)], köşe konumları 0..1)
    for side in sd:
        pcs, joints, tot = [], [0.0], 0.0
        for k, sg in enumerate(side):
            for P, L in _arc_pieces(_np(_cubic(_np(sg["p"])))):
                pcs.append((P, L, k))
                tot += L
            joints.append(tot)
        if tot < 1e-12:           # noktaya inmiş kenar (3 kenarlı yamanın tepesi)
            raw.append(None)
            continue
        raw.append((pcs, np.array(joints) / tot, tot))
    maps = [None] * len(sd)       # kenarın kendi yay oranı → ortak parametre (xs, ys)
    for a, b in ((0, 2), (1, 3)):
        if len(sd) != 4 or raw[a] is None or raw[b] is None:
            continue
        ja, jb = raw[a][1], raw[b][1]
        if len(ja) == len(jb) and len(ja) > 2:
            jb_r = 1.0 - jb[::-1]                  # karşı kenar ters yönde ilerler
            if float(np.max(np.abs(ja - jb_r))) <= PARAM_JOINT_TOL:
                mid = 0.5 * (ja + jb_r)
                maps[a] = (ja, mid)
                maps[b] = (jb, (1.0 - mid)[::-1])
    out = []
    for i, side in enumerate(sd):
        if raw[i] is None:
            n = len(side)
            out.append([(_np(_cubic(_np(sg["p"]))), k / n, (k + 1) / n, k)
                        for k, sg in enumerate(side)])
            continue
        pcs, _j, tot = raw[i]
        res, acc = [], 0.0
        for P, L, k in pcs:
            s0, s1 = acc / tot, (acc + L) / tot
            acc += L
            if maps[i] is not None:
                s0, s1 = (float(np.interp(x, maps[i][0], maps[i][1])) for x in (s0, s1))
            if s1 - s0 < 1e-9:    # sıfır boylu parça: düğüm çakışmasın
                continue
            res.append((P, s0, s1, k))
        if not res:
            res = [(pcs[0][0], 0.0, 1.0, pcs[0][2])]
        res[0] = (res[0][0], 0.0, res[0][2], res[0][3])
        res[-1] = (res[-1][0], res[-1][1], 1.0, res[-1][3])
        out.append(res)
    if len(sd) == 4:
        for a, b in ((0, 2), (1, 3)):
            if raw[a] is not None and raw[b] is not None:
                out[b] = _snap_opposite(out[a], out[b])
    return out


def _coons_curves(sides):
    """Coons için 4 sınır eğrisi (karşılıklı kenarlar yay uzunluğuna göre eşleşir)."""
    sd = _loop_sides(sides)
    return [_bspline_from_side(side, pcs) for side, pcs in zip(sd, _side_params(sd))]


def _fix_face(face):
    if _ShapeFix_Face is None:
        return face
    try:
        fx = _ShapeFix_Face(face)
        fx.Perform()
        return fx.Face()
    except Exception:
        return face


def _shape_fixed(res):
    """v0.46.3: geçersiz çıkan dolgu yüzünü (teğet kısıtlı 6 kenarlı tampon yaması:
    BRepCheck_UnorientableShape) ShapeFix_Shape ile onarmayı dener. (yüz, etiket) | None.
    Önce bu yüz atılıp keskin birleşime düşülüyordu: yamalar arasında gölge kırığı."""
    fx_cls = _optional("OCP.ShapeFix", "ShapeFix_Shape")
    if fx_cls is None:
        return None
    try:
        fx = fx_cls(res[0])
        fx.Perform()
        exp = TopExp_Explorer(fx.Shape(), TopAbs_FACE)
        if not exp.More():
            return None
        face = _FACE_CAST(exp.Current())
        exp.Next()
        if exp.More() or not face_usable(face):
            return None
        return face, res[1]
    except Exception:
        return None


_BRepToolsUV = _optional("OCP.BRepTools", "BRepTools")


def face_folded(face, n=13):
    """v0.25.7: yüz kendi üzerine katlanıyor mu? Parametre ızgarasında komşu normaller ters
    dönüyorsa (kenar eşleşmesi çaprazsa ya da iki uçtaki eğri parçaları birbirine karşılık
    gelmiyorsa) True. Kullanıcıya uyarı içindir; yüz yine kurulur."""
    if _BRepToolsUV is None or _SLProps is None:
        return False
    try:
        surf = _static(BRep_Tool, "Surface")(face)
        u0, u1, v0, v1 = _static(_BRepToolsUV, "UVBounds")(face)
        N = np.full((n, n, 3), np.nan)
        def iso_len(fixed_u, val):
            P = []
            for t in np.linspace(0.0, 1.0, 7):
                q = surf.Value(val, v0 + (v1 - v0) * t) if fixed_u else \
                    surf.Value(u0 + (u1 - u0) * t, val)
                P.append((q.X(), q.Y(), q.Z()))
            P = np.array(P)
            return float(np.sum(np.linalg.norm(np.diff(P, axis=0), axis=1)))
        size = max(iso_len(True, 0.5 * (u0 + u1)), iso_len(False, 0.5 * (v0 + v1)), 1e-12)
        e = 0.05                          # yalnızca noktaya inen kenardan (koni tepesi) içeride
        a_u0 = e if iso_len(True, u0) < 1e-6 * size else 0.0
        a_u1 = e if iso_len(True, u1) < 1e-6 * size else 0.0
        a_v0 = e if iso_len(False, v0) < 1e-6 * size else 0.0
        a_v1 = e if iso_len(False, v1) < 1e-6 * size else 0.0
        us = np.linspace(u0 + a_u0 * (u1 - u0), u1 - a_u1 * (u1 - u0), n)
        vs = np.linspace(v0 + a_v0 * (v1 - v0), v1 - a_v1 * (v1 - v0), n)
        for i, u in enumerate(us):
            for j, v in enumerate(vs):
                pr = _SLProps(surf, float(u), float(v), 1, 1e-9)
                if pr.IsNormalDefined():
                    q = pr.Normal()
                    N[i, j] = (q.X(), q.Y(), q.Z())
        for A, B in ((N[1:], N[:-1]), (N[:, 1:], N[:, :-1])):
            d = np.einsum("ijk,ijk->ij", A, B)
            if np.any(np.nan_to_num(d, nan=1.0) < -0.2):
                return True
    except Exception:
        return False
    return False


def _sub_faces(shape):
    out = []
    exp = TopExp_Explorer(shape, TopAbs_FACE)
    while exp.More():
        out.append(_FACE_CAST(exp.Current()))
        exp.Next()
    return out


_NEAR_CACHE = {}


def _near_entry(f):
    """Alt yüzün (yüzey, izdüşürücü, uv sınırları) önbelleği."""
    hk = hash(f)
    ent = _NEAR_CACHE.get(hk)
    if ent is None or not ent[0].IsSame(f):
        surf = _static(BRep_Tool, "Surface")(f)
        bounds = _static(_BRepToolsUV, "UVBounds")(f) if _BRepToolsUV is not None else None
        box = None
        try:
            from OCP.Bnd import Bnd_Box
            from OCP.BRepBndLib import BRepBndLib
            bb = Bnd_Box()
            _static(BRepBndLib, "Add")(f, bb)
            x0, y0, z0, x1, y1, z1 = bb.Get()
            box = (np.array([x0, y0, z0]), np.array([x1, y1, z1]))
        except Exception:
            box = None
        ent = (f, surf, _SA_Surface(surf), bounds, box)
        if len(_NEAR_CACHE) > 512:
            _NEAR_CACHE.clear()
        _NEAR_CACHE[hk] = ent
    return ent


def _face_near(shape, p):
    """Yüz ya da birleşik yamada p'ye en yakın alt yüz | None (v0.48.0)."""
    if shape.ShapeType() == TopAbs_FACE:
        return _FACE_CAST(shape)
    best, bd = None, np.inf
    p = np.asarray(p, dtype=np.float64)
    ents = []
    for f in _sub_faces(shape):
        try:
            ent = _near_entry(f)
        except Exception:
            continue
        box = ent[4]
        # kutuya uzaklık: yalnız en yakın kutulardaki alt yüzlere izdüşür (pahalı)
        gap = 0.0 if box is None else float(np.linalg.norm(
            np.maximum(np.maximum(box[0] - p, p - box[1]), 0.0)))
        ents.append((gap, ent))
    if not ents:
        return None
    g0 = min(e[0] for e in ents)
    span = max((float(np.linalg.norm(e[1][4][1] - e[1][4][0])) for e in ents
                if e[1][4] is not None), default=1.0)
    for gap, ent in ents:
        if gap > g0 + 1e-3 * span:
            continue
        f = ent[0]
        try:
            _f, surf, sa, bounds, _box = ent
            uv = sa.ValueOfUV(_pnt(p), 1e-7)
            q = surf.Value(uv.X(), uv.Y())
            d = float(np.linalg.norm(np.array([q.X(), q.Y(), q.Z()]) - np.asarray(p)))
            # kırpılmış alt yüzün dışındaki uzantı: yüzün sınır kutusuyla ayıkla
            if bounds is not None:
                u0, u1, v0, v1 = bounds
                du = max(u0 - uv.X(), uv.X() - u1, 0.0) / max(u1 - u0, 1e-12)
                dv = max(v0 - uv.Y(), uv.Y() - v1, 0.0) / max(v1 - v0, 1e-12)
                d += (du + dv) * 1e3
        except Exception:
            continue
        if d < bd:
            best, bd = f, d
    return best


def shape_folded(shape):
    """face_folded, birleşik yamada her alt yüz için."""
    if shape.ShapeType() == TopAbs_FACE:
        return face_folded(shape)
    return any(face_folded(f) for f in _sub_faces(shape))


def face_usable(face):
    """Yüz geçerli mi ve üçgenlenebiliyor mu? (görünmeyen yüz kalmasın)"""
    try:
        if _BRepCheck_Analyzer is not None and not _BRepCheck_Analyzer(face).IsValid():
            return False
        BRepMesh_IncrementalMesh(face, 0.05, True, 0.5, False)
        tri = _TRIANGULATION(face, TopLoc_Location())
        return tri is not None and tri.NbTriangles() > 0
    except Exception:
        return False


def _preview_keyed(method, sides):
    """Önizlemede farklı (kaba) kurulan yamalar: önbellek anahtarında önizleme bayrağı.
    v0.48.0: Otomatik'te 4 kenarlı olmayan yama dörtgen alt yamalara bölünür (seyrek ızgara)."""
    return method in ("FILL", "NSIDED", "QUAD") or (method == "AUTO" and len(sides) != 4)


class Builder:
    """Bir yeniden hesaplama turundaki köşe/kenar/yüz kayıtları.
    Önceki turun kayıtları (prev) değişmeyen parçalar için yeniden kullanılır; böylece
    önbellekteki yüzler de yeni kenarlarla aynı topolojiyi paylaşmaya devam eder."""

    def __init__(self, prev=None):
        self.prev = prev
        self.verts, self.edges, self.faces = {}, {}, {}
        self.face_keys = []
        self.ribbons = {}        # teğet şeritleri (kaynaşan iki yamanın ortak kenarı)
        self.ribbon_pairs = {}   # kenar anahtarı -> [(zincir, kenarlar, yöntem)] (blend_prepare)
        self.edge_owner = {}     # kenar anahtarı -> (bu turda o kenarı ilk kullanan yüz, anahtarı)

    def _get(self, table, key):
        v = getattr(self, table).get(key)
        if v is None and self.prev is not None:
            v = getattr(self.prev, table).get(key)
        return v

    def vertex(self, p):
        k = _pkey(p)
        v = self._get("verts", k)
        if v is None:
            v = BRepBuilderAPI_MakeVertex(_pnt(p)).Vertex()
        self.verts[k] = v
        return v

    def edge(self, pts):
        k = _ekey(pts)
        e = self._get("edges", k)
        if e is None:
            v0, v1 = self.vertex(pts[0]), self.vertex(pts[-1])
            if is_straight(pts):
                me = BRepBuilderAPI_MakeEdge(v0, v1)
            else:
                me = BRepBuilderAPI_MakeEdge(Geom_BezierCurve(_pnt_array(pts)), v0, v1)
            if not me.IsDone():
                raise CadError("Kenar oluşturulamadı")
            e = me.Edge()
        else:
            self.vertex(pts[0])
            self.vertex(pts[-1])
        self.edges[k] = e
        return e

    def _wire(self, chain):
        mw = BRepBuilderAPI_MakeWire()
        for s in chain:
            mw.Add(self.edge(s["p"]))
        if not mw.IsDone():
            raise CadError("Kenarlar kapalı bir tel oluşturmuyor")
        return mw.Wire()

    def _own(self, ekeys, res, key):
        for k in ekeys:
            self.edge_owner.setdefault(k, (res[0], key))

    def face(self, chain, sides, method, preview, blend="SHARP", holes=None, weight=1.0):
        ekeys = [_ekey(s["p"]) for s in chain]
        key = (tuple(ekeys), method, preview if _preview_keyed(method, sides) else False)
        weight = float(weight) if blend in BLEND_SEEDED and \
            method in ("AUTO", "FILL", "NSIDED", "QUAD") and weight else 1.0
        if holes:
            return self._holed(chain, holes, ekeys, key)
        nbrs = []                    # [(segment, (komşu yüz, anahtarı))] — kaynaşma kısıtları
        if blend in BLEND_LABELS and method in ("AUTO", "FILL", "NSIDED", "QUAD") and \
                _blend_order(blend) is not None:
            seen = set()
            for s, k in zip(chain, ekeys):
                if k in seen:
                    continue
                seen.add(k)
                rib = self._ribbon(k, s["p"], preview) if k in self.ribbon_pairs else None
                if rib is not None:
                    nbrs.append((s, rib))
                    continue
                own = self.edge_owner.get(k)
                if own is not None:
                    nbrs.append((s, own))
            if nbrs or weight != 1.0:
                key = key + (blend, preview, tuple(hash(o[1]) for _, o in nbrs),
                             round(weight, 4))
        self.face_keys.append(key)
        hit = self._get("faces", key)
        if hit is not None:
            # Kenarları da bu tura kaydet (paylaşım bozulmasın)
            for s in chain:
                self.edge(s["p"])
            self.faces[key] = hit
            self._own(ekeys, hit, key)
            return hit
        res = self._make(chain, sides, method, preview, nbrs, blend, weight)
        if not preview and shape_folded(res[0]):
            res = (res[0], res[1] + " · UYARI: yüzey kendi üzerine katlanıyor (karşılıklı kenar "
                                    "parçaları birbirine uymuyor olabilir)")
        self.faces[key] = res
        self._own(ekeys, res, key)
        return res

    def _make(self, chain, sides, method, preview, nbrs=(), blend="SHARP", weight=1.0):
        """Yüzü kurar (önbellek / kayıt yok)."""
        wire = self._wire(chain)
        res = None
        tried = []
        blend_note = ""
        quad_note = ""
        if method in ("AUTO", "PLANE"):
            res = self._planar(chain, wire)
            if res is not None and not face_usable(res[0]):
                tried.append("Düzlem")
                res = None
            if res is None and method == "PLANE":
                # v0.55.0: ne kadar düzlemsel olmadığı ve ne yapılacağı (oturum kaydı)
                Q = np.vstack([_np(s["p"]) for s in chain])
                Q = Q - Q.mean(axis=0)
                dev = float(np.max(np.abs(Q @ np.linalg.svd(Q, full_matrices=False)[2][-1])))
                raise CadError(f"Döngü düzlemsel değil (en uygun düzlemden {dev * 1000:.3g} mm "
                               f"sapıyor); Otomatik, Dörtgen yamalar ya da Dolgu kullan")
        if res is None and (method == "QUAD" or (method == "AUTO" and len(sides) != 4
                                                 and QUAD_AUTO)):
            # v0.48.0: Alias gibi: N kenarlı döngü N tane 4 kenarlı alt yamaya bölünür
            # (kenar ortaları + merkez), alt yamalar kollar boyunca G1
            try:
                res = self._quads(chain, sides, preview, nbrs, blend, weight, method)
            except CadError as e:
                if method == "QUAD":
                    raise
                if "tek dörtgen" not in str(e):
                    msg = str(e)
                    quad_note = " · " + msg[:1].lower() + msg[1:] + "; araya eğri çizip döngüyü böl"
                res = None
        if res is None and method == "NSIDED":
            # v0.47.0: N-kenarlı yama: serbest kenarlar sınır eğrilerinin teğet düzlemine G1.
            # Otomatik'te kullanılmaz: düzensiz tellerde (tampon köşesi) yüzeyi kıvrımlı
            # yapıyordu (ortanca eğrilik 1,7 → 4,5); temiz tellerde (küre) 15-40 kat doğru.
            try:
                res = self._nsided(chain, sides, preview, nbrs, blend)
                if not face_usable(res[0]):
                    res = _shape_fixed(res)
            except CadError:
                res = None
            if res is None:
                raise CadError("N-kenarlı yama kurulamadı; Otomatik veya Dolgu dene")
        if res is None and blend in BLEND_SEEDED and len(sides) in (3, 4) and \
                (nbrs or weight != 1.0):
            # Hermite-Coons sınır yüzeyi: komşulara teğet, teğet ağırlığıyla
            try:
                res = self._hermite(chain, sides, wire, preview, weight)
                if res is not None and not face_usable(res[0]):
                    res = None
            except CadError:
                res = None
        if res is None and nbrs:
            # Komşu yüzlere teğet / eğrilik sürekliliğiyle dolgu (ortak kenarda kaynaşır)
            try:
                res = self._filling(chain, preview, nbrs, blend, sides=sides)
                if not face_usable(res[0]):
                    res = _shape_fixed(res)
            except CadError:
                res = None
            if res is None:
                blend_note = f" ({BLEND_LABELS[blend]} kurulamadı, keskin birleşim)"
        coons_note = ""
        if res is None and method == "COONS" and len(sides) == 3:
            # v0.55.0: Otomatik'in kurduğu 3 kenarlı Coons (tepesi noktaya inen), açıkça
            # seçilince de ("Coons için tam 4 kenar gerekli" diyordu)
            try:
                r3 = self._hermite(chain, sides, wire, preview, 1.0, tangent=False)
            except CadError:
                r3 = None
            if r3 is None or not face_usable(r3[0]):
                raise CadError("3 kenarlı Coons kurulamadı; Otomatik veya Dolgu dene")
            res = (r3[0], "Coons (3 kenar)")
        if res is None and method == "COONS" and len(sides) > 4:
            four, worst = _sides_to_four(sides)
            if four is None:
                raise CadError(f"Coons 4 kenar ister; bu döngüde {len(sides)} kenar var ve "
                               f"birleşecek köşe {worst:.0f}° keskin. Dörtgen yamalar ya da "
                               f"Otomatik kullan, ya da araya eğri çizip döngüyü böl")
            coons_note = f" · {len(sides)} kenardan en keskin 4 köşe (birleşen köşede " \
                         f"{worst:.0f}°)"
            sides = four
        if res is None and (method == "COONS" or (method == "AUTO" and len(sides) == 4
                                                 and coons_available())):
            try:
                res = self._coons(sides, wire)
                if coons_note:
                    res = (res[0], res[1] + coons_note)
                if not face_usable(res[0]):
                    tried.append("Coons")
                    res = None
                    if method == "COONS":
                        raise CadError("Coons yüzeyi geçersiz çıktı; Otomatik veya Dolgu dene")
            except CadError:
                if method == "COONS":
                    raise
        if res is None and method == "AUTO" and len(sides) == 3 and coons_available():
            # v0.24.1: eğri 3 kenarlı yama: tepesi noktaya inmiş Coons (ör. kare→daire köşe
            # yaması tam koni olur; Dolgu %3-5 dışa taşıyordu)
            try:
                r3 = self._hermite(chain, sides, wire, preview, 1.0, tangent=False)
                if r3 is not None and face_usable(r3[0]):
                    res = (r3[0], "Coons (3 kenar)")
            except CadError:
                pass
        if res is None:
            res = self._filling(chain, preview)
            if not face_usable(res[0]):
                raise CadError("Yüzey geçersiz çıktı (" + ", ".join(tried + ["Dolgu"]) +
                               " denendi). Döngüdeki eğrileri kontrol et")
            if tried:
                res = (res[0], res[1] + f" ({'/'.join(tried)} geçersizdi)")
        if blend_note:
            res = (res[0], res[1] + blend_note)
        if quad_note:
            res = (res[0], res[1] + quad_note)
        return res

    def _sharp(self, chain, sides, method, preview):
        """Yamanın keskin (kaynaşmasız) hâli; kayıt yapmaz (teğet şeridi için)."""
        key = (tuple(_ekey(s["p"]) for s in chain), method,
               preview if _preview_keyed(method, sides) else False)
        hit = self._get("faces", key)
        if hit is None:
            hit = self._make(chain, sides, method, preview)
        self.faces[key] = hit
        return hit[0]

    def _ribbon(self, k, pts, preview):
        """Ortak kenar boyunca teğet şeridi: (yüz, anahtar) | None. İki yamanın keskin
        hâllerinin kenardaki normalleri ortalanır; şerit kenar eğrisinden bu ortak teğet
        düzleminde, kenara dik yönde uzanan dar bir yüzeydir."""
        pair = self.ribbon_pairs.get(k)
        if not pair or None in (_SA_Surface, _SLProps, _PointsToBSpline, _GeomFill,
                                _RealArray):
            return None
        rkey = ("ribbon", k, preview,
                tuple((tuple(_ekey(x["p"]) for x in ch), m) for ch, _sd, m in pair))
        hit = self._get("ribbons", rkey)
        if hit is None:
            try:
                # şeridin dayandığı keskin yüzler önizlemede de tam kalitede (teğet düzlemi
                # kaba dolgudan alınırsa önizlemede 9°'ye varan kırılma kalıyordu)
                faces = [self._sharp(ch, sd, m, False) for ch, sd, m in pair]
                hit = _make_ribbon(faces, pts)
            except Exception:
                hit = None
            if hit is None:
                return None
        self.ribbons[rkey] = hit
        return hit, rkey

    def _holed(self, chain, holes, ekeys, key):
        """Delikli düzlemsel yüz: dış tel + delik telleri (kenarlar ortak topolojiden)."""
        hkeys = tuple(tuple(_ekey(s["p"]) for s in h) for h in holes)
        key = key + ("holes", hkeys)
        self.face_keys.append(key)
        hit = self._get("faces", key)
        if hit is not None:
            for s in chain:
                self.edge(s["p"])
            for h in holes:
                for s in h:
                    self.edge(s["p"])
            self.faces[key] = hit
            self._own(ekeys, hit, key)
            return hit
        pl = plane_of(chain + [s for h in holes for s in h])
        if pl is None:
            raise CadError("Delikli yüzey düzlemsel olmalı (döngüler aynı düzlemde değil)")
        outer = self._wire(chain)
        mf = BRepBuilderAPI_MakeFace(outer, True)
        if not mf.IsDone():
            c, n = pl
            mf = BRepBuilderAPI_MakeFace(gp_Pln(_pnt(c), gp_Dir(*map(float, n))), outer, True)
            if not mf.IsDone():
                raise CadError("Dış sınırdan yüz oluşturulamadı")
        c, n = pl
        n = np.asarray(n, dtype=np.float64)

        def signed_area(ch):
            P = np.vstack([_np(x["p"]) for x in ch])
            u = P[1] - P[0] if len(P) > 1 else np.array([1.0, 0, 0])
            u = u - n * float(np.dot(u, n))
            u = u / max(float(np.linalg.norm(u)), 1e-15)
            v = np.cross(n, u)
            x, y = (P - c) @ u, (P - c) @ v
            return 0.5 * float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1)))
        so = signed_area(chain)
        for h in holes:
            w = self._wire(h)
            # delik teli dış telin tersi yönde dönmeli
            if signed_area(h) * so > 0:
                w = _static(TopoDS, "Wire")(w.Reversed())
            mf.Add(w)
        if not mf.IsDone():
            raise CadError("Delikler yüze eklenemedi")
        face = mf.Face()
        if _BRepCheck_Analyzer is not None and not _BRepCheck_Analyzer(face).IsValid():
            face = _fix_face(face)
        if not face_usable(face):
            raise CadError("Delikli yüz geçersiz çıktı (delikler dış sınırın içinde mi?)")
        res = (face, f"Düzlem · {len(holes)} delik")
        self.faces[key] = res
        self._own(ekeys, res, key)
        return res

    def _planar(self, chain, wire):
        pl = plane_of(chain)
        if pl is None:
            return None
        mf = BRepBuilderAPI_MakeFace(wire, True)
        if not mf.IsDone():
            c, n = pl
            mf = BRepBuilderAPI_MakeFace(gp_Pln(_pnt(c), gp_Dir(*map(float, n))), wire, True)
            if not mf.IsDone():
                return None
            return _fix_face(mf.Face()), "Düzlem"
        return mf.Face(), "Düzlem"

    def _coons(self, sides, wire):
        if not coons_available():
            raise CadError("Bu OCP sürümünde Coons desteği yok")
        if len(sides) != 4:
            raise CadError(f"Coons için tam 4 kenar gerekli, bu döngüde {len(sides)} kenar var")
        curves = _coons_curves(sides)
        try:
            fill = _GeomFill_BSplineCurves(curves[0], curves[1], curves[2], curves[3],
                                           _GeomFill_CoonsStyle)
            mf = BRepBuilderAPI_MakeFace(fill.Surface(), wire, True)
        except Exception as e:
            raise CadError(f"Coons yüzeyi hesaplanamadı: {e}")
        if not mf.IsDone():
            raise CadError("Coons yüzeyi oluşturulamadı")
        face = _fix_face(mf.Face())
        if not face_usable(face):
            # v0.24.0: yüzeyin parametre yönü tel yönünün tersiyse kırpılan yüz "ters" çıkıp
            # geçersiz sayılıyordu (4 kenarlı eğri yamalar hep Dolgu'ya düşüyordu)
            try:
                mf2 = BRepBuilderAPI_MakeFace(fill.Surface(),
                                              _static(TopoDS, "Wire")(wire.Reversed()), True)
                if mf2.IsDone():
                    f2 = _fix_face(mf2.Face())
                    if face_usable(f2):
                        face = f2
            except Exception:
                pass
        return face, "Coons"

    @staticmethod
    def _coons_surface(sides):
        """4 kenarlı yamanın Coons sınır yüzeyi (Geom) | None."""
        if len(sides) != 4 or not coons_available():
            return None
        try:
            curves = _coons_curves(sides)
            return _GeomFill_BSplineCurves(curves[0], curves[1], curves[2], curves[3],
                                           _GeomFill_CoonsStyle).Surface()
        except Exception:
            return None

    @staticmethod
    def _support_edge(face, edge, pts):
        """Teğet kısıtı için destek yüzünde kullanılacak kenar. Kısıt kenarının o yüzde
        parametrik eğrisi (pcurve) olmalı: yoksa OCC dolgu aracı ÇÖKER (segfault). Ortak kenar
        yüzdeyse o; değilse (Dolgu yüzleri kenarları kopyalar) yüzün aynı geometrideki kendi
        kenarı; bulunamazsa None (o kenar keskin kalır). v0.23.1"""
        if _has_pcurve(edge, face):
            return edge
        if _BRepAdaptor_Curve is None:
            return None
        P = _np(_cubic(_np(pts)))
        S = np.array([_bez(P, t) for t in np.linspace(0.0, 1.0, 65)])
        a, b = S[0], S[-1]
        tol = 1e-4 * (1.0 + float(np.ptp(S, axis=0).max()))
        degen = _static(BRep_Tool, "Degenerated")
        exp = TopExp_Explorer(face, TopAbs_EDGE)
        while exp.More():
            e = _EDGE_CAST(exp.Current())
            exp.Next()
            try:
                if degen(e):
                    continue
                c = _BRepAdaptor_Curve(e)
                u0, u1 = c.FirstParameter(), c.LastParameter()
                Q = []
                for u in (u0, u0 + (u1 - u0) * 0.25, 0.5 * (u0 + u1), u0 + (u1 - u0) * 0.75, u1):
                    q = c.Value(u)
                    Q.append((q.X(), q.Y(), q.Z()))
                Q = np.array(Q)
            except Exception:
                continue
            ends = min(np.linalg.norm(Q[0] - a) + np.linalg.norm(Q[-1] - b),
                       np.linalg.norm(Q[0] - b) + np.linalg.norm(Q[-1] - a))
            if ends > 2 * tol:
                continue
            if max(float(np.min(np.linalg.norm(S - q, axis=1))) for q in Q[1:-1]) > \
                    tol + float(np.linalg.norm(S[1] - S[0])):
                continue
            if _has_pcurve(e, face):
                return e
        return None

    def _filling(self, chain, preview, nbrs=None, blend=None, sides=None):
        """Dolgu yüzeyi. nbrs verilirse o kenarlar komşu yüze teğet (G1) sürekliliğiyle
        bağlanır; diğer kenarlar yalnızca konumdan (C0).
        v0.24.0: blend "TANGENT" ve 4 kenar: dolgu Coons sınır yüzeyinden başlar (balon
        etkisi: yuvarlatılmış dikdörtgen → daire modelinde yama boyunun %1,3'ü → %0,5)."""
        base = self._coons_surface(sides) if blend in BLEND_SEEDED and sides is not None \
            else None
        prm = FILL_PREVIEW if preview else FILL_FINAL
        nbiter = prm["nbiter"]
        if nbrs and blend in BLEND_LABELS:
            nbiter = max(nbiter, 2)      # önizlemede tek tur teğetliği tutturamıyor (12° → 2°)
        filler = BRepOffsetAPI_MakeFilling(prm["degree"], prm["nbpts"], nbiter, False,
                                           1e-5, 1e-4, 1e-2, 0.1, prm["maxdeg"], prm["maxseg"])
        sup = {id(s): own[0] for s, own in (nbrs or ())}
        order = _blend_order(blend) if sup else None
        n_cons = 0
        if base is not None and blend in BLEND_SEEDED:
            try:
                filler.LoadInitSurface(BRepBuilderAPI_MakeFace(base, 1e-6).Face())
            except Exception:
                pass
        try:
            for s in chain:
                e = self.edge(s["p"])
                f = sup.get(id(s))
                es = None
                if f is not None and order is not None:
                    f = _face_near(f, _bez(_np(_cubic(_np(s["p"]))), 0.5))
                    es = self._support_edge(f, e, s["p"]) if f is not None else None
                if es is not None:
                    filler.Add(es, f, order, True)
                    n_cons += 1
                else:
                    filler.Add(e, GeomAbs_C0, True)
            filler.Build()
        except Exception as e:
            raise CadError(f"Dolgu yüzeyi hesaplanamadı: {e}")
        if not filler.IsDone():
            raise CadError("Dolgu yüzeyi hesaplanamadı")
        exp = TopExp_Explorer(filler.Shape(), TopAbs_FACE)
        if not exp.More():
            raise CadError("Dolgu yüz üretmedi")
        label = "Dolgu"
        if base is not None and blend in BLEND_SEEDED and sides is not None and \
                len(sides) == 4:
            label = "Sınır dolgusu"
        if n_cons:
            label += f" · {n_cons} kenarda {BLEND_LABELS[blend]}"
        return _FACE_CAST(exp.Current()), label

    def _nsided(self, chain, sides, preview, nbrs=(), blend=None):
        """N-kenarlı yama (v0.47.0): Dolgu; komşusu olmayan (serbest) kenarlar sınır
        eğrilerinden türetilen teğet düzlemine teğet (G1) bağlanır, komşusu olanlar
        komşuya (yüzey birleşimi teğetse)."""
        cons = list(nbrs or ()) if blend in BLEND_LABELS else []
        sup = {_ekey(s["p"]): own[0] for s, own in cons}

        def corner_fn(sd, i):
            # köşe i: kenar i'nin ilk ve kenar i-1'in son segmenti; komşusu olan varsa onun
            # normali (köşenin biraz içinden: uç komşunun tekil noktası olabilir)
            for sg, t in ((sd[i][0], 2e-3), (sd[i - 1][-1], 1.0 - 2e-3)):
                f = sup.get(_ekey(sg["p"]))
                if f is None:
                    continue
                try:
                    nv = _face_normal(f, _bez(_np(_cubic(_np(sg["p"]))), t))
                except Exception:
                    nv = None
                if nv is not None:
                    return nv
            return None
        try:
            got = nsided_normals(sides, corner_fn)
        except Exception as e:
            raise CadError(f"N-kenarlı yama hesaplanamadı: {e}")
        if got is None:
            raise CadError("N-kenarlı yamanın kenar normalleri bulunamadı")
        sd, C, normal = got
        have = set(sup)
        by_key = {_ekey(s["p"]): s for s in chain}
        n_free = 0
        for i, side in enumerate(sd):
            for k, sg in enumerate(side):
                key = _ekey(sg["p"])
                if key in have or key not in by_key:
                    continue
                t0, t1 = float(C[i].t[k]), float(C[i].t[k + 1])

                def nfn(t, _c, t0=t0, t1=t1, i=i):
                    return normal(i, t0 + (t1 - t0) * t)
                try:
                    rib = _make_ribbon((), sg["p"], normal_fn=nfn)
                except Exception:
                    rib = None
                if rib is None:
                    continue
                have.add(key)
                cons.append((by_key[key], (rib, ("nsided", key))))
                n_free += 1
        if not n_free:
            raise CadError("N-kenarlı yamanın kenar teğetleri bulunamadı")
        face, _label = self._filling(chain, preview, cons,
                                     blend if blend in BLEND_LABELS else "TANGENT_FREE")
        label = f"N-kenarlı ({len(sides)})"
        if len(cons) > n_free:
            label += f" · {len(cons) - n_free} kenarda {BLEND_LABELS[blend]}"
        return face, label

    # ------------------------------------------------------------ dörtgen yamalar (v0.48.0)

    def _quads(self, chain, sides, preview, nbrs=(), blend="SHARP", weight=1.0, method="AUTO"):
        """N kenarlı döngüyü N tane 4 kenarlı alt yamaya böler (quadpatch.decompose) ve her
        birini Hermite sınır yüzeyiyle kurar. Alt yamalar kollar boyunca ortak normal
        fonksiyonuyla G1; dış kenarlarda komşu varsa (Teğet) komşunun teğet düzlemi, yoksa
        sınır eğrilerinden türetilen düzlem (QUAD_FREE_PLANES). (birleşik yama, etiket)"""
        if None in (_PointsToBSplineSurface, _Pnt2Array, _GeomAbs_C2, _SA_Surface, _SLProps):
            raise CadError("Bu OCP sürümünde dörtgen yama desteği yok")
        n = len(sides)
        if n < 3:
            raise CadError("Dörtgen yamalar için en az 3 kenar gerekli")
        tangent = blend in BLEND_LABELS
        cons = {_ekey(s["p"]): own for s, own in (nbrs or ())} if tangent else {}

        def nbr_planes(sg):
            k = _ekey(sg["p"])
            if k not in cons:
                return None
            pl = self._side_plane(sg)
            return pl or [cons[k][0]]

        def corner_fn(sd, i):
            for sg, t in ((sd[i][0], 2e-3), (sd[i - 1][-1], 1.0 - 2e-3)):
                pl = nbr_planes(sg)
                if not pl:
                    continue
                p = _bez(_np(_cubic(_np(sg["p"]))), t)
                ns = [_face_normal(f, p) for f in pl]
                ns = [v / np.linalg.norm(v) for v in ns if v is not None and
                      np.linalg.norm(v) > 1e-12]
                if len(ns) == 2 and float(np.dot(ns[0], ns[1])) < 0:
                    ns[1] = -ns[1]
                if ns:
                    return sum(ns)
            return None
        try:
            got = nsided_normals(sides, corner_fn if cons else None)
        except Exception as e:
            raise CadError(f"Dörtgen yamalar: kenar normalleri hesaplanamadı ({e})")
        if got is None:
            raise CadError("Dörtgen yamalar: kenar normalleri bulunamadı (noktaya inen ya da "
                           "düz köşeli kenar)")
        sd, Cs, normal = got
        if n == 3 and method != "QUAD":
            L = sorted(c.length for c in Cs)
            if L[0] < QUAD_SLIVER * L[1]:
                # ince 3 kenarlı şerit (bir kenarı çok kısa): bir köşesi noktaya inmiş tek
                # dörtgen (Hermite) daha doğal; merkezli bölme şeritte uzun ince yamalar verir
                raise CadError("İnce 3 kenarlı şerit: tek dörtgen yama daha uygun")
            inner = []
            for i in range(3):
                a, b = Cs[i - 1].deriv(1.0), Cs[i].deriv(0.0)
                c = float(np.dot(a, b) / max(np.linalg.norm(a) * np.linalg.norm(b), 1e-300))
                inner.append(180.0 - math.degrees(math.acos(min(1.0, max(-1.0, c)))))
            if min(inner) < QUAD_TRI_APEX:
                # sivri köşeli üçgen (koni, köşe yaması): o köşesi noktaya inmiş tek dörtgen
                # yüzeyi tam (kare köşesinden yaya giden doğrular); merkezli bölme şişirir
                raise CadError("Sivri köşeli 3 kenarlı yama: tek dörtgen yama daha uygun")
        seg_side = {}
        for i, side in enumerate(sd):
            for sg in side:
                seg_side[_ekey(sg["p"])] = (i, sg)

        def mid_normal(i, p):
            for sg in sd[i]:
                pl = nbr_planes(sg)
                if not pl:
                    continue
                P = _np(_cubic(_np(sg["p"])))
                S = np.array([_bez(P, t) for t in np.linspace(0.0, 1.0, 33)])
                if float(np.min(np.linalg.norm(S - p, axis=1))) > \
                        2.0 * float(np.linalg.norm(S[1] - S[0])) + 1e-9:
                    continue
                ns = [_face_normal(f, p) for f in pl]
                ns = [v / np.linalg.norm(v) for v in ns if v is not None and
                      np.linalg.norm(v) > 1e-12]
                if len(ns) == 2 and float(np.dot(ns[0], ns[1])) < 0:
                    ns[1] = -ns[1]
                if ns:
                    v = sum(ns)
                    ref = normal(i, 0.5)
                    return v if float(np.dot(v, ref)) >= 0 else -v
            return None
        decs, err = [], None
        try:
            decs.append(quadpatch.decompose(sd, normal, mid_normal if cons else None))
        except Exception as e:
            err = e
        if (not decs or decs[0]["quality"] < QUAD_MIN_ANGLE) and n in (5, 6):
            # v0.55.0: merkez yoksa (ince kuyruklu döngü) tek kesitle iki dörtgen; adaylar
            # iyiden kötüye, kurulunca katlanan atlanır
            try:
                cuts = quadpatch.decompose_cut(sd, normal, mid_normal if cons else None)
            except Exception:
                cuts = []
            if decs and cuts and cuts[0]["quality"] <= decs[0]["quality"]:
                cuts = []
            decs = cuts + decs
        if not decs:
            raise CadError(f"Dörtgen yamalara bölünemedi: {err}")
        if decs[0]["quality"] < QUAD_MIN_ANGLE and method != "QUAD":
            raise CadError(f"Dörtgen yamalara iyi bölünmüyor (merkezde {decs[0]['quality']:.0f}° "
                           f"dar açı; döngü içbükey / dallı)")

        def build(dec):
            # alt yama kenar segmentlerinin teğet düzlemi
            fn = {}
            for sp, sg in zip(dec["spokes"], dec["spoke_segs"]):
                f = sp.normal_at
                fn[_ekey(sg["p"])] = [f]
                fn[_ekey(list(reversed(sg["p"])))] = [f]
            for i, (a, b) in enumerate(dec["halves"]):
                for sg in a + b:
                    k = _ekey(sg["p"])
                    if k in fn:
                        continue
                    orig = seg_side.get(k)
                    pl = nbr_planes(orig[1]) if orig is not None else None
                    if pl is None and orig is None:
                        # bölünmüş segment: asıl segmentin komşusu
                        for osg in sd[i]:
                            if _ekey(osg["p"]) not in {_ekey(x["p"]) for x in a + b}:
                                pl = nbr_planes(osg)
                                break
                    if pl:
                        fn[k] = pl
                    elif QUAD_FREE_PLANES:
                        fn[k] = [lambda q, i=i, side=sd[i]:
                                 normal(i, quadpatch._arc_frac(side, q))]

            def plane_fn(sg):
                return fn.get(_ekey(sg["p"]))
            faces = []
            grid = QUAD_GRID[bool(preview)]
            nq = len(dec["quads"])
            for qi, quad in enumerate(dec["quads"]):
                qchain = [sg for side in quad for sg in side]
                wire = self._wire(qchain)
                try:
                    r = self._hermite(qchain, quad, wire, preview, weight, tangent=True,
                                      plane_fn=plane_fn, grid=grid)
                except CadError:
                    r = None
                if r is None:
                    try:
                        r = self._coons(quad, wire)
                    except CadError:
                        r = None
                if r is None or not face_usable(r[0]):
                    raise CadError(f"Dörtgen alt yama {qi + 1}/{nq} kurulamadı")
                if face_folded(r[0]):
                    raise CadError(f"Dörtgen alt yama {qi + 1}/{nq} katlanıyor")
                faces.append(r[0])
            return faces
        faces, last = None, None
        for dec in decs:
            try:
                faces = build(dec)
                break
            except CadError as e:
                last = last or e
        if faces is None:
            raise last
        bb = BRep_Builder()
        comp = TopoDS_Compound()
        bb.MakeCompound(comp)
        for f in faces:
            bb.Add(comp, f)
        label = f"Dörtgen yamalar ({len(dec['quads'])}×4)"
        if dec.get("cut"):
            label += " · tek kesitle bölündü"
        n_tan = sum(1 for side in sd if any(nbr_planes(sg) for sg in side))
        if n_tan:
            label += f" · {n_tan} kenarda {BLEND_LABELS[blend]}"
        if abs(weight - 1.0) > 1e-9:
            label += f" · teğet ağırlığı {weight:.2f}"
        return comp, label

    # ------------------------------------------------------------ Hermite-Coons (v0.24.0)

    def _side_plane(self, seg):
        """Kenar segmentinde teğet düzlemini veren yüzler: [(yüz, ağırlık)] | None (serbest).
        Kaynaşan komşu: iki yamanın keskin hâlleri (ortalanır); sabit komşu: onun yüzü."""
        P = np.array(seg["p"], dtype=np.float64)
        if float(np.linalg.norm(P - P[0], axis=1).max()) < 1e-12:
            return None                                    # dejenere (üçgen tepesi)
        k = _ekey(seg["p"])
        pair = self.ribbon_pairs.get(k)
        if pair:
            try:
                return [self._sharp(ch, sd, m, False) for ch, sd, m in pair]
            except CadError:
                return None
        own = self.edge_owner.get(k)
        if own is not None:
            return [own[0]]
        return None

    def _hermite(self, chain, sides, wire, preview, weight=1.0, tangent=True, plane_fn=None,
                 grid=None):
        """4 kenarlı yamanın teğet ağırlıklı (bikübik Hermite) Coons sınır yüzeyi.

        Sınır eğrileri aynen geçilir. Her kenarda yüzeyin kenardan ayrılış türevi
        (çapraz türev) doğrusal Coons yüzeyininkidir; komşusu olan kenarda bu türev ortak teğet
        düzlemine yatırılır (komşu da aynı düzlemi kullandığı için G1 yapı gereği), büyüklüğü
        kenar ortasında teğet ağırlığı kadar ölçeklenir (köşelerde 1: uyumluluk). Yüzey ızgarada
        örneklenip B-spline'a uydurulur ve telle kırpılır. (yüz, etiket) | None"""
        if None in (_PointsToBSplineSurface, _Pnt2Array, _GeomAbs_C2, _SA_Surface, _SLProps):
            return None
        sd = [[{"p": [tuple(map(float, q)) for q in sg["p"]]} for sg in side] for side in sides]
        if len(sd) == 3:
            sd = _tri_to_quad(sd)
            if sd is None:
                return None
        # kenarları döngü yönünde sırala: side[i] sonu = side[i+1] başı
        def ends(side):
            return np.array(side[0]["p"][0]), np.array(side[-1]["p"][-1])
        sd = _loop_sides(sd)
        B = np.array([q for side in sd for sg in side for q in sg["p"]], dtype=np.float64)
        size = float(np.linalg.norm(np.ptp(B, axis=0)))
        if size < 1e-9 or np.linalg.norm(ends(sd[3])[1] - ends(sd[0])[0]) > 1e-4 * size:
            return None

        def curve(side, pcs):
            # v0.25.8: parametre yay uzunluğuna göre (`_side_params`), karşı kenarla eşleşir
            t1s = [pc[2] for pc in pcs]

            def f(t):
                t = min(max(t, 0.0), 1.0)
                i = min(bisect.bisect_right(t1s, t), len(pcs) - 1)
                P, ta, tb, k = pcs[i]
                w = tb - ta
                tt = min(max((t - ta) / w, 0.0), 1.0)
                return _bez(P, tt), _bez_d(P, tt) / w, side[k]
            return f
        params = _side_params(sd)
        cs = [curve(side, pcs) for side, pcs in zip(sd, params)]
        Cg = B.mean(axis=0)                     # yamanın ağırlık merkezi (içeri yönü)
        pf = plane_fn if plane_fn is not None else self._side_plane
        planes = [[pf(sg) if tangent else None for sg in side] for side in sd]

        # c0(u)=S(u,0): kenar 0; d1(v)=S(1,v): kenar 1; c1(u)=S(u,1): kenar 2 ters;
        # d0(v)=S(0,v): kenar 3 ters
        def c0(u):
            p, d, _ = cs[0](u)
            return p, d

        def d1(v):
            p, d, _ = cs[1](v)
            return p, d

        def c1(u):
            p, d, _ = cs[2](1.0 - u)
            return p, -d

        def d0(v):
            p, d, _ = cs[3](1.0 - v)
            return p, -d
        P00, P10, P11, P01 = c0(0)[0], c0(1)[0], c1(1)[0], c1(0)[0]

        def sv0(u):           # doğrusal Coons'un v=0'daki çapraz türevi
            return c1(u)[0] - c0(u)[0] + (1 - u) * d0(0)[1] + u * d1(0)[1] - \
                (1 - u) * (P01 - P00) - u * (P11 - P10)

        def sv1(u):
            return c1(u)[0] - c0(u)[0] + (1 - u) * d0(1)[1] + u * d1(1)[1] - \
                (1 - u) * (P01 - P00) - u * (P11 - P10)

        def su0(v):
            return d1(v)[0] - d0(v)[0] + (1 - v) * c0(0)[1] + v * c1(0)[1] - \
                (1 - v) * (P10 - P00) - v * (P11 - P01)

        def su1(v):
            return d1(v)[0] - d0(v)[0] + (1 - v) * c0(1)[1] + v * c1(1)[1] - \
                (1 - v) * (P10 - P00) - v * (P11 - P01)
        n_tan = [0]

        # türev yönü: u=0 / v=0 kenarında (kenar 0, 3) içeri, u=1 / v=1 kenarında (1, 2) dışarı
        inward = {0: 1.0, 3: 1.0, 1: -1.0, 2: -1.0}

        def adj(side_i, t_side, vec, t_edge, compat=None):
            """Çapraz türevi kenarın teğet düzlemine yatır, ağırlıkla ölçekle. compat:
            kenarın iki ucundaki köşe-uyumlu türevler (komşu sınır eğrilerinin teğetleri);
            uçlara yakın (%20) bunlara yumuşakça geçilir: köşede teğet düzlemi komşu eğriyi
            içermiyorsa (üç yüzeye birden teğet olunamaz) hata köşede kalır, kenara yayılmaz."""
            p, _d, sg = cs[side_i](t_side)
            j = sd[side_i].index(sg)
            faces = planes[side_i][j]
            out = np.asarray(vec, dtype=np.float64)
            if faces:
                # normaller kenarın tam ucundan değil biraz içeriden: uç komşu yüzün tekil
                # noktası olabilir (ör. koni tepesi), normal tanımsız / çöp (v0.24.1)
                pn = cs[side_i](min(max(t_side, 2e-3), 1.0 - 2e-3))[0]
                ns = []
                for f in faces:
                    try:
                        nv = f(pn) if callable(f) else _face_normal(f, pn)
                    except Exception:
                        nv = None
                    if nv is not None and np.linalg.norm(nv) > 1e-12:
                        ns.append(nv / np.linalg.norm(nv))
                if ns:
                    if len(ns) == 2 and float(np.dot(ns[0], ns[1])) < 0:
                        ns[1] = -ns[1]
                    n = sum(ns)
                    n = n / max(float(np.linalg.norm(n)), 1e-15)
                    m = float(np.linalg.norm(out))
                    # teğet düzleminde: kenar boyu (T) bileşeni korunur, kenara dik (D) bileşen
                    # yamanın içine doğru ve büyüklük korunacak şekilde; yüzey düzleme dik
                    # yaklaşıyorsa izdüşüm sıfıra yakın çıkıp yön kenar boyuna dönmesin
                    T = _d / max(float(np.linalg.norm(_d)), 1e-15)
                    D = np.cross(n, T)
                    nd = float(np.linalg.norm(D))
                    if nd > 1e-12 and m > 1e-15:
                        D = D / nd
                        # içeri yönü yamanın merkezinden (türev kenara paralelleşince türevin
                        # işareti rastgeleleşiyor, uç düzeltmesi yüzeyi katlıyordu — v0.24.1)
                        inn = Cg - p
                        inn = inn - float(np.dot(inn, T)) * T
                        ref = out
                        if abs(float(np.dot(D, out))) < 0.2 * m and \
                                float(np.linalg.norm(inn)) > 1e-9 * size:
                            ref = inward[side_i] * inn
                        if float(np.dot(D, ref)) < 0:
                            D = -D
                        vt = float(np.dot(out, T))
                        vd = math.sqrt(max(m * m - vt * vt, (0.25 * m) ** 2))
                        out = vt * T + vd * D
                    else:
                        out = out - float(np.dot(out, n)) * n
                    out = out * (1.0 + (weight - 1.0) * math.sin(math.pi * t_edge) ** 2)
            if compat is not None:
                # yalnızca uçtaki FARK (uyumlu − ham) yumuşakça eklenir: uç zaten uyumluysa
                # (ör. koni) türev hiç değişmez (v0.24.1; önce türevin kendisi uç değerine
                # çekiliyordu, kare→daire köşe konisi ~%2 bozuluyor, tepede büzülme oluyordu)
                dl = 0.2
                for end, cv, raw in compat:
                    x = abs(t_edge - end) / dl
                    if x < 1.0:
                        beta = 1.0 - (3 * x * x - 2 * x * x * x)
                        out = out + beta * (np.asarray(cv) - raw)
            return out

        # köşe uyumlu türevler: S_v(0,0)=d0'(0) ... (komşu sınır eğrilerinin teğetleri)
        cmp_t0 = (d0(0.0)[1], d1(0.0)[1])
        cmp_t1 = (d0(1.0)[1], d1(1.0)[1])
        cmp_s0 = (c0(0.0)[1], c1(0.0)[1])
        cmp_s1 = (c0(1.0)[1], c1(1.0)[1])

        def with_raw(side_i, tside, vec, cmp):
            # (uç, uyumlu değer, o uçtaki ham düzeltilmiş türev)
            return [(0.0, cmp[0], adj(side_i, tside(0.0), vec(0.0), 0.0)),
                    (1.0, cmp[1], adj(side_i, tside(1.0), vec(1.0), 1.0))]
        cmp_t0 = with_raw(0, lambda u: u, sv0, cmp_t0)
        cmp_t1 = with_raw(2, lambda u: 1.0 - u, sv1, cmp_t1)
        cmp_s0 = with_raw(3, lambda v: 1.0 - v, su0, cmp_s0)
        cmp_s1 = with_raw(1, lambda v: v, su1, cmp_s1)

        def t0(u):
            return adj(0, u, sv0(u), u, cmp_t0)

        def t1(u):
            return adj(2, 1.0 - u, sv1(u), u, cmp_t1)

        def s0(v):
            return adj(3, 1.0 - v, su0(v), v, cmp_s0)

        def s1(v):
            return adj(1, v, su1(v), v, cmp_s1)
        for i, side in enumerate(sd):
            n_tan[0] += 1 if any(planes[i]) else 0
        h = 2e-3

        def dd(f, t):
            # uçta tek yönlü, uca dokunmayan fark (uç değeri tekil olabilir)
            if t <= 0.0:
                return (f(2 * h) - f(h)) / h
            if t >= 1.0:
                return (f(1.0 - h) - f(1.0 - 2 * h)) / h
            return (f(t + h) - f(t - h)) / (2 * h)
        # Köşe twist'leri Gregory biçiminde: köşede iki kenarın istediği değerler farklıysa
        # twist hangi kenara yakınsa onunkine kayar; böylece iki kenarın çapraz türevi de tam
        # sağlanır (ortalama twist teğet kenarlara ~2° kırılma sızdırıyordu)
        tw = {(0, 0): (dd(s0, 0.0), dd(t0, 0.0)), (0, 1): (dd(s0, 1.0), dd(t1, 0.0)),
              (1, 0): (dd(s1, 0.0), dd(t0, 1.0)), (1, 1): (dd(s1, 1.0), dd(t1, 1.0))}

        Mfix = [[P00, P01, t0(0.0), t1(0.0)],
                [P10, P11, t0(1.0), t1(1.0)],
                [s0(0.0), s0(1.0), None, None],
                [s1(0.0), s1(1.0), None, None]]

        def H(t):
            return (2 * t ** 3 - 3 * t ** 2 + 1, -2 * t ** 3 + 3 * t ** 2, t ** 3 - 2 * t ** 2 + t,
                    t ** 3 - t ** 2)
        N = grid or HERMITE_GRID[bool(preview)]
        ts = np.linspace(0.0, 1.0, N)
        if grid:
            # v0.48.0 (dörtgen alt yamalar): örnekler kenarlara doğru sıklaşır; ortak kenardaki
            # teğet (çapraz türev) uydurmada daha az kayar (25'lik eşit ızgarada kenar
            # ortasında 3°, kenara sık ızgarada aynı sayıyla < 1°)
            ts = (1.0 - QUAD_CLUSTER) * ts + QUAD_CLUSTER * (0.5 - 0.5 * np.cos(np.pi * ts))
        C0 = [c0(u)[0] for u in ts]
        C1 = [c1(u)[0] for u in ts]
        T0 = [t0(u) for u in ts]
        T1 = [t1(u) for u in ts]
        D0 = [d0(v)[0] for v in ts]
        D1 = [d1(v)[0] for v in ts]
        S0 = [s0(v) for v in ts]
        S1 = [s1(v) for v in ts]
        Hs = [H(t) for t in ts]
        # v0.48.0: vektörel (eski çift döngüyle aynı sonuç; 33×33 ızgarada ~20 kat hızlı)
        Hm = np.array(Hs, dtype=np.float64)                       # (N, 4)
        Xu = np.array([D0, D1, S0, S1], dtype=np.float64)          # (4, N, 3)
        Xv = np.array([C0, C1, T0, T1], dtype=np.float64)
        Lu = np.einsum("ia,ajk->ijk", Hm, Xu)
        Lv = np.einsum("jb,bik->ijk", Hm, Xv)
        Mf = np.zeros((4, 4, 3))
        for a in range(4):
            for b in range(4):
                if Mfix[a][b] is not None:
                    Mf[a, b] = Mfix[a][b]
        Bt = np.einsum("ia,jb,abk->ijk", Hm, Hm, Mf)
        U, Vg = np.meshgrid(ts, ts, indexing="ij")
        for cu, cv, ha, hb in ((0, 0, 2, 2), (0, 1, 2, 3), (1, 0, 3, 2), (1, 1, 3, 3)):
            a, b = tw[(cu, cv)]
            du = U if cu == 0 else 1.0 - U
            dv = Vg if cv == 0 else 1.0 - Vg
            den = du + dv
            safe = den >= 1e-12
            wa = np.where(safe, du / np.where(safe, den, 1.0), 0.5)
            wb = np.where(safe, dv / np.where(safe, den, 1.0), 0.5)
            tv = wa[..., None] * np.asarray(a) + wb[..., None] * np.asarray(b)
            Bt = Bt + (Hm[:, ha][:, None] * Hm[:, hb][None, :])[..., None] * tv
        G = Lu + Lv - Bt
        if not _grid_sane(G, B):
            return None                          # güvenli yedek: Coons'tan başlayan dolgu
        surf = None
        if grid:
            # v0.55.0 (dörtgen alt yamalar): kenar türevleri tam bilinen ızgaradan B-spline;
            # OCC'nin ara değerlemesi kenar türevini kendisi kestiriyor, ince alt yamada
            # (enine birkaç cm) 3e-5'lik bir kanca kenarda 20°'lik kırılma yapıyordu
            twa = {k: 0.5 * (np.asarray(a) + np.asarray(b)) for k, (a, b) in tw.items()}
            surf = _hermite_bspline(G, ts, S0, S1, T0, T1, twa, size)
        if surf is None:
            arr = _Pnt2Array(1, N, 1, N)
            for i in range(N):
                for j in range(N):
                    arr.SetValue(i + 1, j + 1, _pnt(G[i, j]))
            surf = _fit_grid(arr, G, size)
        if surf is None:
            return None
        face = None
        for w in (wire, _static(TopoDS, "Wire")(wire.Reversed())):
            try:
                mf = BRepBuilderAPI_MakeFace(surf, w, True)
                if not mf.IsDone():
                    continue
                f = _fix_face(mf.Face())
                if face_usable(f):
                    face = f
                    break
            except Exception:
                continue
        if face is None:
            return None
        label = "Sınır yüzeyi"
        if n_tan[0]:
            label += f" · {n_tan[0]} kenarda {BLEND_LABELS['TANGENT']}"
        if abs(weight - 1.0) > 1e-9:
            label += f" · teğet ağırlığı {weight:.2f}"
        return face, label


# ================================================================ birleştirme

def assemble(faces, mirrors, sew_tol, make_solid):
    """Yüzleri (ortak kenarları koruyarak) birleştirir, aynalar, diker ve mümkünse katıya
    çevirir. (shape, açıklama) döndürür."""
    bb = BRep_Builder()
    comp = TopoDS_Compound()
    bb.MakeCompound(comp)
    for f in faces:
        bb.Add(comp, f)
    # Bileşiğin tamamı kopyalanır: paylaşım korunur, önbellekteki yüzler bozulmaz
    base = BRepBuilderAPI_Copy(comp).Shape()
    parts = [base]
    for origin, normal in mirrors:
        trsf = gp_Trsf()
        trsf.SetMirror(gp_Ax2(_pnt(origin), gp_Dir(*normal)))
        parts += [BRepBuilderAPI_Transform(p, trsf, True).Shape() for p in parts]

    if len(faces) == 1 and len(parts) == 1 and faces[0].ShapeType() == TopAbs_FACE:
        exp = TopExp_Explorer(base, TopAbs_FACE)
        return exp.Current(), "Tek yüzey"

    sew = BRepBuilderAPI_Sewing(sew_tol)
    for p in parts:
        sew.Add(p)
    try:
        sew.Perform()
    except Exception as e:
        raise CadError(f"Yüzeyler dikilemedi: {e}")
    shape = sew.SewedShape()
    free = sew.NbFreeEdges()

    if free > 0 or not make_solid:
        info = "Açık kabuk" if free > 0 else "Kabuk"
        return shape, f"{info} · {free} serbest kenar" if free else info

    solid, info = shell_to_solid(shape)
    if solid is None:
        return shape, info
    return prepare_solid(solid), info


def shell_to_solid(shape):
    """Tek kapalı kabuğu katıya çevirir. (katı | None, açıklama)."""
    shells = []
    exp = TopExp_Explorer(shape, TopAbs_SHELL)
    while exp.More():
        shells.append(_SHELL_CAST(exp.Current()))
        exp.Next()
    if len(shells) != 1:
        return None, f"{len(shells)} ayrı kabuk, katı yapılamadı"
    ms = BRepBuilderAPI_MakeSolid(shells[0])
    if not ms.IsDone():
        return None, "Kapalı kabuk, katı yapılamadı"
    solid = ms.Solid()
    if _BRepLib is not None:
        try:
            _static(_BRepLib, "OrientClosedSolid")(solid)
        except Exception:
            pass
    return solid, "Kapalı katı"


# ================================================================ bevel (fillet / pah)

EDGE_SAMPLES = 9


def _reflect(P, origin, normal):
    o = np.asarray(origin, dtype=np.float64)
    n = np.asarray(normal, dtype=np.float64)
    n = n / np.linalg.norm(n)
    return P - 2.0 * ((P - o) @ n)[:, None] * n


def _min_dist(P, A, B):
    """P (n,3) noktalarının A->B alt segment kümesine en kısa uzaklıkları (n,)."""
    ab = B - A
    denom = np.einsum("ij,ij->i", ab, ab)
    denom = np.where(denom < 1e-18, 1e-18, denom)
    ap = P[:, None, :] - A[None, :, :]
    t = np.clip(np.einsum("nmk,mk->nm", ap, ab) / denom, 0.0, 1.0)
    closest = A[None, :, :] + t[..., None] * ab[None, :, :]
    return np.linalg.norm(closest - P[:, None, :], axis=2).min(axis=1)


def _shape_edges(shape):
    edges = []
    if _IndexedMap is not None:
        m = _IndexedMap()
        _static(TopExp, "MapShapes")(shape, TopAbs_EDGE, m)
        for i in range(1, m.Extent() + 1):
            edges.append(_EDGE_CAST(m.FindKey(i)))
        return edges
    exp = TopExp_Explorer(shape, TopAbs_EDGE)
    while exp.More():
        e = _EDGE_CAST(exp.Current())
        if not any(e.IsSame(x) for x in edges):
            edges.append(e)
        exp.Next()
    return edges


def _bez(P, t):
    """Kübik bezier noktası (P: 4×3)."""
    m = 1.0 - t
    return m * m * m * P[0] + 3 * m * m * t * P[1] + 3 * m * t * t * P[2] + t * t * t * P[3]


def _bez_d(P, t):
    m = 1.0 - t
    return 3 * (m * m * (P[1] - P[0]) + 2 * m * t * (P[2] - P[1]) + t * t * (P[3] - P[2]))


# ---------------------------------------------------------------- N-kenarlı yama (v0.47.0)
# Dolgu serbest kenarda yalnız kenar konumunu bilir; yüzeyin kenardan hangi eğimle ayrılacağı
# plakaya kalır. N-kenarlı yamada her serbest kenarın teğet düzlemi sınır eğrilerinden
# türetilir ve Dolgu o kenara bu düzlemde teğet (G1) bağlanır. Köşede normal kesindir (iki
# sınır eğrisinin düzlemi); kenar boyunca iki köşenin normali dönme-minimum çerçeveyle
# (çift yansıma, Wang 2008) taşınıp yumuşakça harmanlanır. Küredeki büyük çember yayında bu
# taşıma tam doğrudur. (İlk deneme: köşe çapraz türevlerini doğrusal harmanlamak kenar
# ortasında 4,3° sapıyor, yüzeyi içe çekiyordu.)
NSIDED_SAMPLES = 33       # kenar başına taşıma örneği
NSIDED_FLAT = 0.05        # köşede iki eğri bu sinüsten paralelse köşe normali tanımsız


class _SideCurve:
    """Döngü yönünde sıralı bir kenar (segment zinciri): t ∈ [0, 1] yay uzunluğuyla."""

    def __init__(self, side):
        self.P = [_np(_cubic(_np(sg["p"]))) for sg in side]
        L = []
        for P in self.P:
            S = np.array([_bez(P, t) for t in np.linspace(0.0, 1.0, 9)])
            L.append(float(np.sum(np.linalg.norm(np.diff(S, axis=0), axis=1))))
        self.length = sum(L)
        tot = max(self.length, 1e-300)
        self.t = np.concatenate([[0.0], np.cumsum(L) / tot])
        self.t[-1] = 1.0

    def _seg(self, t):
        t = min(max(float(t), 0.0), 1.0)
        k = min(int(np.searchsorted(self.t, t, side="right")) - 1, len(self.P) - 1)
        w = max(self.t[k + 1] - self.t[k], 1e-300)
        return k, min(max((t - self.t[k]) / w, 0.0), 1.0), w

    def value(self, t):
        k, tt, _w = self._seg(t)
        return _bez(self.P[k], tt)

    def deriv(self, t):
        k, tt, w = self._seg(t)
        return _bez_d(self.P[k], tt) / w


def _rmf(X, T, r0):
    """Dönme-minimum çerçeve: r0 vektörü X noktaları / T teğetleri boyunca taşınır."""
    out = [r0]
    r = r0
    for k in range(len(X) - 1):
        v1 = X[k + 1] - X[k]
        c1 = float(np.dot(v1, v1))
        if c1 < 1e-30:
            out.append(r)
            continue
        rl = r - (2.0 / c1) * float(np.dot(v1, r)) * v1
        tl = T[k] - (2.0 / c1) * float(np.dot(v1, T[k])) * v1
        v2 = T[k + 1] - tl
        c2 = float(np.dot(v2, v2))
        r = rl - (2.0 / c2) * float(np.dot(v2, rl)) * v2 if c2 > 1e-30 else rl
        out.append(r)
    return out


def nsided_normals(sides, corner_fn=None):
    """N kenarlı döngünün kenarlarında sınır eğrilerinden türetilen yüzey normalleri.
    (sd, eğriler, f) | None: sd döngü yönünde sıralı kenarlar, f(i, s) i. kenarın s'deki
    noktasında birim normal (bütün kenarlarda aynı yana bakar). corner_fn(sd, i): köşe i'de
    (kenar i başı) komşu yüzün normali | None — varsa köşe normali odur (komşuya teğet
    kenarla serbest kenar köşede çelişmesin)."""
    sd = _loop_sides(sides)
    n = len(sd)
    if n < 3:
        return None
    C = [_SideCurve(s) for s in sd]
    if any(c.length < 1e-12 for c in C):
        return None
    S = np.array([c.value(t) for c in C for t in np.linspace(0.0, 1.0, 9)])
    o = S.mean(axis=0)
    ref = np.zeros(3)                                 # döngünün alan vektörü: genel yön
    for k in range(len(S)):
        ref += np.cross(S[k] - o, S[(k + 1) % len(S)] - o)
    if np.linalg.norm(ref) < 1e-30:
        return None
    ref /= np.linalg.norm(ref)

    def unit(v):
        ln = float(np.linalg.norm(v))
        return v / ln if ln > 1e-30 else None

    cn = []                                           # köşe i: kenar i-1 sonu, kenar i başı
    for i in range(n):
        fixed = corner_fn(sd, i) if corner_fn is not None else None
        if fixed is not None and unit(np.asarray(fixed, dtype=np.float64)) is not None:
            m = unit(np.asarray(fixed, dtype=np.float64))
            cn.append(m if float(np.dot(m, ref)) >= 0 else -m)
            continue
        a, b = unit(C[i].deriv(0.0)), unit(-C[(i - 1) % n].deriv(1.0))
        m = None if a is None or b is None else np.cross(a, b)
        if m is None or np.linalg.norm(m) < NSIDED_FLAT:
            cn.append(None)
            continue
        m = m / np.linalg.norm(m)
        cn.append(m if float(np.dot(m, ref)) >= 0 else -m)
    ts = np.linspace(0.0, 1.0, NSIDED_SAMPLES)
    tables = []
    for i in range(n):
        X = np.array([C[i].value(t) for t in ts])
        T = [unit(C[i].deriv(t)) for t in ts]
        if any(t is None for t in T):
            return None
        n0, n1 = cn[i], cn[(i + 1) % n]
        if n0 is None and n1 is None:
            n0 = ref - float(np.dot(ref, T[0])) * T[0]
            n0 = unit(n0)
            if n0 is None:
                return None
        fw = _rmf(X, T, n0) if n0 is not None else None
        bw = _rmf(X[::-1], [-t for t in T[::-1]], n1)[::-1] if n1 is not None else None
        rows = []
        for k, t in enumerate(ts):
            h = t * t * (3.0 - 2.0 * t)
            if fw is None:
                v = bw[k]
            elif bw is None:
                v = fw[k]
            else:
                v = (1.0 - h) * fw[k] + h * bw[k]
            v = v - float(np.dot(v, T[k])) * T[k]
            v = unit(v)
            if v is None:
                return None
            rows.append(v)
        tables.append(np.array(rows))

    def normal(i, s):
        s = min(max(float(s), 0.0), 1.0)
        x = s * (NSIDED_SAMPLES - 1)
        k = min(int(x), NSIDED_SAMPLES - 2)
        f = x - k
        v = (1.0 - f) * tables[i][k] + f * tables[i][k + 1]
        return v / max(float(np.linalg.norm(v)), 1e-300)
    return sd, C, normal


_SA_CACHE = {}


def _face_normal(face, p):
    """Yüzün p noktasına en yakın yerdeki (yönelimli) normali | None. Birleşik yamada
    (dörtgen alt yamalar, v0.48.0) p'ye en yakın alt yüzünki."""
    if face.ShapeType() != TopAbs_FACE:
        face = _face_near(face, p)
        if face is None:
            return None
    hk = hash(face)
    ent = _SA_CACHE.get(hk)
    if ent is None or not ent[0].IsSame(face):
        surf = _static(BRep_Tool, "Surface")(face)
        ent = (face, surf, _SA_Surface(surf))
        if len(_SA_CACHE) > 256:
            _SA_CACHE.clear()
        _SA_CACHE[hk] = ent
    _f, surf, sa = ent
    uv = sa.ValueOfUV(_pnt(p), 1e-7)
    pr = _SLProps(surf, uv.X(), uv.Y(), 1, 1e-9)
    if not pr.IsNormalDefined():
        return None
    n = pr.Normal()
    n = np.array([n.X(), n.Y(), n.Z()])
    return -n if face.Orientation() == TopAbs_REVERSED else n


def _make_ribbon(faces, pts, n_samples=17, normal_fn=None):
    """Teğet şeridi yüzü: kenar eğrisi C(t) ile C(t) + w·D(t) arası doğrusal yüzey;
    D, iki yüzün ortalama normaline ve kenar teğetine dik. | None
    normal_fn(t, c) verilirse normal yüzlerden değil ondan alınır (N-kenarlı yama)."""
    P = _np(_cubic(_np(pts)))
    ts = np.linspace(0.0, 1.0, n_samples)
    C = np.array([_bez(P, t) for t in ts])
    length = float(np.sum(np.linalg.norm(np.diff(C, axis=0), axis=1)))
    if length < 1e-9:
        return None
    w = 0.1 * length
    R = []
    prev = None
    for t, c in zip(ts, C):
        ns = [normal_fn(t, c)] if normal_fn is not None else [_face_normal(f, c) for f in faces]
        ns = [n / np.linalg.norm(n) for n in ns if n is not None and np.linalg.norm(n) > 1e-12]
        if not ns:
            return None
        if len(ns) == 2 and float(np.dot(ns[0], ns[1])) < 0:
            ns[1] = -ns[1]                       # yönelim farkı: yalnızca düzlem önemli
        n = ns[0] + (ns[1] if len(ns) == 2 else 0.0)
        T = _bez_d(P, t)
        D = np.cross(n, T)
        nd = float(np.linalg.norm(D))
        if nd < 1e-12:
            return None
        D = D / nd
        if prev is not None and float(np.dot(D, prev)) < 0:
            D = -D                               # şerit kenarın hep aynı yanında
        prev = D
        R.append(c + w * D)
    par = _RealArray(1, n_samples)
    for i, t in enumerate(ts):
        par.SetValue(i + 1, float(t))
    curves = []
    for Q in (C, np.array(R)):
        ap = _PointsToBSpline(_pnt_array(Q), par, 3, 8, _GeomAbs_C2, 1e-7)
        if not ap.IsDone():
            return None
        curves.append(ap.Curve())
    surf = _static(_GeomFill, "Surface")(curves[0], curves[1])
    mf = BRepBuilderAPI_MakeFace(surf, 1e-7)
    if not mf.IsDone():
        return None
    return mf.Face()


_BSplineSurface = _optional("OCP.Geom", "Geom_BSplineSurface")


def _hermite_bspline(G, ts, Su0, Su1, Sv0, Sv1, tw, size):
    """Hermite ızgarasından (G[i, j] = S(ts[i], ts[j])) uç türevleri verilmiş tam kübik
    ara değerleme: düğümler ızgara parametrelerinde, kenarlarda çapraz türevler (Su(0, v),
    Su(1, v), Sv(u, 0), Sv(u, 1)) ve köşe twist'leri tam. Geom_BSplineSurface | None
    (ızgara hücre ortalarından sapma büyükse ya da kurulamazsa)."""
    if None in (_BSplineSurface, _Pnt2Array, _RealArray, _IntArray):
        return None
    try:
        from . import netmath
        N = len(ts)
        k = np.r_[[0.0] * 4, ts[1:-1], [1.0] * 4]
        M = np.zeros((N + 2, N + 2))
        M[1:N + 1] = netmath.basis(k, 3, ts)
        h0, h1 = float(ts[1]), float(1.0 - ts[-2])
        M[0, 0], M[0, 1] = -3.0 / h0, 3.0 / h0
        M[N + 1, N], M[N + 1, N + 1] = -3.0 / h1, 3.0 / h1
        D = np.zeros((N + 2, N + 2, 3))
        D[1:-1, 1:-1] = G
        D[0, 1:-1], D[-1, 1:-1] = Su0, Su1
        D[1:-1, 0], D[1:-1, -1] = Sv0, Sv1
        D[0, 0], D[0, -1], D[-1, 0], D[-1, -1] = tw[(0, 0)], tw[(0, 1)], tw[(1, 0)], tw[(1, 1)]
        Mi = np.linalg.inv(M)
        P = np.einsum("ia,jb,abk->ijk", Mi, Mi, D)
        if not np.all(np.isfinite(P)):
            return None
        # denetim: ızgara hücre ortaları (bozuk çözüm noktalardan geçip arada salınır). Hücre
        # köşelerinin ortalaması sıkı bükülen yerde gerçek yüzeyden zaten ~L²κ/8 sapar; tam
        # ara değerleme serbest uç koşulu taşımadığından sınır _fit_grid'inkinden geniş
        mid = 0.5 * (ts[:-1] + ts[1:])
        Bm = netmath.basis(k, 3, mid)
        S = np.einsum("ia,jb,abk->ijk", Bm, Bm, P)
        C = 0.25 * (G[:-1, :-1] + G[1:, :-1] + G[:-1, 1:] + G[1:, 1:])
        if float(np.max(np.linalg.norm(S - C, axis=2))) > HERMITE_EXACT_DEV * max(size, 1e-3):
            return None
        n = N + 2
        poles = _Pnt2Array(1, n, 1, n)
        for i in range(n):
            for j in range(n):
                poles.SetValue(i + 1, j + 1, _pnt(P[i, j]))
        kn = _RealArray(1, N)
        mu = _IntArray(1, N)
        for i, t in enumerate(ts):
            kn.SetValue(i + 1, float(t))
            mu.SetValue(i + 1, 4 if i in (0, N - 1) else 1)
        return _BSplineSurface(poles, kn, kn, mu, mu, 3, 3)
    except Exception:
        return None


def _fit_grid(arr, G, size):
    """Izgaradan B-spline yüzeyi. OCC'nin yaklaşık uydurucusu sıkı toleransta bazen
    yakınsamadan "tamam" der (v0.25.8'de ölçüldü: ızgara doğru, yüzey yama boyunun %4'ü
    kadar sapıyor, kenarlara oturmadığı için yüz geçersiz). Sonuç ızgarayla denetlenir;
    sıra: tam ara değerleme, yaklaşık uydurma, eş parametreli uydurma."""
    tol = 1e-6 * max(size, 1e-3)
    N = G.shape[0]
    # denetim noktaları ızgara HÜCRELERİNİN ortası: bozuk uydurma ızgara noktalarından geçer
    # ama aralarında salınır (ızgara noktasında ölçülünce fark görünmüyor)
    idx = sorted(set(int(x) for x in np.linspace(0, N - 2, 7)))
    C = 0.25 * (G[:-1, :-1] + G[1:, :-1] + G[:-1, 1:] + G[1:, 1:])
    lim = 2e-3 * max(size, 1e-3)

    def good(surf):
        if _ProjectPointOnSurf is None:
            return True
        try:
            pr = _ProjectPointOnSurf()
            pr.Init(surf, *surf.Bounds())
        except Exception:
            return True                      # denetlenemiyor: eski davranış
        try:
            for i in idx:
                for j in idx:
                    pr.Perform(_pnt(C[i, j]))
                    if pr.NbPoints() < 1 or pr.LowerDistance() > lim:
                        return False
        except Exception:
            return False
        return True
    # v0.46.3: en çok 3. derece. 8. derecede uydurucu ızgara noktaları arasında dalgalanıyordu
    # (tampon yaması: ortanca eğrilik 2,7 → kübikte 0,8; yansımada "pürüz" ve leke)
    # v0.47.1: önce tam ara değerleme (ızgara zaten düzgün; kübik ara değerleme salınmaz).
    # Yaklaşık uydurucu düzgünleştirilmiş tellerde U'da 33 yerine 14 kontrol noktasıyla
    # "tamam" deyip yüzeyi katlıyordu (denetim sınırı bunu yakalamıyor)
    def interp():
        f = _PointsToBSplineSurface()
        f.Interpolate(arr)
        return f
    tries = [interp, lambda: _PointsToBSplineSurface(arr, 3, 3, _GeomAbs_C2, tol)]
    if _Approx_IsoParametric is not None:
        tries.append(lambda: _PointsToBSplineSurface(arr, _Approx_IsoParametric, 3, 3,
                                                     _GeomAbs_C2, tol))
    for mk in tries:
        try:
            fit = mk()
            if fit.IsDone():
                surf = fit.Surface()
                if good(surf):
                    return surf
        except Exception:
            continue
    return None


def _grid_sane(G, B):
    """Hermite ızgarası makul mü? Sınır noktalarının kutusunun çok dışına taşan ya da katlanan
    (komşu hücre normalleri ters) yüzey reddedilir. Böyle bir yüzey OCC'nin üçgenleyicisini
    sonsuz döngüye sokabiliyor (v0.24.1, bozuk twist ile görüldü)."""
    if not np.all(np.isfinite(G)):
        return False
    lo, hi = B.min(axis=0), B.max(axis=0)
    ext = float(np.max(hi - lo))
    pad = 0.75 * ext
    P = G.reshape(-1, 3)
    if np.any(P < lo - pad) or np.any(P > hi + pad):
        return False
    du = G[1:, :-1] - G[:-1, :-1]
    dv = G[:-1, 1:] - G[:-1, :-1]
    n = np.cross(du, dv)
    a = np.linalg.norm(n, axis=2)
    ok = a > 1e-9 * max(a.max(), 1e-300)
    nu = np.where(ok[..., None], n / np.maximum(a, 1e-300)[..., None], 0.0)
    for x, y, mx, my in ((nu[1:], nu[:-1], ok[1:], ok[:-1]),
                         (nu[:, 1:], nu[:, :-1], ok[:, 1:], ok[:, :-1])):
        d = np.einsum("ijk,ijk->ij", x, y)
        if np.any((d < 0.0) & mx & my):
            return False
    return True


TRI_SLIVER = 0.2          # eğriliğe göre seçilen tabanda yan kenar oranı bunun altındaysa şerit sayılır
TRI_BALANCE_TOL = 0.15     # şeritte: dengesi en iyiye bu kadar yakın kenarlar arasından eğrilikle seçilir


def _tri_to_quad(sd):
    """3 kenarlı yamayı, bir köşesi noktaya inmiş 4 kenarlıya çevirir (Hermite-Coons için).
    Taban: en eğri kenar (eğrilik eşitse en uzun); karşısındaki köşe tepe olur. Taban ve iki
    yan kenar döngü sırasıyla [taban, yan1, (tepe), yan2]."""
    def ends(side):
        return np.array(side[0]["p"][0]), np.array(side[-1]["p"][-1])

    def score(side):
        P = np.array([q for sg in side for q in sg["p"]], dtype=np.float64)
        a, b = P[0], P[-1]
        ch = b - a
        L = float(np.linalg.norm(ch))
        if L < 1e-12:
            return 0.0
        ch = ch / L
        dev = float(np.max(np.linalg.norm((P - a) - np.outer((P - a) @ ch, ch), axis=1)))
        return dev + 1e-6 * L
    def length(side):
        P = np.array([_bez(_np(_cubic(_np(sg["p"]))), float(t)) for sg in side
                      for t in np.linspace(0.0, 1.0, 17)])
        return float(np.sum(np.linalg.norm(np.diff(P, axis=0), axis=1)))
    # v0.43.0: iki yan kenar Coons'ta karşılıklı eşleşir. "En eğri kenar" kuralı ince uzun bir
    # şeritte (kullanıcı: tampon köşesi) uzun eğriyi taban yapıyordu: 2,5 cm'lik kenar 65 cm'lik
    # kenarla eşleşip yüzey katlanıyordu. Seçilen tabanda yan kenarlar çok dengesizse (şerit),
    # yan kenarları en dengeli yapan kenarlardan en eğrisi taban olur; değilse eski kural kalır.
    k = int(np.argmax([score(x) for x in sd]))
    L = [length(x) for x in sd]
    bal = [min(L[(i + 1) % 3], L[(i + 2) % 3]) / max(L[(i + 1) % 3], L[(i + 2) % 3], 1e-300)
           for i in range(3)]
    best = max(bal)
    if bal[k] < TRI_SLIVER and best > 2.0 * bal[k]:
        cand = [i for i in range(3) if bal[i] >= best - TRI_BALANCE_TOL]
        k = max(cand, key=lambda i: score(sd[i]))
    sd = sd[k:] + sd[:k]
    a0, b0 = ends(sd[0])
    a1, b1 = ends(sd[1])

    def gap(q):
        return min(np.linalg.norm(q - a0), np.linalg.norm(q - b0))
    apex = b1 if gap(b1) >= gap(a1) else a1                # tabanda olmayan köşe
    ap = tuple(map(float, apex))
    return [sd[0], sd[1], [{"p": [ap, ap, ap, ap]}], sd[2]]


def _has_pcurve(edge, face):
    """Kenarın yüz üzerinde parametrik eğrisi var mı? (düzlemde OCC kendisi hesaplar)"""
    try:
        c = _static(BRep_Tool, "CurveOnSurface")(edge, face, 0.0, 0.0)
    except Exception:
        return False
    return c is not None and not (hasattr(c, "IsNull") and c.IsNull())


def _edge_samples(edge):
    c = _BRepAdaptor_Curve(edge)
    u0, u1 = c.FirstParameter(), c.LastParameter()
    pts = []
    for k in range(EDGE_SAMPLES):
        p = c.Value(u0 + (u1 - u0) * k / (EDGE_SAMPLES - 1))
        pts.append((p.X(), p.Y(), p.Z()))
    return np.array(pts, dtype=np.float64)


def match_edges(shape, polys, tol):
    """Tamamı verilen eğri örneklerinin (polys) üzerinde kalan kenarları döndürür."""
    if not polys:
        return []
    A = np.vstack([p[:-1] for p in polys])
    B = np.vstack([p[1:] for p in polys])
    out = []
    for e in _shape_edges(shape):
        try:
            if _static(BRep_Tool, "Degenerated")(e):
                continue
            S = _edge_samples(e)
        except Exception:
            continue
        if _min_dist(S, A, B).max() <= tol:
            out.append(e)
    return out


def _edge_vertices(e):
    try:
        return [_static(TopExp, "FirstVertex")(e), _static(TopExp, "LastVertex")(e)]
    except Exception:
        return []


def feature_groups(edge_lists):
    """Ortak köşe paylaşan özellikleri aynı gruba toplar (birleşim-bul).
    edge_lists: her özellik için OCC kenar listesi. Grupların listesini döndürür."""
    n = len(edge_lists)
    verts = [[v for e in el for v in _edge_vertices(e)] for el in edge_lists]
    parent = list(range(n))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i in range(n):
        for j in range(i + 1, n):
            if find(i) == find(j):
                continue
            if any(a.IsSame(b) for a in verts[i] for b in verts[j]):
                parent[find(j)] = find(i)
    groups = {}
    for i in range(n):
        if edge_lists[i]:
            groups.setdefault(find(i), []).append(i)
    return sorted(groups.values(), key=lambda g: g[0])


# ---------------------------------------------------------------- köşe yaması pürüzsüzleştirme

CORNER_FILL = dict(degree=3, nbpts=20, nbiter=3, maxdeg=8, maxseg=12)
FILLET_PRECISE = (1e-3, 1e-5, 1e-6, 1e-5, 1e-6, 1e-5)  # Tang, Tesp, T2d, TApp3d, TolApp2d, Fleche


def _list_shapes(lst):
    """TopTools_ListOfShape'i Python listesine çevirir; OCP sürümüne göre farklı yollar dener."""
    out = []
    try:
        for x in lst:
            out.append(x)
        return out
    except Exception:
        out = []
    if _ListIter is not None:
        try:
            it = _ListIter(lst)
            while it.More():
                out.append(it.Value())
                it.Next()
            return out
        except Exception:
            out = []
    try:                                   # son çare: ilk / son eleman
        n = lst.Extent() if hasattr(lst, "Extent") else lst.Size()
        if n >= 1:
            out.append(lst.First())
        if n >= 2:
            out.append(lst.Last())
    except Exception:
        pass
    return out


def _list_size(lst):
    for name in ("Extent", "Size"):
        fn = getattr(lst, name, None)
        if fn is not None:
            try:
                return int(fn())
            except Exception:
                pass
    return len(_list_shapes(lst))


def _shape_faces(shape):
    out = []
    if _IndexedMap is not None:
        m = _IndexedMap()
        _static(TopExp, "MapShapes")(shape, TopAbs_FACE, m)
        for i in range(1, m.Extent() + 1):
            out.append(_FACE_CAST(m.FindKey(i)))
        return out
    exp = TopExp_Explorer(shape, TopAbs_FACE)
    while exp.More():
        f = _FACE_CAST(exp.Current())
        if not any(f.IsSame(x) for x in out):
            out.append(f)
        exp.Next()
    return out


def _vertex_point(v):
    p = _static(BRep_Tool, "Pnt")(_static(TopoDS, "Vertex")(v))
    return np.array([p.X(), p.Y(), p.Z()], dtype=np.float64)


def _face_center(face):
    pts = []
    exp = TopExp_Explorer(face, TopAbs_VERTEX)
    while exp.More():
        pts.append(_vertex_point(exp.Current()))
        exp.Next()
    return np.mean(pts, axis=0) if pts else None


_FILLET_MODE = {"fast": False}   # önizlemede hızlı (Polynomial) fillet
_FAIL = {"why": "", "detail": ""}   # son fillet başarısızlığının nedeni (kullanıcıya gösterilir)

FAIL_TEXT = {
    "no_match": "kenar gövdede bulunamadı",
    "not_two_face": "kenar iki yüzün birleştiği yerde değil (gövde kapalı katı mı?)",
    "build": "çekirdek bu ölçüyle hesaplayamadı · ölçüyü küçült",
    "invalid": "sonuç bozuk geometri üretti (köşede yarıçap sığmıyor) · ölçüyü küçült",
}


def fail_reason(default="hesaplanamadı"):
    why = _FAIL["why"]
    if why.startswith("hata:"):
        return why
    txt = FAIL_TEXT.get(why, default)
    det = _FAIL.get("detail") or ""
    if why == "build" and det:
        txt = f"{det} · ölçüyü küçült"
    return txt


def fillet_accept(base, out):
    """OCC köşe birleşimlerinde 'başarılı' deyip bozuk gövde döndürebilir (FORGE notu).
    Taban geçerliyken sonuç geçersizse reddet. Hızlı önizlemede ağır kontrol atlanır."""
    if out is None:
        return False
    if _FILLET_MODE["fast"] or _BRepCheck_Analyzer is None:
        return True
    try:
        if not _BRepCheck_Analyzer(out, True).IsValid():
            return not _BRepCheck_Analyzer(base, True).IsValid()
    except Exception:
        pass
    return True


def two_face_filter(shape):
    """Sadece tam iki yüz arasındaki kenarlar fillet'lenebilir (açık/dejenere kenar elenir)."""
    if _DataMapAnc is None:
        return lambda e: True
    anc = _DataMapAnc()
    try:
        _static(TopExp, "MapShapesAndAncestors")(shape, TopAbs_EDGE, TopAbs_FACE, anc)
    except Exception:
        return lambda e: True

    def ok(e):
        try:
            if not anc.Contains(e):
                return False
            lst = anc.FindFromKey(e)
            n = _list_size(lst)
            if n < 2:
                return False                   # açık (serbest) kenar
            faces = _list_shapes(lst)
            uniq = []
            for f in faces:
                if not any(f.IsSame(x) for x in uniq):
                    uniq.append(f)
            if len(faces) >= 2 and len(uniq) < 2:
                return False                   # dikiş kenarı (aynı yüz iki kez)
            return n == 2 or len(uniq) == 2
        except Exception:
            return True                         # emin değilsek çekirdeğe bırak
    return ok


def _new_fillet(shape, precise):
    mk = _MakeFillet(shape)
    if _FILLET_MODE["fast"] and _ChFi3d_FilletShape is not None:
        try:
            mk.SetFilletShape(_ChFi3d_FilletShape.ChFi3d_Polynomial)
        except Exception:
            pass
    if precise and not _FILLET_MODE["fast"]:
        try:
            mk.SetParams(*FILLET_PRECISE)
        except Exception:
            pass
    return mk


def _corner_candidates(mk, before, after, edges_r):
    """Fillet işleminin ürettiği köşe yamaları: ne özgün yüzlerden ne de kenar şeritlerinden
    gelen, en az iki fillet kenarının buluştuğu bir köşenin yakınındaki yüzler.
    (yüzler, köşe sayısı, en büyük yarıçap) döndürür."""
    vs, cnt, rmax = [], [], []
    for e, r in edges_r:
        for v in _edge_vertices(e):
            k = next((j for j, w in enumerate(vs) if w.IsSame(v)), None)
            if k is None:
                vs.append(v)
                cnt.append(0)
                rmax.append(0.0)
                k = len(vs) - 1
            cnt[k] += 1
            rmax[k] = max(rmax[k], r)
    hubs = [(_vertex_point(v), r) for v, c, r in zip(vs, cnt, rmax) if c >= 2]
    if not hubs:
        return [], 0, 0.0
    known = []
    for f in _shape_faces(before):
        try:
            if mk.IsDeleted(f):
                continue
        except Exception:
            pass
        try:
            mods = _list_shapes(mk.Modified(f))
        except Exception:
            mods = []
        known += mods if mods else [f]
    for e, _ in edges_r:
        try:
            known += _list_shapes(mk.Generated(e))
        except Exception:
            pass
    out = []
    for f in _shape_faces(after):
        if any(f.IsSame(k) for k in known):
            continue
        c = _face_center(f)
        if c is not None and any(np.linalg.norm(c - h) <= 2.5 * r for h, r in hubs):
            out.append(f)
    return out, len(hubs), max(r for _, r in hubs)


def _refill_face(face, anc):
    """Yüzü, kenarlarından komşu yüzlere TEĞET (G1) minimum enerjili bir dolguyla
    yeniden kurar. (yeni yüz, sapma) | None."""
    p = CORNER_FILL
    filler = BRepOffsetAPI_MakeFilling(p["degree"], p["nbpts"], p["nbiter"], False,
                                       1e-6, 1e-5, 1e-3, 0.1, p["maxdeg"], p["maxseg"])
    degen = _static(BRep_Tool, "Degenerated")
    seen, n = [], 0
    exp = TopExp_Explorer(face, TopAbs_EDGE)
    while exp.More():
        e = _EDGE_CAST(exp.Current())
        exp.Next()
        if any(e.IsSame(x) for x in seen):
            continue
        seen.append(e)
        if degen(e):
            continue
        support = None
        try:
            for f2 in _list_shapes(anc.FindFromKey(e)):
                if not f2.IsSame(face):
                    support = _FACE_CAST(f2)
                    break
        except Exception:
            support = None
        if support is not None:
            filler.Add(e, support, _GeomAbs_G1, True)
        else:
            filler.Add(e, GeomAbs_C0, True)
        n += 1
    if n < 2:
        return None
    filler.Build()
    if not filler.IsDone():
        return None
    exp2 = TopExp_Explorer(filler.Shape(), TopAbs_FACE)
    if not exp2.More():
        return None
    err = 0.0
    try:
        err = float(filler.G0Error())
    except Exception:
        pass
    return _FACE_CAST(exp2.Current()), err


def _smooth_corners(before, mk, after, edges_r):
    """OCC'nin köşe yamalarını G1 dolguyla değiştirir. (gövde, değiştirilen yama sayısı).
    Herhangi bir adım başarısız olursa OCC'nin sonucu aynen döner."""
    if None in (_DataMapAnc, _GeomAbs_G1):
        return after, 0
    try:
        if after.ShapeType() != TopAbs_SOLID:
            return after, 0
        corners, n_hubs, rmax = _corner_candidates(mk, before, after, edges_r)
        if not corners or len(corners) > 2 * n_hubs:
            return after, 0
        anc = _DataMapAnc()
        _static(TopExp, "MapShapesAndAncestors")(after, TopAbs_EDGE, TopAbs_FACE, anc)
        new_faces, err = [], 0.0
        for f in corners:
            r = _refill_face(f, anc)
            if r is None:
                return after, 0
            new_faces.append(r[0])
            err = max(err, r[1])
        if err > 0.02 * rmax:
            return after, 0
        rest = [f for f in _shape_faces(after) if not any(f.IsSame(c) for c in corners)]
        sew = BRepBuilderAPI_Sewing(min(max(1e-5, 4.0 * err), 1e-2))
        for f in rest + new_faces:
            sew.Add(f)
        sew.Perform()
        if sew.NbFreeEdges() > 0:
            return after, 0
        solid, _ = shell_to_solid(sew.SewedShape())
        if solid is None:
            return after, 0
        return solid, len(corners)
    except Exception:
        return after, 0


def _build_once(cur, kind, sel, feats, polys, tol, precise, smooth, stats):
    try:
        mk = _new_fillet(cur, precise) if kind == "FILLET" else _MakeChamfer(cur)
        added = []
        okf = two_face_filter(cur)
        n_match = n_bad = 0
        for i in sel:
            r = float(feats[i]["size"])
            for e in match_edges(cur, polys[i], tol):
                n_match += 1
                if not okf(e):
                    n_bad += 1
                    continue
                if kind == "FILLET":
                    try:
                        if mk.Contour(e) != 0:
                            continue   # aynı teğet zincirde zaten var
                    except Exception:
                        pass
                mk.Add(r, e)
                added.append((e, r))
        if not added:
            _FAIL["why"] = "no_match" if n_match == 0 else "not_two_face"
            return None
        try:
            mk.Build()
        except Exception:
            pass
        if not mk.IsDone():
            _FAIL["why"] = "build"
            if kind == "FILLET":
                _FAIL["detail"] = _fillet_status(mk)
                _FAIL["stripe"] = _FAIL["detail"]
            return None
        out = mk.Shape()
        if not fillet_accept(cur, out):
            # v0.25.13: OCC sonucu hesaplayıp küçük topoloji / tolerans kusuruyla bırakmış
            # olabilir: ShapeFix ile bir kez onarılır, geçerliyse kabul edilir
            healed, ok = heal_if_invalid(out)
            if ok:
                a0, a1 = area(out), area(healed)
                ok = a0 is not None and a1 is not None and abs(a1 - a0) <= 0.01 * abs(a0)
            if not ok:
                _FAIL["why"] = "invalid"
                return None
            out = healed
        if kind == "FILLET" and smooth and len(added) > 1:
            out, n = _smooth_corners(cur, mk, out, added)
            if stats is not None:
                stats["corners"] = stats.get("corners", 0) + n
        return out
    except Exception as ex:
        _FAIL["why"] = f"hata: {ex}"
        return None


def _try_apply(shape, idxs, feats, polys, tol, smooth=False, stats=None):
    """Verilen özellikleri tek işlemde uygular (önce fillet'ler, sonra pahlar).
    Fillet önce hassas toleranslarla, olmazsa varsayılanla denenir.
    Başarılıysa yeni gövde, değilse None."""
    cur = shape
    for kind in ("FILLET", "CHAMFER"):
        sel = [i for i in idxs if feats[i]["kind"] == kind and feats[i]["size"] > 1e-9]
        if not sel:
            continue
        out = None
        _FAIL["detail"] = ""
        _FAIL["stripe"] = ""
        for precise in ((True, False) if kind == "FILLET" else (False,)):
            out = _build_once(cur, kind, sel, feats, polys, tol, precise, smooth, stats)
            if out is not None:
                break
        if out is None:
            # v0.25.13: aynı düzlemde / yüzeyde parçalı yüzler (ör. kapağı bölen çizgiler)
            # fillet'in ilerlediği kenarda ek köşeler yaratır; birleştirilip bir kez daha denenir
            merged = unify_faces(cur)
            if merged is not cur:
                why, detail = _FAIL["why"], _FAIL.get("detail", "")
                for precise in ((True, False) if kind == "FILLET" else (False,)):
                    out = _build_once(merged, kind, sel, feats, polys, tol, precise, smooth,
                                      stats)
                    if out is not None:
                        break
                if out is None:
                    _FAIL["why"], _FAIL["detail"] = why, detail
        if out is None:
            if kind == "FILLET":
                r = max(float(feats[i]["size"]) for i in sel)
                ts = tight_spot([e for i in sel for e in match_edges(cur, polys[i], tol)])
                if ts is not None and ts[0] < r:
                    x, y, z = ts[1]
                    _FAIL["why"] = "build"
                    _FAIL["detail"] = (f"kenar eğrisi ({x:.3g}, {y:.3g}, {z:.3g}) civarında "
                                       f"{ts[0]:.3g} yarıçapa daralıyor (fillet {r:.3g})")
                    if ts[0] < 0.05 * r:
                        _FAIL["detail"] += " · eğri orada neredeyse köşe yapıyor: o noktanın " \
                                           "tutamaçları çok kısa olabilir"
            return None
        cur = out
    return cur


def unify_faces(shape):
    """Aynı geometrik yüzeydeki (ör. eş düzlemli) komşu yüzleri birleştirir; kenarlara
    dokunmaz (kenar eşleşmeleri bozulmasın). Yüz sayısı azalmadıysa aynı nesne döner."""
    if _Unify is None:
        return shape
    try:
        u = _Unify(shape, False, True, False)
        u.Build()
        out = u.Shape()
        if out is None or out.IsNull():
            return shape
        if len(_shape_faces(out)) >= len(_shape_faces(shape)):
            return shape
        if _BRepCheck_Analyzer is not None and not _BRepCheck_Analyzer(out, True).IsValid():
            return shape
        return out
    except Exception:
        return shape


_STRIPE_TEXT = {
    "WalkingFailure": "fillet yüzeyi kenar boyunca ilerleyemedi (dar ya da çok eğri bölge)",
    "StartsolFailure": "fillet için başlangıç çözümü bulunamadı",
    "TwistedSurface": "fillet yüzeyi bükülüyor (yarıçap yüzey eğriliğinden büyük)",
    "Error": "",
}


def tight_spot(edges, n=400):
    """Kenarlarda en küçük eğrilik yarıçapı ve yeri (|C'×C''| / |C'|³, yoğun örnek; uçlara
    yakın kısa tutamaçların yarattığı sivri bölgeler de yakalanır). (yarıçap, nokta) | None.
    Fillet yarıçapı bundan büyükse (içbükey yanda) sığmaz."""
    if _BRepAdaptor_Curve is None:
        return None
    from OCP.gp import gp_Pnt, gp_Vec
    best = None
    for e in edges:
        try:
            c = _BRepAdaptor_Curve(e)
            u0, u1 = c.FirstParameter(), c.LastParameter()
            p, d1, d2 = gp_Pnt(), gp_Vec(), gp_Vec()
            for k in range(n + 1):
                u = u0 + (u1 - u0) * (0.5 * (1 - math.cos(math.pi * k / n)))  # uçlarda sık
                c.D2(u, p, d1, d2)
                v1 = np.array([d1.X(), d1.Y(), d1.Z()])
                v2 = np.array([d2.X(), d2.Y(), d2.Z()])
                sp = float(np.linalg.norm(v1))
                if sp < 1e-12:
                    continue
                kap = float(np.linalg.norm(np.cross(v1, v2))) / sp ** 3
                if kap > 1e-12 and (best is None or 1.0 / kap < best[0]):
                    best = (1.0 / kap, np.array([p.X(), p.Y(), p.Z()]))
        except Exception:
            continue
    return best


def _fillet_status(mk):
    """OCC fillet başarısızlığının ayrıntısı (kullanıcıya gösterilir)."""
    try:
        for ic in range(1, mk.NbContours() + 1):
            st = str(mk.StripeStatus(ic)).split(".")[-1].replace("ChFiDS_", "")
            if st != "Ok":
                txt = _STRIPE_TEXT.get(st, st)
                return txt
    except Exception:
        pass
    return ""


# ---------------------------------------------------------------- başarısızlık teşhisi (v0.26.0)
# Fillet / pah / boolean yapılamayınca sebebin KAYNAĞI söylenir (kullanıcı isteği: "model mi,
# çekirdek mi, geometrik olarak mı imkânsız?"):
#   MODEL  : model / tel kafes / seçim kaynaklı — kullanıcı düzeltebilir
#   GEO    : geometrik olarak mümkün değil — ölçü bu geometriye sığmıyor, hiçbir çekirdek yapamaz
#   SIZE   : küçük ölçüyle oluyor, istenen ölçüyle olmuyor (sınır ölçü verilir)
#   KERNEL : geometri izin veriyor görünüyor, OCC çekirdeği çözemedi (Parasolid / ACIS gibi
#            ticari çekirdekler çoğu zaman yapar)

SOURCE_TEXT = {"MODEL": "Model kaynaklı", "GEO": "Geometrik olarak mümkün değil",
               "SIZE": "Ölçü sınırı", "KERNEL": "Çekirdek sınırı (OCC)"}
_FaceClassifier = _optional("OCP.BRepClass", "BRepClass_FaceClassifier")
_gp_Pnt2d = _optional("OCP.gp", "gp_Pnt2d")
_DIAG_CACHE = {}          # anahtar -> (kaynak, metin): aynı durum her hesapta yeniden ölçülmez
DIAG_SAMPLES = 9          # kenar başına örnek
DIAG_TANGENT_DEG = 3.0    # iki yüz normali arasındaki açı bundan küçükse kenar "teğet"
DIAG_KNIFE_DEG = 177.0    # bundan büyükse yüzler üst üste katlanıyor (bıçak sırtı)


def diag_text(src, text):
    return f"{SOURCE_TEXT.get(src, src)}: {text}"


def _p3(p):
    return f"({p[0]:.3g}, {p[1]:.3g}, {p[2]:.3g})"


def _is_valid(shape):
    if _BRepCheck_Analyzer is None:
        return True
    try:
        return bool(_BRepCheck_Analyzer(shape, True).IsValid())
    except Exception:
        return True


def _edge_faces(anc, e):
    try:
        if not anc.Contains(e):
            return []
        out = []
        for f in _list_shapes(anc.FindFromKey(e)):
            if not any(f.IsSame(x) for x in out):
                out.append(f)
        return [_FACE_CAST(f) for f in out]
    except Exception:
        return []


def _in_face(face, sa, q, tol=1e-6):
    """q noktasının yüze izdüşümü yüzün içinde mi (sınır dahil)?"""
    try:
        uv = sa.ValueOfUV(gp_Pnt(*map(float, q)), 1e-4)
        st = _FaceClassifier(face, _gp_Pnt2d(uv.X(), uv.Y()), tol).State()
        return st != _TopAbs_OUT
    except Exception:
        return True                          # emin değilsek engel sayma


def _room(face, sa, p, u, need):
    """Kenar noktası p'den yüz içine u yönünde ne kadar yer var (need'e kadar)."""
    if _in_face(face, sa, p + u * need):
        return need
    lo, hi = 0.0, need
    for _ in range(10):
        mid = 0.5 * (lo + hi)
        if _in_face(face, sa, p + u * mid):
            lo = mid
        else:
            hi = mid
    return lo


def _curvature(e, n=200):
    """Kenar eğrisinin en küçük eğrilik yarıçapı, yeri ve eğrilik merkezi yönü."""
    best = None
    try:
        c = _BRepAdaptor_Curve(e)
        u0, u1 = c.FirstParameter(), c.LastParameter()
        p, d1, d2 = gp_Pnt(), _gp_Vec(), _gp_Vec()
        for k in range(n + 1):
            u = u0 + (u1 - u0) * (0.5 * (1 - math.cos(math.pi * k / n)))
            c.D2(u, p, d1, d2)
            v1 = np.array([d1.X(), d1.Y(), d1.Z()])
            v2 = np.array([d2.X(), d2.Y(), d2.Z()])
            sp = float(np.linalg.norm(v1))
            if sp < 1e-12:
                continue
            kv = np.cross(np.cross(v1, v2), v1) / sp ** 4     # merkeze doğru eğrilik vektörü
            kap = float(np.linalg.norm(kv))
            if kap > 1e-12 and (best is None or 1.0 / kap < best[0]):
                best = (1.0 / kap, np.array([p.X(), p.Y(), p.Z()]), kv / kap)
    except Exception:
        return None
    return best


def probe_edges(shape, edges, kind, r):
    """Ucuz geometri ölçümü (OCC fillet kurmadan). Bulgular:
    [(kaynak, kod, metin, ağırlık)] ve özet {"ang": (min, max), "room": en dar oran, ...}."""
    found, info = [], {"ang": [], "ratio": 1.0, "ratio_at": None, "rmax": None, "n": len(edges)}
    if None in (_DataMapAnc, _ShapeAnalysis_Surface, _BRepGProp_Face, _gp_Vec,
                _BRepAdaptor_Curve, _FaceClassifier, _gp_Pnt2d):
        return found, info
    anc = _DataMapAnc()
    try:
        _static(TopExp, "MapShapesAndAncestors")(shape, TopAbs_EDGE, TopAbs_FACE, anc)
    except Exception:
        return found, info
    solid = _first_solid(shape)
    clf = None
    if solid is not None and _SolidClassifier is not None:
        try:
            clf = _SolidClassifier(solid)
        except Exception:
            clf = None
    surf_tool = _static(BRep_Tool, "Surface")
    open_edges, tangent, knife, folded, part_tan = [], [], [], [], []
    seen_faces = []
    for e in edges[:60]:
        faces = _edge_faces(anc, e)
        if len(faces) < 2:
            open_edges.append(_edge_samples(e)[EDGE_SAMPLES // 2])
            continue
        f1, f2 = faces[0], faces[1]
        for f in (f1, f2):
            if not any(f.IsSame(x) for x in seen_faces):
                seen_faces.append(f)
                if face_folded(f):
                    folded.append(_face_center(f))
        try:
            gp1, gp2 = _BRepGProp_Face(f1), _BRepGProp_Face(f2)
            sa1, sa2 = _ShapeAnalysis_Surface(surf_tool(f1)), _ShapeAnalysis_Surface(surf_tool(f2))
            c = _BRepAdaptor_Curve(e)
            u0, u1 = c.FirstParameter(), c.LastParameter()
        except Exception:
            continue
        angs, sign, n_tan, centers = [], None, 0, []
        try:
            L = _edge_length(e)
        except Exception:
            L = 0.0
        short = []                         # yeri yetmeyen örnekler (kenar uçlarından uzakta)
        for k in range(DIAG_SAMPLES):
            frac = 0.06 + 0.88 * k / (DIAG_SAMPLES - 1)
            try:
                P, D = gp_Pnt(), _gp_Vec()
                c.D1(u0 + (u1 - u0) * frac, P, D)
                t = np.array([D.X(), D.Y(), D.Z()])
                if np.linalg.norm(t) < 1e-12:
                    continue
                t /= np.linalg.norm(t)
                p = np.array([P.X(), P.Y(), P.Z()])
                ns = []
                for gpf, sa in ((gp1, sa1), (gp2, sa2)):
                    uv = sa.ValueOfUV(P, 1e-3)
                    Q, N = gp_Pnt(), _gp_Vec()
                    gpf.Normal(uv.X(), uv.Y(), Q, N)
                    nv = np.array([N.X(), N.Y(), N.Z()])
                    ns.append(nv / np.linalg.norm(nv))
            except Exception:
                continue
            n1, n2 = ns
            ang = math.degrees(math.acos(float(np.clip(n1 @ n2, -1.0, 1.0))))
            angs.append(ang)
            if ang < DIAG_TANGENT_DEG:
                n_tan += 1
                continue
            if ang > DIAG_KNIFE_DEG:
                knife.append(p)
                continue
            b = n1 + n2
            b /= np.linalg.norm(b)
            if sign is None:
                sign = 1.0
                if clf is not None and _TopAbs_IN is not None:
                    try:
                        clf.Perform(gp_Pnt(*map(float, p + b * max(1e-4, 0.05 * r))), 1e-7)
                        if clf.State() == _TopAbs_IN:
                            sign = -1.0            # içbükey kenar
                    except Exception:
                        pass
            half = math.radians(ang) / 2.0
            need = r * math.tan(half) if kind == "FILLET" else r
            centers.append((p, -sign * b))
            # Kenar ucuna yakın örnekte yüz sınırı doğal olarak yakındır (köşe; zincir sonraki
            # kenarla sürer): yer ölçümü uçlardan 1.5 pay uzakta yapılır — ama kenarın orta
            # yarısı her zaman ölçülür (pay kenardan uzunsa hiçbir örnek kalmıyordu)
            if min(frac, 1.0 - frac) * L < min(1.5 * need, 0.25 * L):
                continue
            for n, face, sa in ((n1, f1, sa1), (n2, f2, sa2)):
                u = np.cross(t, n)
                if np.linalg.norm(u) < 1e-12:
                    continue
                u /= np.linalg.norm(u)
                if np.dot(u, b) * sign > 0:
                    u = -u
                have = _room(face, sa, p, u, need)
                ratio = have / need if need > 1e-12 else 1.0
                if ratio < 0.98:
                    k_r = (have / math.tan(half)) if kind == "FILLET" else have
                    short.append((ratio, p, k_r))
        if len(short) >= 2:                # tek noktalık açık yanlış alarm olabilir
            ratio, p_at, k_r = min(short, key=lambda x: x[0])
            if ratio < info["ratio"]:
                info["ratio"], info["ratio_at"], info["rmax"] = ratio, p_at, k_r
        if angs:
            info["ang"] += angs
            if n_tan >= max(1, int(0.7 * len(angs))):
                tangent.append((_edge_samples(e)[EDGE_SAMPLES // 2], min(angs)))
            elif n_tan:
                part_tan.append((_edge_samples(e)[EDGE_SAMPLES // 2], min(angs)))
        if kind == "FILLET" and centers:
            cv = _curvature(e)
            if cv is not None and cv[0] < r:
                rho, at, kdir = cv
                cdir = min(centers, key=lambda pc: np.linalg.norm(pc[0] - at))[1]
                if rho < 0.05 * r:
                    found.append(("MODEL", "cusp",
                                  f"kenar eğrisi {_p3(at)} civarında {rho:.3g} yarıçapa "
                                  f"daralıyor (fillet {r:.3g}) · eğri orada neredeyse köşe "
                                  "yapıyor: o noktanın tutamaçları çok kısa olabilir", 3))
                elif float(np.dot(kdir, cdir)) > 0.2:
                    found.append(("GEO", "curv",
                                  f"kenar eğrisi {_p3(at)} civarında {rho:.3g} yarıçapla "
                                  f"kıvrılıyor; {r:.3g} fillet o iç kavise sığmaz · en fazla "
                                  f"≈{0.9 * rho:.3g}", 2))
    if open_edges:
        found.append(("MODEL", "open",
                      f"{len(open_edges)} kenar iki yüzün buluştuğu yerde değil (açık kenar, "
                      f"ör. {_p3(open_edges[0])}): gövdede boşluk var, yüzeyleri tamamla", 3))
    if folded:
        found.append(("MODEL", "fold",
                      f"kenara komşu yüzey kendi üzerine katlanıyor ({_p3(folded[0])} "
                      "civarı): tel kafeste karşılıklı kenar parçaları birbirini tutmuyor", 3))
    if knife:
        found.append(("MODEL", "knife",
                      f"iki yüz {_p3(knife[0])} civarında neredeyse üst üste katlanıyor "
                      "(bıçak sırtı, açı ≈180°): orada yuvarlanacak hacim yok", 3))
    if tangent:
        found.append(("MODEL", "tangent",
                      f"{len(tangent)} kenarda iki yan yüz teğet (açı ≈{tangent[0][1]:.1f}°, "
                      f"ör. {_p3(tangent[0][0])}): yuvarlanacak köşe yok, bu kenarları "
                      "seçimden çıkar", 2))
    if part_tan:
        found.append(("GEO", "fade",
                      f"kenar boyunca yüzler {_p3(part_tan[0][0])} civarında teğetleşiyor "
                      f"(açı {part_tan[0][1]:.1f}°'ye iniyor): sabit ölçülü fillet orada sıfır "
                      "genişliğe iner, çoğu çekirdek bunu kuramaz · kenarı o noktaya kadar böl",
                      1))
    if info["ratio"] < 0.98 and info["ratio_at"] is not None:
        rm = info["rmax"] or 0.0
        found.append(("GEO", "room",
                      f"{r:.3g} için kenarın yanındaki yüzde yer yok: {_p3(info['ratio_at'])} "
                      f"civarında gereken payın yalnızca %{info['ratio'] * 100:.0f}'i var · "
                      f"en fazla ≈{0.95 * rm:.3g}", 2))
    return found, info


def _try_edges(shape, edges, kind, r):
    """Kenar kümesini tek işlemde dene; başarılıysa True."""
    try:
        mk = _new_fillet(shape, False) if kind == "FILLET" else _MakeChamfer(shape)
        okf = two_face_filter(shape)
        n = 0
        for e in edges:
            if not okf(e):
                continue
            if kind == "FILLET":
                try:
                    if mk.Contour(e) != 0:
                        continue           # aynı teğet zincirde zaten var
                except Exception:
                    pass
            mk.Add(float(r), e)
            n += 1
        if not n:
            return False
        mk.Build()
        return bool(mk.IsDone()) and fillet_accept(shape, mk.Shape())
    except Exception:
        return False


def _diag_key(shape, edges, kind, r, deep, hint=""):
    try:
        mids = tuple(tuple(np.round(_edge_samples(e)[EDGE_SAMPLES // 2], 5)) for e in edges)
        return (kind, round(float(r), 9), mids, len(_shape_faces(shape)),
                round(area(shape) or 0.0, 6), deep, hint)
    except Exception:
        return None


def diagnose(shape, edges, kind, r, stripe="", deep=False, budget=40.0, hint=""):
    """Fillet / pah başarısızlığının kaynağını ve açıklamasını verir: (kaynak, metin).
    Önce ucuz ölçümler (açık kenar, katlanma, teğet yüzler, yer, eğrilik); hiçbiri engel
    değilse küçük ölçüyle bir deneme yapılır. deep=True: sınır ölçü aranır, kenarlar tek tek
    denenir (panelde "Ayrıntılı teşhis")."""
    import time
    if not edges:
        return "MODEL", ("seçili kenarlar gövdede bulunamadı (tel kafes değişmiş ya da kenar "
                         "önceki bir işlemle yok olmuş olabilir) · kenarları yeniden seç")
    key = _diag_key(shape, edges, kind, r, deep, hint)
    if key is not None:
        # aynı durumun AYRINTILI teşhisi varsa normal hesap da onu gösterir (panelde
        # 'Ayrıntılı teşhis'ten sonraki ilk canlı güncelleme sonucu silmesin)
        deep_key = key[:-2] + (True, hint)
        if deep_key in _DIAG_CACHE:
            return _DIAG_CACHE[deep_key]
        if key in _DIAG_CACHE:
            return _DIAG_CACHE[key]
    t0 = time.perf_counter()
    res = _diagnose(shape, edges, kind, r, stripe, deep, budget, t0, hint)
    if key is not None:
        if len(_DIAG_CACHE) > 64:
            _DIAG_CACHE.clear()
        _DIAG_CACHE[key] = res
    return res


def _diagnose(shape, edges, kind, r, stripe, deep, budget, t0, hint=""):
    import time
    name = "fillet" if kind == "FILLET" else "pah"
    if not _is_valid(shape):
        return "MODEL", ("gövdenin kendisi geçersiz geometri içeriyor (kendini kesen ya da "
                         "katlanan yüz, açık dikiş): önce gövdeyi düzelt · görünümdeki UYARI "
                         "satırlarına ve yüzey durumlarına bak")
    found, info = probe_edges(shape, edges, kind, r)

    def top(src):
        hits = sorted((f for f in found if f[0] == src), key=lambda f: -f[3])
        if not hits:
            return None
        txt = hits[0][2]
        if len(hits) > 1:
            txt += f" (+{len(hits) - 1} bulgu daha)"
        return txt

    model = top("MODEL")
    if model:
        return "MODEL", model           # model kusurları kesin engeldir; önce onlar düzelir
    geo = top("GEO")
    ang = info["ang"]
    facts = []
    if ang:
        facts.append(f"kenar açıları {min(ang):.0f}–{max(ang):.0f}°")
    if not geo:
        facts.append(f"yanlarda yer var (en dar %{min(100, info['ratio'] * 100):.0f})")
    fact = ", ".join(facts)
    chain = ""
    if len(edges) > 1:
        chain = f" · {len(edges)} kenar tek teğet zincir olarak birlikte hesaplanıyor"
    stripe_txt = f" ({stripe})" if stripe else ""
    tip = ("Parasolid / ACIS çekirdekli programlar (Inventor, SolidWorks) bunu çoğu zaman "
           "yapar · dene: Köşe modunu değiştir, işlem sırasını değiştir ya da Profil "
           "Süpürme ile oy")
    if hint:
        tip = hint + " · " + tip
    small = r * 0.1
    small_ok = time.perf_counter() - t0 < budget and _try_edges(shape, edges, kind, small)
    if geo:
        if small_ok:
            return "GEO", geo
        return "KERNEL", (f"{name} {small:.3g} gibi küçük bir ölçüyle bile kurulamıyor"
                          f"{stripe_txt}: asıl engel ölçü değil, OCC bu yüzey birleşiminde "
                          f"{name} yüzeyini kuramıyor{chain} · ayrıca: {geo} · "
                          + tip)
    if small_ok:
        if not deep:
            return "SIZE", (f"{small:.3g} ile yapılabiliyor, {r:.3g} ile olmuyor; ölçülen "
                            f"geometride engel görünmüyor ({fact}) · ölçüyü küçült ya da sınır "
                            "ölçü için 'Ayrıntılı teşhis'")
        lo, hi = small, r
        for _ in range(4):
            if time.perf_counter() - t0 > budget:
                break
            mid = math.sqrt(lo * hi)
            if _try_edges(shape, edges, kind, mid):
                lo = mid
            else:
                hi = mid
        return "SIZE", (f"en fazla ≈{lo:.3g} ile yapılabiliyor ({hi:.3g} ile olmuyor); "
                        f"ölçülen geometride engel görünmüyor ({fact}): sınırı çekirdek "
                        f"belirliyor olabilir{chain}")
    txt = (f"geometride engel bulunamadı ({fact}) ama {name} {small:.3g} gibi küçük bir "
           f"ölçüyle bile kurulamıyor{stripe_txt} — sorun ölçüde değil, OCC bu yüzey "
           f"birleşiminde {name} yüzeyini kuramıyor{chain}")
    if deep and len(edges) > 1 and time.perf_counter() - t0 < budget:
        bad, good = [], 0
        for e in edges[:24]:
            if time.perf_counter() - t0 > budget:
                break
            if _try_edges(shape, [e], kind, small):
                good += 1
            else:
                bad.append(_edge_samples(e)[EDGE_SAMPLES // 2])
        if bad and good:
            txt += (f" · tek tek: {good} kenar oluyor, {len(bad)} kenar olmuyor (ör. "
                    f"{_p3(bad[0])}) — sorunlu kenarları ayrı bir işleme al")
        elif good and not bad:
            txt += " · kenarlar tek tek oluyor, birlikte olmuyor: ortak köşelerde birleşim " \
                   "kurulamıyor — Köşe modunu 'Kenar kenar' yap"
    return "KERNEL", txt + " · " + tip


def boolean_failure(a, b, last_err):
    """safe_boolean başarısız: kaynağı söyleyen hata metni."""
    if not _is_valid(a):
        return diag_text("MODEL", "ana gövde geçersiz geometri içeriyor (kendini kesen / "
                                  "katlanan yüz); boolean bozuk girdiyle hesaplanamaz · önce "
                                  "gövdeyi düzelt")
    if not _is_valid(b):
        return diag_text("MODEL", "araç gövdesi geçersiz geometri içeriyor; aracı düzelt")
    return diag_text("KERNEL", f"iki girdi de geçerli ama boolean hesaplanamadı ({last_err}). "
                               "En sık sebep çakışık ya da teğet değen yüzeyler: aracı çok az "
                               "kaydır / büyüt (o zaman kaynak modeldir); sürerse çekirdek "
                               "sınırıdır")


def _apply_edgewise(shape, i, feats, polys, tol):
    """Bir özelliğin kenarlarını TEK TEK uygular: her adımda kalan ilk kenar yalnız başına
    fillet'lenir. Köşe yaması oluşmaz; sonraki fillet öncekinin yüzeyiyle kesişir."""
    kind = feats[i]["kind"]
    size = float(feats[i]["size"])
    if size <= 1e-9:
        return shape
    maker = _MakeFillet if kind == "FILLET" else _MakeChamfer
    cur = shape
    first = match_edges(cur, polys[i], tol)
    if not first:
        return None
    for _ in range(len(first) + 2):
        es = match_edges(cur, polys[i], tol)
        if not es:
            return cur
        nxt = None
        for precise in ((True, False) if kind == "FILLET" else (False,)):
            try:
                okf = two_face_filter(cur)
                cand = [e for e in es if okf(e)]
                if not cand:
                    return None
                mk = _new_fillet(cur, precise) if kind == "FILLET" else maker(cur)
                mk.Add(size, cand[0])
                mk.Build()
                if mk.IsDone() and fillet_accept(cur, mk.Shape()):
                    nxt = mk.Shape()
                    break
            except Exception:
                pass
        if nxt is None:
            return None
        cur = nxt
    return cur


def _edge_length(e):
    S = _edge_samples(e)
    return float(np.linalg.norm(np.diff(S, axis=0), axis=1).sum())


def radius_law(r, r_start, r_end, length, factor, max_frac=0.45):
    """Kenar boyunca (göreli parametre, yarıçap) noktaları. Uçta daha büyük bir komşu
    yarıçap varsa, kenarın yarıçapı o uca yaklaşırken yumuşakça ona yükselir.
    Sabit yarıçapsa None döndürür."""
    eps = 1e-9
    f0 = min(max_frac, factor * r_start / length) if r_start > r + eps and length > eps else 0.0
    f1 = min(max_frac, factor * r_end / length) if r_end > r + eps and length > eps else 0.0
    if f0 == 0.0 and f1 == 0.0:
        return None
    pts = [(0.0, r_start if f0 else r)]
    if f0:
        pts.append((f0, r))
    if f1:
        pts.append((1.0 - f1, r))
    pts.append((1.0, r_end if f1 else r))
    return pts


def _apply_transition(shape, g, feats, polys, tol, factor, smooth=False, stats=None):
    """Köşede farklı yarıçaplı fillet'ler buluşuyorsa küçük olanların yarıçapını köşeye
    yaklaştıkça en büyük yarıçapa yükseltir; köşede hepsi eşitlenir ve birlikte hesaplanır.
    (gövde | None, {özellik: köşede geçiş var mı}) döndürür."""
    if _Pnt2dArray is None or _gp_Pnt2d is None:
        return None, {}
    items = []
    okf = two_face_filter(shape)
    for i in g:
        if feats[i]["kind"] != "FILLET" or feats[i]["size"] <= 1e-9:
            continue
        for e in match_edges(shape, polys[i], tol):
            if okf(e):
                items.append((e, i, float(feats[i]["size"])))
    if not items:
        return None, {}
    # Her köşedeki en büyük yarıçap
    verts, vmax = [], []

    def vidx(v):
        for k, w in enumerate(verts):
            if w.IsSame(v):
                return k
        verts.append(v)
        vmax.append(0.0)
        return len(verts) - 1

    ends = []
    for e, i, r in items:
        vs = _edge_vertices(e)
        ks = [vidx(v) for v in vs]
        for k in ks:
            vmax[k] = max(vmax[k], r)
        ends.append((vs, ks))
    out = None
    for precise in (True, False):
        out, ramped, mk = _transition_once(shape, items, ends, vmax, factor, precise)
        if out is not None:
            break
    if out is None:
        return None, {}
    if smooth and len(items) > 1:
        out, n = _smooth_corners(shape, mk, out, [(e, r) for e, _, r in items])
        if stats is not None:
            stats["corners"] = stats.get("corners", 0) + n
    chamfers = [i for i in g if feats[i]["kind"] == "CHAMFER"]
    if chamfers:
        out = _try_apply(out, chamfers, feats, polys, tol)
        if out is None:
            return None, {}
    return out, ramped


def _transition_once(shape, items, ends, vmax, factor, precise):
    ramped = {}
    try:
        mk = _new_fillet(shape, precise)
        for (e, i, r), (vs, ks) in zip(items, ends):
            try:
                if mk.Contour(e) != 0:
                    continue
            except Exception:
                pass
            law = None
            if len(ks) == 2:
                law = radius_law(r, vmax[ks[0]], vmax[ks[1]], _edge_length(e), factor)
            if law is None:
                mk.Add(r, e)
                continue
            mk.Add(e)
            ic = mk.Contour(e)
            iinc = 1
            for j in range(1, mk.NbEdges(ic) + 1):
                if mk.Edge(ic, j).IsSame(e):
                    iinc = j
                    break
            # Fillet zinciri kenarın tersi yönünde kurulmuşsa yasayı çevir
            try:
                if mk.FirstVertex(ic).IsSame(vs[1]) and not vs[0].IsSame(vs[1]):
                    law = [(1.0 - u, rr) for u, rr in reversed(law)]
            except Exception:
                pass
            arr = _Pnt2dArray(1, len(law))
            for k, (u, rr) in enumerate(law):
                arr.SetValue(k + 1, _gp_Pnt2d(float(u), float(rr)))
            mk.SetRadius(arr, ic, iinc)
            ramped[i] = True
        mk.Build()
        if not mk.IsDone() or not fillet_accept(shape, mk.Shape()):
            return None, {}, None
        return mk.Shape(), ramped, mk
    except Exception:
        return None, {}, None


def apply_features(shape, feats, mirrors, tol, corner_mode="JOINT", factor=3.0,
                   smooth_corners=True, fast=False):
    """fast=True: önizleme için hızlı (Polynomial) fillet, ağır doğrulama yok."""
    _FILLET_MODE["fast"] = bool(fast)
    try:
        return _apply_features(shape, feats, mirrors, tol, corner_mode, factor,
                               smooth_corners)
    finally:
        _FILLET_MODE["fast"] = False


def _apply_features(shape, feats, mirrors, tol, corner_mode, factor, smooth_corners):
    """feats: [{"kind": "FILLET"|"CHAMFER", "size": float, "polys": [np(K,3)]}]

    Ortak köşesi olan bevel'ler tek işlemde birlikte hesaplanır (köşe birleşimi doğru
    çözülür); birbirine değmeyen gruplar ayrı işlemlerde uygulanır, sıra önemsizdir.
    Birlikte hesaplama başarısız olursa iki sıralı alternatif denenir.
    (shape, [(ok, bilgi)]) döndürür."""
    if None in (_BRepAdaptor_Curve, _MakeFillet, _MakeChamfer):
        raise CadError("Bu OCP sürümünde fillet desteği bulunamadı")
    n = len(feats)
    polys = []
    for f in feats:
        p = list(f["polys"]) + list(f.get("geo_polys", ()))
        for origin, normal in mirrors:
            p += [_reflect(q, origin, normal) for q in p]
        polys.append(p)
    results = [None] * n
    edge_lists = [match_edges(shape, polys[i], tol) for i in range(n)]
    for i in range(n):
        if not edge_lists[i]:
            results[i] = (False, "Hesaplanamadı: Model kaynaklı: gövdede eşleşen kenar yok "
                                 "(iki yüzeyin birleştiği kenar olmalı; tel kafes değişmiş ya da "
                                 "kenar önceki bir işlemle yok olmuş olabilir)")

    def sequential(shape, order, edgewise=False):
        cur, res = shape, {}
        for i in order:
            if edgewise:
                o = _apply_edgewise(cur, i, feats, polys, tol)
            else:
                o = _try_apply(cur, [i], feats, polys, tol, smooth_corners)
            if o is not None:
                cur = o
                res[i] = (True, "uygulandı")
            else:
                res[i] = (False, f"Hesaplanamadı: {fail_reason()}")
        return cur, res

    def corner_note(stats):
        n = stats.get("corners", 0)
        return f" · {n} köşe yaması pürüzsüzleştirildi" if n else ""

    def explain(base, i):
        """v0.26.0: başarısızlığın kaynağı (model / geometri / ölçü / çekirdek)."""
        try:
            if _FILLET_MODE["fast"]:
                raise RuntimeError("önizleme")
            src, txt = diagnose(base, match_edges(base, polys[i], tol), feats[i]["kind"],
                                float(feats[i]["size"]), stripe=_FAIL.get("stripe", ""),
                                deep=bool(feats[i].get("deep")))
            return f"Hesaplanamadı: {diag_text(src, txt)}"
        except Exception:
            return f"Hesaplanamadı: {fail_reason()}"

    def joint(shape, g):
        stats = {}
        o = _try_apply(shape, g, feats, polys, tol, smooth_corners, stats)
        if o is None:
            return shape, {i: (False, f"Hesaplanamadı: {fail_reason()}") for i in g}
        return o, {i: (True, "uygulandı · ortak köşe yamasıyla" + corner_note(stats))
                   for i in g}

    def transition(shape, g):
        stats = {}
        o, ramped = _apply_transition(shape, g, feats, polys, tol, factor, smooth_corners,
                                      stats)
        if o is None:
            return shape, {i: (False, "Geçişle hesaplanamadı") for i in g}
        note = corner_note(stats)
        return o, {i: (True, ("uygulandı · köşede yumuşak yarıçap geçişi" if ramped.get(i)
                              else "uygulandı") + note) for i in g}

    seq_orders = {
        "HISTORY": lambda g: sorted(g),
        "BIG_FIRST": lambda g: sorted(g, key=lambda i: -feats[i]["size"]),
        "SMALL_FIRST": lambda g: sorted(g, key=lambda i: feats[i]["size"]),
    }
    for g in feature_groups(edge_lists):
        base = shape
        if len(g) == 1:
            stats = {}
            if corner_mode == "EDGEWISE":
                out = _apply_edgewise(shape, g[0], feats, polys, tol)
                if out is None:
                    out = _try_apply(shape, g, feats, polys, tol)
            else:
                out = _try_apply(shape, g, feats, polys, tol, smooth_corners, stats)
            if out is not None:
                shape = out
                results[g[0]] = (True, "uygulandı" + corner_note(stats))
            else:
                results[g[0]] = (False, explain(base, g[0]))
            continue
        # Tercih edilen yöntem önce, diğerleri yedek olarak denenir
        attempts = []
        if corner_mode == "TRANSITION":
            attempts.append(("TRANS", None))
            attempts.append(("JOINT", None))
        elif corner_mode == "JOINT":
            attempts.append(("JOINT", None))
        elif corner_mode == "EDGEWISE":
            attempts.append(("EDGE", sorted(g)))
            attempts.append(("SEQ", sorted(g)))
        else:
            attempts.append(("SEQ", seq_orders.get(corner_mode, seq_orders["HISTORY"])(g)))
            attempts.append(("JOINT", None))
        for mode in ("HISTORY", "BIG_FIRST", "SMALL_FIRST"):
            order = seq_orders[mode](g)
            if all(a[1] != order for a in attempts):
                attempts.append(("SEQ", order))
        best = None
        for n_try, (kind, order) in enumerate(attempts):
            if kind == "TRANS":
                cur, res = transition(shape, g)
            elif kind == "JOINT":
                cur, res = joint(shape, g)
            else:
                cur, res = sequential(shape, order, edgewise=(kind == "EDGE"))
            score = sum(ok for ok, _ in res.values())
            if n_try > 0 and score:
                res = {i: (ok, (msg + " (yedek yöntemle)") if ok else msg)
                       for i, (ok, msg) in res.items()}
            if best is None or score > best[0]:
                best = (score, cur, res)
            if score == len(g):
                break
        _, shape, res = best
        for i, r in res.items():
            results[i] = r if r[0] else (False, explain(base, i))
    return shape, results


# ================================================================ üçgenleme

def _face_normals(face, tri):
    if _ToolTri is None:
        return None
    try:
        _static(_ToolTri, "ComputeNormals")(face, tri)
        if not tri.HasNormals():
            return None
        out = []
        for i in range(1, tri.NbNodes() + 1):
            n = tri.Normal(i)
            out.append((n.X(), n.Y(), n.Z()))
        return out
    except Exception:
        return None


def _tdir(n, trsf):
    try:
        d = gp_Dir(*n).Transformed(trsf)
        return (d.X(), d.Y(), d.Z())
    except Exception:
        return (0.0, 0.0, 0.0)   # dejenere nokta: fix_normals düzeltir


def _sub(a, b):
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def _cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


NORMAL_FIX_COS = math.cos(math.radians(35.0))


def fix_normals(verts, tris, normals):
    """Yüzey normali, o noktaya değen üçgenlerin ortalama yönünden çok sapıyorsa (sivri
    uçlar, dejenere noktalar) üçgen ortalamasını kullanır. Liste döndürür."""
    V = np.asarray(verts, dtype=np.float64)
    T = np.asarray(tris, dtype=np.int64)
    N = np.asarray(normals, dtype=np.float64)
    if len(T) == 0 or len(N) != len(V):
        return list(map(tuple, N))
    tn = np.cross(V[T[:, 1]] - V[T[:, 0]], V[T[:, 2]] - V[T[:, 0]])   # alanla ağırlıklı
    acc = np.zeros_like(V)
    for k in range(3):
        np.add.at(acc, T[:, k], tn)
    alen = np.linalg.norm(acc, axis=1)
    has = alen > 1e-20
    avg = np.zeros_like(V)
    avg[has] = acc[has] / alen[has, None]
    nlen = np.linalg.norm(N, axis=1)
    bad_n = ~np.isfinite(N).all(axis=1) | (nlen < 1e-9)
    Nn = np.where(bad_n[:, None], 0.0, N / np.where(nlen < 1e-9, 1.0, nlen)[:, None])
    dot = np.einsum("ij,ij->i", Nn, avg)
    replace = has & (bad_n | (dot < NORMAL_FIX_COS))
    Nn[replace] = avg[replace]
    return [tuple(map(float, n)) for n in Nn]


_ShapeFix_Shape = _optional("OCP.ShapeFix", "ShapeFix_Shape")
_BRepTools = _optional("OCP.BRepTools", "BRepTools")


def _mesh_face_alone(face, lin, ang):
    """Tek bir yüzü ayrıca üçgenlemeyi dener (önce aynı, sonra göreli sapmayla)."""
    for args in ((lin, False, ang, False), (0.01, True, ang, False)):
        try:
            BRepMesh_IncrementalMesh(face, *args)
            tri = _TRIANGULATION(face, TopLoc_Location())
            if tri is not None and tri.NbNodes() > 0:
                return True
        except Exception:
            pass
    return False


LAST_FAILED = 0   # son üçgenlemede görüntülenemeyen yüz sayısı
LAST_FACE_TRIS = []   # v0.30.0: son üçgenlemede yüz başına üçgen sayısı (yüz sırası)
LAST_FACE_PTS = []    # v0.30.0: yüz başına birbirinden uzak en çok 3 örnek nokta (üçgen merkezleri)


def _face_samples(fverts, ftris, n=3):
    """Yüzün içinden birbirinden uzak örnek noktalar: en büyük üçgenin merkezi, sonra
    seçilenlere en uzak üçgen merkezleri. Tek nokta yetmez: fillet yüzünün teğet kenarındaki
    üçgeni komşu düzleme 'yakın' görünür (v0.30.0 ölçümü)."""
    cents, areas = [], []
    step = max(1, len(ftris) // 400)
    for (a, b, c) in ftris[::step]:
        g = _cross(_sub(fverts[b], fverts[a]), _sub(fverts[c], fverts[a]))
        areas.append(g[0] * g[0] + g[1] * g[1] + g[2] * g[2])
        cents.append(tuple((fverts[a][k] + fverts[b][k] + fverts[c][k]) / 3.0 for k in range(3)))
    if not cents:
        return None
    out = [cents[max(range(len(cents)), key=lambda i: areas[i])]]
    while len(out) < min(n, len(cents)):
        def far(i):
            return min(sum((cents[i][k] - q[k]) ** 2 for k in range(3)) for q in out)
        j = max(range(len(cents)), key=far)
        if far(j) <= 0.0:
            break
        out.append(cents[j])
    return out


def tessellate(shape, lin_defl, ang_defl):
    """(verts, tris, normals) döndürür. Üçgenlenemeyen yüzler tek tek yeniden denenir;
    hiçbiri olmazsa gövde onarılıp baştan denenir."""
    try:
        return _tessellate(shape, lin_defl, ang_defl)
    except CadError as first:
        if _ShapeFix_Shape is None:
            raise
        try:
            if _BRepTools is not None:
                _static(_BRepTools, "Clean")(shape)
            sf = _ShapeFix_Shape(shape)
            sf.Perform()
            fixed = sf.Shape()
        except Exception:
            raise first
        try:
            return _tessellate(fixed, lin_defl, ang_defl)
        except CadError:
            raise first


def _tessellate(shape, lin_defl, ang_defl):
    BRepMesh_IncrementalMesh(shape, lin_defl, False, ang_defl, True)
    verts, tris, normals = [], [], []
    face_tris, face_pts = [], []
    n_faces = n_failed = 0
    have_normals = True
    exp = TopExp_Explorer(shape, TopAbs_FACE)
    while exp.More():
        face = _FACE_CAST(exp.Current())
        n_faces += 1
        loc = TopLoc_Location()
        tri = _TRIANGULATION(face, loc)
        if tri is None or tri.NbNodes() == 0:
            if _mesh_face_alone(face, lin_defl, ang_defl):
                loc = TopLoc_Location()
                tri = _TRIANGULATION(face, loc)
            else:
                n_failed += 1
        ntri, sample = 0, None
        if tri is not None and tri.NbNodes() > 0:
            trsf = loc.Transformation()
            off = len(verts)
            fverts = []
            for i in range(1, tri.NbNodes() + 1):
                p = tri.Node(i).Transformed(trsf)
                fverts.append((p.X(), p.Y(), p.Z()))
            rev = face.Orientation() == TopAbs_REVERSED
            ftris = []
            for i in range(1, tri.NbTriangles() + 1):
                t = tri.Triangle(i)
                a, b, c = t.Value(1) - 1, t.Value(2) - 1, t.Value(3) - 1
                ftris.append((a, c, b) if rev else (a, b, c))

            fn = _face_normals(face, tri)
            if fn is not None:
                fn = [_tdir(n, trsf) for n in fn]
                score = 0.0
                for (a, b, c) in ftris[:50]:
                    g = _cross(_sub(fverts[b], fverts[a]), _sub(fverts[c], fverts[a]))
                    nn = fn[a]
                    score += g[0] * nn[0] + g[1] * nn[1] + g[2] * nn[2]
                if score < 0:
                    fn = [(-x, -y, -z) for (x, y, z) in fn]
                fn = fix_normals(fverts, ftris, fn)
                normals += fn
            else:
                have_normals = False

            verts += fverts
            tris += [(a + off, b + off, c + off) for (a, b, c) in ftris]
            ntri = len(ftris)
            sample = _face_samples(fverts, ftris)
        face_tris.append(ntri)
        face_pts.append(sample)
        exp.Next()
    global LAST_FAILED, LAST_FACE_TRIS, LAST_FACE_PTS
    LAST_FAILED = n_failed
    LAST_FACE_TRIS, LAST_FACE_PTS = face_tris, face_pts
    if not tris:
        if n_faces == 0:
            raise CadError("Gövdede hiç yüz yok (yüzey üretilemedi)")
        raise CadError(f"Üçgenleme başarısız: {n_failed}/{n_faces} yüz üçgenlenemedi")
    return verts, tris, (normals if have_normals else None)


def _reflect(p, origin, normal):
    n = normal
    ln = math.sqrt(n[0] * n[0] + n[1] * n[1] + n[2] * n[2]) or 1.0
    n = (n[0] / ln, n[1] / ln, n[2] / ln)
    d = sum((p[k] - origin[k]) * n[k] for k in range(3))
    return tuple(p[k] - 2.0 * d * n[k] for k in range(3))


def face_labels(points, src_faces, mirrors, tol, limit=40000):
    """v0.30.0: son gövdenin her yüzü hangi kaynak yüzeyden (yama) geldi?

    points: yüz başına örnek nokta (tessellate'in LAST_FACE_PTS'i); src_faces: yamaların OCC
    yüzleri. Örnek nokta (aynalı kopyalarda yansıması) bir kaynak yüze tol içinde yakınsa o
    yamanın sırası, değilse -1 (fillet / boolean / süpürme yüzü). Önce sınır kutusuyla elenir.
    Fillet / boolean sonrasında kırpılan yüzler de doğru yamaya düşer (geçmişe bakmaz)."""
    n = len(points)
    if _DistSS is None or not src_faces or n * len(src_faces) > limit:
        return [-1] * n
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    add = _static(BRepBndLib, "Add")
    boxes = []
    for f in src_faces:
        b = Bnd_Box()
        add(f, b)
        b.Enlarge(tol)
        boxes.append(b)
    out = []
    for P in points:
        if P is None:
            out.append(-1)
            continue
        samples = [tuple(P)] if len(P) == 3 and not hasattr(P[0], "__len__") else \
            [tuple(q) for q in P]
        refl = [lambda q: q]
        for origin, normal in mirrors or ():
            refl += [(lambda q, r=r, o=origin, nn=normal: _reflect(r(q), o, nn)) for r in refl]
        best = (tol, -1)
        for rf in refl:                        # aynalı kopya: yansıyan noktalar kaynakta
            pts = [rf(q) for q in samples]
            gps = [_pnt(q) for q in pts]
            for i, (f, b) in enumerate(zip(src_faces, boxes)):
                if any(b.IsOut(g) for g in gps):
                    continue
                worst = 0.0
                try:
                    for g in gps:              # BÜTÜN örnekler aynı kaynak yüzde olmalı
                        d = _DistSS(BRepBuilderAPI_MakeVertex(g).Vertex(), f)
                        if not d.IsDone():
                            worst = tol
                            break
                        worst = max(worst, d.Value())
                        if worst >= best[0]:
                            break
                except Exception:
                    continue
                if worst < best[0]:
                    best = (worst, i)
        out.append(best[1])
    return out


# ================================================================ STEP dışa aktarma

def write_step(shape, path, scale_to_mm):
    """Gövdeyi STEP (AP214, mm) olarak yazar. scale_to_mm: Blender biriminden mm'ye çarpan."""
    if _STEPWriter is None or _STEP_AsIs is None:
        raise CadError("Bu OCP sürümünde STEP yazıcı bulunamadı")
    out = shape
    if abs(scale_to_mm - 1.0) > 1e-12:
        tr = gp_Trsf()
        tr.SetScale(gp_Pnt(0.0, 0.0, 0.0), float(scale_to_mm))
        out = BRepBuilderAPI_Transform(shape, tr, True).Shape()
    w = _STEPWriter()
    st = w.Transfer(out, _STEP_AsIs)
    if _RetDone is not None and st != _RetDone:
        raise CadError("Gövde STEP formatına aktarılamadı")
    st = w.Write(str(path))
    if _RetDone is not None and st != _RetDone:
        raise CadError(f"STEP dosyası yazılamadı: {path}")


# ================================================================ boolean

def _is_identity(m, eps=1e-9):
    return all(abs(m[i][j] - (1.0 if i == j else 0.0)) <= eps for i in range(4) for j in range(4))


def transform_shape(shape, m):
    """4x4 matris (satır listesi) ile dönüştürür. Eşit olmayan ölçek için genel dönüşüm."""
    if _is_identity(m):
        return shape
    try:
        t = gp_Trsf()
        t.SetValues(*(float(m[i][j]) for i in range(3) for j in range(4)))
        return BRepBuilderAPI_Transform(shape, t, True).Shape()
    except Exception:
        if _GTrsf is None or _GTransform is None:
            raise CadError("Araç objesinin ölçeği desteklenmiyor (ölçeği uygula: Ctrl+A)")
        g = _GTrsf()
        for i in range(3):
            for j in range(4):
                g.SetValue(i + 1, j + 1, float(m[i][j]))
        return _GTransform(shape, g, True).Shape()


def mirror_copies(shape, mirrors):
    parts = [shape]
    for origin, normal in mirrors:
        trsf = gp_Trsf()
        trsf.SetMirror(gp_Ax2(_pnt(origin), gp_Dir(*normal)))
        parts += [BRepBuilderAPI_Transform(p, trsf, True).Shape() for p in parts]
    return parts


MAX_TOOL_FACES = 5000


def _newell(verts, idx):
    """Poligonun sarım normali (Blender sarımı tutarlı biçimde dışa bakar)."""
    nx = ny = nz = 0.0
    n = len(idx)
    for k in range(n):
        a = verts[idx[k]]
        b = verts[idx[(k + 1) % n]]
        nx += (a[1] - b[1]) * (a[2] + b[2])
        ny += (a[2] - b[2]) * (a[0] + b[0])
        nz += (a[0] - b[0]) * (a[1] + b[1])
    return (nx, ny, nz)


def _orient_to(face, want):
    """Yüzün OCC normali poligon sarımıyla çelişiyorsa yüzü çevirir (karışık yön olmasın)."""
    if _SurfAdaptor is None or _SLProps is None:
        return face
    try:
        ad = _SurfAdaptor(face)
        u = 0.5 * (ad.FirstUParameter() + ad.LastUParameter())
        v = 0.5 * (ad.FirstVParameter() + ad.LastVParameter())
        pr = _SLProps(_static(BRep_Tool, "Surface")(face), u, v, 1, 1e-9)
        if not pr.IsNormalDefined():
            return face
        n = pr.Normal()
        have = (n.X(), n.Y(), n.Z())
        if face.Orientation() == TopAbs_REVERSED:
            have = (-have[0], -have[1], -have[2])
        if want[0] * have[0] + want[1] * have[1] + want[2] * have[2] < 0.0:
            return _FACE_CAST(face.Reversed())
    except Exception:
        pass
    return face


def mesh_to_solid(verts, polys, tol=1e-6):
    """Kapalı bir Blender mesh'ini (dünya koordinatında) katıya çevirir (FORGE uyarlaması).
    Her poligon tek yüz: düzlemsel → düzlem; eğik quad → birebir bilinear yama (komşularla
    su geçirmez); diğer → yelpaze üçgenler. Yüzler poligon sarımına göre yönlenir,
    32-bit mesh koordinatlarına uygun toleranslarla birleştirilir, negatif hacim düzeltilir."""
    if _MakePolygon is None:
        raise CadError("Bu OCP sürümünde mesh dönüştürme yok")
    if len(polys) > MAX_TOOL_FACES:
        raise CadError(f"Araç mesh'i çok yoğun ({len(polys)} yüz, en fazla {MAX_TOOL_FACES})")
    sew = BRepBuilderAPI_Sewing(tol)
    added = 0

    def planar(idx):
        mp = _MakePolygon()
        for k in idx:
            mp.Add(_pnt(verts[k]))
        mp.Close()
        if not mp.IsDone():
            return None
        mf = BRepBuilderAPI_MakeFace(mp.Wire(), True)
        return mf.Face() if mf.IsDone() else None

    def bilinear(idx):
        if _Pnt2Array is None or _BezierSurface is None:
            return None
        try:
            arr = _Pnt2Array(1, 2, 1, 2)
            arr.SetValue(1, 1, _pnt(verts[idx[0]]))
            arr.SetValue(1, 2, _pnt(verts[idx[1]]))
            arr.SetValue(2, 1, _pnt(verts[idx[3]]))
            arr.SetValue(2, 2, _pnt(verts[idx[2]]))
            mf = BRepBuilderAPI_MakeFace(_BezierSurface(arr), 1e-7)
            return mf.Face() if mf.IsDone() else None
        except Exception:
            return None

    for poly in polys:
        if len(poly) < 3:
            continue
        want = _newell(verts, poly)
        f = planar(poly)
        if f is None and len(poly) == 4:
            f = bilinear(poly)
        if f is not None:
            sew.Add(_orient_to(f, want))
            added += 1
            continue
        for k in range(1, len(poly) - 1):        # yelpaze üçgenler
            tri = [poly[0], poly[k], poly[k + 1]]
            ft = planar(tri)
            if ft is not None:
                sew.Add(_orient_to(ft, _newell(verts, tri)))
                added += 1
    if added < 4:
        raise CadError("Araç mesh'inden yüz üretilemedi")
    sew.Perform()
    if sew.NbFreeEdges() > 0:
        raise CadError(f"Araç mesh'i kapalı değil ({sew.NbFreeEdges()} açık kenar); boolean "
                       "için delik içermeyen bir mesh gerekli")
    solid, _ = shell_to_solid(sew.SewedShape())
    if solid is None:
        raise CadError("Araç mesh'i kapalı (manifold) değil; boolean için delik içermeyen bir "
                       "mesh gerekli")
    solid = unify(solid, linear_tol=1e-6, angular_tol=1e-5)
    solid = ensure_outward(solid)
    v = volume(solid)
    if v is not None and abs(v) < 1e-12:
        raise CadError("Araç mesh'i sıfır hacimli")
    return solid


def unify(shape, linear_tol=None, angular_tol=None):
    """Aynı düzlem/yüzey üzerindeki parçalı yüzleri ve kenarları birleştirir.
    Mesh kaynaklı şekillerde 32-bit koordinat sapmasına uygun toleranslar verilebilir."""
    if _Unify is None:
        return shape
    try:
        u = _Unify(shape, True, True, False)
        if linear_tol is not None:
            u.SetLinearTolerance(float(linear_tol))
        if angular_tol is not None:
            u.SetAngularTolerance(float(angular_tol))
        u.Build()
        out = u.Shape()
        return shape if out is None or out.IsNull() else out
    except Exception:
        return shape


def _count(shape, kind):
    n = 0
    exp = TopExp_Explorer(shape, kind)
    while exp.More():
        n += 1
        exp.Next()
    return n


def _has_solid(shape):
    exp = TopExp_Explorer(shape, TopAbs_SOLID)
    return exp.More()


def volume(shape):
    """v0.26.0: uyarlamalı integral (bağıl hassasiyet 1e-3). OCC'nin varsayılan (sabit Gauss)
    integrali B-spline yüzlü gövdelerde %0.6 sapıyordu: kullanıcı modelinde 17.333 (gerçek
    17.2305). 0.004'lük bir pah kesimi "hacim +%0.4" görünüyor, boolean denetimleri (araç
    kesişmiyor / içinde) yanlış karar verebiliyordu. Bu yol hem doğru hem daha hızlı."""
    if _GProps is None or _BRepGProp is None:
        return None
    fn = _static(_BRepGProp, "VolumeProperties")
    try:
        g = _GProps()
        fn(shape, g, 1e-3)
        return float(g.Mass())
    except Exception:
        pass
    try:
        g = _GProps()
        fn(shape, g)
        return float(g.Mass())
    except Exception:
        return None


def _single_solid(shape):
    sols = []
    exp = TopExp_Explorer(shape, TopAbs_SOLID)
    while exp.More():
        sols.append(exp.Current())
        exp.Next()
    return _static(TopoDS, "Solid")(sols[0]) if len(sols) == 1 else shape


def _faces_compound(shapes):
    bb = BRep_Builder()
    comp = TopoDS_Compound()
    bb.MakeCompound(comp)
    for sh in shapes:
        for f in _shape_faces(sh):
            bb.Add(comp, f)
    return comp


def boolean_new_edges(shape, before, tools, mode, tol):
    """Boolean sonucunda araç yüzeyi üzerinde kalan kenarlar.
    mode 'SECTION': aynı zamanda eski gövde yüzeyinde (kesişim çizgileri),
    mode 'ALL': araçtan gelen bütün kenarlar (cebin iç kenarları dahil)."""
    if _DistSS is None:
        return []
    tool_c = _faces_compound(tools)
    body_c = _faces_compound([before])
    degen = _static(BRep_Tool, "Degenerated")

    def near(S, comp):
        for p in S:
            try:
                d = _DistSS(BRepBuilderAPI_MakeVertex(_pnt(p)).Vertex(), comp)
                if not d.IsDone() or d.Value() > tol:
                    return False
            except Exception:
                return False
        return True

    out = []
    for e in _shape_edges(shape):
        try:
            if degen(e):
                continue
            S = _edge_samples(e)[[1, EDGE_SAMPLES // 2, EDGE_SAMPLES - 2]]
        except Exception:
            continue
        if near(S, tool_c) and (mode == "ALL" or near(S, body_c)):
            out.append(e)
    return out


def fillet_edges(shape, edges, r, smooth=True):
    """Verilen kenarları tek işlemde yuvarlar. Başarısızsa None."""
    for precise in (True, False):
        try:
            mk = _new_fillet(shape, precise)
            added = []
            okf = two_face_filter(shape)
            for e in edges:
                if not okf(e):
                    continue
                try:
                    if mk.Contour(e) != 0:
                        continue
                except Exception:
                    pass
                mk.Add(float(r), e)
                added.append((e, float(r)))
            if not added:
                return None
            mk.Build()
            if mk.IsDone() and fillet_accept(shape, mk.Shape()):
                out = mk.Shape()
                if smooth and len(added) > 1:
                    out, _ = _smooth_corners(shape, mk, out, added)
                return out
        except Exception:
            pass
    return None


# ---------------------------------------------------------------- koruma katmanları

def heal_if_invalid(shape):
    """Geçersiz şekli ShapeFix ile BİR kez onarmayı dener. (şekil, geçerli mi).
    Geçersiz bir gövde sonraki her işlemi bozar; bu yüzden işlem sınırlarında çağrılır."""
    if shape is None:
        return shape, False
    if _BRepCheck_Analyzer is None:
        return shape, True
    try:
        if _BRepCheck_Analyzer(shape, True).IsValid():
            return shape, True
    except Exception:
        return shape, True
    if _ShapeFix_Shape is None:
        return shape, False
    try:
        fx = _ShapeFix_Shape(shape)
        fx.Perform()
        healed = fx.Shape()
        if healed is not None and not healed.IsNull() and \
                _BRepCheck_Analyzer(healed, True).IsValid():
            return healed, True
    except Exception:
        pass
    return shape, False


def ensure_outward(shape):
    """Katıların yüzleri dışa baksın: OrientClosedSolid + negatif hacimse ters çevir.
    İçi dışına dönmüş katıyla yapılan boolean yanlış hacmi çıkarır."""
    try:
        exp = TopExp_Explorer(shape, TopAbs_SOLID)
        while exp.More():
            if _BRepLib is not None:
                try:
                    _static(_BRepLib, "OrientClosedSolid")(_static(TopoDS, "Solid")(exp.Current()))
                except Exception:
                    pass
            exp.Next()
    except Exception:
        pass
    v = volume(shape)
    if v is not None and v < 0.0:
        try:
            return shape.Reversed()
        except Exception:
            pass
    return shape


def prepare_solid(shape):
    """İşlem öncesi ortak kapı: onar + yönlendir."""
    shape, _ = heal_if_invalid(shape)
    return ensure_outward(shape)


def _bbox_diag(shape):
    try:
        from OCP.Bnd import Bnd_Box
        from OCP.BRepBndLib import BRepBndLib
        b = Bnd_Box()
        _static(BRepBndLib, "Add")(shape, b)
        if b.IsVoid():
            return 0.0
        x0, y0, z0, x1, y1, z1 = b.Get()
        return math.sqrt((x1 - x0) ** 2 + (y1 - y0) ** 2 + (z1 - z0) ** 2)
    except Exception:
        return 0.0


def _unwrap_result(result, fallback):
    """Boolean sonucunu temiz bir katıya indirger (FORGE _safe_bool mantığı):
    tek çocuklu bileşik → içindeki katı; katısız bileşik/kabuk → katıya terfi;
    hiçbir şey yoksa hedef gövde aynen."""
    if result is None or result.IsNull():
        return fallback, "empty"
    try:
        if _TopAbs_COMPOUND is not None and result.ShapeType() == _TopAbs_COMPOUND:
            n_child = 0
            if _TopoIter is not None:
                it = _TopoIter(result)
                while it.More():
                    n_child += 1
                    it.Next()
            sols = []
            exp = TopExp_Explorer(result, TopAbs_SOLID)
            while exp.More():
                sols.append(_static(TopoDS, "Solid")(exp.Current()))
                exp.Next()
            if n_child > 1 and len(sols) > 1:
                return result, "multi"          # gerçekten birden çok parça
            if len(sols) == 1:
                return sols[0], "ok"
            if len(sols) > 1:
                return max(sols, key=_bbox_diag), "largest"
            solid, _ = shell_to_solid(result)
            if solid is not None:
                return solid, "promoted"
            if _shape_faces(result):
                return result, "faces"
            return fallback, "empty"
        if result.ShapeType() == TopAbs_SHELL:
            solid, _ = shell_to_solid(result)
            if solid is not None:
                return solid, "promoted"
    except Exception:
        pass
    return result, "ok"


def safe_boolean(op, a, b, fuzzy=0.0):
    """BRepAlgoAPI'yi güvenli yeni arayüzle (SetArguments/SetTools/Build) çalıştırır,
    paralel işlemeyi açar, başarısızsa küçük bir bulanık toleransla bir kez daha dener."""
    cls = _BOOL_ALGOS.get(op)
    if cls is None:
        raise CadError("Bu OCP sürümünde boolean desteği yok")
    scale = max(_bbox_diag(a), 1e-9)
    tries = [fuzzy] if fuzzy > 0 else [0.0, 1e-6 * scale, 1e-5 * scale]
    last_err = ""
    for fz in tries:
        try:
            if _ShapeList is not None:
                algo = cls()
                args, tls = _ShapeList(), _ShapeList()
                args.Append(a)
                tls.Append(b)
                algo.SetArguments(args)
                algo.SetTools(tls)
                try:
                    algo.SetRunParallel(True)
                except Exception:
                    pass
                if fz > 0:
                    try:
                        algo.SetFuzzyValue(float(fz))
                    except Exception:
                        pass
                algo.Build()
            else:
                algo = cls(a, b)
            failed = not algo.IsDone()
            try:
                failed = failed or bool(algo.HasErrors())
            except Exception:
                pass
            if failed:
                last_err = "çekirdek hata bildirdi"
                continue
            res = algo.Shape()
            if res is None or res.IsNull():
                last_err = "boş sonuç"
                continue
            return res
        except Exception as e:
            last_err = str(e)
    raise CadError("Boolean hesaplanamadı · " + boolean_failure(a, b, last_err))


def area(shape):
    if _GProps is None or _BRepGProp is None:
        return None
    try:
        g = _GProps()
        _static(_BRepGProp, "SurfaceProperties")(shape, g)
        return float(g.Mass())
    except Exception:
        return None


def _boolean_open_shell(shape, tools, op, preview=False):
    """v0.25.4: ana gövde açık kabuk (yüzey) iken boolean — yüzey katı araçla budanır
    (Inventor "yüzeyi buda"): Kesim aracın dışında kalan, Kesişim içinde kalan yüzeyleri
    bırakır. Birleşim yüzeyle katı arasında tanımsız. Önce 'Ana gövde kapalı katı değil'
    hatası veriliyordu (yalnızca panelde görünüyordu). (gövde, başarılı mı, bilgi)"""
    if op == "UNION":
        raise CadError("Ana gövde açık kabuk (yüzey): katıyla birleştirilemez. Gövdenin bütün "
                       "yüzeylerini tamamla ya da Kesim / Kesişim kullan")
    tools = [prepare_solid(t) for t in tools]
    for t in tools:
        if not _has_solid(t):
            raise CadError("Model kaynaklı: Araç kapalı bir hacim değil (aracın bütün "
                           "yüzeylerini tamamla)")
    a0 = area(shape)
    cur = shape
    fuzzy = 1e-5 * max(_bbox_diag(shape), 1e-9) if preview else 0.0
    for t in tools:
        res = safe_boolean(op, cur, t, fuzzy)
        if res is None or res.IsNull() or not _shape_faces(res):
            if op == "INTERSECT":
                raise CadError("Kesişim boş: yüzeyin hiçbir parçası aracın içinde değil")
            raise CadError("Kesim sonrası yüzey kalmadı (araç bütün yüzeyi kaplıyor)")
        cur = res
    cur = unify(cur)
    if not _shape_faces(cur):
        raise CadError("Boolean sonucu boş")
    a1 = area(cur)
    if a0 is not None and a1 is not None and abs(a1 - a0) <= 1e-9 * max(1.0, abs(a0)):
        raise CadError("Model kaynaklı: " + "Araç yüzeye değmiyor (alan değişmedi); aracı yüzeyin üzerine taşı")
    txt = ""
    if a0 and a1 is not None:
        txt = f" · alan {(a1 - a0) / abs(a0) * 100:+.1f}%"
    return cur, True, "uygulandı (açık kabuk: yüzey budandı)" + txt


def _fmt_size(v):
    return f"{v:.4g}"


def apply_boolean(shape, tools, op, edge_size, edge_mode, tol, smooth=True, preview=False,
                  deep=False, after_bevel=False):
    """Gövdeye boolean uygular; istenirse oluşan yeni kenarları yuvarlar.
    (gövde, başarılı mı, bilgi) döndürür. Boolean başarısızsa CadError."""
    if op not in _BOOL_ALGOS or _BOOL_ALGOS[op] is None:
        raise CadError("Bu OCP sürümünde boolean desteği yok")
    if not _has_solid(shape):
        return _boolean_open_shell(shape, tools, op, preview)
    shape = prepare_solid(shape)
    tools = [prepare_solid(t) for t in tools]
    for t in tools:
        if not _has_solid(t):
            raise CadError("Model kaynaklı: Araç kapalı bir hacim değil (aracın bütün "
                           "yüzeylerini tamamla)")
    vol0 = volume(shape)
    before = shape
    cur = shape
    fuzzy = 1e-5 * max(_bbox_diag(shape), 1e-9) if preview else 0.0
    for t in tools:
        res = safe_boolean(op, cur, t, fuzzy)
        cur, state = _unwrap_result(res, cur)
        if state == "empty" and op != "INTERSECT":
            raise CadError("Boolean boş sonuç verdi; gövde değiştirilmedi")
    cur = ensure_outward(_single_solid(unify(cur)))
    if not _shape_faces(cur):
        raise CadError("Boolean sonucu boş (araç gövdeyi tamamen kaplıyor olabilir)")
    vol1 = volume(cur)
    if vol0 is not None and vol1 is not None and abs(vol1 - vol0) <= 1e-9 * max(1.0, abs(vol0)):
        raise CadError("Model kaynaklı: " + "Araç gövdeyle kesişmiyor (hacim değişmedi); aracı gövdenin üzerine taşı")
    vol_txt = ""
    if vol0 and vol1 is not None:
        vol_txt = f" · hacim {(vol1 - vol0) / abs(vol0) * 100:+.1f}%"

    # Görünmeyen sonuçları yakala
    n_solids = _count(cur, TopAbs_SOLID)
    n_shells = _count(cur, TopAbs_SHELL)
    if op == "CUT" and n_solids == 1 and n_shells > 1:
        return cur, False, ("Model kaynaklı: Araç gövdenin tamamen İÇİNDE: kesim içeride kapalı bir boşluk "
                            "açtı, dışarıdan görünmez. Aracı gövdenin yüzeyini kesecek şekilde "
                            "taşı" + vol_txt)
    if op == "UNION" and n_solids > 1:
        return cur, False, ("Model kaynaklı: Araç gövdeye değmiyor: ayrı bir parça olarak eklendi. Aracı "
                            "gövdeyle kesişecek şekilde taşı" + vol_txt)
    if op == "CUT" and n_solids > 1:
        vol_txt += f" · gövde {n_solids} parçaya bölündü"

    if edge_size <= 1e-9:
        return cur, True, "uygulandı" + vol_txt
    edges = boolean_new_edges(cur, before, tools, edge_mode, tol)
    if not edges:
        return cur, True, "uygulandı · yuvarlanacak yeni kenar bulunamadı" + vol_txt
    _FILLET_MODE["fast"] = bool(preview)
    try:
        out = fillet_edges(cur, edges, edge_size, smooth and not preview)
    finally:
        _FILLET_MODE["fast"] = False
    if out is None:
        what = {"CUT": "kesim", "UNION": "birleşim", "INTERSECT": "kesişim"}.get(op, "boolean")
        txt = "ölçüyü küçült"
        if not preview:
            try:
                hint = ("bu boolean önceki fillet yüzeylerini kesiyor: İşlem Sırası'nda "
                        "boolean'ı fillet'lerin önüne almak çoğu zaman çözer") if after_bevel else ""
                src, txt = diagnose(cur, edges, "FILLET", edge_size, deep=deep, hint=hint)
                txt = diag_text(src, txt)
            except Exception:
                pass
        return cur, False, (f"{what} uygulandı ama {len(edges)} yeni kenar yuvarlanamadı "
                            f"({_fmt_size(edge_size)}) · " + txt + vol_txt)
    return out, True, f"uygulandı · {len(edges)} yeni kenar yuvarlandı" + vol_txt


# ================================================================ görüntüleme yardımcıları

def shape_edge_polylines(shape, samples=24):
    """Gövdenin gerçek CAD kenarlarını (üçgen değil) çizim için nokta dizileri olarak verir."""
    out = []
    degen = _static(BRep_Tool, "Degenerated")
    for e in _shape_edges(shape):
        try:
            if degen(e):
                continue
            out.append([tuple(q) for q in draw_poly(e, max(samples, 24))])
        except Exception:
            continue
    return out


def draw_poly(e, n0=257, max_turn=1.5, max_pts=600):
    """v0.32.0: kenarın ÇİZİM için nokta dizisi — eğriliğe göre seyreltilmiş yoğun örnek.

    Parametrede eşit aralıklı az nokta, düzensiz parametreli eğrilerde (boolean kesişim
    eğrileri) 1–28 cm aralıklı kirişler veriyordu: çizilen çizgi gerçek kenardan 1.7 cm sapıp
    kırık görünüyordu (gerçek eğri pürüzsüzdü: en küçük eğrilik yarıçapı 48 cm). Burada önce
    yoğun örneklenir, sonra dönüş açısı max_turn dereceyi ya da kiriş boyu L/128'i aşmadıkça
    nokta atlanır. Kimlik için kullanılan 65 noktalık kayıtlar (edge_records) DEĞİŞMEZ."""
    c = _BRepAdaptor_Curve(e)
    u0, u1 = c.FirstParameter(), c.LastParameter()

    def val(u):
        p = c.Value(u)
        return np.array((p.X(), p.Y(), p.Z()), dtype=np.float64)
    us = list(np.linspace(u0, u1, 65))
    pts = [val(u) for u in us]
    L = float(sum(np.linalg.norm(pts[i + 1] - pts[i]) for i in range(len(pts) - 1)))
    if L <= 1e-12:
        return np.array(pts)
    eps = max(L * 2e-5, 1e-7)
    out_u, out_p = [us[0]], [pts[0]]

    def refine(ua, pa, ub, pb, depth):
        # kiriş ortası eğriden eps'ten fazla sapıyorsa böl (düzensiz parametreye karşı)
        um = 0.5 * (ua + ub)
        pm = val(um)
        if depth < 14 and float(np.linalg.norm(pm - 0.5 * (pa + pb))) > eps:
            refine(ua, pa, um, pm, depth + 1)
            refine(um, pm, ub, pb, depth + 1)
        else:
            out_u.append(ub)
            out_p.append(pb)
    for i in range(len(us) - 1):
        refine(us[i], pts[i], us[i + 1], pts[i + 1], 0)
    P = np.array(out_p)
    if len(P) < 3:
        return P
    keep = [0]
    acc_turn, acc_len = 0.0, 0.0
    lim = math.radians(max_turn)
    for i in range(1, len(P) - 1):
        a, b = P[i] - P[i - 1], P[i + 1] - P[i]
        na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
        if na > 1e-15 and nb > 1e-15:
            acc_turn += math.acos(max(-1.0, min(1.0, float(a @ b) / (na * nb))))
        acc_len += na
        if acc_turn >= lim or acc_len >= L / 128.0:
            keep.append(i)
            acc_turn, acc_len = 0.0, 0.0
    keep.append(len(P) - 1)
    Q = P[keep]
    if len(Q) > max_pts:
        Q = Q[np.linspace(0, len(Q) - 1, max_pts).astype(int)]
    return Q


# ================================================================ gövde kenarı kimliği

def edge_poly(e, n):
    """Kenarı parametre aralığında eşit aralıklı n noktayla örnekler (n,3)."""
    c = _BRepAdaptor_Curve(e)
    u0, u1 = c.FirstParameter(), c.LastParameter()
    pts = []
    for k in range(n):
        p = c.Value(u0 + (u1 - u0) * k / (n - 1))
        pts.append((p.X(), p.Y(), p.Z()))
    return np.array(pts, dtype=np.float64)


def edge_dense(e, tol, n0=65, n_max=4097):
    """Kenarı, kirişlerin kenardan sapması tol'un küçük bir kesrinin altında kalacak kadar
    sık örnekler; böylece match_edges eğri kenarları da kendi toleransıyla tanır."""
    n = n0
    while True:
        P = edge_poly(e, 2 * n - 1)
        even, odd = P[0::2], P[1::2]
        sag = float(np.linalg.norm(odd - 0.5 * (even[:-1] + even[1:]), axis=1).max()) \
            if len(odd) else 0.0
        if sag <= 0.25 * tol or n >= n_max:
            return P
        n = 2 * n - 1


def edge_records(edges):
    """Kenarların taşınabilir tanımlayıcıları: çizim için 65 nokta, kimlik için 9 nokta + boy.
    65 noktanın her 8.'si tam olarak 9 noktalık tanımlayıcıdır."""
    out = []
    degen = _static(BRep_Tool, "Degenerated")
    for e in edges:
        try:
            if degen(e):
                continue
            P = edge_poly(e, 65)
        except Exception:
            continue
        L = float(np.linalg.norm(np.diff(P, axis=0), axis=1).sum())
        if L <= 1e-12:
            continue
        out.append({"edge": e, "poly": P, "s": P[::8].copy(), "len": L})
    return out


# ================================================================ hayalet fillet önizlemesi

_BRepGProp_Face = _optional("OCP.BRepGProp", "BRepGProp_Face")
_ShapeAnalysis_Surface = _optional("OCP.ShapeAnalysis", "ShapeAnalysis_Surface")
_SolidClassifier = _optional("OCP.BRepClass3d", "BRepClass3d_SolidClassifier")
_TopAbs_IN = _optional("OCP.TopAbs", "TopAbs_IN")
_TopAbs_OUT = _optional("OCP.TopAbs", "TopAbs_OUT")
_gp_Vec = _optional("OCP.gp", "gp_Vec")


def ghost_available():
    return None not in (_BRepGProp_Face, _ShapeAnalysis_Surface, _DataMapAnc, _gp_Vec,
                        _BRepAdaptor_Curve)


def _first_solid(shape):
    exp = TopExp_Explorer(shape, TopAbs_SOLID)
    if exp.More():
        return _static(TopoDS, "Solid")(exp.Current())
    return None


def _slerp(a, b, n):
    """İki birim vektör arasında n+1 noktalı küresel ara değer (n,3)."""
    dot = float(np.clip(np.dot(a, b), -1.0, 1.0))
    om = math.acos(dot)
    t = np.linspace(0.0, 1.0, n + 1)[:, None]
    if om < 1e-6:
        return a[None, :] * (1 - t) + b[None, :] * t
    s = math.sin(om)
    return (np.sin((1 - t) * om) / s) * a[None, :] + (np.sin(t * om) / s) * b[None, :]


def fillet_ghost(shape, edges, kind, size, samples=12, arc=8):
    """Gerçek fillet'i hesaplamadan, kenarın iki komşu yüzünün normallerinden yaklaşık
    fillet şeridi üretir (FORGE kernel/fillet_ghost.py yaklaşımından uyarlandı, GPL-3.0).
    (köşeler (N,3), üçgenler (M,3), sınır çizgileri (K,3) nokta çiftleri) döndürür."""
    if not edges or size <= 1e-9 or not ghost_available():
        return None
    anc = _DataMapAnc()
    _static(TopExp, "MapShapesAndAncestors")(shape, TopAbs_EDGE, TopAbs_FACE, anc)
    solid = _first_solid(shape)
    clf = None
    if solid is not None and _SolidClassifier is not None:
        try:
            clf = _SolidClassifier(solid)
        except Exception:
            clf = None
    surf_tool = _static(BRep_Tool, "Surface")
    V, T, L = [], [], []
    chamfer = kind == "CHAMFER"
    ring = 2 if chamfer else arc + 1
    for e in edges:
        try:
            if not anc.Contains(e):
                continue
            faces = []
            for f in _list_shapes(anc.FindFromKey(e)):
                if not any(f.IsSame(x) for x in faces):
                    faces.append(f)
            if len(faces) != 2:
                continue
            f1, f2 = (_FACE_CAST(f) for f in faces)
            gp1, gp2 = _BRepGProp_Face(f1), _BRepGProp_Face(f2)
            sa1 = _ShapeAnalysis_Surface(surf_tool(f1))
            sa2 = _ShapeAnalysis_Surface(surf_tool(f2))
            c = _BRepAdaptor_Curve(e)
            u0, u1 = c.FirstParameter(), c.LastParameter()
            span = u1 - u0
            params = [u0 + span * (0.01 + 0.98 * k / (samples - 1)) for k in range(samples)]
        except Exception:
            continue
        rings = []
        sign = None
        mid = len(params) // 2
        order = [mid] + [k for k in range(len(params)) if k != mid]
        by_k = {}
        for k in order:
            try:
                P, D = gp_Pnt(), _gp_Vec()
                c.D1(params[k], P, D)
                t = np.array([D.X(), D.Y(), D.Z()])
                tl = np.linalg.norm(t)
                if tl < 1e-12:
                    continue
                t /= tl
                p = np.array([P.X(), P.Y(), P.Z()])
                ns = []
                for gpf, sa in ((gp1, sa1), (gp2, sa2)):
                    uv = sa.ValueOfUV(P, 1e-3)
                    Q, N = gp_Pnt(), _gp_Vec()
                    gpf.Normal(uv.X(), uv.Y(), Q, N)
                    n = np.array([N.X(), N.Y(), N.Z()])
                    nl = np.linalg.norm(n)
                    if nl < 1e-12:
                        raise ValueError
                    ns.append(n / nl)
                n1, n2 = ns
            except Exception:
                continue
            b = n1 + n2
            bl = np.linalg.norm(b)
            cos_phi = 0.5 * bl
            if bl < 1e-9 or cos_phi < 1e-3 or cos_phi > 0.9999:
                continue                     # karşıt ya da teğet yüzler: fillet yok
            b /= bl
            if sign is None:
                sign = 1.0                   # varsayılan dışbükey
                if clf is not None and _TopAbs_IN is not None:
                    try:
                        d = min(0.5 * size, max(1e-4, 0.05 * size))
                        q = p + b * d
                        clf.Perform(gp_Pnt(*map(float, q)), 1e-7)
                        if clf.State() == _TopAbs_IN:
                            sign = -1.0      # içbükey: merkez gövdenin dışında
                    except Exception:
                        pass
            if chamfer:
                pts = []
                for n in (n1, n2):
                    u = np.cross(t, n)
                    ul = np.linalg.norm(u)
                    if ul < 1e-12:
                        break
                    u /= ul
                    if np.dot(u, b) * sign > 0:
                        u = -u
                    pts.append(p + size * u)
                if len(pts) != 2:
                    continue
                by_k[k] = np.array(pts)
            else:
                cen = p - sign * b * (size / cos_phi)
                by_k[k] = cen + size * _slerp(sign * n1, sign * n2, arc)
        rings = [by_k[k] for k in range(len(params)) if k in by_k]
        if len(rings) < 2:
            continue
        base = sum(len(v) for v in V)
        R = np.array(rings)                      # (S, ring, 3)
        V.append(R.reshape(-1, 3))
        S = len(rings)
        for i in range(S - 1):
            for j in range(ring - 1):
                a = base + i * ring + j
                bq = a + ring
                T.append((a, bq, a + 1))
                T.append((a + 1, bq, bq + 1))
        for side in (0, ring - 1):               # şeridin iki teğet sınırı
            line = R[:, side, :]
            for i in range(S - 1):
                L.append(line[i])
                L.append(line[i + 1])
        for i in (0, S - 1):                     # uç kesitler
            for j in range(ring - 1):
                L.append(R[i, j])
                L.append(R[i, j + 1])
    if not T:
        return None
    return (np.vstack(V).astype(np.float32), np.array(T, dtype=np.int32),
            np.array(L, dtype=np.float32))


# ================================================================ delik (v0.33.0)

def hole_tool(co, direction, prof):
    """Delik aracı: (r, s) profilini co'dan direction (malzemeye doğru) ekseni etrafında
    döndürür. Kapalı katı."""
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol
    from OCP.gp import gp_Ax1
    d = np.asarray(direction, dtype=np.float64)
    d /= max(float(np.linalg.norm(d)), 1e-15)
    a = np.array([1.0, 0.0, 0.0]) if abs(d[0]) < 0.9 else np.array([0.0, 1.0, 0.0])
    u = np.cross(d, a)
    u /= np.linalg.norm(u)
    c = np.asarray(co, dtype=np.float64)
    pts = [c + d * s + u * r for r, s in prof]
    poly = _MakePolygon()
    for q in pts:
        poly.Add(_pnt(q))
    poly.Close()
    face = BRepBuilderAPI_MakeFace(poly.Wire(), True).Face()
    rev = BRepPrimAPI_MakeRevol(face, gp_Ax1(_pnt(c), gp_Dir(*map(float, d))), 2.0 * math.pi)
    rev.Build()
    if not rev.IsDone():
        raise CadError("Delik aracı kurulamadı")
    return rev.Shape()


def apply_holes(shape, holes, tol, smooth=True, preview=False):
    """Delikleri gövdeden çıkarır. holes: [{"co", "dir", "p"}] (p: holemath profil
    parametreleri). Tümüyle geçen derinlik gövde boyutundan alınır. (gövde, ok, bilgi)"""
    from . import holemath
    if not holes:
        return shape, False, "Delik noktası yok"
    through = 2.5 * _bbox_diag(shape)
    tools, probes = [], []
    n_thr = 0
    for h in holes:
        th = h["p"].get("thr")
        try:
            if h["p"].get("kind") == "TAPPED" and th and th.get("modeled"):
                # v0.36.0: modellenmiş diş — matkap ∪ helisel diş tek araç
                from . import threadgeo
                # geçen dişte gövdenin eksen boyunca kalınlığı (uzun helis kurulamıyordu)
                lead = float(th["spec"]["P"]) * max(int(th["spec"].get("starts", 1)), 1)
                thr_through = min(through, _axis_extent(shape, h["co"], h["dir"]) +
                                  4.0 * lead)
                loc, pr = threadgeo.tapped_hole(h["p"], thr_through)
                tools.append(threadgeo.place(loc, h["co"], h["dir"]))
                probes.append([_local_to_world(q, h["co"], h["dir"]) for q in pr])
                n_thr += 1
                continue
            prof = holemath.profile(h["p"], through)
        except ValueError as e:
            raise CadError(f"Model kaynaklı: {e}")
        tools.append(hole_tool(h["co"], h["dir"], prof))
        probes.append([])
    shape2, ok, info = apply_boolean(shape, tools, "CUT", 0.0, "ALL", tol, smooth,
                                     preview=preview)
    if n_thr:
        bad = _thread_probe_fail(shape, shape2, probes)
        if bad:
            raise CadError(f"Diş açılamadı ({bad}. delik): çekirdek helisel yüzeyi kesemedi; "
                           "deliği biraz kaydır ya da diş boyunu değiştir")
        info += f" · {n_thr} modellenmiş diş"
    n = len(holes)
    try:                                  # küçük delikte "hacim -0.0%" yanıltıcıydı
        removed = volume(shape) - volume(shape2)
        if ok and removed > 0:
            import re
            info = re.sub(r"hacim [-+]?[0-9.]+%", f"çıkan hacim {removed:.4g}", info)
    except Exception:
        pass
    return shape2, ok, f"{n} delik · " + info, tools


def make_part(prim):
    """v0.36.0: ölçülerden parça (vida / somun) — dünya koordinatında katı."""
    from . import threadgeo
    spec = prim["spec"]
    if prim["kind"] == "SCREW":
        loc = threadgeo.screw_solid(prim["sp"], spec, float(prim["d"]))
    else:
        loc = threadgeo.nut_solid(spec, float(prim["d"]), float(prim.get("engage", 1.0)),
                                  float(prim["s"]), float(prim["m"]),
                                  modeled=bool(prim.get("modeled", True)))
    return threadgeo.place_matrix(loc, prim["matrix"])


def _axis_extent(shape, co, direction):
    """Gövde sınır kutusunun co'dan direction boyunca en uzak köşesi (≥ 0)."""
    from OCP.Bnd import Bnd_Box
    from OCP.BRepBndLib import BRepBndLib
    b = Bnd_Box()
    _static(BRepBndLib, "Add")(shape, b)
    x0, y0, z0, x1, y1, z1 = b.Get()
    d = np.asarray(direction, float)
    d /= max(float(np.linalg.norm(d)), 1e-15)
    c = np.asarray(co, float)
    best = 0.0
    for x in (x0, x1):
        for y in (y0, y1):
            for z in (z0, z1):
                best = max(best, float(np.dot(np.array([x, y, z]) - c, d)))
    return best


def _local_to_world(q, co, direction):
    """threadgeo.place ile aynı çerçeve: yerel (x, y, z) → dünya."""
    d = np.asarray(direction, float)
    d /= max(float(np.linalg.norm(d)), 1e-15)
    a = np.array([1.0, 0, 0]) if abs(d[0]) < 0.9 else np.array([0, 1.0, 0])
    x = np.cross(a, d)
    x /= np.linalg.norm(x)
    y = np.cross(d, x)
    return tuple(np.asarray(co, float) + x * q[0] + y * q[1] + d * q[2])


def _thread_probe_fail(before, after, probes):
    """Dişin içindeki noktalar kesimden sonra hâlâ malzemedeyse (önce de malzemedeydiyse)
    diş açılmamıştır (OCC sessiz başarısızlık). Başarısız deliğin sırası | 0."""
    try:
        from OCP.BRepClass3d import BRepClass3d_SolidClassifier
        from OCP.TopAbs import TopAbs_IN
    except Exception:
        return 0
    tol = 1e-7 * max(_bbox_diag(before), 1e-9)
    for i, pts in enumerate(probes):
        for q in pts:
            p = _pnt(q)
            if BRepClass3d_SolidClassifier(before, p, tol).State() != TopAbs_IN:
                continue
            if BRepClass3d_SolidClassifier(after, p, tol).State() == TopAbs_IN:
                return i + 1
    return 0


# ================================================================ ekstrüzyon (v0.34.0)

EXTRUDE_KINDS = ("LINEAR", "THICK")


def face_at(shape, co, nrm, tol):
    """co noktasındaki (nrm yönüne bakan) yüz | None. Yer, gövde yeniden kurulsa da aynı
    kalan bir nokta + normal olarak saklanır (yüz sırası değişebilir)."""
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
    if _DistSS is None:
        return None
    v = BRepBuilderAPI_MakeVertex(_pnt(co)).Vertex()
    lim = max(tol * 20.0, 1e-4 * max(_bbox_diag(shape), 1e-9))
    nrm = np.asarray(nrm, float)
    best = None
    for f in _shape_faces(shape):
        try:
            ds = _DistSS(v, f)
            if not ds.IsDone():
                continue
            d = float(ds.Value())
        except Exception:
            continue
        if d > lim:
            continue
        try:
            q = ds.PointOnShape2(1)
            n = _face_normal(f, (q.X(), q.Y(), q.Z()))
        except Exception:
            n = None
        agree = float(np.dot(n, nrm)) if n is not None else 0.0
        key = (0 if agree > 0.3 else 1, d, -agree)
        if best is None or key < best[0]:
            best = (key, f)
    return None if best is None else best[1]


def _shell_of(faces):
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Sewing
    if len(faces) == 1:
        return faces[0]
    sw = BRepBuilderAPI_Sewing(1e-6)
    for f in faces:
        sw.Add(f)
    sw.Perform()
    return sw.SewedShape()


def _fuse_all(solids):
    cur = solids[0]
    for s in solids[1:]:
        res = safe_boolean("UNION", cur, s)
        if res is not None and not res.IsNull():
            cur = res
    return ensure_outward(_single_solid(unify(cur)))


def _solids(shape):
    out = []
    exp = TopExp_Explorer(shape, TopAbs_SOLID)
    while exp.More():
        out.append(exp.Current())
        exp.Next()
    return out


def extrude_tool(base, kind, dist, direction=None, sym=False):
    """base (yüz ya da kabuk) → katı.

    LINEAR: base, direction * dist boyunca prizma (sym: ortadan iki yana).
    THICK : base kendi normalleri boyunca dist kalınlık kazanır (şekil korunur; eğri
            yüzde her nokta kendi normaline gider — 'kabuk ekstrüzyonu'). dist < 0: içe.
    """
    from OCP.gp import gp_Vec
    if abs(dist) < 1e-12:
        raise CadError("Model kaynaklı: ekstrüzyon mesafesi sıfır")
    if kind == "LINEAR":
        from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism
        from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
        d = np.asarray(direction, float)
        d = d / max(float(np.linalg.norm(d)), 1e-15)
        vec = d * dist
        src = base
        if sym:
            tr = gp_Trsf()
            tr.SetTranslation(gp_Vec(*map(float, -0.5 * vec)))
            src = BRepBuilderAPI_Transform(base, tr, True).Shape()
        mk = BRepPrimAPI_MakePrism(src, gp_Vec(*map(float, vec)), True)
        mk.Build()
        if not mk.IsDone():
            raise CadError("Model kaynaklı: prizma kurulamadı")
        out = mk.Shape()
    elif kind == "THICK":
        from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeThickSolid
        src = base
        t = float(dist)
        if sym:
            from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffsetShape
            mo = BRepOffsetAPI_MakeOffsetShape()
            mo.PerformBySimple(base, -0.5 * t)
            if not mo.IsDone():
                raise CadError("Model kaynaklı: iki yönlü kalınlaştırma için yüzey "
                               "ötelenemedi; tek yönlü dene")
            src = mo.Shape()
        mk = BRepOffsetAPI_MakeThickSolid()
        mk.MakeThickSolidBySimple(src, t)
        mk.Build()
        if not mk.IsDone():
            raise CadError("Model kaynaklı: yüzey kalınlaştırılamadı — kalınlık yüzeyin en "
                           "küçük eğrilik yarıçapından büyük olabilir; kalınlığı küçült ya da "
                           "Doğrusal ekstrüzyonu dene")
        out = mk.Shape()
    else:
        raise CadError(f"Bilinmeyen ekstrüzyon türü: {kind}")
    sols = _solids(out)
    if not sols:
        try:
            out = shell_to_solid(out)
        except Exception:
            pass
        sols = _solids(out)
    if not sols:
        raise CadError("Model kaynaklı: ekstrüzyon kapalı hacim vermedi")
    res = sols[0] if len(sols) == 1 else _fuse_all(sols)
    return ensure_outward(res)          # kalınlaştırma içi dışa dönük katı verebiliyor


def apply_extrude(shape, picks, p, tol, mirrors=None, smooth=True, preview=False):
    """Ekstrüzyon aşaması. picks: [{"co","nrm"}] (dünya), p: {"kind","dist","flip","sym",
    "op","scope","mirror"}. (gövde, ok, bilgi, araçlar)"""
    kind = p.get("kind", "LINEAR")
    op = p.get("op", "UNION")
    dist = float(p.get("dist", 0.0))
    scope = p.get("scope", "FACE")
    solid_body = _has_solid(shape)
    faces = []
    for pk in picks:
        f = face_at(shape, pk["co"], pk["nrm"], tol)
        if f is None:
            raise CadError("Model kaynaklı: seçilen yüz gövdede bulunamadı (gövde değişmiş "
                           "olabilir) — yüzü yeniden seç")
        if not any(f.IsSame(g) for g in faces):
            faces.append(f)
    if scope == "BODY" or not faces:
        base = shape if not solid_body else None
        if base is None:
            raise CadError("Model kaynaklı: kapalı katının tamamı ekstrüde edilemez; bir yüz "
                           "seç (Kapsam: Seçilen yüz)")
    else:
        base = _shell_of(faces)
    sign = -1.0 if op == "CUT" else 1.0
    if p.get("flip"):
        sign = -sign
    sym = bool(p.get("sym"))
    if kind == "LINEAR" and scope != "BODY" and len(faces) > 1:
        # her yüz kendi normali boyunca (üst + yan yüz gibi farklı yönlü seçimler)
        tools = []
        for f, pk in zip(faces, picks):
            tools.append(extrude_tool(f, kind, sign * dist, pk["nrm"], sym))
        tool = tools[0]
    else:
        n0 = np.asarray(picks[0]["nrm"], float) if picks else None
        t = sign * dist
        if kind == "THICK":
            # kalınlaştırma yüzün kendi normaline gider: seçilen (bakılan) yöne çevir
            ref = faces[0] if faces else (_shape_faces(shape) or [None])[0]
            if ref is not None and n0 is not None:
                fn = _face_normal(ref, picks[0]["co"])
                if fn is not None and float(np.dot(fn, n0)) < 0:
                    t = -t
        tool = extrude_tool(base, kind, t, n0 if n0 is not None else
                            _face_normal(_shape_faces(base)[0],
                                         _face_center(_shape_faces(base)[0])), sym)
        tools = [tool]
    if p.get("mirror") and mirrors:
        tools = mirror_copies(tool, mirrors)
    word = "doğrusal" if kind == "LINEAR" else "kalınlaştırma"
    if not solid_body:
        if scope == "BODY" or len(faces) == len(_shape_faces(shape)):
            out = tools[0] if len(tools) == 1 else _fuse_all(tools)
            v = volume(out)
            return out, True, (f"açık yüzey gövdesi {word} ile katılaştırıldı · hacim "
                               f"{v:.4g}" if v else f"açık yüzey {word} ile katılaştırıldı"), tools
        rest = [g for g in _shape_faces(shape) if not any(g.IsSame(f) for f in faces)]
        bb = BRep_Builder()
        comp = TopoDS_Compound()
        bb.MakeCompound(comp)
        for g in rest:
            bb.Add(comp, g)
        for t in tools:
            bb.Add(comp, t)
        return comp, True, (f"açık kabuk: {len(faces)} yüz {word} ile katılaştırıldı (kalan "
                            "yüzeyler açık)"), tools
    shape2, ok, info = apply_boolean(shape, tools, op, 0.0, "ALL", tol, smooth, preview=preview)
    try:
        dv = volume(shape2) - volume(shape)
        import re
        info = re.sub(r"hacim [-+]?[0-9.]+%", f"hacim {dv:+.4g}", info)
    except Exception:
        pass
    return shape2, ok, f"{len(faces)} yüz · {word} · " + info, tools


# ---------------------------------------------------------------- v0.53.0: Ana Yüzey / Oyuk

def network_faces(segs, opts, preview, tol):
    """Eğri ağından tek yüzey (+ oyuk duvarları). (yüzler, açıklama, dudaklar)."""
    from . import netsurf
    return netsurf.network_faces(segs, opts, preview, tol)


def apply_lips(shape, lips, mirrors, tol):
    from . import netsurf
    return netsurf.apply_lips(shape, lips, mirrors, tol, fillet_edges)
