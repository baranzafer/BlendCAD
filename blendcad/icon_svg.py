"""BlendCAD simge dosyası (v0.49.0): bütün simge seti tek bir SVG'de, yazı tipi gibi.

Dosyada her simge bir hücre: kesik çizgili 100×100 sınır kutusu, altında adı. Simgenin çizgileri
`<g data-icon="AD">` grubunun içindedir; grup yalnızca hücreye taşınır (translate), içindeki
koordinatlar 0..100 kutusundadır (y aşağı). Inkscape, Illustrator, Figma ... ile düzenlenebilir:
path / line / polyline / polygon / rect / circle / ellipse ve iç içe gruplar / dönüşümler okunur.
Çizgi kalınlığı ve dolgu yok sayılır: kalınlık BlendCAD tercihlerinden topluca verilir.

Dışa yazılan her simge `data-src` ile kodun yazdığı path verisini taşır. Dosyada hiç
değiştirilmemiş bir simge (çizgileri data-src ile aynı) kodun simgesini kullanır, böylece yeni sürümlerde
düzeltilen simgeler eski bir dosya yüzünden donup kalmaz. Değiştirilmiş simge (özet tutmaz ya da
grup `data-src` taşımaz) dosyadan gelir.

bpy / gpu kullanmaz. Simgeler [-1,1]² içinde çizgi parçaları (nokta çiftleri) olarak döner.
"""

import math
import os
import re
import time
import xml.etree.ElementTree as ET

SVG_NS = "http://www.w3.org/2000/svg"
NS = {
    "": SVG_NS,
    "xlink": "http://www.w3.org/1999/xlink",
    "inkscape": "http://www.inkscape.org/namespaces/inkscape",
    "sodipodi": "http://sodipodi.sourceforge.net/DTD/sodipodi-0.dtd",
}
for _p, _u in NS.items():
    ET.register_namespace(_p, _u)

BOX = 100.0            # simge kutusu (SVG birimi); [-1,1] bunun içine oturur
PAD = 14.0             # hücre kenar boşluğu
LABEL_H = 30.0         # ad yazısı yüksekliği
COLS = 10
CELL_W = BOX + 2 * PAD
CELL_H = BOX + 2 * PAD + LABEL_H
STROKE_SVG = 6.0       # dosyada görünen kalınlık (yalnızca görüntü için)
CURVE_STEPS = 16       # Bézier eğrisi başına parça


# ---------------------------------------------------------------- dönüşüm matrisleri (a b c d e f)

_ID = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _mul(m, n):
    a, b, c, d, e, f = m
    A, B, C, D, E, F = n
    return (a * A + c * B, b * A + d * B, a * C + c * D, b * C + d * D,
            a * E + c * F + e, b * E + d * F + f)


def _apply(m, x, y):
    return (m[0] * x + m[2] * y + m[4], m[1] * x + m[3] * y + m[5])


_TF = re.compile(r"(matrix|translate|scale|rotate|skewX|skewY)\s*\(([^)]*)\)")
_NUM = re.compile(r"[-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?")


def parse_transform(text):
    m = _ID
    for kind, args in _TF.findall(text or ""):
        v = [float(x) for x in _NUM.findall(args)]
        if kind == "matrix" and len(v) == 6:
            t = tuple(v)
        elif kind == "translate" and v:
            t = (1, 0, 0, 1, v[0], v[1] if len(v) > 1 else 0.0)
        elif kind == "scale" and v:
            t = (v[0], 0, 0, v[1] if len(v) > 1 else v[0], 0, 0)
        elif kind == "rotate" and v:
            a = math.radians(v[0])
            ca, sa = math.cos(a), math.sin(a)
            t = (ca, sa, -sa, ca, 0, 0)
            if len(v) == 3:
                t = _mul(_mul((1, 0, 0, 1, v[1], v[2]), t), (1, 0, 0, 1, -v[1], -v[2]))
        elif kind == "skewX" and v:
            t = (1, 0, math.tan(math.radians(v[0])), 1, 0, 0)
        elif kind == "skewY" and v:
            t = (1, math.tan(math.radians(v[0])), 0, 1, 0, 0)
        else:
            continue
        m = _mul(m, t)
    return m


# ---------------------------------------------------------------- path verisi

_TOK = re.compile(r"([MmLlHhVvCcSsQqTtAaZz])|([-+]?(?:\d*\.\d+|\d+\.?)(?:[eE][-+]?\d+)?)|[\s,]+")


def _tokens(d):
    out = []
    pos = 0
    while pos < len(d):
        m = _TOK.match(d, pos)
        if m is None:
            pos += 1
            continue
        if m.group(1):
            out.append(m.group(1))
        elif m.group(2):
            out.append(m.group(2))
        pos = m.end()
    return out


def _arc_pts(x0, y0, rx, ry, phi, large, sweep, x1, y1):
    """SVG eliptik yayını noktalara çevir (uç noktadan merkeze dönüşüm)."""
    if rx == 0 or ry == 0 or (x0 == x1 and y0 == y1):
        return [(x1, y1)]
    rx, ry = abs(rx), abs(ry)
    c, s = math.cos(phi), math.sin(phi)
    dx, dy = (x0 - x1) / 2, (y0 - y1) / 2
    xp, yp = c * dx + s * dy, -s * dx + c * dy
    lam = (xp / rx) ** 2 + (yp / ry) ** 2
    if lam > 1:
        k = math.sqrt(lam)
        rx, ry = rx * k, ry * k
    num = rx * rx * ry * ry - rx * rx * yp * yp - ry * ry * xp * xp
    den = rx * rx * yp * yp + ry * ry * xp * xp
    co = math.sqrt(max(0.0, num / den)) if den else 0.0
    if large == sweep:
        co = -co
    cxp, cyp = co * rx * yp / ry, -co * ry * xp / rx
    cx = c * cxp - s * cyp + (x0 + x1) / 2
    cy = s * cxp + c * cyp + (y0 + y1) / 2

    def ang(ux, uy, vx, vy):
        a = math.atan2(ux * vy - uy * vx, ux * vx + uy * vy)
        return a
    t0 = ang(1, 0, (xp - cxp) / rx, (yp - cyp) / ry)
    dt = ang((xp - cxp) / rx, (yp - cyp) / ry, (-xp - cxp) / rx, (-yp - cyp) / ry)
    if not sweep and dt > 0:
        dt -= 2 * math.pi
    elif sweep and dt < 0:
        dt += 2 * math.pi
    n = max(2, int(abs(dt) / (math.pi / 16)) + 1)
    pts = []
    for k in range(1, n + 1):
        t = t0 + dt * k / n
        ex, ey = rx * math.cos(t), ry * math.sin(t)
        pts.append((c * ex - s * ey + cx, s * ex + c * ey + cy))
    pts[-1] = (x1, y1)
    return pts


def path_polylines(d):
    """SVG path `d` -> [(noktalar, kapalı mı)]."""
    toks = _tokens(d or "")
    i = 0
    polys = []
    cur = []
    x = y = 0.0
    sx = sy = 0.0
    cmd = None
    last_ctrl = None           # (tür, x, y) yumuşak devam (S / T) için

    def num():
        nonlocal i
        v = float(toks[i])
        i += 1
        return v

    def flag():
        nonlocal i
        t = toks[i]
        if len(t) > 1 and t[0] in "01" and not t.startswith(("0.", "1.")):
            toks[i] = t[1:]                   # "01" gibi bitişik bayraklar
            return t[0] == "1"
        i += 1
        return float(t) != 0.0

    def is_num():
        return i < len(toks) and not toks[i].isalpha()

    def flush(closed=False):
        nonlocal cur
        if len(cur) > 1:
            polys.append((cur, closed))
        cur = []

    while i < len(toks):
        if toks[i].isalpha():
            cmd = toks[i]
            i += 1
            if cmd in "Zz":
                if cur:
                    cur.append((sx, sy))
                flush(True)
                x, y = sx, sy
                cur = [(x, y)]
                last_ctrl = None
                continue
        elif cmd is None:
            i += 1
            continue
        if not is_num():
            continue
        rel = cmd.islower()
        C = cmd.upper()
        ox, oy = (x, y) if rel else (0.0, 0.0)
        try:
            if C == "M":
                flush()
                x, y = num() + ox, num() + oy
                sx, sy = x, y
                cur = [(x, y)]
                cmd = "l" if rel else "L"
                last_ctrl = None
            elif C == "L":
                x, y = num() + ox, num() + oy
                cur.append((x, y))
                last_ctrl = None
            elif C == "H":
                x = num() + (x if rel else 0.0)
                cur.append((x, y))
                last_ctrl = None
            elif C == "V":
                y = num() + (y if rel else 0.0)
                cur.append((x, y))
                last_ctrl = None
            elif C in "CS":
                if C == "C":
                    x1, y1 = num() + ox, num() + oy
                else:
                    if last_ctrl and last_ctrl[0] == "C":
                        x1, y1 = 2 * x - last_ctrl[1], 2 * y - last_ctrl[2]
                    else:
                        x1, y1 = x, y
                x2, y2 = num() + ox, num() + oy
                x3, y3 = num() + ox, num() + oy
                for k in range(1, CURVE_STEPS + 1):
                    t = k / CURVE_STEPS
                    u = 1 - t
                    cur.append((u ** 3 * x + 3 * u * u * t * x1 + 3 * u * t * t * x2 + t ** 3 * x3,
                                u ** 3 * y + 3 * u * u * t * y1 + 3 * u * t * t * y2 + t ** 3 * y3))
                last_ctrl = ("C", x2, y2)
                x, y = x3, y3
            elif C in "QT":
                if C == "Q":
                    x1, y1 = num() + ox, num() + oy
                else:
                    if last_ctrl and last_ctrl[0] == "Q":
                        x1, y1 = 2 * x - last_ctrl[1], 2 * y - last_ctrl[2]
                    else:
                        x1, y1 = x, y
                x2, y2 = num() + ox, num() + oy
                for k in range(1, CURVE_STEPS + 1):
                    t = k / CURVE_STEPS
                    u = 1 - t
                    cur.append((u * u * x + 2 * u * t * x1 + t * t * x2,
                                u * u * y + 2 * u * t * y1 + t * t * y2))
                last_ctrl = ("Q", x1, y1)
                x, y = x2, y2
            elif C == "A":
                rx, ry, phi = num(), num(), math.radians(num())
                large, sweep = flag(), flag()
                x1, y1 = num() + ox, num() + oy
                cur.extend(_arc_pts(x, y, rx, ry, phi, large, sweep, x1, y1))
                x, y = x1, y1
                last_ctrl = None
            else:
                i += 1
        except (IndexError, ValueError):
            break
        if not cur:
            cur = [(x, y)]
    flush()
    return polys


# ---------------------------------------------------------------- öğeler

def _f(el, key, default=0.0):
    v = el.get(key)
    if v is None:
        return default
    m = _NUM.match(v.strip())
    return float(m.group(0)) if m else default


def _local(tag):
    return tag.rsplit("}", 1)[-1]


def _hidden(el):
    st = (el.get("style") or "").replace(" ", "")
    return el.get("display") == "none" or "display:none" in st or el.get("visibility") == "hidden"


def _element_polys(el):
    t = _local(el.tag)
    if t == "path":
        return path_polylines(el.get("d"))
    if t == "line":
        return [([(_f(el, "x1"), _f(el, "y1")), (_f(el, "x2"), _f(el, "y2"))], False)]
    if t in ("polyline", "polygon"):
        v = [float(x) for x in _NUM.findall(el.get("points") or "")]
        pts = list(zip(v[0::2], v[1::2]))
        if t == "polygon" and len(pts) > 2:
            pts.append(pts[0])
        return [(pts, t == "polygon")] if len(pts) > 1 else []
    if t == "rect":
        x, y, w, h = _f(el, "x"), _f(el, "y"), _f(el, "width"), _f(el, "height")
        if w <= 0 or h <= 0:
            return []
        return [([(x, y), (x + w, y), (x + w, y + h), (x, y + h), (x, y)], True)]
    if t in ("circle", "ellipse"):
        cx, cy = _f(el, "cx"), _f(el, "cy")
        rx = _f(el, "r") if t == "circle" else _f(el, "rx")
        ry = _f(el, "r") if t == "circle" else _f(el, "ry")
        if rx <= 0 or ry <= 0:
            return []
        n = max(16, int(32 * max(rx, ry) / 40))
        pts = [(cx + rx * math.cos(2 * math.pi * k / n), cy + ry * math.sin(2 * math.pi * k / n))
               for k in range(n + 1)]
        return [(pts, True)]
    return []


_SKIP = {"defs", "clipPath", "mask", "text", "title", "desc", "metadata", "style", "symbol",
         "namedview", "marker", "pattern", "linearGradient", "radialGradient", "image"}


def _collect(el, m, out):
    """el'in altındaki bütün çizgiler, m: el'in ebeveyninden kutu koordinatına dönüşüm."""
    if _hidden(el) or _local(el.tag) in _SKIP:
        return
    m = _mul(m, parse_transform(el.get("transform")))
    for pts, _closed in _element_polys(el):
        q = [_apply(m, x, y) for x, y in pts]
        for a, b in zip(q, q[1:]):
            if a != b:
                out.append((a, b))
    for ch in el:
        _collect(ch, m, out)


def _to_unit(seg_box):
    """Kutu koordinatı (0..100, y aşağı) -> [-1,1]² (y yukarı), düz nokta çifti listesi."""
    h = BOX / 2
    out = []
    for (ax, ay), (bx, by) in seg_box:
        out.append(((ax - h) / h, (h - ay) / h))
        out.append(((bx - h) / h, (h - by) / h))
    return out


def _same(a, b, tol=0.002):
    """İki parça listesi aynı mı (sıra / yön farkı hoş görülür, tol: [-1,1] biriminde)."""
    def items(segs):
        out = []
        for i in range(0, len(segs) - 1, 2):
            p, q = tuple(map(float, segs[i])), tuple(map(float, segs[i + 1]))
            if abs(p[0] - q[0]) + abs(p[1] - q[1]) > 1e-9:
                out.append(min(p, q) + max(p, q))
        return out
    A, B = items(a), items(b)
    if len(A) != len(B):
        return False

    def close(x, y):
        return all(abs(u - v) <= tol for u, v in zip(x, y))
    if all(close(x, y) for x, y in zip(A, B)):
        return True
    return all(close(x, y) for x, y in zip(sorted(A), sorted(B)))


def _src_segs(src):
    """data-src (kodun simgesinin path verisi) -> [-1,1] parçaları."""
    segs = []
    for pts, _c in path_polylines(src):
        segs += list(zip(pts, pts[1:]))
    return _to_unit([(a, b) for a, b in segs if a != b])


def parse(path_or_text):
    """{ad: (parçalar, değiştirilmiş_mi)}"""
    if os.path.exists(path_or_text):
        root = ET.parse(path_or_text).getroot()
    else:
        root = ET.fromstring(path_or_text)
    found = {}

    def walk(el):
        name = el.get("data-icon")
        if name and _local(el.tag) == "g":
            if name in found:
                return
            segs = []
            for ch in el:
                _collect(ch, _ID, segs)
            unit = _to_unit(segs)
            src = el.get("data-src")
            found[name] = (unit, not src or not _same(unit, _src_segs(src)))
            return
        for ch in el:
            walk(ch)
    walk(root)
    return found


# ---------------------------------------------------------------- yazma

def chains(segs, eps=1e-6):
    """Nokta çiftlerini ardışık çoklu çizgilere birleştir (uç uca eklenenler tek path)."""
    out = []
    for i in range(0, len(segs) - 1, 2):
        a, b = segs[i], segs[i + 1]
        if out and abs(out[-1][-1][0] - a[0]) < eps and abs(out[-1][-1][1] - a[1]) < eps:
            out[-1].append(b)
        else:
            out.append([a, b])
    return out


def _fmt(v):
    s = f"{v:.2f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def _path_d(segs):
    h = BOX / 2
    parts = []
    for ch in chains(segs):
        pts = [(x * h + h, h - y * h) for x, y in ch]
        closed = len(pts) > 2 and abs(pts[0][0] - pts[-1][0]) < 1e-3 and \
            abs(pts[0][1] - pts[-1][1]) < 1e-3
        if closed:
            pts = pts[:-1]
        d = "M" + " L".join(f"{_fmt(x)} {_fmt(y)}" for x, y in pts)
        parts.append(d + (" Z" if closed else ""))
    return " ".join(parts)


def _round_segs(segs):
    """Dosyaya yazılan hassasiyete yuvarla (özet, okununca aynı çıksın)."""
    h = BOX / 2
    return [((round(x * h + h, 2) - h) / h, (h - round(h - y * h, 2)) / h) for x, y in segs]


_STROKE_STYLE = (f"fill:none;stroke:#1d2330;stroke-width:{STROKE_SVG};"
                 "stroke-linecap:round;stroke-linejoin:round")


def _icon_group(parent, name, segs, x, y, builtin=True):
    g = ET.SubElement(parent, f"{{{SVG_NS}}}g", {
        "id": "icon-" + name, "data-icon": name,
        f"{{{NS['inkscape']}}}label": name,
        "transform": f"translate({_fmt(x)},{_fmt(y)})",
        "style": _STROKE_STYLE,
    })
    if builtin:
        g.set("data-src", _path_d(segs))
    if segs:
        ET.SubElement(g, f"{{{SVG_NS}}}path", {"d": _path_d(segs)})
    return g


def build(entries, title="BlendCAD simgeleri"):
    """entries: [(ad, etiket, parçalar)] -> SVG metni (bütün set)."""
    rows = max(1, math.ceil(len(entries) / COLS))
    W, H = COLS * CELL_W, rows * CELL_H + 60
    root = ET.Element(f"{{{SVG_NS}}}svg", {
        "width": _fmt(W), "height": _fmt(H), "viewBox": f"0 0 {_fmt(W)} {_fmt(H)}",
        "version": "1.1"})
    ET.SubElement(root, f"{{{SVG_NS}}}title").text = title
    ET.SubElement(root, f"{{{SVG_NS}}}rect", {"x": "0", "y": "0", "width": _fmt(W),
                                              "height": _fmt(H), "fill": "#ffffff"})
    head = ET.SubElement(root, f"{{{SVG_NS}}}text", {
        "x": "14", "y": "34", "font-family": "sans-serif", "font-size": "20", "fill": "#333"})
    head.text = (title + " — her simge kesik çizgili kutunun içindeki 'data-icon' grubunda. "
                 "Kalınlık / renk yok sayılır.")
    grid = ET.SubElement(root, f"{{{SVG_NS}}}g", {
        "id": "grid", f"{{{NS['inkscape']}}}label": "Izgara (kilitli)",
        f"{{{NS['sodipodi']}}}insensitive": "true"})
    icons = ET.SubElement(root, f"{{{SVG_NS}}}g", {
        "id": "icons", f"{{{NS['inkscape']}}}label": "Simgeler",
        f"{{{NS['inkscape']}}}groupmode": "layer"})
    for k, (name, label, segs, builtin) in enumerate(_norm(entries)):
        cx, cy = (k % COLS) * CELL_W, 60 + (k // COLS) * CELL_H
        ET.SubElement(grid, f"{{{SVG_NS}}}rect", {
            "x": _fmt(cx + PAD), "y": _fmt(cy + PAD), "width": _fmt(BOX), "height": _fmt(BOX),
            "fill": "#f4f6fa", "stroke": "#9aa6b8", "stroke-width": "1",
            "stroke-dasharray": "4 3"})
        t = ET.SubElement(grid, f"{{{SVG_NS}}}text", {
            "x": _fmt(cx + CELL_W / 2), "y": _fmt(cy + PAD + BOX + 18), "text-anchor": "middle",
            "font-family": "sans-serif", "font-size": "11", "fill": "#555"})
        t.text = label if label and label != name else name
        if label and label != name:
            t2 = ET.SubElement(grid, f"{{{SVG_NS}}}text", {
                "x": _fmt(cx + CELL_W / 2), "y": _fmt(cy + PAD + BOX + 30),
                "text-anchor": "middle", "font-family": "monospace", "font-size": "9",
                "fill": "#999"})
            t2.text = name
        _icon_group(icons, name, _round_segs(segs), cx + PAD, cy + PAD, builtin)
    ET.indent(root, space=" ")
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode")


def _norm(entries):
    for e in entries:
        if len(e) == 3:
            yield e[0], e[1], e[2], True
        else:
            yield e


def write(path, entries, title="BlendCAD simgeleri"):
    text = build(entries, title)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, path)
    invalidate()


def replace(path, name, segs, builtin=False):
    """Dosyada tek simgeyi değiştir (yoksa sona eklemez: dosya önce yazılmış olmalı)."""
    tree = ET.parse(path)
    root = tree.getroot()
    target = None
    for el in root.iter():
        if el.get("data-icon") == name and _local(el.tag) == "g":
            target = el
            break
    if target is None:
        raise KeyError(name)
    for ch in list(target):
        target.remove(ch)
    segs = _round_segs(segs)
    if builtin:
        target.set("data-src", _path_d(segs))
    elif "data-src" in target.attrib:
        del target.attrib["data-src"]
    if segs:
        ET.SubElement(target, f"{{{SVG_NS}}}path", {"d": _path_d(segs)})
    ET.indent(root, space=" ")
    tmp = path + ".tmp"
    tree.write(tmp, encoding="UTF-8", xml_declaration=True)
    os.replace(tmp, path)
    invalidate()


# ---------------------------------------------------------------- etkin dosya (önbellekli)

_STATE = {"path": None, "mtime": None, "checked": 0.0, "icons": {}, "error": None}
VERSION = [0]            # simgeler değişince artar (çizim önbellekleri için)
CHECK_EVERY = 1.0        # sn: dosya değişti mi diye bakma aralığı


def set_path(path):
    if path != _STATE["path"]:
        _STATE["path"] = path
        invalidate()


def path():
    return _STATE["path"]


def invalidate():
    _STATE["mtime"] = None
    _STATE["checked"] = 0.0
    _STATE["icons"] = {}
    VERSION[0] += 1


def last_error():
    return _STATE["error"]


def _refresh():
    now = time.monotonic()
    if now - _STATE["checked"] < CHECK_EVERY and _STATE["mtime"] is not None:
        return
    _STATE["checked"] = now
    p = _STATE["path"]
    try:
        mt = os.path.getmtime(p) if p else None
    except OSError:
        mt = None
    if mt == _STATE["mtime"]:
        return
    _STATE["mtime"] = mt
    icons = {}
    _STATE["error"] = None
    if mt is not None:
        try:
            icons = {k: v[0] for k, v in parse(p).items() if v[1]}
        except Exception as e:  # bozuk dosya: kod simgeleri
            _STATE["error"] = f"{os.path.basename(p)}: {e}"
            icons = {}
    if icons != _STATE["icons"]:
        _STATE["icons"] = icons
        VERSION[0] += 1


def get(name):
    """Dosyada değiştirilmiş simge (parçalar) ya da None."""
    if not _STATE["path"]:
        return None
    _refresh()
    return _STATE["icons"].get(name)


def overridden(name):
    return get(name) is not None
