# v0.49.0: simge dosyası (SVG, bütün set tek dosyada) ve pürüzsüz simge maskesi — Blender'sız
# Gidiş-dönüş: kodun simgeleri yazılıp okununca "değişmemiş" sayılır; path komutları (göreli,
# H/V, C/S/Q/T, A, bitişik yay bayrakları), dönüşümler, şekil öğeleri doğru okunur; tek simge
# değiştirme / varsayılana dönme; maske kalınlığı ve kenar yumuşatması.
import sys, types, importlib, os, tempfile, math
pkg = types.ModuleType("blendcad"); pkg.__path__ = ["/home/claude/blendcad"]; sys.modules["blendcad"] = pkg
sv = importlib.import_module("blendcad.icon_svg")
ri = importlib.import_module("blendcad.ribbon_icons")
rs = importlib.import_module("blendcad.icon_raster")
fails = 0
def check(ok, msg):
    global fails
    print(("  ok  " if ok else "  HATA ") + msg)
    if not ok: fails += 1


# 3B / araç simgeleri (palette'siz, gpu gerektirmeyen kısım)
names = [n for n, _l in ri.catalog() if ri._icon(n) is not None]
check(len(names) > 60, f"{len(names)} kod simgesi")
ent = [(n, n.title(), ri._icon(n)) for n in names]
d = tempfile.mkdtemp()
path = os.path.join(d, "icons.svg")
sv.write(path, ent)
res = sv.parse(path)
check(set(res) == set(names), "bütün simgeler dosyada")
check(not [k for k, v in res.items() if v[1]], "değişmemiş simgeler değişmiş sayılmıyor")
sv.set_path(path)
check(sv.get(names[0]) is None, "değişmemiş simge kod simgesine bırakılır")

# path ayrıştırıcı
pl = sv.path_polylines("M10 10 h20 v20 H10 z")
check(len(pl) == 1 and pl[0][1] and pl[0][0][-1] == (10.0, 10.0), "H/V/Z kapalı kare")
pl = sv.path_polylines("m0,0 l10,0 10,10")
check(pl[0][0][-1] == (20.0, 10.0), "göreli örtük L")
pl = sv.path_polylines("M0 0 C0 10 10 10 10 0 S20 -10 20 0")
check(abs(pl[0][0][-1][0] - 20) < 1e-9 and len(pl[0][0]) == 1 + 2 * sv.CURVE_STEPS, "C + S")
pl = sv.path_polylines("M0 0 Q5 10 10 0 T20 0")
check(abs(pl[0][0][-1][0] - 20) < 1e-9, "Q + T")
pl = sv.path_polylines("M0 50 a50 50 0 1 1 100 0 a50 50 0 01-100 0")
ys = [p[1] for p in pl[0][0]]
check(abs(min(ys)) < 0.5 and abs(max(ys) - 100) < 0.5, "yaylar + bitişik bayrak '01'")
pl = sv.path_polylines("M1e1,2.5e0L-3.5.5")
check(pl[0][0] == [(10.0, 2.5), (-3.5, 0.5)], "üslü ve bitişik sayılar")

# dönüşüm + öğeler, tek simge değiştirme
txt = open(path, encoding="utf-8").read()
import re
new = ('<g transform="rotate(90 50 50)"><line x1="10" y1="50" x2="90" y2="50"/></g>'
       '<rect x="25" y="25" width="50" height="50" transform="matrix(1 0 0 1 0 0)"/>'
       '<circle cx="50" cy="50" r="10" style="display:none"/>')
n0 = names[0]
txt = re.sub(r'(<g [^>]*data-icon="%s"[^>]*>).*?(</g>)' % n0, r'\1' + new + r"\2", txt, count=1,
             flags=re.S)
open(path, "w", encoding="utf-8").write(txt)
sv.invalidate()
g = sv.get(n0)
check(g is not None and len(g) == 2 * (1 + 4), "döndürülmüş çizgi + dikdörtgen, gizli daire yok")
check(abs(g[0][0]) < 1e-9 and abs(abs(g[0][1]) - 0.8) < 1e-9, "rotate(90 50 50) doğru")
sv.replace(path, n0, ri._icon(n0), builtin=True)
check(sv.get(n0) is None, "varsayılana dönünce yine kod simgesi")
sv.replace(path, names[1], [(-1, -1), (1, 1)])
check(sv.get(names[1]) == [(-1.0, -1.0), (1.0, 1.0)], "tek simge değiştirildi")
try:
    sv.replace(path, "YOK_BOYLE", [])
    check(False, "olmayan simge hata vermeli")
except KeyError:
    check(True, "olmayan simge KeyError")
open(path, "w").write("<svg><g data-icon=")
sv.invalidate()
check(sv.get(names[1]) is None and sv.last_error(), "bozuk dosya: kod simgeleri + hata iletisi")

# maske: yatay çizgi, kalınlık ve yumuşak kenar
N, a = rs.mask([(-1, 0), (1, 0)], 10.0, 2.0)
col = a[:, N // 2]
check(abs(col.sum() - 2.0) < 0.05, f"çizgi kesiti kalınlığa eşit ({col.sum():.3f})")
N, a = rs.mask([(-1, -0.37), (1, 0.41)], 10.0, 1.2)
vals = set(round(float(v), 2) for v in a.ravel())
check(len(vals) > 5, "eğik çizgide ara tonlar var (kenar yumuşatma)")
N2, a2 = rs.mask([(-1, 0), (1, 0)], 10.0, 2.0 * 0.8)
check(abs(a2[:, N2 // 2].sum() - 1.6) < 0.05, "kalınlık çarpanı 0.8 -> %20 ince")
print("SONUÇ:", "tamam" if not fails else f"{fails} hata")
sys.exit(1 if fails else 0)
