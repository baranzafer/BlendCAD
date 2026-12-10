"""BlendCAD şerit verisini (ribbon_data) Surface Mesh tarzı panelin bölüm/satır tablosuna çevirir.

bpy kullanmaz; yalnızca `p` (bcui_props) okunur. Satır türleri motor.py'de çizilir:
  ("tabs", (etiket, eylem, durum)...)      sekme düğmeleri (küçük yazı)
  ("icons", öğe, öğe, öğe)                 üç büyük simge düğmesi; öğe bir sözlük
  ("texts", (etiket, eylem, durum)...)     yazılı düğmeler
  ("check", özellik, ETİKET)               onay kutusu
  ("para", metin, stil)                    sarılan açıklama satırı (stil: desc / step / key)
"""

from . import ribbon_data as rd

TAB_SHORT = {
    "SKETCH": "ESKİZ", "MODIFY": "DEĞİŞTİR", "CONSTRAIN": "KISIT", "SURFACE": "YÜZEY",
    "SOLID": "KATI", "HOLE": "DELİK", "TOOLS": "ARAÇLAR",
}
TAB_ROWS = (("SKETCH", "MODIFY", "CONSTRAIN"), ("SURFACE", "SOLID", "HOLE", "TOOLS"))
PER_ROW = 3


def tr_upper(s):
    """Türkçe büyük harf (i → İ, ı → I)."""
    return s.replace("i", "İ").replace("ı", "I").upper()


def tab_items():
    return [(tid, lbl, lbl + " sekmesi") for tid, lbl, _g in rd.TABS]


def _tab(tid):
    for t, lbl, groups in rd.TABS:
        if t == tid:
            return lbl, groups
    return rd.TABS[0][1], rd.TABS[0][2]


def toggles():
    """Aç / kapa düğmeleri: (id, özellik adı, düğme)."""
    out = []
    for b in rd.all_buttons():
        if b["toggle"]:
            out.append((b["id"], prop_name(b["id"]), b))
    return out


def prop_name(ident):
    return "t_" + ident.lower()


def find(ident):
    return rd.find(ident)


def button_of(ident):
    """Bir alt türün (ya da düğmenin kendisinin) ana düğmesi."""
    for b in rd.all_buttons():
        if b["id"] == ident or any(v["id"] == ident for v in b["variants"]):
            return b
    return None


def variant_ids(bid):
    b = None
    for x in rd.all_buttons():
        if x["id"] == bid:
            b = x
            break
    if b is None:
        return ()
    return tuple(v["id"] for v in b["variants"])


def _choices(p):
    out = {}
    for pair in (p.variants or "").split(";"):
        k, _, v = pair.partition("=")
        if k and v:
            out[k] = v
    return out


def chosen(p, b):
    """Düğmenin seçili alt türü (yoksa ilk tür); tür yoksa düğmenin kendisi."""
    if not b["variants"]:
        return b
    want = _choices(p).get(b["id"])
    for v in b["variants"]:
        if v["id"] == want:
            return v
    return b["variants"][0]


def set_choice(p, bid, vid):
    c = _choices(p)
    c[bid] = vid
    p.variants = ";".join(f"{k}={v}" for k, v in sorted(c.items()))


def resolve(p, ident):
    """Bir düğmeye basılınca etkin olacak araç: türlü düğmede seçili tür."""
    for b in rd.all_buttons():
        if b["id"] == ident:
            return chosen(p, b)["id"] if b["variants"] else ident
    return ident


def tooltip(ident):
    x = find(ident)
    if x is None:
        return ""
    head = x["title"] + (f"   [{x['key']}]" if x.get("key") else "")
    lines = [head, x["desc"]]
    for k, st in enumerate(x.get("steps") or (), 1):
        lines.append(f"{k}. {st}")
    if x.get("status") == rd.PLANNED:
        lines.append("Planlanan özellik — henüz BlendCAD'de yok.")
    return "\n".join(lines)


def signature(p):
    return (p.tab, p.active_tool, p.variants)


def _item(p, b):
    c = chosen(p, b)
    return {
        "action": f"tool:{b['id']}",
        "icon": c["icon"],
        "state": f"tool:{b['id']}",
        "dim": c.get("status") == rd.PLANNED or b.get("status") == rd.PLANNED,
        "flyout": b["id"] if b["variants"] else None,
    }


def panel(p):
    """[(anahtar, başlık, satırlar)]: sekmeler, etkin araç kartı, etkin sekmenin grupları."""
    secs = []
    tab_rows = []
    for row in TAB_ROWS:
        tab_rows.append(("tabs",) + tuple(
            (TAB_SHORT[t], f"enum:tab:{t}", f"enum:tab:{t}") for t in row))
    secs.append(("_tabs", None, tab_rows))

    act = find(p.active_tool) if p.active_tool else None
    if act is not None:
        rows = [("para", act["desc"], "desc")]
        for k, st in enumerate(act.get("steps") or (), 1):
            rows.append(("para", f"{k}. {st}", "step"))
        if act.get("key"):
            rows.append(("para", f"Kısayol: {act['key']}", "key"))
        if act.get("status") == rd.PLANNED:
            rows.append(("para", "Planlanan özellik — henüz BlendCAD'de yok.", "key"))
        rows.append(("texts", ("ARACI BIRAK", f"tool:{p.active_tool}", "")))
        secs.append(("_card", tr_upper(act["title"]), rows))

    _lbl, groups = _tab(p.tab)
    for gname, btns in groups:
        rows = []
        big = [b for b in btns if not b["small"]]
        checks = [b for b in btns if b["small"] and b["toggle"]]
        smalls = [b for b in btns if b["small"] and not b["toggle"]]
        for i in range(0, len(big), PER_ROW):
            chunk = [_item(p, b) for b in big[i:i + PER_ROW]]
            chunk += [None] * (PER_ROW - len(chunk))
            rows.append(("icons",) + tuple(chunk))
        for i in range(0, len(smalls), PER_ROW):
            rows.append(("texts",) + tuple(
                (tr_upper(b["short"]), f"tool:{b['id']}", f"tool:{b['id']}")
                for b in smalls[i:i + PER_ROW]))
        for b in checks:
            rows.append(("check", prop_name(b["id"]), tr_upper(b["short"])
                         + (f"  ({b['key']})" if b.get("key") else ""), b["id"]))
        secs.append((f"{p.tab}/{gname}", tr_upper(gname), rows))
    return secs
