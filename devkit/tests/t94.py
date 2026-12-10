# v0.50.0: kullanıcı simgeleri (icon_store, JSON) ve renkli / kalın katmanlı pürüzsüz maske
# — Blender'sız. Kayıt / okuma / temizleme, değişince yeniden okuma, bozuk dosya, yedek;
# icon_lines / icon_layers kullanıcı simgesini görür; maske kalınlığı, renk katmanı.
import sys, types, importlib, os, tempfile, json, time
pkg = types.ModuleType("blendcad"); pkg.__path__ = ["/home/claude/blendcad"]; sys.modules["blendcad"] = pkg
st = importlib.import_module("blendcad.icon_store")
ri = importlib.import_module("blendcad.ribbon_icons")
rs = importlib.import_module("blendcad.icon_raster")
fails = 0
def check(ok, msg):
    global fails
    print(("  ok  " if ok else "  HATA ") + msg)
    if not ok: fails += 1


d = tempfile.mkdtemp()
path = os.path.join(d, "icons.json")
st.set_path(path)
check(st.get("LINE") is None and st.last_error() is None, "dosya yokken kod simgeleri, hata yok")
name = next(n for n, _l in ri.catalog() if ri._icon(n) is not None)
base = ri.builtin_lines(name)
check(ri.icon_lines(name) == base, "değişmemiş simge koddan")
v0 = st.VERSION[0]
st.put(name, {"strokes": [
    {"segs": [[-0.8, 0, 0.8, 0], [0, 0, 0, 0]], "color": None, "width": 1.0},
    {"segs": [[0, -0.8, 0, 0.8]], "color": [0.97, 0.66, 0.22], "width": 2.0}]})
check(st.VERSION[0] > v0, "kaydedince sürüm arttı (önbellekler yenilenir)")
check(ri.icon_lines(name) == [(-0.8, 0.0), (0.8, 0.0), (0.0, -0.8), (0.0, 0.8)],
      "icon_lines kullanıcı simgesi (sıfır uzunluklu parça atıldı)")
lay = ri.icon_layers(name)
check(len(lay) == 2 and lay[1][1] == [0.97, 0.66, 0.22] and lay[1][2] == 2.0,
      "icon_layers renk ve kalınlığı taşıyor")
data = json.load(open(path, encoding="utf-8"))
check(data["format"] == 1 and name in data["icons"], "JSON biçimi")
st.put("BOS", {"strokes": [{"segs": []}]})
check(st.get("BOS") is None, "boş simge kaydedilmez")
st.put(name, None)
check(st.get(name) is None and ri.icon_lines(name) == base, "silince koda döner")
check(os.path.exists(path + ".bak"), "önceki hal yedeklendi")
# dışarıdan değişince (mtime) yeniden okunur
time.sleep(0.05)
json.dump({"format": 1, "icons": {name: {"strokes": [{"segs": [[-1, -1, 1, 1]]}]}}},
          open(path, "w"))
os.utime(path, (time.time() + 5, time.time() + 5))
st._STATE["checked"] = 0.0
check(st.get(name) == {"strokes": [{"segs": [[-1.0, -1.0, 1.0, 1.0]], "color": None,
                                    "width": 1.0}]}, "dosya değişince yeniden okundu")
open(path, "w").write("{bozuk")
os.utime(path, (time.time() + 10, time.time() + 10))
st._STATE["checked"] = 0.0
check(st.get(name) is None and st.last_error(), "bozuk dosya: kod simgeleri + hata iletisi")
check(ri.icon_lines(name) == base, "bozuk dosyada simgeler kaybolmuyor")
st.reset_all()
check(st.all_icons() == {}, "hepsini sıfırla")

# maske ve katmanlar
N, a = rs.mask([(-1, 0), (1, 0)], 10.0, 2.0)
check(abs(a[:, N // 2].sum() - 2.0) < 0.05, "çizgi kesiti kalınlığa eşit")
N, a = rs.mask([(-1, -0.37), (1, 0.41)], 10.0, 1.2)
check(len(set(round(float(v), 2) for v in a.ravel())) > 5, "kenar yumuşatma (ara tonlar)")
N, b, c = rs.compose([([(-1, 0), (1, 0)], None, 1.0), ([(0, -1), (0, 1)], (1, 0, 0), 2.0)],
                     10.0, 1.5)
check(c is not None and abs(c[:, :, 3][N // 2 + 5].sum() - 3.0) < 0.1,
      "renkli katman kendi kalınlığında (2×)")
check(abs(c[N // 2 + 5, N // 2, 0] - 1.0) < 1e-6 and c[N // 2 + 5, N // 2, 1] < 1e-6,
      "renkli katman rengi doğru")
check(abs(b[:, N // 2 - 5].sum() - 1.5) < 0.05, "taban katman genel kalınlıkta")
N, b, c = rs.compose([([(-1, 0), (1, 0)], None, 1.0)], 10.0, 1.5)
check(c is None, "renksiz simgede renkli doku yok")
print("SONUÇ:", "tamam" if not fails else f"{fails} hata")
sys.exit(1 if fails else 0)
