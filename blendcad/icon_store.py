"""Kullanıcı simgeleri (v0.50.0): Blender içinde düzenlenen simgelerin kaydı.

v0.49.0'daki SVG dosyası kaldırıldı (Illustrator gibi programlar grup dönüşümlerini ve data-*
işaretlerini değiştirip bütün seti bozuyordu). Artık yalnızca değiştirilen simgeler, düz bir
JSON dosyasında tutulur; değişmeyenler her zaman koddan gelir.

Bir simge, çizgi katmanlarından oluşur:
    {"strokes": [{"segs": [[x0, y0, x1, y1], ...], "color": null | [r, g, b], "width": 1.0}]}
segs [-1,1]² içinde (y yukarı); color null = şeridin simge rengi (duruma göre açık / sönük /
seçili), width = kalınlık çarpanı (tercihlerdeki genel kalınlığın üstüne).

bpy / gpu kullanmaz.
"""

import json
import os
import time

FORMAT = 1
_STATE = {"path": None, "mtime": None, "checked": 0.0, "icons": {}, "error": None}
VERSION = [0]            # simgeler değişince artar (çizim önbellekleri için)
CHECK_EVERY = 1.0


def _clean_stroke(st):
    segs = []
    for s in st.get("segs") or ():
        if len(s) == 4:
            a = [float(v) for v in s]
            if abs(a[0] - a[2]) + abs(a[1] - a[3]) > 1e-9:
                segs.append(a)
    col = st.get("color")
    if col is not None:
        col = [max(0.0, min(1.0, float(c))) for c in list(col)[:3]]
        if len(col) != 3:
            col = None
    w = float(st.get("width", 1.0) or 1.0)
    return {"segs": segs, "color": col, "width": max(0.2, min(4.0, w))}


def clean(icon):
    """Geçerli simge sözlüğü ya da None (boş simge kaydedilmez)."""
    strokes = [_clean_stroke(st) for st in (icon or {}).get("strokes") or ()]
    strokes = [st for st in strokes if st["segs"]]
    return {"strokes": strokes} if strokes else None


def load(path):
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    out = {}
    for name, icon in (data.get("icons") or {}).items():
        c = clean(icon)
        if c is not None:
            out[str(name)] = c
    return out


def save(path, icons):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    data = {"format": FORMAT, "program": "BlendCAD",
            "icons": {k: icons[k] for k in sorted(icons)}}
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    if os.path.exists(path):
        try:
            os.replace(path, path + ".bak")       # bir önceki hali yedek
        except OSError:
            pass
    os.replace(tmp, path)
    invalidate()


# ---------------------------------------------------------------- etkin dosya (önbellekli)

def set_path(path):
    if path != _STATE["path"]:
        _STATE["path"] = path
        invalidate()


def path():
    return _STATE["path"]


def last_error():
    return _STATE["error"]


def invalidate():
    _STATE["mtime"] = None
    _STATE["checked"] = 0.0
    VERSION[0] += 1


def _refresh():
    now = time.monotonic()
    if _STATE["mtime"] is not None and now - _STATE["checked"] < CHECK_EVERY:
        return
    _STATE["checked"] = now
    p = _STATE["path"]
    try:
        mt = os.path.getmtime(p) if p else -1.0
    except OSError:
        mt = -1.0
    if mt == _STATE["mtime"]:
        return
    _STATE["mtime"] = mt
    _STATE["error"] = None
    icons = {}
    if mt >= 0:
        try:
            icons = load(p)
        except Exception as e:  # bozuk dosya: kod simgeleri kullanılır
            _STATE["error"] = f"{os.path.basename(p)} okunamadı: {e}"
    if icons != _STATE["icons"]:
        _STATE["icons"] = icons
        VERSION[0] += 1


def all_icons():
    if not _STATE["path"]:
        return {}
    _refresh()
    return dict(_STATE["icons"])


def get(name):
    """Kullanıcının simgesi (sözlük) ya da None."""
    if not _STATE["path"]:
        return None
    _refresh()
    return _STATE["icons"].get(name)


def put(name, icon):
    """Simgeyi kaydet (None / boş: kullanıcı simgesini sil, koddakine dön)."""
    icons = all_icons()
    c = clean(icon)
    if c is None:
        icons.pop(name, None)
    else:
        icons[name] = c
    save(_STATE["path"], icons)
    _refresh()


def remove(name):
    put(name, None)


def reset_all():
    save(_STATE["path"], {})
    _refresh()


def flat(icon):
    """Simgenin bütün çizgileri, nokta çiftleri listesi (eski icon_lines biçimi)."""
    out = []
    for st in icon["strokes"]:
        for x0, y0, x1, y1 in st["segs"]:
            out += [(x0, y0), (x1, y1)]
    return out


def from_pairs(segs, color=None, width=1.0):
    """Nokta çiftleri -> tek katmanlı simge."""
    out = []
    for i in range(0, len(segs) - 1, 2):
        (a, b), (c, d) = segs[i], segs[i + 1]
        out.append([a, b, c, d])
    return {"strokes": [{"segs": out, "color": color, "width": width}]}
