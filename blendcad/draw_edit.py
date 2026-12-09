"""Taslak düzenleme: nokta / tutamaç seçme ve sürükleme, pivot, sürüklerken yakalama ve
ızgara, eksen kilidi.

BLENDCAD_OT_draw (draw.py) bu mixin'den miras alır; metotlar self üzerinden birbirini çağırır.
"""
import bpy
import math
import numpy as np

from . import drawmath as dm
from .draw_common import (
    AXIS_COLS, COL_GUIDE, COL_RUBBER, COL_TEXT, GRID_PX, GUIDE_PX, MODIFIERS, MODIFY_TOOLS,
    PASS_KEYS,
    _dashed, _move_handle, _move_node, _poly, _project, _text, parse_angle, parse_length,
)
from . import core
from . import handles as hd


class EditMixin:
    """Taslak düzenleme: nokta / tutamaç seçme ve sürükleme, pivot, sürüklerken yakalama ve
    ızgara, eksen kilidi."""

    def _sketch_items(self):
        """Taslaktaki sürüklenebilir noktalar ve (eğri parçalarında) tutamaçlar."""
        items = []
        for si, st in enumerate(self.sketch):
            segs = st["segs"]
            n = len(segs)
            nodes = n if st["cyclic"] else n + 1
            for j in range(nodes):
                pos = segs[j]["p"][0] if j < n else segs[-1]["p"][3]
                items.append((("pt", si, j, 0), pos))
            for j, sg in enumerate(segs):
                if sg["kind"] != "line":
                    items.append((("h", si, j, 1), sg["p"][1]))
                    items.append((("h", si, j, 2), sg["p"][2]))
        return items

    def _sketch_hit(self, mx, my):
        items = self._sketch_items()
        if not items:
            return None
        M = np.array(self.rv3d.perspective_matrix, dtype=np.float64)
        P = np.array([p for _, p in items])
        px, ok, _ = _project(P, M, self.region)
        d = np.where(ok, np.linalg.norm(px - np.array([mx, my]), axis=1), np.inf)
        r = 8 * self.ui_scale
        best = None
        for i in np.argsort(d)[:6]:
            if d[i] > r:
                break
            key = items[int(i)][0]
            pri = 0 if key[0] == "pt" else 1
            if best is None or (pri, d[i]) < best[0]:
                best = ((pri, d[i]), key, items[int(i)][1])
        return None if best is None else (best[1], best[2])

    def _seg_grab_ok(self):
        """v0.42.0: eğriden tutma — kalemde ve süren zincirde (tık nokta koyar) kapalı."""
        return self.tool != "PEN" and (self.tool == "SELECT" or self._anchor() is None) and \
            self.phase == "DRAW"

    def _seg_hit(self, mx, my):
        """v0.42.0: imlecin altındaki taslak eğrisi: (("seg", si, j, t), nokta) ya da None.
        Uçlara çok yakın tutulursa None (nokta tutulur)."""
        if not self.sketch:
            return None
        M = np.array(self.rv3d.perspective_matrix, dtype=np.float64)

        def project(Q):
            px, ok, _ = _project(Q, M, self.region)
            return px, ok

        r = 7 * self.ui_scale
        best = None
        for si, st in enumerate(self.sketch):
            for j, sg in enumerate(st["segs"]):
                t, dd = hd.seg_closest_t(sg["p"], project, (mx, my))
                if t is not None and dd <= r and (best is None or dd < best[0]):
                    best = (dd, si, j, t)
        if best is None or not (hd.SEG_T_MIN <= best[3] <= hd.SEG_T_MAX):
            return None
        _dd, si, j, t = best
        return ("seg", si, j, t), hd.bez_point(self.sketch[si]["segs"][j]["p"], t)

    def _sketch_event(self, context, event, mx, my, press):
        """Taslak noktası / tutamacı üzerinde: üstüne gelince vurgula, basılı sürükleyince
        düzenle. Sürüklemeden bırakılırsa normal tık olarak çalışır."""
        if not self.sketch or self.tool.startswith("C_") or self.tool in MODIFY_TOOLS:
            if self.sk_hover is not None:
                self.sk_hover = None
                self.seg_hover = None
            return False
        if event.type in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"}:
            h = self._sketch_hit(mx, my)
            if (h and h[0]) != (self.sk_hover and self.sk_hover[0]):
                self.sk_hover = h
                self.area.tag_redraw()
            sh = self._seg_hit(mx, my) if h is None and self.tool == "SELECT" else None
            if (sh is None) != (getattr(self, "seg_hover", None) is None) or sh is not None:
                self.seg_hover = sh
                self.area.tag_redraw()
            return False
        if event.type == "LEFTMOUSE" and press and self.pen is None:
            if self._orient_label_hit(mx, my):    # v0.38.0: pivot yönelimini değiştir
                self._status(context, self._orient_cycle(context))
                self.area.tag_redraw()
                return True
            axis = self._pivot_hit(mx, my)
            if axis is not None:
                key = self.sk_sel
                pos = self._item_pos(key)
            else:
                h = self._sketch_hit(mx, my)
                if h is None and self._seg_grab_ok():
                    h = self._seg_hit(mx, my)     # v0.42.0: eğrinin herhangi bir yerinden
                if h is None:
                    return False
                key, pos = h
                if key[0] == "pt" and not self._msel_drag_keys(key) and \
                        self._jn_start(context, pos, mx, my):
                    self.sk_sel = key            # v0.34.0: birleşim → eğriler üzerinde kaydır
                    self.area.tag_redraw()
                    return True
            self._refs_sync(context)              # yakalama referansları güncel olsun
            st = self.sketch[key[1]]
            base = self._cur_plane() or self.tmp_plane or self._make_plane(self.plane_mode, pos)
            if key[0] == "seg":                  # eğri tutuldu: görünüşe dik düzlemde değil,
                base = self._seg_plane(st["segs"][key[2]], pos)   # eğrinin düzleminde kayar
            self.sk_sel = key if key[0] != "seg" else None
            self.typed, self.field = ["", ""], 0
            multi = self._msel_drag_keys(key)     # v0.37: Seç aracında çoklu seçim birlikte
            origs = {si: [dict(sg, p=tuple(np.array(q) for q in sg["p"]))
                          for sg in self.sketch[si]["segs"]]
                     for si in {k[1] for k in multi}}
            aor = self._orient() if axis is not None else None
            self.sk_drag = {"key": key, "press": (mx, my), "moved": axis is not None,
                            "axis": axis, "pivot": axis is not None, "aor": aor,
                            "avec": self._orient_basis(aor, key)[axis] if axis is not None
                            else None,
                            "orig": [dict(sg, p=tuple(np.array(q) for q in sg["p"]))
                                     for sg in st["segs"]],
                            "pos": np.asarray(pos, dtype=np.float64).copy(),
                            "ctx": context,
                            "plane": base.moved(pos), "event": (mx, my),
                            "grab": self._grab_offset(base.moved(pos), pos, mx, my),
                            "multi": multi, "origs": origs,
                            "mpos": {k: np.asarray(self._item_pos(k), dtype=np.float64).copy()
                                     for k in multi}}
            self.area.tag_redraw()
            return True
        return False

    def _seg_plane(self, sg, pos):
        """Tutulan eğrinin düzlemi (düz / belirsizse çizim ya da görünüş düzlemi)."""
        P = [np.asarray(q, dtype=np.float64) for q in sg["p"]]
        n = np.zeros(3)
        for a, b in ((P[1] - P[0], P[3] - P[0]), (P[2] - P[0], P[3] - P[0]),
                     (P[1] - P[0], P[2] - P[0])):
            c = np.cross(a, b)
            if float(np.linalg.norm(c)) > float(np.linalg.norm(n)):
                n = c
        ln = float(np.linalg.norm(n))
        chord = float(np.linalg.norm(P[3] - P[0])) + 1e-12
        if ln > 1e-6 * chord * chord:
            return dm.Plane.from_normal(pos, n / ln, "SEG", u_hint=self._view_right())
        pl = self._cur_plane() or self.tmp_plane
        if pl is not None and abs(float(np.dot(pl.n, P[3] - P[0]))) < 1e-9 * chord + 1e-12:
            return pl.moved(pos)
        return dm.Plane.from_normal(pos, -self._view_dir(), "VIEW", u_hint=self._view_right())

    def _grab_offset(self, plane, pos, mx, my):
        """v0.39.0: göreli sürükleme — basılan yer ile noktanın farkı (düzlemde). Nokta
        imlecin altına atlamaz, farenin hareketi kadar kayar. Ayar kapalıysa sıfır."""
        try:
            import bpy
            if not getattr(bpy.context.scene, "blendcad_drag_relative", True):
                return None
            ro, rd = self._ray(mx, my)
            hit = plane.ray_hit(ro, rd)
        except Exception:
            return None
        if hit is None:
            return None
        off = np.asarray(hit, dtype=np.float64) - np.asarray(pos, dtype=np.float64)
        return off if float(np.linalg.norm(off)) > 1e-12 else None

    def _item_pos(self, key):
        try:
            st = self.sketch[key[1]]
            segs = st["segs"]
            if key[0] == "pt":
                j = key[2]
                return segs[j]["p"][0] if j < len(segs) else segs[-1]["p"][3]
            return segs[key[2]]["p"][key[3]]
        except Exception:
            return None

    def _pivot_axes(self):
        """Seçili noktadaki pivotun eksen okları: [(eksen, merkez px, uç px)]."""
        if self.sk_sel is None:
            return []
        pos = self._item_pos(self.sk_sel)
        if pos is None:
            self.sk_sel = None
            return []
        c = self._px(pos)
        if c is None:
            return []
        L = 48.0 * self.ui_scale
        out = []
        basis = self._orient_basis(None, self.sk_sel)   # v0.38.0: seçili yönelim
        for k in range(3):
            ax = basis[k]
            q = self._px(np.asarray(pos) + ax * 50.0 * self.ui_scale * self._px_size(pos))
            if q is None:
                continue
            d = np.array(q) - np.array(c)
            n = float(np.linalg.norm(d))
            if n < 4.0:
                continue                         # bakış doğrultusundaki eksen
            out.append((k, c, (c[0] + d[0] / n * L, c[1] + d[1] / n * L)))
        return out

    def _pivot_hit(self, mx, my):
        for k, c, e in self._pivot_axes():
            a, b = np.array(c), np.array(e)
            ab = b - a
            t = float(np.clip(np.dot(np.array([mx, my]) - a, ab) / max(np.dot(ab, ab), 1e-9),
                              0.0, 1.0))
            if t < 0.2:
                continue                         # merkez: noktanın kendisi
            if float(np.linalg.norm(a + ab * t - np.array([mx, my]))) <= 6 * self.ui_scale:
                return k
        return None

    def _draw_pivot(self, region):
        if self.sk_sel is None:
            return
        pos = self._item_pos(self.sk_sel)
        c = self._px(pos) if pos is not None else None
        if c is None:
            return
        s = self.ui_scale
        lock = self.sk_drag["axis"] if self.sk_drag else None
        for k, c0, e in self._pivot_axes():
            col = AXIS_COLS[k]
            w = 3.0 if lock == k else 2.0
            _poly([c0, e], col, w, region)
            d = np.array(e) - np.array(c0)
            d /= max(float(np.linalg.norm(d)), 1e-9)
            nrm = np.array([-d[1], d[0]])
            tip = np.array(e)
            base = tip - d * 9 * s
            _poly([tuple(base + nrm * 4 * s), tuple(tip), tuple(base - nrm * 4 * s)], col, w,
                  region, closed=True)
            _text(e[0] + 4 * s, e[1] + 2 * s, "XYZ"[k], col, int(10 * s))
        pts = [(c[0] + 7 * s * math.cos(a), c[1] + 7 * s * math.sin(a))
               for a in np.linspace(0, 2 * math.pi, 17)[:-1]]
        _poly(pts, (1.0, 1.0, 1.0, 0.9), 1.5, region, closed=True)
        lr = self._orient_label_rect()            # v0.38.0: yönelim (tıkla / virgül)
        if lr is not None:
            from .draw_orient import ORIENT_NAMES
            from .draw_common import _rect
            _rect(lr[0], lr[1], lr[2], lr[3], (0.1, 0.1, 0.12, 0.7))
            _text(lr[0] + 7 * s, lr[1] + 4 * s, ORIENT_NAMES[self._orient()],
                  (0.85, 0.85, 0.9, 1.0), int(10 * s))
        _poly([(c[0] - 11 * s, c[1]), (c[0] + 11 * s, c[1])], (1, 1, 1, 0.6), 1.0, region)
        _poly([(c[0], c[1] - 11 * s), (c[0], c[1] + 11 * s)], (1, 1, 1, 0.6), 1.0, region)

    def _drag_own(self):
        """Sürüklenen nokta(lar)ın eski konumları (yakalama onlara yapışmaz)."""
        d = self.sk_drag
        return [d["pos"]] + [d["mpos"][k] for k in d.get("multi") or ()]

    def _surf_fit_after_drag(self, context, d):
        """v0.45.0 Tutamaçları uydur: sürüklemeden etkilenen parçalar (ve komşuları: hizalı /
        otomatik tutamaçlar onları da oynatır) yüzeye oturtulur."""
        by = {}
        for k in [d["key"]] + list(d.get("multi") or ()):
            if k[1] >= len(self.sketch):
                continue
            j = k[2]
            lo, hi = (j - 1, j + 1) if k[0] in ("h", "seg") else (j - 2, j + 1)
            by.setdefault(k[1], set()).update(range(lo, hi + 1))
        n = 0
        for si, idx in by.items():
            st = self.sketch[si]
            m = len(st["segs"])
            idx = {i % m for i in idx} if st["cyclic"] else idx
            segs = list(st["segs"])
            n += self._surf_fit_segs(context, segs, idx, self._surf_stroke_obj(context, st))
            st["segs"] = segs
        return n

    def _drag_cancel(self):
        d = self.sk_drag
        if d is not None:
            for si, orig in (d.get("origs") or {}).items():
                if si < len(self.sketch):
                    self.sketch[si]["segs"] = orig
            self.sketch[d["key"][1]]["segs"] = d["orig"]
        self.sk_drag = None
        self.dirty = True
        self.area.tag_redraw()

    def _drag_event(self, context, event, mx, my, press):
        d = self.sk_drag
        if event.type in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"}:
            if not d["moved"] and math.hypot(mx - d["press"][0], my - d["press"][1]) < \
                    4 * self.ui_scale:
                return {"RUNNING_MODAL"}
            if not d["moved"]:
                self._status(context, "Sürükleme · ölçü yaz (uzunluk, Tab: açı) · X/Y/Z: eksen "
                                      "kilidi · bırak / Enter: uygula · sağ tık / Esc: iptal")
            d["moved"] = True
            self._drag_apply(mx, my)
            self.area.tag_redraw()
            return {"RUNNING_MODAL"}
        if press and self._drag_typing(event, mx, my):
            return {"RUNNING_MODAL"}
        if (event.type == "LEFTMOUSE" and not press) or \
                (event.type in {"RET", "NUMPAD_ENTER"} and press):
            if any(self.typed):
                d["moved"] = True
            self.sk_drag = None
            self.typed, self.field = ["", ""], 0
            if self.tool == "SELECT":
                self.cursor, self.info, self.snap_kind = None, None, None
            if d["moved"]:
                self.dirty = True
                if self._surf_wire_mode() == "FIT":   # v0.45.0: tel yüzeye oturtulur
                    self._surf_fit_after_drag(context, d)
                if getattr(self, "skc", None):        # taslak kısıtları: sürüklenen yerinde
                    pref = set()
                    for k_ in [d["key"]] + list(d.get("multi") or ()):
                        if k_[0] == "pt" and k_[1] < len(self.sketch):
                            pref.add(("@sk", self._uid(k_[1]), k_[2]))
                    self._sk_solve(pref or None)
                n_ = 1 + len(d.get("multi") or ())
                self._status(context, (f"{n_} nokta taşındı" if n_ > 1 else "Taslak düzenlendi") +
                             " · Bitir (Ctrl+Enter) ile kaydet")
            elif self.tool == "SELECT":
                if d["key"][0] == "pt" and not d["pivot"]:
                    self.msel = [d["key"]]            # sürüklemeden tık: yalnız bu nokta
            else:
                self.sk_sel = None
                self._update(context, mx, my)     # sürüklenmedi: normal tık
                self._place(context)
                self._refresh(context)
            self.area.tag_redraw()
            return {"RUNNING_MODAL"}
        if event.type == "RIGHTMOUSE" and press:
            self._drag_cancel()
            return {"RUNNING_MODAL"}
        if event.type in {"X", "Y", "Z"} and press:
            ax = {"X": 0, "Y": 1, "Z": 2}[event.type]
            if event.shift:
                # v0.25.10: Blender gibi Shift+X = YZ düzlemi (o eksen dışındaki düzlem).
                # v0.38.0: 1. basış Global, 2. basış seçili yönelim, 3. basış kapalı.
                d.setdefault("plane0", d["plane"])
                d["axis"], d["aor"], d["avec"] = None, None, None
                pl = self._orient_plane_key(d, ax)
                d["plane"] = pl if pl is not None else d["plane0"]
                where = (pl.name + " düzleminde (kilitli)" if pl is not None else "düzlemde")
            else:
                self._orient_axis_key(d, ax)      # Global → yönelim → kapalı (Blender gibi)
                if d.get("plane_lock") is not None:
                    d["plane_lock"], d["plor"], d["plane"] = None, None, d["plane0"]
                where = self._axis_tag(d) + " ekseninde" if d["axis"] is not None \
                    else "düzlemde"
            if d["moved"]:
                self._drag_apply(mx, my)
            self._status(context, f"Sürükleme: {where} · X/Y/Z: eksen kilidi (2. basış: "
                                  "yönelim) · Shift+X/Y/Z: düzlem kilidi · virgül: yönelim · "
                                  "sağ tık / Esc: iptal")
            self.area.tag_redraw()
            return {"RUNNING_MODAL"}
        if event.type == "COMMA" and press and not event.ctrl and not event.alt:
            self._status(context, self._orient_cycle(context, -1 if event.shift else 1))
            if d["moved"]:
                self._drag_apply(mx, my)
            self.area.tag_redraw()
            return {"RUNNING_MODAL"}
        if event.type in MODIFIERS:
            self.ctrl = event.ctrl
            return {"RUNNING_MODAL"}
        return {"RUNNING_MODAL"} if event.type not in PASS_KEYS else {"PASS_THROUGH"}

    def _drag_typing(self, event, mx, my):
        """Sürüklerken ölçü yazma (çizimdeki gibi): rakamlar, Tab, Backspace. İşlendiyse True."""
        d = self.sk_drag
        if event.type == "TAB":
            if d["axis"] is None:
                self.field = 1 - self.field
        elif event.type == "BACK_SPACE":
            if not self.typed[self.field]:
                return True
            self.typed[self.field] = self.typed[self.field][:-1]
        else:
            ch = event.unicode or ""
            typing = bool(self.typed[self.field])
            if ch == "," and not typing:
                return False                     # v0.38.0: virgül = pivot yönelimi
            if not ch or event.ctrl or event.type in {"X", "Y", "Z"} or \
                    not (ch in "0123456789.,-+°" or
                         (typing and (ch.isalpha() or ch in "'\""))):
                return False                     # X / Y / Z: eksen kilidi
            self.typed[self.field] += ch
        d["moved"] = True
        self._drag_apply(mx, my)
        self.area.tag_redraw()
        return True

    def _dim_anchor(self):
        """Sürüklemede ölçünün alındığı nokta: tutamaçta bağlı olduğu nokta, noktada
        çizgideki komşu nokta (önceki; yoksa sonraki)."""
        d = self.sk_drag
        if d is None or d["key"][0] == "seg":
            return None
        if d["key"][0] == "h":
            return self._drag_anchor()
        st = self.sketch[d["key"][1]]
        segs = d["orig"]
        n = len(segs)
        j = d["key"][2]
        if j > 0:
            return np.array(segs[j - 1]["p"][0])
        if st["cyclic"] and n > 1:
            return np.array(segs[-1]["p"][0])
        if n >= 1:
            return np.array(segs[0]["p"][3])
        return None

    def _drag_anchor(self):
        """Sürüklenen tutamacın bağlı olduğu nokta (kılavuzlar ona göre)."""
        d = self.sk_drag
        if d is None or d["key"][0] != "h":
            return None
        sg = d["orig"][d["key"][2]]
        return np.array(sg["p"][0] if d["key"][3] == 1 else sg["p"][3])

    def _drag_apply(self, mx, my):
        """Taslak noktası / tutamacı sürükleme: çizimdeki bütün yakalamalar geçerli
        (uç / orta / merkez, yatay / dikey / paralel / dik / hiza / uzantı, ızgara);
        eksen kilidinde eksen boyunca ızgara adımı."""
        self.mouse = (mx, my)
        d = self.sk_drag
        key = d["key"]
        ro, rd = self._ray(mx, my)
        p0 = d["pos"]
        self.info, self.snap_kind = None, None
        self.surf = self.surf_label = None
        no_snap = self.ctrl or not self.snap_on
        if d["axis"] is None and key[0] != "h" and \
                (new := self._surf_drag(d, mx, my, no_snap)) is not None:
            pass                                   # v0.42.0: yüzeyde çiz açıkken yüzeyde
            # (v0.45.0: tutamaçlar yüzeye yapışmaz — kopça mıknatıstan etkilenmez)
        elif d["axis"] is not None:
            ax = np.asarray(d.get("avec") if d.get("avec") is not None else
                            np.eye(3)[d["axis"]], dtype=np.float64)
            glob = (d.get("aor") or "GLOBAL") == "GLOBAL"
            tag = self._axis_tag(d)
            rdn = rd / max(float(np.linalg.norm(rd)), 1e-15)
            w0 = ro - p0
            bb = float(np.dot(rdn, ax))
            den = 1.0 - bb * bb
            t = float(np.dot(w0, ax) - bb * np.dot(w0, rdn)) / den if den > 1e-9 else 0.0
            if d.get("grab") is not None:          # göreli: basılan yerin eksendeki payı
                t -= float(np.dot(d["grab"], ax))
            typed = self._signed_len(self.typed[0]) if self.typed[0] else None
            snap = None if (typed is not None or no_snap) else \
                self._point_snap_excluding(mx, my, ro, rd, self._drag_own())
            if typed is not None:
                t = typed
                self.info = {"kind": f"{tag} · yazılan"}
            elif snap is not None:                 # yakalama eksene izdüşer (v0.25.6)
                t = float(np.dot(np.asarray(snap[0], dtype=np.float64) - p0, ax))
                self.info = {"kind": f"{tag} · {snap[1]} hizası"}
            elif self.grid_on and not no_snap:
                q = p0 + ax * t
                gs = self._grid_step(q)
                if glob:                           # dünya ızgarasının çizgisine
                    g = round(float(q[d["axis"]]) / gs) * gs - float(p0[d["axis"]])
                else:                              # yönelimde: kaydırma ızgara adımında
                    g = round(t / gs) * gs
                if abs(g - t) <= GRID_PX * self.ui_scale * self._px_size(q):
                    t = g
                    self.info = {"kind": f"{tag} · Izgara"}
            new = p0 + ax * t
            if self.info is None:
                self.info = {"kind": f"{tag} ekseni"}
        else:
            plane = d["plane"]
            new = self._plane_hit(plane, ro, rd) if d.get("plane_lock") is not None \
                else plane.ray_hit(ro, rd)
            if new is None:
                return
            if d.get("grab") is not None:          # göreli: imlecin altına atlamaz
                off = d["grab"] - plane.n * float(np.dot(d["grab"], plane.n))
                new = np.asarray(new, dtype=np.float64) - off
            anc = self._dim_anchor()
            v0 = parse_length(self.typed[0]) if self.typed[0] else None
            v1 = parse_angle(self.typed[1]) if self.typed[1] else None
            locked = anc is not None and (v0 is not None or v1 is not None)
            if locked:
                new = dm.apply_locks(plane, anc, new, v0, v1)
                new = new - plane.n * plane.dist(new)    # sürüklenen öğenin yüksekliği kalsın
                self.info = {"kind": "Yazılan", "plane": plane}
            elif not no_snap:
                snap = self._point_snap_excluding(mx, my, ro, rd, self._drag_own())
                if snap is not None and d.get("plane_lock") is not None:
                    # düzlem kilidi: yakalanan nokta düzleme izdüşer, kilit bozulmaz
                    new = np.asarray(snap[0], dtype=np.float64)
                    off = abs(float(plane.dist(new))) > 1e-9
                    new = new - plane.n * plane.dist(new)
                    if off:
                        self.info = {"kind": f"{plane.name} düzlemi · {snap[1]} hizası",
                                     "plane": plane}
                    else:
                        self.snap_kind = snap[1]
                elif snap is not None:
                    new = np.asarray(snap[0], dtype=np.float64)
                    self.snap_kind = snap[1]
                else:
                    guides = getattr(self, "snap_guides", True)
                    if guides or self.shift:
                        tol = GUIDE_PX * self.ui_scale * self._px_size(new)
                        anchor = self._drag_anchor()
                        if guides:
                            ref_pts, ref_dirs, ref_segs = self._inference_refs(plane, mx, my)
                            ref_pts = [r for r in ref_pts
                                       if abs(r[0] - plane.uv(p0)[0]) +
                                       abs(r[1] - plane.uv(p0)[1]) > 1e-9]
                        else:
                            ref_pts, ref_dirs, ref_segs = [], [], []
                        a_uv = plane.uv(anchor) if anchor is not None else None
                        q, info = dm.refine(a_uv, plane.uv(new), ref_dirs, ref_pts, ref_segs,
                                            tol, shift=self.shift)
                        if info is not None:
                            new = plane.xyz(q)
                            info["plane"] = plane
                            self.info = info
                    if self.grid_on:
                        n2, g = self._grid_snap(plane, new, self.info)
                        if g:
                            new = n2
                            if self.info is None:
                                self.info = {"kind": "Izgara", "plane": plane}
                            else:
                                self.info["kind"] += " + Izgara"
        self.cursor = np.asarray(new, dtype=np.float64)
        segs = [dict(sg, p=tuple(np.array(q) for q in sg["p"])) for sg in d["orig"]]
        st = self.sketch[key[1]]
        if key[0] == "pt":
            _move_node(segs, key[2], new, st["cyclic"])
            self._ht_refresh(segs, st["cyclic"], [key[2]])
        elif key[0] == "seg":
            self._seg_reshape(segs, st["cyclic"], key[2], key[3], new, d["orig"])
        else:
            mode = hd.handle_drag_mode(segs, st["cyclic"], key[2], key[3])   # v0.38.0
            _move_handle(segs, key[2], key[3], new, st["cyclic"], d["orig"], mode)
        multi = d.get("multi") or ()
        if not multi:
            st["segs"] = segs
            return
        # v0.37: çoklu seçim — diğer noktalar aynı kaydırmayla taşınır
        delta = np.asarray(new, dtype=np.float64) - d["pos"]
        lines = {si: [dict(sg, p=tuple(np.array(q) for q in sg["p"])) for sg in orig]
                 for si, orig in d["origs"].items()}
        lines[key[1]] = segs
        for k in multi:
            q = d["mpos"][k] + delta
            if self.surf is not None:              # v0.42.0: yüzeyde diğer noktalar da yüzeyde
                q = self._surf_project(d["ctx"], q)
            _move_node(lines[k[1]], k[2], q, self.sketch[k[1]]["cyclic"])
        for si, sg_ in lines.items():
            js = [k[2] for k in [key] + list(multi) if k[1] == si and k[0] == "pt"]
            self._ht_refresh(sg_, self.sketch[si]["cyclic"], js)
            self.sketch[si]["segs"] = sg_

    def _seg_reshape(self, segs, cyclic, j, t, new, orig):
        """v0.42.0: eğri t noktasından tutulup new'e çekildi: iki iç tutamaç ayarlanır
        (uçlar yerinde). Doğru / yay parçası eğriye döner; düğüm türleri tutamaç
        sürüklemedeki gibi (Otomatik → Hizalı, Vektör → Serbest; teğet birleşim hizalı kalır)."""
        sg = segs[j]
        P1, P2 = hd.drag_segment(orig[j]["p"], t, new)
        if sg["kind"] != "curve":
            if sg["kind"] == "arc":                # yay bütünlüğünden ayrılır
                sg["grp"] = 1 + max([int(s_.get("grp") or 0) for st_ in self.sketch
                                     for s_ in st_["segs"]] + [int(getattr(self, "_grp", 0))])
            sg["kind"] = "curve"
            sg["auto"] = []
        for w, q in ((1, P1), (2, P2)):
            mode = hd.handle_drag_mode(segs, cyclic, j, w)
            _move_handle(segs, j, w, q, cyclic, orig, mode)

    @staticmethod
    def _ht_refresh(segs, cyclic, js):
        """v0.38.0: taşınan noktaların ve komşularının Otomatik / Vektör tutamaçları."""
        if not any(sg.get("h0") or sg.get("h3") for sg in segs):
            return
        m = hd.node_count(segs, cyclic)
        near = set()
        for j in js:
            near.update(((j - 1) % m, j, (j + 1) % m) if cyclic else (j - 1, j, j + 1))
        hd.refresh(segs, cyclic, near)

    def _draw_sketch3d(self, region):
        magnet = self._surf_wire_mode() == "MAGNET"
        for st in self.sketch:
            bound = self._surf_stroke_obj(bpy.context, st) if magnet else None
            for sg in st["segs"]:
                pts = [tuple(p) for p in dm.sample(sg, 2 if sg["kind"] == "line" else 20)]
                Y = self._surf_wire_samples(bpy.context, sg, bound) if bound else None
                if Y is None:
                    _poly(pts, (0.55, 0.85, 1.0, 0.95), 2.2, region)
                    continue
                # v0.45.0 mıknatıs tel: tel yüzeyde, kopçaların tanımladığı eğri silik
                _poly(pts, (0.55, 0.85, 1.0, 0.25), 1.2, region)
                _poly([tuple(p) for p in Y], (0.55, 0.85, 1.0, 0.95), 2.2, region)

    def _draw_sketch2d(self, region):
        if not self.sketch:
            return
        s = self.ui_scale
        hov = self.sk_hover[0] if self.sk_hover else None
        drag = self.sk_drag["key"] if self.sk_drag else None
        for key, pos in self._sketch_items():
            p = self._px(pos)
            if p is None:
                continue
            on = key == hov or key == drag
            col = COL_RUBBER if on else (0.9, 0.9, 0.9, 0.85)
            if key[0] == "h":
                sg = self.sketch[key[1]]["segs"][key[2]]
                node = sg["p"][0] if key[3] == 1 else sg["p"][3]
                q = self._px(node)
                if q is not None:
                    _poly([q, p], (0.7, 0.7, 0.75, 0.6), 1.0, region)
                pts = [(p[0] + 3.5 * s * math.cos(a), p[1] + 3.5 * s * math.sin(a))
                       for a in np.linspace(0, 2 * math.pi, 11)[:-1]]
                _poly(pts, col, 1.5, region, closed=True)
            else:
                r = 3.5 * s
                _poly([(p[0] - r, p[1] - r), (p[0] + r, p[1] - r), (p[0] + r, p[1] + r),
                       (p[0] - r, p[1] + r)], col, 1.6, region, closed=True)
        seg = drag if drag is not None and drag[0] == "seg" else \
            (getattr(self, "seg_hover", None) or (None,))[0]
        if seg is not None and seg[1] < len(self.sketch) and \
                seg[2] < len(self.sketch[seg[1]]["segs"]):   # v0.42.0: tutulan / üstündeki eğri
            P = self.sketch[seg[1]]["segs"][seg[2]]["p"]
            pts = [self._px(hd.bez_point(P, t)) for t in np.linspace(0.0, 1.0, 25)]
            if all(q is not None for q in pts):
                _poly(pts, COL_RUBBER, 2.5, region)
            g = self._px(hd.bez_point(P, seg[3]))
            if g is not None:
                c = [(g[0] + 4.5 * s * math.cos(a_), g[1] + 4.5 * s * math.sin(a_))
                     for a_ in np.linspace(0, 2 * math.pi, 13)[:-1]]
                _poly(c, COL_RUBBER, 2.0, region, closed=True)

    def _draw_drag_input(self, region, cur):
        """Sürüklerken dinamik ölçü (çizimdeki gibi): ölçü noktasından uzunluk ve açı,
        imleç yanında ölçü kutusu; yazılan değer kilitler. Eksen kilidinde kaydırma."""
        d = self.sk_drag
        if d is None or not d["moved"] or self.cursor is None:
            return
        sc = self.ui_scale
        size = int(12 * sc)
        if d["axis"] is not None:
            ax = d.get("avec") if d.get("avec") is not None else np.eye(3)[d["axis"]]
            t = float(np.dot(self.cursor - d["pos"], ax))
            names = ((f"{self._axis_tag(d)} kaydırma", core.fmt_len(t)),)
            a, b = self._px(d["pos"]), self._px(self.cursor)
            if a is not None and b is not None:
                _dashed(a, b, AXIS_COLS[d["axis"]], region)
        else:
            anc = self._dim_anchor()
            if anc is None:
                return
            pl = d["plane"]
            L = float(np.linalg.norm(self.cursor - anc))
            ang = dm.seg_angle(pl, anc, self.cursor)
            ap, cp = self._px(anc), self._px(self.cursor)
            if ap is not None and cp is not None:
                if d["key"][0] == "pt":
                    _dashed(ap, cp, COL_GUIDE, region)
                mid = ((ap[0] + cp[0]) * 0.5, (ap[1] + cp[1]) * 0.5)
                _text(mid[0] + 6 * sc, mid[1] + 6 * sc, core.fmt_len(L), COL_TEXT, size)
                _text(ap[0] + 8 * sc, ap[1] - 16 * sc, f"{ang:.1f}°", COL_TEXT, size)
            names = (("Tutamaç" if d["key"][0] == "h" else "Uzunluk", core.fmt_len(L)),
                     ("Açı", f"{ang:.1f}°"))
        rows = []
        for i, (name, live) in enumerate(names):
            txt = self.typed[i]
            val = (txt + ("_" if i == self.field else "")) if txt else live
            rows.append((name, val, i == self.field))
        self._draw_rows(cur, rows)
