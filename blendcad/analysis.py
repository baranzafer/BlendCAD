"""Yüzey analizi (v0.47.0): zebra ve eğrilik haritası.

Yüzey kalitesini gölgeye bakmadan görmek için (mühendislik programlarındaki zebra / eğrilik
analizi). Görünümün üstüne GPU ile çizilir; gövdenin malzemesine ve görünüm ayarlarına
dokunulmaz, her gölgeleme kipinde çalışır.

  Zebra     Sonsuz uzaktaki paralel ışık şeritlerinin yüzeydeki yansıması. Şeritler iki yüzey
            arasında kırılıyorsa birleşim keskin (G0), kesintisiz ama köşeli geçiyorsa teğet
            (G1), yumuşak akıyorsa eğrilik sürekli (G2). Şeritlerdeki dalga = yüzeydeki pürüz.
  Eğrilik   Ortalama eğrilik renk haritası (mavi: bir yöne, kırmızı: öbür yöne bükülme, beyaz:
            düz). Kıvrımlar ve yamanın ortasındaki çukur / tümsek renk lekesi olarak görünür.

Normaller gövde mesh'inin özel normalleridir (OCC yüzeyinin tam normali), eğrilik bunlardan
kenar başına (n_j − n_i)·(p_j − p_i) / |p_j − p_i|² ile tahmin edilir.
"""
import bpy
import gpu
import numpy as np
from gpu_extras.batch import batch_for_shader

AXES = {"X": (1.0, 0.0, 0.0), "Y": (0.0, 1.0, 0.0), "Z": (0.0, 0.0, 1.0)}
CURV_PCT = 95.0           # renk ölçeği: |eğrilik|'in bu yüzdeliği tam renk
DEPTH_PULL = 2e-5         # yüzey kendi gölgesiyle çakışmasın (kırpma uzayında öne çekme)

_handles = []
_cache = {}               # obje adı -> (anahtar, batch)
_shader = [None]

_VERT = """
void main()
{
    wpos = pos;
    wnor = nor;
    vcol = col;
    gl_Position = viewProjectionMatrix * vec4(pos, 1.0);
    gl_Position.z -= depthPull * gl_Position.w;
}
"""

_FRAG = """
void main()
{
    vec3 N = normalize(wnor);
    vec3 V = isPersp != 0 ? normalize(wpos - viewPos) : normalize(viewDir);
    if (dot(N, V) > 0.0) {
        N = -N;                                   /* izleyiciye dönük yüz */
    }
    float lit = 0.55 + 0.45 * max(dot(N, -V), 0.0);
    if (mode == 0) {
        vec3 R = reflect(V, N);
        float a = acos(clamp(dot(R, normalize(axis)), -1.0, 1.0)) * stripes;
        float v = sin(a);
        float w = max(fwidth(v), 1e-4);
        float c = mix(0.08, 0.95, smoothstep(-w, w, v));    /* kenarı yumuşatılmış şerit */
        fragColor = vec4(vec3(c) * (0.75 + 0.25 * lit), alpha);
    }
    else {
        fragColor = vec4(vcol * lit, alpha);
    }
}
"""


def _get_shader():
    if _shader[0] is not None:
        return _shader[0]
    info = gpu.types.GPUShaderCreateInfo()
    info.push_constant("MAT4", "viewProjectionMatrix")
    info.push_constant("VEC3", "viewPos")
    info.push_constant("VEC3", "viewDir")
    info.push_constant("VEC3", "axis")
    info.push_constant("INT", "isPersp")
    info.push_constant("INT", "mode")
    info.push_constant("FLOAT", "stripes")
    info.push_constant("FLOAT", "alpha")
    info.push_constant("FLOAT", "depthPull")
    info.vertex_in(0, "VEC3", "pos")
    info.vertex_in(1, "VEC3", "nor")
    info.vertex_in(2, "VEC3", "col")
    iface = gpu.types.GPUStageInterfaceInfo("blendcad_analysis")
    iface.smooth("VEC3", "wpos")
    iface.smooth("VEC3", "wnor")
    iface.smooth("VEC3", "vcol")
    info.vertex_out(iface)
    info.fragment_out(0, "VEC4", "fragColor")
    info.vertex_source(_VERT)
    info.fragment_source(_FRAG)
    _shader[0] = gpu.shader.create_from_info(info)
    return _shader[0]


def _corner_normals(me):
    n = len(me.loops)
    N = np.empty(n * 3, dtype=np.float64)
    try:
        me.corner_normals.foreach_get("vector", N)          # Blender 4.1+
    except Exception:
        me.calc_normals_split()
        me.loops.foreach_get("normal", N)
    return N.reshape(-1, 3)


def mean_curvature(V, N, E):
    """Köşe başına ortalama eğrilik tahmini (V: konum, N: birim normal, E: kenarlar)."""
    d = V[E[:, 1]] - V[E[:, 0]]
    ln2 = np.maximum(np.einsum("ij,ij->i", d, d), 1e-30)
    k = np.einsum("ij,ij->i", N[E[:, 1]] - N[E[:, 0]], d) / ln2
    acc = np.zeros(len(V))
    cnt = np.zeros(len(V))
    for c in (0, 1):
        np.add.at(acc, E[:, c], k)
        np.add.at(cnt, E[:, c], 1.0)
    return acc / np.maximum(cnt, 1.0)


def curvature_colors(H):
    """Ortalama eğrilikten mavi – beyaz – kırmızı renkler (ölçek: |H|'nin CURV_PCT yüzdeliği)."""
    s = float(np.percentile(np.abs(H), CURV_PCT)) if len(H) else 1.0
    x = np.clip(H / max(s, 1e-12), -1.0, 1.0)[:, None]
    white = np.array([0.92, 0.92, 0.92])
    red = np.array([0.90, 0.22, 0.18])
    blue = np.array([0.18, 0.38, 0.92])
    return np.where(x >= 0, white + x * (red - white), white - x * (blue - white))


def _build(ob):
    me = ob.data
    me.calc_loop_triangles()
    nv = len(me.vertices)
    V = np.empty(nv * 3, dtype=np.float64)
    me.vertices.foreach_get("co", V)
    V = V.reshape(-1, 3)
    LV = np.empty(len(me.loops), dtype=np.int64)
    me.loops.foreach_get("vertex_index", LV)
    LN = _corner_normals(me)
    LT = np.empty(len(me.loop_triangles) * 3, dtype=np.int64)
    me.loop_triangles.foreach_get("loops", LT)
    M = np.array(ob.matrix_world, dtype=np.float64)
    Nm = np.array(ob.matrix_world.to_3x3().inverted_safe().transposed(), dtype=np.float64)
    W = V @ M[:3, :3].T + M[:3, 3]
    WN = LN @ Nm.T
    WN /= np.maximum(np.linalg.norm(WN, axis=1), 1e-30)[:, None]
    # eğrilik köşe başına: aynı köşedeki köşe normallerinin ortalaması (yüzeyler arası
    # keskin kenarda iki normal ayrı; eğrilik yine de yama içinde doğru kalır)
    VN = np.zeros_like(W)
    np.add.at(VN, LV, WN)
    VN /= np.maximum(np.linalg.norm(VN, axis=1), 1e-30)[:, None]
    E = np.empty(len(me.edges) * 2, dtype=np.int64)
    me.edges.foreach_get("vertices", E)
    H = mean_curvature(W, VN, E.reshape(-1, 2)) if len(E) else np.zeros(len(W))
    col = curvature_colors(H)
    pos = W[LV[LT]].astype(np.float32)
    nor = WN[LT].astype(np.float32)
    cl = col[LV[LT]].astype(np.float32)
    return batch_for_shader(_get_shader(), "TRIS", {"pos": pos, "nor": nor, "col": cl})


def _key(ob):
    me = ob.data
    return (me.as_pointer(), len(me.vertices), len(me.loops),
            tuple(round(x, 6) for row in ob.matrix_world for x in row))


def _targets(sc):
    for ob in sc.objects:
        try:
            if ob.type == "MESH" and ob.cad.is_cad and ob.visible_get():
                yield ob
        except Exception:
            continue


def _draw():
    try:
        sc = bpy.context.scene
        mode = getattr(sc, "blendcad_analysis", "NONE")
        if mode == "NONE":
            return
        rv3d = bpy.context.region_data
        if rv3d is None:
            return
        sh = _get_shader()
        vinv = rv3d.view_matrix.inverted()
        gpu.state.depth_test_set("LESS_EQUAL")
        gpu.state.depth_mask_set(False)
        gpu.state.blend_set("ALPHA")
        sh.bind()
        sh.uniform_float("viewProjectionMatrix", rv3d.perspective_matrix)
        sh.uniform_float("viewPos", vinv.translation)
        sh.uniform_float("viewDir", -vinv.col[2].xyz)
        sh.uniform_float("axis", AXES.get(getattr(sc, "blendcad_zebra_axis", "Z"), AXES["Z"]))
        sh.uniform_int("isPersp", 1 if rv3d.is_perspective else 0)
        sh.uniform_int("mode", 0 if mode == "ZEBRA" else 1)
        sh.uniform_float("stripes", float(getattr(sc, "blendcad_zebra_count", 12)))
        sh.uniform_float("alpha", 1.0)
        sh.uniform_float("depthPull", DEPTH_PULL)
        for ob in _targets(sc):
            k = _key(ob)
            hit = _cache.get(ob.name)
            if hit is None or hit[0] != k:
                hit = (k, _build(ob))
                _cache[ob.name] = hit
            hit[1].draw(sh)
        gpu.state.blend_set("NONE")
        gpu.state.depth_mask_set(True)
        gpu.state.depth_test_set("NONE")
    except Exception as e:
        print("[BlendCAD] yüzey analizi çizilemedi:", e)


# ---------------------------------------------------------------- eğrilik tarağı (v0.47.1)
# Tel kafes eğrilerinde her örnekte eğrilik merkezinin tersine κ ile orantılı diş; dişlerin
# uçları zarf çizgisiyle birleşir. Zarf birleşimde kırılıyorsa eğrilik sıçrıyor (G1),
# sürekliyse G2. Ölçek: |κ|'nin COMB_PCT yüzdeliği eğri kutusunun COMB_LEN katı uzunlukta.
COMB_SAMPLES = 16         # segment başına diş
COMB_PCT = 95.0
COMB_LEN = 0.12
COL_COMB = (0.95, 0.55, 0.15, 0.55)
COL_ENV = (1.0, 0.7, 0.25, 0.95)
_comb_cache = {}          # obje adı -> (anahtar, (diş çizgileri, zarf çizgileri))


def _comb_curves(sc):
    out = []
    for ob in _targets(sc):
        try:
            from . import core
            out += [w for w in core.wire_objects(ob.cad) if w.type == "CURVE"]
        except Exception:
            continue
    for ob in bpy.context.selected_objects:
        if ob.type == "CURVE":
            out.append(ob)
    seen, res = set(), []
    for ob in out:
        if ob.name not in seen and ob.visible_get():
            seen.add(ob.name)
            res.append(ob)
    return res


def _spline_arrays(sp):
    bp = sp.bezier_points
    n = len(bp)
    co, hl, hr = (np.empty(n * 3) for _ in range(3))
    bp.foreach_get("co", co)
    bp.foreach_get("handle_left", hl)
    bp.foreach_get("handle_right", hr)
    return co.reshape(-1, 3), hl.reshape(-1, 3), hr.reshape(-1, 3)


def _comb_build(ob, scale):
    from . import curvemath as cm
    M = np.array(ob.matrix_world, dtype=np.float64)
    data = []                                      # [(noktalar, eğrilik vektörleri)] spline
    for sp in ob.data.splines:
        if sp.type != "BEZIER" or len(sp.bezier_points) < 2:
            continue
        co, hl, hr = _spline_arrays(sp)
        co, hl, hr = (X @ M[:3, :3].T + M[:3, 3] for X in (co, hl, hr))
        n = len(co)
        nseg = n if sp.use_cyclic_u else n - 1
        ts = np.linspace(0.0, 1.0, COMB_SAMPLES + 1)
        for k in range(nseg):                      # segment başına ayrı: birleşim sıçraması görünsün
            j = (k + 1) % n
            P = np.array([co[k], hr[k], hl[j], co[j]])
            data.append((np.array([cm.bez(P, t) for t in ts]),
                         np.array([cm.curvature_vec(P, t) for t in ts])))
    if not data:
        return None
    allp = np.vstack([d[0] for d in data])
    size = float(np.linalg.norm(np.ptp(allp, axis=0)))
    kmag = np.concatenate([np.linalg.norm(d[1], axis=1) for d in data])
    ref = float(np.percentile(kmag, COMB_PCT)) if len(kmag) else 0.0
    if ref < 1e-12 or size < 1e-12:
        return None
    L = scale * COMB_LEN * size / ref
    teeth, env = [], []
    for X, K in data:
        T = X - K * L                              # eğrilik merkezinin tersi yönde
        for p, q in zip(X, T):
            teeth += [p, q]
        for a, b in zip(T[:-1], T[1:]):
            env += [a, b]
    return np.array(teeth, dtype=np.float32), np.array(env, dtype=np.float32)


def _comb_key(ob, scale):
    vals = []
    for sp in ob.data.splines:
        if sp.type == "BEZIER":
            co, hl, hr = _spline_arrays(sp)
            vals.append((len(co), round(float(co.sum() + hl.sum() + hr.sum()), 7),
                         round(float((hl * hl).sum() + (hr * hr).sum()), 7), sp.use_cyclic_u))
    return (tuple(vals), tuple(round(x, 6) for row in ob.matrix_world for x in row),
            round(scale, 4))


def _draw_comb():
    try:
        sc = bpy.context.scene
        if not getattr(sc, "blendcad_comb", False):
            return
        region = bpy.context.region
        scale = float(getattr(sc, "blendcad_comb_scale", 1.0))
        sh = gpu.shader.from_builtin("POLYLINE_UNIFORM_COLOR")
        gpu.state.blend_set("ALPHA")
        gpu.state.depth_test_set("NONE")
        sh.bind()
        sh.uniform_float("viewportSize", (region.width, region.height))
        for ob in _comb_curves(sc):
            k = _comb_key(ob, scale)
            hit = _comb_cache.get(ob.name)
            if hit is None or hit[0] != k:
                built = _comb_build(ob, scale)
                hit = (k, None if built is None else (
                    batch_for_shader(sh, "LINES", {"pos": built[0]}),
                    batch_for_shader(sh, "LINES", {"pos": built[1]})))
                _comb_cache[ob.name] = hit
            if hit[1] is None:
                continue
            sh.uniform_float("lineWidth", 1.0)
            sh.uniform_float("color", COL_COMB)
            hit[1][0].draw(sh)
            sh.uniform_float("lineWidth", 2.0)
            sh.uniform_float("color", COL_ENV)
            hit[1][1].draw(sh)
        gpu.state.blend_set("NONE")
    except Exception as e:
        print("[BlendCAD] eğrilik tarağı çizilemedi:", e)


def _on_depsgraph(scene, depsgraph):
    """Gövde mesh'i yeniden yazılınca önbellek düşer (anahtar köşe sayısını görmeyebilir)."""
    if not _cache:
        return
    for u in depsgraph.updates:
        if u.is_updated_geometry:
            name = getattr(u.id, "name", None)
            _cache.pop(name, None)
            for ob_name in [n for n in _cache
                            if bpy.data.objects.get(n) is not None and
                            bpy.data.objects[n].data == u.id]:
                _cache.pop(ob_name, None)


def _redraw(self, context):
    for win in context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == "VIEW_3D":
                area.tag_redraw()


def register():
    S = bpy.types.Scene
    S.blendcad_analysis = bpy.props.EnumProperty(
        name="Yüzey Analizi", description="Gövde yüzeylerinin kalitesini görünümde göster",
        items=[("NONE", "Kapalı", "Analiz yok"),
               ("ZEBRA", "Zebra", "Paralel ışık şeritlerinin yansıması: şeritler kırılıyorsa "
                "keskin, köşeli dönüyorsa teğet, yumuşak akıyorsa eğrilik sürekli birleşim; "
                "dalgalanma yüzeydeki pürüzdür"),
               ("CURV", "Eğrilik", "Ortalama eğrilik haritası (mavi / beyaz / kırmızı): "
                "çukur, tümsek ve kıvrımlar renk lekesi olarak görünür")],
        default="NONE", update=_redraw)
    S.blendcad_zebra_count = bpy.props.IntProperty(
        name="Şerit Sayısı", default=12, min=2, max=60, update=_redraw)
    S.blendcad_zebra_axis = bpy.props.EnumProperty(
        name="Şerit Yönü", description="Şeritlerin dizildiği eksen (ışık şeritleri bu eksene "
        "göre halka halka)", items=[(k, k, "") for k in AXES], default="Z", update=_redraw)
    S.blendcad_comb = bpy.props.BoolProperty(
        name="Eğrilik Tarağı", description="Tel kafes eğrilerinde eğrilik tarağı: dişler "
        "eğrilikle orantılı; zarf birleşimde kırılıyorsa eğrilik sıçrıyor (Telleri "
        "Düzgünleştir ile G2 yapılır)", default=False, update=_redraw)
    S.blendcad_comb_scale = bpy.props.FloatProperty(
        name="Tarak Ölçeği", default=1.0, min=0.05, max=20.0, update=_redraw)
    _handles.append(bpy.types.SpaceView3D.draw_handler_add(_draw, (), "WINDOW", "POST_VIEW"))
    _handles.append(bpy.types.SpaceView3D.draw_handler_add(_draw_comb, (), "WINDOW",
                                                           "POST_VIEW"))
    if _on_depsgraph not in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.append(_on_depsgraph)


def unregister():
    while _handles:
        try:
            bpy.types.SpaceView3D.draw_handler_remove(_handles.pop(), "WINDOW")
        except Exception:
            pass
    if _on_depsgraph in bpy.app.handlers.depsgraph_update_post:
        bpy.app.handlers.depsgraph_update_post.remove(_on_depsgraph)
    _cache.clear()
    _comb_cache.clear()
    _shader[0] = None
    for p in ("blendcad_analysis", "blendcad_zebra_count", "blendcad_zebra_axis",
              "blendcad_comb", "blendcad_comb_scale"):
        try:
            delattr(bpy.types.Scene, p)
        except Exception:
            pass
