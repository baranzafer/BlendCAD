# -*- coding: utf-8 -*-
"""Işık şiddeti ve pozlama kalibrasyonu.

Ortak dil: "radyans" (V-Ray'in Default/Image birimi, Corona'nın Default birimi,
Blender'da Emission Strength = 1 ile aynı piksel değeri).

  Alan ışığı    : Blender Power [W] = L * pi * Alan
  Küre ışığı    : Blender Power [W] = L * 4 * pi^2 * r^2
  Lümen         : W = lm / 683
  Kandela       : W/sr = cd / 683

Fiziksel kamera pozlaması (V-Ray / Max Physical / Corona fotoğrafik):
  piksel = K * L * t * ISO / N^2,   K = (pi/4) * 683 / 78  ~= 6.877
  (ISO 12232 doygunluk tabanlı ISO, 683 lm/W)
  Blender Film Exposure (stop) = log2(K * t * ISO / N^2)

Gökyüzü / güneş katsayıları ölçümle belirlenmiştir (bkz. README "Kalibrasyon").
"""

import math

LM_PER_W = 683.0
K_CAMERA = (math.pi / 4.0) * LM_PER_W / 78.0

# Güneş altında beyaz difüz yüzeyin radyansı (intensity = 1 iken), kaynak birimlerinde.
# V-Ray: fiziksel ölçekli güneş/gökyüzü; Blender'ın çoklu saçılım gökyüzü de fiziksel ölçekli
# olduğundan oran 1 alınır (ikisi de gerçek güneşe ~100 klx karşılık gelir).
VRAY_SUN_WHITE_RADIANCE = 43.5
# Corona: Sun & Sky 'Simple exposure EV 0' ile doğrudan görüntülenebilecek şekilde ölçekli.
CORONA_SUN_WHITE_RADIANCE = 1.6
# Blender 5.3 MULTIPLE_SCATTERING gökyüzünde (strength 1, sun_intensity 1) 60 derece güneşte
# beyaz difüz yüzeyin ölçülen piksel değeri (tests/calibrate.py): RGB ~ (47.2, 43.0, 38.5)
BLENDER_SKY_WHITE_RADIANCE = 43.5


def area_power(radiance, area_m2):
    return radiance * math.pi * area_m2


def sphere_power(radiance, r_m):
    return radiance * 4.0 * math.pi * math.pi * r_m * r_m


def camera_scale(t, iso, n):
    n = max(0.5, n)
    return K_CAMERA * t * iso / (n * n)


def stops(scale):
    return math.log2(max(1e-12, scale))
