"""bpy'siz eğri düzgünleştirme ve eğrilik matematiği (v0.47.1, Telleri Düzgünleştir).

Tel kafes eğrileri kübik bezier zincirleridir; çizimden ya da yüzeye uydurmadan gelen
zincirler birleşimlerde yalnızca teğet süreklidir (G1): eğrilik sıçrar (tampon köşesi:
2,8 → 21,8; kısa tutamaçlı düğümde 2366). Yüzey sınırından içeri bu sıçramaları taşır,
zebrada kırık şerit olarak görünür.

Düzgünleştirme düğüm noktalarını YERİNDE bırakır (tel kafes bağlantıları, yamalar, kısıtlar
bozulmaz), yalnızca tutamaçları değiştirir: iki sabit (çapa) düğüm arasındaki düğümlerden
kiriş uzunluğu parametreli, uç türevleri asıl tutamaçlardan alınan (kenetli) kübik spline
geçirilir. Kübik spline C2'dir: her iç düğümde eğrilik süreklidir (G2).
"""
import numpy as np

CORNER_DEG = 3.0          # gelen / giden tutamaç arası bundan büyük açı: köşe (çapa)
STRAIGHT_TOL = 1e-6       # × segment boyu: tutamaçlar kirişteyse segment düz


def bez(P, t):
    m = 1.0 - t
    return m * m * m * P[0] + 3 * m * m * t * P[1] + 3 * m * t * t * P[2] + t * t * t * P[3]


def bez_d(P, t):
    m = 1.0 - t
    return 3 * (m * m * (P[1] - P[0]) + 2 * m * t * (P[2] - P[1]) + t * t * (P[3] - P[2]))


def bez_dd(P, t):
    return 6 * ((1.0 - t) * (P[2] - 2 * P[1] + P[0]) + t * (P[3] - 2 * P[2] + P[1]))


def curvature_vec(P, t):
    """Eğrilik vektörü κ·N (eğrilik merkezine doğru)."""
    d1, d2 = bez_d(P, t), bez_dd(P, t)
    s2 = float(np.dot(d1, d1))
    if s2 < 1e-30:
        return np.zeros(3)
    return (d2 - d1 * (float(np.dot(d1, d2)) / s2)) / s2


def is_straight(P):
    """Segmentin tutamaçları uçları birleştiren doğru üzerinde mi?"""
    a, b = P[0], P[3]
    L = float(np.linalg.norm(b - a))
    if L < 1e-12:
        return True
    u = (b - a) / L
    tol = STRAIGHT_TOL * L + 1e-12
    for q in (P[1], P[2]):
        v = q - a
        if float(np.linalg.norm(v - u * float(np.dot(v, u)))) > tol:
            return False
    return True


def is_corner(left, co, right):
    """Düğümde gelen ve giden tutamaç aynı doğrultuda değilse (ya da biri yoksa) köşe."""
    a, b = co - left, right - co
    la, lb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
    if la < 1e-12 or lb < 1e-12:
        return True
    c = float(np.dot(a, b)) / (la * lb)
    return c < np.cos(np.radians(CORNER_DEG))


def clamped_spline(P, D0, D1):
    """P (m+1, 3) düğümlerinden kiriş parametreli kenetli kübik spline. Uç türevleri D0, D1
    (kiriş parametresine göre). Düğüm türevleri (m+1, 3) döner."""
    P = np.asarray(P, dtype=np.float64)
    m = len(P) - 1
    h = np.maximum(np.linalg.norm(np.diff(P, axis=0), axis=1), 1e-12)
    D = np.zeros_like(P)
    D[0], D[m] = D0, D1
    if m < 2:
        return D
    n = m - 1                                   # bilinmeyen: iç düğümler 1..m-1
    A = np.zeros((n, n))
    R = np.zeros((n, 3))
    for r, k in enumerate(range(1, m)):
        hp, hk = h[k - 1], h[k]
        A[r, r] = 2.0 * (hp + hk)
        rhs = 3.0 * (hk / hp * (P[k] - P[k - 1]) + hp / hk * (P[k + 1] - P[k]))
        if r > 0:
            A[r, r - 1] = hk
        else:
            rhs = rhs - hk * D0
        if r < n - 1:
            A[r, r + 1] = hp
        else:
            rhs = rhs - hp * D1
        R[r] = rhs
    D[1:m] = np.linalg.solve(A, R)
    return D


def periodic_spline(P):
    """Kapalı (çapasız) zincir: P (m, 3) düğümleri, m. düğüm 0'a döner. Türevler (m, 3)."""
    P = np.asarray(P, dtype=np.float64)
    m = len(P)
    h = np.maximum(np.linalg.norm(np.roll(P, -1, axis=0) - P, axis=1), 1e-12)
    A = np.zeros((m, m))
    R = np.zeros((m, 3))
    for k in range(m):
        hp, hk = h[k - 1], h[k]
        A[k, k] = 2.0 * (hp + hk)
        A[k, (k - 1) % m] += hk
        A[k, (k + 1) % m] += hp
        R[k] = 3.0 * (hk / hp * (P[k] - P[k - 1]) + hp / hk * (P[(k + 1) % m] - P[k]))
    return np.linalg.solve(A, R)


def handles_from(P, D, closed=False):
    """Türevlerden bezier tutamaçları: [(sol, sağ)] düğüm başına (uçlarda kullanılmayan
    taraf None)."""
    P = np.asarray(P, dtype=np.float64)
    m = len(P)
    nseg = m if closed else m - 1
    out = [[None, None] for _ in range(m)]
    for k in range(nseg):
        j = (k + 1) % m
        hk = max(float(np.linalg.norm(P[j] - P[k])), 1e-12)
        out[k][1] = P[k] + D[k] * hk / 3.0
        out[j][0] = P[j] - D[j] * hk / 3.0
    return out


def chain_samples(segs, n=24):
    """Segment listesinden (her biri 4×3) yoğun örnek noktalar."""
    ts = np.linspace(0.0, 1.0, n)
    return np.vstack([np.array([bez(P, t) for t in ts]) for P in segs])


def max_deviation(new_segs, old_segs, n=24):
    """Yeni zincirin eski zincirden en büyük uzaklığı (örneklerin en yakın parçaya)."""
    A = chain_samples(new_segs, n)
    B = chain_samples(old_segs, 4 * n)
    d = 0.0
    for p in A:
        q = B - p
        d = max(d, float(np.sqrt(np.min(np.einsum("ij,ij->i", q, q)))))
    return d


def joint_jumps(segs):
    """Ardışık segment birleşimlerinde eğrilik büyüklüğü sıçraması |κ_sonra − κ_önce|."""
    out = []
    for a, b in zip(segs[:-1], segs[1:]):
        k0 = float(np.linalg.norm(curvature_vec(a, 1.0)))
        k1 = float(np.linalg.norm(curvature_vec(b, 0.0)))
        out.append(abs(k1 - k0))
    return out
