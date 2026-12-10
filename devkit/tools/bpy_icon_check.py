"""GERÇEK Blender: simge düzenleyici (v0.50.0).

Kullanım: python bpy_icon_check.py <blendcad'in üst klasörü> [önizleme.png]

Düzenleyici sahnesi ve katmanlar, araç çubuğu eylemleri (kalınlık, renk, çizgi ekle,
varsayılan), Kaydet (düzenleyici açık kalır, şerit simgesi hemen değişir), Kaydet ve çık,
Vazgeç, boş simge, varsayılana dön, görünüm ayarlarının geri gelmesi. PNG verilirse
düzenleyici araç çubuğu + önizleme kartı ekran dışında çizilir.
"""
import os
import sys
import tempfile

PNG = sys.argv[-1] if sys.argv[-1].endswith(".png") else None
ROOT = sys.argv[-2] if PNG else sys.argv[-1]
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


from blendcad import icon_edit as ie  # noqa: E402
ie.PATH_OVERRIDE[0] = os.path.join(tempfile.mkdtemp(), "icons.json")
addon_utils.enable("blendcad", default_set=True, handle_error=_raise)
from blendcad import icon_edit, icon_raster, icon_store, ribbon_icons  # noqa: E402
icon_edit.PATH_OVERRIDE[0] = ie.PATH_OVERRIDE[0]
icon_edit.sync_prefs()

C = bpy.context
pr = C.preferences.addons["blendcad"].preferences
pr.icon_stroke = 0.6
check(abs(ribbon_icons.STROKE - 0.6) < 1e-6, "genel kalınlık şeride geçti")
pr.icon_stroke = 0.8
win = C.window_manager.windows[0]


def op(opname, **kw):
    with C.temp_override(window=win):
        getattr(bpy.ops.blendcad, opname)(**kw)


home = C.window.scene
n_scenes = len(bpy.data.scenes)
op("icon_edit", name="LINE")
sc = C.window.scene
check(sc.get("blendcad_icon_edit") == "LINE", "düzenleyici sahnesi açıldı")
obs = [o for o in sc.objects]
check(len(obs) == 1 and obs[0].type == "CURVE", "simge tek eğri katmanı")
check(obs[0].data.bevel_depth == 0, "eğri görünümde yalın çizgi (kalınlık gösterilmiyor)")
items = icon_edit._bar_items(sc)
ids = [it[1] for it in items if it[0] == "btn"]
check(ids[:3] == ["save", "save_exit", "cancel"], "araç çubuğunda Kaydet / Kaydet ve çık / Vazgeç")

with C.temp_override(window=win):
    icon_edit.act(C, "add")
check(len(sc.objects) == 2, "+ Çizgi: yeni katman")
new = [o for o in sc.objects if o.select_get()]
check(len(new) == 1, "yeni katman seçili")
with C.temp_override(window=win):
    icon_edit.act(C, "color", 1)
    icon_edit.act(C, "w+")
    icon_edit.act(C, "w+")
st = new[0].blendcad_icon
check(st.use_color and abs(st.width - 1.2) < 1e-6, "renk ve kalınlık yalnız seçili katmanda")
check(not obs[0].blendcad_icon.use_color, "seçili olmayan katman değişmedi")
check(new[0].data.bevel_depth == 0 and tuple(new[0].color) == tuple(obs[0].color),
      "renk ve kalınlık görünümde gösterilmiyor (yalnız önizleme kartında)")
old_ver = icon_store.VERSION[0]
with C.temp_override(window=win):
    msg = icon_edit.act(C, "save")
check(C.window.scene == sc, "Kaydet: düzenleyici açık kalır")
ic = icon_store.get("LINE")
check(ic is not None and len(ic["strokes"]) == 2, f"kaydedildi: {msg}")
check(ic and ic["strokes"][1]["color"] is not None and abs(ic["strokes"][1]["width"] - 1.2) < 1e-6,
      "renk / kalınlık kayıtta")
check(icon_store.VERSION[0] > old_ver, "şerit önbelleği yenilendi (hemen görünür)")
lay = ribbon_icons.icon_layers("LINE")
check(len(lay) == 2 and lay[1][1] is not None, "şerit simgesi yeni katmanları kullanıyor")

with C.temp_override(window=win):
    icon_edit.act(C, "default")
check(len(sc.objects) == 1, "Varsayılan: kodun çizimi yüklendi")
with C.temp_override(window=win):
    icon_edit.act(C, "save_exit")
check(C.window.scene == home and len(bpy.data.scenes) == n_scenes, "Kaydet ve çık: geri dönüldü")
check(icon_store.get("LINE") is None, "varsayılanla aynı simge kaydı silindi (koddan)")
sh = [a.spaces.active.shading for a in C.screen.areas if a.type == "VIEW_3D"]
check(not sh or sh[0].color_type != "OBJECT" or sh[0].background_type != "VIEWPORT",
      "görünüm ayarları geri geldi")

# boş simge, Vazgeç
op("icon_edit", name="ARC3")
sc = C.window.scene
for o in list(sc.objects):
    bpy.data.objects.remove(o)
with C.temp_override(window=win):
    msg = icon_edit.act(C, "save")
check(icon_store.get("ARC3") is None and "boş" in msg, "boş simge kaydedilmedi")
with C.temp_override(window=win):
    icon_edit.act(C, "cancel")
check(C.window.scene == home, "Vazgeç: geri dönüldü")

# kaydedip sonra varsayılana dön
op("icon_edit", name="CIRCLE")
with C.temp_override(window=win):
    icon_edit.act(C, "w+")
    icon_edit.act(C, "save_exit")
check(icon_store.get("CIRCLE") is not None, "CIRCLE kalınlaştırılıp kaydedildi")
op("icon_reset", name="CIRCLE")
check(icon_store.get("CIRCLE") is None, "varsayılan simgeye dön")

if PNG:
    import gpu
    import numpy as np
    from mathutils import Matrix
    from PIL import Image
    op("icon_edit", name="ARC3")
    sc = C.window.scene
    with C.temp_override(window=win):
        icon_edit.act(C, "add")
        icon_edit.act(C, "color", 1)
        icon_edit.act(C, "w+")
    icon_edit._refresh_preview(sc, C.evaluated_depsgraph_get())
    W, H = 1100, 380

    class R:
        width, height, x, y = W, H, 0, 0

        def as_pointer(self):
            return 1

    class Ctx:
        def __getattr__(self, n):
            return getattr(bpy.context, n)
    ctx = Ctx()
    ctx.__dict__.update(region=R(), scene=sc)

    class FB:
        def __getattr__(self, n):
            return ctx if n == "context" else getattr(bpy, n)
    real = icon_edit.bpy
    icon_edit.bpy = FB()
    gpu.init()
    off = gpu.types.GPUOffScreen(W, H)
    with off.bind():
        fb = gpu.state.active_framebuffer_get()
        fb.clear(color=(0.135, 0.135, 0.145, 1))
        gpu.matrix.load_matrix(Matrix.Identity(4))
        M = Matrix.Identity(4)
        M[0][0], M[1][1], M[0][3], M[1][3] = 2 / W, 2 / H, -1, -1
        gpu.matrix.load_projection_matrix(M)
        icon_edit._STATE["hover"] = ("btn", "save")
        icon_edit._draw_overlay()
        buf = fb.read_color(0, 0, W, H, 4, 0, "UBYTE")
    icon_edit.bpy = real
    a = np.array(buf.to_list(), dtype=np.uint8).reshape(H, W, 4)[::-1]
    Image.fromarray(a[..., :3]).save(PNG)
    check(len(icon_edit._STATE["bar"]) == 1 and len(icon_edit._STATE["bar"][0][1]) > 10,
          "araç çubuğu tıklama alanları kaydedildi")
    with C.temp_override(window=win):
        icon_edit.act(C, "cancel")

addon_utils.disable("blendcad")
print("SONUÇ:", "tamam" if not fails else f"{len(fails)} hata")
sys.exit(1 if fails else 0)
