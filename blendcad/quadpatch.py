"""Dörtgen yamalara bölme (v0.48.0) — Alias / sınıf-A modelleyicilerdeki gibi.

N kenarlı (N ≠ 4) bir döngü tek bir "zar" (Dolgu) ya da noktaya inmiş Coons yerine N tane
4 kenarlı yamaya bölünür:

    * her kenar yay uzunluğunun ortasından ikiye bölünür (M_i),
    * döngünün ortasına bir merkez noktası (C) konur: döngü ortalama düzlemine izdüşürülür,
      merkez 2B'de bütün kolların bölgenin içinde kalıp birbirini kesmediği ve merkezdeki
      açıların en dengeli olduğu yere; yüksekliği / normali her kenar ortasından karşıya
      uzanan, uçlarda sınırın teğet düzlemine teğet daire benzeri "çapraz eğrilerden"
      (küre üzerinde tam),
    * her M_i'den C'ye bir "kol" eğrisi çekilir (M_i'de kenara dik ve kenarın teğet
      düzleminde, içeri doğru; C'de merkez teğet düzleminde; 2B'de içbükey bölgede kıvrılır),
    * köşe i'nin yaması: [kenar i-1'in ikinci yarısı, kenar i'nin ilk yarısı, kol i, kol i-1].

Kollar boyunca iki komşu alt yama aynı normal fonksiyonunu kullanır (M_i normali ile merkez
normali dönme-minimum çerçeveyle taşınıp harmanlanır), böylece aralarında G1 yapı gereği
sağlanır; merkezde bütün kollar aynı teğet düzleminde olduğu için merkez de pürüzsüzdür.

Ölçüm (devkit/tools/occ_quad_check.py, küre üzerinde büyük çember yamaları, 3-7 kenar):
küreden sapma %0,4–1, normal ≤ 1,7°; Dolgu %13–63 / 15–34°, N-kenarlı %1,2–31 / 2–21°.

Bu modül bpy / OCC kullanmaz (yalnızca numpy); yüzeyler geometry.Builder._quads'ta kurulur.
"""
import math

import numpy as np

SPLIT_SAMPLES = 64        # kenar bölmede segment başına yay uzunluğu örneği
SPOKE_SAMPLES = 33        # kol boyunca normal tablosu
SPOKE_OUT = 0.40          # kol kenardan dik çıkış tutamacı (kiriş oranı)
SPOKE_OUTS = (0.40, 0.28, 0.18, 0.10, 0.05)   # sığmazsa sırayla kısaltılır
CENTER_TRIES = 24         # tam denetlenen merkez adayı
SPOKE_IN = 0.30           # kolun merkeze varış tutamacı (kiriş oranı)


def _bez(P, t):
    m = 1.0 - t
    return m * m * m * P[0] + 3 * m * m * t * P[1] + 3 * m * t * t * P[2] + t * t * t * P[3]


def _bez_d(P, t):
    m = 1.0 - t
    return 3 * (m * m * (P[1] - P[0]) + 2 * m * t * (P[2] - P[1]) + t * t * (P[3] - P[2]))


def _cubic4(pts):
    """Segment noktaları (2 ya da 4) → 4×3 kübik bezier."""
    P = np.asarray(pts, dtype=np.float64)
    if len(P) == 4:
        return P.copy()
    a, b = P[0], P[-1]
    return np.array([a, a + (b - a) / 3.0, a + 2.0 * (b - a) / 3.0, b])


def _split(P, t):
    a, b, c, d = P
    ab, bc, cd = a + (b - a) * t, b + (c - b) * t, c + (d - c) * t
    abc, bcd = ab + (bc - ab) * t, bc + (cd - bc) * t
    m = abc + (bcd - abc) * t
    return np.array([a, ab, abc, m]), np.array([m, bcd, cd, d])


def _unit(v):
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-30 else None


def _seg_dict(P, straight):
    P = np.asarray(P, dtype=np.float64)
    if straight:
        return {"p": [tuple(map(float, P[0])), tuple(map(float, P[-1]))]}
    return {"p": [tuple(map(float, q)) for q in P]}


def _is_line(pts):
    return len(pts) == 2


def split_side(side, frac=0.5, snap=0.12):
    """Kenarı (segment listesi, döngü yönünde) yay uzunluğunun frac'ında ikiye böler.
    Bölme noktası bir segment birleşimine snap (kenar boyu oranı) kadar yakınsa oradan
    bölünür (segment bölünmez, tel kafesteki düğüm yeniden kullanılır).
    (ilk yarı, ikinci yarı, bölme noktası, oradaki birim teğet)."""
    P = [_cubic4(sg["p"]) for sg in side]
    lens, tabs = [], []
    for Q in P:
        ts = np.linspace(0.0, 1.0, SPLIT_SAMPLES + 1)
        S = np.array([_bez(Q, t) for t in ts])
        cum = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(S, axis=0), axis=1))])
        lens.append(float(cum[-1]))
        tabs.append((ts, cum))
    tot = sum(lens)
    if tot < 1e-12:
        return None
    target = frac * tot
    joints = np.concatenate([[0.0], np.cumsum(lens)])
    # birleşime yakınsa oradan
    if len(side) > 1:
        k = int(np.argmin(np.abs(joints[1:-1] - target))) + 1
        if abs(joints[k] - target) <= snap * tot:
            first, second = list(side[:k]), list(side[k:])
            q = np.asarray(side[k]["p"][0], dtype=np.float64)
            T = _unit(_bez_d(P[k], 0.0) + _bez_d(P[k - 1], 1.0))
            if T is None:
                T = _unit(P[k][-1] - P[k][0])
            return first, second, q, T
    k = min(int(np.searchsorted(joints, target, side="right")) - 1, len(P) - 1)
    ts, cum = tabs[k]
    t = float(np.interp(target - joints[k], cum, ts))
    t = min(max(t, 1e-4), 1.0 - 1e-4)
    a, b = _split(P[k], t)
    straight = _is_line(side[k]["p"])
    first = list(side[:k]) + [_seg_dict(a, straight)]
    second = [_seg_dict(b, straight)] + list(side[k + 1:])
    T = _unit(_bez_d(P[k], t))
    return first, second, a[-1].copy(), T


def _rmf(X, T, r0):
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


class Spoke:
    """M → C kol eğrisi (kübik bezier) ve boyunca birim normal tablosu."""

    def __init__(self, P, n0, n1):
        self.P = P
        ts = np.linspace(0.0, 1.0, SPOKE_SAMPLES)
        X = np.array([_bez(P, t) for t in ts])
        T = [_unit(_bez_d(P, t)) for t in ts]
        if any(t is None for t in T):
            raise ValueError("kol eğrisi tekil")
        n0 = n0 - float(np.dot(n0, T[0])) * T[0]
        n1 = n1 - float(np.dot(n1, T[-1])) * T[-1]
        n0, n1 = _unit(n0), _unit(n1)
        if n0 is None or n1 is None:
            raise ValueError("kol normali tanımsız")
        fw = _rmf(X, T, n0)
        bw = _rmf(X[::-1], [-t for t in T[::-1]], n1)[::-1]
        rows = []
        for k, t in enumerate(ts):
            h = t * t * (3.0 - 2.0 * t)
            a, b = fw[k], bw[k]
            if float(np.dot(a, b)) < 0:
                b = -b
            v = (1.0 - h) * a + h * b
            v = _unit(v - float(np.dot(v, T[k])) * T[k])
            if v is None:
                raise ValueError("kol normali tanımsız")
            rows.append(v)
        self.X = X
        self.N = np.array(rows)

    def normal_at(self, p):
        """p noktasına en yakın kol örneğindeki normal (iki örnek arası doğrusal)."""
        d = np.linalg.norm(self.X - p, axis=1)
        k = int(np.argmin(d))
        if k == 0:
            j = 1
        elif k == len(self.X) - 1:
            j = k - 1
        else:
            j = k + 1 if d[k + 1] < d[k - 1] else k - 1
        a, b = self.X[k], self.X[j]
        ab = b - a
        f = float(np.dot(p - a, ab) / max(float(np.dot(ab, ab)), 1e-300))
        f = min(max(f, 0.0), 1.0)
        v = (1.0 - f) * self.N[k] + f * self.N[j]
        return v / max(float(np.linalg.norm(v)), 1e-300)


def _arc_handle(chord, d0, d1):
    """Uç teğetleri d0 (çıkış) ve d1 (varış) olan, chord uzunluğundaki daire yayına yakın
    kübiğin tutamaç boyu."""
    c = float(np.clip(np.dot(d0, d1), -1.0, 1.0))
    th = math.acos(c)                      # toplam dönüş açısı
    if th < 1e-6:
        return chord / 3.0
    th = min(th, 0.75 * math.pi)
    R = chord / (2.0 * math.sin(th / 2.0))
    return (4.0 / 3.0) * math.tan(th / 4.0) * R


# ---------------------------------------------------------------- 2B tanım bölgesi
# Döngü ortalama düzlemine izdüşürülür (yükseklik alanı). Merkez bu düzlemde, bütün kolların
# bölgenin içinde kaldığı ve alt yamaların açılarının en dengeli olduğu yere konur; içbükey
# (L biçimli) döngülerde kenar ortalarının ortalaması bölgenin dışına düşebiliyordu.

BOUNDARY_SAMPLES = 24     # kenar başına sınır örneği (2B çokgen, yükseklik alanı)
MIN_SLOPE_COS = 0.15      # sınır normali ortalama düzleme bundan dikse yükseklik alanı olmaz


def _cross_any(A, B, C, D):
    """A[k]–B[k] parçalarından herhangi biri C[m]–D[m] parçalarından birini (uçlar hariç)
    kesiyor mu? Hepsi (K, 2) / (M, 2) dizileri (numpy, vektörel)."""
    A, B = A[:, None, :], B[:, None, :]
    C, D = C[None, :, :], D[None, :, :]

    def cr(o, p, q):
        return (p[..., 0] - o[..., 0]) * (q[..., 1] - o[..., 1]) - \
            (p[..., 1] - o[..., 1]) * (q[..., 0] - o[..., 0])
    d1, d2 = cr(C, D, A), cr(C, D, B)
    d3, d4 = cr(A, B, C), cr(A, B, D)
    return bool(np.any((d1 * d2 < 0) & (d3 * d4 < 0)))


def _inside_all(poly, X):
    """Bütün X noktaları çokgenin içinde mi? (vektörel çift-tek kuralı)"""
    xs, ys = poly[:, 0][None, :], poly[:, 1][None, :]
    xj, yj = np.roll(poly[:, 0], 1)[None, :], np.roll(poly[:, 1], 1)[None, :]
    x0, y0 = X[:, 0][:, None], X[:, 1][:, None]
    cond = (ys > y0) != (yj > y0)
    with np.errstate(divide="ignore", invalid="ignore"):
        xc = (xj - xs) * (y0 - ys) / (yj - ys) + xs
    return bool(np.all(np.count_nonzero(cond & (x0 < xc), axis=1) % 2 == 1))


_BERN = {}


def _bez_many(P, k):
    """Kübik bezierin k+1 eşit parametreli noktası (vektörel)."""
    B = _BERN.get(k)
    if B is None:
        t = np.linspace(0.0, 1.0, k + 1)[:, None]
        m = 1.0 - t
        B = _BERN[k] = np.hstack([m ** 3, 3 * m * m * t, 3 * m * t * t, t ** 3])
    return B @ P


def _inside(poly, x):
    """Nokta çokgenin içinde mi (çift-tek kuralı)?"""
    xs, ys = poly[:, 0], poly[:, 1]
    x0, y0 = x
    j = np.roll(np.arange(len(poly)), 1)
    cond = (ys > y0) != (ys[j] > y0)
    with np.errstate(divide="ignore", invalid="ignore"):
        xc = (xs[j] - xs) * (y0 - ys) / (ys[j] - ys) + xs
    return bool(np.count_nonzero(cond & (x0 < xc)) % 2)


def _simple(poly):
    """Çokgen kendini kesmiyor mu? (komşu kenarlar ortak uçta kesişmez sayılır)"""
    pb = np.roll(poly, -1, axis=0)
    return not _cross_any(poly, pb, poly, pb)


def decompose(sd, normal, mid_normal=None):
    """sd: döngü yönünde sıralı kenarlar (segment listeleri; kenar i, köşe i'den köşe i+1'e).
    normal(i, s): kenar i'nin s ∈ [0, 1] (yay oranı) noktasındaki birim normal (hepsi aynı
    yana bakar). mid_normal(i, p): kenar ortasında kullanılacak normal | None (komşu yüz).

    Döner: {"center": C, "cnormal": Nc, "mids": [M_i], "halves": [(ilk, ikinci)],
            "spokes": [Spoke], "spoke_segs": [seg dict (M_i → C)],
            "quads": [[kenar, kenar, kenar, kenar]], "quality": en küçük açı (derece)}
    Her alt yama döngü yönünde 4 kenar: [ikinci yarı (i-1), ilk yarı (i), kol i (M_i → C),
    kol i-1 ters (C → M_{i-1})]. Bölünemezse ValueError."""
    n = len(sd)
    o, z, e1, e2, poly, NB, _B = _frame(sd, normal)
    nz = NB @ z
    if float(nz.min()) < MIN_SLOPE_COS:
        raise ValueError("yüzey ortalama düzlemine çok dik (yükseklik alanı değil)")
    # --- kenar ortaları
    halves, mids, tans, nrm = [], [], [], []
    for i, side in enumerate(sd):
        got = split_side(side)
        if got is None:
            raise ValueError("kenar noktaya inmiş")
        a, b, m, T = got
        halves.append((a, b))
        mids.append(m)
        tans.append(T)
        nv = mid_normal(i, m) if mid_normal is not None else None
        if nv is None:
            nv = normal(i, _arc_frac(side, m))
        nv = _unit(np.asarray(nv, dtype=np.float64))
        if nv is not None and float(np.dot(nv, z)) < 0:
            nv = -nv
        nrm.append(nv)
    if any(v is None for v in nrm) or any(t is None for t in tans):
        raise ValueError("kenar ortası normali tanımsız")
    return _center_split(sd, normal, o, z, e1, e2, poly, halves, mids, tans, nrm)


def _frame(sd, normal):
    """Döngünün ortalama düzlemi ve o düzleme izdüşen sınır çokgeni:
    (o, z, e1, e2, çokgen (K×2), sınır normalleri (K×3), sınır noktaları (K×3)).
    Katlanırsa ValueError."""
    Bs, Ns = [], []
    for i, side in enumerate(sd):
        P = [_cubic4(sg["p"]) for sg in side]
        pts = []
        for Q in P:
            for t in np.linspace(0.0, 1.0, 9)[(1 if pts else 0):]:
                pts.append(_bez(Q, t))
        pts = np.array(pts)
        cum = np.concatenate([[0.0], np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))])
        L = float(cum[-1])
        if L < 1e-12:
            raise ValueError("kenar noktaya inmiş")
        for s in np.linspace(0.0, 1.0, BOUNDARY_SAMPLES + 1)[:-1]:
            k = int(np.searchsorted(cum, s * L))
            k = min(max(k, 1), len(pts) - 1)
            f = (s * L - cum[k - 1]) / max(cum[k] - cum[k - 1], 1e-300)
            Bs.append(pts[k - 1] + f * (pts[k] - pts[k - 1]))
            Ns.append(normal(i, float(s)))
    B = np.array(Bs)
    NB = np.array(Ns)
    o = B.mean(axis=0)
    area = np.zeros(3)
    for k in range(len(B)):
        area += np.cross(B[k] - o, B[(k + 1) % len(B)] - o)
    z = _unit(area)
    if z is None:
        raise ValueError("döngünün düzlemi tanımsız")
    if float(np.mean(NB @ z)) < 0:
        z = -z
    e1 = _unit(B[0] - o - float(np.dot(B[0] - o, z)) * z)
    if e1 is None:
        e1 = _unit(np.cross(z, [1.0, 0.0, 0.0]))
        if e1 is None:
            e1 = _unit(np.cross(z, [0.0, 1.0, 0.0]))
    e2 = np.cross(z, e1)
    poly = np.stack([(B - o) @ e1, (B - o) @ e2], axis=1)
    if not _simple(poly):
        raise ValueError("döngü ortalama düzlemine katlanmadan izdüşmüyor")
    return o, z, e1, e2, poly, NB, B


def _fits(poly, Q):
    """2B eğri noktaları Q (uçları sınırda) bölgenin içinde ve sınırı kesmiyor mu?"""
    if not _inside_all(poly, Q[1:-1]):
        return False
    # ilk parça (sınırdaki uçtan) denetlenmez: sınır çokgeni eğrinin kirişleri, gerçek
    # kenar ortası kirişin hafif dışında kalabiliyor
    return not _cross_any(Q[1:-1], Q[2:], poly, np.roll(poly, -1, axis=0))


def _lift(v2, nv, z, e1, e2):
    """2B vektörü nv normalli teğet düzleme kaldırır (3B, boyu 2B boyundan uzar)."""
    d = v2[0] * e1 + v2[1] * e2
    dz = -float(np.dot(d, nv)) / float(np.dot(z, nv))
    return d + dz * z


def _center_split(sd, normal, o, z, e1, e2, poly, halves, mids, tans, nrm):
    """Merkezli bölme (v0.48.0): N kenar ortasından tek merkeze N kol."""
    n = len(sd)
    M = np.array(mids)
    m2 = np.stack([(M - o) @ e1, (M - o) @ e2], axis=1)
    corner = np.array([_cubic4(side[0]["p"])[0] for side in sd])
    v2 = np.stack([(corner - o) @ e1, (corner - o) @ e2], axis=1)

    # kenar ortasında 2B içeri yön (kenara dik)
    nin = []
    for i in range(n):
        t2 = np.array([tans[i] @ e1, tans[i] @ e2])
        t2 = t2 / max(float(np.linalg.norm(t2)), 1e-300)
        q = np.array([-t2[1], t2[0]])                 # çokgen saat yönünün tersine: sol içeri
        if not _inside(poly, m2[i] + 1e-4 * float(np.max(np.ptp(poly, axis=0))) * q):
            q = -q
        nin.append(q)
    size = float(np.max(poly.max(axis=0) - poly.min(axis=0)))

    def spoke2(i, c, out=SPOKE_OUT):
        """M_i → c: kenara dik çıkan, merkeze kıvrılan 2B kübik (kontrol noktaları)."""
        L = float(np.linalg.norm(c - m2[i]))
        p1 = m2[i] + out * L * nin[i]
        dc = c - p1
        dc = dc / max(float(np.linalg.norm(dc)), 1e-300)
        p2 = c - SPOKE_IN * L * dc
        return np.array([m2[i], p1, p2, c]), dc

    def curve_pts(P, k=14):
        return _bez_many(P, k)

    def fits(Q):
        return _fits(poly, Q)

    def best_spoke(i, c):
        """Sınırı kesmeyen en uzun dik çıkışlı kol: (P, varış yönü, noktalar) | None."""
        for out in SPOKE_OUTS:
            P, dc = spoke2(i, c, out)
            Q = curve_pts(P)
            if fits(Q):
                return P, dc, Q
        return None

    def score(c, want=False):
        """Merkezdeki kollar arası en küçük açı (radyan); geçersizse -1."""
        if not _inside(poly, c):
            return (-1.0, None) if want else -1.0
        polys, arr, Ps = [], [], []
        for i in range(n):
            got = best_spoke(i, c)
            if got is None:
                return (-1.0, None) if want else -1.0
            Ps.append(got[0])
            arr.append(got[1])
            polys.append(got[2])
        # kollar birbirini kesmemeli
        for i in range(n):
            for j in range(i + 1, n):
                A, Bq = polys[i][:-1], polys[j][:-1]
                if _cross_any(A[:-1], A[1:], Bq[:-1], Bq[1:]):
                    return (-1.0, None) if want else -1.0
        arr = np.array(arr)
        ang = np.arctan2(-arr[:, 1], -arr[:, 0])      # merkezden kola çıkış yönü
        da = np.diff(np.concatenate([ang, ang[:1]]))
        da = (da + 2 * math.pi) % (2 * math.pi)
        if abs(float(da.sum()) - 2 * math.pi) > 1e-6 or float(da.max()) >= math.pi:
            return (-1.0, None) if want else -1.0
        return (float(da.min()), Ps) if want else float(da.min())
    # --- merkez araması: aday ızgara + kenar ortaları / çokgen ağırlık merkezi, sonra daraltma
    lo, hi = poly.min(axis=0), poly.max(axis=0)
    cands = [m2.mean(axis=0), poly.mean(axis=0)]
    for gx in np.linspace(0.04, 0.96, 15):
        for gy in np.linspace(0.04, 0.96, 15):
            c = lo + (hi - lo) * np.array([gx, gy])
            if _inside(poly, c):
                cands.append(c)
    # ön eleme: merkezden kenar ortalarına düz yönler arasındaki en küçük açı (vektörel);
    # tam denetim (eğri kollar) yalnız en iyi adaylarda
    Cn = np.array(cands)
    dirs = m2[None, :, :] - Cn[:, None, :]
    ang = np.arctan2(dirs[..., 1], dirs[..., 0])
    da = (np.diff(np.concatenate([ang, ang[:, :1]], axis=1), axis=1) + 2 * math.pi) % \
        (2 * math.pi)
    pre = np.where(np.abs(da.sum(axis=1) - 2 * math.pi) < 1e-6, da.min(axis=1), -1.0)
    order = list(np.argsort(-pre))
    best, bs, tried = None, -1.0, 0
    for k in order:
        if tried >= CENTER_TRIES and best is not None:
            break
        tried += 1
        sc = score(cands[k])
        if sc > bs:
            best, bs = cands[k], sc
    if bs <= 0:
        for k in order[tried:]:              # zor (içbükey) döngü: bütün adaylar
            sc = score(cands[k])
            if sc > bs:
                best, bs = cands[k], sc
    if bs <= 0:
        raise ValueError("kolların hepsini içeride tutan bir merkez bulunamadı")
    step = (hi - lo) / 14.0
    for _ in range(4):
        step = step * 0.5
        for dx in (-1, 0, 1):
            for dy in (-1, 0, 1):
                c = best + step * np.array([dx, dy])
                sc = score(c)
                if sc > bs:
                    best, bs = c, sc
    c2 = best
    # --- merkez yüksekliği ve normali: her kenar ortasından karşıya (çift N'de karşı kenar
    # ortası, tek N'de karşı köşe) uzanan, uçlarda sınırın teğet düzlemine teğet daire benzeri
    # Hermite "çapraz eğrileri". Her eğrinin 2B'de merkeze en yakın noktası alınır; yükseklik
    # bunların ortalaması, normal eğri teğetlerine en dik yön (küre üzerinde tam)
    def lift(v2, nv):
        return _lift(v2, nv, z, e1, e2)
    cnorm = []
    for i in range(n):
        pr = (i - 1) % n
        a_ = _unit(_cubic4(sd[pr][-1]["p"])[3] - _cubic4(sd[pr][-1]["p"])[2])
        b_ = _unit(_cubic4(sd[i][0]["p"])[1] - _cubic4(sd[i][0]["p"])[0])
        cn = None
        if a_ is not None and b_ is not None:
            cn = _unit(np.cross(a_, b_))
        if cn is None or abs(float(np.dot(cn, z))) < MIN_SLOPE_COS:
            cn = normal(i, 0.0)
        cnorm.append(cn if float(np.dot(cn, z)) > 0 else -cn)
    hs, tg, wts = [], [], []
    for i in range(n):
        if n % 2 == 0:
            j = (i + n // 2) % n
            O, On, O2 = M[j], nrm[j], m2[j]
            oin = nin[j]
        else:
            j = (i + (n + 1) // 2) % n                # karşı köşe: kenar j'nin başı
            O, On, O2 = corner[j], cnorm[j], v2[j]
            pa = v2[(j - 1) % n] - O2
            pb = v2[(j + 1) % n] - O2
            # köşeden içeri: komşu iki köşeye yönlerin açıortayı (2B)
            oin = _unit(pa / max(float(np.linalg.norm(pa)), 1e-300) +
                        pb / max(float(np.linalg.norm(pb)), 1e-300))
            if oin is None or not _inside(poly, O2 + 1e-3 * size * oin):
                oin = _unit(c2 - O2)
        if oin is None:
            continue
        t0 = _unit(lift(nin[i], nrm[i]))
        t1 = _unit(lift(-oin, On))
        if t0 is None or t1 is None:
            continue
        chord = float(np.linalg.norm(O - M[i]))
        hl = _arc_handle(chord, t0, t1)
        X = np.array([M[i], M[i] + hl * t0, O - hl * t1, O])
        ts = np.linspace(0.0, 1.0, 201)
        Q = np.array([_bez(X, t) for t in ts])
        q2 = np.stack([(Q - o) @ e1, (Q - o) @ e2], axis=1)
        k = int(np.argmin(np.linalg.norm(q2 - c2, axis=1)))
        dist = float(np.linalg.norm(q2[k] - c2))
        hs.append(float((Q[k] - o) @ z))
        tg.append(_unit(_bez_d(X, float(ts[k]))))
        wts.append(1.0 / (dist + 0.02 * size))
    if not hs:
        raise ValueError("merkez yüksekliği bulunamadı")
    wts = np.array(wts) / sum(wts)
    hc = float(np.dot(wts, hs))
    S = sum(w * np.outer(t, t) for w, t in zip(wts, tg) if t is not None)
    ev, evec = np.linalg.eigh(S)
    Nc = _unit(evec[:, 0])
    if Nc is None:
        raise ValueError("merkez normali tanımsız")
    if float(np.dot(Nc, z)) < 0:
        Nc = -Nc
    if float(np.dot(Nc, z)) < MIN_SLOPE_COS:
        Nc = z.copy()
    C = o + c2[0] * e1 + c2[1] * e2 + hc * z

    _bs, P2s = score(c2, want=True)
    spokes, segs, din = [], [], []
    for i in range(n):
        P2 = P2s[i]
        a0 = _unit(lift(P2[1] - P2[0], nrm[i]))
        a1 = _unit(lift(P2[3] - P2[2], Nc))
        if a0 is None or a1 is None:
            raise ValueError("kol yönü tanımsız")
        # tutamaç boyları daire yayından (3B kiriş ve uç yönleri); 2B kolun tutamaç oranı
        # (kirişin 1/3'üne göre) kadar uzatılır / kısaltılır
        ch2 = max(float(np.linalg.norm(P2[3] - P2[0])), 1e-300)
        ch3 = float(np.linalg.norm(C - M[i]))
        base = _arc_handle(ch3, a0, a1)
        r0 = min(max(float(np.linalg.norm(P2[1] - P2[0])) / (ch2 / 3.0), 0.4), 1.5)
        r1 = min(max(float(np.linalg.norm(P2[3] - P2[2])) / (ch2 / 3.0), 0.4), 1.5)
        P = np.array([M[i], M[i] + r0 * base * a0, C - r1 * base * a1, C])
        spokes.append(Spoke(P, nrm[i], Nc))
        segs.append(_seg_dict(P, False))
        din.append(_unit(a0))
    quads = []
    for i in range(n):
        j = (i - 1) % n
        rev = {"p": list(reversed(segs[j]["p"]))}
        quads.append([halves[j][1], halves[i][0], [segs[i]], [rev]])
    return {"center": C, "cnormal": Nc, "mids": mids, "halves": halves, "spokes": spokes,
            "spoke_segs": segs, "quads": quads, "inward": din, "mnormals": nrm,
            "quality": math.degrees(bs)}


def _arc_frac(side, p):
    """p noktasının kenar boyunca yay oranı (yaklaşık, örneklemeyle)."""
    S, L = [], [0.0]
    for sg in side:
        P = _cubic4(sg["p"])
        for t in np.linspace(0.0, 1.0, 17)[(1 if S else 0):]:
            q = _bez(P, t)
            if S:
                L.append(L[-1] + float(np.linalg.norm(q - S[-1])))
            S.append(q)
    S = np.array(S)
    k = int(np.argmin(np.linalg.norm(S - p, axis=1)))
    return L[k] / max(L[-1], 1e-300)


# ---------------------------------------------------------------- kesitle bölme (v0.55.0)
# Merkezli bölme ince kuyruklu / uzun dallı döngülerde merkez bulamıyor (kuyruğun ucundaki
# kenarın kolu kuyruğun içinden merkeze kıvrılamıyor; oturum kaydı, Civic tampon köşesi).
# Tasarımcının elle yaptığı gibi tek bir kesit eğrisi döngüyü iki dörtgene böler:
#   * 6 kenar: köşe i → karşı köşe i+3 (3 + 3 kenar, her yanda kesitle 4),
#   * 5 kenar: köşe i → karşı kenarın (i+2) ortası (2 kenar + yarım, yarım + 2 kenar).
# Kesit boyunca iki alt yama kollardaki gibi aynı normal tablosunu (Spoke) kullanır: G1.

CUT_OUTS = (0.40, 0.28, 0.18, 0.10)   # kesit uç tutamağı (kiriş oranı), sığmazsa kısaltılır
CUT_MIN_SPLIT = 12.0                  # kesitin sınırla yaptığı açı en az (derece)
CUT_FRACS = (0.5, 0.4, 0.6, 0.3, 0.7)   # 5 kenar: karşı kenarda kesit ucu (yay oranı)
CUT_OFFMID = 20.0                     # ortadan uzaklaşma cezası (derece / oran)
CUT_SHEPARD = 3.0                     # kesit normali: sınır normallerinin 1/d^p ağırlığı
CUT_LOOK = 2                          # köşe yönü: köşeden bu kadar sınır örneği öteye


def _ang(a, b):
    """2B a'dan b'ye saat yönünün tersine açı (radyan, [0, 2π))."""
    return math.atan2(a[0] * b[1] - a[1] * b[0], float(np.dot(a, b))) % (2.0 * math.pi)


def decompose_cut(sd, normal, mid_normal=None):
    """5 / 6 kenarlı döngüyü tek kesitle iki 4 kenarlı alt yamaya bölme adayları, iyiden
    kötüye (her biri decompose ile aynı sözlük; "center" None, "cut" (köşe, karşı kenar /
    köşe)). Kurulunca katlanan aday atlanır (Builder._quads). Aday yoksa ValueError."""
    n = len(sd)
    if n not in (5, 6):
        raise ValueError("kesitle bölme yalnız 5 / 6 kenarlı döngüde")
    o, z, e1, e2, poly, NB, B = _frame(sd, normal)
    if float((NB @ z).min()) < MIN_SLOPE_COS:
        raise ValueError("yüzey ortalama düzlemine çok dik (yükseklik alanı değil)")
    size = float(np.max(np.ptp(poly, axis=0)))
    ccw = float(np.sum(poly[:, 0] * np.roll(poly[:, 1], -1) -
                       poly[:, 1] * np.roll(poly[:, 0], -1))) > 0

    def to2(v):
        return np.array([float(v @ e1), float(v @ e2)])

    def u2(v):
        v = to2(v)
        ln = float(np.linalg.norm(v))
        return v / ln if ln > 1e-30 else None

    def inward(p2, d):
        """d 2B yönü p2'den bölgenin içine bakıyor mu?"""
        return _inside(poly, p2 + 1e-3 * size * d)

    corner = [_cubic4(side[0]["p"])[0] for side in sd]

    def corner_end(k, toward):
        """Köşe k'de içeri bakan kesit yönü (açıortay, karşı uca doğru yatırılmış) ve
        kesitin iki yanında kalan açılar (derece)."""
        # yönler köşeden kenar boyunun ~%8'i ötedeki sınır noktasına (uç türevi kancalı
        # tutamaçta yanıltıyordu)
        K = len(poly) // n
        c = poly[k * K]
        tout = _unit(poly[k * K + CUT_LOOK] - c)
        back = _unit(poly[(k * K - CUT_LOOK) % len(poly)] - c)
        if tout is None or back is None:
            return None
        a, b = (tout, back) if ccw else (back, tout)
        full = _ang(a, b)                          # iç açı
        bis = np.array([math.cos(full / 2), math.sin(full / 2)])
        bis = np.array([a[0] * bis[0] - a[1] * bis[1], a[1] * bis[0] + a[0] * bis[1]])
        d = _unit(bis + toward)
        if d is None or not inward(to2(corner[k] - o), d):
            d = bis
        s1 = _ang(a, d)
        return d, math.degrees(min(s1, full - s1))

    cands = []
    pairs = [(i, (i + 3) % n, None) for i in range(3)] if n == 6 else         [(i, (i + 2) % n, f) for i in range(5) for f in CUT_FRACS]
    for i, j, frac in pairs:
        A3 = corner[i]
        if n == 6:
            B3 = corner[j]
            half = None
        else:
            half = split_side(sd[j], frac, snap=0.04)
            if half is None:
                continue
            B3 = half[2]
        A2, B2 = to2(A3 - o), to2(B3 - o)
        ch = B2 - A2
        L2 = float(np.linalg.norm(ch))
        if L2 < 1e-9 * max(size, 1e-30):
            continue
        ch = ch / L2
        ga = corner_end(i, ch)
        if ga is None:
            continue
        dA, sA = ga
        if n == 6:
            gb = corner_end(j, -ch)
            if gb is None:
                continue
            dB, sB = gb
        else:
            T = u2(half[3])
            if T is None:
                continue
            q = np.array([-T[1], T[0]])
            if not inward(B2, q):
                q = -q
            dB = _unit(q - ch)                      # dik çıkış, karşı uca yatırılmış
            if dB is None or not inward(B2, dB):
                dB = q
            a = math.degrees(math.acos(min(1.0, max(-1.0, float(np.dot(T, dB))))))
            sB = min(a, 180.0 - a)
        qual = min(sA, sB)
        if qual < CUT_MIN_SPLIT:
            continue
        for out in CUT_OUTS:
            P2 = np.array([A2, A2 + out * L2 * dA, B2 + out * L2 * dB, B2])
            Q = _bez_many(P2, 24)
            if _inside_all(poly, Q[1:-1]) and                     not _cross_any(Q[1:-2], Q[2:-1], poly, np.roll(poly, -1, axis=0)):
                # kenar ortasından uzaklaşan bölme hafifçe cezalı
                rank = qual - (0.0 if frac is None else CUT_OFFMID * abs(frac - 0.5))
                cands.append((rank, qual, i, j, dA, dB, half, A3, B3, out))
                break
    if not cands:
        raise ValueError("döngüyü ikiye bölen bir kesit bulunamadı")
    cands.sort(key=lambda c: -c[0])
    out_list = []
    for _rank, qual, i, j, dA, dB, half, A3, B3, out in cands:
        try:
            out_list.append(_cut_dec(sd, normal, mid_normal, z, e1, e2, B, NB, qual, i, j,
                                     dA, dB, half, A3, B3, out))
        except ValueError:
            continue
    if not out_list:
        raise ValueError("kesit uçlarında normal / yön tanımsız")
    return out_list


def _cut_dec(sd, normal, mid_normal, z, e1, e2, B, NB, qual, i, j, dA, dB, half, A3, B3,
             out):
    """Seçilen 2B kesitten 3B kesit eğrisi ve iki alt yama (decompose sözlüğü)."""
    n = len(sd)
    # uçlarda sınırın teğet düzleminde, daire yayı benzeri tutamaçlar
    nA = _unit(np.asarray(normal(i, 0.0), dtype=np.float64))
    if n == 6:
        nB = _unit(np.asarray(normal(j, 0.0), dtype=np.float64))
    else:
        nB = mid_normal(j, B3) if mid_normal is not None else None
        if nB is None:
            nB = normal(j, _arc_frac(sd[j], B3))
        nB = _unit(np.asarray(nB, dtype=np.float64))
    if nA is None or nB is None:
        raise ValueError("kesit ucunda normal tanımsız")
    nA = nA if float(np.dot(nA, z)) > 0 else -nA
    nB = nB if float(np.dot(nB, z)) > 0 else -nB
    a0 = _unit(_lift(dA, nA, z, e1, e2))
    a1 = _unit(_lift(-dB, nB, z, e1, e2))
    if a0 is None or a1 is None:
        raise ValueError("kesit yönü tanımsız")
    base = _arc_handle(float(np.linalg.norm(B3 - A3)), a0, a1)
    r = min(max(3.0 * out, 0.4), 1.5)
    P = np.array([A3, A3 + r * base * a0, B3 - r * base * a1, B3])
    spoke = Spoke(P, nA, nB)
    _shepard(spoke, B, NB, nA, nB, z)
    seg = _seg_dict(P, False)
    rev = {"p": list(reversed(seg["p"]))}
    halves = [(list(side), []) for side in sd]
    if n == 6:
        qa = [sd[i], sd[(i + 1) % n], sd[(i + 2) % n], [rev]]
        qb = [sd[j], sd[(j + 1) % n], sd[(j + 2) % n], [seg]]
    else:
        h1, h2 = half[0], half[1]
        halves[j] = (h1, h2)
        qa = [sd[i], sd[(i + 1) % n], h1, [rev]]
        qb = [h2, sd[(i + 3) % n], sd[(i + 4) % n], [seg]]
    return {"center": None, "cnormal": None, "mids": [], "halves": halves, "spokes": [spoke],
            "spoke_segs": [seg], "quads": [qa, qb], "inward": [], "mnormals": [],
            "quality": qual, "cut": (i, j)}


def _shepard(spoke, B, NB, nA, nB, z):
    """Kesit boyunca normal: uçlarda köşe normali, arada sınır normallerinin uzaklıkla
    ağırlıklı ortalaması (Shepard). Yalnız uçlardan taşınan normal, kesite yakın uzun bir
    kenarın normalinden 20°'ye kadar ayrılıyor, aradaki dar alt yama keskin bükülüyordu."""
    X = spoke.X
    ts = np.linspace(0.0, 1.0, len(X))
    rows = []
    for k, x in enumerate(X):
        T = _unit(_bez_d(spoke.P, float(ts[k])))
        d = np.linalg.norm(B - x, axis=1)
        w = 1.0 / np.maximum(d, 1e-9 * (1.0 + float(np.max(d)))) ** CUT_SHEPARD
        v = (w[:, None] * NB).sum(axis=0)
        # uçlara yakın köşe normaline yumuşakça geçilir (iki alt yama ve sınır köşede uyuşsun)
        h = ts[k]
        ea = (1.0 - h) ** 4
        eb = h ** 4
        v = _unit(v)
        if v is None or T is None:
            return
        v = (1.0 - ea - eb) * v + ea * nA + eb * nB
        v = v - float(np.dot(v, T)) * T
        v = _unit(v)
        if v is None:
            return
        rows.append(v if float(np.dot(v, z)) > 0 else -v)
    spoke.N = np.array(rows)
