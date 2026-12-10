"""BlendCAD önyüz: görünüm içi araç paneli motoru.

Bu dosyanın yerleşim / çizim / tıklama motoru 3Dartmodeling'in Surface Mesh 1.0.9
eklentisinden (GPL-3.0-or-later) uyarlanmıştır:
https://github.com/3Dartmodeling/surface-mesh-blender
Değişiklikler (Aralık 2026, BlendCAD): adlar bcui öneki aldı; panel içeriği BlendCAD
şerit verisinden (ribbon_data) kuruluyor; sekmeler, alt tür açılır listesi, katlanan
bölüm başlıkları, etkin araç kartı, sarılan metin satırı eklendi; Surface Mesh'e özgü
durumlar kaldırıldı. Arka uç yok: düğmeler yalnızca arayüz durumunu değiştirir.
"""

import math
import os
import time

import blf
import bpy  # type: ignore
import gpu
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix

from . import veri


# ===========================================================================
# VIEWPORT PANEL — SHARED PARTS
# ===========================================================================
#
# Rounded rectangles, icon textures, toggle state and the hover
# register. Used by the panel below and by nothing else.

def _tb_round_rect(x0, y0, x1, y1, rad, segs=4):
    """
    A rounded rectangle as (triangles, outline).

    Triangles fan out from the centre, which is valid for any convex
    shape and keeps the vertex count down; the outline is the same ring
    of points, for drawing the edge as LINES.
    """
    rad = max(0.0, min(rad, (x1 - x0) * 0.5, (y1 - y0) * 0.5))
    segs = max(1, int(segs))
    ring = []
    quarter = math.pi * 0.5
    for cx, cy, a0 in (
        (x1 - rad, y1 - rad, 0.0),
        (x0 + rad, y1 - rad, quarter),
        (x0 + rad, y0 + rad, quarter * 2.0),
        (x1 - rad, y0 + rad, quarter * 3.0),
    ):
        for k in range(segs + 1):
            a = a0 + quarter * (k / segs)
            ring.append((cx + math.cos(a) * rad, cy + math.sin(a) * rad))
    mid = ((x0 + x1) * 0.5, (y0 + y1) * 0.5)
    tris = []
    n = len(ring)
    for k in range(n):
        tris.extend((mid, ring[k], ring[(k + 1) % n]))
    return tris, ring


_toolbar_handle = None

# Anything that went wrong while building the buttons. Reported in the
# panel rather than swallowed: a button with no icon is indistinguishable
# from a missing PNG, and guessing between those two wasted an evening.
_TB_SETUP_ERRORS = []

# Why the viewport panel is not on screen, if it is not.
_UI_SKIP = [""]
# Something the sidebar should say about the panel that is not a
# problem — the row along the bottom falling back to upright where the
# viewport is too narrow for it.
_UI_NOTE = [""]
# While the panel is dragged: what letting go would do, drawn at the
# viewport edge so it is never a surprise — ("tuck", edge), ("row",
# None) or ("upright", None) — or None.
_UI_DRAG_HINT = [None]

# Which button the cursor is on, per region. Blender does the hit
# testing on the gizmos; the group records the answer here when it
# prepares a frame, and the card drawer reads it a moment later to
# colour the right plate. Keyed by region so two open viewports do not
# light each other's buttons.
_TB_HOVER = {}


_TB_TEXTURES = {}


def _tb_texture(name):
    """
    Our icon PNG as a GPU texture, built once and kept.

    The gizmo is supposed to draw the icon for us and in Blender 5.2 it
    does not — no error, no icon, whatever `draw_options` says. Rather
    than keep guessing at that, the icons are drawn here, in the same
    pass that already draws the card and the plates and demonstrably
    works. Two things come free with it: the icon is no longer capped
    at the 0.6 alpha Blender hard-codes for an un-hovered gizmo, and
    the file is read with `bpy.data.images`, which gives real pixels
    rather than a preview that may or may not have been generated yet.

    Returns None if it cannot be built, and says so once in
    _TB_SETUP_ERRORS rather than failing every frame in silence.
    """
    if name in _TB_TEXTURES:
        return _TB_TEXTURES[name]
    _TB_TEXTURES[name] = None
    path = os.path.join(os.path.dirname(__file__), "icons", name + ".png")
    if not os.path.isfile(path):
        _TB_SETUP_ERRORS.append(f"{name}.png not found")
        return None
    img = None
    try:
        img = bpy.data.images.load(path, check_existing=False)
        # Non-Color, or Blender hands back linearised values and every
        # icon comes out washed out against plates drawn in plain sRGB.
        try:
            img.colorspace_settings.name = "Non-Color"
        except Exception:
            pass
        w, h = img.size
        if w <= 0 or h <= 0:
            raise ValueError(f"image is {w}x{h}")
        pixels = list(img.pixels)
        buf = gpu.types.Buffer("FLOAT", len(pixels), pixels)
        _TB_TEXTURES[name] = gpu.types.GPUTexture((w, h), format="RGBA16F", data=buf)
    except Exception as exc:
        _TB_SETUP_ERRORS.append(f"{name}: {exc}")
    finally:
        # The image was only ever a way to read the file; leaving it in
        # bpy.data would save it into the user's .blend.
        if img is not None:
            try:
                bpy.data.images.remove(img)
            except Exception:
                pass
    return _TB_TEXTURES[name]


def _toolbar_start():
    global _toolbar_handle
    if _toolbar_handle is None:
        _toolbar_handle = bpy.types.SpaceView3D.draw_handler_add(
            _draw_viewport_panel, (), "WINDOW", "POST_PIXEL"
        )


def _toolbar_stop():
    global _toolbar_handle
    if _toolbar_handle is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_toolbar_handle, "WINDOW")
        _toolbar_handle = None
    # The textures are rebuilt on demand; dropping them here means a
    # reload picks up edited PNGs instead of the ones from last time.
    _TB_TEXTURES.clear()
    _TB_SETUP_ERRORS.clear()


def _tb_state(key, p):
    """Bir düğmenin yanık olup olmadığı: etkin araç, açık alt tür listesi."""
    if not key:
        return None
    try:
        if key.startswith("tool:"):
            ident = key[5:]
            act = p.active_tool
            if not act:
                return False
            if act == ident:
                return True
            # alt türlerinden biri etkinse ana düğme yanar
            return act in veri.variant_ids(ident)
        if key.startswith("flyout:"):
            return p.flyout == key[7:]
    except Exception:
        return None
    return None


def _tb_can_run(op_id):
    """Önyüzde her düğme çalışır (arka uç yok)."""
    return True


# ===========================================================================
# VIEWPORT PANEL
# ===========================================================================
#
# The panel from Pavel's design, drawn in the viewport in its own
# colours.
#
# Why none of this is a Blender panel: UILayout has no colour property
# of any kind, so a sidebar panel can never be anything but the user's
# theme. The viewport is the one surface where every pixel is ours. So
# the panel is drawn here with the GPU module, and the only thing left
# to Blender is hit testing — each clickable thing gets an invisible
# GIZMO_GT_button_2d sitting on it, which is what turns a drawing into
# a set of buttons without a modal operator camping on the mouse.
#
# Everything below is a description of the design, not drawing code:
# the layout engine turns it into rectangles, the renderer draws those,
# and the gizmo group puts a hit circle on each one. Changing the
# panel means changing _UI_PANEL, nothing else.

# ---------------------------------------------------------------------
# LOOK — every colour and size, in one place.
#
# Sampled from the design PNG rather than eyeballed. Values are 0..1,
# not 0..255. Nothing here comes from Blender's theme.
# ---------------------------------------------------------------------
_UI_BG = (0.1, 0.1, 0.1, 1.0)             # the panel itself (opaque, 1.0.9)
_UI_FRAME = (0.215, 0.215, 0.215, 1.00)   # gold section frames
# ONE face for every button, text button, axis and checkbox. The
# states do not get faces of their own:
#   * on   -> the frame is drawn in the accent colour, thicker
#   * busy -> the icon is dimmed, the face is untouched
#   * hover-> the face lifts slightly, and only while hovered
# Four hand-written state colours is what made the buttons look like
# they came from different sets once the palette changed.
_UI_BTN = (0.20, 0.20, 0.20, 1.00)        # button face
# Leave at None to derive from the face; a colour here overrides it.
_UI_BTN_HOVER = None
_UI_ON_EDGE = (0.80, 0.69, 0.13, 1.00)    # None = the knob colour
_UI_ON_EDGE_W = 1.1                       # frame width of a lit button
_UI_ICON_DIM = 0.32                       # icon alpha when it cannot run
# Button faces (buttons, text buttons, checkboxes, the tab) are not flat
# but as in Pavel's design (1.0.9): the face colour over the top 60 %,
# then lighter evenly to the bottom edge by this much (measured off his
# picture: 47 -> 77 of 255).
_UI_GRAD_LIFT = 0.118
_UI_GRAD_FROM = 0.40                      # share of the height, from below
# Every edge is drawn soft: shapes fade out over this many pixels across
# their outline instead of stopping on a pixel staircase. Done with the
# geometry itself (a fringe whose colour fades to nothing), so it looks
# the same on every graphics back end, whatever its line smoothing does.
_UI_AA = 1.0

# The slider's shape. The knob is the wider of a fixed width and a
# share of the groove, so it stays grabbable on a narrow panel and
# proportionate on a wide one.
_UI_KNOB_W = 24.0                         # knob width, in UI units
_UI_KNOB_W_FRAC = 0.13                    # ...or this share of the groove
_UI_KNOB_INSET = 2.1                      # how far it sits inside the groove
_UI_KNOB_ROUND = 0.2                      # 0.5 = a capsule, 0.0 = square
# The groove is not rounded on its own: its corners follow the knob's,
# grown by the gap between them, so the knob sits in it like a drawer in
# its frame at either end (Pavel, 1.0.9 — the groove was a capsule,
# rounder than the knob). See _ui_track_radius.
_UI_TITLE = (0.80, 0.80, 0.80, 1.00)      # CREATE NEW PANEL
_UI_LABEL = (0.80, 0.80, 0.80, 1.00)      # slider labels, button text
_UI_LABEL_DIM = (0.52, 0.56, 0.60, 1.00)
_UI_TRACK = (0.10, 0.10, 0.10, 1.00)      # slider groove
_UI_KNOB = (0.80, 0.69, 0.01, 1.00)
# Measured off the design PNG, not chosen. The first pass guessed the
# margins and squashed the height, which made the buttons 118 x 66
# where the design has 97 x 70 — the panel visibly spread sideways.
_UI_WIDTH = 270.0                         # design width, in UI units
_UI_PAD = 22.0                            # inside the panel edge
_UI_GAP = 20.0                            # between items in a row
_UI_ROW_GAP = 10.0                        # between rows
_UI_BTN_H = 50.0                          # big icon button
_UI_TEXT_H = 22.0                         # a text button
_UI_SLIDER_H = 22.0
_UI_LABEL_H = 25.0
_UI_TITLE_H = 30.0
_UI_STACK_GAP = 5.0                       # between items stacked inside one row
_UI_SECTION_PAD = 10.0
_UI_SWATCH_H = 34.0                       # a row of colour swatches

# Type sizes, in the same design units as everything else — they are
# multiplied by the panel scale like any other size. Blender's blf
# will not draw below 7 px, so at scale 0.7 anything under 10 here
# lands on that floor and stops getting smaller, which is how the
# slider readouts ended up at the minimum legible size.
_UI_FONT_TITLE = 16.0                     # section headers
_UI_FONT_TEXT = 12.0                      # text buttons
_UI_FONT_LABEL = 13.0                     # the caption above a slider
_UI_FONT_VALUE = 13.0                     # the number inside a slider
_UI_FONT_CHECK = 12.0                     # beside a checkbox
_UI_FONT_SWATCH = 12.0                    # under a colour swatch
_UI_COL_GAP = 8.0                         # between wrapped columns
_UI_MAX_COLS = 5                          # never eat more of the viewport than this
# (5 since 1.0.9 dev59: with every section open the upright panel needs a
# fifth column on a 1000 px tall view — at 4 it hid itself instead)
_UI_CORNER = 8.0
_UI_FRAME_W = 1.6
_UI_LOGO_H = 100.0                        # the header's height
_UI_LOGO_W = 0.86                         # and its width, as a fraction of the panel
# Below this the panel is not worth clicking at, so it is not drawn.
# Below this the smallest thing on the panel — one of the three
# axis buttons — gets a hit area under 6 px, which is not a
# button any more.
_UI_MIN_SCALE = 0.7
# Laid out as a row along the bottom (released there, like the icon
# strip in ICEM Surf): sections side by side, each one's rows flowing
# into columns of this height (UI units) — three big buttons high —
# taller only when the viewport is too narrow for the row at this.
_UI_ROW_CAP = 180.0
# The handle on the edge that sizes the panel (the row's top, the upright
# panel's bottom): this wide and high, in UI units, inside the panel.
_UI_GRIP_W = 90.0
_UI_GRIP_H = 14.0
_UI_ROW_SNAP_PX = 16.0       # let go this close to the bottom: a row
# The mouse taken right to an edge of the viewport (or past it) while
# dragging: let go there and the panel tucks away behind that edge. The
# mouse, not the panel: the panel stops at the edge where nobody can see
# how far past it they have pushed, while the mouse at the very edge is
# a deliberate move — and dragging down to make a row stays well clear
# of it, since the header sits at the panel's top.
_UI_TUCK_EDGE_PX = 6.0
_UI_TAB_LONG = 150.0         # the tab a tucked panel leaves, UI units
_UI_TAB_SHORT = 28.0

# ---------------------------------------------------------------------
# THE PANEL — sections, top to bottom. Each section is
# (title or None, rows...), and each row is one of:
#
#   ("icons",  item, item?)        one or two big icon buttons
#   ("icon+",  item, (text, ...))  an icon button with text buttons beside it
#   ("texts",  text, text)         a row of text buttons
#   ("axes",   prop)               the X / Y / Z row
#   ("slider", prop, "LABEL")      label above, groove below
#   ("check",  prop, "LABEL")      a box and a caption
#
# An icon item is (action, icon, state) where action is an operator id,
# or "prop:name" to flip a checkbox, and state is what the button shows
# the state of (see _tb_state) or None for a plain action.
# A text item is (label, action, state).
# ---------------------------------------------------------------------
_UI_CACHE = {"sig": None, "panel": (), "keys": ()}


def _ui_panel():
    """Bölümler, Surface Mesh biçiminde: ((başlık, satır...), ...). Anahtarlar _ui_key ile."""
    p = bpy.context.scene.bcui_props
    sig = veri.signature(p)
    if sig != _UI_CACHE["sig"]:
        secs = veri.panel(p)
        _UI_CACHE.update(sig=sig,
                         panel=tuple((t,) + tuple(r) for _k, t, r in secs),
                         keys=tuple(k for k, _t, _r in secs))
    return _UI_CACHE["panel"]


def _ui_key(index):
    try:
        return _UI_CACHE["keys"][index]
    except Exception:
        return ""


def _ui_folded(p):
    return set(k for k in (p.folded or "").split("|") if k)


_UI_WRAP = {}


def _ui_wrap(text, size, width):
    """Metni verilen genişliğe sarar (blf ile ölçerek); satır listesi."""
    key = (text, int(size), int(width))
    got = _UI_WRAP.get(key)
    if got is not None:
        return got
    blf.size(0, max(7, int(size)))
    out, cur = [], ""
    for word in text.split():
        trial = (cur + " " + word) if cur else word
        if cur and blf.dimensions(0, trial)[0] > width:
            out.append(cur)
            cur = word
        else:
            cur = trial
    if cur:
        out.append(cur)
    if len(_UI_WRAP) > 2000:
        _UI_WRAP.clear()
    _UI_WRAP[key] = out or [""]
    return _UI_WRAP[key]


_UI_PARA_LINE = 16.0     # açıklama satırı yüksekliği
_UI_TAB_FONT = 11.0      # sekme yazısı
_UI_TAB_GAP = 6.0        # sekmeler arası
_UI_FLY_W = 230.0        # alt tür listesinin genişliği
_UI_FLY_ROW = 32.0       # alt tür satırı


_VIEW_NAV_EVENTS = {
    "MIDDLEMOUSE", "WHEELUPMOUSE", "WHEELDOWNMOUSE", "WHEELINMOUSE",
    "WHEELOUTMOUSE", "TRACKPADPAN", "TRACKPADZOOM", "NDOF_MOTION",
    "NUMPAD_0", "NUMPAD_1", "NUMPAD_2", "NUMPAD_3", "NUMPAD_4",
    "NUMPAD_5", "NUMPAD_6", "NUMPAD_7", "NUMPAD_8", "NUMPAD_9",
    "NUMPAD_PERIOD", "NUMPAD_SLASH", "NUMPAD_PLUS",
    "NUMPAD_MINUS",
}

# Which sections are unfolded in a fresh scene, by name. The property
# itself must hold positions, and a section inserted above shifts
# every one of them — so the intent is written here, where it reads,
# and a test checks the property's default against it.


def _ui_luma(colour):
    return 0.2126 * colour[0] + 0.7152 * colour[1] + 0.0722 * colour[2]


def _ui_mix(a, b, t):
    """Blend two colours, keeping the first one's alpha."""
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3)) + (a[3],)


def _ui_face(hover):
    """
    The face of any clickable thing on the panel.

    Hover lifts it away from the panel background rather than always
    lightening it, so a light palette works the same as a dark one.
    """
    if not hover:
        return _UI_BTN
    if _UI_BTN_HOVER is not None:
        return _UI_BTN_HOVER
    away = (1.0, 1.0, 1.0, 1.0) if _ui_luma(_UI_BG) < 0.5 else (0.0, 0.0, 0.0, 1.0)
    return _ui_mix(_UI_BTN, away, 0.16)


def _ui_edge(lit):
    """
    The frame: the accent when something is on, otherwise the usual.

    A third state, "via", is on but not chosen here — the panel's
    patch method following the scene's. It gets the accent at half
    strength, so the button reads as in force without claiming the
    panel asked for it. Without this the three method buttons said
    only WHERE the decision came from and never what the panel was
    actually built as, so a new panel lit SCENE and looked as though
    no method had been picked at all.
    """
    if not lit:
        return _UI_FRAME, _UI_FRAME_W
    on = _UI_ON_EDGE or _UI_KNOB
    if lit == "via":
        # A third of the way to the accent, not half: at the size a
        # toolbar button actually draws, half still read as "chosen"
        # and the two states were not tellable apart.
        return (
            tuple(0.34 * a + 0.66 * b for a, b in zip(on, _UI_FRAME)),
            _UI_ON_EDGE_W,
        )
    return on, _UI_ON_EDGE_W


def _ui_knob(rect, frac, s):
    """
    Where the knob sits for a given fraction, and how wide it is.

    Shared by the renderer and by the slider operator. It used to be
    written out in both, which meant reshaping the knob in one place
    silently moved where a click landed in the other.
    """
    x0, y0, x1, y1 = rect
    inset = _UI_KNOB_INSET * s
    # Inset sideways as well as top and bottom. The track's ends are
    # round, so a knob flush with x0 pokes its square corners out of
    # them — which is what the Softness slider looked like at zero.
    lo, hi = x0 + inset, x1 - inset
    w = max(_UI_KNOB_W * s, (hi - lo) * _UI_KNOB_W_FRAC)
    w = min(w, (hi - lo) * 0.9)
    travel = (hi - lo) - w
    kx = lo + travel * min(1.0, max(0.0, frac))
    return (kx, y0 + inset, kx + w, y1 - inset), w


def _ui_track_radius(rect, s):
    """The slider groove's (and its frame's) corner radius: the knob's,
    grown by the gap the knob keeps from the groove — the same centres,
    so the corners of both run parallel."""
    inset = _UI_KNOB_INSET * s
    knob_h = max(0.0, (rect[3] - rect[1]) - 2.0 * inset)
    return knob_h * _UI_KNOB_ROUND + inset


def _ui_scale(context):
    p = context.scene.bcui_props
    ui = getattr(context.preferences.system, "ui_scale", 1.0) or 1.0
    # Floored, not just in the shrink-to-fit path: the panel scale and
    # Blender's own interface scale multiply, and below this the
    # smallest target on the panel — one of the three axis buttons —
    # has a hit area under 5 px, which is not a button any more.
    return max(_UI_MIN_SCALE, ui * float(getattr(p, "panel_scale", 1.0)))


def _ui_room(context, s):
    """
    The rectangle the panel may occupy, in region pixels.

    Clear of Blender's own regions where they overlap the viewport, so
    the panel never hides under the T toolbar or the N sidebar. The
    drag operator reads this too: if it worked the free travel out for
    itself, dragging would slowly disagree with where the panel draws.

    Returns (left, bottom, width, height).
    """
    region = context.region
    ins = {"LEFT": 0.0, "RIGHT": 0.0, "TOP": 0.0, "BOTTOM": 0.0}
    if getattr(context.preferences.system, "use_region_overlap", True):
        for reg in context.area.regions:
            if reg.type == "WINDOW" or reg.width <= 1 or reg.height <= 1:
                continue
            side = getattr(reg, "alignment", "NONE")
            if side in ins:
                ins[side] = max(ins[side], float(
                    reg.width if side in ("LEFT", "RIGHT") else reg.height))
    margin = 10.0 * s
    return (
        ins["LEFT"] + margin,
        ins["BOTTOM"] + margin,
        region.width - ins["LEFT"] - ins["RIGHT"] - 2.0 * margin,
        region.height - ins["TOP"] - ins["BOTTOM"] - 2.0 * margin,
    )


def _ui_travel(total_w, total_h, room_x, room_y):
    """
    How far the panel can move before it runs out of room.

    Never zero: the drag operator divides by this to turn mouse pixels
    into a fraction, and a panel that fills the viewport would make
    that a division by zero. One pixel of travel just means dragging
    cannot move it, which is the truth.
    """
    return max(1.0, room_x - total_w), max(1.0, room_y - total_h)


def _ui_pos(p):
    """The panel's position as a clamped (x, y) fraction."""
    try:
        px, py = float(p.toolbar_pos[0]), float(p.toolbar_pos[1])
    except Exception:
        return 0.0, 0.0
    return min(1.0, max(0.0, px)), min(1.0, max(0.0, py))


def _ui_place_row(add, row, cx, y, W, h, s):
    """
    One row of a section, as widgets: a column `W` wide whose left edge
    is at `cx`, the row's top at `y`, `h` tall. Shared by the upright
    panel and the row along the bottom, so a button looks and works the
    same in both.
    """
    pad = _UI_PAD * s
    gap = _UI_GAP * s
    half = (W - 2.0 * pad - gap) * 0.5
    kind = row[0]
    left = cx + pad
    if kind == "icons":
        items = row[1:]
        n = max(1, len(items))
        bw = (W - 2.0 * pad - gap * (n - 1)) / n
        for col, item in enumerate(items):
            if item is None:
                continue
            bx = left + col * (bw + gap)
            if isinstance(item, dict):
                add("button", (bx, y - h, bx + bw, y), action=item["action"],
                    icon=item["icon"], state=item["state"], dim=item.get("dim", False),
                    flyout=item.get("flyout"))
                if item.get("flyout"):
                    # alt türler: sağ alt köşede küçük üçgen; tıklayınca liste açılır
                    t = 16.0 * s
                    add("vtri", (bx + bw - t, y - h, bx + bw, y - h + t),
                        action=f"flyout:{item['flyout']}", state=f"flyout:{item['flyout']}")
            else:
                add("button", (bx, y - h, bx + bw, y),
                    action=item[0], icon=item[1], state=item[2])
    elif kind == "tabs":
        items = row[1:]
        n = max(1, len(items))
        tg = _UI_TAB_GAP * s
        tw = (W - 2.0 * pad - tg * (n - 1)) / n
        for col, (label, action, state) in enumerate(items):
            bx = left + col * (tw + tg)
            add("text", (bx, y - h, bx + tw, y), text=label, action=action,
                state=state, font=_UI_TAB_FONT)
    elif kind == "para":
        add("para", (left, y - h, cx + W - pad, y), text=row[1], style=row[2])
    elif kind == "icon+":
        item = row[1]
        add("button", (left, y - h, left + half, y),
            action=item[0], icon=item[1], state=item[2])
        bx = left + half + gap
        # Stacked beside the button, with a gap of their own:
        # using the column gap here left them 14 px tall, and
        # a hit area 3 px across.
        stack = _UI_STACK_GAP * s
        texts = row[2]
        n = max(1, len(texts))
        th = (h - stack * (n - 1)) / n
        for k, (label, action, state) in enumerate(texts):
            ty = y - k * (th + stack)
            add("text", (bx, ty - th, cx + W - pad, ty),
                text=label, action=action, state=state)
    elif kind == "texts":
        # Any number across, not just two: a three-way choice
        # has to go side by side, because stacking three in one
        # row's height leaves each one too small to hit. With
        # two items this is exactly the old half-width layout.
        items = row[1:]
        n = max(1, len(items))
        tw = (W - 2.0 * pad - gap * (n - 1)) / n
        for col, (label, action, state) in enumerate(items):
            bx = left + col * (tw + gap)
            add("text", (bx, y - h, bx + tw, y),
                text=label, action=action, state=state)
    elif kind == "slider":
        prop, label = row[1], row[2]
        add("label", (left, y - _UI_LABEL_H * s, cx + W - pad, y),
            text=label)
        # The number, at the end of the label's line where the knob
        # cannot cover it (inside the groove it sat right under the
        # knob whenever that was in the middle — Distance at a few mm,
        # its range running from -0.2 to 0.2). Click it to type one.
        vw = (W - 2.0 * pad) * 0.42
        add("value", (cx + W - pad - vw, y - _UI_LABEL_H * s, cx + W - pad, y),
            prop=prop, action=f"type:{prop}", label=label, row_left=left)
        ty = y - _UI_LABEL_H * s
        add("slider", (left, ty - _UI_SLIDER_H * s, cx + W - pad, ty),
            prop=prop, action=f"slider:{prop}")
    elif kind == "label":
        # A caption of its own, for a row that cannot say what
        # it is from its buttons alone.
        add("label", (left, y - h, cx + W - pad, y), text=row[1])
    elif kind == "colours":
        # One swatch per colour, filled with the live value.
        # Clicking opens Blender's own colour picker, which is
        # not something the toolbar can draw itself.
        items = row[1:]
        n = max(1, len(items))
        sw = (W - 2.0 * pad - gap * (n - 1)) / n
        for col, (prop, label) in enumerate(items):
            bx = left + col * (sw + gap)
            add("swatch", (bx, y - h, bx + sw, y),
                prop=prop, text=label, action=f"colour:{prop}")
    elif kind == "check":
        prop, label = row[1], row[2]
        box = _UI_TEXT_H * s * 0.72
        add("check", (left, y - h, left + box, y - h + box),
            prop=prop, action=f"prop:{prop}", state=f"prop:{prop}",
            text=label, tip=row[3] if len(row) > 3 else None)


def _ui_build(context):
    """
    The panel as laid out (_ui_build_layout) — or, tucked away behind an
    edge, only the tab it leaves there (_ui_tab). Returns (widgets,
    frame) either way, or None.
    """
    built = _ui_build_layout(context)
    if built is None:
        return None
    p = context.scene.bcui_props
    edge = getattr(p, "toolbar_tucked", "NONE")
    if edge in ("LEFT", "RIGHT", "BOTTOM", "TOP"):
        return _ui_tab(context, built[1], edge)
    if p.flyout:
        _ui_add_flyout(context, p, built[0])
    return built


def _ui_add_flyout(context, p, widgets):
    """Açık alt tür listesi: düğmenin yanında, panelin üstünde çizilen kutu (layer 1).

    Her satır: türün simgesi + adı (+ kısayol). Tıklanan tür düğmede kalır ve etkin araç
    olur (Inventor'daki açılır düğme gibi)."""
    btn = None
    for w in widgets:
        if w["kind"] == "button" and w.get("flyout") == p.flyout:
            btn = w
            break
    if btn is None:
        return
    b = veri.button_of(p.flyout)
    if b is None or not b["variants"]:
        return
    x0, y0, x1, y1 = btn["rect"]
    s = (y1 - y0) / _UI_BTN_H
    region = context.region
    rh = _UI_FLY_ROW * s
    pad = 8.0 * s
    n = len(b["variants"])
    # Genişlik yazılara göre: simge + ad + kısayol, en az _UI_FLY_W.
    blf.size(0, _UI_FONT_TEXT * s)
    need = 0.0
    for v in b["variants"]:
        tw = blf.dimensions(0, v["title"])[0]
        kw = blf.dimensions(0, v.get("key") or "")[0]
        need = max(need, tw + kw + (24.0 if kw else 0.0) * s)
    fw = max(_UI_FLY_W * s, need + rh * 1.25 + 2 * pad + 22.0 * s)
    fh = n * rh + (n - 1) * 4.0 * s + 2 * pad
    fx = x1 + 10.0 * s
    if fx + fw > region.width - 4:
        fx = x0 - 10.0 * s - fw
    fy1 = y1 + pad
    fy1 = min(region.height - 4.0, fy1)
    if fy1 - fh < 4.0:
        fy1 = 4.0 + fh
    widgets.append({"kind": "flyframe", "rect": (fx, fy1 - fh, fx + fw, fy1), "layer": 1})
    cur = veri.chosen(p, b)["id"]
    y = fy1 - pad
    for v in b["variants"]:
        widgets.append({
            "kind": "flyitem", "rect": (fx + pad, y - rh, fx + fw - pad, y),
            "icon": v["icon"], "text": v["title"], "key": v.get("key") or "", "layer": 1,
            "action": f"variant:{b['id']}:{v['id']}",
            "state": f"tool:{v['id']}", "current": v["id"] == cur,
            "dim": v.get("status") == "planned"})
        y -= rh + 4.0 * s


def _ui_tab(context, frame, edge):
    """
    The tab a tucked panel leaves at the edge it was pushed behind: a
    short strip flush with that edge, across from where the panel was,
    with the name and an arrow pointing out. Clicking it (or pulling it)
    brings the panel back where it was.
    """
    s = _ui_scale(context)
    left, bottom, room_x, room_y = _ui_room(context, s)
    margin = 10.0 * s
    long_, short = _UI_TAB_LONG * s, _UI_TAB_SHORT * s
    if edge in ("LEFT", "RIGHT"):
        cy = (frame[1] + frame[3]) * 0.5
        cy = min(bottom + room_y - long_ * 0.5, max(bottom + long_ * 0.5, cy))
        x0 = left - margin if edge == "LEFT" else left + room_x + margin - short
        rect = (x0, cy - long_ * 0.5, x0 + short, cy + long_ * 0.5)
    else:
        cx = (frame[0] + frame[2]) * 0.5
        cx = min(left + room_x - long_ * 0.5, max(left + long_ * 0.5, cx))
        y0 = bottom - margin if edge == "BOTTOM" else bottom + room_y + margin - short
        rect = (cx - long_ * 0.5, y0, cx + long_ * 0.5, y0 + short)
    tab = {"kind": "tab", "rect": rect, "edge": edge, "action": "drag:panel"}
    return [tab], rect


def _ui_row_groups(rows):
    """A section's rows in the pieces a column may not split: a caption
    (label) stays with the row under it."""
    out, k = [], 0
    while k < len(rows):
        g = [rows[k]]
        if rows[k][0] == "label" and k + 1 < len(rows):
            g.append(rows[k + 1])
            k += 1
        out.append(g)
        k += 1
    return out


def _ui_build_row(p, s, row_height, is_open, left_limit, bottom_limit,
                  room_x, room_y):
    """
    The panel as a row along the bottom: the header on the left, then
    each open section beside the last, its rows flowing top to bottom
    into as many columns as its height allows (a caption never parted
    from its row). The columns are _UI_ROW_CAP high where the row then
    fits the viewport's width, taller where it does not, the whole
    thing smaller as a last resort — as the upright panel does.
    """
    def plan(s, cap):
        """(columns of groups per open section, width) for rows at
        most `cap` high; None if some piece is taller than that."""
        W = _UI_WIDTH * s
        col_gap = _UI_COL_GAP * s
        row_gap = _UI_ROW_GAP * s
        width = W
        sections = []
        for index, (title, *rows) in enumerate(_ui_panel()):
            if not is_open(index, title):
                # katlı: yalnızca başlık, bir sütun genişliğinde
                sections.append((index, title, [[]]))
                width += col_gap + W
                continue
            room = cap + (0.0 if title else _UI_TITLE_H * s)
            cols, used = [[]], 0.0
            for g in _ui_row_groups(rows):
                gh = (sum(row_height(r, s) for r in g)
                      + row_gap * (len(g) - 1))
                if gh > room + 1e-6:
                    return None
                need = gh + (row_gap if cols[-1] else 0.0)
                if cols[-1] and used + need > room + 1e-6:
                    cols.append([])
                    used = gh
                else:
                    used += need
                cols[-1].append(g)
            sections.append((index, title, cols))
            width += col_gap + len(cols) * W
        return sections, width

    def tallest(s):
        """The cap at which every section is a single column."""
        row_gap = _UI_ROW_GAP * s
        hs = [0.0]
        for index, (title, *rows) in enumerate(_ui_panel()):
            if is_open(index, title) and rows:
                h = (sum(row_height(r, s) for r in rows)
                     + row_gap * (len(rows) - 1))
                hs.append(h - (0.0 if title else _UI_TITLE_H * s))
        return max(hs)

    def shortest(s):
        """The lowest cap any column can have: the tallest piece."""
        row_gap = _UI_ROW_GAP * s
        hs = [0.0]
        for index, (title, *rows) in enumerate(_ui_panel()):
            if is_open(index, title):
                for g in _ui_row_groups(rows):
                    gh = sum(row_height(r, s) for r in g) + row_gap * (len(g) - 1)
                    hs.append(gh - (0.0 if title else _UI_TITLE_H * s))
        return max(hs)

    def fit(s):
        """The lowest cap from _UI_ROW_CAP (or the height the row was
        dragged to: toolbar_row_cap) up whose row fits the width: next-fit
        packing never needs more columns for a taller cap, so halving the
        interval finds it. (cap, plan) or None."""
        def fits(cap):
            got = plan(s, cap)
            return got if got is not None and got[1] <= room_x + 1e-6 else None

        want = float(getattr(p, "toolbar_row_cap", 0.0) or 0.0)
        if want > 0.0:
            lo = min(max(want * s, shortest(s)), max(shortest(s), tallest(s)))
        else:
            lo = _UI_ROW_CAP * s
        hi = max(lo, tallest(s))
        got = fits(lo)
        if got is not None:
            return lo, got
        if fits(hi) is None:
            return None
        while hi - lo > 0.5:
            mid = 0.5 * (lo + hi)
            if fits(mid) is not None:
                hi = mid
            else:
                lo = mid
        return hi, fits(hi)

    def strip_height(s, cap):
        return 2.0 * _UI_SECTION_PAD * s + (2.0 * _UI_SECTION_PAD
                                            + _UI_TITLE_H) * s + cap

    found = fit(s)
    while (found is None or strip_height(s, found[0]) > room_y + 1e-6) \
            and s > _UI_MIN_SCALE:
        s = max(_UI_MIN_SCALE, s * 0.95)
        found = fit(s)
    if found is None or strip_height(s, found[0]) > room_y + 1e-6:
        return None
    cap, (sections, total_w) = found

    W = _UI_WIDTH * s
    pad = _UI_PAD * s
    row_gap = _UI_ROW_GAP * s
    col_gap = _UI_COL_GAP * s
    sec_pad = _UI_SECTION_PAD * s
    total_h = strip_height(s, cap)
    travel_x, travel_y = _ui_travel(total_w, total_h, room_x, room_y)
    px, py = _ui_pos(p)
    x0 = left_limit + px * travel_x
    y0 = bottom_limit + py * travel_y
    y1 = y0 + total_h

    widgets = []

    def add(kind, rect, **kw):
        w = {"kind": kind, "rect": rect}
        w.update(kw)
        widgets.append(w)
        return w

    # The header, upright at the left end: grab it to move the row.
    logo_h = _UI_LOGO_H * s
    logo_w = W * _UI_LOGO_W
    lx = x0 + (W - logo_w) * 0.5
    ly = (y0 + y1 - logo_h) * 0.5
    add("logo", (lx, ly, lx + logo_w, ly + logo_h), action="drag:panel")
    # The handle on its top edge: drag it up or down to make the row
    # higher (narrower) or lower (wider)
    gx = (x0 + x0 + total_w) * 0.5
    add("grip", (gx - _UI_GRIP_W * s * 0.5, y1 - _UI_GRIP_H * s,
                 gx + _UI_GRIP_W * s * 0.5, y1), action="resize:panel", edge="TOP")

    cx = x0 + W + col_gap
    top = y1 - sec_pad
    sec_h = total_h - 2.0 * sec_pad
    for index, title, cols in sections:
        sw = len(cols) * W
        add("frame", (cx + pad * 0.4, top - sec_h, cx + sw - pad * 0.4, top))
        y_rows = top - sec_pad
        if title:
            add("title", (cx + pad, y_rows - _UI_TITLE_H * s, cx + sw - pad,
                          y_rows), text=title, action=f"fold:{_ui_key(index)}",
                open=is_open(index, title))
            y_rows -= _UI_TITLE_H * s
        for j, col in enumerate(cols):
            ccx = cx + j * W
            y = y_rows
            first = True
            for g in col:
                for row in g:
                    if not first:
                        y -= row_gap
                    first = False
                    h = row_height(row, s)
                    _ui_place_row(add, row, ccx, y, W, h, s)
                    y -= h
        cx += sw + col_gap

    return widgets, (x0, y0, x0 + total_w, y1)


def _ui_build_layout(context):
    """
    Turn _UI_PANEL into rectangles, in region pixels.

    Returns (widgets, frame) where frame is the panel's own rectangle
    and each widget is a dict with its rect, what it draws and — for
    the clickable ones — what it runs. One pass, no drawing: the
    renderer, the gizmo group and the slider operator all read the
    same list, so what is drawn and what is clickable cannot drift.
    """
    region = getattr(context, "region", None)
    if region is None or region.type != "WINDOW":
        return None
    scene = getattr(context, "scene", None)
    p = getattr(scene, "bcui_props", None) if scene else None
    if p is None or not getattr(p, "toolbar_show", False):
        return None

    s = _ui_scale(context)

    def row_height(row, s):
        kind = row[0]
        if kind in ("icons", "icon+"):
            return _UI_BTN_H * s
        if kind in ("texts", "tabs"):
            return _UI_TEXT_H * s
        if kind == "para":
            width = (_UI_WIDTH - 2.0 * _UI_PAD) * s
            n = len(_ui_wrap(row[1], _UI_FONT_CHECK * s, width))
            return n * _UI_PARA_LINE * s
        if kind == "slider":
            return (_UI_LABEL_H + _UI_SLIDER_H) * s
        if kind == "check":
            return _UI_TEXT_H * s
        if kind == "label":
            return _UI_LABEL_H * s
        if kind == "colours":
            return _UI_SWATCH_H * s
        return 0.0

    folded = _ui_folded(p)

    def is_open(index, title):
        # başlıksız bölüm (sekmeler) katlanmaz
        return not title or _ui_key(index) not in folded

    def section_height(index, title, rows, s):
        if not is_open(index, title):
            # Katlı bölüm: yalnızca başlığı kalır; başlığa tıklayınca açılır.
            return (_UI_SECTION_PAD * 2.0 + _UI_TITLE_H) * s
        h = _UI_SECTION_PAD * 2.0 * s
        if title:
            h += _UI_TITLE_H * s
        for i, row in enumerate(rows):
            h += row_height(row, s) + (_UI_ROW_GAP * s if i else 0.0)
        return h

    left_limit, bottom_limit, room_x, room_y = _ui_room(context, s)

    _UI_NOTE[0] = ""
    if getattr(p, "toolbar_horizontal", False):
        row = _ui_build_row(p, s, row_height, is_open, left_limit,
                            bottom_limit, room_x, room_y)
        if row is not None:
            _UI_SKIP[0] = ""
            return row
        # Too narrow for the row (every section needs a column of its
        # own): upright where it is, rather than not at all.
        _UI_NOTE[0] = "Too narrow for the row: upright until there is room"

    # Fit. Sections are packed into columns, top to bottom and then
    # left to right: a panel too tall for the viewport wraps into a
    # second column instead of disappearing. With seven sections that
    # matters — opening one section too many used to take the whole
    # toolbar away. Shrinking is the fallback, not the first move, so
    # the buttons stay the size they were designed at.
    def plan(s, room_y, room_x, split=False):
        """Where each open section goes: [(index, column, offset from
        the top, None)], and each column's height. With `split` (a
        height the panel was dragged to), a section taller than a column
        holds flows its rows into columns side by side under one wide
        header, as in the row — [(index, column, offset, [columns of
        row groups])] — instead of the panel giving up."""
        w = _UI_WIDTH * s
        col_gap = _UI_COL_GAP * s
        row_gap = _UI_ROW_GAP * s
        fit_x = int((room_x + col_gap) / (w + col_gap) + 1e-6)
        max_cols = max(1, fit_x if split else min(_UI_MAX_COLS, fit_x))
        # Every column starts with the same top inset the placement
        # below leaves, and each section carries a gap after it. Miss
        # the inset out and the measured height is short by exactly
        # that much, which the trailing gap then pays for — leaving
        # the last section flush against the panel's bottom edge while
        # the top had its margin. The two constants happened to be
        # equal, so the gap came out at precisely zero.
        top = _UI_SECTION_PAD * s
        items = []
        filled = [False]
        used = [top + _UI_LOGO_H * s + row_gap]
        for index, (title, *rows) in enumerate(_ui_panel()):
            if not is_open(index, title):
                rows = []
            h = section_height(index, title, rows, s) + row_gap
            if used[-1] + h > room_y + 1e-6 and filled[-1]:
                if len(used) >= max_cols:
                    return None
                filled.append(False)
                used.append(top)
            ci = len(used) - 1
            if used[-1] + h <= room_y + 1e-6 or not split:
                items.append((index, ci, used[-1], None))
                used[-1] += h
                filled[-1] = True
                continue
            # Taller than the column: its rows into columns side by
            # side, a caption never parted from its row
            base = used[-1]
            head = (2.0 * _UI_SECTION_PAD + (_UI_TITLE_H if title else 0.0)) * s
            room = room_y - base - head - row_gap
            sub, run, tall = [[]], 0.0, 0.0
            for g in _ui_row_groups(rows):
                gh = sum(row_height(r, s) for r in g) + row_gap * (len(g) - 1)
                if gh > room + 1e-6:
                    return None
                need = gh + (row_gap if sub[-1] else 0.0)
                if sub[-1] and run + need > room + 1e-6:
                    sub.append([])
                    run = gh
                else:
                    run += need
                sub[-1].append(g)
                tall = max(tall, run)
            if ci + len(sub) > max_cols:
                return None
            items.append((index, ci, base, sub))
            bottom = base + head + tall + row_gap
            used[-1] = bottom
            filled[-1] = True
            for _k in range(len(sub) - 1):
                used.append(bottom)
                filled.append(True)
        # A single section taller than the viewport lands alone in a
        # column and still does not fit; only shrinking helps then.
        if max(used) > room_y + 1e-6:
            return None
        return items, used

    def plan_within(s):
        """plan() within the height the panel was dragged to
        (toolbar_col_height) — or, where it cannot go that low (a section
        taller, or more columns than there is room for), the lowest
        height from there up that it can: more height never needs more
        columns, so halving the interval finds it."""
        want = float(getattr(p, "toolbar_col_height", 0.0) or 0.0) * s
        if want <= 0.0 or want >= room_y:
            return plan(s, room_y, room_x)
        got = plan(s, want, room_x, True)
        if got is not None:
            return got
        if plan(s, room_y, room_x, True) is None:
            return plan(s, room_y, room_x)
        lo, hi = want, room_y
        while hi - lo > 0.5:
            mid = 0.5 * (lo + hi)
            if plan(s, mid, room_x, True) is not None:
                hi = mid
            else:
                lo = mid
        return plan(s, hi, room_x, True)

    packed = plan_within(s)
    while packed is None and s > _UI_MIN_SCALE:
        s = max(_UI_MIN_SCALE, s * 0.95)
        packed = plan_within(s)
    if packed is None:
        # Smaller than this is not worth clicking at. Rather than
        # shrink past usable or crop the bottom off, the panel hides —
        # and says why in the sidebar, so it never just vanishes.
        _UI_SKIP[0] = (
            "Not enough room — switch a section off, lower Panel scale, "
            "or make the viewport bigger"
        )
        return None
    _UI_SKIP[0] = ""
    items, used = packed
    total = max(used)

    W = _UI_WIDTH * s
    pad = _UI_PAD * s
    gap = _UI_GAP * s
    row_gap = _UI_ROW_GAP * s
    half = (W - 2.0 * pad - gap) * 0.5

    col_gap = _UI_COL_GAP * s
    total_w = len(used) * W + (len(used) - 1) * col_gap

    # The panel floats: toolbar_pos is where it sits as a fraction of
    # the room it is not filling, so (0, 0) is bottom left and (1, 1)
    # top right whatever its size. Storing a fraction rather than
    # pixels keeps it in place when the viewport is resized, and keeps
    # it on screen when a section is switched on and it grows.
    travel_x, travel_y = _ui_travel(total_w, total, room_x, room_y)
    px, py = _ui_pos(p)
    height = total
    x0 = left_limit + px * travel_x
    y1 = bottom_limit + height + py * travel_y
    y0 = y1 - height

    widgets = []

    def add(kind, rect, **kw):
        w = {"kind": kind, "rect": rect}
        w.update(kw)
        widgets.append(w)
        return w

    # --- the logo, once, at the head of the first column ---
    logo_h = _UI_LOGO_H * s
    logo_w = W * _UI_LOGO_W
    lx = x0 + (W - logo_w) * 0.5
    ly = y1 - _UI_SECTION_PAD * s
    # The header doubles as the panel's title bar: grab it to move the
    # whole thing.
    add("logo", (lx, ly - logo_h, lx + logo_w, ly), action="drag:panel")

    for index, ci, offset, sub in items:
        cx = x0 + ci * (W + col_gap)
        y = y1 - offset
        title, *rows = _ui_panel()[index]
        if not is_open(index, title):
            rows = []
        if sub is None:
            cols_rows = [rows]
            sec_h = section_height(index, title, rows, s)
        else:
            cols_rows = [[r for g in col for r in g] for col in sub]
            sec_h = (2.0 * _UI_SECTION_PAD + (_UI_TITLE_H if title else 0.0)) * s \
                + max(sum(row_height(r, s) for r in col)
                      + row_gap * (len(col) - 1) for col in cols_rows)
        sw = len(cols_rows) * W + (len(cols_rows) - 1) * col_gap
        add("frame", (cx + pad * 0.4, y - sec_h, cx + sw - pad * 0.4, y))
        y -= _UI_SECTION_PAD * s
        if title:
            # Clicking the header puts the section away, exactly as
            # its switch in the sidebar does — and the sidebar is
            # where it comes back from.
            add("title", (cx + pad, y - _UI_TITLE_H * s, cx + sw - pad, y),
                text=title, action=f"fold:{_ui_key(index)}",
                open=is_open(index, title))
            y -= _UI_TITLE_H * s
        for j, col in enumerate(cols_rows):
            ccx = cx + j * (W + col_gap)
            yy = y
            for i, row in enumerate(col):
                if i:
                    yy -= row_gap
                h = row_height(row, s)
                _ui_place_row(add, row, ccx, yy, W, h, s)
                yy -= h

    # The handle on the bottom edge: drag it up for more columns side by
    # side, down for fewer
    gx = (x0 + x0 + total_w) * 0.5
    add("grip", (gx - _UI_GRIP_W * s * 0.5, y0, gx + _UI_GRIP_W * s * 0.5,
                 y0 + _UI_GRIP_H * s), action="resize:panel", edge="BOTTOM")

    return widgets, (x0, y0, x0 + total_w, y1)


def _ui_hits(rect, s):
    """
    Hit circles covering one widget.

    Blender hit-tests a button gizmo as a circle and nothing changes
    that, so a wide widget is covered by several circles side by side.
    They are kept inside their own rectangle horizontally, so two
    neighbouring widgets can never steal each other's clicks.
    """
    x0, y0, x1, y1 = rect
    w, h = x1 - x0, y1 - y0
    if w <= 0 or h <= 0:
        return []
    # The radius is half the SHORT side and the count is whatever
    # covers the long one. That keeps every circle inside its own
    # rectangle — if a circle were allowed to be taller than its
    # widget it would reach into the row above, and a click meant for
    # one tool would run another.
    r = min(w, h) * 0.5
    if h > w:
        # Tall (the tab of a panel tucked behind a side edge): the same,
        # stacked up instead of across.
        n = max(1, int(math.ceil(h / (2.0 * r))))
        cx = (x0 + x1) * 0.5
        if n == 1:
            return [(cx, (y0 + y1) * 0.5, r)]
        first, last = y0 + r, y1 - r
        return [(cx, first + (last - first) * i / (n - 1), r) for i in range(n)]
    n = max(1, int(math.ceil(w / (2.0 * r))))
    cy = (y0 + y1) * 0.5
    if n == 1:
        return [((x0 + x1) * 0.5, cy, r)]
    # Spread between the two positions where a circle still fits,
    # rather than at even fractions of the width: at even fractions
    # the end circles hang over the edge by whatever they overlap
    # their neighbour by.
    first, last = x0 + r, x1 - r
    return [
        (first + (last - first) * i / (n - 1), cy, r) for i in range(n)
    ]


def _ui_state(spec, p):
    """Whether a widget is lit: a bool prop, an enum match, or a scene fact."""
    if not spec:
        return None
    try:
        if spec.startswith("prop:"):
            return bool(getattr(p, spec[5:], False))
        if spec.startswith("enum:"):
            _, prop, value = spec.split(":", 2)
            return getattr(p, prop, None) == value
    except Exception:
        return None
    return _tb_state(spec, p)


def _ui_range(p, prop):
    """A property's slider range and whether it is a whole number."""
    try:
        rna = p.bl_rna.properties[prop]
        lo = rna.soft_min if rna.soft_min > -1e30 else rna.hard_min
        hi = rna.soft_max if rna.soft_max < 1e30 else rna.hard_max
        return float(lo), float(hi), rna.type == "INT"
    except Exception:
        return 0.0, 1.0, False


def _ui_fraction(p, prop):
    lo, hi, _is_int = _ui_range(p, prop)
    if hi <= lo:
        return 0.0
    try:
        return min(1.0, max(0.0, (float(getattr(p, prop)) - lo) / (hi - lo)))
    except Exception:
        return 0.0


# The numeric keypad, where a key comes without its character.
_UI_NUMPAD_CHARS = {f"NUMPAD_{i}": str(i) for i in range(10)}
_UI_NUMPAD_CHARS.update(NUMPAD_PERIOD=".", NUMPAD_MINUS="-", NUMPAD_PLUS="+",
                        NUMPAD_SLASH="/", NUMPAD_ASTERIX="*")

# A slider's value being typed in: {"prop", "text", "fresh", "bad"} while
# it is, empty otherwise. Read by the renderer (_ui_edit_jobs) — the
# groove becomes the field — and written by BCUI_OT_ui_slider.
_UI_EDIT = {}


def _ui_edit_jobs(jobs, texts, rect, corner, s):
    """The field a value is typed into, over its slider's groove: the
    text, the caret after it, and — until the first key, which replaces
    it — the whole of it marked."""
    txt = _UI_EDIT.get("text", "")
    bad = _UI_EDIT.get("bad", False)
    jobs.append(("fill", rect, corner, (0.03, 0.03, 0.03, 1.0), False))
    jobs.append(("line", rect, corner,
                 (0.95, 0.3, 0.25, 1.0) if bad else _UI_KNOB, 1.5 * s))
    size = _UI_FONT_VALUE * s
    blf.size(0, max(7, int(size)))
    tw, th = blf.dimensions(0, txt or "0")
    tw = tw if txt else 0.0
    x = rect[0] + 7.0 * s
    mid = (rect[1] + rect[3]) * 0.5
    if _UI_EDIT.get("fresh") and txt:
        jobs.append(("fill", (x - 2.0 * s, mid - th * 0.75, x + tw + 2.0 * s, mid + th * 0.75),
                     2.0 * s, (_UI_KNOB[0], _UI_KNOB[1], _UI_KNOB[2], 0.45), False))
    cx = x + tw + 1.5 * s
    jobs.append(("fill", (cx, mid - th * 0.8, cx + 1.2 * s, mid + th * 0.8),
                 0.0, (1.0, 1.0, 1.0, 0.9), False))
    texts.append(((x, 0, size, (1.0, 1.0, 1.0, 1.0), txt), {"middle_y": mid}))


def _ui_is_length(p, prop):
    """Whether a property is a length (shown and typed with units)."""
    try:
        rna = p.bl_rna.properties[prop]
        return rna.type == "FLOAT" and rna.subtype in ("DISTANCE", "DISTANCE_CAMERA")
    except Exception:
        return False


def _ui_units():
    """(unit system, scale) of the scene, as Blender shows lengths."""
    try:
        us = bpy.context.scene.unit_settings
        return us.system, float(us.scale_length or 1.0)
    except Exception:
        return "NONE", 1.0


def _ui_value_text(p, prop):
    try:
        v = getattr(p, prop)
    except Exception:
        return ""
    if isinstance(v, int):
        return str(v)
    if _ui_is_length(p, prop):
        system, scale = _ui_units()
        if system != "NONE":
            try:
                return bpy.utils.units.to_string(system, "LENGTH", v * scale,
                                                 precision=4)
            except Exception:
                pass
    if abs(v) >= 100:
        return f"{v:.0f}"
    if abs(v) >= 1:
        return f"{v:.2f}"
    return f"{v:.4f}".rstrip("0").rstrip(".")


def _ui_can_run(action):
    if not action or not action.startswith("bcui."):
        return True
    return _tb_can_run(action.partition("|")[0])


# ---------------------------------------------------------------------
# DRAWING
# ---------------------------------------------------------------------


def _ui_segs(rad):
    """Segments per rounded corner: enough that the arc reads as round
    at its size (about one per 1.2 px of radius)."""
    return max(3, min(16, int(math.ceil(rad / 1.2))))


def _ui_ring(rect, rad, off, segs):
    """The outline of `rect` rounded by `rad`, grown by `off` px (shrunk
    for negative) — the same number of points whatever `off`, so rings
    at different offsets pair up point for point."""
    x0, y0, x1, y1 = rect
    r = max(0.0, rad + off)
    return _tb_round_rect(x0 - off, y0 - off, x1 + off, y1 + off, r, segs)[1]


def _ui_lift(colour, by):
    return (min(1.0, colour[0] + by), min(1.0, colour[1] + by),
            min(1.0, colour[2] + by), colour[3])


def _ui_shade(rect, colour, grad):
    """The face's colour at a height y: flat, or (grad) the button
    gradient — the colour down to _UI_GRAD_FROM of the height, then
    evenly lighter to the bottom edge by _UI_GRAD_LIFT."""
    if not grad:
        return lambda y: colour
    y0, y1 = rect[1], rect[3]
    yr = y0 + (y1 - y0) * _UI_GRAD_FROM
    low = _ui_lift(colour, _UI_GRAD_LIFT)
    span = max(1e-6, yr - y0)

    def at(y):
        if y >= yr:
            return colour
        t = min(1.0, (yr - y) / span)
        return tuple(colour[i] + (low[i] - colour[i]) * t for i in range(4))
    return at


def _ui_band(pos, col, ring_a, ring_b, col_a, col_b):
    """Triangles between two rings of the same length (a closed band),
    each point coloured by col_a / col_b (functions of the point)."""
    n = len(ring_a)
    for k in range(n):
        a0, a1 = ring_a[k], ring_a[(k + 1) % n]
        b0, b1 = ring_b[k], ring_b[(k + 1) % n]
        ca0, ca1, cb0, cb1 = col_a(a0), col_a(a1), col_b(b0), col_b(b1)
        pos.extend((a0, a1, b1, a0, b1, b0))
        col.extend((ca0, ca1, cb1, ca0, cb1, cb0))


def _ui_fill_geom(pos, col, rect, colour, corner, grad=False):
    """
    A filled rounded rectangle with a soft edge, as coloured triangles
    appended to pos / col. The inside is cut into horizontal strips at
    every height where its outline bends (and where the gradient starts
    to lighten), so the per-corner colours reproduce the gradient
    exactly; round it a fringe _UI_AA wide fades from the colour to
    nothing.
    """
    x0, y0, x1, y1 = rect
    if x1 - x0 <= 0.0 or y1 - y0 <= 0.0:
        return
    rad = max(0.0, min(corner, (x1 - x0) * 0.5, (y1 - y0) * 0.5))
    segs = _ui_segs(rad)
    h = _UI_AA * 0.5
    shade = _ui_shade(rect, colour, grad)
    ix0, iy0, ix1, iy1 = x0 + h, y0 + h, x1 - h, y1 - h
    ir = max(0.0, rad - h)
    if ix1 > ix0 and iy1 > iy0:
        inner = _ui_ring(rect, rad, -h, segs)

        def xs_at(y):
            if ir > 0.0:
                if y < iy0 + ir:
                    dy = iy0 + ir - y
                elif y > iy1 - ir:
                    dy = y - (iy1 - ir)
                else:
                    return ix0, ix1
                dx = math.sqrt(max(0.0, ir * ir - dy * dy))
                return ix0 + ir - dx, ix1 - ir + dx
            return ix0, ix1

        levels = {iy0, iy1}
        levels.update(q[1] for q in inner)
        if grad:
            yr = y0 + (y1 - y0) * _UI_GRAD_FROM
            if iy0 < yr < iy1:
                levels.add(yr)
        levels = sorted(y for y in levels if iy0 - 1e-6 <= y <= iy1 + 1e-6)
        for ya, yb in zip(levels[:-1], levels[1:]):
            if yb - ya < 1e-6:
                continue
            la, ra = xs_at(ya)
            lb, rb = xs_at(yb)
            ca, cb = shade(ya), shade(yb)
            pos.extend(((la, ya), (ra, ya), (rb, yb), (la, ya), (rb, yb), (lb, yb)))
            col.extend((ca, ca, cb, ca, cb, cb))
    else:
        inner = _ui_ring(rect, rad, -min(h, (x1 - x0) * 0.5, (y1 - y0) * 0.5), segs)
    outer = _ui_ring(rect, rad, h, segs)

    def clear(q):
        c = shade(q[1])
        return (c[0], c[1], c[2], 0.0)
    _ui_band(pos, col, inner, outer, lambda q: shade(q[1]), clear)


def _ui_outline_geom(pos, col, rect, colour, corner, width):
    """
    A rounded rectangle's outline `width` px wide, centred on its edge,
    with soft sides: a band whose two outer _UI_AA-wide rims fade to
    nothing. Thinner than a pixel it is drawn one pixel wide and that
    much fainter, which is how it would read anyway.
    """
    x0, y0, x1, y1 = rect
    if x1 - x0 <= 0.0 or y1 - y0 <= 0.0:
        return
    rad = max(0.0, min(corner, (x1 - x0) * 0.5, (y1 - y0) * 0.5))
    segs = _ui_segs(rad)
    w = max(width, 1.0)
    a = colour[3] * min(1.0, width)
    h = _UI_AA * 0.5
    offs = (-w * 0.5 - h, -w * 0.5 + h, w * 0.5 - h, w * 0.5 + h)
    rings = [_ui_ring(rect, rad, o, segs) for o in offs]
    on = (colour[0], colour[1], colour[2], a)
    off = (colour[0], colour[1], colour[2], 0.0)
    _ui_band(pos, col, rings[0], rings[1], lambda q: off, lambda q: on)
    if offs[2] - offs[1] > 1e-6:
        _ui_band(pos, col, rings[1], rings[2], lambda q: on, lambda q: on)
    _ui_band(pos, col, rings[2], rings[3], lambda q: on, lambda q: off)


def _ui_shapes_draw(pos, col):
    """Draws coloured triangles (per-corner RGBA) at once."""
    if not pos:
        return None
    shader = gpu.shader.from_builtin("SMOOTH_COLOR")
    batch = batch_for_shader(shader, "TRIS", {"pos": pos, "color": col})
    shader.bind()
    batch.draw(shader)
    return batch


def _ui_fill(shader, rect, colour, corner, segs=4, grad=False):
    """A filled rounded rectangle with soft edges, drawn now (`shader`
    and `segs` are kept for the old call sites; the corners get as many
    segments as their size needs)."""
    pos, col = [], []
    _ui_fill_geom(pos, col, rect, colour, corner, grad)
    _ui_shapes_draw(pos, col)


def _ui_outline(shader, rect, colour, corner, width=1.5, segs=4):
    """A rounded rectangle's soft-edged outline, drawn now."""
    pos, col = [], []
    _ui_outline_geom(pos, col, rect, colour, corner, width)
    _ui_shapes_draw(pos, col)


# The panel's shapes, built once and drawn again as long as nothing about
# them changes — per viewport: {region pointer: (jobs, batch)}. Hundreds
# of soft-edged triangles per button is nothing for the GPU, but building
# them in Python on every redraw (each mouse move in the viewport) would
# be.
_UI_SHAPES_CACHE = {}


def _ui_shapes_batch(region_key, jobs):
    """The batch for `jobs` — ("fill", rect, corner, colour, grad),
    ("line", rect, corner, colour, width) or ("tri", points, colour) —
    from the cache when they are the same as last time here."""
    hit = _UI_SHAPES_CACHE.get(region_key)
    if hit is not None and hit[0] == jobs:
        return hit[1]
    pos, col = [], []
    for job in jobs:
        if job[0] == "fill":
            _ui_fill_geom(pos, col, job[1], job[3], job[2], job[4])
        elif job[0] == "line":
            _ui_outline_geom(pos, col, job[1], job[3], job[2], job[4])
        else:
            pos.extend(job[1])
            col.extend((job[2],) * len(job[1]))
    if not pos:
        return None
    shader = gpu.shader.from_builtin("SMOOTH_COLOR")
    batch = batch_for_shader(shader, "TRIS", {"pos": pos, "color": col})
    if len(_UI_SHAPES_CACHE) > 16:
        _UI_SHAPES_CACHE.clear()
    _UI_SHAPES_CACHE[region_key] = (jobs, batch)
    return batch


def _ui_text(x, y, size, colour, text, centre_in=None, middle_y=None,
             right_at=None):
    """
    One run of text. `centre_in` is an (x0, x1) to centre between;
    `right_at` an x to end at; `middle_y` is a y to sit astride,
    measured rather than guessed — an offset tuned by eye for one font
    size goes wrong the moment the size changes.
    """
    font = 0
    blf.size(font, max(7, int(size)))
    tw, th = blf.dimensions(font, text)
    if centre_in is not None:
        x = centre_in[0] + (centre_in[1] - centre_in[0] - tw) * 0.5
    elif right_at is not None:
        x = right_at - tw
    if middle_y is not None:
        y = middle_y - th * 0.5
    blf.color(font, *colour)
    blf.position(font, x, y, 0.0)
    blf.draw(font, text)
    return tw, th


def _gizmos_off(context):
    """
    Whether this viewport has its gizmos switched off.

    The panel's buttons ARE gizmos — invisible button gizmos laid over
    the drawing, so that Blender does the hit testing. With Show Gizmo
    off in the viewport header Blender runs none of them, while the
    drawing, which is ours, carries on. The panel then looks perfectly
    normal and ignores every click, with nothing anywhere to say why.
    A customer on 5.2 reported exactly that.
    """
    space = getattr(context, "space_data", None)
    return bool(
        space is not None
        and getattr(space, "type", "") == "VIEW_3D"
        and not getattr(space, "show_gizmo", True)
    )


_UI_GIZMO_NOTICE = (
    "Show Gizmo is off in this viewport,",
    "so the toolbar cannot be clicked.",
    "Turn it on in the viewport header.",
)


def _ui_gizmo_notice(shader, frame, s, region):
    """The reason, drawn beside the panel — under it, or over it when
    the panel sits at the bottom of the view."""
    size = _UI_FONT_TEXT * s
    blf.size(0, max(7, int(size)))
    widths = [blf.dimensions(0, t)[0] for t in _UI_GIZMO_NOTICE]
    th = blf.dimensions(0, "Ag")[1]
    pad, gap = 8.0 * s, 4.0 * s
    w = max(widths) + 2.0 * pad
    h = len(_UI_GIZMO_NOTICE) * th + (len(_UI_GIZMO_NOTICE) - 1) * gap \
        + 2.0 * pad
    rw = getattr(region, "width", frame[2] + w)
    rh = getattr(region, "height", frame[3] + h)
    x0 = max(4.0 * s, min(frame[0], rw - w - 4.0 * s))
    y0 = frame[1] - h - 8.0 * s
    if y0 < 4.0 * s:
        y0 = frame[3] + 8.0 * s
    if y0 + h > rh:
        y0 = max(4.0 * s, rh - h - 4.0 * s)
    box = (x0, y0, x0 + w, y0 + h)
    _ui_fill(shader, box, (0.22, 0.07, 0.04, 0.94), 6.0 * s)
    _ui_outline(shader, box, (0.97, 0.70, 0.27, 1.0), 6.0 * s, 1.5 * s)
    y = y0 + h - pad - th
    for line in _UI_GIZMO_NOTICE:
        _ui_text(x0 + pad, y, size, (1.0, 0.86, 0.6, 1.0), line)
        y -= th + gap


def _ui_draw_tab(shader, wgt, s, on_hover):
    """The tab of a tucked panel: the panel's card, the name along it
    and an arrow pointing out of the edge, the way it comes back."""
    rect, edge = wgt["rect"], wgt["edge"]
    corner = _UI_CORNER * s
    _ui_fill(shader, rect, _ui_face(on_hover), corner, grad=True)
    _ui_outline(shader, rect, _UI_ON_EDGE or _UI_KNOB, corner, _UI_FRAME_W * s)
    x0, y0, x1, y1 = rect
    cx, cy = (x0 + x1) * 0.5, (y0 + y1) * 0.5
    a, b = 5.0 * s, 4.0 * s
    side = edge in ("LEFT", "RIGHT")
    # the arrow near the start of the tab, pointing into the viewport
    if side:
        ay = y1 - 14.0 * s
        d = 1.0 if edge == "LEFT" else -1.0
        tri = [(cx - d * b, ay + a), (cx - d * b, ay - a), (cx + d * b, ay)]
    else:
        ax = x0 + 14.0 * s
        d = 1.0 if edge == "BOTTOM" else -1.0
        tri = [(ax - a, cy - d * b), (ax + a, cy - d * b), (ax, cy + d * b)]
    batch = batch_for_shader(shader, "TRIS", {"pos": tri})
    shader.bind()
    shader.uniform_float("color", _UI_KNOB)
    batch.draw(shader)
    size = _UI_FONT_TEXT * s
    blf.size(0, max(7, int(size)))
    text = "SURFACE MESH"
    tw, th = blf.dimensions(0, text)
    blf.color(0, *(_UI_TITLE if not on_hover else (1.0, 1.0, 1.0, 1.0)))
    if side:
        # along the tab, reading upwards, under the arrow
        blf.enable(0, blf.ROTATION)
        blf.rotation(0, math.pi * 0.5)
        blf.position(0, cx + th * 0.5, y1 - 26.0 * s - tw, 0)
        blf.draw(0, text)
        blf.disable(0, blf.ROTATION)
    else:
        blf.position(0, x0 + 26.0 * s, cy - th * 0.5, 0)
        blf.draw(0, text)


def _ui_draw_hint(shader, context, s, hint):
    """While the panel is dragged: a band along the edge it would go to
    and what letting go there would do."""
    region = context.region
    w, h = float(region.width), float(region.height)
    kind, edge = hint
    band = 6.0 * s
    if kind == "tuck":
        rect = {"LEFT": (0.0, 0.0, band, h), "RIGHT": (w - band, 0.0, w, h),
                "BOTTOM": (0.0, 0.0, w, band), "TOP": (0.0, h - band, w, h)}[edge]
        text = "Let go: tuck the panel away"
    elif kind == "row":
        rect = (0.0, 0.0, w, band)
        text = "Let go: lay it out as a row"
    else:
        rect = (0.0, 0.0, w, band)
        text = "Let go: upright panel"
    _ui_fill(shader, rect, _UI_KNOB[:3] + (0.55,), 0.0)
    size = _UI_FONT_TITLE * s
    blf.size(0, max(7, int(size)))
    tw, th = blf.dimensions(0, text)
    if edge == "LEFT":
        tx, ty = band + 12.0 * s, h * 0.5
    elif edge == "RIGHT":
        tx, ty = w - band - 12.0 * s - tw, h * 0.5
    elif edge == "TOP":
        tx, ty = (w - tw) * 0.5, h - band - 12.0 * s - th
    else:
        tx, ty = (w - tw) * 0.5, band + 12.0 * s
    _ui_fill(shader, (tx - 8 * s, ty - 6 * s, tx + tw + 8 * s, ty + th + 6 * s),
             (0.08, 0.08, 0.08, 0.88), 5.0 * s)
    blf.color(0, *_UI_KNOB)
    blf.position(0, tx, ty, 0)
    blf.draw(0, text)


def _draw_viewport_panel():
    """The whole panel. Blender draws nothing here but the hit areas."""
    try:
        built = _ui_build(bpy.context)
    except Exception:
        return
    if built is None:
        return
    widgets, frame = built
    context = bpy.context
    p = context.scene.bcui_props
    s = _ui_scale(context)
    try:
        hover = _TB_HOVER.get(context.region.as_pointer())
    except Exception:
        hover = None

    shader = gpu.shader.from_builtin("UNIFORM_COLOR")
    gpu.state.blend_set("ALPHA")

    if _UI_DRAG_HINT[0] is not None:
        try:
            _ui_draw_hint(shader, context, s, _UI_DRAG_HINT[0])
        except Exception:
            pass
    if widgets and widgets[0]["kind"] == "tab":
        _ui_draw_tab(shader, widgets[0], s, hover == 0)
        gpu.state.blend_set("NONE")
        return

    def draw_layer(layer):
        # Every shape first, in one soft-edged batch (cached while nothing
        # changes), then the text over it, then the icons.
        jobs = ([("fill", tuple(frame), _UI_CORNER * s * 1.4, _UI_BG, False),
                 ("line", tuple(frame), _UI_CORNER * s * 1.4, _UI_FRAME, _UI_FRAME_W * s)]
                if layer == 0 else [])
        texts = []
        icon_jobs = []
        for i, wgt in enumerate(widgets):
            if wgt.get("layer", 0) != layer:
                continue
            kind, rect = wgt["kind"], tuple(wgt["rect"])
            lit = _ui_state(wgt.get("state"), p)
            on_hover = (i == hover)

            if kind == "frame":
                jobs.append(("line", rect, _UI_CORNER * s, _UI_FRAME, _UI_FRAME_W * s))
            elif kind == "grip":
                # two short bars in the margin between the panel's edge and
                # its sections, gold under the mouse (and while dragged)
                col = (_UI_KNOB if (on_hover or _UI_RESIZING[0]) else _UI_LABEL_DIM)
                cx_ = (rect[0] + rect[2]) * 0.5
                cy_ = (rect[1] + 5.0 * s if wgt.get("edge") == "BOTTOM"
                       else rect[3] - 5.0 * s)
                half = 14.0 * s
                for k in (-1, 1):
                    yk = cy_ + k * 2.2 * s
                    jobs.append(("fill", (cx_ - half, yk - 0.7 * s, cx_ + half, yk + 0.7 * s),
                                 0.7 * s, tuple(col), False))
            elif kind == "logo":
                icon_jobs.append((rect, "logo", 1.0))
            elif kind == "title":
                col = _UI_TITLE if not on_hover else (1.0, 1.0, 1.0, 1.0)
                texts.append(((rect[0], 0, _UI_FONT_TITLE * s, col, wgt["text"]),
                              {"centre_in": (rect[0], rect[2]),
                               "middle_y": (rect[1] + rect[3]) * 0.5}))
                # A chevron, pointing down when the section is open.
                cxx = rect[2] - 10 * s
                cyy = (rect[1] + rect[3]) * 0.5
                w2, h2 = 5.0 * s, 3.5 * s
                pts = (((cxx - w2, cyy + h2), (cxx + w2, cyy + h2), (cxx, cyy - h2))
                       if wgt.get("open", True) else
                       ((cxx - w2, cyy - h2), (cxx + w2, cyy - h2), (cxx, cyy + h2)))
                jobs.append(("tri", pts, tuple(col)))
            elif kind == "vtri":
                # alt türleri olan düğmenin köşesindeki üçgen
                col = (_UI_KNOB if (on_hover or lit) else _UI_LABEL_DIM)
                m = 4.0 * s
                pts = ((rect[2] - m, rect[1] + m), (rect[0] + m, rect[1] + m),
                       (rect[2] - m, rect[3] - m))
                jobs.append(("tri", pts, tuple(col)))
            elif kind == "para":
                style = wgt.get("style", "desc")
                size = _UI_FONT_CHECK * s
                col = {"desc": _UI_LABEL, "step": _UI_LABEL_DIM,
                       "key": _UI_KNOB}.get(style, _UI_LABEL_DIM)
                lines = _ui_wrap(wgt["text"], size, rect[2] - rect[0])
                lh = _UI_PARA_LINE * s
                for k, line in enumerate(lines):
                    texts.append(((rect[0], 0, size, col, line),
                                  {"middle_y": rect[3] - lh * (k + 0.5)}))
            elif kind == "flyframe":
                sh = 5.0 * s
                jobs.append(("fill", (rect[0] + sh * 0.6, rect[1] - sh, rect[2] + sh * 0.6,
                                      rect[3] - sh * 0.4), _UI_CORNER * s * 1.2,
                             (0.0, 0.0, 0.0, 0.45), False))
                jobs.append(("fill", rect, _UI_CORNER * s * 1.2, _UI_BG, False))
                jobs.append(("line", rect, _UI_CORNER * s * 1.2, _UI_KNOB, 1.2 * s))
            elif kind == "flyitem":
                edge, edge_w = _ui_edge(lit or wgt.get("current"))
                jobs.append(("fill", rect, _UI_CORNER * s * 0.7,
                             tuple(_ui_face(on_hover)), True))
                jobs.append(("line", rect, _UI_CORNER * s * 0.7, tuple(edge), edge_w * s))
                hh = rect[3] - rect[1]
                icon_jobs.append(((rect[0] + 2 * s, rect[1], rect[0] + 2 * s + hh * 1.2, rect[3]),
                                  wgt["icon"], _UI_ICON_DIM if wgt.get("dim") else 1.0))
                texts.append(((rect[0] + hh * 1.25 + 6 * s, 0, _UI_FONT_TEXT * s,
                               (1.0, 1.0, 1.0, 1.0) if on_hover else _UI_LABEL, wgt["text"]),
                              {"middle_y": (rect[1] + rect[3]) * 0.5}))
                if wgt.get("key"):
                    blf.size(0, _UI_FONT_TEXT * s * 0.92)
                    kw = blf.dimensions(0, wgt["key"])[0]
                    texts.append(((rect[2] - kw - 8 * s, 0, _UI_FONT_TEXT * s * 0.92,
                                   _UI_LABEL_DIM, wgt["key"]),
                                  {"middle_y": (rect[1] + rect[3]) * 0.5}))
            elif kind == "label":
                texts.append(((rect[0], 0, _UI_FONT_LABEL * s, _UI_LABEL_DIM, wgt["text"]),
                              {"middle_y": (rect[1] + rect[3]) * 0.5}))
            elif kind == "button":
                can = _ui_can_run(wgt["action"])
                edge, edge_w = _ui_edge(lit)
                jobs.append(("fill", rect, _UI_CORNER * s, tuple(_ui_face(on_hover)), True))
                jobs.append(("line", rect, _UI_CORNER * s, tuple(edge), edge_w * s))
                icon_jobs.append((rect, wgt["icon"],
                                  _UI_ICON_DIM if (wgt.get("dim") or not can) else 1.0))
            elif kind == "text":
                edge, edge_w = _ui_edge(lit)
                jobs.append(("fill", rect, _UI_CORNER * s * 0.7, tuple(_ui_face(on_hover)), True))
                jobs.append(("line", rect, _UI_CORNER * s * 0.7, tuple(edge), edge_w * s))
                texts.append(((0, 0, wgt.get("font", _UI_FONT_TEXT) * s,
                               (1.0, 1.0, 1.0, 1.0) if lit else _UI_LABEL, wgt["text"]),
                              {"centre_in": (rect[0], rect[2]),
                               "middle_y": (rect[1] + rect[3]) * 0.5}))
            elif kind == "slider":
                prop = wgt["prop"]
                track_r = _ui_track_radius(rect, s)
                jobs.append(("fill", rect, track_r, _UI_TRACK, False))
                knob, _kw = _ui_knob(rect, _ui_fraction(p, prop), s)
                jobs.append(("fill", tuple(knob), (knob[3] - knob[1]) * _UI_KNOB_ROUND,
                             _UI_KNOB, False))
                jobs.append(("line", rect, track_r, _UI_FRAME, _UI_FRAME_W * s))
                if _UI_EDIT.get("prop") == prop:
                    # Typing a value: the groove becomes the field.
                    _ui_edit_jobs(jobs, texts, rect, track_r, s)
            elif kind == "value":
                if _UI_EDIT.get("prop") != wgt["prop"]:
                    txt = _ui_value_text(p, wgt["prop"])
                    if txt:
                        # A long name and a long number share the line: the
                        # number gets smaller (down to 70 %) rather than run
                        # over the name.
                        size = _UI_FONT_VALUE * s
                        blf.size(0, max(7, int(_UI_FONT_LABEL * s)))
                        lw, _lh = blf.dimensions(0, wgt.get("label", ""))
                        room = rect[2] - (wgt.get("row_left", rect[0]) + lw + 8.0 * s)
                        blf.size(0, max(7, int(size)))
                        tw, _th = blf.dimensions(0, txt)
                        if tw > room > 0:
                            size = max(size * 0.7, size * room / tw)
                        texts.append(((0, 0, size,
                                       (1.0, 1.0, 1.0, 1.0) if on_hover else _UI_LABEL, txt),
                                      {"right_at": rect[2],
                                       "middle_y": (rect[1] + rect[3]) * 0.5}))
                        if on_hover:
                            # it can be clicked: underlined under the mouse
                            blf.size(0, max(7, int(size)))
                            tw, _th = blf.dimensions(0, txt)
                            yb = rect[1] + 2.0 * s
                            jobs.append(("fill", (rect[2] - tw, yb, rect[2], yb + 1.0 * s),
                                         0.0, (1.0, 1.0, 1.0, 0.7), False))
            elif kind == "check":
                edge, edge_w = _ui_edge(lit)
                jobs.append(("fill", rect, 3 * s, tuple(_ui_face(on_hover)), True))
                jobs.append(("line", rect, 3 * s, tuple(edge), edge_w * s))
                if lit:
                    inner = (rect[0] + 4 * s, rect[1] + 4 * s,
                             rect[2] - 4 * s, rect[3] - 4 * s)
                    jobs.append(("fill", inner, 2 * s, _UI_KNOB, False))
                texts.append(((rect[2] + 8 * s, 0, _UI_FONT_CHECK * s, _UI_LABEL_DIM,
                               wgt["text"]), {"middle_y": (rect[1] + rect[3]) * 0.5}))
            elif kind == "swatch":
                # The colour itself is the face, so the row reads as the
                # stripes it controls. The caption sits under it, dim.
                try:
                    rgb = tuple(getattr(p, wgt["prop"]))[:3]
                except Exception:
                    rgb = (0.5, 0.5, 0.5)
                pad_t = _UI_LABEL_H * s * 0.52
                box = (rect[0], rect[1] + pad_t, rect[2], rect[3])
                jobs.append(("fill", box, 3 * s, (rgb[0], rgb[1], rgb[2], 1.0), False))
                edge, edge_w = _ui_edge(on_hover)
                jobs.append(("line", box, 3 * s, tuple(edge), edge_w * s))
                texts.append(((rect[0], 0, _UI_FONT_SWATCH * s, _UI_LABEL_DIM, wgt["text"]),
                              {"centre_in": (rect[0], rect[2]),
                               "middle_y": rect[1] + pad_t * 0.5}))

        try:
            key = (context.region.as_pointer(), layer)
        except Exception:
            key = (0, layer)
        batch = _ui_shapes_batch(key, tuple(jobs))
        if batch is not None:
            smooth = gpu.shader.from_builtin("SMOOTH_COLOR")
            smooth.bind()
            batch.draw(smooth)
        if _gizmos_off(context):
            try:
                _ui_gizmo_notice(shader, frame, s, context.region)
            except Exception:
                pass
        for args, kw in texts:
            _ui_text(*args, **kw)

        gpu.state.blend_set("NONE")

        # Icons and the logo last, so nothing paints over them.
        if icon_jobs:
            # IMAGE_COLOR multiplies the texture by a colour, which is how
            # an unavailable tool is dimmed without touching its face.
            # Plain IMAGE has no such uniform, so it is the fallback and
            # everything simply draws at full strength there.
            tinted = True
            try:
                tex_shader = gpu.shader.from_builtin("IMAGE_COLOR")
            except Exception:
                tinted = False
                try:
                    tex_shader = gpu.shader.from_builtin("IMAGE")
                except Exception:
                    return
            gpu.state.blend_set("ALPHA")
            for rect, name, strength in icon_jobs:
                tex = _tb_texture(name)
                if tex is None:
                    continue
                w = rect[2] - rect[0]
                h = rect[3] - rect[1]
                if name == "logo":
                    # Fitted inside its box, not stretched to it: the box
                    # and the PNG rarely have the same proportions, and a
                    # squashed logo is the first thing anyone notices.
                    tw = float(getattr(tex, "width", 0) or 0)
                    th = float(getattr(tex, "height", 0) or 0)
                    if tw > 0 and th > 0:
                        k = min(w / tw, h / th)
                        side_w, side_h = tw * k, th * k
                    else:
                        side_w, side_h = w, h
                else:
                    side_w = side_h = min(w, h) * 0.74
                cx = (rect[0] + rect[2]) * 0.5
                cy = (rect[1] + rect[3]) * 0.5
                x0, y0 = cx - side_w * 0.5, cy - side_h * 0.5
                x1, y1 = cx + side_w * 0.5, cy + side_h * 0.5
                pos = [(x0, y0), (x1, y0), (x1, y1), (x0, y0), (x1, y1), (x0, y1)]
                uv = [(0.0, 0.0), (1.0, 0.0), (1.0, 1.0),
                      (0.0, 0.0), (1.0, 1.0), (0.0, 1.0)]
                batch = batch_for_shader(tex_shader, "TRIS",
                                         {"pos": pos, "texCoord": uv})
                tex_shader.bind()
                tex_shader.uniform_sampler("image", tex)
                if tinted:
                    tex_shader.uniform_float("color", (1.0, 1.0, 1.0, strength))
                batch.draw(tex_shader)
            gpu.state.blend_set("NONE")


    draw_layer(0)
    if any(w.get("layer", 0) == 1 for w in widgets):
        gpu.state.blend_set("ALPHA")
        draw_layer(1)
# ---------------------------------------------------------------------
# WHAT THE WIDGETS DO
#
# A gizmo can only be told to run an operator, so flipping a checkbox
# or picking an enum needs one of its own. They are deliberately thin.
# ---------------------------------------------------------------------


class BCUI_OT_ui_toggle(bpy.types.Operator):
    """Ayarı aç / kapat"""

    bl_idname = "bcui.ui_toggle"
    bl_label = "Aç / kapat"
    bl_options = {"REGISTER"}

    prop: bpy.props.StringProperty()

    @classmethod
    def description(cls, context, properties):
        prop = getattr(properties, "prop", "")
        if prop.startswith("t_"):
            return veri.tooltip(prop[2:].upper())
        return "Ayarı aç / kapat"

    def execute(self, context):
        p = context.scene.bcui_props
        if not hasattr(p, self.prop):
            self.report({"ERROR"}, f"No such setting: {self.prop}")
            return {"CANCELLED"}
        setattr(p, self.prop, not getattr(p, self.prop))
        _ui_redraw(context)
        return {"FINISHED"}


class BCUI_OT_ui_fold(bpy.types.Operator):
    """Bölümü katla / aç"""

    bl_idname = "bcui.ui_fold"
    bl_label = "Bölümü katla"
    bl_options = {"REGISTER"}

    key: bpy.props.StringProperty()

    def execute(self, context):
        p = context.scene.bcui_props
        keys = [k for k in p.folded.split("|") if k]
        if self.key in keys:
            keys.remove(self.key)
        else:
            keys.append(self.key)
        p.folded = "|".join(keys)
        _ui_redraw(context)
        return {"FINISHED"}


class BCUI_OT_ui_set_enum(bpy.types.Operator):
    """Panelde bir seçeneği seç"""

    bl_idname = "bcui.ui_set_enum"
    bl_label = "Seçenek"
    bl_options = {"REGISTER"}

    prop: bpy.props.StringProperty()
    value: bpy.props.StringProperty()

    def execute(self, context):
        p = context.scene.bcui_props
        try:
            setattr(p, self.prop, self.value)
        except Exception as exc:
            self.report({"ERROR"}, f"{self.prop} = {self.value}: {exc}")
            return {"CANCELLED"}
        _ui_redraw(context)
        return {"FINISHED"}


class BCUI_OT_ui_slider(bpy.types.Operator):
    """Kaydırıcıyı sürükle (çift tık ya da Ctrl+tık: değer yaz)"""

    bl_idname = "bcui.ui_slider"
    bl_label = "Kaydırıcı"
    bl_options = {"REGISTER", "UNDO"}

    prop: bpy.props.StringProperty()
    typing: bpy.props.BoolProperty(default=False, options={"HIDDEN", "SKIP_SAVE"})

    _track = None
    _old = None
    # (prop, time, x, y, value before that click): a second click on the
    # same slider soon after, where the first was, is a double-click
    _last_click = None

    def _apply(self, context, mouse_x):
        p = context.scene.bcui_props
        x0, x1 = self._track
        lo, hi, is_int = _ui_range(p, self.prop)
        span = max(1e-6, x1 - x0)
        t = min(1.0, max(0.0, (mouse_x - x0) / span))
        value = lo + (hi - lo) * t
        setattr(p, self.prop, int(round(value)) if is_int else value)
        _ui_redraw(context)

    # -- typing -------------------------------------------------------
    def _start_typing(self, context, old):
        p = context.scene.bcui_props
        if old is not None:
            setattr(p, self.prop, old)
        self._old = getattr(p, self.prop)
        self._ref = _ui_value_text(p, self.prop)
        self._textinput = False
        _UI_EDIT.clear()
        _UI_EDIT.update(prop=self.prop, text=self._ref, fresh=True, bad=False)
        self._typing = True
        if context.area:
            context.area.header_text_set(
                "Type the value"
                + (" — units allowed (1.5 mm, 0.3 cm; a bare number is in the unit shown)"
                   if _ui_is_length(p, self.prop) else "")
                + "  |  Enter = set  |  Esc = leave it")
        context.window_manager.modal_handler_add(self)
        _ui_redraw(context)
        return {"RUNNING_MODAL"}

    def _parse(self, context, text):
        """The typed text as a value of the property, or None."""
        p = context.scene.bcui_props
        text = text.strip().replace(",", ".")
        if not text:
            return None
        try:
            if _ui_is_length(p, self.prop):
                system, scale = _ui_units()
                if system != "NONE":
                    v = bpy.utils.units.to_value(system, "LENGTH", text,
                                                 str_ref_unit=self._ref or None)
                    v = v / scale
                else:
                    v = bpy.utils.units.to_value("NONE", "NONE", text)
            else:
                v = bpy.utils.units.to_value("NONE", "NONE", text)
        except Exception:
            return None
        if not isinstance(v, (int, float)) or not math.isfinite(v):
            return None
        rna = p.bl_rna.properties[self.prop]
        v = min(rna.hard_max, max(rna.hard_min, v))
        return int(round(v)) if rna.type == "INT" else float(v)

    def _end_typing(self, context, keep):
        p = context.scene.bcui_props
        if not keep:
            setattr(p, self.prop, self._old)
        _UI_EDIT.clear()
        if context.area:
            context.area.header_text_set(None)
        _ui_redraw(context)

    def _commit(self, context):
        v = self._parse(context, _UI_EDIT.get("text", ""))
        if v is None:
            _UI_EDIT["bad"] = True
            _ui_redraw(context)
            return None
        setattr(context.scene.bcui_props, self.prop, v)
        self._end_typing(context, True)
        return {"FINISHED"}

    def _typing_modal(self, context, event):
        # the view still turns and zooms — but the keypad types
        if event.type in _VIEW_NAV_EVENTS and not event.type.startswith("NUMPAD"):
            return {"PASS_THROUGH"}
        if event.type in {"RET", "NUMPAD_ENTER"} and event.value == "PRESS":
            return self._commit(context) or {"RUNNING_MODAL"}
        if event.type in {"ESC", "RIGHTMOUSE"} and event.value == "PRESS":
            self._end_typing(context, False)
            return {"CANCELLED"}
        if event.type == "LEFTMOUSE" and event.value == "PRESS":
            # a click elsewhere sets what was typed, as in Blender
            got = self._commit(context)
            if got is None:
                self._end_typing(context, False)
                return {"CANCELLED"}
            return got
        if event.value != "PRESS" and event.type != "TEXTINPUT":
            return {"RUNNING_MODAL"}
        text = _UI_EDIT.get("text", "")
        if event.type == "BACK_SPACE":
            text = "" if (_UI_EDIT.get("fresh") or event.ctrl) else text[:-1]
        elif event.type == "DEL":
            text = "" if _UI_EDIT.get("fresh") else text
        else:
            ch = getattr(event, "unicode", "") or ""
            if not ch:
                ch = _UI_NUMPAD_CHARS.get(event.type, "")
            if event.type == "TEXTINPUT":
                self._textinput = True
            elif self._textinput:
                ch = ""         # that key's text comes as TEXTINPUT too
            if not ch or not ch.isprintable() or event.ctrl or event.oskey:
                return {"RUNNING_MODAL"}
            text = ch if _UI_EDIT.get("fresh") else text + ch
        _UI_EDIT.update(text=text, fresh=False, bad=False)
        _ui_redraw(context)
        return {"RUNNING_MODAL"}

    # -----------------------------------------------------------------
    def invoke(self, context, event):
        p = context.scene.bcui_props
        self._typing = False
        if self.typing or getattr(event, "ctrl", False):
            BCUI_OT_ui_slider._last_click = None
            return self._start_typing(context, None)
        built = None
        try:
            built = _ui_build(context)
        except Exception:
            built = None
        if built is None:
            return {"CANCELLED"}
        widgets, _frame = built
        hit = next(
            (w for w in widgets
             if w["kind"] == "slider" and w.get("prop") == self.prop),
            None,
        )
        if hit is None:
            return {"CANCELLED"}
        # A second click on this slider, soon and where the first was:
        # type the value — as it was before the first click moved it.
        now = time.monotonic()
        last = BCUI_OT_ui_slider._last_click
        try:
            dbl = context.preferences.inputs.mouse_double_click_time / 1000.0
        except Exception:
            dbl = 0.35
        x, y = event.mouse_region_x, event.mouse_region_y
        if (last is not None and last[0] == self.prop and now - last[1] <= dbl
                and abs(x - last[2]) <= 4 and abs(y - last[3]) <= 4):
            BCUI_OT_ui_slider._last_click = None
            return self._start_typing(context, last[4])
        # The knob has width, so the value runs over a shorter span
        # than the groove — the same span the renderer moves it along,
        # taken from the same function so the two cannot disagree.
        # Both ends straight from _ui_knob, so the click mapping is
        # the knob's own travel rather than arithmetic repeated here.
        # Reshaping the knob used to need the same edit in two places.
        s_now = _ui_scale(context)
        k_lo, _w = _ui_knob(hit["rect"], 0.0, s_now)
        k_hi, _w = _ui_knob(hit["rect"], 1.0, s_now)
        self._track = ((k_lo[0] + k_lo[2]) * 0.5, (k_hi[0] + k_hi[2]) * 0.5)
        self._old = getattr(p, self.prop)
        BCUI_OT_ui_slider._last_click = (self.prop, now, x, y, self._old)
        self._apply(context, event.mouse_region_x)
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        if self._typing:
            return self._typing_modal(context, event)
        if event.type == "MOUSEMOVE":
            self._apply(context, event.mouse_region_x)
            return {"RUNNING_MODAL"}
        if event.type == "LEFTMOUSE" and event.value in ("RELEASE", "CLICK"):
            return {"FINISHED"}
        if event.type in ("RIGHTMOUSE", "ESC"):
            setattr(context.scene.bcui_props, self.prop, self._old)
            _ui_redraw(context)
            return {"CANCELLED"}
        return {"RUNNING_MODAL"}

    def cancel(self, context):
        if self._typing:
            self._end_typing(context, False)










class BCUI_OT_ui_drag_panel(bpy.types.Operator):
    """Paneli başlığından taşı — bir kenara bırakırsan arkasına saklanır, alta bırakırsan satır olur"""

    bl_idname = "bcui.ui_drag_panel"
    bl_label = "Paneli taşı"
    bl_description = ("Drag to move the panel. Let go at the bottom for a "
                      "row; take the mouse to an edge of the viewport to "
                      "tuck it away there (click the tab to bring it back)")
    bl_options = {"REGISTER", "UNDO"}

    _start = None
    _travel = None
    _old = None
    _tab = False
    _hint = None

    def _measure(self, context):
        """Travel and position of the panel as it is laid out now."""
        built = _ui_build(context)
        if built is None:
            return False
        frame = built[1]
        s = _ui_scale(context)
        _left, _bottom, room_x, room_y = _ui_room(context, s)
        self._travel = _ui_travel(frame[2] - frame[0], frame[3] - frame[1],
                                  room_x, room_y)
        self._old = _ui_pos(context.scene.bcui_props)
        return True

    def invoke(self, context, event):
        p = context.scene.bcui_props
        self._start = (event.mouse_region_x, event.mouse_region_y)
        self._tab = getattr(p, "toolbar_tucked", "NONE") != "NONE"
        self._hint = None
        self._old_tuck = p.toolbar_tucked
        self._old_row = p.toolbar_horizontal
        try:
            ok = self._measure(context)
        except Exception:
            ok = False
        if not ok:
            return {"CANCELLED"}
        self._first = self._old
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def _set_hint(self, context, hint):
        self._hint = hint
        _UI_DRAG_HINT[0] = hint
        _ui_redraw(context)

    def modal(self, context, event):
        p = context.scene.bcui_props
        s = _ui_scale(context)
        if event.type == "MOUSEMOVE":
            dx = event.mouse_region_x - self._start[0]
            dy = event.mouse_region_y - self._start[1]
            if self._tab:
                # Pulled out of the edge: back in the viewport, and the
                # drag goes on from here.
                if math.hypot(dx, dy) < 6.0 * s:
                    return {"RUNNING_MODAL"}
                p.toolbar_tucked = "NONE"
                self._tab = False
                self._measure(context)
                self._start = (event.mouse_region_x, event.mouse_region_y)
                _ui_redraw(context)
                return {"RUNNING_MODAL"}
            tx, ty = self._travel
            raw_x = self._old[0] * tx + dx
            raw_y = self._old[1] * ty + dy
            p.toolbar_pos = (min(1.0, max(0.0, raw_x / tx)),
                             min(1.0, max(0.0, raw_y / ty)))
            mx, my = event.mouse_region_x, event.mouse_region_y
            rw, rh = context.region.width, context.region.height
            near = {"LEFT": mx, "RIGHT": rw - 1 - mx,
                    "BOTTOM": my, "TOP": rh - 1 - my}
            edge = min(near, key=near.get)
            hint = None
            if near[edge] <= _UI_TUCK_EDGE_PX:
                hint = ("tuck", edge)
            elif p.toolbar_bottom_row:
                low = raw_y <= _UI_ROW_SNAP_PX * s
                if low and not p.toolbar_horizontal:
                    hint = ("row", "BOTTOM")
                elif not low and p.toolbar_horizontal:
                    hint = ("upright", "BOTTOM")
            if hint != self._hint:
                self._set_hint(context, hint)
            self._raw = (raw_x, raw_y)
            _ui_redraw(context)
            return {"RUNNING_MODAL"}
        if event.type == "LEFTMOUSE" and event.value in ("RELEASE", "CLICK"):
            hint = self._hint
            self._set_hint(context, None)
            if self._tab:
                p.toolbar_tucked = "NONE"          # a click on the tab
            elif hint is not None and hint[0] == "tuck":
                p.toolbar_tucked = hint[1]
            elif p.toolbar_bottom_row and getattr(self, "_raw", None) is not None:
                row = self._raw[1] <= _UI_ROW_SNAP_PX * s
                if row and p.toolbar_pos[1] != 0.0:
                    p.toolbar_pos = (p.toolbar_pos[0], 0.0)
                if p.toolbar_horizontal != row:
                    p.toolbar_horizontal = row
            _ui_redraw(context)
            return {"FINISHED"}
        if event.type in ("RIGHTMOUSE", "ESC"):
            p.toolbar_pos = self._first
            p.toolbar_tucked = self._old_tuck
            p.toolbar_horizontal = self._old_row
            self._set_hint(context, None)
            return {"CANCELLED"}
        return {"RUNNING_MODAL"}


_UI_RESIZING = [False]


class BCUI_OT_ui_resize_panel(bpy.types.Operator):
    """Paneli kenar tutamağından boyutla (çift tık: otomatik)"""

    bl_idname = "bcui.ui_resize_panel"
    bl_label = "Paneli boyutla"
    bl_description = ("Drag to make the panel higher or lower — its controls "
                      "move into more or fewer columns. Double-click: the "
                      "size that fits by itself")
    bl_options = {"REGISTER", "UNDO"}

    # (time, x, y) of the last press: a second one soon after, where the
    # first was, is a double-click (the gizmo hands over presses only)
    _last_click = None

    def _frame(self, context):
        built = _ui_build(context)
        return None if built is None else built[1]

    def _hold(self, context):
        """Puts the panel back on the edge that stays (toolbar_pos is a
        fraction of the room it does not fill, and that changed)."""
        p = context.scene.bcui_props
        fr = self._frame(context)
        if fr is None:
            return
        s = _ui_scale(context)
        _left, bottom, room_x, room_y = _ui_room(context, s)
        _tx, ty = _ui_travel(fr[2] - fr[0], fr[3] - fr[1], room_x, room_y)
        if self._row:
            y = (self._anchor - bottom) / ty
        else:
            y = (self._anchor - bottom - (fr[3] - fr[1])) / ty
        y = min(1.0, max(0.0, y))
        if abs(y - float(p.toolbar_pos[1])) > 1e-6:
            p.toolbar_pos = (p.toolbar_pos[0], y)

    def invoke(self, context, event):
        p = context.scene.bcui_props
        built = _ui_build(context)
        if built is None:
            return {"CANCELLED"}
        widgets, fr = built
        grip = next((w for w in widgets if w["kind"] == "grip"), None)
        # by the handle that is there: a row too wide for the viewport
        # stands upright, and is sized as the upright panel
        self._row = (grip["edge"] == "TOP") if grip else bool(
            getattr(p, "toolbar_horizontal", False))
        self._prop = "toolbar_row_cap" if self._row else "toolbar_col_height"
        self._old = (float(getattr(p, self._prop)), tuple(p.toolbar_pos))
        # the edge that stays: the row's bottom, the upright panel's top
        self._anchor = fr[1] if self._row else fr[3]
        now = time.monotonic()
        x, y = event.mouse_region_x, event.mouse_region_y
        last = BCUI_OT_ui_resize_panel._last_click
        try:
            dbl = context.preferences.inputs.mouse_double_click_time / 1000.0
        except Exception:
            dbl = 0.35
        double = event.value == "DOUBLE_CLICK" or (
            last is not None and now - last[0] <= dbl
            and abs(x - last[1]) <= 4 and abs(y - last[2]) <= 4)
        BCUI_OT_ui_resize_panel._last_click = None if double else (now, x, y)
        if double:
            setattr(p, self._prop, 0.0)
            self._hold(context)
            _ui_redraw(context)
            self.report({"INFO"}, "Panel size: fitted by itself again")
            return {"FINISHED"}
        self._y0 = event.mouse_region_y
        self._h0 = fr[3] - fr[1]
        self._moved = False
        _UI_RESIZING[0] = True
        try:
            context.window.cursor_modal_set("MOVE_Y")
        except Exception:
            pass
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def _set(self, context, mouse_y):
        p = context.scene.bcui_props
        s = _ui_scale(context)
        dy = mouse_y - self._y0
        if not self._moved:
            # a click (a pixel or two of wobble) leaves a panel that
            # fits by itself fitting by itself
            if abs(dy) < 3.0:
                return
            self._moved = True
            BCUI_OT_ui_resize_panel._last_click = None
        if self._row:
            # the strip's height less what is not the columns
            h = self._h0 + dy
            cap = h - (4.0 * _UI_SECTION_PAD + _UI_TITLE_H) * s
            setattr(p, self._prop, max(1.0, cap / s))
        else:
            h = self._h0 - dy
            setattr(p, self._prop, max(1.0, h / s))
        self._hold(context)
        _ui_redraw(context)

    def _end(self, context):
        _UI_RESIZING[0] = False
        try:
            context.window.cursor_modal_restore()
        except Exception:
            pass
        _ui_redraw(context)

    def modal(self, context, event):
        if event.type == "MOUSEMOVE":
            self._set(context, event.mouse_region_y)
            return {"RUNNING_MODAL"}
        if event.type == "LEFTMOUSE" and event.value in ("RELEASE", "CLICK"):
            self._end(context)
            return {"FINISHED"}
        if event.type in ("RIGHTMOUSE", "ESC"):
            p = context.scene.bcui_props
            setattr(p, self._prop, self._old[0])
            p.toolbar_pos = self._old[1]
            self._end(context)
            return {"CANCELLED"}
        return {"RUNNING_MODAL"}


class BCUI_OT_ui_untuck(bpy.types.Operator):
    """Paneli saklandığı kenardan geri getir"""

    bl_idname = "bcui.ui_untuck"
    bl_label = "Paneli geri getir"
    bl_options = {"REGISTER", "UNDO", "INTERNAL"}

    def execute(self, context):
        context.scene.bcui_props.toolbar_tucked = "NONE"
        _ui_redraw(context)
        return {"FINISHED"}


def _ui_redraw(context):
    screen = getattr(context, "screen", None)
    if screen is None:
        return
    for area in screen.areas:
        if area.type == "VIEW_3D":
            area.tag_redraw()


def _ui_set_operator_prop(props, op_id, key, value):
    """
    Put a setting from the panel spec onto an operator property.

    Everything in _UI_PANEL is text, but an operator property may be
    an int, a float or a bool, and assigning a string to one of those
    raises. That used to be swallowed by a bare except, so a button
    carrying a setting of the wrong type ran the operator with its
    default instead and said nothing — which is how the grid density
    button could only ever go one way. Failures now surface in the
    sidebar like every other panel problem.
    """
    try:
        rna = props.bl_rna.properties[key]
    except Exception:
        _TB_SETUP_ERRORS.append(f"{op_id}: no setting named '{key}'")
        return
    kind = getattr(rna, "type", "STRING")
    try:
        if kind == "INT":
            value = int(value)
        elif kind == "FLOAT":
            value = float(value)
        elif kind == "BOOLEAN":
            value = value.lower() in ("1", "true", "yes", "on")
        setattr(props, key, value)
    except Exception as exc:
        _TB_SETUP_ERRORS.append(f"{op_id}.{key}={value}: {exc}")


def _ui_action_operator(gz, action):
    """
    Point one hit circle at whatever its widget does.

    An operator may carry settings, written after a "|" as key=value
    pairs — "bcui.export_mesh|fmt=FBX". That is how two buttons can
    run the same operator and mean different things.
    """
    if action.startswith("bcui.") and "|" in action:
        op_id, _, extra = action.partition("|")
        props = gz.target_set_operator(op_id)
        for pair in extra.split(","):
            key, _, value = pair.partition("=")
            _ui_set_operator_prop(props, op_id, key.strip(), value.strip())
        return
    if action == "drag:panel":
        gz.target_set_operator("bcui.ui_drag_panel")
    elif action == "resize:panel":
        gz.target_set_operator("bcui.ui_resize_panel")
    elif action.startswith("tool:"):
        props = gz.target_set_operator("bcui.tool")
        props.ident = action[5:]
    elif action.startswith("variant:"):
        _, parent, ident = action.split(":", 2)
        props = gz.target_set_operator("bcui.tool")
        props.ident = ident
        props.parent = parent
    elif action.startswith("flyout:"):
        props = gz.target_set_operator("bcui.flyout")
        props.ident = action[7:]
    elif action.startswith("fold:"):
        props = gz.target_set_operator("bcui.ui_fold")
        props.key = action[5:]
    elif action.startswith("prop:"):
        props = gz.target_set_operator("bcui.ui_toggle")
        props.prop = action[5:]
    elif action.startswith("enum:"):
        _, prop, value = action.split(":", 2)
        props = gz.target_set_operator("bcui.ui_set_enum")
        props.prop = prop
        props.value = value
    elif action.startswith("slider:"):
        props = gz.target_set_operator("bcui.ui_slider")
        props.prop = action[7:]
    elif action.startswith("type:"):
        props = gz.target_set_operator("bcui.ui_slider")
        props.prop = action[5:]
        props.typing = True
    else:
        gz.target_set_operator(action)


class BCUI_GGT_panel(bpy.types.GizmoGroup):
    """
    The panel's hit areas: one invisible button gizmo per circle.

    Everything visible is drawn by _draw_viewport_panel. These exist
    only so Blender does the hit testing, the hover and the click —
    the alternative is a modal operator holding the mouse for as long
    as the panel is open, which fights the navigation keymap.

    "SCALE" is in bl_options on purpose: without it Blender multiplies
    a gizmo's size by the view's pixel size at its position, which is
    right for something living in the scene and wrong for something
    living in region pixels.
    """

    bl_idname = "BCUI_GGT_panel"
    bl_label = "BlendCAD Önyüz Paneli"
    bl_space_type = "VIEW_3D"
    bl_region_type = "WINDOW"
    bl_options = {"PERSISTENT", "SCALE"}

    @classmethod
    def poll(cls, context):
        scene = getattr(context, "scene", None)
        p = getattr(scene, "bcui_props", None) if scene else None
        return bool(p and getattr(p, "toolbar_show", False))

    def setup(self, context):
        self._gz = []
        self._built_for = None

    def _rebuild(self, context, widgets):
        """
        One gizmo per hit circle.

        Rebuilt only when the shape of the panel changes — a resize, a
        different corner — never per frame, because every gizmo is an
        allocation and the panel is redrawn constantly.
        """
        self.gizmos.clear()
        self._gz = []
        s = _ui_scale(context)
        fly = [w["rect"] for w in widgets if w["kind"] == "flyframe"]

        def covered(cx, cy):
            return any(f[0] <= cx <= f[2] and f[1] <= cy <= f[3] for f in fly)

        # Açılır menü üstte: önce onun daireleri, altında kalanlar hiç kurulmaz.
        order = sorted(range(len(widgets)), key=lambda k: -widgets[k].get("layer", 0))
        for index in order:
            wgt = widgets[index]
            action = wgt.get("action")
            if not action:
                continue
            for (cx, cy, r) in _ui_hits(wgt["rect"], s):
                if wgt.get("layer", 0) == 0 and covered(cx, cy):
                    continue
                gz = self.gizmos.new("GIZMO_GT_button_2d")
                # An invisible backdrop rather than none at all: with
                # no draw options Blender 5.2 skips the gizmo's whole
                # draw path, and with it the icon too.
                gz.draw_options = {"BACKDROP"}
                gz.color = (0.0, 0.0, 0.0)
                gz.color_highlight = (0.0, 0.0, 0.0)
                gz.alpha = 0.0
                gz.alpha_highlight = 0.0
                gz.use_tooltip = True
                _ui_action_operator(gz, action)
                self._gz.append((gz, index, cx, cy, r))

    def draw_prepare(self, context):
        try:
            built = _ui_build(context)
        except Exception:
            built = None
        if built is None:
            for gz, *_rest in getattr(self, "_gz", ()):
                gz.hide = True
            return
        widgets, frame = built
        signature = (
            len(widgets), hash(tuple(w.get("action") or "" for w in widgets)),
            round(frame[0], 1), round(frame[1], 1),
            round(frame[2], 1), round(frame[3], 1),
        )
        if signature != getattr(self, "_built_for", None):
            self._rebuild(context, widgets)
            self._built_for = signature

        s = _ui_scale(context)
        ui = getattr(context.preferences.system, "ui_scale", 1.0) or 1.0
        hover = None
        for gz, index, cx, cy, r in self._gz:
            gz.hide = False
            gz.matrix_basis = Matrix.Translation((cx, cy, 0.0))
            gz.scale_basis = r / ui
            wgt = widgets[index] if index < len(widgets) else None
            if wgt is not None and not _ui_can_run(wgt.get("action")):
                gz.hide_select = True
            else:
                gz.hide_select = False
                if getattr(gz, "is_highlight", False):
                    hover = index
        try:
            if len(_TB_HOVER) > 32:
                _TB_HOVER.clear()
            _TB_HOVER[context.region.as_pointer()] = hover
        except Exception:
            pass

