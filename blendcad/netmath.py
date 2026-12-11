"""v0.53.0: Ana Yüzey (eğri ağından tek yüzey) matematiği — bpy / OCC'siz, yalnız numpy.

Akış:
  1. `build_curves`  segmentleri eğrilere zincirler: bir düğümde iki uç ancak teğet
     sürekliyse (açı < SMOOTH_DEG) birleşir; köşeler ve T / X birleşimleri eğriyi böler
     (X birleşiminde düz geçen iki kol yine birleşir).
  2. `split_holes`   kimseye dokunmayan kapalı döngüler delik (oyuk ağzı) olur.
  3. `families`      eğriler kesişimlerine göre iki yöne (U / V) ayrılır: aynı yöndekiler
     kesişmez, farklı yöndekiler bir kez kesişir (Gordon ağı). Sıralanır, yönlendirilir.
  4. `gordon_grid`   Gordon yüzeyi (Coons'un çok eğrili genellemesi) sık bir ızgarada:
        S = Σ f_i(u) φ_i(v) + Σ g_j(v) ψ_j(u) − Σ P_ij φ_i(v) ψ_j(u)
     f_i U eğrileri (kesişimlerde u_j parametresine gelecek biçimde C2 yeniden
     parametrelenir), φ / ψ doğal kübik spline kardinal fonksiyonları.
Izgara OCC tarafında tek bir B-spline yüzeye uydurulur (netsurf.py)."""
import math

import numpy as np

SMOOTH_DEG = 30.0          # bu açının altındaki birleşim teğet sayılır (eğri sürer)
SUB = 48                   # segment başına örnek (yay uzunluğu tablosu)


class NetError(Exception):
    pass


# ---------------------------------------------------------------- segment

def cubic(p):
    """Segment noktaları (2: doğru, 4: bezier) → (4, 3) kübik bezier."""
    P = np.asarray([np.asarray(q, dtype=np.float64) for q in p])
    if len(P) == 4:
        a, b = P[0], P[3]
        ch = b - a
        L = float(np.linalg.norm(ch))
        if L > 1e-12:              # düz segment (sıfır / doğrultudaki tutamaçlar): tekil uç
            off = max(float(np.linalg.norm(np.cross(P[1] - a, ch))),     # teğeti olmasın
                      float(np.linalg.norm(np.cross(P[2] - a, ch)))) / L
            if off <= 1e-9 * max(L, 1.0):
                P = P[[0, 3]]
    if len(P) == 2:
        a, b = P
        return np.array([a, a + (b - a) / 3.0, a + (b - a) * 2.0 / 3.0, b])
    return P[:4].copy()


def bez(P, t):
    t = np.asarray(t, dtype=np.float64)[..., None]
    s = 1.0 - t
    return s ** 3 * P[0] + 3 * s * s * t * P[1] + 3 * s * t * t * P[2] + t ** 3 * P[3]


def bez_d(P, t):
    t = np.asarray(t, dtype=np.float64)[..., None]
    s = 1.0 - t
    return 3 * s * s * (P[1] - P[0]) + 6 * s * t * (P[2] - P[1]) + 3 * t * t * (P[3] - P[2])


def _bezv(P, t):
    """Nokta başına ayrı kontrol noktalarıyla (P: (N, 4, 3), t: (N,)) bezier."""
    t = t[:, None]
    u = 1.0 - t
    return u ** 3 * P[:, 0] + 3 * u * u * t * P[:, 1] + 3 * u * t * t * P[:, 2] + t ** 3 * P[:, 3]


def _speed(P, t):
    t = t[:, None]
    u = 1.0 - t
    d = 3 * u * u * (P[:, 1] - P[:, 0]) + 6 * u * t * (P[:, 2] - P[:, 1]) + \
        3 * t * t * (P[:, 3] - P[:, 2])
    return np.linalg.norm(d, axis=1)


def _unit(v):
    n = float(np.linalg.norm(v))
    return v / n if n > 1e-15 else v * 0.0


def end_dir(P, end):
    """Segmentin ucundan segmente doğru (düğümden çıkan) birim teğet."""
    if end == 0:
        d = bez_d(P, 0.0)
        if np.linalg.norm(d) < 1e-12:
            d = P[2] - P[0]
        return _unit(d)
    d = bez_d(P, 1.0)
    if np.linalg.norm(d) < 1e-12:
        d = P[3] - P[1]
    return _unit(-d)


# ---------------------------------------------------------------- eğri

class Curve:
    """Yönlü segment zinciri; yay uzunluğu tablosuyla noktaya erişim."""

    def __init__(self, segs, closed=False, src=None):
        self.segs = [np.asarray(s, dtype=np.float64) for s in segs]
        self.closed = closed
        self.src = list(src or [])       # özgün segment sıraları (bilgi için)
        ts = np.linspace(0.0, 1.0, SUB + 1)
        pts, lens, idx = [], [0.0], []
        for k, P in enumerate(self.segs):
            q = bez(P, ts)
            if k == 0:
                pts.append(q[0])
                idx.append((k, 0.0))
            d = np.linalg.norm(np.diff(q, axis=0), axis=1)
            for m in range(1, len(ts)):
                pts.append(q[m])
                lens.append(lens[-1] + d[m - 1])
                idx.append((k, ts[m]))
        self.pts = np.array(pts)
        self.s = np.array(lens)
        self.idx = idx
        self._k = np.array([i[0] for i in idx], dtype=np.int64)
        self._t = np.array([i[1] for i in idx], dtype=np.float64)
        self._P = np.array(self.segs)
        self.length = float(self.s[-1])

    def reversed(self):
        return Curve([P[::-1] for P in self.segs[::-1]], self.closed, self.src[::-1])

    def at(self, s):
        """Yay uzunluğu s'deki noktalar (dizi). Nokta tam eğrinin üstündedir (tablodan sonra
        Newton ile yay uzunluğu tutturulur; vektörel)."""
        s = np.clip(np.atleast_1d(np.asarray(s, dtype=np.float64)), 0.0, self.length)
        j = np.clip(np.searchsorted(self.s, s, side="right") - 1, 0, len(self.s) - 2)
        k0 = self._k[j].copy()
        t0 = self._t[j].copy()
        k1, t1 = self._k[j + 1], self._t[j + 1]
        nxt = k1 != k0                       # tablo segment sınırında: sonraki segmentin başı
        k0[nxt], t0[nxt] = k1[nxt], 0.0
        a = (s - self.s[j]) / np.maximum(self.s[j + 1] - self.s[j], 1e-15)
        t = t0 + (t1 - t0) * a
        P = self._P[k0]                      # (N, 4, 3)
        for _ in range(3):
            tm = 0.5 * (t0 + t)
            arc = (t - t0) / 6.0 * (_speed(P, t0) + 4 * _speed(P, tm) + _speed(P, t))
            sp = _speed(P, t)
            step = np.where(sp > 1e-12, (self.s[j] + arc - s) / np.maximum(sp, 1e-12), 0.0)
            t = np.clip(t - step, t0, t1)
        return _bezv(P, t)

    def closest(self, q):
        """(uzaklık, yay uzunluğu) — q noktasına en yakın yer (tablo + yerel sık örnek)."""
        d = np.linalg.norm(self.pts - q, axis=1)
        j = int(np.argmin(d))
        lo, hi = self.s[max(j - 1, 0)], self.s[min(j + 1, len(self.s) - 1)]
        for _ in range(3):
            ss = np.linspace(lo, hi, 21)
            dd = np.linalg.norm(self.at(ss) - q, axis=1)
            k = int(np.argmin(dd))
            lo, hi = ss[max(k - 1, 0)], ss[min(k + 1, 20)]
        s = 0.5 * (lo + hi)
        return float(np.linalg.norm(self.at(s)[0] - q)), float(s)


# ---------------------------------------------------------------- 1) zincirleme

def _nodes(segs, tol):
    """Uçları düğümlere toplar. ends[k] = (seg, uç, düğüm)."""
    reps, ends = [], []
    for i, P in enumerate(segs):
        for end in (0, 1):
            p = P[0] if end == 0 else P[3]
            j = next((k for k, r in enumerate(reps) if np.linalg.norm(r - p) <= tol), None)
            if j is None:
                reps.append(p.copy())
                j = len(reps) - 1
            ends.append((i, end, j))
    return reps, ends


def build_curves(segs, tol, smooth_deg=SMOOTH_DEG):
    """Segmentleri (Curve listesi, bileşenler) olarak zincirler. Bileşen = uçları ortak
    düğümle bağlı segment grupları (delik ayırmak için)."""
    segs = [cubic(s) for s in segs]
    reps, ends = _nodes(segs, tol)
    by_node = {}
    for e in ends:
        by_node.setdefault(e[2], []).append(e)
    partner = {}
    cos_lim = math.cos(math.radians(smooth_deg))
    for node, es in by_node.items():
        cands = []
        for a in range(len(es)):
            for b in range(a + 1, len(es)):
                if es[a][0] == es[b][0]:
                    continue
                da = end_dir(segs[es[a][0]], es[a][1])
                db = end_dir(segs[es[b][0]], es[b][1])
                c = -float(np.dot(da, db))           # düz geçişte 1
                if c >= cos_lim:
                    cands.append((-c, a, b))
        used = set()
        for _c, a, b in sorted(cands):
            if a in used or b in used:
                continue
            used.update((a, b))
            ka, kb = es[a][:2], es[b][:2]
            partner[ka], partner[kb] = kb, ka
    # bileşenler (düğüm bağlantısı)
    parent = list(range(len(segs)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    for node, es in by_node.items():
        for e in es[1:]:
            parent[find(e[0])] = find(es[0][0])
    comp = [find(i) for i in range(len(segs))]
    deg = {n: len(es) for n, es in by_node.items()}
    node_of = {(e[0], e[1]): e[2] for e in ends}

    seen, curves = set(), []

    def walk(i, end_in):
        """i segmentine end_in ucundan girip ilerle."""
        out, src = [], []
        while i not in seen:
            seen.add(i)
            P = segs[i]
            out.append(P if end_in == 0 else P[::-1].copy())
            src.append(i)
            nxt = partner.get((i, 1 - end_in))
            if nxt is None:
                return out, src, False
            i, end_in = nxt
        return out, src, True
    for i in range(len(segs)):                 # önce açık uçlardan
        for end in (0, 1):
            if i in seen or (i, end) in partner:
                continue
            out, src, _cl = walk(i, end)
            curves.append(Curve(out, False, src))
    for i in range(len(segs)):                 # kalanlar kapalı döngü
        if i in seen:
            continue
        out, src, _cl = walk(i, 0)
        curves.append(Curve(out, True, src))
    info = {"comp": comp, "deg": deg, "node_of": node_of, "reps": reps, "segs": segs}
    return curves, info


# ---------------------------------------------------------------- 2) delikler

def _seg_dist(pts, polys):
    """Noktaların çoklu çizgilere (her biri (k, 3)) en küçük uzaklığı."""
    A = np.vstack([q[:-1] for q in polys])
    AB = np.vstack([q[1:] for q in polys]) - A
    L2 = np.maximum((AB * AB).sum(1), 1e-30)
    best = float("inf")
    for p in pts:
        t = np.clip(((p - A) * AB).sum(1) / L2, 0.0, 1.0)
        best = min(best, float(np.min(np.linalg.norm(A + AB * t[:, None] - p, axis=1))))
    return best


def split_holes(segs, tol):
    """(ağ segmentleri, delik döngüleri). Delik: her düğümü 2 dereceli tek bir döngü olan ve
    başka hiçbir segmente dokunmayan bileşen. Ağ boş kalırsa en büyük döngü ağ (sınır) olur.
    Döngüler yönlü kübik segment listeleri olarak döner."""
    cs = [cubic(s) for s in segs]
    _curves, info = build_curves(cs, tol, smooth_deg=180.0)
    comp, deg, node_of = info["comp"], info["deg"], info["node_of"]
    groups = {}
    for i, c in enumerate(comp):
        groups.setdefault(c, []).append(i)
    samples = {i: bez(P, np.linspace(0, 1, 33)) for i, P in enumerate(cs)}
    allp = np.vstack(list(samples.values())) if samples else np.zeros((1, 3))
    near = max(4.0 * tol, 2e-3 * float(np.linalg.norm(np.ptp(allp, axis=0))))
    loops = []
    for c, ids in groups.items():
        nodes = {node_of[(i, e)] for i in ids for e in (0, 1)}
        if any(deg[n] != 2 for n in nodes):
            continue
        pts = np.vstack([samples[i] for i in ids])
        others = [i for i in range(len(cs)) if comp[i] != c]
        if others:
            op = np.vstack([samples[i] for i in others])
            if _seg_dist(op, [samples[i] for i in ids]) <= near or \
                    _seg_dist(pts, [samples[i] for i in others]) <= near:
                continue
        ext = float(np.linalg.norm(pts.max(0) - pts.min(0)))
        loops.append((ext, c, ids))
    hole_ids = set()
    holes = []
    rest = [i for i in range(len(cs))]
    if loops and len({comp[i] for i in rest}) == len(loops):
        loops.sort(key=lambda x: -x[0])        # hepsi döngü: en büyüğü sınır
        loops = loops[1:]
    for _ext, c, ids in loops:
        hole_ids.update(ids)
        holes.append(order_loop([cs[i] for i in ids], tol))
    net = [cs[i] for i in range(len(cs)) if i not in hole_ids]
    return net, holes


def order_loop(segs, tol):
    """Kapalı döngünün segmentlerini uç uca, yönlü sıralar."""
    rest = [np.asarray(s) for s in segs]
    out = [rest.pop(0)]
    while rest:
        tail = out[-1][3]
        for k, P in enumerate(rest):
            if np.linalg.norm(P[0] - tail) <= tol * 4:
                out.append(rest.pop(k))
                break
            if np.linalg.norm(P[3] - tail) <= tol * 4:
                out.append(rest.pop(k)[::-1].copy())
                break
        else:
            raise NetError("Delik döngüsü kapalı değil")
    return out


# ---------------------------------------------------------------- 3) yönler

def _crossing(a, b):
    """İki eğrinin en yakın geçişi: (uzaklık, s_a, s_b, nokta)."""
    d = np.linalg.norm(a.pts[:, None, :] - b.pts[None, :, :], axis=2)
    ia, ib = np.unravel_index(int(np.argmin(d)), d.shape)
    sa, sb = a.s[ia], b.s[ib]
    for _ in range(6):                          # dönüşümlü en yakın nokta
        _da, sa = a.closest(b.at(sb)[0])
        _db, sb = b.closest(a.at(sa)[0])
    pa, pb = a.at(sa)[0], b.at(sb)[0]
    return float(np.linalg.norm(pa - pb)), sa, sb, 0.5 * (pa + pb)


def families(curves, tol):
    """(U eğrileri, V eğrileri, kesişim tablosu X[i][j] = (s_u, s_v, nokta, uzaklık)).
    U eğrileri V boyunca, V eğrileri U boyunca sıralı; eğriler artan yönde."""
    curves = [c for c in curves if c.length > tol]
    n = len(curves)
    if n < 4:
        raise NetError(f"Ana yüzey için en az 4 eğri (2 × 2) gerekir; {n} eğri bulundu "
                       "(sınırın köşeleri belirgin mi?)")
    if any(c.closed for c in curves):
        raise NetError("Ağda köşesiz kapalı eğri var: sınır döngüsü 4 köşeli olmalı (ya da "
                       "kapalı eğri bir delik olmalı, başka eğriye dokunmamalı)")
    size = max(float(np.linalg.norm(np.ptp(np.vstack([c.pts for c in curves]), axis=0))), 1e-9)
    near = max(4.0 * tol, 2e-3 * size)
    X = {}
    adj = [[] for _ in range(n)]
    for a in range(n):
        for b in range(a + 1, n):
            d, sa, sb, p = _crossing(curves[a], curves[b])
            if d <= near:
                X[(a, b)] = (sa, sb, p, d)
                X[(b, a)] = (sb, sa, p, d)
                adj[a].append(b)
                adj[b].append(a)
    col = [-1] * n
    col[0] = 0
    queue = [0]
    while queue:
        a = queue.pop()
        for b in adj[a]:
            if col[b] < 0:
                col[b] = 1 - col[a]
                queue.append(b)
            elif col[b] == col[a]:
                raise NetError("Eğriler iki yönlü bir ızgara oluşturmuyor (aynı yöndeki iki "
                               "eğri birbirini kesiyor ya da uç uca köşeyle birleşiyor)")
    if any(c < 0 for c in col):
        raise NetError("Ağda diğerlerine dokunmayan eğri var")
    A = [i for i in range(n) if col[i] == 0]
    B = [i for i in range(n) if col[i] == 1]
    if len(A) < 2 or len(B) < 2:
        raise NetError("Her yönde en az 2 eğri gerekir")
    for a in A:
        for b in B:
            if (a, b) not in X:
                raise NetError(f"Ağ eksik: {len(A)} × {len(B)} ızgarada bir eğri diğer yöndeki "
                               "bir eğriyi kesmiyor (her eğri karşı yöndeki her eğriyi "
                               "kesmeli; sınıra kadar uzanmalı)")
    curves = list(curves)

    def s_on(i, j):
        return X[(i, j)][0]

    def flip(i):
        curves[i] = curves[i].reversed()
        L = curves[i].length
        for k in list(X):
            if k[0] == i:
                sa, sb, p, d = X[k]
                X[k] = (L - sa, sb, p, d)
            elif k[1] == i:
                sa, sb, p, d = X[k]
                X[k] = (sa, L - sb, p, d)
    # B'yi A[0] boyunca sırala, A'ları B[0]→B[-1] yönüne çevir; sonra simetriği
    B.sort(key=lambda j: s_on(A[0], j))
    for i in A:
        if s_on(i, B[0]) > s_on(i, B[-1]):
            flip(i)
    A.sort(key=lambda i: s_on(B[0], i))
    for j in B:
        if s_on(j, A[0]) > s_on(j, A[-1]):
            flip(j)
    for i in A:
        ss = [s_on(i, j) for j in B]
        if any(y <= x for x, y in zip(ss, ss[1:])):
            raise NetError("Ağ eğrileri tutarsız sırada kesişiyor (ızgara kendi üstüne katlanıyor)")
    for j in B:
        ss = [s_on(j, i) for i in A]
        if any(y <= x for x, y in zip(ss, ss[1:])):
            raise NetError("Ağ eğrileri tutarsız sırada kesişiyor (ızgara kendi üstüne katlanıyor)")
    U = [curves[i] for i in A]
    V = [curves[j] for j in B]
    T = [[(X[(i, j)][0], X[(j, i)][0], X[(i, j)][2], X[(i, j)][3]) for j in B] for i in A]
    return U, V, T


# ---------------------------------------------------------------- 4) Gordon

def natural_spline(x, y, xq):
    """Doğal kübik spline (y: (n,) ya da (n, k)) xq'de."""
    x = np.asarray(x, dtype=np.float64)
    y = np.asarray(y, dtype=np.float64)
    n = len(x)
    if n == 2:
        t = (np.asarray(xq) - x[0]) / (x[1] - x[0])
        return np.multiply.outer(1 - t, y[0]) + np.multiply.outer(t, y[1])
    h = np.diff(x)
    A = np.zeros((n, n))
    r = np.zeros((n,) + y.shape[1:])
    A[0, 0] = A[-1, -1] = 1.0
    for i in range(1, n - 1):
        A[i, i - 1], A[i, i], A[i, i + 1] = h[i - 1], 2 * (h[i - 1] + h[i]), h[i]
        r[i] = 6 * ((y[i + 1] - y[i]) / h[i] - (y[i] - y[i - 1]) / h[i - 1])
    M = np.linalg.solve(A, r)
    xq = np.asarray(xq, dtype=np.float64)
    k = np.clip(np.searchsorted(x, xq, side="right") - 1, 0, n - 2)
    hk = h[k]
    a = (x[k + 1] - xq) / hk
    b = (xq - x[k]) / hk
    sh = (slice(None),) + (None,) * (y.ndim - 1)
    return (a[sh] * y[k] + b[sh] * y[k + 1] +
            ((a ** 3 - a)[sh] * M[k] + (b ** 3 - b)[sh] * M[k + 1]) * (hk ** 2 / 6.0)[sh])


def cardinal(knots, xq):
    """(len(xq), n) doğal kübik spline kardinal fonksiyonları."""
    n = len(knots)
    return natural_spline(knots, np.eye(n), xq)


def _monotone(x, y, xq):
    """Fritsch–Carlson monoton kübik Hermite (yedek yeniden parametreleme)."""
    x, y = np.asarray(x, float), np.asarray(y, float)
    h, d = np.diff(x), np.diff(y) / np.diff(x)
    m = np.zeros_like(y)
    m[0], m[-1] = d[0], d[-1]
    for i in range(1, len(x) - 1):
        m[i] = 0.0 if d[i - 1] * d[i] <= 0 else 3 * (h[i - 1] + h[i]) / (
            (2 * h[i] + h[i - 1]) / d[i - 1] + (h[i] + 2 * h[i - 1]) / d[i])
    k = np.clip(np.searchsorted(x, xq, side="right") - 1, 0, len(x) - 2)
    t = (xq - x[k]) / h[k]
    h00, h10 = 2 * t ** 3 - 3 * t ** 2 + 1, t ** 3 - 2 * t ** 2 + t
    h01, h11 = -2 * t ** 3 + 3 * t ** 2, t ** 3 - t ** 2
    return h00 * y[k] + h10 * h[k] * m[k] + h01 * y[k + 1] + h11 * h[k] * m[k + 1]


def reparam(knots, svals, xq):
    """u → yay uzunluğu eşlemesi: kesişimlerde tam (u_j → s_j). C2 doğal spline; monoton
    değilse monoton Hermite."""
    s = natural_spline(knots, svals, xq)
    if np.all(np.diff(s) > 0):
        return s
    return _monotone(knots, svals, np.asarray(xq, float))


def gordon_grid(U, V, T, per=8, nmin=25):
    """Gordon yüzeyi ızgarası. (S (nv, nu, 3), u, v, uyumsuzluk). Satırlar v (U eğrileri
    sırası), sütunlar u (V eğrileri sırası)."""
    n, m = len(U), len(V)
    su = np.array([[T[i][j][0] for j in range(m)] for i in range(n)])   # U_i'de V_j kesişimi
    sv = np.array([[T[i][j][1] for i in range(n)] for j in range(m)])   # V_j'de U_i kesişimi
    nu_ = (su - su[:, :1]) / np.maximum(su[:, -1:] - su[:, :1], 1e-15)
    nv_ = (sv - sv[:, :1]) / np.maximum(sv[:, -1:] - sv[:, :1], 1e-15)
    uk = nu_.mean(axis=0)
    vk = nv_.mean(axis=0)
    uk[0], uk[-1], vk[0], vk[-1] = 0.0, 1.0, 0.0, 1.0
    if np.any(np.diff(uk) <= 1e-9) or np.any(np.diff(vk) <= 1e-9):
        raise NetError("Ağ eğrileri çok sık ya da üst üste")
    nu = max(nmin, per * (m - 1) + 1)
    nv = max(nmin, per * (n - 1) + 1)
    u = np.linspace(0.0, 1.0, nu)
    v = np.linspace(0.0, 1.0, nv)
    F = np.array([U[i].at(reparam(uk, su[i], u)) for i in range(n)])     # (n, nu, 3)
    G = np.array([V[j].at(reparam(vk, sv[j], v)) for j in range(m)])     # (m, nv, 3)
    P = np.array([[T[i][j][2] for j in range(m)] for i in range(n)])     # (n, m, 3)
    mis = max(T[i][j][3] for i in range(n) for j in range(m))
    phi = cardinal(vk, v)            # (nv, n)
    psi = cardinal(uk, u)            # (nu, m)
    S = (np.einsum("ai,ibk->abk", phi, F) + np.einsum("bj,jak->abk", psi, G) -
         np.einsum("ai,bj,ijk->abk", phi, psi, P))
    return S, u, v, float(mis)


LOOP_KINK = 20.0           # tek döngü 4 kenara indirilirken birleşen köşede en çok kırılma (°)


def loop_four(segs, tol):
    """v0.55.0: seçim iç eğrisi olmayan TEK kapalı döngüyse (oturum kaydı: kullanıcı yamanın
    sınırını Ana yüzey'e verdi): (4 eğri | None, köşe sayısı). Döngü en keskin 4 köşesinden
    4 eğriye bölünür (Gordon 2 × 2'de Coons olur); kalan köşelerden biri LOOP_KINK'ten keskinse
    eğriler None (kırık tek B-spline kenarında izlenemez, sınırdan mm'lerce sapıyordu).
    Döngü değilse None."""
    P = [cubic(s) for s in segs]
    if len(P) < 4:
        return None
    try:
        P = order_loop(P, tol)
    except NetError:
        return None
    if np.linalg.norm(P[-1][3] - P[0][0]) > 4 * tol:
        return None
    n = len(P)
    # düğüm k: segment k-1 sonu / segment k başı; düz geçişte -cos = 1
    turn = np.array([-float(np.dot(end_dir(P[k - 1], 1), end_dir(P[k], 0))) for k in range(n)])
    lim = math.cos(math.radians(LOOP_KINK))
    corners = int(np.sum(turn < math.cos(math.radians(SMOOTH_DEG))))
    order = np.argsort(turn)
    if n > 4 and float(turn[order[4]]) < lim:
        return None, corners
    # keskin köşeler (en çok 4) önce; eksik kalanlar yay boyunca seçilenlerden en uzak
    # kavşaklar (yuvarlak / damla döngüde köşeler yan yana düşmesin)
    L = np.r_[0.0, np.cumsum([Curve([q]).length for q in P])]
    tot = float(L[-1])
    cs = [int(k) for k in order[:min(corners, 4)]]
    while len(cs) < 4:
        def gap(k):
            if not cs:
                return -float(k)
            return min(min(abs(L[k] - L[c]), tot - abs(L[k] - L[c])) for c in cs)
        cs.append(max((k for k in range(n) if k not in cs), key=gap))
    cs = sorted(cs)
    out = []
    for m in range(4):
        a, b = cs[m], cs[(m + 1) % 4]
        idx = list(range(a, b)) if b > a else list(range(a, n)) + list(range(0, b))
        out.append(Curve([P[k] for k in idx], False, idx))
    return out, corners


def network_grid(segs, tol, per=8):
    """Segmentlerden (ızgara, u, v, delikler, bilgi). Hata: NetError."""
    net, holes = split_holes(segs, tol)
    if not net:
        raise NetError("Ağ eğrisi yok")
    curves, _info = build_curves(net, tol)
    note = ""
    try:
        U, V, T = families(curves, tol)
    except NetError:
        got = loop_four(net, tol) if len(curves) != 4 else None
        if got is None:
            raise
        four, corners = got
        if four is None:
            raise NetError(f"Seçimde yalnız dış sınır var ({corners} köşeli döngü, iç eğri yok). "
                           "Ana yüzey 4 köşeli sınır ya da iki yönlü kesit eğrileri ister: "
                           "karşılıklı kenarları bağlayan kesitler çiz, ya da bu yama için "
                           "Dörtgen yamalar / Otomatik kullan")
        U, V, T = families(four, tol)
        note = f"yalnız dış sınır: {corners} köşeli döngü 4 kenara bölündü"
    S, u, v, mis = gordon_grid(U, V, T, per=per)
    info = {"nu": len(V), "nv": len(U), "mismatch": mis, "note": note}
    return S, u, v, holes, info


# ---------------------------------------------------------------- oyuk (düzlemsel)

def inward_offset(pts2, dist):
    """Kapalı 2B çokgenin noktalarını içe kaydır (köşede gönye, sınırlı). dist: nokta başına."""
    P = np.asarray(pts2, dtype=np.float64)
    n = len(P)
    area = 0.5 * float(np.sum(P[:, 0] * np.roll(P[:, 1], -1) - np.roll(P[:, 0], -1) * P[:, 1]))
    sgn = 1.0 if area > 0 else -1.0                # saat tersi: iç taraf sol
    out = np.empty_like(P)
    for k in range(n):
        a, b, c = P[k - 1], P[k], P[(k + 1) % n]
        t1, t2 = _unit2(b - a), _unit2(c - b)
        n1 = sgn * np.array([-t1[1], t1[0]])
        n2 = sgn * np.array([-t2[1], t2[0]])
        m = n1 + n2
        if np.linalg.norm(m) < 1e-9:
            m = n1
        m = m / np.linalg.norm(m)
        cosh = max(float(np.dot(m, n1)), 0.35)
        out[k] = b + m * (dist[k] / cosh)
    return out


def _unit2(v):
    n = float(np.hypot(v[0], v[1]))
    return v / n if n > 1e-15 else np.array([1.0, 0.0])


def pocket_bottom(top, d, depth, draft_deg):
    """Oyuk tabanı: üst kenar noktaları (N, 3, kapalı sıra), içe yön d. Taban düzlemi d'ye
    dik, en derin üst noktadan depth kadar ileride; eğim: her nokta duvar yüksekliği ×
    tan(açı) kadar içe. (taban noktaları, düzlem (nokta, normal))."""
    top = np.asarray(top, dtype=np.float64)
    d = _unit(np.asarray(d, dtype=np.float64))
    h0 = float((top @ d).max()) + depth
    hgt = h0 - top @ d
    base = top + np.outer(hgt, d)
    e1 = _unit(np.cross(d, [1.0, 0, 0] if abs(d[0]) < 0.9 else [0, 1.0, 0]))
    e2 = np.cross(d, e1)
    c = base.mean(axis=0)
    p2 = np.c_[(base - c) @ e1, (base - c) @ e2]
    off = hgt * math.tan(math.radians(draft_deg))
    q2 = inward_offset(p2, off) if draft_deg > 1e-9 else p2
    bot = c + np.outer(q2[:, 0], e1) + np.outer(q2[:, 1], e2)
    return bot, (c, d)


# ---------------------------------------------------------------- B-spline uydurma

def knots_uniform(spans, deg=3):
    """Uçları sıkıştırılmış düzgün düğüm vektörü (tam, tekrarlı)."""
    inner = np.linspace(0.0, 1.0, spans + 1)
    return np.r_[[0.0] * deg, inner, [1.0] * deg]


def basis(knots, deg, x):
    """(len(x), n) B-spline taban fonksiyonları (Cox–de Boor)."""
    x = np.asarray(x, dtype=np.float64)
    n = len(knots) - deg - 1
    B = np.zeros((len(x), len(knots) - 1))
    for i in range(len(knots) - 1):
        B[:, i] = (knots[i] <= x) & (x < knots[i + 1])
    last = np.searchsorted(knots, 1.0, side="left") - 1
    B[x >= 1.0, :] = 0.0
    B[x >= 1.0, last] = 1.0
    for d in range(1, deg + 1):
        Bn = np.zeros((len(x), len(knots) - 1 - d))
        for i in range(len(knots) - 1 - d):
            a = knots[i + d] - knots[i]
            b = knots[i + d + 1] - knots[i + 1]
            if a > 0:
                Bn[:, i] += (x - knots[i]) / a * B[:, i]
            if b > 0:
                Bn[:, i] += (knots[i + d + 1] - x) / b * B[:, i + 1]
        B = Bn
    return B[:, :n]


def _solve(Bm, lam):
    n = Bm.shape[1]
    D = np.diff(np.eye(n), 2, axis=0)
    A = Bm.T @ Bm + lam * (D.T @ D)
    return np.linalg.solve(A, Bm.T)


def fit_grid(S, u, v, tol, deg=3, smooth=1e-6, max_spans=None):
    """Izgarayı (nv, nu, 3) kübik B-spline yüzeye en küçük karelerle uydurur (tensör
    çarpım, ikinci fark düzgünleştirmesi). Açıklık sayısı sapma tol altına inene dek ikiye
    katlanır. (kontrol noktaları (cu, cv, 3), u düğümleri, v düğümleri, en büyük sapma)."""
    nv, nu = S.shape[:2]
    lim_u = max_spans or max(4, (nu - 1) // 2)
    lim_v = max_spans or max(4, (nv - 1) // 2)
    su, sv = min(4, lim_u), min(4, lim_v)
    best = None
    while True:
        ku, kv = knots_uniform(su, deg), knots_uniform(sv, deg)
        Bu, Bv = basis(ku, deg, u), basis(kv, deg, v)
        lam_u = smooth * nu / max(Bu.shape[1], 1) ** 3
        lam_v = smooth * nv / max(Bv.shape[1], 1) ** 3
        Lu, Lv = _solve(Bu, lam_u), _solve(Bv, lam_v)
        P = np.einsum("ia,abk,jb->jik", Lv, S, Lu)        # (cu, cv, 3)
        R = np.einsum("ai,jik,bj->abk", Bv, P, Bu) - S
        err = float(np.max(np.linalg.norm(R, axis=2)))
        best = (P, ku, kv, err)
        if err <= tol or (su >= lim_u and sv >= lim_v):
            return best
        su, sv = min(su * 2, lim_u), min(sv * 2, lim_v)
