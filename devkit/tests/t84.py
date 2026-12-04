# v0.38.0: tutamaç türleri (Serbest / Hizalı / Otomatik / Vektör, Serbest ⇄ Hizalı),
# pivot yönelimleri (Global / Yerel / Normal / Görünüm / 3B imleç / Çizim düzlemi) ve Kes aracı
exec(open("t83.py").read().split('print("A)')[0])
from blendcad import handles as hd
from blendcad import drawmath as dmx
from blendcad import sketchmath as sm
import math

def co(si, i):
    return np.asarray(cu.splines[si].bezier_points[i].co, dtype=float)

def finish():
    if op.tool == "SELECT":
        op._set_tool(ctx, "LINE")          # Seç aracında tuşlar Blender'a gider
    key("RET", ctrl=True); op.dirty = True

def px(p):
    return (p[0] * 50 + 500, p[1] * 50 + 500)

def unit(v):
    v = np.asarray(v, dtype=float); return v / np.linalg.norm(v)

def drag_px(a, b, shift=False):
    press_px("MOUSEMOVE", *a, val="NOTHING")
    press_px("LEFTMOUSE", *a)
    press_px("MOUSEMOVE", (a[0] + b[0]) / 2, (a[1] + b[1]) / 2, val="NOTHING", shift=shift)
    press_px("MOUSEMOVE", *b, val="NOTHING", shift=shift)
    press_px("LEFTMOUSE", *b, val="RELEASE", shift=shift)

ctx.scene.blendcad_snap_points = ctx.scene.blendcad_snap_edges = True
ctx.scene.blendcad_snap_guides = False; ctx.scene.blendcad_grid_snap = False
op.grid_on = False

print("A) Tutamaç türleri")
reset()
line((0, 0), (2, 0), (2, 2))
st = op.sketch[0]
check(len(st["segs"]) == 2 and all(sg["kind"] == "line" for sg in st["segs"]), "iki doğru")
op._set_tool(ctx, "SELECT")
op.msel = [("pt", 0, 1, 0)]
check(op._ht_nodes() == [(0, 1)], "seçili düğüm")
check(hd.node_type(op.sketch[0]["segs"], False, 1) == "VECTOR", "doğru köşesi: Vektör")
op._set_handles(ctx, "AUTO")
s0, s1 = op.sketch[0]["segs"]
check(s0["kind"] == "curve" and s1["kind"] == "curve" and s0["h3"] == "AUTO" and s1["h0"] == "AUTO",
      "Otomatik: iki parça eğri oldu")
check(s0["h0"] == "VECTOR" and np.allclose(s0["p"][1], (2 / 3, 0, 0)), "diğer uçlar Vektör kaldı")
d_ = unit(np.asarray(s1["p"][1]) - np.asarray(s0["p"][2]))
check(np.allclose(d_, unit((1, 1, 0))), f"otomatik tutamaçlar köşeyi yumuşatır: {np.round(d_, 3)}")
hl, hr = hd.auto_handles(np.zeros(3), np.array([2.0, 0, 0]), np.array([2.0, 2, 0]))
check(np.allclose(s0["p"][2], hl) and np.allclose(s1["p"][1], hr), "Blender formülü (2.5614)")
bp = dmx.bezier_points(op.sketch[0]["segs"], False)
check((bp[1]["tl"], bp[1]["tr"]) == ("AUTO", "AUTO") and bp[0]["tr"] == "VECTOR",
      f"Blender'a yazılacak türler: {[(b['tl'], b['tr']) for b in bp]}")
check(op.msel == [("pt", 0, 1, 0)], "seçim korunur")

# uç sürüklenince komşunun otomatik tutamacı güncellenir
op.msel = []
drag_px(px((2, 2)), px((3, 2)))
s0, s1 = op.sketch[0]["segs"]
check(np.allclose(s1["p"][3], (3, 2, 0)), f"uç taşındı: {np.round(s1['p'][3], 3)}")
hl, hr = hd.auto_handles(np.zeros(3), np.array([2.0, 0, 0]), np.array([3.0, 2, 0]))
check(np.allclose(s0["p"][2], hl) and np.allclose(s1["p"][1], hr), "otomatik tutamaç yeniden hesaplandı")
check(np.allclose(s1["p"][2], (3 - 1 / 3, 2 - 2 / 3, 0)), "uçtaki Vektör tutamaç da")

# tutamaç sürüklenince Otomatik → Hizalı (Blender gibi), karşı tutamaç hizada
op.sk_sel = None
h = np.asarray(s1["p"][1]); drag_px(px(h), px(h + np.array([0.3, -0.2, 0])))
s0, s1 = op.sketch[0]["segs"]
c = np.array([2.0, 0, 0])
check(s0["h3"] == "ALIGNED" and s1["h0"] == "ALIGNED", f"Otomatik → Hizalı: {s0['h3']} {s1['h0']}")
check(np.allclose(unit(np.asarray(s1["p"][1]) - c), unit(c - np.asarray(s0["p"][2]))), "karşı tutamaç hizalı")

# Serbest: karşı tutamaç yerinde kalır
op.msel = [("pt", 0, 1, 0)]
op._set_handles(ctx, "FREE")
other = np.asarray(op.sketch[0]["segs"][0]["p"][2]).copy()
op.msel = []
h = np.asarray(op.sketch[0]["segs"][1]["p"][1]); drag_px(px(h), px(h + np.array([0.0, 0.4, 0])))
check(np.allclose(op.sketch[0]["segs"][0]["p"][2], other), "Serbest: karşı tutamaç değişmedi")

# Serbest ⇄ Hizalı
op.msel = [("pt", 0, 1, 0)]
op._set_handles(ctx, "TOGGLE")
s0, s1 = op.sketch[0]["segs"]
check(s1["h0"] == "ALIGNED" and np.allclose(unit(np.asarray(s1["p"][1]) - c),
                                            unit(c - np.asarray(s0["p"][2]))), "geçiş: Hizalı")
op._set_handles(ctx, "TOGGLE")
check(op.sketch[0]["segs"][1]["h0"] == "FREE", "tekrar: Serbest")

# Vektör: iki ucu Vektör olan parçalar yeniden doğru olur
op._set_handles(ctx, "VECTOR")
check(all(sg["kind"] == "line" for sg in op.sketch[0]["segs"]), "Vektör: parçalar doğru oldu")
check(np.allclose(op.sketch[0]["segs"][0]["p"][2], (2 - 2 / 3, 0, 0)), "tutamaç 1/3'te")

# V: menü, Otomatik seç; Bitir'de türler spline'a; Taslağa al'da korunur
key("V")
check(op.smenu is not None and op.smenu["items"][0][0] == "HT_FREE", "V: tutamaç menüsü")
op.smenu = None
op._selmenu_run(ctx, "HT_AUTO")
finish()
check(len(cu.splines) == 1 and (cu.splines[0].bezier_points[1].handle_left_type,
                               cu.splines[0].bezier_points[1].handle_right_type) == ("AUTO", "AUTO"),
      f"spline'a Otomatik yazıldı: {sp_info(cu.splines[0])}")
op._edit_load_all(ctx, "Tel")
s0, s1 = op.sketch[0]["segs"]
check(s0.get("h3") == "AUTO" and s1.get("h0") == "AUTO", "Taslağa al: türler korundu")
finish()

# kesilen parçada yeni uçta tür kalmaz, ters çevirmede yer değişir
sg = {"kind": "curve", "p": tuple(np.array(q, float) for q in ((0, 0, 0), (1, 1, 0), (2, 1, 0), (3, 0, 0))),
      "h0": "AUTO", "h3": "FREE"}
a_, b_ = sm.seg_sub(sg, 0, 0.5), sm.seg_sub(sg, 0.5, 1)
check(a_.get("h0") == "AUTO" and "h3" not in a_ and b_.get("h3") == "FREE" and "h0" not in b_, "bölmede türler")
r_ = sm.reverse_seg(sg)
check(r_["h0"] == "FREE" and r_["h3"] == "AUTO", "ters çevirmede türler yer değiştirir")

print("B) Pivot yönelimi")
reset()
line((0, 0), (2, 2), (4, 4))
op._set_tool(ctx, "SELECT")
check(op._orient() == "GLOBAL", "varsayılan Global")
key("COMMA")
check(ctx.scene.blendcad_orient == "LOCAL", f"virgül: sıradaki ({ctx.scene.blendcad_orient})")
key("COMMA", shift=True)
check(ctx.scene.blendcad_orient == "GLOBAL", "Shift+virgül: önceki")
op.sk_sel = ("pt", 0, 1, 0)
op._orient_set(ctx, "NORMAL")
R = op._orient_basis(None, op.sk_sel)
check(np.allclose(R[0], unit((1, 1, 0))) and np.allclose(R[2], (0, 0, 1)),
      f"Normal: X teğet, Z düzlem normali {np.round(R, 3)}")
ax_ = op._pivot_axes()
d0 = unit(np.array(ax_[0][2]) - np.array(ax_[0][1]))
check(np.allclose(d0, unit((1, 1))), f"pivot X oku teğet doğrultusunda: {np.round(d0, 3)}")
check(np.allclose(op._orient_basis("PLANE"), np.eye(3)), "Çizim düzlemi (XY)")
check(np.allclose(op._orient_basis("VIEW"), np.eye(3)), "Görünüm (üstten)")
check(np.allclose(op._orient_basis("GLOBAL"), np.eye(3)), "Global")
# pivot X okuyla sürükle: nokta teğet boyunca gider
c0 = node(0, 1).copy()
e = ax_[0][2]; s_ = ax_[0][1]
a = (s_[0] + (e[0] - s_[0]) * 0.7, s_[1] + (e[1] - s_[1]) * 0.7)
drag_px(a, (a[0] + 40, a[1] + 10))
dv = node(0, 1) - c0
check(np.linalg.norm(dv) > 0.2 and abs(dv[0] - dv[1]) < 1e-6,
      f"Normal X ekseninde taşındı: {np.round(dv, 3)}")
key("Z", ctrl=True)
check(np.allclose(node(0, 1), c0), "geri alındı")
# klavye: X → Global, X → Normal, X → kapalı
op.msel = []
press_px("MOUSEMOVE", *px((2, 2)), val="NOTHING"); press_px("LEFTMOUSE", *px((2, 2)))
press_px("MOUSEMOVE", *px((2.4, 2.1)), val="NOTHING")
key("X"); d = op.sk_drag
check(d["axis"] == 0 and d["aor"] == "GLOBAL" and np.allclose(node(0, 1), (2.4, 2, 0)), "X: Global X")
key("X")
check(d["aor"] == "NORMAL" and np.allclose(d["avec"], unit((1, 1, 0))), "X X: Normal X")
check(abs((node(0, 1) - c0)[0] - (node(0, 1) - c0)[1]) < 1e-6, "teğet boyunca")
key("X")
check(d["axis"] is None, "X X X: kilit kapandı")
key("X", shift=True); key("X", shift=True)
check(d["plane_lock"] == 0 and d["plor"] == "NORMAL" and "Normal" in d["plane"].name,
      f"Shift+X X: Normal düzlemi ({d['plane'].name})")
key("ESC"); op.modal(ctx, ev("RIGHTMOUSE", (2.4, 2.1)))
op.sk_drag = None
# pivot yazısına tıkla: yönelim değişir
op._set_tool(ctx, "SELECT"); op.sk_sel = ("pt", 0, 1, 0); op._orient_set(ctx, "GLOBAL")
r_ = op._orient_label_rect()
check(r_ is not None, "pivotun altında yönelim yazısı")
press_px("LEFTMOUSE", (r_[0] + r_[2]) / 2, (r_[1] + r_[3]) / 2)
press_px("LEFTMOUSE", (r_[0] + r_[2]) / 2, (r_[1] + r_[3]) / 2, val="RELEASE")
check(ctx.scene.blendcad_orient == "LOCAL" and op.sbox is None, "yazıya tık: sıradaki yönelim")
op._selmenu_run(ctx, "OR_PLANE")
check(ctx.scene.blendcad_orient == "PLANE", "menüden yönelim")
op._orient_set(ctx, "GLOBAL")

print("C) Kes aracı")
reset()
line((0, 0), (4, 0))
op._set_tool(ctx, "CIRCLE"); click((7, 0)); click((8, 0))
n_circ = len(op.sketch[1]["segs"])
op.sketch.append({"segs": [dmx.line_seg(np.array([0.0, 3, 5]), np.array([4.0, 3, 5]))],
                  "cyclic": False, "node_ids": {}, "start_tan": None})   # başka derinlikte
op.dirty = True
key("K", shift=True)
check(op.tool == "KNIFE", "Shift+K: Kes")
hits = op._knife_hits(px((2, 4)), px((2, -1)))
check(len(hits) == 2 and {h[1] for h in hits} == {0, 2}, f"görünümde iki kesim (z farklı da): {len(hits)}")
drag_px(px((2, 4)), px((2, -1)))
check(op.knife is None, "bırakınca kesildi")
s0 = op.sketch[0]
check(len(s0["segs"]) == 2 and np.allclose(s0["segs"][0]["p"][3], (2, 0, 0)), "doğru (2, 0)'da bölündü")
check(len(sm.entities(s0)) == 2, "iki ayrı nesne")
check(len(op.sketch[2]["segs"]) == 2 and np.allclose(op.sketch[2]["segs"][0]["p"][3], (2, 3, 5)),
      "farklı derinlikteki doğru da bölündü (z korunur)")
key("Z", ctrl=True)
check(len(op.sketch[0]["segs"]) == 1, "Ctrl+Z")
key("Z", ctrl=True, shift=True)
# daire: iki kesim → iki yay
press_px("MOUSEMOVE", *px((7, 2)), val="NOTHING")
press_px("LEFTMOUSE", *px((7, 2))); press_px("LEFTMOUSE", *px((7, 2)), val="RELEASE")
check(op.knife is not None, "tıkla–tıkla: çizgi açık")
press_px("MOUSEMOVE", *px((7, -2)), val="NOTHING")
check(len(op.knife["hits"]) == 2, f"önizleme: 2 kesim ({len(op.knife['hits'])})")
press_px("LEFTMOUSE", *px((7, -2))); press_px("LEFTMOUSE", *px((7, -2)), val="RELEASE")
cst = op.sketch[1]
check(cst["cyclic"] and len(sm.entities(cst)) == 2, f"daire iki yaya ayrıldı ({len(sm.entities(cst))})")
# tek kesim kapalı nesnede: yalnız nokta
reset()
op._set_tool(ctx, "CIRCLE"); click((7, 0)); click((8, 0))
n0 = len(op.sketch[0]["segs"])
op._set_tool(ctx, "KNIFE")
drag_px(px((7.3, 2)), px((7.3, 0.5)))
check(len(op.sketch[0]["segs"]) == n0 + 1 and len(sm.entities(op.sketch[0])) == 1,
      "tek kesim: nokta eklendi, daire bütün")
# Esc / sağ tık: vazgeç
press_px("MOUSEMOVE", *px((0, 3)), val="NOTHING"); press_px("LEFTMOUSE", *px((0, 3)))
press_px("LEFTMOUSE", *px((0, 3)), val="RELEASE")
key("ESC")
check(op.knife is None and len(op.sketch[0]["segs"]) == n0 + 1, "Esc: vazgeçildi")
# Shift: 15°
op.knife = {"a": (500, 500), "b": (500, 500), "press": False, "drag": False, "hits": []}
b = op._knife_point(600, 527, True)
check(abs(math.degrees(math.atan2(b[1] - 500, b[0] - 500)) - 15) < 1e-6, f"Shift: 15° ({b})")
op.knife = None
# kaydedilmiş eğri: düğüm eklenir
reset()
line((0, 0), (4, 0)); finish()
check(len(cu.splines) == 1 and len(cu.splines[0].bezier_points) == 2, "kaydedilmiş doğru")
op._set_tool(ctx, "KNIFE")
drag_px(px((1, 1)), px((1, -1)))
check(len(cu.splines[0].bezier_points) == 3 and np.allclose(co(0, 1), (1, 0, 0)),
      f"kaydedilmiş eğriye (1, 0)'da nokta eklendi: {len(cu.splines[0].bezier_points)}")
drag_px(px((3, 1)), px((3, -1)))
drag_px(px((2.5, 1)), px((2.5, -1)))
xs = [round(float(co(0, i)[0]), 6) for i in range(len(cu.splines[0].bezier_points))]
check(xs == [0.0, 1.0, 2.5, 3.0, 4.0], f"aynı parçaya iki kesim de doğru yerde: {xs}")
r = op._knife_apply(ctx, px((6, 1)), px((6, -1)))
check(r == (0, 0), "kesişim yoksa değişiklik yok")
print("D) v0.39.0: göreli sürükleme (nokta / tutamaç imlecin altına atlamaz)")
reset()
ctx.scene.blendcad_snap_points = ctx.scene.blendcad_snap_edges = False
line((0, 0), (2, 0), (2, 2))
op._set_tool(ctx, "SELECT"); op.msel = []
p0 = px((2, 0))
a = (p0[0] + 6, p0[1] + 5)                       # noktanın 8 px yanından tut
press_px("MOUSEMOVE", *a, val="NOTHING"); press_px("LEFTMOUSE", *a)
press_px("MOUSEMOVE", a[0] + 3, a[1], val="NOTHING")      # 4 px eşiği altında: kımıldamaz
check(np.allclose(node(0, 1), (2, 0, 0)), "eşik altında yerinde")
press_px("MOUSEMOVE", a[0] + 5, a[1], val="NOTHING")
check(np.allclose(node(0, 1), (2.1, 0, 0)), f"5 px kaydırma = 0.1 (atlama yok): {np.round(node(0, 1), 3)}")
press_px("LEFTMOUSE", a[0] + 5, a[1], val="RELEASE")
# tutamaç da göreli
op.msel = [("pt", 0, 1, 0)]; op._set_handles(ctx, "FREE"); op.msel = []; op.sk_sel = None   # pivot oku araya girmesin
h0 = np.asarray(op.sketch[0]["segs"][1]["p"][1]).copy(); hp = px(h0)
press_px("MOUSEMOVE", hp[0] + 5, hp[1] - 4, val="NOTHING"); press_px("LEFTMOUSE", hp[0] + 5, hp[1] - 4)
press_px("MOUSEMOVE", hp[0] + 5, hp[1] + 6, val="NOTHING")
press_px("LEFTMOUSE", hp[0] + 5, hp[1] + 6, val="RELEASE")
check(np.allclose(op.sketch[0]["segs"][1]["p"][1], h0 + np.array([0, 0.2, 0])) and
      np.allclose(node(0, 1), (2.1, 0, 0)), "tutamaç 10 px = 0.2 kaydı, nokta yerinde")
op.sk_sel = None
# X kilidinde de göreli
press_px("MOUSEMOVE", *a, val="NOTHING")
p1 = px(node(0, 1)); a = (p1[0] + 4, p1[1] + 6)
press_px("MOUSEMOVE", *a, val="NOTHING"); press_px("LEFTMOUSE", *a)
press_px("MOUSEMOVE", a[0] + 10, a[1], val="NOTHING"); key("X")
press_px("MOUSEMOVE", a[0] + 10, a[1] + 30, val="NOTHING")
press_px("LEFTMOUSE", a[0] + 10, a[1] + 30, val="RELEASE")
check(np.allclose(node(0, 1), (2.3, 0, 0)), f"X kilidinde 10 px = 0.2: {np.round(node(0, 1), 3)}")
# kapalıyken eski davranış: imlecin altına gelir
ctx.scene.blendcad_drag_relative = False
p1 = px(node(0, 1)); a = (p1[0] + 6, p1[1] + 5)
press_px("MOUSEMOVE", *a, val="NOTHING"); press_px("LEFTMOUSE", *a)
press_px("MOUSEMOVE", a[0] + 5, a[1], val="NOTHING")
press_px("LEFTMOUSE", a[0] + 5, a[1], val="RELEASE")
check(np.allclose(node(0, 1), (2.3 + 0.22, 0.1, 0)), f"ayar kapalı: imlecin altına ({np.round(node(0, 1), 3)})")
ctx.scene.blendcad_drag_relative = True
print("SONUÇ: t84 tamam")
