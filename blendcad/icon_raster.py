"""Pürüzsüz simge çizimi (v0.49.0).

v0.50.0: renkli ve kendi kalınlığı olan katmanlar (kullanıcı simgeleri).

Eskiden simgeler her parça ayrı bir GPU çizgisi olarak çiziliyordu: parçaların birleştiği
yerlerde çentik ve üst üste binme, küçük boyda tırtıklı görünüm. Şimdi simge, her pikselin
çizgilere uzaklığından hesaplanan bir alfa maskesine dökülür (yuvarlak uç ve birleşim, tam
kenar yumuşatma) ve doku olarak önbellekte tutulur; renk çizerken verilir.

mask() yalnızca numpy kullanır (testte Blender'sız denetlenir); draw() gpu ister.
"""

import math

import numpy as np

_CACHE = {}
_TEX = {}
_LIMIT = 3000
_SHADER = [None]


def mask(segs, half, width, fx=0.0, fy=0.0, N=None):
    """[-1,1]² parçalarını alfa maskesine dök.

    half: simgenin yarı boyu (px), width: çizgi kalınlığı (px), fx / fy: piksel altı kayma.
    Dönüş: (N, alfa dizisi N×N, satır 0 = alt).
    """
    if N is None:
        N = int(math.ceil(2 * half + width + 3))
    if not segs:
        return N, np.zeros((N, N), np.float32)
    c = N / 2.0
    p = np.asarray(segs, dtype=np.float64).reshape(-1, 2, 2)
    a = p[:, 0, :] * half + (c + fx, c + fy)
    b = p[:, 1, :] * half + (c + fx, c + fy)
    ys, xs = np.mgrid[0:N, 0:N]
    px = xs.ravel()[:, None] + 0.5
    py = ys.ravel()[:, None] + 0.5
    dx, dy = (b - a)[:, 0][None, :], (b - a)[:, 1][None, :]
    ll = dx * dx + dy * dy
    ll[ll == 0] = 1e-12
    t = np.clip(((px - a[:, 0][None, :]) * dx + (py - a[:, 1][None, :]) * dy) / ll, 0.0, 1.0)
    qx = a[:, 0][None, :] + t * dx - px
    qy = a[:, 1][None, :] + t * dy - py
    d = np.sqrt((qx * qx + qy * qy).min(axis=1))
    alpha = np.clip(width / 2.0 + 0.5 - d, 0.0, 1.0).astype(np.float32)
    return N, alpha.reshape(N, N)


def _key(name, half, width, fx, fy):
    from . import icon_store
    return (name, round(half * 4) / 4, round(width * 20) / 20, round(fx * 4) / 4,
            round(fy * 4) / 4, icon_store.VERSION[0])


def compose(layers, half, width, fx=0.0, fy=0.0):
    """Katmanlar -> (N, taban alfa N×N, renkli RGBA N×N×4 ya da None).

    Rengi olmayan katmanlar tabana (çizerken şeridin simge rengiyle boyanır), renkli
    katmanlar sırayla üst üste (düz alfa, 'over') renkli dokuya gider.
    """
    N = int(math.ceil(2 * half + width * max([1.0] + [l[2] for l in layers]) + 3))
    base = np.zeros((N, N), np.float32)
    rgba = None
    for segs, col, mult in layers:
        if not segs:
            continue
        _n, a = mask(segs, half, width * mult, fx, fy, N)
        if col is None:
            np.maximum(base, a, out=base)
            continue
        if rgba is None:
            rgba = np.zeros((N, N, 4), np.float32)
        A = rgba[:, :, 3]
        out_a = a + A * (1.0 - a)
        safe = np.where(out_a > 1e-6, out_a, 1.0)
        for k in range(3):
            rgba[:, :, k] = (col[k] * a + rgba[:, :, k] * A * (1.0 - a)) / safe
        rgba[:, :, 3] = out_a
    return N, base, rgba


def raster(name, half, width, fx=0.0, fy=0.0, layers=None):
    from .ribbon_icons import icon_layers
    k = _key(name, half, width, fx, fy)
    hit = _CACHE.get(k)
    if hit is None:
        if len(_CACHE) > _LIMIT:
            _CACHE.clear()
        hit = compose(icon_layers(name) if layers is None else layers, k[1], k[2], k[3], k[4])
        _CACHE[k] = hit
    return k, hit


def clear():
    _CACHE.clear()
    _TEX.clear()


def _shader():
    import gpu
    if _SHADER[0] is None:
        _SHADER[0] = gpu.shader.from_builtin("IMAGE_COLOR")
    return _SHADER[0]


def _texture(k, rgba):
    import gpu
    tex = _TEX.get(k)
    if tex is None:
        if len(_TEX) > _LIMIT:
            _TEX.clear()
        N = rgba.shape[0]
        buf = gpu.types.Buffer("FLOAT", N * N * 4, rgba.ravel().tolist())
        tex = gpu.types.GPUTexture((N, N), format="RGBA16F", data=buf)
        _TEX[k] = tex
    return tex


def _white(alpha):
    rgba = np.ones(alpha.shape + (4,), np.float32)
    rgba[:, :, 3] = alpha
    return rgba


def draw(name, cx, cy, size, color, width, layers=None):
    """Simgeyi (cx, cy) merkezli, size boyunda, width kalınlıkta çiz. False: çizilemedi.

    layers verilirse (düzenleyicinin canlı önizlemesi) ad yalnızca önbellek anahtarıdır."""
    from gpu_extras.batch import batch_for_shader
    try:
        import gpu
        from .ribbon_icons import icon_layers
        if layers is None:
            layers = icon_layers(name)
        hq = round(size * 0.5 * 4) / 4
        wq = round(width * 20) / 20
        N = int(math.ceil(2 * hq + wq * max([1.0] + [l[2] for l in layers]) + 3))
        ox, oy = math.floor(cx - N / 2.0), math.floor(cy - N / 2.0)
        fx, fy = cx - N / 2.0 - ox, cy - N / 2.0 - oy
        k, (N, base, rgba) = raster(name, size * 0.5, width, fx, fy, layers)
        sh = _shader()
        prev = gpu.state.blend_get()
        gpu.state.blend_set("ALPHA")
        x1, y1 = ox + N, oy + N
        pos = ((ox, oy), (x1, oy), (x1, y1), (ox, oy), (x1, y1), (ox, y1))
        uv = ((0, 0), (1, 0), (1, 1), (0, 0), (1, 1), (0, 1))
        batch = batch_for_shader(sh, "TRIS", {"pos": pos, "texCoord": uv})
        sh.bind()
        if base.any():
            sh.uniform_sampler("image", _texture(k + ("b",), _white(base)))
            sh.uniform_float("color", tuple(color))
            batch.draw(sh)
        if rgba is not None:
            # renkli katman: şeridin durumu (sönük / seçili) yalnız parlaklığını etkiler
            lum = 0.3 * color[0] + 0.59 * color[1] + 0.11 * color[2]
            f = max(0.35, min(1.0, lum / 0.88))
            sh.uniform_sampler("image", _texture(k + ("c",), rgba))
            sh.uniform_float("color", (f, f, f, color[3] if len(color) > 3 else 1.0))
            batch.draw(sh)
        gpu.state.blend_set(prev)
        return True
    except Exception as e:  # pragma: no cover - yalnızca Blender'da
        print("[BlendCAD] simge çizilemedi:", name, e)
        return False
