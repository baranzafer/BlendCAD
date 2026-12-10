# v0.51.0: desen sezgileri (Figma / Inventor gibi): ayna (okun ikinci çentiği), tekrar
# (merdiven / zikzak), desen (zincirin dönüş açısı), eşit boy — saf matematik ve çizim aracı
# olay simülasyonu (LINE aracı, hafızadaki taslak çizgileri).
exec(open("t42.py").read().split("def tang():")[0])
fails = 0
def check(ok, msg):
    global fails
    print(("  ok  " if ok else "  HATA ") + msg)
    if not ok: fails += 1
def near(a, b, e=1e-6): return a is not None and np.linalg.norm(np.asarray(a)[:2] - np.asarray(b)[:2]) < e

# --- saf matematik
S = [((-2, 0), (1, 0), "line"), ((1, 0), (0.4, 0.5), "line")]
r = dm.pattern_snap((1, 0), (0.43, -0.47), S, 0.1)
check(r is not None and near(r[0], (0.4, -0.5)) and r[1]["pattern"] == "Ayna", "ayna: okun ikinci çentiği")
check(r is not None and r[1]["kind"] == "Ayna (doğru)", f"eksen gövde doğrusu ({r and r[1]['kind']})")
S2 = [((0, 0), (1, 0.3), "line")]
r = dm.pattern_snap((5, 5), (6.02, 5.28), S2, 0.1)
check(r is not None and near(r[0], (6, 5.3)) and r[1]["pattern"] == "Tekrar", "tekrar: aynı boy ve yön")
r = dm.pattern_snap((5, 5), (5.5, 5.9), S2, 0.1)
check(r is None, "uzaktayken yakalama yok")
c = 2 ** -0.5
ch = [(0, 0), (1, 0), (1 + c, c)]
r = dm.pattern_snap(ch[-1], (1 + c + 0.03, c + 0.97), [], 0.1, chain=ch)
check(r is not None and near(r[0], (1 + c, 1 + c)) and r[1]["pattern"] == "Desen", "desen: 45° dönüş sürer")
check(r is not None and r[1]["kind"] == "Desen (45°)", "desen etiketi açıyı gösterir")
r = dm.pattern_snap((1, 0), (1.95, 0.02), [((0, 0), (1, 0), "line")], 0.1)
check(r is None, "kendi uzantısı tekrar sayılmaz (Doğrusal kılavuzunun işi)")
S3 = [((1, 0), (0.4, 0.5), "line"), ((1, 0), (0.4, -0.5), "line")]
r = dm.pattern_snap((1, 0), (0.4, -0.48), S3, 0.1)
check(r is None or not near(r[0], (0.4, -0.5)), "zaten çizilmiş ayna önerilmez")
e = dm.equal_length((0, 0), (0.0, 1.97), (0.0, 1.0), [((5, 5), (7, 5), "line")], 0.1)
check(e is not None and near(e[0], (0, 2)), "eşit boy: doğrultu üstünde 2 birim")
check(dm.equal_length((0, 0), (0, 1.5), (0, 1), [((5, 5), (7, 5), "line")], 0.1) is None,
      "eşit boy: uzaksa yok")

# --- çizim aracı (hafızadaki taslak)
cu.splines.clear()
op._set_tool(ctx, "LINE"); op.dirty = True
click((-2, 0)); click((1, 0)); key("RET")
click((1, 0)); click((0.4, 0.5)); key("RET")
click((1, 0))
p = move((0.43, -0.46))
check(near(p, (0.4, -0.5)), f"çizerken ayna yakalandı {np.round(p, 3)}")
check((op.info or {}).get("pattern") == "Ayna", f"bilgi: {(op.info or {}).get('kind')}")
check(len((op.info or {}).get("lines") or ()) == 2, "eksen ve eşleme çizgisi çizilecek")
key("ESC")
op._set_tool(ctx, "LINE"); op.dirty = True
click((3, 0)); click((3, 1)); click((4, 1))
p = move((4.03, 1.96))
check(near(p, (4, 2)) and ((op.info or {}).get("pattern") == "Tekrar"
                           or "Eşit boy" in (op.info or {}).get("kind", "")),
      f"merdiven: tekrar yakalandı {np.round(p, 3)} {(op.info or {}).get('kind')}")
click((4, 2))
p = move((4.97, 2.03))
check(near(p, (5, 2)), f"merdiven sürer {np.round(p, 3)}")
key("ESC")
op._set_tool(ctx, "LINE"); op.dirty = True
click((6, 0)); click((7, 0)); click((7 + c, c))
p = move((7 + c + 0.02, c + 0.96))
check(near(p, (7 + c, 1 + c)) and (op.info or {}).get("pattern") == "Desen",
      f"çokgen: desen yakalandı {np.round(p, 3)} {(op.info or {}).get('kind')}")
p = move((7 + c + 0.02, c + 0.96), ctrl=True)
check(not near(p, (7 + c, 1 + c)), "Ctrl: sezgi yok")
key("ESC")
print("SONUÇ:", "tamam" if not fails else f"{fails} hata")
sys.exit(1 if fails else 0)
