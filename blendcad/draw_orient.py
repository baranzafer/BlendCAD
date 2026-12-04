"""Pivot yönelimi (v0.38.0), Blender'ın Transform Orientations'ı gibi: taslak noktası /
noktaları sürüklenirken pivot okları ve X / Y / Z kilitleri hangi eksen takımında çalışır.

  Global          dünya eksenleri
  Yerel           düzenlenen / etkin objenin eksenleri
  Normal          noktada eğrinin teğeti (X), çizim düzlemi normali (Z)
  Görünüm         ekranın sağı (X), yukarısı (Y), bakan göz (Z)
  3B imleç        Blender 3B imlecinin dönüşü
  Çizim düzlemi   çizim düzleminin u / v / normal eksenleri

Kısayol: virgül (,) sıradaki yönelim, Shift+virgül önceki. Pivotun altındaki yönelim
yazısına tıklamak da değiştirir. Sürüklerken X / Y / Z Blender gibidir: 1. basış Global,
2. basış seçili yönelim, 3. basış kilidi kaldırır (yönelim Global ise 2. basış kaldırır).

BLENDCAD_OT_draw (draw.py) bu mixin'den miras alır; metotlar self üzerinden birbirini çağırır.
"""
import bpy
import numpy as np

from . import drawmath as dm

ORIENTS = (("GLOBAL", "Global"), ("LOCAL", "Yerel"), ("NORMAL", "Normal"),
           ("VIEW", "Görünüm"), ("CURSOR", "3B imleç"), ("PLANE", "Çizim düzlemi"))
ORIENT_IDS = tuple(k for k, _ in ORIENTS)
ORIENT_NAMES = dict(ORIENTS)
_I3 = np.eye(3)


def _ortho(rows):
    """Satırları (X, Y, Z) dik birim takıma getirir (Gram-Schmidt; Z önceliklidir)."""
    R = np.asarray(rows, dtype=np.float64)
    z = R[2]
    nz = float(np.linalg.norm(z))
    if nz < 1e-12:
        return _I3.copy()
    z = z / nz
    x = R[0] - np.dot(R[0], z) * z
    nx = float(np.linalg.norm(x))
    if nx < 1e-9:
        x = R[1] - np.dot(R[1], z) * z
        x = np.cross(x / max(float(np.linalg.norm(x)), 1e-15), z)
        nx = float(np.linalg.norm(x))
        if nx < 1e-9:
            return _I3.copy()
    x = x / nx
    y = np.cross(z, x)
    return np.array([x, y, z])


def _mat_rows(m):
    """mathutils 3x3 / 4x4 matrisin sütunları (eksenler) satır olarak."""
    try:
        M = np.array([[float(m[i][j]) for j in range(3)] for i in range(3)], dtype=np.float64)
    except Exception:
        return None
    return M.T


class OrientMixin:
    """Pivot yönelimleri: eksen takımı, kısayol, pivot yazısı."""

    def _orient(self):
        try:
            v = getattr(bpy.context.scene, "blendcad_orient", "GLOBAL")
        except Exception:
            v = getattr(self, "orient_mode", "GLOBAL")
        return v if v in ORIENT_IDS else "GLOBAL"

    def _orient_set(self, context, kind):
        self.orient_mode = kind
        try:
            context.scene.blendcad_orient = kind
        except Exception:
            pass
        return f"Pivot yönelimi: {ORIENT_NAMES[kind]}"

    def _orient_cycle(self, context, step=1):
        i = ORIENT_IDS.index(self._orient())
        msg = self._orient_set(context, ORIENT_IDS[(i + step) % len(ORIENT_IDS)])
        d = getattr(self, "sk_drag", None)
        if d is not None and d.get("axis") is not None and d.get("aor") not in (None, "GLOBAL"):
            d["aor"] = self._orient()             # sürüklerken kilit yeni yönelime geçer
            d["avec"] = self._orient_basis(d["aor"], d["key"])[d["axis"]]
        return msg

    def _orient_obj(self):
        ob = None
        name = getattr(self, "edit_obj", None)
        if name:
            ob = bpy.data.objects.get(name)
        if ob is None:
            ob = getattr(bpy.context, "active_object", None)
        return ob

    def _orient_basis(self, kind=None, key=None):
        """Eksen takımı: satırlar X, Y, Z (dik birim)."""
        kind = kind or self._orient()
        try:
            if kind == "LOCAL":
                ob = self._orient_obj()
                R = _mat_rows(ob.matrix_world) if ob is not None else None
                return _ortho(R) if R is not None else _I3.copy()
            if kind == "VIEW":
                R = _mat_rows(self.rv3d.view_matrix.inverted())
                return _ortho(R) if R is not None else _I3.copy()
            if kind == "CURSOR":
                R = _mat_rows(bpy.context.scene.cursor.matrix)
                return _ortho(R) if R is not None else _I3.copy()
            if kind in ("PLANE", "NORMAL"):
                pl = self._orient_plane(key)
                if pl is None:
                    return _I3.copy()
                if kind == "NORMAL":
                    t = self._orient_tangent(key)
                    if t is not None:
                        R = _ortho([t, np.cross(pl.n, t), pl.n])
                        if abs(float(np.dot(R[0], t))) > 0.5:
                            return R
                return _ortho([pl.u, pl.v, pl.n])
        except Exception:
            pass
        return _I3.copy()

    def _orient_plane(self, key=None):
        d = getattr(self, "sk_drag", None)
        if d is not None:
            return d.get("plane0") or d.get("plane")
        pl = self._cur_plane() or getattr(self, "tmp_plane", None)
        if pl is None and key is not None:
            try:
                pts = [np.asarray(q) for sg in self.sketch[key[1]]["segs"] for q in sg["p"]]
                from . import sketchmath as sm
                fit = sm.fit_plane(pts)
                if fit is not None:
                    pl = dm.Plane.from_normal(fit[0], fit[1], "FACE")
            except Exception:
                pl = None
        return pl

    def _orient_tangent(self, key):
        """Noktada eğrinin teğeti (tutamaçta tutamaç doğrultusu)."""
        if key is None:
            return None
        try:
            segs = self.sketch[key[1]]["segs"]
            cyc = self.sketch[key[1]]["cyclic"]
        except Exception:
            return None
        d = getattr(self, "sk_drag", None)
        if d is not None and d["key"][1] == key[1]:
            segs = d["orig"]                    # sürüklerken: başlangıçtaki biçim (Blender gibi)
        if key[0] == "h":
            sg = segs[key[2]]
            P = [np.asarray(q, dtype=np.float64) for q in sg["p"]]
            v = P[1] - P[0] if key[3] == 1 else P[3] - P[2]
        else:                                # düğüm: gelen ve giden doğrultunun ortalaması
            j, n = key[2], len(segs)

            def u_(w):
                L = float(np.linalg.norm(w))
                return w / L if L > 1e-12 else None
            out_ = in_ = None
            if j < n:
                P = [np.asarray(q, dtype=np.float64) for q in segs[j]["p"]]
                out_ = u_(P[1] - P[0])
                if out_ is None:
                    out_ = u_(P[3] - P[0])
            if j > 0 or cyc:
                P = [np.asarray(q, dtype=np.float64) for q in segs[(j - 1) % n]["p"]]
                in_ = u_(P[3] - P[2])
                if in_ is None:
                    in_ = u_(P[3] - P[0])
            if out_ is not None and in_ is not None:
                v = out_ + in_
                if float(np.linalg.norm(v)) < 1e-9:
                    v = out_
            else:
                v = out_ if out_ is not None else in_
        if v is None:
            return None
        nv = float(np.linalg.norm(v))
        return v / nv if nv > 1e-12 else None

    # ------------------------------------------------------------ eksen kilidi (klavye)

    def _orient_axis_key(self, d, ax):
        """Sürüklerken X / Y / Z (Blender gibi): Global → seçili yönelim → kapalı (yönelim
        Global ise Global → kapalı)."""
        cur = self._orient()
        second = cur if cur != "GLOBAL" else None
        if d.get("axis") != ax or d.get("aor") is None:
            d["aor"] = "GLOBAL"
        elif d["aor"] == "GLOBAL" and second:
            d["aor"] = second
        else:
            d["axis"], d["aor"], d["avec"] = None, None, None
            return
        d["axis"] = ax
        d["avec"] = self._orient_basis(d["aor"], d["key"])[ax]

    def _orient_plane_key(self, d, ax):
        """Sürüklerken Shift+X / Y / Z: aynı sıra, eksene dik düzlem. Düzlem ya da None."""
        cur = self._orient()
        second = cur if cur != "GLOBAL" else None
        if d.get("plane_lock") != ax or d.get("plor") is None:
            d["plor"] = "GLOBAL"
        elif d["plor"] == "GLOBAL" and second:
            d["plor"] = second
        else:
            d["plane_lock"], d["plor"] = None, None
            return None
        d["plane_lock"] = ax
        if d["plor"] == "GLOBAL":
            return dm.Plane.axis(("YZ", "XZ", "XY")[ax], d["pos"])
        R = self._orient_basis(d["plor"], d["key"])
        return dm.Plane(d["pos"], R[(ax + 1) % 3], R[(ax + 2) % 3],
                        f"{ORIENT_NAMES[d['plor']]} {('YZ', 'XZ', 'XY')[ax]}")

    def _axis_tag(self, d):
        """Durum / bilgi yazısı için kilit adı: "X" ya da "X (Yerel)"."""
        k = d.get("axis")
        if k is None:
            return ""
        aor = d.get("aor") or "GLOBAL"
        return "XYZ"[k] + ("" if aor == "GLOBAL" else f" ({ORIENT_NAMES[aor]})")

    # ------------------------------------------------------------ pivot yazısı

    def _orient_label_rect(self):
        """Pivotun altındaki yönelim yazısının kutusu (x0, y0, x1, y1) ya da None."""
        if getattr(self, "sk_sel", None) is None:
            return None
        pos = self._item_pos(self.sk_sel)
        c = self._px(pos) if pos is not None else None
        if c is None:
            return None
        s = self.ui_scale
        w = (7 * len(ORIENT_NAMES[self._orient()]) + 14) * s
        return (c[0] - w / 2, c[1] - 34 * s, c[0] + w / 2, c[1] - 18 * s)

    def _orient_label_hit(self, mx, my):
        r = self._orient_label_rect()
        return r is not None and r[0] <= mx <= r[2] and r[1] <= my <= r[3]
