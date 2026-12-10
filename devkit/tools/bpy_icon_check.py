"""GERÇEK Blender: simge dosyası + simge düzenleyici (v0.49.0).

Kullanım: python bpy_icon_check.py <blendcad'in üst klasörü>

Dosya oluşturma, gidiş-dönüş (değişmemiş simge = kod simgesi), düzenleyici sahnesi, kaydet,
varsayılana dön, dış düzenleme (Inkscape benzeri path), kalınlık tercihi.
"""
import os
import sys
import tempfile

ROOT = sys.argv[-1]
sys.path.insert(0, ROOT)
import bpy  # noqa: E402
import addon_utils  # noqa: E402

fails = []


def check(ok, msg):
    print(("  ok  " if ok else "  HATA ") + msg)
    if not ok:
        fails.append(msg)


def _raise(e):
    raise e


addon_utils.enable("blendcad", default_set=True, handle_error=_raise)
from blendcad import icon_edit, icon_svg, ribbon_icons  # noqa: E402

C = bpy.context
pr = C.preferences.addons["blendcad"].preferences
tmp = tempfile.mkdtemp()
pr.icon_file = os.path.join(tmp, "icons.svg")
check(icon_svg.path() == pr.icon_file, "tercihteki dosya yolu etkin")
pr.icon_stroke = 0.6
check(abs(ribbon_icons.STROKE - 0.6) < 1e-6, "kalınlık tercihi şeride geçti")
pr.icon_stroke = 0.8

bpy.ops.blendcad.icon_file(action="EXPORT")
check(os.path.exists(pr.icon_file), "simge dosyası yazıldı")
res = icon_svg.parse(pr.icon_file)
check(len(res) >= 140, f"dosyada {len(res)} simge")
check(not [k for k, v in res.items() if v[1]], "değişmemiş simgeler kod simgesi sayılıyor")
check(icon_svg.get("LINE") is None, "LINE dosyada değişmemiş")

home = C.window.scene
n_scenes = len(bpy.data.scenes)
with C.temp_override(window=C.window_manager.windows[0]):
    bpy.ops.blendcad.icon_edit(name="LINE")
sc = C.window.scene
check(sc.get("blendcad_icon_edit") == "LINE", "düzenleyici sahnesi açıldı")
check(sc != home and len(sc.objects) == 2, "boş sahnede sınır + simge eğrisi")
segs, out = icon_edit.scene_segs(sc, C.evaluated_depsgraph_get())
check(len(segs) > 4 and out == 0, f"sahneden okunan simge {len(segs) // 2} parça")
# yeni çizim: bir çapraz + bir Bézier yay
cu = bpy.data.curves.new("x", "CURVE")
cu.dimensions = "3D"
sp = cu.splines.new("POLY")
sp.points.add(1)
sp.points[0].co = (-0.8, -0.8, 0, 1)
sp.points[1].co = (0.8, 0.8, 0, 1)
sp2 = cu.splines.new("BEZIER")
sp2.bezier_points.add(1)
b0, b1 = sp2.bezier_points
b0.co, b0.handle_right = (-0.8, 0.8, 0), (-0.8, 1.2, 0)
b1.co, b1.handle_left = (0.8, 0.8, 0), (0.8, 1.2, 0)
b0.handle_left, b1.handle_right = (-0.8, 0.4, 0), (0.8, 0.4, 0)
ob = bpy.data.objects.new("yeni", cu)
sc.collection.objects.link(ob)
for o in list(sc.objects):
    if o.name.startswith("Simge LINE"):
        bpy.data.objects.remove(o)
far = bpy.data.objects.new("uzak", bpy.data.curves.new("u", "CURVE"))
s3 = far.data.splines.new("POLY")
s3.points.add(1)
s3.points[0].co = (5, 5, 0, 1)
s3.points[1].co = (6, 6, 0, 1)
sc.collection.objects.link(far)
with C.temp_override(window=C.window_manager.windows[0]):
    bpy.ops.blendcad.icon_save()
check(C.window.scene == home, "kaydedince asıl sahneye dönüldü")
check(len(bpy.data.scenes) == n_scenes, "geçici sahne silindi")
new = icon_svg.get("LINE")
check(new is not None and len(new) // 2 > 12, f"LINE artık dosyadan ({len(new or []) // 2} parça)")
xs = [p[0] for p in new or []]
check(xs and min(xs) >= -0.81 and max(xs) <= 0.81, "kutunun dışındaki çizgi alınmadı")
check(bpy.data.objects.get("yeni") is None, "geçici nesneler silindi")

# dış düzenleme: Inkscape benzeri göreli path + dönüşümlü grup
txt = open(pr.icon_file, encoding="utf-8").read()
import re  # noqa: E402
txt2 = re.sub(r'(<g [^>]*data-icon="CIRCLE"[^>]*>).*?(</g>)',
              r'\1<g transform="translate(50 50) scale(2)"><path d="m -20,0 a 20 20 0 1 0 40,0 '
              r'h -40 z"/></g>\2', txt, count=1, flags=re.S)
check(txt2 != txt, "CIRCLE grubu dışarıdan değiştirildi")
open(pr.icon_file, "w", encoding="utf-8").write(txt2)
icon_svg.invalidate()
c = icon_svg.get("CIRCLE")
check(c is not None, "dışarıdan değişen simge okundu")
if c:
    xs = [p[0] for p in c]
    check(abs(min(xs) + 0.8) < 0.02 and abs(max(xs) - 0.8) < 0.02, "dönüşüm + yay doğru ölçekte")

bpy.ops.blendcad.icon_reset(name="LINE")
check(icon_svg.get("LINE") is None, "varsayılana dön: LINE yine kod simgesi")
check(icon_svg.get("CIRCLE") is not None, "diğer değişiklik korunuyor")
bpy.ops.blendcad.icon_file(action="EXPORT")
check(icon_svg.get("CIRCLE") is not None, "dosyayı yenile: kullanıcı simgesi korundu")
bpy.ops.blendcad.icon_file(action="RESET")
check(icon_svg.get("CIRCLE") is None, "sıfırla: hepsi varsayılan")

# vazgeç
with C.temp_override(window=C.window_manager.windows[0]):
    bpy.ops.blendcad.icon_edit(name="ARC3")
    bpy.ops.blendcad.icon_cancel()
check(C.window.scene == home and icon_svg.get("ARC3") is None, "vazgeç: değişiklik yok")

addon_utils.disable("blendcad")
print("SONUÇ:", "tamam" if not fails else f"{len(fails)} hata")
sys.exit(1 if fails else 0)
