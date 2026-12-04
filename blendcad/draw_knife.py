"""Kes aracı (v0.38.0, Shift+K), Blender'daki bıçak gibi: görünümde çekilen çizgi, ekranda
kestiği her eğriyi / doğruyu o noktada anında böler. Kesişim koordinat düzleminde değil,
bakış doğrultusunda aranır: çizgi ile bakış doğrultusu bir "kesme düzlemi" kurar; bu düzlemin
eğrileri kestiği ve ekranda çizginin üstüne düşen noktalar kesim noktalarıdır (eğriler farklı
derinlikte olsa da).

  - Basılı sürükle, bırak: keser. Ya da tıkla, imleci götür, tıkla / Enter.
  - Shift: çizgi 15° adımlarla. Sağ tık / Esc: vazgeç.
  - Taslak çizgileri: kesim noktasında iki ayrı nesneye bölünür (Böl gibi). Kapalı nesne
    (daire, kapalı eğri) iki kesimde iki yaya ayrılır; tek kesimde yalnız nokta eklenir.
  - Kaydedilmiş eğriler: kesim noktasına düğüm eklenir (biçim değişmez, yüzey / kısıt
    referansları korunur; split.insert_point). Blender geri alma adımı yazılır.

BLENDCAD_OT_draw (draw.py) bu mixin'den miras alır; metotlar self üzerinden birbirini çağırır.
"""
import math
import bpy
import numpy as np

from . import core
from . import sketchmath as sm
from . import surfmath as sfm
from .draw_common import COL_TEXT, _dashed, _marker, _poly, _text

COL_KNIFE = (1.0, 0.3, 0.3, 0.95)
KNIFE_HELP = ("Kes: çizgi çek (basılı sürükle ya da tıkla–tıkla) · ekranda kestiği eğriler "
              "bölünür · Shift: 15° · sağ tık / Esc: vazgeç")


def _bez_roots(f):
    """Bernstein katsayıları f0..f3 olan kübiğin [0, 1]'deki kökleri."""
    f0, f1, f2, f3 = (float(x) for x in f)
    c = [-f0 + 3 * f1 - 3 * f2 + f3, 3 * (f0 - 2 * f1 + f2), 3 * (f1 - f0), f0]
    scale = max(abs(x) for x in c)
    if scale < 1e-300:
        return []
    c = [x / scale for x in c]
    while c and abs(c[0]) < 1e-12:
        c = c[1:]
    if len(c) < 2:
        return []
    out = []
    for r in np.roots(c):
        if abs(r.imag) > 1e-7:
            continue
        t = float(r.real)
        if -1e-9 <= t <= 1 + 1e-9:
            t = min(max(t, 0.0), 1.0)
            # Newton ile incelt (köklerin hassasiyeti)
            for _ in range(4):
                u = 1 - t
                v = u ** 3 * f0 + 3 * u * u * t * f1 + 3 * u * t * t * f2 + t ** 3 * f3
                d = 3 * (u * u * (f1 - f0) + 2 * u * t * (f2 - f1) + t * t * (f3 - f2))
                if abs(d) < 1e-15:
                    break
                t = min(max(t - v / d, 0.0), 1.0)
            if all(abs(t - o) > 1e-7 for o in out):
                out.append(t)
    return sorted(out)


class KnifeMixin:
    """Kes aracı: görünümde çizgiyle bölme."""

    def _knife_init(self):
        self.knife = None          # {"a", "b", "press", "drag", "hits"}

    # ------------------------------------------------------------ kesişimler

    def _knife_plane(self, a, b):
        """Ekrandaki a→b çizgisinin kesme düzlemi: (nokta, normal) ya da None."""
        if math.hypot(b[0] - a[0], b[1] - a[1]) < 2.0:
            return None
        ro_a, rd_a = self._ray(*a)
        ro_b, rd_b = self._ray(*b)
        n = np.cross(rd_a, (ro_b + rd_b) - ro_a)
        L = float(np.linalg.norm(n))
        if L < 1e-15:
            return None
        return np.asarray(ro_a, dtype=np.float64), n / L

    def _knife_on_screen(self, p, a, b):
        """p'nin ekran izdüşümü a→b parçasının üstünde mi."""
        q = self._px(p)
        if q is None:
            return False
        ax, ay = a
        dx, dy = b[0] - ax, b[1] - ay
        L2 = dx * dx + dy * dy
        s = ((q[0] - ax) * dx + (q[1] - ay) * dy) / L2
        if s < -1e-6 or s > 1 + 1e-6:
            return False
        ex, ey = ax + dx * s - q[0], ay + dy * s - q[1]
        return ex * ex + ey * ey <= (3.0 * self.ui_scale) ** 2

    def _knife_cut_bez(self, P, plane, a, b):
        """Bezier (4 nokta) için kesim parametreleri."""
        o, n = plane
        f = [float(np.dot(n, np.asarray(q, dtype=np.float64) - o)) for q in P]
        out = []
        for t in _bez_roots(f):
            if self._knife_on_screen(sfm.bez(P, t), a, b):
                out.append(t)
        return out

    def _knife_hits(self, a, b, context=None):
        """Kesim noktaları: taslakta ("sk", çizgi, segment, t, konum), kaydedilmiş eğride
        ("wire", obje adı, spline, segment, t, konum)."""
        plane = self._knife_plane(a, b)
        if plane is None:
            return []
        hits = []
        for k, st in enumerate(self.sketch):
            for i, sg in enumerate(st["segs"]):
                P = sfm.cubic(sg["p"])
                for t in self._knife_cut_bez(P, plane, a, b):
                    hits.append(("sk", k, i, t, sfm.bez(P, t)))
        context = context or bpy.context
        for ob in list(getattr(context, "visible_objects", None) or ()):
            if getattr(ob, "type", None) != "CURVE":
                continue
            mw = ob.matrix_world
            for si, sp in enumerate(ob.data.splines):
                if sp.type != "BEZIER" or len(sp.bezier_points) < 2:
                    continue
                for j in range(core._seg_count(sp)):
                    try:
                        sg = core._spline_segment(ob, si, sp, j, mw)
                    except Exception:
                        sg = None
                    if sg is None:
                        continue
                    P = sfm.cubic(sg["p"])
                    for t in self._knife_cut_bez(P, plane, a, b):
                        hits.append(("wire", ob.name, si, j, t, sfm.bez(P, t)))
        return self._knife_unique(hits)

    @staticmethod
    def _knife_unique(hits):
        """Düğüme denk gelen kesim iki komşu parçada (t = 1 ve t = 0) bulunur: bir kez say."""
        out = []
        for h in hits:
            grp = h[:2] if h[0] == "sk" else h[:3]
            p = np.asarray(h[-1], dtype=np.float64)
            tol = 1e-7 * (1.0 + float(np.abs(p).max()))
            if any(o[:len(grp)] == grp and float(np.linalg.norm(np.asarray(o[-1]) - p)) <= tol
                   for o in out):
                continue
            out.append(h)
        return out

    # ------------------------------------------------------------ uygulama

    def _knife_apply(self, context, a, b):
        """Keser. (taslakta bölünen, eğriye eklenen düğüm) sayıları."""
        hits = self._knife_hits(a, b, context)
        n_sk = self._knife_sketch(context, [h for h in hits if h[0] == "sk"])
        n_w, fail = self._knife_wires(context, [h for h in hits if h[0] == "wire"])
        if not hits:
            self._status(context, "Kes: çizgi hiçbir eğriyi kesmiyor")
        else:
            parts = []
            if n_sk:
                parts.append(f"taslakta {n_sk} kesim")
            if n_w:
                parts.append(f"kaydedilmiş eğrilere {n_w} nokta")
            if fail:
                parts.append(f"{fail} kesim yapılamadı")
            self._status(context, "Kesildi: " + (", ".join(parts) or "değişiklik yok"))
        return n_sk, n_w

    def _knife_sketch(self, context, hits):
        if not hits:
            return 0
        sketch = list(self.sketch)
        done = 0
        by = {}
        for h in hits:
            by.setdefault(h[1], []).append(np.asarray(h[4], dtype=np.float64))
        for k in sorted(by):
            pts = by[k]
            while pts:
                q = pts.pop(0)
                loc = self._knife_locate(sketch[k], q)
                if loc is None:
                    continue
                i, t = loc
                st = sketch[k]
                ent = sm.entity_of(st, i)
                if ent is None:
                    continue
                i0, i1 = ent
                u = (i - i0) + t
                if sm.closed_entity(st, i0, i1):
                    others = []
                    for q2 in pts:            # aynı kapalı nesnedeki ikinci kesim
                        l2 = self._knife_locate(st, q2)
                        if l2 is not None and i0 <= l2[0] < i1:
                            others.append((q2, (l2[0] - i0) + l2[1]))
                    if others:
                        q2, u2 = others[0]
                        pts = [p for p in pts if p is not q2]
                        c0, c1 = sorted((u, u2))
                        new = sm.split(sketch, k, i0, i1, 0.5 * (c0 + c1), [c0, c1])
                        if new is not None:
                            sketch, done = new, done + 2
                        continue
                    new = self._knife_insert(sketch, k, i, t)   # tek kesim: nokta ekle
                else:
                    new = sm.split(sketch, k, i0, i1, u)
                if new is not None:
                    sketch, done = new, done + 1
        if done:
            self._set_sketch(context, sketch, "Kesildi")
        return done

    @staticmethod
    def _knife_insert(sketch, k, i, t):
        """Kapalı nesneye tek kesim: i. segmente t'de nokta ekler (nesne bölünmez)."""
        if not (1e-7 < t < 1 - 1e-7):
            return None
        st = sm._tag(sketch[k])
        segs = st["segs"]
        ent = sm.entity_of(st, i) or (i, i + 1)
        new = segs[:i] + [sm.seg_sub(segs[i], 0.0, t), sm.seg_sub(segs[i], t, 1.0)] + \
            segs[i + 1:]
        g = segs[i].get("grp")
        if g is None:                           # yay parçası tam yay değil: aynı nesne kalsın
            g = sm.new_grp()
        for sg in new[ent[0]:ent[1] + 1]:
            sg["grp"] = g
        return sm.replace(sketch, k, sm._carry(st, [sm._stroke(new, st["cyclic"])]))

    @staticmethod
    def _knife_locate(st, q):
        """q'nun çizgideki yeri: (segment, t) ya da None."""
        best = None
        tol = 1e-7 * (1.0 + float(np.abs(q).max()))
        for i, sg in enumerate(st["segs"]):
            t, d = sfm.closest_t(sfm.cubic(sg["p"]), q)
            if best is None or d < best[0]:
                best = (d, i, t)
        if best is None or best[0] > max(tol, 1e-6):
            return None
        return best[1], best[2]

    def _knife_wires(self, context, hits):
        """Kaydedilmiş eğrilere düğüm ekler. (eklenen, başarısız)."""
        if not hits:
            return 0, 0
        from . import split
        by = {}
        for h in hits:
            by.setdefault((h[1], h[2]), []).append((h[3], h[4]))
        n, fail = 0, 0
        for (name, si), lst in by.items():
            ob = bpy.data.objects.get(name)
            if ob is None:
                fail += len(lst)
                continue
            lst.sort(reverse=True)            # sondan başa: önceki sıralar değişmez
            prev_j, prev_t = None, None
            for j, t in lst:
                tt = t / prev_t if (j == prev_j and prev_t) else t
                if not (1e-6 < tt < 1 - 1e-6):
                    continue                  # tam düğümde: zaten nokta var
                try:
                    split.insert_point(ob, si, j, tt)
                except Exception as e:
                    fail += 1
                    self._status(context, f"Kes: '{name}' eğrisine nokta eklenemedi: {e}")
                    continue
                n += 1
                prev_j, prev_t = j, t
        if n:
            self.dirty = True
            try:
                bpy.ops.ed.undo_push(message="BlendCAD: Kes")
            except Exception:
                pass
        return n, fail

    # ------------------------------------------------------------ olaylar

    def _knife_point(self, mx, my, shift):
        k = self.knife
        if not shift or k is None:
            return (mx, my)
        ax, ay = k["a"]
        dx, dy = mx - ax, my - ay
        L = math.hypot(dx, dy)
        if L < 1e-9:
            return (mx, my)
        ang = round(math.atan2(dy, dx) / math.radians(15.0)) * math.radians(15.0)
        return (ax + L * math.cos(ang), ay + L * math.sin(ang))

    def _knife_event(self, context, event, mx, my, press):
        """Kes aracının olayları; işlenmediyse None."""
        k = self.knife
        et = event.type
        if et in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"}:
            self.mouse = (mx, my)
            self.cursor, self.info, self.snap_kind = None, None, None
            if k is not None:
                k["b"] = self._knife_point(mx, my, event.shift)
                if k["press"] and math.hypot(mx - k["a"][0], my - k["a"][1]) >= \
                        4 * self.ui_scale:
                    k["drag"] = True
                k["hits"] = self._knife_hits(k["a"], k["b"], context)
            self.area.tag_redraw()
            return {"RUNNING_MODAL"}
        if et == "LEFTMOUSE":
            if press:
                if k is None:
                    self.knife = {"a": (mx, my), "b": (mx, my), "press": True, "drag": False,
                                  "hits": []}
                    self._status(context, "Kes: çizginin ucunu götür, bırak ya da tıkla")
                else:
                    k["b"] = self._knife_point(mx, my, event.shift)
                    self._knife_finish(context)
                self.area.tag_redraw()
                return {"RUNNING_MODAL"}
            if k is not None:
                k["press"] = False
                if k["drag"]:
                    k["b"] = self._knife_point(mx, my, event.shift)
                    self._knife_finish(context)
            self.area.tag_redraw()
            return {"RUNNING_MODAL"}
        if not press:
            return {"RUNNING_MODAL"} if (et == "RIGHTMOUSE" and k is not None) else None
        if et in {"RIGHTMOUSE", "ESC"} and k is not None:
            self.knife = None
            self._status(context, KNIFE_HELP)
            self.area.tag_redraw()
            return {"RUNNING_MODAL"}
        if et in {"RET", "NUMPAD_ENTER"} and k is not None and not event.ctrl:
            self._knife_finish(context)
            self.area.tag_redraw()
            return {"RUNNING_MODAL"}
        return None

    def _knife_finish(self, context):
        k = self.knife
        self.knife = None
        if k is None:
            return
        self._knife_apply(context, k["a"], k["b"])

    # ------------------------------------------------------------ çizim

    def _draw_knife2d(self, region):
        k = self.knife
        if k is None or self.tool != "KNIFE":
            return
        s = self.ui_scale
        _poly([k["a"], k["b"]], COL_KNIFE, 2.0, region)
        _dashed(k["a"], k["b"], (1.0, 1.0, 1.0, 0.5), region, dash=4, gap=4)
        for h in k.get("hits") or ():
            p = self._px(h[-1])
            if p is not None:
                _marker("Kesişim", p[0], p[1], 6 * s, region)
        n = len(k.get("hits") or ())
        _text(k["b"][0] + 12 * s, k["b"][1] - 16 * s,
              f"{n} kesim" if n else "kesişim yok", COL_TEXT, int(11 * s))
