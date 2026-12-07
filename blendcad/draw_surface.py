"""Yüzeyde çiz (v0.41.0, 3ds Max'teki "AutoGrid" gibi).

Açıkken (F9 / yakalama çubuğunda "Yüzey") imleç sahnedeki bir modelin (MESH, katı / dokulu
görünüm) üstündeyse nokta yüzeye konur ve çizim düzlemi o noktadaki teğet düzlem olur. Model
üstünde değilse çizim her zamanki gibi çalışma düzleminde sürer.

Köşe / kenar takibi: imlecin altındaki yüz ve komşu yüzlerin köşelerine (mıknatıs yarıçapı),
kenar ortalarına ve kenarlarına yapışılır; böylece kötü topolojili bir modelin üstünden temiz
bir tel kafes hızla çizilir. Yakalama F8 / Ctrl ve Nokta (F5) / Kenar (F6) ayarlarına uyar;
yüzey takibi bunlardan bağımsızdır.

Açıkça seçilmiş düzlemde (Shift+X/Y/Z, V, geçici zemin), eksen kilidinde, ölçü yazarken ve
düzlemi belli şekillerin (daire, dikdörtgen, merkezli yay) ikinci adımında yüzey izlenmez.

BLENDCAD_OT_draw (draw.py) bu mixin'den miras alır.
"""
import bpy
import numpy as np
from mathutils import Vector

from . import drawmath as dm
from . import meshsnap
from .draw_common import COL_GRID, PRIORITY, SHAPE_TOOLS, _poly, _project

SURF_GRID_PX = 70        # imleçteki küçük ızgara karesinin yarı boyu (piksel)
_CACHE_MAX = 4


class SurfaceMixin:
    """Referans model yüzeyini izleyerek çizim."""

    # ------------------------------------------------------------ durum

    def _surf_active(self):
        if not getattr(self, "snap_surf", False) or self.phase != "DRAW":
            return False
        if self.plane_mode in ("XY", "XZ", "YZ", "VIEW", "LOCK"):
            return False
        if getattr(self, "axis_lock", None) is not None:
            return False
        if self.stage and (self.tool in SHAPE_TOOLS or self.tool == "CARC"):
            return False
        return True

    def _surf_plane_at(self, p):
        """Son güncellemede yüzeye konan nokta p ise oradaki teğet düzlem, değilse None."""
        s = getattr(self, "surf", None)
        if s is None or p is None:
            return None
        p = np.asarray(p, dtype=np.float64)
        if float(np.linalg.norm(p - s["pt"])) > 1e-9 * (1.0 + float(np.abs(p).max())):
            return None
        return s["plane"].moved(p)

    # ------------------------------------------------------------ yüzey ve mesh

    def _surf_hit(self, context, ro, rd):
        """(nokta, izleyiciye dönük normal, nesne, çokgen, dünya matrisi) ya da None."""
        try:
            dg = context.evaluated_depsgraph_get()
            hit, loc, nor, idx, obj, mat = context.scene.ray_cast(
                dg, Vector(tuple(ro)), Vector(tuple(rd)))
        except Exception:
            return None
        if not hit or obj is None or getattr(obj, "type", None) != "MESH" or \
                getattr(obj, "display_type", "SOLID") not in ("SOLID", "TEXTURED"):
            return None
        n = np.array(tuple(nor), dtype=np.float64)
        ln = float(np.linalg.norm(n))
        if ln < 1e-12:
            return None
        n /= ln
        if float(np.dot(n, rd)) > 0.0:
            n = -n
        M = np.array([tuple(r) for r in mat], dtype=np.float64) if mat is not None \
            else np.eye(4)
        return np.array(tuple(loc), dtype=np.float64), n, obj, int(idx), M

    def _surf_topo(self, context, obj):
        """Değerlendirilmiş mesh'in topolojisi (nesne / boyut başına önbellekte)."""
        try:
            ob = obj.evaluated_get(context.evaluated_depsgraph_get())
        except Exception:
            ob = obj
        me = getattr(ob, "data", None)
        if me is None:
            return None
        nv, npoly, nl = len(me.vertices), len(me.polygons), len(me.loops)
        key = (obj.name, nv, npoly, nl)
        cache = getattr(self, "_surf_cache", None)
        if cache is None:
            cache = self._surf_cache = {}
        topo = cache.get(key)
        if topo is not None:
            return topo
        try:
            co = np.empty(nv * 3, dtype=np.float64)
            me.vertices.foreach_get("co", co)
            li = np.empty(nl, dtype=np.int64)
            me.loops.foreach_get("vertex_index", li)
            ps = np.empty(npoly, dtype=np.int64)
            me.polygons.foreach_get("loop_start", ps)
            pt = np.empty(npoly, dtype=np.int64)
            me.polygons.foreach_get("loop_total", pt)
            topo = meshsnap.Topo(co, li, ps, pt)
        except Exception:
            return None
        if len(cache) >= _CACHE_MAX:
            cache.clear()
        cache[key] = topo
        return topo

    def _surf_mesh_snap(self, context, hit, mx, my, ro, rd):
        _loc, _n, obj, poly, M = hit
        topo = self._surf_topo(context, obj)
        if topo is None or not (0 <= poly < len(topo.ps)):
            return None
        vi, edges = topo.candidates(poly)
        if not len(vi):
            return None
        W = meshsnap.to_world(topo.co[vi], M)
        remap = {int(v): i for i, v in enumerate(vi)}
        E = np.array([[remap[int(a)], remap[int(b)]] for a, b in edges], dtype=np.int64) \
            .reshape(-1, 2)
        PM = np.array(self.rv3d.perspective_matrix, dtype=np.float64)

        def project(P):
            px, ok, _z = _project(P, PM, self.region)
            return px, ok

        return meshsnap.pick(W, E, (mx, my), ro, rd, project, self._magnet_px(), self.radius,
                             pts_on=getattr(self, "snap_pts", True),
                             edges_on=getattr(self, "snap_edges", True))

    # ------------------------------------------------------------ güncelleme

    def _surf_update(self, context, mx, my, ro, rd, snap, no_snap):
        """İmleç bir modelin üstündeyse noktayı yüzeye / modelin köşe-kenarına koyar ve
        önizlemeyi kurar. İşlendiyse True (_update burada biter)."""
        self.surf = None
        self.surf_label = None
        if not self._surf_active():
            return False
        hit = self._surf_hit(context, ro, rd)
        if hit is None:
            return False
        loc, n = hit[0], hit[1]
        tan = dm.Plane.from_normal(loc, n, "SURF", u_hint=self._view_right())
        ms = None if no_snap else self._surf_mesh_snap(context, hit, mx, my, ro, rd)
        sk = snap
        d_sk = None
        if sk is not None:
            q = self._px(sk[0])
            d_sk = float(np.hypot(q[0] - mx, q[1] - my)) if q is not None else 0.0
        use = None                               # ("sk", ...) / ("ms", ...)
        if sk is not None and PRIORITY.get(sk[1], 3) <= 1 and \
                (ms is None or ms[1] != "Uç" or d_sk <= ms[3] + 1.0):
            use = "sk"
        elif ms is not None and ms[1] in ("Uç", "Orta"):
            use = "ms"
        elif sk is not None:
            use = "sk"
        elif ms is not None:
            use = "ms"
        self.info = {"kind": "Yüzey", "plane": tan}
        self.snap_kind = self.snap_id = None
        self.snap_attach = None
        self.snap_src = self.snap_src_id = None
        if use == "sk":
            p = np.asarray(sk[0], dtype=np.float64)
            self.snap_kind, self.snap_id = sk[1], sk[2]
        elif use == "ms":
            p = np.asarray(ms[0], dtype=np.float64)
            self.snap_kind = ms[1]
            self.surf_label = ms[2]
        else:
            p = loc
        self.surf = {"plane": tan.moved(p), "pt": p.copy(), "obj": hit[2].name}
        self.tmp_plane = tan.moved(p)
        self.cursor = p.copy()
        self._set_attach()
        anchor = self._lock_anchor()
        plane = self._cur_plane()
        if plane is None:
            plane = tan.moved(p)
        elif anchor is not None:
            plane = plane.moved(anchor)
        self._make_preview(plane)
        return True

    # ------------------------------------------------------------ çizim

    def _draw_surface2d(self, region):
        """Yüzey izlenirken imleçte teğet düzlemde küçük ızgara (AutoGrid görünümü)."""
        s = getattr(self, "surf", None)
        if s is None or self.cursor is None or self.phase != "DRAW":
            return
        pl = s["plane"]
        c = s["pt"]
        h = SURF_GRID_PX * self.ui_scale * self._px_size(c)
        k = 4
        for i in range(-k, k + 1):
            t = h * i / k
            for a, b in ((pl.u, pl.v), (pl.v, pl.u)):
                p0 = self._px(c + a * t - b * h)
                p1 = self._px(c + a * t + b * h)
                if p0 is not None and p1 is not None:
                    col = COL_GRID if i else (COL_GRID[0], COL_GRID[1], COL_GRID[2], 0.5)
                    _poly([p0, p1], col, 1.0, region)
        tip = self._px(c + pl.n * h * 0.6)
        base = self._px(c)
        if tip is not None and base is not None:
            _poly([base, tip], (0.4, 0.6, 1.0, 0.7), 1.5, region)
