# v0.37.0 (v0.38.0: menüde tutamaç türü ve pivot yönelimi de var): yakalama denetimi (F5–F8, I, yakalama çubuğu, sürüklerken), uç mıknatısı,
# Seç aracında çoklu nokta seçimi (tık / Shift / kutu), birlikte taşıma ve Birleştir menüsü
exec(open("t42.py").read().split("def tang():")[0])
import contextlib
ctx.region = region

def check(cond, msg):
    print(("  tamam  " if cond else "  HATA   ") + msg)
    if not cond:
        raise SystemExit(1)

def reset():
    cu.splines.clear(); curve.cad.constraints.clear(); cmod._last_pos.clear()
    op.sketch.clear(); op.sk_points.clear(); op.sk_cons, op.sk_pats, op.skc = [], {}, []
    op._hist_reset(); op.temp = op.temp_pick = None; op.coord_mode = False
    op.segs, op.start = [], None
    ctx.scene.blendcad_auto_constraints = False
    op._set_plane("XY"); op._set_tool(ctx, "LINE"); op.dirty = True

def line(*pts):
    op._set_tool(ctx, "LINE")
    for p in pts:
        click(p)
    key("RET")

def node(k, j):
    st = op.sketch[k]; segs = st["segs"]
    return np.asarray(segs[j]["p"][0] if j < len(segs) else segs[-1]["p"][3])

def press_px(t, x, y, val="PRESS", shift=False, ctrl=False):
    op.modal(ctx, NS(type=t, value=val, mouse_x=x, mouse_y=y, unicode="", shift=shift, ctrl=ctrl,
                     alt=False))

print("A) Uç mıknatısı: yakın kenar yerine uç")
reset()
line((0, 0), (2, 0))
op._set_tool(ctx, "LINE"); op.dirty = True
c = move((2 - 0.36, 0.0))                 # uçtan 18 px, kenarın üstünde (eskiden "Yakın")
check(op.snap_kind == "Uç" and np.allclose(c[:2], (2, 0)), f"uç yakalandı: {op.snap_kind} {np.round(c, 3)}")
c = move((2 - 0.36, 0.3))                 # uçtan ~23 px, kenardan 15 px uzakta
check(op.snap_kind == "Uç", f"kenardan uzakta da uç: {op.snap_kind}")
c = move((2 - 0.7, 0.0))                  # 35 px: mıknatısın dışında -> kenar
check(op.snap_kind == "Yakın", f"mıknatıs dışında kenar: {op.snap_kind}")
ctx.scene.blendcad_grid_snap = True; op.grid_on = True
c = move((2 - 0.3, 0.27))
check(op.snap_kind == "Uç" and np.allclose(c[:2], (2, 0)), "ızgara açıkken de uç önce gelir")
ctx.scene.blendcad_grid_snap = False; op.grid_on = False
ctx.scene.blendcad_snap_radius = 12
c = move((2 - 0.36, 0.3))
check(op.snap_kind != "Uç", f"mıknatıs 12 px: uç yakalanmaz ({op.snap_kind})")
ctx.scene.blendcad_snap_radius = 24
click((2 - 0.3, 0.2)); click((3, 1)); key("RET")
check(np.allclose(node(1, 0)[:2], (2, 0)), "yeni çizgi tam uçtan başladı")

print("B) Yakalama türlerini aç / kapa (F5–F8)")
key("F5")
check(op.snap_pts is False and ctx.scene.blendcad_snap_points is False, "F5: nokta kapalı (sahneye yazıldı)")
c = move((2 - 0.1, 0.0))
check(op.snap_kind == "Yakın", f"nokta kapalı: uç yerine kenar ({op.snap_kind})")
key("F6")
c = move((2 - 0.1, 0.05))
check(op.snap_kind is None, f"kenar da kapalı: yakalama yok ({op.snap_kind})")
key("F5"); key("F6")
check(op.snap_pts and op.snap_edges, "F5 / F6 tekrar açtı")
click((5, 5)); move((7, 5.06))
check(op.info is not None and "Yatay" in op.info["kind"], f"kılavuz açık: {op.info and op.info['kind']}")
key("F7"); move((7, 5.07))
check(op.info is None and abs(op.cursor[1] - 5.07) < 1e-9, "F7: kılavuz kapalı, imleç serbest")
op.shift = True
op.modal(ctx, ev("MOUSEMOVE", (7, 5.15), shift=True))
check(op.info is not None and abs(op.cursor[1] - 5.0) < 1e-6, "kılavuz kapalıyken Shift 15° çalışır")
key("F7")
key("F8")
check(op.snap_on is False, "F8: bütün yakalama kapalı")
move((2 - 0.1, 0.0))
check(op.snap_kind is None, "F8 kapalıyken uç yakalanmaz")
key("F8")
key("ESC"); reset()

print("C) Yakalama çubuğu (tıkla aç / kapa)")
items = op._sbar_items()
x0, y0, x1, y1, ident = items[2]
check(ident == "guides", "çubuk sırası: Nokta, Kenar, Kılavuz, Izgara, Yakalama")
n_sk = len(op.sketch)
press_px("MOUSEMOVE", (x0 + x1) / 2, (y0 + y1) / 2, val="NOTHING")
press_px("LEFTMOUSE", (x0 + x1) / 2, (y0 + y1) / 2)
press_px("LEFTMOUSE", (x0 + x1) / 2, (y0 + y1) / 2, val="RELEASE")
check(op.snap_guides is False and op.start is None and len(op.sketch) == n_sk,
      "çubuğa tık kılavuzu kapattı, nokta konmadı")
x0, y0, x1, y1, ident = items[3]
press_px("LEFTMOUSE", (x0 + x1) / 2, (y0 + y1) / 2)
check(op.grid_on is True and ctx.scene.blendcad_grid_snap is True, "çubuktan ızgara açıldı")
press_px("LEFTMOUSE", (x0 + x1) / 2, (y0 + y1) / 2)
x0, y0, x1, y1, ident = items[2]
press_px("LEFTMOUSE", (x0 + x1) / 2, (y0 + y1) / 2)
check(op.snap_guides and not op.grid_on, "eski haline döndü")
ctx.scene.blendcad_snap_edges = False
move((1, 0.05))
check(not op.snap_edges, "panelden değişen ayar araca yansır")
ctx.scene.blendcad_snap_edges = True; move((1, 0.5))

print("D) Sürüklerken ızgarayı I ile aç / kapa (hassas eğri ayarı)")
reset()
op._set_tool(ctx, "FIT"); click((-3, -3)); click((-2, -2)); click((-1, -3)); key("RET")
ctx.scene.blendcad_grid_snap = True; op.grid_on = True
sg = op.sketch[0]["segs"][0]; h0 = np.asarray(sg["p"][2]).copy()
op.modal(ctx, ev("MOUSEMOVE", tuple(h0[:2]))); op.modal(ctx, ev("LEFTMOUSE", tuple(h0[:2])))
tgt = (-2.37, -1.06)
op.modal(ctx, ev("MOUSEMOVE", ((h0[0] + tgt[0]) / 2, (h0[1] + tgt[1]) / 2))); op.modal(ctx, ev("MOUSEMOVE", tgt))
g1 = np.asarray(op.sketch[0]["segs"][0]["p"][2]).copy()
check(op.info is not None and "Izgara" in op.info["kind"], f"önce ızgaraya yapıştı: {op.info and op.info['kind']}")
key("I")
g2 = np.asarray(op.sketch[0]["segs"][0]["p"][2]).copy()
check(op.sk_drag is not None and not op.grid_on, "sürüklerken I: ızgara kapandı, sürükleme sürüyor")
check(np.allclose(g2[:2], tgt, atol=1e-9) and not np.allclose(g1, g2),
      f"tutamaç ızgaradan kurtuldu: {np.round(g1[:2], 3)} -> {np.round(g2[:2], 3)}")
op.modal(ctx, ev("LEFTMOUSE", tgt, val="RELEASE"))
ctx.scene.blendcad_grid_snap = False; op.grid_on = False

print("E) Seç: kutu ile çoklu seçim, birlikte taşıma")
reset()
line((0, 0), (1, 0), (2, 0)); line((0, 2), (1, 2), (2, 2))
op._set_tool(ctx, "SELECT")
check(op._sel_event is not None and op.msel == [], "Seç aracında seçim boş")
# kutu: (−0.5,−0.5) .. (1.5, 2.5) -> her çizginin ilk iki noktası
op.modal(ctx, ev("MOUSEMOVE", (-0.5, -0.5))); op.modal(ctx, ev("LEFTMOUSE", (-0.5, -0.5)))
op.modal(ctx, ev("MOUSEMOVE", (0.5, 1.0))); op.modal(ctx, ev("MOUSEMOVE", (1.5, 2.5)))
check(op.sbox is not None and op.sbox["moved"], "kutu çiziliyor")
op.modal(ctx, ev("LEFTMOUSE", (1.5, 2.5), val="RELEASE"))
check(sorted(op.msel) == [("pt", 0, 0, 0), ("pt", 0, 1, 0), ("pt", 1, 0, 0), ("pt", 1, 1, 0)],
      f"kutu 4 nokta seçti: {sorted(op.msel)}")
op.modal(ctx, ev("MOUSEMOVE", (2, 0))); op.modal(ctx, ev("LEFTMOUSE", (2, 0), shift=True))
op.modal(ctx, ev("LEFTMOUSE", (2, 0), val="RELEASE", shift=True))
check(len(op.msel) == 5 and op.msel[-1] == ("pt", 0, 2, 0), "Shift+tık ekledi")
op.modal(ctx, ev("LEFTMOUSE", (2, 0), shift=True)); op.modal(ctx, ev("LEFTMOUSE", (2, 0), val="RELEASE", shift=True))
check(len(op.msel) == 4, "Shift+tık tekrar: çıkardı")
# seçili bir noktayı sürükle -> hepsi aynı kaydırmayla
op.modal(ctx, ev("MOUSEMOVE", (1, 0))); op.modal(ctx, ev("LEFTMOUSE", (1, 0)))
op.modal(ctx, ev("MOUSEMOVE", (1.3, -0.4))); op.modal(ctx, ev("MOUSEMOVE", (1.73, -0.71)))
op.modal(ctx, ev("LEFTMOUSE", (1.73, -0.71), val="RELEASE"))
d = np.array([0.73, -0.71, 0])
ok = all(np.allclose(node(k, j), np.array(p0) + d) for k, j, p0 in
         ((0, 0, (0, 0, 0)), (0, 1, (1, 0, 0)), (1, 0, (0, 2, 0)), (1, 1, (1, 2, 0))))
check(ok, "4 nokta birlikte taşındı")
check(np.allclose(node(0, 2), (2, 0, 0)) and np.allclose(node(1, 2), (2, 2, 0)), "seçilmeyenler yerinde")
check(len(op.msel) == 4, "taşımadan sonra seçim korunur")
op.modal(ctx, ev("Z", None, ctrl=True))
check(np.allclose(node(0, 0), (0, 0, 0)) and np.allclose(node(1, 1), (1, 2, 0)), "Ctrl+Z çoklu taşımayı geri aldı")
op.modal(ctx, ev("Z", None, ctrl=True, shift=True))
check(np.allclose(node(0, 0), np.array((0, 0, 0)) + d), "Ctrl+Shift+Z yineledi")
# sürüklemeden tık: yalnız o nokta
op._msel_valid()
op.msel = [("pt", 0, 0, 0), ("pt", 0, 1, 0)]
p = node(0, 1)
op.modal(ctx, ev("MOUSEMOVE", tuple(p[:2]))); op.modal(ctx, ev("LEFTMOUSE", tuple(p[:2]))); op.modal(ctx, ev("LEFTMOUSE", tuple(p[:2]), val="RELEASE"))
check(op.msel == [("pt", 0, 1, 0)], "sürüklemeden tık: yalnız tıklanan seçili")
key("ESC")
check(op.msel == [] and op.tool == "SELECT", "Esc seçimi bıraktı (araç kapanmadı)")
# boşluğa tık (seçim yokken): Blender seçimi
calls = []
bpy.ops.view3d = NS(select=lambda **k: calls.append(k))
ctx.temp_override = lambda **k: contextlib.nullcontext()
op.modal(ctx, ev("MOUSEMOVE", (5, 5))); op.modal(ctx, ev("LEFTMOUSE", (5, 5))); op.modal(ctx, ev("LEFTMOUSE", (5, 5), val="RELEASE"))
check(len(calls) == 1 and calls[0]["location"] == (750, 750), f"boşluğa tık Blender seçimine gitti: {calls}")

print("F) Birleştir: ilkini ikinciye / ortada")
reset()
line((0, 0), (1, 0)); line((1.6, 0.3), (2, 1))
op._set_tool(ctx, "SELECT")
for p, sh in (((1, 0), False), ((1.6, 0.3), True)):
    op.modal(ctx, ev("MOUSEMOVE", p)); op.modal(ctx, ev("LEFTMOUSE", p, shift=sh)); op.modal(ctx, ev("LEFTMOUSE", p, val="RELEASE", shift=sh))
check(op.msel == [("pt", 0, 1, 0), ("pt", 1, 0, 0)], f"iki uç seçildi (sırayla): {op.msel}")
op.modal(ctx, ev("RIGHTMOUSE", (1.5, -1.5))); op.modal(ctx, ev("RIGHTMOUSE", (1.5, -1.5), val="RELEASE"))
ids_ = [i for i, _ in op.smenu["items"]] if op.smenu is not None else []
check(ids_[:3] == ["TO_LAST", "TO_FIRST", "MID"] and ids_[-1] == "CLEAR" and "HT_AUTO" in ids_
      and "OR_LOCAL" in ids_, f"sağ tık: Birleştir menüsü (+ tutamaç, yönelim) {ids_}")
rows, box = op._smenu_rows()
r = rows[0]
press_px("MOUSEMOVE", (r[0] + r[2]) / 2, (r[1] + r[3]) / 2, val="NOTHING")
check(op.smenu["hover"] == "TO_LAST", "menüde üzerine gelinen seçenek")
press_px("LEFTMOUSE", (r[0] + r[2]) / 2, (r[1] + r[3]) / 2)
press_px("LEFTMOUSE", (r[0] + r[2]) / 2, (r[1] + r[3]) / 2, val="RELEASE")
check(op.smenu is None and np.allclose(node(0, 1), (1.6, 0.3, 0)) and np.allclose(node(1, 0), (1.6, 0.3, 0)),
      f"1. nokta 2.'ye taşındı: {np.round(node(0, 1), 3)}")
check(np.allclose(op.sketch[0]["segs"][0]["p"][1], np.array([1.6, 0.3, 0]) / 3), "doğru düz kaldı (tutamaçlar 1/3)")
check(np.allclose(node(0, 0), (0, 0, 0)) and np.allclose(node(1, 1), (2, 1, 0)), "diğer uçlar yerinde")
op.modal(ctx, ev("Z", None, ctrl=True))
check(np.allclose(node(0, 1), (1, 0, 0)), "Ctrl+Z birleştirmeyi geri aldı")
op.msel = [("pt", 0, 1, 0), ("pt", 1, 0, 0)]
op._merge_points(ctx, "MID")
check(np.allclose(node(0, 1), (1.3, 0.15, 0)) and np.allclose(node(1, 0), (1.3, 0.15, 0)), "ortada birleşti")
op._hist_sync(); op._hist_step(ctx, op.hist, op.redo, "Geri alındı")
op.msel = [("pt", 0, 1, 0), ("pt", 1, 0, 0)]
op._merge_points(ctx, "TO_FIRST")
check(np.allclose(node(1, 0), (1, 0, 0)) and np.allclose(node(0, 1), (1, 0, 0)), "2. nokta 1.'ye taşındı")
# Bitir: uçlar çakışık -> oto çakışık kısıtı
ctx.scene.blendcad_auto_constraints = True
op._finish_sketch(ctx)
check(any(c.kind == "COINCIDENT" for c in curve.cad.constraints), "Bitir'de çakışık kısıt yazıldı")

print("G) Aynı çizginin uçları: çizgi kapanır; komşu noktalar: parça silinir")
reset()
line((0, 0), (2, 0), (2, 2), (0.6, 2.4), (0.5, 0.7))
op._set_tool(ctx, "SELECT")
op.msel = [("pt", 0, 4, 0), ("pt", 0, 0, 0)]
op.modal(ctx, ev("RIGHTMOUSE", (1, 1))); op.modal(ctx, ev("RIGHTMOUSE", (1, 1), val="RELEASE"))
op._merge_points(ctx, op.smenu["items"][0][0]); op.smenu = None
st = op.sketch[0]
check(st["cyclic"] and len(st["segs"]) == 4 and np.allclose(st["segs"][-1]["p"][3], (0, 0, 0)),
      f"kapalı çizgi oldu: kapalı={st['cyclic']} parça={len(st['segs'])}")
check(op.last_closed == ("sketch", 0), "F için son kapalı çizgi")
op.msel = [("pt", 0, 2, 0), ("pt", 0, 3, 0)]
op._merge_points(ctx, "TO_LAST")
st = op.sketch[0]
check(len(st["segs"]) == 3 and st["cyclic"] and np.allclose(node(0, 2), (0.6, 2.4, 0)),
      f"komşu iki nokta: sıfır boylu parça silindi ({len(st['segs'])} parça)")
ok = all(np.allclose(st["segs"][i]["p"][3], st["segs"][(i + 1) % 3]["p"][0]) for i in range(3))
check(ok, "çizgi bütün kaldı")

print("H) Seç aracı taslak boşken eskisi gibi (tıklar Blender'a)")
reset(); op._set_tool(ctx, "SELECT")
r = op.modal(ctx, ev("LEFTMOUSE", (3, 3)))
check(r == {"PASS_THROUGH"} and op.sbox is None, f"boş taslak: {r}")
op.modal(ctx, ev("LEFTMOUSE", (3, 3), val="RELEASE"))
op._set_tool(ctx, "LINE")
check(op.msel == [] and op.sbox is None, "araç değişince seçim temizlenir")
print("I) Şerit: sağ tık Birleştir menüsü ve yakalama düğmeleri")
import importlib
rctx = importlib.import_module("blendcad.ribbon_ctx")
ra = importlib.import_module("blendcad.ribbon_actions")
draw._STATE["active"] = op
bpy.context = ctx
ra._after = lambda context, o: None
reset()
line((0, 0), (2, 0)); line((2.6, 0.4), (3, 1))
op._set_tool(ctx, "SELECT")
op.msel = [("pt", 0, 1, 0)]
m1 = rctx.menu_for({"kind": "MERGE"})
check(m1 is not None and not any(i.get("id") == "m_MID" for i in m1[2]),
      "tek nokta: menüde birleştir yok (tutamaç / yönelim var)")
op.msel = [("pt", 0, 1, 0), ("pt", 1, 0, 0)]
m = rctx.menu_for({"kind": "MERGE"})
check(m is not None and "2 seçili" in m[0], f"menü başlığı: {m and m[0]}")
ids = [i.get("id") for i in m[2] if "id" in i]
check(ids[:3] == ["m_TO_LAST", "m_TO_FIRST", "m_MID"] and ids[-1] == "m_CLEAR", f"öğeler: {ids}")
next(i for i in m[2] if i.get("id") == "m_MID")["fn"]()
check(np.allclose(node(0, 1), (2.3, 0.2, 0)) and np.allclose(node(1, 0), (2.3, 0.2, 0)),
      "Ortada birleştir şeritten çalıştı")
for bid, prop, attr in (("OPT_SNAP_PTS", "blendcad_snap_points", "snap_pts"),
                        ("OPT_SNAP_EDGE", "blendcad_snap_edges", "snap_edges"),
                        ("OPT_SNAP_GUIDE", "blendcad_snap_guides", "snap_guides")):
    ra.dispatch(ctx, "BTN", {"id": bid})
    check(getattr(ctx.scene, prop) is False and getattr(op, attr) is False, f"{bid}: kapandı")
    ra.dispatch(ctx, "BTN", {"id": bid})
    check(getattr(ctx.scene, prop) is True and getattr(op, attr) is True, f"{bid}: açıldı")
print("SONUÇ: t83 tamam")
