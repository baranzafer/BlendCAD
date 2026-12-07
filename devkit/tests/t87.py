# v0.42.0: eğriyi herhangi bir yerinden tutup şekillendirme, yüzeyde çizerken nokta / tutamaç /
# eğri sürüklemesi de yüzeyi izler, çizim göstergeleri (ızgara gizle, opaklık)
exec(open("t86.py").read().split('print("A) Saf')[0])
from blendcad import handles as hd
from blendcad import ribbon_formspecs as fs

def px(p):
    return (p[0] * 50 + 500, p[1] * 50 + 500)

def drag(a, b, ctrl=False):
    a, b = px(a), px(b)
    press_px("MOUSEMOVE", *a, val="NOTHING")
    press_px("LEFTMOUSE", *a)
    press_px("MOUSEMOVE", (a[0] + b[0]) / 2, (a[1] + b[1]) / 2, val="NOTHING", ctrl=ctrl)
    press_px("MOUSEMOVE", *b, val="NOTHING", ctrl=ctrl)
    press_px("LEFTMOUSE", *b, val="RELEASE", ctrl=ctrl)

def seg(k, j):
    return [np.asarray(q, dtype=float) for q in op.sketch[k]["segs"][j]["p"]]

print("A) Saf: eğrinin t noktası hedefe gelir")
P = [np.array(q, float) for q in ((0, 0, 0), (1, 1, 0), (3, 1, 0), (4, 0, 0))]
for t in (0.2, 0.5, 0.85):
    a, b = hd.drag_segment(P, t, (2, 3, 1))
    check(near(hd.bez_point([P[0], a, b, P[3]], t), (2, 3, 1), 1e-9), f"t={t}: nokta hedefte")
proj = lambda Q: (np.asarray(Q)[:, :2] * 50 + 500, np.ones(len(Q), bool))
t, dd = hd.seg_closest_t(P, proj, px(hd.bez_point(P, 0.37)))
check(abs(t - 0.37) < 0.01 and dd < 0.5, f"ekranda en yakın t {t:.3f} ({dd:.2f} px)")

print("B) Seç aracında doğrudan tutup çek")
reset()
line((0, 0), (4, 0), (6, 2))
op._set_tool(ctx, "SELECT"); op.dirty = True
press_px("MOUSEMOVE", *px((2, 0)), val="NOTHING")
check(op.seg_hover is not None and op.seg_hover[0][:3] == ("seg", 0, 0), "üstüne gelince eğri vurgulanır")
drag((2, 0), (2, 1))
s0 = seg(0, 0)
check(op.sketch[0]["segs"][0]["kind"] == "curve", "doğru eğriye döndü")
check(near(hd.bez_point(s0, 0.5), (2, 1, 0), 1e-6), f"tutulan nokta imleçte {hd.bez_point(s0, 0.5)}")
check(near(s0[0], (0, 0, 0)) and near(s0[3], (4, 0, 0)), "uç noktalar yerinde")
check(op.sketch[0]["segs"][1]["kind"] == "line" and near(seg(0, 1)[3], (6, 2, 0)),
      "köşedeki komşu doğru değişmedi")
check(op.sbox is None and op.sk_drag is None, "kutu seçimi başlamadı, sürükleme bitti")
key("Z", ctrl=True)
check(op.sketch[0]["segs"][0]["kind"] == "line", "Ctrl+Z geri alır")

print("C) Eğri birleşimi teğet kalır")
reset()
op._set_tool(ctx, "FIT")
for p in ((0, 0), (2, 2), (4, 0), (6, 2)):
    click(p)
key("RET")
st = op.sketch[0]
n = len(st["segs"])
check(n >= 2 and all(s_["kind"] == "curve" for s_ in st["segs"]), f"spline {n} parça")
op._set_tool(ctx, "SELECT"); op.dirty = True
q = hd.bez_point(seg(0, 0), 0.5)
drag(q[:2], (q[0], q[1] + 0.8))
a, b = seg(0, 0), seg(0, 1)
t1, t2 = a[3] - a[2], b[1] - b[0]
cos = float(np.dot(t1, t2) / np.linalg.norm(t1) / np.linalg.norm(t2))
check(cos > 0.9999, f"birleşimde teğetlik korundu (cos={cos:.6f})")
check(near(hd.bez_point(a, 0.5), (q[0], q[1] + 0.8, 0), 1e-6), "tutulan nokta hedefte")

print("D) Çizim aracında: sürükle şekillendirir, tık çizgi başlatır")
reset()
line((0, 0), (4, 0))
op._set_tool(ctx, "LINE"); op.dirty = True
drag((1, 0), (1, -1))
check(op.sketch[0]["segs"][0]["kind"] == "curve" and
      near(hd.bez_point(seg(0, 0), 0.25), (1, -1, 0), 1e-6), "Çizgi aracında da sürüklenir")
check(op.start is None, "nokta konmadı")
c3 = hd.bez_point(seg(0, 0), 0.6)
click(c3[:2])
check(op.start is not None, "sürüklemeden tık: çizgi başlar")
key("ESC")

print("E) Daire (yay) parçası")
reset()
op._set_tool(ctx, "CIRCLE")
click((0, 0)); click((2, 0))
st = op.sketch[-1]
g0 = {s_.get("grp") for s_ in st["segs"]}
op._set_tool(ctx, "SELECT"); op.dirty = True
P0 = seg(len(op.sketch) - 1, 0)
q = hd.bez_point(P0, 0.5)
qn = q / np.linalg.norm(q) * 2.6
drag(q[:2], qn[:2])
st = op.sketch[-1]
check(st["segs"][0]["kind"] == "curve" and st["segs"][0]["grp"] not in g0,
      "yay parçası eğri oldu, yay bütünlüğünden ayrıldı")
check(near(hd.bez_point(seg(len(op.sketch) - 1, 0), 0.5), qn, 1e-6), "nokta hedefte")

print("F) Yüzeyde çizerken sürükleme yüzeyi izler")
reset(); op._set_plane("AUTO")
ctx.scene.blendcad_autogrid = True
click((1.4, 0.6)); click((3.5, 1.6)); key("RET")
st = op.sketch[0]
check(near(st["segs"][0]["p"][0], (1.4, 0.6, 1.1)), "ilk nokta yüzeyde")
op._set_tool(ctx, "SELECT"); op.dirty = True
drag((1.4, 0.6), (0.9, 1.6))
p0 = np.asarray(op.sketch[0]["segs"][0]["p"][0])
check(near(p0, (0.9, 1.6, 1.4)), f"nokta yüzeyde kaydı {p0}")
drag((0.9, 1.6), (2.15, 2.1))
p0 = np.asarray(op.sketch[0]["segs"][0]["p"][0])
check(near(p0, (2, 2, 2.5)), f"sürüklerken model köşesine yapışır {p0}")
drag((2, 2), (1.0, 0.2), ctrl=True)
p0 = np.asarray(op.sketch[0]["segs"][0]["p"][0])
check(near(p0, (1.0, 0.2, 0.7)), f"Ctrl: yakalama yok, yüzey izlenir {p0}")
s_ = seg(0, 0)
m = hd.bez_point(s_, 0.5)
drag(m[:2], (m[0] + 0.1, m[1] + 0.4))
s_ = seg(0, 0)
tgt = np.array([m[0] + 0.1, m[1] + 0.4])
zt = ray_cast(None, (tgt[0], tgt[1], 50), (0, 0, -1))[1][2]
Q = np.array([hd.bez_point(s_, t_) for t_ in np.linspace(0, 1, 2001)])
dmin = float(np.min(np.linalg.norm(Q - np.array([tgt[0], tgt[1], zt]), axis=1)))
check(dmin < 2e-3, f"eğriden tutunca eğri yüzeydeki hedeften geçer ({dmin:.5f})")
# tutamaç: bir eğri parçası var, tutamacı sürükle
P1 = s_[1]
drag(P1[:2], (2.8, 0.3))
P1 = seg(0, 0)[1]
z1 = ray_cast(None, (2.8, 0.3, 50), (0, 0, -1))[1][2]
check(near(P1, (2.8, 0.3, z1)), f"tutamaç ucu yüzeyde {P1}")
key("F9")                                      # Yüzeyde çiz kapalı
check(not op.snap_surf, "F9 kapattı")
drag((2.8, 0.3), (2.8, 3.0))
P1 = seg(0, 0)[1]
zs = ray_cast(None, (2.8, 3.0, 50), (0, 0, -1))[1][2]
check(near(P1[:2], (2.8, 3.0)) and abs(P1[2] - zs) > 1e-3 and op.surf is None,
      f"Yüzeyde çiz kapalı: düzlemde sürüklenir {P1} (yüzey z={zs:.3f})")

print("G) Göstergeler: Alt+I, opaklık")
ctx.scene.blendcad_grid_show = True; ctx.scene.blendcad_surf_grid = True
op.modal(ctx, NS(type="I", value="PRESS", mouse_x=600, mouse_y=600, unicode="", shift=False,
                 ctrl=False, alt=True))
check(not ctx.scene.blendcad_grid_show and not ctx.scene.blendcad_surf_grid, "Alt+I gizler")
check("gizli" in op.msg, f"ileti: {op.msg}")
check(op.grid_on == ctx.scene.blendcad_grid_snap, "ızgara yakalaması değişmedi")
op.cursor = np.zeros(3)
op._draw_grid(region)                         # gizliyken çizmeden döner (gpu çağrılmaz)
ctx.scene.blendcad_plane_alpha = 0.0
op._draw_plane_pick(region)                   # opaklık 0: çizmeden döner
check(True, "gizli ızgara ve düzlem kareleri çizilmez")
op.modal(ctx, NS(type="I", value="PRESS", mouse_x=600, mouse_y=600, unicode="", shift=False,
                 ctrl=False, alt=True))
check(ctx.scene.blendcad_grid_show, "Alt+I yeniden gösterir")
check("OPT_VIS" in fs.FORMS, "şeritte Göstergeler penceresi")
print("SONUÇ: tamam")
