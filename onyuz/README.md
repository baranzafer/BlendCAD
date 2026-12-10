# BlendCAD Önyüz (v0.1.0)

Görünüm içi araç paneli denemesi: BlendCAD'in şerit düğmeleri (`ribbon_data.py`) Surface Mesh
eklentisinin panel tasarım diliyle çizilir. **Arka uç yok**: düğmeler yalnızca etkin aracı,
alt tür seçimini ve aç/kapa durumlarını değiştirir.

- `blendcad_onyuz/motor.py`: Surface Mesh 1.0.9 panel motorundan (GPL-3.0-or-later) uyarlandı.
  Sekmeler, alt tür açılır listesi, katlanan bölümler, etkin araç kartı eklendi.
- `blendcad_onyuz/veri.py`: şerit verisini panel bölümlerine çevirir.
- `blendcad_onyuz/icons/`: `tools/make_icons.py` ile BlendCAD simge çizgilerinden üretilir:

```
python onyuz/tools/make_icons.py . onyuz/blendcad_onyuz/icons
```

Paketleme: `blendcad_onyuz/` içeriği zip'in köküne konur (`dist/blendcad_onyuz_v0.1.0.zip`).
