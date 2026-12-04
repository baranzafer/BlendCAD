"""Eski adla (Mini CAD) kaydedilmiş dosyalar için uyumluluk (v0.40.0).

Eklentinin kimliği mini_cad → blendcad, sahne ayarları minicad_* → blendcad_* oldu. Eski bir
.blend açılınca sahnelerde kalan minicad_* değerleri (yakalama düğmeleri, hedef obje, ızgara,
yönelim...) yeni ayarlara aktarılır ve eskileri silinir. Modeller (ob.cad) zaten aynı adda.
"""
import bpy
from bpy.app.handlers import persistent

OLD, NEW = "minicad_", "blendcad_"


def migrate_scene(sc):
    """Bir sahnenin eski ayarlarını yenilerine taşır. Taşınan sayı."""
    n = 0
    try:
        keys = [k for k in sc.keys() if k.startswith(OLD)]
    except Exception:
        return 0
    for k in keys:
        new = NEW + k[len(OLD):]
        try:
            if new not in sc.keys():
                sc[new] = sc[k]
                n += 1
            del sc[k]
        except Exception:
            pass
    return n


@persistent
def _on_load(_dummy=None):
    for sc in getattr(bpy.data, "scenes", ()):
        migrate_scene(sc)


def register():
    if _on_load not in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.append(_on_load)


def unregister():
    if _on_load in bpy.app.handlers.load_post:
        bpy.app.handlers.load_post.remove(_on_load)
