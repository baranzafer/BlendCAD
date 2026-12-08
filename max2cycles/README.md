# Max2Cycles — 3ds Max (V-Ray / Corona) → Blender Cycles

3ds Max'te V-Ray ya da Corona ile hazırlanmış sahneleri (araç görselleştirme odaklı) Blender
Cycles'a **materyal kurguları, tüm dokular, ışıklar, kamera, ortam (HDRI / backplate / sky) ve
render ayarlarıyla birlikte** taşır.

Hedef sürümler: **3ds Max 2027 · V-Ray 7.50 · Corona 13 · Blender 5.3** (Blender 4.2+ ile de çalışır).

## Neden iki parça?

`.max` dosyası kapalı bir ikili formattır; Blender onu okuyamaz. FBX ise V-Ray/Corona
materyallerini kaybeder. Bu yüzden:

| Parça | Nerede çalışır | Ne yapar |
|---|---|---|
| `max_exporter/max2cycles_export.py` | 3ds Max (pymxs / Python 3) | Sahneyi bir **pakete** yazar: materyal/map grafiği (her parametresiyle), ışıklar, kameralar, ortam, render ayarları + FBX geometri + tüm dokular |
| `blender_addon/max2cycles/` | Blender | Paketi içe aktarır, her materyal için Cycles node ağacını kurar, ışık/kamera/ortam/render ayarlarını uygular |

Paket yapısı:

```
araba_m2c/
  scene.m2c.json     materyal grafiği, ışıklar, kameralar, ortam, render ayarları
  geometry.fbx       geometri (Material ID'ler, tüm UV kanalları, instance'lar, normaller)
  textures/          sahnede kullanılan bütün bitmap / HDRI / IES dosyaları (UDIM dahil)
  proxies/           proxy kaynak dosyaları (varsa)
  export_log.txt     Max tarafı rapor (eksik dosyalar vb.)
  import_report.txt  Blender tarafı rapor (içe aktarmadan sonra oluşur)
```

## Kurulum

### 3ds Max
1. `max_exporter` klasörünü bilgisayarınıza kopyalayın.
2. 3ds Max'te **Scripting > Run Script…** ile `max2cycles_macro.ms` dosyasını bir kez çalıştırın.
   Bu, betiği kullanıcı script klasörüne kopyalar ve **Max2Cycles** kategorisinde bir komut oluşturur
   (Customize > Customize User Interface'ten araç çubuğuna/menüye ekleyebilirsiniz).
3. Alternatif: doğrudan **Scripting > Run Script… > max2cycles_export.py**.

### Blender
> Blender'a **tek bir .py dosyası yüklenmez**; eklenti birden çok dosyadan oluşan bir pakettir.
> `max_exporter/max2cycles_export.py` yalnızca 3ds Max içindir.

1. Hazır zip: `max2cycles_blender_addon.zip` (bu klasörde). Açmayın, zip olarak kullanın.
   Kendiniz oluşturmak isterseniz: `python tools/make_zip.py` → `dist/max2cycles.zip`.
2. Blender: **Edit > Preferences > Get Extensions > sağ üstteki ⌄ menüsü > Install from Disk…**
   ile zip'i seçin. (Ya da zip'i Blender penceresine sürükleyip bırakın.)
3. Kurulduktan sonra: **File > Import > Max2Cycles Package (.m2c.json)** ve 3D görünümde **N**
   tuşu > **Max2Cycles** sekmesi.

## Kullanım

1. **3ds Max:** Max2Cycles komutunu çalıştırın → bir klasör seçin → `<sahne>_m2c` paketi oluşur.
   Seçim varsa "yalnızca seçili nesneler" sorulur.
2. **Blender:** **File > Import > Max2Cycles Package (.m2c.json)** → `scene.m2c.json`'u seçin.
3. Bitti. Sahne Cycles'a, kamera aktif, render çözünürlüğü/pozlama/görünüm dönüşümü ayarlı gelir.
   3D View N panelindeki **Max2Cycles** sekmesinden raporu açabilir, ortam dönüşünü ve pozlamayı
   ince ayarlayabilirsiniz.

İçe aktarma seçenekleri: geometri/ışık/kamera/ortam/render ayrı ayrı açılıp kapatılabilir; cam sisi
modu (otomatik / hacim / renk tonu / kapalı), ince cam kalınlığı, displacement, bump mesafesi,
ışık çarpanı, pozlama düzeltmesi, görünüm dönüşümü, dokuları .blend'e gömme.

## Materyal eşleme

Blender 5.3 Principled BSDF'nin katmanları (coat, sheen, thin film, thin wall, dispersion,
anisotropy, subsurface) kullanılır. Glossiness → roughness dönüşümü: iki motorda da GGX
alpha = (1−g)², Blender'da alpha = r² olduğundan **r = 1 − g** birebir karşılıktır.

| Kaynak | Cycles karşılığı |
|---|---|
| **VRayMtl** | Principled: diffuse, reflection (renk → Specular Tint/Level), glossiness/roughness, metalness, fresnel IOR (kilitli/ayrı), refraction → Transmission (renk tonu Base Color'a), refraction glossiness, fog → Volume Absorption ya da cam tonu, dispersion (Abbe), thin-walled → Thin Wall, translucency → Subsurface, opacity → Alpha, bump/normal, self-illumination → Emission, coat, sheen, anisotropy (+rotasyon), thin film, diffuse roughness. Fresnel kapalıysa ayna katmanı karışımı |
| **VRayCarPaintMtl / VRayCarPaintMtl2** | Taban Principled + Voronoi tabanlı metalik pul (flake) katmanı (yoğunluk, boyut, ölçek, yönlenme, parlaklık, seed, random color) + clearcoat (coat_strength → IOR) |
| **VRayFlakesMtl(2)** | Kapsama maskeli pul katmanı (Blend içinde kullanılır) |
| **VRayBlendMtl** | Mix Shader zinciri (blend rengi/map'i, additive mod → Add Shader) |
| **VRay2SidedMtl / DoubleSided** | Ön/arka (Backfacing) + Translucent karışımı |
| **VRayLightMtl / CoronaLightMtl** | Emission (+ opaklık map'i) |
| **VRayMtlWrapper (matte) / CoronaShadowCatcherMtl / MatteShadow** | Nesne Shadow Catcher olur; backplate arkada görünür |
| **VRayOverrideMtl / CoronaRaySwitchMtl** | Light Path ile ışın tipine göre seçim |
| **CoronaPhysicalMtl** | Principled: base (level), roughness/glossiness modu, metalness, IOR, edge color, refraction, thin mode, absorption → hacim/ton, dispersion, SSS, opacity, bump, clearcoat (+absorption, bump), sheen, self-illum, anisotropy, thin film, displacement |
| **CoronaLegacyMtl** | Principled (diffuse/reflect/refract seviyeleri, fresnel IOR, absorption, SSS, anisotropy, displacement) |
| **CoronaLayeredMtl** | Mix Shader zinciri (amount × mask) |
| **PhysicalMaterial, Standard, Blend, Shellac, Multi/Sub** | Principled / Mix / Add; Multi/Sub-Object FBX'teki Material ID slotlarıyla birebir |
| VRayFastSSS2, VRaySkinMtl, CoronaSkinMtl, VRayALSurfaceMtl | Principled Subsurface (yaklaşık) |
| Bilinmeyen materyal | Alt materyal ya da en makul renk/doku ile Principled (raporda listelenir) |

### Map eşleme

| Kaynak | Cycles karşılığı |
|---|---|
| Bitmap, VRayBitmap, CoronaBitmap, OSL Uber Bitmap | Image Texture: renk uzayı (sRGB / Non-Color / lineer) yuvaya ve dosyaya göre, UV kanalı, tiling/offset/açı, real-world scale, mirror/clip, Output (RGB level/offset, invert, amount), mono output = alpha, UDIM |
| VRayNormalMap, CoronaNormal, Normal Bump | Normal Map (flip R/G, swap, güç × bump miktarı) + ek bump |
| Bump yuvası | Bump node (miktar → strength, negatif → invert) |
| Falloff | Layer Weight (facing) / Fresnel + karışım |
| Mix, CoronaMix, RGB Multiply, VRayCompTex, Composite (blend modları) | Mix Color node'ları |
| Color Correction, CoronaColorCorrect, VRayColorCorrection | Hue/Saturation, Bright/Contrast, Gamma, tint, exposure |
| VRayColor, CoronaColor (Kelvin dahil) | Sabit renk |
| VRayDirt, CoronaAO | Ambient Occlusion node |
| CoronaTriplanar, VRayTriplanarTex | Box projection (nesne/dünya uzayı, ölçek, blend, döndürme) |
| CoronaRoundEdges, VRayEdgesTex (bump'ta) | Bevel node (yuvarlak kenar) |
| Noise, Checker, Gradient | Noise / Checker / gradyan node'ları |
| VRayMultiSubTex, CoronaMultiMap | Nesne başına rastgele seçim |
| CoronaFrontBack | Backfacing karışımı |
| Bilinmeyen map | Dosya varsa resim, alt map varsa o, yoksa renk (raporda listelenir) |

### Cam ve sis (araç camları)
V-Ray fog / Corona absorption, "D mesafesinde ışık bu renge düşer" tanımından **birebir** Volume
Absorption'a çevrilir (kanal başına sönüm katsayısı). Hacim yalnızca **kapalı** geometride doğru
çalıştığı için eklenti her materyalin yüzlerinin manifold olup olmadığını kontrol eder:
kapalıysa hacim, tek yüzey / açık kabuksa (ya da thin-walled ise) seçilen cam kalınlığına göre
hesaplanan **renk tonu** kullanılır.

## Işıklar, kamera, ortam

| Kaynak | Blender |
|---|---|
| VRayLight plane / disc / sphere | Area (rectangle/disk) / Point (yarıçaplı); image, radiance, luminance, lümen, watt birimleri; renk sıcaklığı; görünmezlik, affect specular/diffuse, çift taraf, directional → spread, portal |
| VRayLight dome | Dünya ortamı (HDRI + dönüş + çarpan; görünmezse kamera Max ortamını görür) |
| VRayLight mesh | Kaynak nesneye emission materyali |
| CoronaLight (sphere/rect/disk/cylinder) | Point/Area; default, cd, lm birimleri; Kelvin; görünürlük; directionality; IES; iki taraf |
| VRayIES, fotometrik ışıklar | Point/Area + IES Texture |
| VRaySun / CoronaSun + VRaySky / CoronaSky | Blender çoklu saçılım gökyüzü (güneş açısı, boyutu, ozon); gökyüzü yoksa Sun lambası |
| Max ortamı, V-Ray GI/RR/refraction override, Corona direct/reflect/refract override | Light Path ile ayrıştırılmış dünya ağacı |
| Ekran eşlemeli bitmap (backplate) | Window koordinatlı backplate; shadow catcher içinden de görünür |
| Physical camera, VRayPhysicalCamera, CoronaCam, standart kamera | Lens/FOV, film genişliği, lens shift, clip, DOF (f-stop, odak, bıçak sayısı) |
| Pozlama (Physical exposure control, EV, ISO/enstantane/diyafram, Corona EV/fotoğrafik) | Film Exposure (stop) |
| Tonlama (V-Ray color mapping, Corona highlight compression) | Standard / AgX |
| Render çözünürlüğü, noise limit | Çözünürlük, piksel oranı, adaptive sampling eşiği, OIDN denoise, GPU (varsa) |

## Kalibrasyon

Ortak dil **radyanstır** (V-Ray "Default/Image", Corona "Default" birimi, Blender'da Emission 1 ile
aynı piksel). Formüller `blender_addon/max2cycles/calibration.py` içindedir ve Blender 5.3'te
ölçülerek doğrulanmıştır (`tests/calibrate.py`):

- Alan ışığı: `Power = L · π · Alan` → beyaz yüzeyde piksel ≈ L (ölçüm: 0.9999)
- Küre ışığı: `Power = L · 4π² · r²`; lümen → W: `/683`
- Fiziksel kamera: `ölçek = (π/4)(683/78) · t · ISO / N²`, Blender pozlaması `log2(ölçek)`
- Gökyüzü: Blender çoklu saçılım gökyüzünde 60° güneşte beyaz yüzey ≈ 43.5 (ölçüldü). V-Ray Sun/Sky
  da fiziksel ölçekli olduğundan 1:1 alınır.

**Henüz gerçek sahneyle doğrulanmamış iki sabit** (ilk gerçek sahnenizle bir kez kontrol etmek
gerekir, sonra sabit kalır):
1. `CORONA_SUN_WHITE_RADIANCE` — Corona Sun/Sky ölçeği.
2. `env_rotation_offset` (varsayılan 90°) — Max küresel ortamının merkez yönü. N panelindeki
   "Ortam dönüşü" kaydırıcısı ile anında düzeltilebilir.

Bunun için aynı sahnenin Max'teki bir render'ını ve Blender'daki render'ını karşılaştırmak yeterli.

## Sınırlar (dürüst liste)

- V-Ray/Corona ve Cycles farklı motorlardır; sonuç piksel piksel aynı olmaz, görsel olarak çok
  yakın olması hedeflenir. Her yaklaşık çeviri `import_report.txt`'de materyal adıyla listelenir.
- Ayrı yansıma/kırılma pürüzlülüğü Principled'da tek roughness'a iner (baskın olan seçilir).
- Car paint pulları Voronoi ile üretilir; V-Ray'in pul dağılımıyla istatistiksel olarak benzer,
  birebir aynı desen değildir.
- Forest Pack / Chaos Scatter / RailClone FBX'e mesh olarak çıkar (ağır olabilir), raporda uyarılır.
- VRayProxy / CoronaProxy dışa aktarma sırasında "tam mesh" moduna alınıp gerçek geometri olarak
  çıkar; çok büyük proxy'lerde FBX büyür.
- OSL map'lerinden yalnızca dosya tabanlı olanlar (Uber Bitmap vb.) çevrilir; diğerleri raporlanır.
- Render elementleri, light mix, LUT/OCIO düzenlemeleri ve frame buffer katmanları taşınmaz.
- 3ds Max tarafı bu ortamda 3ds Max olmadığı için gerçek Max'te test edilmedi; serileştirme
  mantığı sahte pymxs ile sınandı (`tests/test_exporter_mock.py`). V-Ray/Corona parametre adları
  `getPropNames` ile tamamı alındığından, eşleşmeyen bir isim çıkarsa düzeltme yalnızca Blender
  tarafındaki aday isim listelerine bir isim eklemektir.

## Testler

```bash
pip install bpy==5.3.0          # Blender'ı Python modülü olarak kurar
python tests/make_sample_package.py /tmp/pk     # örnek V-Ray ve Corona paketleri
python tests/test_import.py /tmp/pk --render    # içe aktar, doğrula, render al
python tests/test_exporter_mock.py              # Max dışa aktarıcı serileştirme testi
python tests/calibrate.py                       # Cycles ışık ölçümleri
```

## Sorun bildirirken

`export_log.txt`, `import_report.txt` ve `scene.m2c.json` dosyalarını paylaşmanız yeterli; JSON
her parametreyi içerdiğinden eşleşmeyen bir parametre doğrudan görülebilir.
