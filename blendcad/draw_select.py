"""Seç aracında taslak noktaları (v0.37.0): tık / Shift+tık / kutu ile çoklu seçim, seçili
noktaları birlikte sürükleme ve sağ tık "Birleştir" menüsü.

- Tık: noktayı seçer (sürükleyince seçili bütün noktalar birlikte taşınır).
- Shift+tık: seçime ekler / çıkarır. Ctrl+kutu: seçimden çıkarır.
- Boşlukta basılı sürükleme: kutu ile seçim (Shift: ekle). Taslak boşken Seç aracı eskisi gibi
  tıkları Blender'a bırakır; boşluğa tık (sürüklemeden) Blender'ın nesne seçimini çalıştırır.
- Sağ tık (2+ nokta): Birleştir menüsü. Seçim sırası önemlidir (ilk seçilen / son seçilen).

BLENDCAD_OT_draw (draw.py) bu mixin'den miras alır; metotlar self üzerinden birbirini çağırır.
"""
import bpy
import math
import numpy as np

from . import constraints
from . import handles as hd
from .draw_orient import ORIENTS
from .draw_common import (
    COL_ACTIVE, COL_GUIDE, COL_TEXT, _dashed, _marker, _move_node, _poly, _project, _rect, _text,
)

COL_MSEL = (1.0, 0.55, 0.1, 1.0)


class SelectMixin:
    """Seç aracında taslak noktalarının çoklu seçimi, birlikte taşınması ve birleştirilmesi."""

    def _sel_init(self):
        self.msel = []          # seçili taslak noktaları, seçim sırasıyla: ("pt", çizgi, düğüm)
        self.sbox = None        # kutu seçimi: {"p0", "p1", "moved", "mode"}
        self.smenu = None       # birleştir menüsü: {"x", "y", "items", "hover"}

    # ------------------------------------------------------------ yardımcılar

    def _node_count(self, si):
        st = self.sketch[si]
        n = len(st["segs"])
        return n if st["cyclic"] else n + 1

    def _msel_valid(self):
        """Taslak değiştiyse geçersiz kalan seçimleri ayıklar."""
        out = []
        for k in getattr(self, "msel", None) or ():
            if k[0] == "pt" and k[1] < len(self.sketch) and k[2] < self._node_count(k[1]) and \
                    k not in out:
                out.append(k)
        self.msel = out
        return out

    def _msel_drag_keys(self, key):
        """Sürüklenen nokta seçiliyse birlikte taşınacak diğer seçili noktalar."""
        if self.tool != "SELECT" or key[0] != "pt":
            return []
        sel = self._msel_valid()
        if key not in sel or len(sel) < 2:
            return []
        return [k for k in sel if k != key]

    def _node_pts(self):
        """Taslaktaki bütün düğümler: [(anahtar, konum)]."""
        return [(k, p) for k, p in self._sketch_items() if k[0] == "pt"]

    # ------------------------------------------------------------ olaylar

    def _sel_event(self, context, event, mx, my, press):
        """Seç aracında taslak noktası seçimi; işlendiyse {"RUNNING_MODAL"}, değilse None."""
        if self.tool != "SELECT" or self.phase != "DRAW":
            return None
        if self.smenu is not None:
            return self._smenu_event(context, event, mx, my, press)
        if self.sbox is not None:
            return self._sbox_event(context, event, mx, my, press)
        if self.sk_drag is not None or not self.sketch:
            return None
        if event.type == "RIGHTMOUSE" and press and self._selmenu_here(mx, my):
            if self._skc_at(mx, my) is not None or constraints.glyph_at(mx, my) is not None:
                return None                      # kısıt simgesi: eskisi gibi (sil / menü)
            self._smenu_open(mx, my)
            self._rc_eat = True
            self.area.tag_redraw()
            return {"RUNNING_MODAL"}
        if event.type == "RIGHTMOUSE" and not press and getattr(self, "_rc_eat", False):
            self._rc_eat = False
            return {"RUNNING_MODAL"}
        if event.type == "V" and press and not (event.ctrl or event.alt or event.shift) and \
                self._ht_nodes():                # v0.38.0: Blender gibi V: tutamaç türü
            self._smenu_open(mx, my)
            self.area.tag_redraw()
            return {"RUNNING_MODAL"}
        if event.type != "LEFTMOUSE" or not press or self.gmenu is not None:
            return None
        if self._pivot_hit(mx, my) is not None or self._orient_label_hit(mx, my):
            return None                          # pivot oku / yönelim yazısı (draw_edit)
        h = self._sketch_hit(mx, my)
        if h is not None and h[0][0] == "pt":
            key = h[0]
            sel = self._msel_valid()
            if event.shift:                      # seçime ekle / çıkar
                if key in sel:
                    sel.remove(key)
                else:
                    sel.append(key)
                self.sk_sel = sel[-1] if sel else None
                self._status(context, self._msel_msg())
                self.area.tag_redraw()
                return {"RUNNING_MODAL"}
            if key not in sel:
                self.msel = [key]
            return None                          # sürükleme draw_edit'te başlar
        if h is not None:
            return None                          # tutamaç: tek başına sürüklenir
        if not (event.shift or event.ctrl) and self._seg_hit(mx, my) is not None:
            self.msel = []
            return None                          # v0.42.0: eğriden tutup şekillendir (draw_edit)
        s = self.ui_scale
        if mx > self.region.width - 110 * s and my > self.region.height - 260 * s:
            return None                          # sağ üst: Blender'ın gezinme gizmosu
        mode = "sub" if event.ctrl else ("add" if event.shift else "set")
        self.sbox = {"p0": (mx, my), "p1": (mx, my), "moved": False, "mode": mode}
        self.area.tag_redraw()
        return {"RUNNING_MODAL"}

    def _sbox_event(self, context, event, mx, my, press):
        b = self.sbox
        if event.type in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"}:
            b["p1"] = (mx, my)
            if math.hypot(mx - b["p0"][0], my - b["p0"][1]) >= 4 * self.ui_scale:
                b["moved"] = True
            self.area.tag_redraw()
            return {"RUNNING_MODAL"}
        if event.type == "LEFTMOUSE" and not press:
            self.sbox = None
            if b["moved"]:
                self._sbox_apply(b["p0"], (mx, my), b["mode"])
                self._status(context, self._msel_msg())
            elif self.msel or self.sk_sel is not None:
                self.msel, self.sk_sel = [], None       # boşluğa tık: seçimi bırak
                self._status(context, "Seçim bırakıldı")
            else:
                self._blender_click(context, mx, my, b["mode"] == "add")
            self.area.tag_redraw()
            return {"RUNNING_MODAL"}
        if (event.type in {"RIGHTMOUSE", "ESC"}) and press:
            self.sbox = None
            self.area.tag_redraw()
            return {"RUNNING_MODAL"}
        return {"RUNNING_MODAL"} if event.type == "LEFTMOUSE" else None

    def _sbox_apply(self, p0, p1, mode):
        lo_x, hi_x = min(p0[0], p1[0]), max(p0[0], p1[0])
        lo_y, hi_y = min(p0[1], p1[1]), max(p0[1], p1[1])
        items = self._node_pts()
        sel = [] if mode == "set" else self._msel_valid()
        if items:
            M = np.array(self.rv3d.perspective_matrix, dtype=np.float64)
            px, ok, _ = _project(np.array([p for _, p in items]), M, self.region)
            for i in range(len(items)):
                if not ok[i] or not (lo_x <= px[i, 0] <= hi_x and lo_y <= px[i, 1] <= hi_y):
                    continue
                k = items[i][0]
                if mode == "sub":
                    if k in sel:
                        sel.remove(k)
                elif k not in sel:
                    sel.append(k)
        self.msel = sel
        self.sk_sel = sel[-1] if sel else None   # pivot: oklarla seçimi eksende taşı

    def _blender_click(self, context, mx, my, extend):
        """Taslak noktası seçimi yokken boşluğa tık: Blender'ın nesne seçimi (eski davranış)."""
        self.dirty = True
        try:
            with context.temp_override(area=self.area, region=self.region):
                bpy.ops.view3d.select(extend=extend, deselect_all=not extend,
                                      location=(int(mx), int(my)))
        except Exception:
            pass

    def _ht_nodes(self):
        """Tutamaç türü uygulanacak düğümler: [(çizgi, düğüm)] (seçili noktalar; yoksa seçili
        nokta / tutamacın noktası)."""
        out = []
        for k in self._msel_valid():
            out.append((k[1], k[2]))
        k = self.sk_sel
        if not out and k is not None and k[1] < len(self.sketch):
            if k[0] == "pt" and k[2] < self._node_count(k[1]):
                out.append((k[1], k[2]))
            elif k[0] == "h" and k[2] < len(self.sketch[k[1]]["segs"]):
                j = k[2] if k[3] == 1 else k[2] + 1
                if self.sketch[k[1]]["cyclic"]:
                    j %= self._node_count(k[1])
                out.append((k[1], j))
        return out

    def _selmenu_here(self, mx, my):
        """Sağ tık seçim menüsünü açar mı: 2+ nokta seçiliyse her yerde, tek seçimde o
        noktanın (ya da tutamacının) üstünde."""
        if len(self._msel_valid()) >= 2:
            return True
        nodes = self._ht_nodes()
        if len(nodes) != 1:
            return False
        h = self._sketch_hit(mx, my)
        if h is None:
            return False
        k = h[0]
        if k[0] == "pt":
            return (k[1], k[2]) == nodes[0]
        return k == self.sk_sel

    def _msel_msg(self):
        n = len(self._msel_valid())
        if n == 0:
            return "Seçim yok"
        if n == 1:
            return "1 nokta seçili · Shift+tık / kutu: ekle · sürükle: taşı"
        return (f"{n} nokta seçili · sürükle: birlikte taşı · sağ tık: birleştir / tutamaç · "
                "V: tutamaç türü · Ctrl+X: çöz · Esc: seçimi bırak")

    # ------------------------------------------------------------ birleştir menüsü

    def _merge_items(self):
        n = len(self.msel)
        if n == 2:
            items = [("TO_LAST", "1. noktayı 2. noktaya taşı"),
                     ("TO_FIRST", "2. noktayı 1. noktaya taşı"),
                     ("MID", "Ortada birleştir")]
        else:
            items = [("TO_LAST", f"Hepsini son seçilene taşı ({n} nokta)"),
                     ("TO_FIRST", "Hepsini ilk seçilene taşı"),
                     ("MID", "Ortada birleştir (ortalama)")]
        items.append(("CLEAR", "Seçimi bırak"))
        return items

    def _selmenu_items(self):
        """Seçim menüsü: [(kimlik, etiket, bölüm)]. Bölümler: Birleştir (2+ nokta), Tutamaç
        türü, Pivot yönelimi; sonda Seçimi bırak."""
        out = []
        if len(self._msel_valid()) >= 2:
            for ident, label in self._merge_items():
                if ident != "CLEAR":
                    out.append((ident, label, "Birleştir"))
        nodes = self._ht_nodes()
        if nodes:
            out.append(("DISSOLVE", f"Çöz / Dissolve Vertices ({len(nodes)}) · Ctrl+X", "Nokta"))
            cur = {hd.node_type(self.sketch[si]["segs"], self.sketch[si]["cyclic"], j)
                   for si, j in nodes}
            for t in hd.TYPES:
                out.append(("HT_" + t, hd.LABELS[t] + (" ✓" if cur == {t} else ""),
                            "Tutamaç türü"))
            out.append(("HT_TOGGLE", "Serbest ⇄ Hizalı", "Tutamaç türü"))
        o = self._orient()
        for ident, name in ORIENTS:
            out.append(("OR_" + ident, name + (" ✓" if ident == o else ""), "Pivot yönelimi"))
        out.append(("CLEAR", "Seçimi bırak", ""))
        return out

    def _selmenu_run(self, context, ident):
        """Seçim menüsündeki işlem (şerit menüsü de bunu çağırır)."""
        if ident == "CLEAR":
            self.msel, self.sk_sel = [], None
            self._status(context, "Seçim bırakıldı")
            return True
        if ident.startswith("OR_"):
            self._status(context, self._orient_set(context, ident[3:]))
            return True
        if ident.startswith("HT_"):
            return self._set_handles(context, ident[3:])
        if ident == "DISSOLVE":
            return self._dissolve_nodes(context)
        return self._merge_points(context, ident)

    def _set_handles(self, context, typ):
        """v0.38.0: seçili noktaların tutamaç türü (FREE / ALIGNED / AUTO / VECTOR / TOGGLE)."""
        nodes = self._ht_nodes()
        if not nodes:
            self._status(context, "Tutamaç türü: önce nokta seç")
            return False
        by = {}
        for si, j in nodes:
            by.setdefault(si, []).append(j)
        new = list(self.sketch)
        last = None
        for si, js in by.items():
            st = self.sketch[si]
            segs = [dict(sg, p=tuple(np.array(q) for q in sg["p"])) for sg in st["segs"]]
            for j in js:
                if typ == "TOGGLE":
                    last = hd.toggle_free_align(segs, st["cyclic"], j)
                else:
                    hd.set_type(segs, st["cyclic"], j, typ)
                    last = typ
            new[si] = dict(st, segs=segs)
        self.sketch = new
        self.dirty = True
        if getattr(self, "skc", None):
            self._sk_solve()
        name = hd.LABELS.get(last, last)
        self._status(context, f"Tutamaç türü: {name} ({len(nodes)} nokta) · Bitir (Ctrl+Enter) "
                              "ile kaydet")
        return True

    def _smenu_open(self, mx, my):
        """Seçim menüsü: şerit açıksa şeridin sağ tık menüsünde, değilse kendi menüsü."""
        try:
            from . import ribbon_ctx, ribbon_state
            if ribbon_state.is_running() and ribbon_ctx.open_menu({"kind": "MERGE"}, mx, my):
                return
        except Exception:
            pass
        self.smenu = {"x": mx, "y": my, "hover": None,
                      "items": [(i, (f"{sec}: " if sec else "") + lab)
                                for i, lab, sec in self._selmenu_items()]}

    def _merge_hover(self):
        """Menüde üzerine gelinen birleştirme türü (önizleme için) ya da None."""
        if self.smenu is not None:
            return self.smenu.get("hover")
        try:
            from . import ribbon_state
            rb = ribbon_state.STATE.get("ribbon")
            h = rb.menu.hover if rb is not None and rb.menu.is_open() else None
            return h[2:] if isinstance(h, str) and h.startswith("m_") else None
        except Exception:
            return None

    def _smenu_rows(self):
        m = self.smenu
        s = self.ui_scale
        w, h = 290 * s, 22 * s
        x0 = min(m["x"] + 4 * s, max(self.region.width - w - 4 * s, 0))
        top = m["y"] - 4 * s
        rows = []
        title_h = 18 * s
        y = top - title_h
        for ident, label in m["items"]:
            rows.append((x0, y - h, x0 + w, y, ident, label))
            y -= h
        return rows, (x0, y - 3 * s, x0 + w, top)

    def _smenu_event(self, context, event, mx, my, press):
        rows, box = self._smenu_rows()
        hit = next((r[4] for r in rows if r[0] <= mx <= r[2] and r[1] <= my <= r[3]), None)
        if event.type in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"}:
            if hit != self.smenu["hover"]:
                self.smenu["hover"] = hit
                self.area.tag_redraw()
            return {"RUNNING_MODAL"}
        if not press:
            return {"RUNNING_MODAL"} if event.type in {"LEFTMOUSE", "RIGHTMOUSE"} else None
        if event.type == "LEFTMOUSE" and hit is not None:
            self.smenu = None
            self._selmenu_run(context, hit)
            self.area.tag_redraw()
            return {"RUNNING_MODAL"}
        if event.type in {"LEFTMOUSE", "RIGHTMOUSE", "ESC"}:
            self.smenu = None                    # dışarı tık / sağ tık / Esc: kapat
            self.area.tag_redraw()
            return {"RUNNING_MODAL"}
        return None

    # ------------------------------------------------------------ birleştir

    def _merge_points(self, context, mode):
        """Seçili taslak noktalarını tek noktada birleştirir.
        TO_LAST: diğerleri son seçilene, TO_FIRST: ilk seçilene, MID: ortalamada.
        Aynı çizginin iki ucu birleşirse çizgi kapanır; aynı çizgide komşu iki nokta
        birleşirse aradaki sıfır boylu parça silinir."""
        sel = self._msel_valid()
        if len(sel) < 2:
            self._status(context, "Birleştirmek için en az iki nokta seç")
            return False
        pos = [np.asarray(self._item_pos(k), dtype=np.float64) for k in sel]
        if mode == "TO_FIRST":
            target, keep = pos[0], sel[0]
        elif mode == "MID":
            target, keep = np.mean(pos, axis=0), None
        else:
            target, keep = pos[-1], sel[-1]
        movers = [k for k in sel if k != keep]
        groups = {}
        for k in sel:
            groups.setdefault(k[1], set()).add(k[2])
        new_sketch = []
        closed = []
        for si, st in enumerate(self.sketch):
            if si not in groups:
                new_sketch.append(st)
                continue
            segs = [dict(sg, p=tuple(np.array(q) for q in sg["p"])) for sg in st["segs"]]
            for k in movers:
                if k[1] == si:
                    _move_node(segs, k[2], target, st["cyclic"])
            js = groups[si]
            n = len(segs)
            cyclic = st["cyclic"]
            scale = 1.0 + float(np.abs(target).max())

            def zero(j):
                return float(np.linalg.norm(np.asarray(segs[j]["p"][0]) -
                                            np.asarray(segs[j]["p"][3]))) <= 1e-9 * scale
            # aynı çizgide birleşen komşu düğümler: sıfır boylu parça silinir
            nxt = (lambda j: (j + 1) % n) if cyclic else (lambda j: j + 1)
            drop = [j for j in range(n) if j in js and nxt(j) in js and zero(j)]
            # açık çizginin iki ucu birleşti: çizgi kapanır
            close = not cyclic and n >= 2 and 0 in js and n in js
            if drop:                              # oto kısıt "chain" referanslarını eşle
                remap = {}
                for j in range(n):
                    if j not in drop:
                        remap[j] = len(remap)
                for j in remap:
                    auto = []
                    for a in segs[j].get("auto", ()):
                        if a[0] == "REF" and a[2][0] == "chain":
                            if a[2][1] not in remap:
                                continue
                            a = (a[0], a[1], ("chain", remap[a[2][1]]) + tuple(a[2][2:]))
                        auto.append(a)
                    if "auto" in segs[j]:
                        segs[j]["auto"] = auto
            segs = [sg for j, sg in enumerate(segs) if j not in drop]
            if not segs:
                continue                          # bütün çizgi tek noktaya indi: silinir
            if close and len(segs) >= 2:
                cyclic = True
            if cyclic and len(segs) < 2:
                cyclic = False
            nst = dict(st, segs=segs, cyclic=cyclic)
            if drop or cyclic != st["cyclic"]:
                nst["node_ids"] = {}              # düğüm sırası değişti: dış bağlar düşer
                nst.pop("uid", None)              # yapı değişti: taslak kısıtları bağ kaybeder
            if cyclic and not st["cyclic"]:
                closed.append(len(new_sketch))
            new_sketch.append(nst)
        n_pts = len(sel)
        msg = {"TO_LAST": "son seçilene", "TO_FIRST": "ilk seçilene",
               "MID": "ortada"}[mode]
        self.msel, self.sk_sel = [], None
        self._set_sketch(context, new_sketch, f"{n_pts} nokta birleştirildi ({msg})" +
                         (" · çizgi kapandı (F: yüzey)" if closed else ""))
        if closed:
            self.last_closed = ("sketch", closed[-1])
        return True

    # ------------------------------------------------------------ çöz

    def _dissolve_nodes(self, context, nodes=None):
        """v0.44.0: düğümleri çözer (Blender: Dissolve Vertices, Ctrl+X). Düğüm silinir, iki
        yanındaki parçalar biçimi koruyan tek parça olur; açık çizginin ucu uç parçasıyla gider.
        nodes: [(çizgi, düğüm)]; None = seçili noktalar."""
        nodes = self._ht_nodes() if nodes is None else nodes
        if not nodes:
            self._status(context, "Çöz: önce nokta seç")
            return False
        by = {}
        for si, j in nodes:
            by.setdefault(si, set()).add(j)
        new = []
        for si, st in enumerate(self.sketch):
            if si not in by:
                new.append(st)
                continue
            try:
                segs, cyclic, remap = hd.dissolve(st["segs"], st["cyclic"], by[si])
            except ValueError as e:
                self._status(context, f"Çöz: {e}")
                return False
            if segs is None:
                continue                          # açık çizgide tek nokta kaldı: çizgi gider
            for i, ni in remap.items():           # oto kısıt "chain" referanslarını eşle
                if "auto" not in segs[ni]:
                    continue
                auto = []
                for a in segs[ni]["auto"]:
                    if a[0] == "REF" and a[2][0] == "chain":
                        if a[2][1] not in remap:
                            continue
                        a = (a[0], a[1], ("chain", remap[a[2][1]]) + tuple(a[2][2:]))
                    auto.append(a)
                segs[ni]["auto"] = auto
            nst = dict(st, segs=segs, cyclic=cyclic)
            nst["node_ids"] = {}                  # düğüm sırası değişti: dış bağlar düşer
            nst.pop("uid", None)                  # yapı değişti: taslak kısıtları bağ kaybeder
            new.append(nst)
        n = sum(len(v) for v in by.values())
        self._set_sketch(context, new, f"{n} nokta çözüldü (Dissolve Vertices) · Bitir "
                                       "(Ctrl+Enter) ile kaydet")
        return True

    # ------------------------------------------------------------ çizim

    def _draw_select2d(self, region):
        if self.tool != "SELECT" or self.phase != "DRAW":
            return
        s = self.ui_scale
        sel = self._msel_valid()
        for i, k in enumerate(sel):
            pos = self._item_pos(k)
            p = self._px(pos) if pos is not None else None
            if p is None:
                continue
            r = 5.0 * s
            _poly([(p[0] - r, p[1] - r), (p[0] + r, p[1] - r), (p[0] + r, p[1] + r),
                   (p[0] - r, p[1] + r)], COL_MSEL, 2.4, region, closed=True)
            if len(sel) > 1:
                _text(p[0] + 7 * s, p[1] + 6 * s, str(i + 1), COL_MSEL, int(10 * s))
        b = self.sbox
        if b is not None and b["moved"]:
            (x0, y0), (x1, y1) = b["p0"], b["p1"]
            pts = [(x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0)]
            if b["mode"] == "sub":
                for a, c in zip(pts[:-1], pts[1:]):
                    _dashed(a, c, COL_GUIDE, region)
            else:
                _poly(pts, COL_ACTIVE, 1.2, region)
        hov = self._merge_hover()
        if hov in ("TO_LAST", "TO_FIRST", "MID") and len(sel) >= 2:    # birleşme önizlemesi
            pos = [np.asarray(self._item_pos(k)) for k in sel]
            tgt = pos[-1] if hov == "TO_LAST" else (
                pos[0] if hov == "TO_FIRST" else np.mean(pos, axis=0))
            tp = self._px(tgt)
            if tp is not None:
                for q in pos:
                    qp = self._px(q)
                    if qp is not None:
                        _dashed(qp, tp, COL_GUIDE, region, dash=4, gap=3)
                _marker("Kesişim", tp[0], tp[1], 6 * s, region)
        m = self.smenu
        if m is not None:
            rows, box = self._smenu_rows()
            x0, y0, x1, y1 = box
            _rect(x0, y0, x1, y1, (0.1, 0.1, 0.12, 0.94))
            _text(x0 + 7 * s, y1 - 14 * s, f"Seçili noktalar · {max(len(sel), 1)}", COL_ACTIVE,
                  int(10 * s))
            for rx0, ry0, rx1, ry1, ident, label in rows:
                if m["hover"] == ident:
                    _rect(rx0 + 2 * s, ry0 + 1 * s, rx1 - 2 * s, ry1 - 1 * s,
                          (0.25, 0.45, 0.75, 1.0))
                _text(rx0 + 9 * s, ry0 + 7 * s, label, COL_TEXT, int(11 * s))
