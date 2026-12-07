# v0.41.0: Yüzeyde çiz (AutoGrid) — imleç bir modelin üstündeyse nokta yüzeye konur, çizim
# düzlemi teğet düzlem olur; modelin köşe / kenar ortası / kenarlarına yapışılır (F9)
exec(open("t83.py").read().split('print("A)')[0])
from blendcad import meshsnap
from blendcad import draw_snapctl

# ---- sahte referans model: 3×3 köşeli "çatı", ortası (2, 2) yüksek; dünya matrisi z + 0.5
XS = (0.0, 2.0, 4.0)
CO = []
for j, y in enumerate(XS):
    for i, x in enumerate(XS):
        CO.append((x, y, 2.0 if (i, j) == (1, 1) else 0.0))
TRIS = []
for j in range(2):
    for i in range(2):
        a, b, c, d = j * 3 + i, j * 3 + i + 1, (j + 1) * 3 + i + 1, (j + 1) * 3 + i
        TRIS += [(a, b, c), (a, c, d)]
MAT = [[1, 0, 0, 0], [0, 1, 0, 0], [0, 0, 1, 0.5], [0, 0, 0, 1]]

class Arr:
    def __init__(s, items, attrs): s.items, s.attrs = items, attrs
    def __len__(s): return len(s.items)
    def foreach_get(s, name, out):
        out[:] = np.asarray(s.attrs[name], dtype=out.dtype).ravel()

loops = [v for t in TRIS for v in t]
ME = NS(vertices=Arr(CO, {"co": CO}), loops=Arr(loops, {"vertex_index": loops}),
        polygons=Arr(TRIS, {"loop_start": [3 * k for k in range(len(TRIS))],
                            "loop_total": [3] * len(TRIS)}))
OBJ = NS(type="MESH", display_type="SOLID", name="Ref", data=ME)
OBJ.evaluated_get = lambda dg: OBJ
W = np.array(CO) + np.array([0, 0, 0.5])
calls = []

def ray_cast(dg, ro, rd):
    calls.append(1)
    x, y = float(ro[0]), float(ro[1])
    best = None
    for k, (a, b, c) in enumerate(TRIS):
        A, B, C = W[a], W[b], W[c]
        m = np.array([[B[0] - A[0], C[0] - A[0]], [B[1] - A[1], C[1] - A[1]]])
        try:
            u, v = np.linalg.solve(m, [x - A[0], y - A[1]])
        except np.linalg.LinAlgError:
            continue
        if u < -1e-9 or v < -1e-9 or u + v > 1 + 1e-9:
            continue
        p = A + u * (B - A) + v * (C - A)
        n = np.cross(B - A, C - A); n /= np.linalg.norm(n)
        if best is None or p[2] > best[1][2]:
            best = (True, tuple(p), tuple(n), k, OBJ, MAT)
    return best or (False, None, None, None, None, None)

ctx.scene.ray_cast = ray_cast
ctx.scene.blendcad_snap_points = ctx.scene.blendcad_snap_edges = True
ctx.scene.blendcad_snap_guides = False; ctx.scene.blendcad_grid_snap = False
ctx.scene.blendcad_autogrid = False
op.grid_on = False
near = lambda a, b, e=1e-6: float(np.linalg.norm(np.asarray(a, float) - np.asarray(b, float))) <= e

print("A) Saf yardımcı: topoloji ve yakalama")
topo = meshsnap.Topo(CO, loops, [3 * k for k in range(len(TRIS))], [3] * len(TRIS))
check(topo.ring(0) == [0, 1, 2, 3, 4, 6, 7], f"köşe paylaşan yüzler komşu {topo.ring(0)}")
vi, E = topo.candidates(1)
check(set(vi.tolist()) == set(range(9)) - {2} and len(E) == 14 and all(a < b for a, b in E),
      f"aday köşe / kenar {vi.tolist()} / {len(E)}")
proj = lambda P: (np.asarray(P)[:, :2] * 50 + 500, np.ones(len(P), bool))
r = meshsnap.pick(W, np.array([[0, 1]]), (500 + 1.0 * 50, 500 + 0.1 * 50), np.array([1.0, 0.1, 50]),
                  np.array([0, 0, -1.0]), proj, 24, 12)
check(r is not None and r[1] == "Orta" and near(r[0], (1, 0, 0.5)), f"kenar ortası {r and r[:3]}")
r = meshsnap.pick(W, np.array([[0, 1]]), (500 + 0.6 * 50, 500 + 0.1 * 50), np.array([0.6, 0.1, 50]),
                  np.array([0, 0, -1.0]), proj, 24, 12, pts_on=False)
check(r is not None and r[1] == "Kenar" and near(r[0], (0.6, 0, 0.5)), f"kenar {r and r[:3]}")

print("B) F9: aç / kapa, yakalama çubuğu")
reset(); op._set_plane("AUTO")
check(not op.snap_surf, "başta kapalı")
key("F9")
check(op.snap_surf and ctx.scene.blendcad_autogrid, "F9 açar (sahne ayarına da yazılır)")
check("Yüzeyde çiz açık" in op.msg, f"durum iletisi: {op.msg}")
check(any(i[4] == "surf" for i in op._sbar_items()), "yakalama çubuğunda Yüzey düğmesi")
check(draw_snapctl.SNAP_KEYS["F9"] == "surf", "F9 kısayolu")

print("C) Yüzey noktası ve teğet düzlem")
c = move((1.4, 0.6))
check(near(c, (1.4, 0.6, 1.1)), f"nokta yüzeyde {c}")
check(op.info and op.info["kind"] == "Yüzey" and op.snap_kind is None, f"Yüzey {op.info and op.info['kind']}")
n = op.surf["plane"].n
check(near(n, np.array([0, -1, 1]) / 2 ** 0.5), f"teğet düzlem normali {n}")
import blendcad.draw_surface as dsurf
drawn = []
_p0, dsurf._poly = dsurf._poly, lambda pts, *a, **k: drawn.append(pts)
op._draw_surface2d(region)                     # imleçte teğet düzlemde küçük ızgara
dsurf._poly = _p0
check(len(drawn) == 19, f"ızgara çizgileri + normal oku ({len(drawn)})")
c = move((2.2, 0.15))
check(near(c, (2, 0, 0.5)) and op.snap_kind == "Uç" and op.surf_label == "Model köşesi",
      f"model köşesi (mıknatıs) {c} {op.snap_kind}")
c = move((3.05, 0.2))
check(near(c, (3, 0, 0.5)) and op.snap_kind == "Orta" and op.surf_label == "Model kenar ortası",
      f"kenar ortası {c}")
c = move((3.5, 0.12))
check(near(c, (3.5, 0, 0.5)) and op.snap_kind == "Kenar", f"model kenarı {c} {op.snap_kind}")
c = move((2.2, 0.15), ctrl=True)
check(near(c, (2.2, 0.15, 0.5)) and op.snap_kind is None and op.surf is not None,
      f"Ctrl: yakalama yok, yüzey izlenir {c}")
key("F6")                                      # kenar yakalaması kapalı
c = move((3.5, 0.12))
check(near(c, (3.5, 0.12, 0.5)) and op.snap_kind is None, f"F6 kapalı: kenara yapışmaz {c}")
key("F6")

print("D) Model üstünde çizgi")
click((1.4, 0.6))
check(op.start is not None and near(op.start, (1.4, 0.6, 1.1)), f"ilk nokta yüzeyde {op.start}")
check(near(op.plane.n, np.array([0, -1, 1]) / 2 ** 0.5) and near(op.plane.o, (1.4, 0.6, 1.1)),
      "zincir düzlemi teğet düzlem")
click((2.2, 0.15))
check(near(op.plane.o, (2, 0, 0.5)), f"düzlem son noktaya taşındı {op.plane.o}")
c = move((3.05, 2.2))                          # yüksek orta köşeye doğru, ikinci hücrede
check(op.preview and near(op.preview[0]["p"][0], (2, 0, 0.5)), "önizleme son noktadan")
click((2.15, 2.1))                             # orta tepe köşesi (2, 2, 2.5)
key("RET")
st = op.sketch[-1]
pts = [st["segs"][0]["p"][0]] + [sg["p"][3] for sg in st["segs"]]
check(len(st["segs"]) == 2 and near(pts[0], (1.4, 0.6, 1.1)) and near(pts[1], (2, 0, 0.5)) and
      near(pts[2], (2, 2, 2.5)), f"noktalar modelin üstünde {np.round(pts, 3).tolist()}")

print("E) Model dışı ve kilitli düzlem")
reset(); op._set_plane("AUTO")
c = move((-3, -3))
check(op.surf is None and (op.info or {}).get("kind") != "Yüzey", "model dışında her zamanki düzlem")
op._set_plane("XY")
c = move((1.4, 0.6))
check(op.surf is None and abs(c[2]) < 1e-9, f"Shift+Z (XY) seçiliyken yüzey izlenmez {c}")
op._set_plane("AUTO")
op.axis_lock = None

print("F) Daire: düzlemi yüzeyin teğet düzlemi")
op._set_tool(ctx, "CIRCLE")
click((1.4, 0.6))
check(op.shape_plane is not None and near(op.shape_plane.n, np.array([0, -1, 1]) / 2 ** 0.5),
      f"daire teğet düzlemde {op.shape_plane and op.shape_plane.n}")
move((1.6, 0.6))
check(op.surf is None, "ikinci adımda (yarıçap) yüzey izlenmez")
key("ESC")

print("G) F9 kapalı")
reset(); op._set_plane("AUTO")
key("F9")
check(not op.snap_surf and not ctx.scene.blendcad_autogrid, "F9 kapatır")
move((1.4, 0.6))
check(op.surf is None, "kapalıyken yüzey izlenmez")
print("SONUÇ: tamam")
