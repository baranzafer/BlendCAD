"""GERÇEK Blender: oturum kaydı (v0.54.0) — başlat, hatalı ana yüzey, konsol hatası, bitir;
zip içinde kayıt, geometri ve sahne kopyası olmalı.
    xvfb-run -a python bpy_session_check.py <blendcad'in üst klasörü>"""
import sys, os, zipfile
ROOT = sys.argv[-1]; sys.path.insert(0, ROOT)
import bpy, addon_utils
def _raise(e): raise e
addon_utils.enable("blendcad", default_set=True, handle_error=_raise)
from blendcad import session_rec, ui, core, recorder
C = bpy.context
C.preferences.addons["blendcad"].preferences.background = False
fails=[]
def check(ok,m):
    print(("  ok  " if ok else "  HATA ")+m); ok or fails.append(m)
r = bpy.ops.blendcad.session_rec()
check(session_rec.active(), "kayıt açıldı")
d = session_rec.folder()
# hatalı bir ana yüzey (tek yönlü ağ) → hata + geometri dosyası
cu = bpy.data.curves.new("T", "CURVE"); cu.dimensions = "3D"
for y in (0, 1):
    sp = cu.splines.new("BEZIER"); sp.bezier_points.add(1)
    for bp, co in zip(sp.bezier_points, ((0, y, 0), (1, y, 0))):
        bp.co = co; bp.handle_left_type = bp.handle_right_type = "VECTOR"
ob = bpy.data.objects.new("T", cu); C.scene.collection.objects.link(ob)
ok, msg = ui.apply_surface(C, "segs", [(ob, 0, 0), (ob, 1, 0)], new_body=True, method="NETWORK")
print("   ", ok, msg)
print("bir hata satırı", file=sys.stderr)
recorder.log("seç", "deneme eylemi")
r = bpy.ops.blendcad.session_rec()
check(not session_rec.active(), "kayıt bitti")
z = session_rec._S["zip"]
check(z and z.endswith(".zip") and os.path.isfile(z), f"zip: {z}")
names = zipfile.ZipFile(z).namelist()
print("   ", names)
txt = zipfile.ZipFile(z).read([n for n in names if n.endswith("kayit.txt")][0]).decode()
check("Ana yüzey için en az 4 eğri" in txt or "Ağ" in txt, "yüzey hatası kayıtta")
check("bir hata satırı" in txt, "konsol hatası kayıtta")
check("deneme eylemi" in txt, "BlendCAD günlüğü kayıtta")
check(any("geometri/" in n for n in names), "başarısız girdinin geometrisi")
check(any(n.endswith("sahne.blend") for n in names), "sahne kopyası")
print(txt[:1500])
print("SONUÇ:", "tamam" if not fails else fails)
