# -*- coding: utf-8 -*-
"""Renk yardımcıları: sRGB <-> lineer, parlaklık, Kelvin -> RGB."""

import math


def srgb_to_linear(c):
    c = max(0.0, float(c))
    if c <= 0.04045:
        return c / 12.92
    return ((c + 0.055) / 1.055) ** 2.4


def luminance(rgb):
    r, g, b = rgb[:3]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def max_comp(rgb):
    return max(rgb[0], rgb[1], rgb[2])


def normalize_color(rgb):
    """En büyük bileşeni 1 olan renk (ton) ve şiddeti döndürür."""
    m = max_comp(rgb)
    if m <= 1e-8:
        return (1.0, 1.0, 1.0), 0.0
    return (rgb[0] / m, rgb[1] / m, rgb[2] / m), m


def kelvin_to_rgb(k):
    """Tanner Helland yaklaşımı, lineer RGB döndürür (en büyük bileşen 1)."""
    t = max(1000.0, min(40000.0, float(k))) / 100.0
    if t <= 66:
        r = 255.0
        g = 99.4708025861 * math.log(t) - 161.1195681661
        b = 0.0 if t <= 19 else 138.5177312231 * math.log(t - 10) - 305.0447927307
    else:
        r = 329.698727446 * ((t - 60) ** -0.1332047592)
        g = 288.1221695283 * ((t - 60) ** -0.0755148492)
        b = 255.0
    rgb = [srgb_to_linear(max(0.0, min(255.0, x)) / 255.0) for x in (r, g, b)]
    n, _ = normalize_color(rgb)
    return n


def lerp(a, b, t):
    if isinstance(a, (tuple, list)):
        return tuple(a[i] + (b[i] - a[i]) * t for i in range(len(a)))
    return a + (b - a) * t
