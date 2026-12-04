# v0.40.0: Mini CAD → BlendCAD adı: eski dosyaların sahne ayarları ve eski çekirdek klasörü
exec(open("t42.py").read().split("def tang():")[0])
import os, tempfile, importlib

def check(cond, msg):
    print(("  tamam  " if cond else "  HATA   ") + msg)
    if not cond:
        raise SystemExit(1)

print("A) Eski sahne ayarları (minicad_*) yeni adlara (blendcad_*) taşınır")
compat = importlib.import_module("blendcad.compat")
class Sc(dict):
    pass
sc = Sc(minicad_grid_snap=0, minicad_snap_radius=30, minicad_orient=2, blendcad_look_at=1,
        minicad_look_at=0, other=5)
n = compat.migrate_scene(sc)
check(n == 3, f"3 ayar taşındı ({n})")
check(sc["blendcad_grid_snap"] == 0 and sc["blendcad_snap_radius"] == 30 and sc["blendcad_orient"] == 2,
      "değerler korundu")
check(sc["blendcad_look_at"] == 1, "yeni ayar varsa üzerine yazılmaz")
check(not any(k.startswith("minicad_") for k in sc) and sc["other"] == 5, "eskiler silindi, diğerleri yerinde")
check(compat.migrate_scene(sc) == 0, "ikinci kez: değişiklik yok")

print("B) Eski adla indirilmiş OpenCASCADE klasörü bulunur (yeniden indirilmez)")
import types as _t
kernel = _t.ModuleType("blendcad.kernel_real"); kernel.__package__ = "blendcad"
exec(compile(open("/home/claude/blendcad/kernel.py").read(), "kernel.py", "exec"), kernel.__dict__)
root = tempfile.mkdtemp()
new = os.path.join(root, "user_default", "blendcad", kernel.SITE_NAME)
old = os.path.join(root, "user_default", "mini_cad", kernel.SITE_NAME)
kernel._ext_dir = lambda name, create=False: new
check(kernel.site_dir() == new, "eski klasör yokken yeni klasör")
os.makedirs(old)
check(kernel.site_dir() == old, "yeni klasör yok, eski var: eskisi kullanılır")
check(kernel.site_dir(create=True) == new, "yeni kurulum yeni klasöre")
os.makedirs(new)
check(kernel.site_dir() == new, "yeni klasör varsa o")
new2 = os.path.join(root, "scripts", "blendcad_" + kernel.SITE_NAME)
old2 = os.path.join(root, "scripts", "mini_cad_" + kernel.SITE_NAME)
os.makedirs(old2)
kernel._ext_dir = lambda name, create=False: new2
check(kernel.site_dir() == old2, "eski Blender (scripts/) yolu da")
print("SONUÇ: t85 tamam")
