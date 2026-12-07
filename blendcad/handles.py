"""Taslak noktalarının tutamaç türleri (v0.38.0), Blender'daki gibi: Serbest (FREE),
Hizalı (ALIGNED), Otomatik (AUTO), Vektör (VECTOR) ve Serbest / Hizalı geçişi.

Tür segmentte tutulur: sg["h0"] = segmentin başındaki tutamaç (p[1], başlangıç düğümünün
sağ tutamacı), sg["h3"] = sonundaki tutamaç (p[2], bitiş düğümünün sol tutamacı). Alan
yoksa eski davranış geçerlidir (doğru tarafı VECTOR, eğri tarafı teğet birleşimde ALIGNED,
değilse FREE; bkz. drawmath.bezier_points).

bpy kullanmaz (testlerde doğrudan çalışır).
"""
import numpy as np

TYPES = ("FREE", "ALIGNED", "AUTO", "VECTOR")
LABELS = {"FREE": "Serbest", "ALIGNED": "Hizalı", "AUTO": "Otomatik", "VECTOR": "Vektör"}
AUTO_K = 2.5614                   # Blender'ın otomatik tutamaç katsayısı (calchandleNurb)


def _a(p):
    return np.asarray(p, dtype=np.float64)


def node_count(segs, cyclic):
    n = len(segs)
    return n if cyclic else n + 1


def sides(segs, cyclic, j):
    """j. düğümün komşu segmentleri: (önceki segment | None, sonraki segment | None).
    Önceki segmentte düğümün tutamacı p[2] ("h3"), sonrakinde p[1] ("h0")."""
    n = len(segs)
    if n == 0:
        return None, None
    prev = j - 1 if j > 0 else (n - 1 if cyclic else None)
    nxt = j if j < n else None
    return prev, nxt


def node_pos(segs, cyclic, j):
    n = len(segs)
    if j < n:
        return _a(segs[j]["p"][0])
    return _a(segs[-1]["p"][3])


def _neighbors(segs, cyclic, j):
    """Düğümün önceki / sonraki komşu düğüm konumları (yoksa None)."""
    m = node_count(segs, cyclic)
    pv = j - 1 if j > 0 else (m - 1 if cyclic else None)
    nx = j + 1 if j < m - 1 else (0 if cyclic else None)
    return (node_pos(segs, cyclic, pv) if pv is not None and pv != j else None,
            node_pos(segs, cyclic, nx) if nx is not None and nx != j else None)


def side_type(segs, cyclic, j, which):
    """Düğümün bir tarafının türü ("l" = sol / önceki, "r" = sağ / sonraki) ya da None."""
    pv, nx = sides(segs, cyclic, j)
    if which == "l":
        if pv is None:
            return None
        sg = segs[pv]
        return sg.get("h3") or (_smooth_default(segs, cyclic, j, sg))
    if nx is None:
        return None
    sg = segs[nx]
    return sg.get("h0") or (_smooth_default(segs, cyclic, j, sg))


def _smooth_default(segs, cyclic, j, sg):
    if sg["kind"] == "line":
        return "VECTOR"
    pv, nx = sides(segs, cyclic, j)
    if pv is None or nx is None:
        return "FREE"
    hl = _a(segs[pv]["p"][2])
    hr = _a(segs[nx]["p"][1])
    c = node_pos(segs, cyclic, j)
    a, b = c - hl, hr - c
    la, lb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
    if la < 1e-12 or lb < 1e-12:
        return "FREE"
    return "ALIGNED" if float(np.dot(a / la, b / lb)) > np.cos(np.radians(0.5)) else "FREE"


def node_type(segs, cyclic, j):
    """Düğümün türü: iki taraf aynıysa o, farklıysa "MIXED", taraf yoksa diğeri."""
    tl = side_type(segs, cyclic, j, "l")
    tr = side_type(segs, cyclic, j, "r")
    if tl is None:
        return tr
    if tr is None or tl == tr:
        return tl
    return "MIXED"


def auto_handles(prev, c, nxt):
    """Blender'ın otomatik tutamaçları (calchandleNurb_intern): (sol, sağ)."""
    c = _a(c)
    if prev is None and nxt is None:
        return c.copy(), c.copy()
    if prev is None:
        prev = 2.0 * c - _a(nxt)
    if nxt is None:
        nxt = 2.0 * c - _a(prev)
    da, db = c - _a(prev), _a(nxt) - c
    la, lb = float(np.linalg.norm(da)), float(np.linalg.norm(db))
    if la < 1e-12:
        la = 1.0
    if lb < 1e-12:
        lb = 1.0
    t = db / lb + da / la
    L = float(np.linalg.norm(t)) * AUTO_K
    if L < 1e-12:
        return c.copy(), c.copy()
    return c - t * (la / L), c + t * (lb / L)


def _set_p(sg, w, q):
    P = list(sg["p"])
    P[w] = _a(q)
    sg["p"] = tuple(P)


def _to_curve(sg):
    """Doğruyu (biçim aynı) eğri parçasına çevirir: tutamaçları düzenlenebilir olur.
    Doğruya özgü oto kısıtlar (yatay / dikey, uzunluk) düşer."""
    if sg["kind"] != "line":
        return
    sg["kind"] = "curve"
    sg["auto"] = [a for a in sg.get("auto", ()) if a[0] not in ("AXIS", "DIST")]
    sg.setdefault("h0", "VECTOR")
    sg.setdefault("h3", "VECTOR")


def _maybe_line(sg):
    """İki ucu da Vektör olan eğri parçası düz doğru olur."""
    if sg["kind"] == "line" or sg.get("h0") != "VECTOR" or sg.get("h3") != "VECTOR":
        return
    a, b = _a(sg["p"][0]), _a(sg["p"][3])
    sg["kind"] = "line"
    sg["p"] = (a, a + (b - a) / 3.0, a + (b - a) * (2.0 / 3.0), b)
    for k in ("h0", "h3", "grp"):
        sg.pop(k, None)


def refresh(segs, cyclic, nodes=None):
    """Otomatik ve Vektör tutamaçlarını düğümlerin yeni konumuna göre yeniden hesaplar
    (nodes: yalnızca bu düğümler; None = hepsi)."""
    m = node_count(segs, cyclic)
    for j in (range(m) if nodes is None else sorted({k for k in nodes if 0 <= k < m})):
        pv, nx = sides(segs, cyclic, j)
        tl = segs[pv].get("h3") if pv is not None else None
        tr = segs[nx].get("h0") if nx is not None else None
        c = node_pos(segs, cyclic, j)
        if "AUTO" in (tl, tr):
            a, b = _neighbors(segs, cyclic, j)
            hl, hr = auto_handles(a, c, b)
            if tl == "AUTO":
                _set_p(segs[pv], 2, hl)
            if tr == "AUTO":
                _set_p(segs[nx], 1, hr)
        if tl == "VECTOR" and segs[pv]["kind"] != "line":
            o = _a(segs[pv]["p"][0])
            _set_p(segs[pv], 2, c + (o - c) / 3.0)
        if tr == "VECTOR" and segs[nx]["kind"] != "line":
            o = _a(segs[nx]["p"][3])
            _set_p(segs[nx], 1, c + (o - c) / 3.0)


def _align(segs, cyclic, j, keep=None):
    """İki tutamacı aynı doğrultuya getirir (boylar korunur). keep: "l" / "r" o taraf
    sabit kalır, None: ortalama doğrultu."""
    pv, nx = sides(segs, cyclic, j)
    if pv is None or nx is None:
        return
    c = node_pos(segs, cyclic, j)
    a = c - _a(segs[pv]["p"][2])
    b = _a(segs[nx]["p"][1]) - c
    la, lb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
    if la < 1e-12 or lb < 1e-12:
        return
    if keep == "l":
        d = a / la
    elif keep == "r":
        d = b / lb
    else:
        d = a / la + b / lb
        nd = float(np.linalg.norm(d))
        if nd < 1e-9:
            return
        d = d / nd
    _set_p(segs[pv], 2, c - d * la)
    _set_p(segs[nx], 1, c + d * lb)


def set_type(segs, cyclic, j, typ):
    """j. düğümün iki tarafının türünü typ yapar ve biçimi Blender'daki gibi günceller.
    segs yerinde değişir (segment sözlükleri kopyalanır). Değişti mi."""
    if typ not in TYPES:
        return False
    pv, nx = sides(segs, cyclic, j)
    if pv is None and nx is None:
        return False
    for k in {x for x in (pv, nx) if x is not None}:
        segs[k] = dict(segs[k])
    if typ != "VECTOR":
        for k in (pv, nx):
            if k is not None:
                _to_curve(segs[k])
    if pv is not None:
        segs[pv]["h3"] = typ
    if nx is not None:
        segs[nx]["h0"] = typ
    if typ in ("AUTO", "VECTOR"):
        refresh(segs, cyclic, [j])
    elif typ == "ALIGNED":
        _align(segs, cyclic, j)
    for k in (pv, nx):
        if k is not None:
            _maybe_line(segs[k])
    return True


def toggle_free_align(segs, cyclic, j):
    """Serbest ⇄ Hizalı (Blender: V → Toggle Free/Align). Yeni tür."""
    typ = "ALIGNED" if node_type(segs, cyclic, j) in ("FREE", "MIXED", "VECTOR") else "FREE"
    set_type(segs, cyclic, j, typ)
    return typ


def handle_drag_mode(segs, cyclic, k, w):
    """Tutamaç sürüklenmeden önce: Blender gibi Otomatik → Hizalı, Vektör → Serbest olur.
    Karşı tutamacın davranışı: "aligned" (hizalı kalır), "free" (serbest) ya da None (eski
    davranış: birleşim teğetse hizalı). segs yerinde değişir."""
    sg = segs[k]
    key = "h0" if w == 1 else "h3"
    typ = sg.get(key)
    if typ is None:
        return None
    n = len(segs)
    j = k if w == 1 else (k + 1) % n if cyclic else k + 1
    pv, nx = sides(segs, cyclic, j)
    if typ == "AUTO":
        for s_, kk in ((pv, "h3"), (nx, "h0")):
            if s_ is not None and segs[s_].get(kk) == "AUTO":
                segs[s_][kk] = "ALIGNED"
        return "aligned"
    if typ == "VECTOR":
        sg[key] = "FREE"
        return "free"
    return "aligned" if typ == "ALIGNED" else "free"


def bezier_types(prev, nxt, tl, tr):
    """drawmath.bezier_points için: segmentlerde tür yazılıysa onu kullan."""
    if prev is not None and prev.get("h3"):
        tl = prev["h3"]
    if nxt is not None and nxt.get("h0"):
        tr = nxt["h0"]
    return tl, tr


# ---------------------------------------------------------------- v0.42.0: eğriden tutma

SEG_T_MIN, SEG_T_MAX = 0.04, 0.96       # uçlara bu kadar yakın tutulursa nokta tutulmuş sayılır


def bez_point(P, t):
    """Kübik bezier noktası (P: 4 nokta)."""
    P = [np.asarray(q, dtype=np.float64) for q in P]
    s = 1.0 - t
    return s * s * s * P[0] + 3 * s * s * t * P[1] + 3 * s * t * t * P[2] + t * t * t * P[3]


def drag_segment(P, t, target):
    """Eğrinin t noktası target'a gelecek biçimde iki iç tutamaç (P1, P2). En küçük toplam
    kaydırma: k1·d1 + k2·d2 = d, |d1|² + |d2|² en küçük (tutamaçlar t'ye yakınlıklarıyla
    orantılı kayar; uçlar yerinde kalır)."""
    P = [np.asarray(q, dtype=np.float64) for q in P]
    t = min(max(float(t), SEG_T_MIN), SEG_T_MAX)
    d = np.asarray(target, dtype=np.float64) - bez_point(P, t)
    k1 = 3.0 * (1.0 - t) ** 2 * t
    k2 = 3.0 * (1.0 - t) * t * t
    den = k1 * k1 + k2 * k2
    return P[1] + d * (k1 / den), P[2] + d * (k2 / den)


def seg_closest_t(P, project, m, n=48):
    """Ekranda m'ye en yakın eğri noktası: (t, piksel uzaklığı). project(Q) → (px, ok)."""
    ts = np.linspace(0.0, 1.0, n + 1)
    P = [np.asarray(q, dtype=np.float64) for q in P]
    s = 1.0 - ts
    Q = (np.outer(s ** 3, P[0]) + np.outer(3 * s * s * ts, P[1]) +
         np.outer(3 * s * ts * ts, P[2]) + np.outer(ts ** 3, P[3]))
    px, ok = project(Q)
    m = np.asarray(m, dtype=np.float64)
    best = (None, np.inf)
    for i in range(n):
        if not (ok[i] and ok[i + 1]):
            continue
        a, b = px[i], px[i + 1]
        ab = b - a
        L2 = float(np.dot(ab, ab))
        f = 0.0 if L2 < 1e-12 else min(max(float(np.dot(m - a, ab)) / L2, 0.0), 1.0)
        dd = float(np.linalg.norm(a + ab * f - m))
        if dd < best[1]:
            best = (float(ts[i] + (ts[i + 1] - ts[i]) * f), dd)
    return best
