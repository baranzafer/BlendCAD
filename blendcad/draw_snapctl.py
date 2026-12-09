"""Yakalama denetimi (v0.37.0): yakalama türlerini ayrı ayrı açıp kapatma, görünümün altındaki
yakalama çubuğu ve kısayollar (çizerken ve sürüklerken de çalışır).

Türler:
  - Nokta (F5): uç, orta, merkez, kesişim, taslak noktası, başlangıç
  - Kenar (F6): kenar üstünde en yakın nokta ("Yakın")
  - Kılavuz (F7): yatay / dikey / paralel / dik / hiza / uzantı / yay devamı
  - Izgara (I): ızgara yakalaması
  - Yüzey (F9, v0.41): imleç bir modelin üstündeyse yüzeyde çiz (AutoGrid; draw_surface.py)
  - Yakalama (F8): hepsini birden aç / kapa (Ctrl basılıyken hepsi geçici kapalı)

BLENDCAD_OT_draw (draw.py) bu mixin'den miras alır; metotlar self üzerinden birbirini çağırır.
"""
import bpy

from .draw_common import COL_SNAP, COL_TEXT, _rect, _text

# (kimlik, etiket, kısayol, açıklama)
SNAP_CHIPS = (
    ("pts", "Nokta", "F5", "Uç / orta / merkez / kesişim / nokta yakalama"),
    ("edges", "Kenar", "F6", "Kenar üstünde en yakın nokta"),
    ("guides", "Kılavuz", "F7", "Yatay / dikey / paralel / dik / hiza / uzantı kılavuzları"),
    ("grid", "Izgara", "I", "Izgara yakalaması"),
    ("surf", "Yüzey", "F9", "Yüzeyde çiz (AutoGrid): model üstünde nokta yüzeye, köşe ve "
                            "kenarlara yapışır"),
    ("wire", "Metot", "S+F9", "Çizim metodu (tık / Shift+F9: menü): Serbest · Yüzeyde noktalar · "
                              "Mıknatıs tel · Tutamaçları uydur — seçim kalıcıdır"),
    ("all", "Yakalama", "F8", "Bütün yakalamalar (Ctrl basılıyken geçici kapalı)"),
)
SNAP_KEYS = {"F5": "pts", "F6": "edges", "F7": "guides", "F8": "all", "F9": "surf"}
_SCENE_PROP = {"pts": "blendcad_snap_points", "edges": "blendcad_snap_edges",
               "guides": "blendcad_snap_guides", "grid": "blendcad_grid_snap",
               "surf": "blendcad_autogrid"}
NAMES = {k: n for k, n, _, _ in SNAP_CHIPS}

COL_CHIP = (0.2, 0.2, 0.22, 0.92)
COL_CHIP_ON = (0.25, 0.45, 0.75, 0.95)
COL_CHIP_HOV = (0.32, 0.32, 0.36, 0.95)
COL_CHIP_DIM = (0.6, 0.6, 0.62, 1.0)


class SnapCtlMixin:
    """Yakalama türlerini aç / kapa, yakalama çubuğu ve kısayolları."""

    def _snapctl_init(self, scene):
        self.snap_pts = bool(getattr(scene, "blendcad_snap_points", True))
        self.snap_edges = bool(getattr(scene, "blendcad_snap_edges", True))
        self.snap_guides = bool(getattr(scene, "blendcad_snap_guides", True))
        self.snap_surf = bool(getattr(scene, "blendcad_autogrid", False))
        self.surf = None
        self.sbar_hover = None

    def _snapctl_sync(self, scene):
        for ident, prop in _SCENE_PROP.items():
            v = getattr(scene, prop, None)
            if v is not None:
                setattr(self, "grid_on" if ident == "grid" else "snap_" + ident, bool(v))

    def _snap_state(self, ident):
        if ident == "wire":                     # v0.45.1: Yüzey açıkken etkin
            return bool(getattr(self, "snap_surf", False))
        if ident == "all":
            return bool(self.snap_on)
        if ident == "grid":
            return bool(self.grid_on)
        return bool(getattr(self, "snap_" + ident, True))

    def _snap_toggle(self, context, ident):
        """Bir yakalama türünü aç / kapa (sahne ayarına da yazılır, tekrar açınca hatırlanır)."""
        on = not self._snap_state(ident)
        if ident == "all":
            self.snap_on = on
        elif ident == "grid":
            self.grid_on = on
        else:
            setattr(self, "snap_" + ident, on)
        prop = _SCENE_PROP.get(ident)
        if prop is not None:
            try:
                setattr(context.scene, prop, on)
            except Exception:
                pass
        msg = f"{NAMES[ident]} yakalaması {'açık' if on else 'kapalı'}"
        if ident == "surf":
            msg = f"Yüzeyde çiz {'açık' if on else 'kapalı'}"
        if ident not in ("all", "surf") and on and not self.snap_on:
            msg += " (Yakalama F8 ile kapalı: hepsi devre dışı)"
        return msg

    def _surf_method_menu(self, context):
        """v0.46.0: Shift+F9 / çubuk düğmesi — çizim metodu menüsü (yüzey ilişkisi)."""
        try:
            bpy.ops.wm.call_menu(name="BLENDCAD_MT_surf_method")
        except Exception as e:
            return f"Çizim metodu menüsü açılamadı: {e}"
        return "Çizim metodu seç: Serbest · Yüzeyde noktalar · Mıknatıs tel · Tutamaçları uydur"

    def _grid_show_toggle(self, context):
        """v0.42.0: Alt+I — imleç ızgarasını (ve yüzey ızgarasını) göster / gizle."""
        sc = context.scene
        on = not bool(getattr(sc, "blendcad_grid_show", True))
        try:
            sc.blendcad_grid_show = on
            sc.blendcad_surf_grid = on
        except Exception:
            pass
        return "Izgara " + ("gösteriliyor" if on else "gizli (yakalama yine çalışır)")

    def _magnet_px(self):
        """Uç / nokta mıknatısının yarıçapı (piksel): imleç noktanın tam üstünde olmasa da
        bu uzaklıktaki uç yakalanır. Normal yakalama yarıçapından küçük olmaz."""
        try:
            r = float(getattr(bpy.context.scene, "blendcad_snap_radius", 24))
        except Exception:
            r = 24.0
        return max(self.radius, r * self.ui_scale)

    # ------------------------------------------------------------ olaylar

    def _snap_key(self, context, event):
        """F5–F8 (ve sürüklerken I): yakalama türlerini aç / kapa. İşlendiyse True."""
        if event.value != "PRESS" or event.ctrl or event.alt:
            return False
        if event.type == "F9" and event.shift:      # v0.45.0: yüzeyde tel yöntemi
            self._status(context, self._surf_method_menu(context))
            self.area.tag_redraw()
            return True
        ident = SNAP_KEYS.get(event.type)
        if ident is None and event.type == "I" and self.sk_drag is not None and \
                not self.typed[self.field]:
            ident = "grid"                      # sürüklerken de I ızgarayı açıp kapar
        if ident is None:
            return False
        msg = self._snap_toggle(context, ident)
        if self.sk_drag is not None and self.sk_drag["moved"]:
            self._drag_apply(*self.mouse)
        self._status(context, msg)
        if self.sk_drag is None:
            self._refresh(context)
        else:
            self.area.tag_redraw()
        return True

    def _sbar_items(self):
        """Yakalama çubuğunun düğmeleri: [(x0, y0, x1, y1, kimlik)] (görünümün alt ortası)."""
        s = self.ui_scale
        w, h, gap = 92 * s, 22 * s, 3 * s
        n = len(SNAP_CHIPS)
        total = n * w + (n - 1) * gap
        x = max(self.region.width * 0.5 - total * 0.5, 4 * s)
        try:                                    # sol alttaki bildirim merkeziyle çakışmasın
            from . import notify
            box = getattr(notify.CENTER, "box", None)
            if box is not None and box[1] < 40 * s:
                x = max(x, box[2] + 8 * s)
        except Exception:
            pass
        y0 = 10 * s
        out = []
        for i, (ident, _n, _k, _t) in enumerate(SNAP_CHIPS):
            x0 = x + i * (w + gap)
            out.append((x0, y0, x0 + w, y0 + h, ident))
        return out

    def _sbar_hit(self, mx, my):
        for x0, y0, x1, y1, ident in self._sbar_items():
            if x0 <= mx <= x1 and y0 <= my <= y1:
                return ident
        return None

    def _sbar_event(self, context, event, mx, my, press):
        """Yakalama çubuğu olayları; olay çubuğa aitse True."""
        if self.phase != "DRAW":
            return False
        hit = self._sbar_hit(mx, my)
        if event.type in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"}:
            if hit != self.sbar_hover:
                self.sbar_hover = hit
                self.area.tag_redraw()
            return False
        if hit is None or event.type != "LEFTMOUSE":
            return False
        if press:
            if hit == "wire":
                self._status(context, self._surf_method_menu(context))
            else:
                self._status(context, self._snap_toggle(context, hit))
            self._refresh(context)
        return True

    # ------------------------------------------------------------ çizim

    def _draw_snapbar(self, region):
        if self.phase != "DRAW":
            return
        s = self.ui_scale
        master = bool(self.snap_on) and not self.ctrl
        for x0, y0, x1, y1, ident in self._sbar_items():
            on = self._snap_state(ident)
            col = COL_CHIP_ON if on else COL_CHIP
            if self.sbar_hover == ident:
                col = COL_CHIP_HOV if not on else (0.33, 0.55, 0.85, 0.95)
            _rect(x0, y0, x1, y1, col)
            name = NAMES[ident]
            if ident == "wire":                 # v0.46.0: seçili çizim metodu
                from .draw_surface import SHORT, method_current
                name = SHORT.get(method_current(bpy.context), "Metot")
            key = next(k for i, _n, k, _t in SNAP_CHIPS if i == ident)
            txt_col = COL_TEXT if (on and (master or ident in ("all", "surf", "wire")))                 else COL_CHIP_DIM
            _text(x0 + 6 * s, y0 + 6 * s, name, txt_col, int(11 * s))
            _text(x1 - (8 + 7 * len(key)) * s, y0 + 6 * s, key, COL_CHIP_DIM, int(10 * s))
        items = self._sbar_items()
        if self.ctrl and items:
            x0, y1 = items[0][0], items[0][3]
            _text(x0, y1 + 6 * s, "Ctrl: yakalama geçici kapalı", COL_SNAP, int(11 * s))
        elif self.sbar_hover is not None and items:
            tip = next(t for i, _n, _k, t in SNAP_CHIPS if i == self.sbar_hover)
            _text(items[0][0], items[0][3] + 6 * s, tip, COL_TEXT, int(10 * s))
