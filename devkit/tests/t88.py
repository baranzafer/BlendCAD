# v0.43.0: tampon köşesi (kullanıcı dosyası) — kıvrık mikro parça (kanca) bulgusu,
# ince üçgen şeritte taban seçimi, karşılıklı kenar düğümlerinin hizalanması
import sys, types, importlib, ast
import numpy as np
pkg = types.ModuleType("blendcad"); pkg.__path__ = ["/home/claude/blendcad"]; sys.modules["blendcad"] = pkg
lf = importlib.import_module("blendcad.loopfix")
fails = 0
def check(ok, msg):
    global fails
    print(("  ok  " if ok else "  HATA ") + msg)
    if not ok: fails += 1

# geometry.py OCP ister: saf numpy yardımcılarını kaynaktan ayıkla
src = open("/home/claude/blendcad/geometry.py").read()
tree = ast.parse(src)
want = {"_cubic", "_np", "_bez", "_snap_opposite", "_tri_to_quad",
        "PARAM_KNOT_SNAP", "TRI_SLIVER", "TRI_BALANCE_TOL"}
G = {"np": np}
for node in tree.body:
    name = node.name if isinstance(node, ast.FunctionDef) else (
        node.targets[0].id if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) else None)
    if name in want:
        exec(compile(ast.Module([node], []), "geometry", "exec"), G)
check(want <= set(G), "geometry yardımcıları ayıklandı")

print("A) Kanca: kullanıcı dosyası, CAD_TelKafes eğri 4 (2,8 mm, ~175°)")
PTS = [[[0.932384, -2.085875, 0.766762], [0.931197, -2.086272, 0.767114], [0.933572, -2.085478, 0.766409]],
       [[0.934197, -2.084692, 0.765715], [0.932581, -2.086547, 0.767845], [0.955492, -2.060259, 0.737655]],
       [[0.99699, -2.000638, 0.671171], [0.981377, -2.023935, 0.6988], [0.998134, -1.998932, 0.669146]],
       [[0.999638, -1.995752, 0.66638], [0.998996, -1.997389, 0.667364], [1.000281, -1.994115, 0.665395]]]
segs = [(k, [PTS[k][0], PTS[k][2], PTS[k + 1][1], PTS[k + 1][0]]) for k in range(3)]
h = lf.hooks([segs], 0.001)
check(len(h) == 1 and h[0]["fix"]["ref"] == 0, f"tek bulgu, parça 0: {[x['fix']['ref'] for x in h]}")
check(h and h[0]["turn"] > 150 and 0.002 < h[0]["len"] < 0.0035,
      f"dönüş {h[0]['turn']:.0f}°, boy {h[0]['len'] * 1000:.2f} mm" if h else "bulgu yok")
check(h and "kıvrılıyor" in h[0]["msg"], "mesaj kıvrılmayı söylüyor")

print("B) Sentetik")
def line(a, b):
    a, b = np.array(a, float), np.array(b, float)
    return [a, a + (b - a) / 3, a + 2 * (b - a) / 3, b]
def chain(xs):
    return [(i, line((xs[i], 0, 0), (xs[i + 1], 0, 0))) for i in range(len(xs) - 1)]
check(lf.hooks([chain([0, 1, 2, 3])], 0.001) == [], "eşit parçalar: bulgu yok")
check(lf.hooks([chain([0, 1, 1.03, 2])], 0.001) == [], "%3'lük düz kısa parça: bulgu yok (gerçek tasarım olabilir)")
r = lf.hooks([chain([0, 1, 1.01, 2])], 0.001)
check([x["fix"]["ref"] for x in r] == [1], "%1'lik düz parça: bildirilir")
hk = [np.array([1, 0, 0.]), np.array([1.02, 0.02, 0]), np.array([1.03, -0.02, 0]), np.array([1.03, 0, 0])]
r = lf.hooks([[(0, line((0, 0, 0), (1, 0, 0))), (1, hk), (2, line((1.03, 0, 0), (2, 0, 0)))]], 0.001)
check([x["fix"]["ref"] for x in r] == [1] and r[0]["turn"] >= 90, "%3'lük kanca: bildirilir")
check(lf.hooks([[(0, line((0, 0, 0), (0.001, 0, 0)))]], 0.001) == [], "tek parça: bulgu yok")
check(lf.turning(np.array(line((0, 0, 0), (1, 1, 0)))) < 0.01, "düz parçada dönüş ~0")

print("C) Karşılıklı kenar düğümleri")
so = G["_snap_opposite"]
pa = [("A", 0.0, 0.25, 0), ("A", 0.25, 1.0, 1)]
pb = [("B", 0.0, 0.7481, 0), ("B", 0.7481, 1.0, 1)]          # pa yönünde 0.2519
r = so(pa, pb)
check(abs(r[0][2] - 0.75) < 1e-12 and abs(r[1][1] - 0.75) < 1e-12, f"0.2519 → 0.25 hizalandı: {r}")
check(r[0][1] == 0.0 and r[1][2] == 1.0 and [x[3] for x in r] == [0, 1], "uçlar ve parça sırası aynı")
pb2 = [("B", 0.0, 0.6, 0), ("B", 0.6, 1.0, 1)]                  # 0.4: uzak
check(so(pa, pb2) == pb2, "uzak sınıra dokunulmaz")
pb3 = [("B", 0.0, 0.75, 0), ("B", 0.75, 1.0, 1)]
check(so(pa, pb3) == pb3, "zaten eşit sınır aynen kalır")
pa4 = [("A", 0.0, 0.25, 0), ("A", 0.25, 0.26, 1), ("A", 0.26, 1.0, 2)]
pb4 = [("B", 0.0, 0.74, 0), ("B", 0.74, 0.745, 1), ("B", 0.745, 1.0, 2)]
r = so(pa4, pb4)
s = [x[1] for x in r] + [r[-1][2]]
check(all(s[i] < s[i + 1] for i in range(len(s) - 1)), f"sıra korunur (artan): {s}")
check(so(pa, [("B", 0.0, 1.0, 0)]) == [("B", 0.0, 1.0, 0)], "tek parçalı kenar aynen kalır")

print("D) 3 kenarlı yamada taban (tepe karşısı)")
t2q = G["_tri_to_quad"]
def S(*ps): return [{"p": [tuple(map(float, p)) for p in ps]}]
# ince şerit: iki uzun kenar (biri çok eğri) + 2,5 cm'lik kısa kenar
A = (0, 0, 0); B = (0.70, 0, 0); C = (0.70, 0.025, 0)
long1 = S(A, (0.23, -0.12, 0), (0.47, -0.12, 0), B)            # en eğri: eski kural bunu taban yapardı
short = S(B, (0.70, 0.008, 0), (0.70, 0.017, 0), C)
long2 = S(C, (0.47, 0.03, 0), (0.23, 0.02, 0), A)
q = t2q([long1, short, long2])
check(q[0] is short, "şeritte taban kısa kenar (yan kenarlar iki uzun kenar)")
check(np.allclose(q[2][0]["p"][0], A), "tepe = kısa kenarın karşısındaki köşe")
# dengeli üçgen (halka testindeki düz yama gibi): eski kural (en eğri / en uzun) aynen
P0, P1, P2 = (0, 0, 0), (2.2, 0, 0), (0, 0.3, 1.0)
s0 = [{"p": list(map(tuple, line(P0, P1)))}]; s1 = [{"p": list(map(tuple, line(P1, P2)))}]
s2 = [{"p": list(map(tuple, line(P2, P0)))}]
q = t2q([s0, s1, s2])
check(q[0] is s1, "dengeli üçgende taban en uzun kenar (eski davranış)")
# kare→daire köşe yaması: eğri yay taban kalır
arc = S((1, 0, 0), (1, 0.55, 0), (0.55, 1, 0), (0, 1, 0))
e1 = S((0, 1, 0), (0, 0.67, 0.33), (0, 0.33, 0.67), (0, 0, 1)); e2 = S((0, 0, 1), (0.33, 0, 0.67), (0.67, 0, 0.33), (1, 0, 0))
q = t2q([e1, e2, arc])
check(q[0] is arc, "köşe yamasında taban eğri yay")

print("SONUÇ:", "tamam" if not fails else f"{fails} hata")
sys.exit(1 if fails else 0)
