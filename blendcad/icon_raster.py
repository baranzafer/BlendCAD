"""Pürüzsüz simge çizimi (v0.49.0).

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


def mask(segs, half, width, fx=0.0, fy=0.0):
    """[-1,1]² parçalarını alfa maskesine dök.

    half: simgenin yarı boyu (px), width: çizgi kalınlığı (px), fx / fy: piksel altı kayma.
    Dönüş: (N, alfa dizisi N×N, satır 0 = alt).
    """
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
    from . import icon_svg
    return (name, round(half * 4) / 4, round(width * 20) / 20, round(fx * 4) / 4,
            round(fy * 4) / 4, icon_svg.VERSION[0])


def raster(name, half, width, fx=0.0, fy=0.0, segs=None):
    from .ribbon_icons import icon_lines
    k = _key(name, half, width, fx, fy)
    hit = _CACHE.get(k)
    if hit is None:
        if len(_CACHE) > _LIMIT:
            _CACHE.clear()
        hit = mask(icon_lines(name) if segs is None else segs, k[1], k[2], k[3], k[4])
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


def _texture(k, N, alpha):
    import gpu
    tex = _TEX.get(k)
    if tex is None:
        if len(_TEX) > _LIMIT:
            _TEX.clear()
        rgba = np.ones((N, N, 4), np.float32)
        rgba[:, :, 3] = alpha
        buf = gpu.types.Buffer("FLOAT", N * N * 4, rgba.ravel().tolist())
        tex = gpu.types.GPUTexture((N, N), format="RGBA16F", data=buf)
        _TEX[k] = tex
    return tex


def draw(name, cx, cy, size, color, width, segs=None):
    """Simgeyi (cx, cy) merkezli, size boyunda, width kalınlıkta çiz. False: çizilemedi.

    segs verilirse ad yerine bu parçalar çizilir (ad yalnızca önbellek anahtarıdır)."""
    from gpu_extras.batch import batch_for_shader
    try:
        half = size * 0.5
        N = int(math.ceil(2 * (round(half * 4) / 4) + round(width * 20) / 20 + 3))
        x0f, y0f = cx - N / 2.0, cy - N / 2.0
        x0, y0 = math.floor(x0f), math.floor(y0f)
        k, (N, alpha) = raster(name, half, width, x0f - x0, y0f - y0, segs)
        tex = _texture(k, N, alpha)
        sh = _shader()
        x1, y1 = x0 + N, y0 + N
        pos = ((x0, y0), (x1, y0), (x1, y1), (x0, y0), (x1, y1), (x0, y1))
        uv = ((0, 0), (1, 0), (1, 1), (0, 0), (1, 1), (0, 1))
        batch = batch_for_shader(sh, "TRIS", {"pos": pos, "texCoord": uv})
        import gpu
        prev = gpu.state.blend_get()
        gpu.state.blend_set("ALPHA")
        sh.bind()
        sh.uniform_sampler("image", tex)
        sh.uniform_float("color", tuple(color))
        batch.draw(sh)
        gpu.state.blend_set(prev)
        return True
    except Exception as e:  # pragma: no cover - yalnızca Blender'da
        print("[BlendCAD] simge çizilemedi:", name, e)
        return False
