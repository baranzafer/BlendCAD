"""BlendCAD önyüz simgeleri: BlendCAD'in çizgi simgelerini Surface Mesh tasarım diliyle PNG'ye çizer.

Kaynak: blendcad/ribbon_icons.icon_lines (segment çiftleri, [-1,1]² içinde).
Görünüm (Surface Mesh simgelerinden örneklendi): açık mavi-gri, yukarıdan aşağı hafif
gradyanlı kalın yuvarlak çizgiler; "konu" çizgisi turuncu (247,178,68); düğüm noktaları
turuncu benek; ince koyu dış hat okunurluk için.

Çalıştırma (bpy ortamı: palette modülü blf/gpu içe aktarır):
    python onyuz/tools/make_icons.py <depo_kökü> <çıkış_klasörü> [--sheet önizleme.png]
"""

import math
import os
import sys

from PIL import Image, ImageDraw, ImageFilter

SIZE = 96                     # PNG kenarı (piksel)
SS = 6                        # süper örnekleme
LIGHT_TOP = (222, 233, 246)
LIGHT_BOT = (190, 204, 220)
ACCENT = (247, 178, 68)
OUTLINE = (12, 14, 18, 170)
STROKE = 0.085                # çizgi kalınlığı (kenarın oranı)
MARGIN = 0.10

# Turuncu yapılacak zincirler (simge adı -> zincir sırası; -1 son zincir).
# Verilmeyenlerde kural: birden çok zincir varsa son zincir turuncu.
ACCENT_OVERRIDE = {
    "FINISH": [0], "LINE": [0], "CV": "all", "FIT": "all", "PEN": "all",
}
# Hiç turuncu olmayacaklar (simge tek parça olduğunda gri kalsın istenenler)
NO_ACCENT = set()


def chains(segs):
    """Segment çiftlerini sırayı koruyarak zincirlere ayırır."""
    out = []
    pts = list(segs)
    for i in range(0, len(pts) - 1, 2):
        a, b = pts[i], pts[i + 1]
        if out and _same(out[-1][-1], a):
            out[-1].append(b)
        else:
            out.append([a, b])
    return out


def _same(p, q, eps=1e-6):
    return abs(p[0] - q[0]) < eps and abs(p[1] - q[1]) < eps


def _length(c):
    return sum(math.dist(c[i], c[i + 1]) for i in range(len(c) - 1))


def groups(ch, eps=1e-3):
    """Birbirine dokunan zincirleri (uç ya da köşe paylaşan) gruplar; ilk görünüş sırasıyla."""
    par = list(range(len(ch)))

    def find(i):
        while par[i] != i:
            par[i] = par[par[i]]
            i = par[i]
        return i
    for i in range(len(ch)):
        for j in range(i):
            if any(math.dist(p, q) < eps for p in ch[i] for q in ch[j]):
                par[find(i)] = find(j)
    order = []
    for i in range(len(ch)):
        r = find(i)
        if r not in order:
            order.append(r)
    return [[i for i in range(len(ch)) if find(i) == r] for r in order]


def accent_set(name, ch):
    n = len(ch)
    o = ACCENT_OVERRIDE.get(name)
    if name in NO_ACCENT:
        return set()
    if o == "all":
        return set(range(n))
    if o is not None:
        return {k % n for k in o}
    gs = groups(ch)
    if len(gs) < 2:
        return set()
    total = sum(_length(c) for c in ch) or 1.0
    last = gs[-1]
    share = sum(_length(ch[i]) for i in last) / total
    if share < 0.08 or share > 0.7:
        return set()
    return set(last)


def render(lines, name):
    S = SIZE * SS
    k = S * (1.0 - 2 * MARGIN) / 2.0

    def px(p):
        return (S / 2 + p[0] * k, S / 2 - p[1] * k)

    ch = chains(lines)
    acc = accent_set(name, ch)
    w = max(2, int(S * STROKE))
    # 1) koyu dış hat
    out = Image.new("L", (S, S), 0)
    d = ImageDraw.Draw(out)
    for c in ch:
        P = [px(p) for p in c]
        d.line(P, fill=255, width=w + int(S * 0.045), joint="curve")
        for p in (P[0], P[-1]):
            r = (w + S * 0.045) / 2
            d.ellipse((p[0] - r, p[1] - r, p[0] + r, p[1] + r), fill=255)
    # 2) açık ve turuncu çizgi maskeleri
    light = Image.new("L", (S, S), 0)
    accm = Image.new("L", (S, S), 0)
    dl, da = ImageDraw.Draw(light), ImageDraw.Draw(accm)
    for i, c in enumerate(ch):
        P = [px(p) for p in c]
        dd = da if i in acc else dl
        dd.line(P, fill=255, width=w, joint="curve")
        for p in (P[0], P[-1]):
            r = w / 2
            dd.ellipse((p[0] - r, p[1] - r, p[0] + r, p[1] + r), fill=255)
    # turuncu, açığın üstünde: açık maskeden turuncuyu çıkar
    light = Image.composite(Image.new("L", (S, S), 0), light, accm)
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    shadow = Image.new("RGBA", (S, S), OUTLINE)
    img.paste(shadow, (0, 0), out)
    grad = Image.new("RGBA", (S, S))
    gd = ImageDraw.Draw(grad)
    for y in range(S):
        t = y / (S - 1)
        col = tuple(int(LIGHT_TOP[j] + (LIGHT_BOT[j] - LIGHT_TOP[j]) * t) for j in range(3))
        gd.line([(0, y), (S, y)], fill=col + (255,))
    img.paste(grad, (0, 0), light)
    img.paste(Image.new("RGBA", (S, S), ACCENT + (255,)), (0, 0), accm)
    return img.resize((SIZE, SIZE), Image.LANCZOS)


def main():
    root, dest = sys.argv[1], sys.argv[2]
    sheet = None
    if "--sheet" in sys.argv:
        sheet = sys.argv[sys.argv.index("--sheet") + 1]
    sys.path.insert(0, root)
    from blendcad import ribbon_data as rd, ribbon_icons as ri
    names = []
    for b in rd.all_buttons():
        for x in [b] + list(b["variants"]):
            if x["icon"] not in names:
                names.append(x["icon"])
    os.makedirs(dest, exist_ok=True)
    imgs = []
    for n in names:
        im = render(ri.icon_lines(n), n)
        im.save(os.path.join(dest, n + ".png"))
        imgs.append((n, im))
    print(len(imgs), "simge yazıldı")
    make_logo(os.path.join(dest, "logo.png"))
    if sheet:
        cols = 12
        cw, chh = SIZE + 24, SIZE + 30
        rows = math.ceil(len(imgs) / cols)
        sh = Image.new("RGB", (cols * cw, rows * chh), (51, 51, 51))
        dr = ImageDraw.Draw(sh)
        for i, (n, im) in enumerate(imgs):
            x, y = (i % cols) * cw + 12, (i // cols) * chh + 4
            dr.rounded_rectangle((x - 6, y - 2, x + SIZE + 6, y + SIZE + 2), 8, fill=(40, 40, 40))
            sh.paste(im, (x, y), im)
            dr.text((x - 4, y + SIZE + 6), n[:16], fill=(200, 200, 200))
        sh.save(sheet)


def make_logo(out_path, font_path="/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"):
    """Panel başlığı (254×128): üstte dört kenarlı yama, altında 'BlendCAD'."""
    from PIL import ImageFont
    K = 4
    W, H = 254 * K, 128 * K
    im = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    cx, cy, rx, ry = 127 * K, 38 * K, 48 * K, 22 * K

    def P(u, v):
        x = cx + (u - 0.5) * 2 * rx + (v - 0.5) * 0.30 * rx
        y = cy + (v - 0.5) * 2 * ry - 0.35 * ry * math.sin(math.pi * u) * (1.4 - v)
        return x, y
    n = 6
    for k in range(n + 1):
        t = k / n
        edge = k in (0, n)
        col = (247, 178, 68, 255) if edge else (205, 218, 232, 255)
        w = int((5.0 if edge else 2.6) * K)
        d.line([P(t, i / 40) for i in range(41)], fill=col, width=w, joint="curve")
        d.line([P(i / 40, t) for i in range(41)], fill=col, width=w, joint="curve")
    for u, v in ((0, 0), (1, 0), (0, 1), (1, 1)):
        x, y = P(u, v)
        d.ellipse((x - 6 * K, y - 6 * K, x + 6 * K, y + 6 * K), fill=(247, 178, 68, 255),
                  outline=(12, 14, 18, 220), width=2 * K)
    f1 = ImageFont.truetype(font_path, 34 * K)
    f2 = ImageFont.truetype(font_path, 13 * K)
    w1, w2 = d.textlength("Blend", font=f1), d.textlength("CAD", font=f1)
    x0 = (W - w1 - w2) / 2
    d.text((x0, 66 * K), "Blend", font=f1, fill=(232, 240, 250, 255))
    d.text((x0 + w1, 66 * K), "CAD", font=f1, fill=(247, 178, 68, 255))
    t2 = "Ö N Y Ü Z"
    d.text(((W - d.textlength(t2, font=f2)) / 2, 107 * K), t2, font=f2,
           fill=(150, 162, 178, 255))
    im = im.resize((254, 128), Image.LANCZOS)
    im.save(out_path)


if __name__ == "__main__":
    main()
