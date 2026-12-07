"""Referans model yüzeyinde çizim (v0.41.0, "AutoGrid") için saf yardımcılar (bpy yok).

Topo: bir mesh'in döngü / çokgen dizilerinden kurulan küçük topoloji (köşe → çokgen haritası).
pick(): imlecin altındaki yüz ve komşularının köşe / kenar ortası / kenar yakalaması.
"""
import numpy as np


class Topo:
    """co (N, 3) yerel köşeler; loop_vi döngülerin köşe indisi; ps / pt çokgen başı / boyu."""

    def __init__(self, co, loop_vi, ps, pt):
        self.co = np.asarray(co, dtype=np.float64).reshape(-1, 3)
        self.loop_vi = np.asarray(loop_vi, dtype=np.int64).ravel()
        self.ps = np.asarray(ps, dtype=np.int64).ravel()
        self.pt = np.asarray(pt, dtype=np.int64).ravel()
        n = len(self.co)
        poly_of_loop = np.repeat(np.arange(len(self.ps), dtype=np.int64), self.pt)
        order = np.argsort(self.loop_vi, kind="stable")
        self.vp = poly_of_loop[order]
        self.vp_start = np.searchsorted(self.loop_vi[order], np.arange(n + 1))

    def poly_verts(self, p):
        a = int(self.ps[p])
        return self.loop_vi[a:a + int(self.pt[p])]

    def ring(self, p, limit=400):
        """p çokgeni ve onunla köşe paylaşan çokgenler."""
        out = {int(p)}
        for v in self.poly_verts(p):
            a, b = int(self.vp_start[v]), int(self.vp_start[v + 1])
            out.update(int(q) for q in self.vp[a:b])
            if len(out) >= limit:
                break
        return sorted(out)

    def candidates(self, p):
        """(köşe indisleri, kenarlar (k, 2)): p'nin çevresindeki köşe ve kenarlar."""
        verts, edges = set(), set()
        for q in self.ring(p):
            vs = [int(v) for v in self.poly_verts(q)]
            verts.update(vs)
            for i, a in enumerate(vs):
                b = vs[(i + 1) % len(vs)]
                if a != b:
                    edges.add((min(a, b), max(a, b)))
        return np.array(sorted(verts), dtype=np.int64), \
            np.array(sorted(edges), dtype=np.int64).reshape(-1, 2)


def to_world(co, matrix):
    M = np.asarray(matrix, dtype=np.float64).reshape(4, 4)
    co = np.asarray(co, dtype=np.float64).reshape(-1, 3)
    return co @ M[:3, :3].T + M[:3, 3]


def ray_seg_closest(ro, rd, A, B):
    """Işına en yakın segment noktaları (A, B: (k, 3)) → (k, 3)."""
    ro = np.asarray(ro, dtype=np.float64)
    rd = np.asarray(rd, dtype=np.float64)
    rd = rd / max(float(np.linalg.norm(rd)), 1e-15)
    d = B - A
    w = A - ro
    a = np.einsum("ij,ij->i", d, d)
    b = d @ rd
    c = w @ rd
    e = np.einsum("ij,ij->i", d, w)
    den = a - b * b
    s = np.where(den > 1e-18, (b * c - e) / np.where(den > 1e-18, den, 1.0),
                 -e / np.maximum(a, 1e-18))
    s = np.clip(s, 0.0, 1.0)
    return A + d * s[:, None]


def pick(W, edges, mouse, ro, rd, project, r_vert, r_edge, pts_on=True, edges_on=True):
    """Model yakalaması. W: (n, 3) dünya köşeleri; edges: W'ye indisler; project(P) →
    (px (k, 2), ok (k,)). Döner: (nokta, tür, etiket, piksel uzaklığı) ya da None.
    Sıra: köşe (mıknatıs yarıçapı) → kenar ortası → kenar."""
    m = np.asarray(mouse, dtype=np.float64)
    if pts_on and len(W):
        px, ok = project(W)
        d = np.where(ok, np.linalg.norm(px - m, axis=1), np.inf)
        i = int(np.argmin(d))
        if d[i] <= r_vert:
            return W[i].copy(), "Uç", "Model köşesi", float(d[i])
    if not len(edges):
        return None
    A, B = W[edges[:, 0]], W[edges[:, 1]]
    if pts_on:
        mid = (A + B) * 0.5
        px, ok = project(mid)
        d = np.where(ok, np.linalg.norm(px - m, axis=1), np.inf)
        i = int(np.argmin(d))
        if d[i] <= r_edge:
            return mid[i].copy(), "Orta", "Model kenar ortası", float(d[i])
    if edges_on:
        C = ray_seg_closest(ro, rd, A, B)
        px, ok = project(C)
        d = np.where(ok, np.linalg.norm(px - m, axis=1), np.inf)
        i = int(np.argmin(d))
        if d[i] <= r_edge:
            return C[i].copy(), "Kenar", "Model kenarı", float(d[i])
    return None
