# BlendCAD yüzey mimarisi planı: "Ana Yüzey" ve "Oyuk"

Örnek olarak Civic ön tamponunun hava kanalını kullanıyor.

**Durum (v0.53.0):** Ana Yüzey, Kırp ve Oyuk (duvar, taban, G1 dudak) eklentide. Sırada: G2 geçiş yüzeyi (v0.56) ve işlem listesinin otomatik yeniden hesabı (v0.57). Gordon çatkısı OCC uydurması yerine kendi kübik B-spline uydurmamızla kuruldu (bkz. DEVELOPMENT.md 0.53.0).

## 0. Önceki önerimde bir düzeltme

Önceki cevabımda "gerçek NURBS yolu Blender içinde çok daha büyük bir iş" demiştim. Kodu inceleyince bunun yanlış olduğunu gördüm. BlendCAD'de zaten **OpenCascade (OCC)** çekirdeği var (`geometry.py`):
- Coons ve dolgu yüzeyi (`GeomFill_BSplineCurves`, `BRepOffsetAPI_MakeFilling`), komşuya G1 bağlantı.
- Kenar yuvarlama, boolean, ofset, kalınlık verme, süpürme ve örgü (`ThruSections`).
- STEP çıktısı.
- Blender mesh'ine yazarken OCC'nin kesin yüzey normallerinin özel normal olarak aktarılması (`core.write_mesh`). Gölgeleme bu sayede mesh yoğunluğuna bağlı kalmıyor.

Profesyonellerin kullandığı **"büyük sade yüzey → kırp → duvar → geçiş"** yolunu bu çekirdeğin üstüne kurmak mümkün ve SubD kafesten daha doğru bir yol:
- STEP alınabilir.
- Normaller kesindir.
- Gölgeleme Class-A mantığıyla elde edilir.

Bu yüzden plan SubD yerine **NURBS'ü ana motor** olarak alıyor. SubD kafes isteğe bağlı, sonraki bir mod olarak kalıyor (bölüm 7).

## 1. Şu anki yapı ve neden yorucu

Şu an yüzey, **kapalı tel döngülerinden** oluşuyor: her döngü bir yama (Coons, dolgu ya da v0.48 dörtgen yamalar), yamalar birbirine G1 ile dikiliyor. Bunun sonuçları:
- Her ayrıntı (kanal ağzı, dudak, duvar) ayrı tel döngüleri ister. Bu yüzden tel ağı hızla büyür.
- Dikiş sayısı arttıkça her dikiş, yansımada kırılma için bir fırsat olur. Ayrıca G2 yerine G1 elde edilir.
- 4 kenarlı olmayan bölgeler bölünmek zorunda kalır, bu da yamaların çarpılmasına yol açar.

## 2. Yeni yapı: üç katman

```
Eğriler (tasarım)  →  Yüzey işlemleri (sıralı, parametreli)  →  Görüntü mesh'i
  çizim araçları        Ana Yüzey, Kırp, Duvar, Geçiş, Dolgu       OCC tessellate + kesin normal
```

- **Eğriler** tasarımın kendisidir: karakter çizgileri, kesitler, kanal ağzı. Mevcut çizim araçları ve F9 "Yüzeyde çiz" aynen kullanılır.
- **Yüzey işlemleri** sıralı bir listedir. Her işlemin girdisi (eğriler ya da önceki yüzey) ve parametreleri saklanır. Eğri değişince "Yeniden oluştur" ile liste baştan hesaplanır; ilk sürümde düğmeyle, sonra otomatik.
- **Görüntü mesh'i** yalnızca görmek içindir. Doğruluk OCC tarafındadır.

Temel kural: **yüzeyi büyük ve sade kur; şekli kırparak ver.**

## 3. Araç 1: Ana Yüzey (eğri ağından tek büyük yüzey)

**Ne yapar:** iki yönlü bir eğri ağından, hücre başına yama yerine **tek bir B-spline yüzey** kurar. İçinde dikiş olmadığı için ağın içi kendiliğinden G2 olur.

**Girdi:**
- U yönünde 2–6 eğri. Tampon için yatay kesitler: üst kenar, orta karakter çizgisi, alt kenar.
- V yönünde 2–6 eğri. Tampon için dikey kesitler: orta eksen, plaka bölgesi, köşe dönüşü.
- Eğrilerin birbirini kesmesi gerekir. Mevcut yakalama ve kısıt sistemi bunu sağlar. Kesmeyen çiftler uyarıyla gösterilir.

**Yöntem (OCC üstünde):**
1. Kesişim parametreleri bulunur. Her eğri yeniden parametrelenir; düğüm vektörleri ortaklaştırılır.
2. **Gordon yüzeyi** kurulur: `S = Örgü(U eğrileri) + Örgü(V eğrileri) − Tensör(kesişim noktaları)`. Bu yöntemin OCC üstünde çalışan açık kaynak bir uygulaması var: DLR TiGL, Apache 2.0 lisanslı, yalnızca fikir olarak referans alınacak.
3. Yedek yol, ağ düzensizse: dış 4 kenar + iç eğriler sınır olarak `MakeFilling` (plaka yüzeyi) ile kurulur, sonra B-spline'a yaklaştırılır.
4. Gerekirse sadeleştirme: kontrol noktası sayısı sınırlanır, derece 3–5 seçilir, eğrilere sapma raporlanır (mm).

**Dış hat 4 kenar değilse:** yüzey **taşırılır** (her kenar 10–20 mm uzatılır), sonra Kırp aracıyla gerçek dış hatta kesilir. "Taşır ve kırp" Alias'ta da temel kuraldır.

**Kullanım:**
1. Eğriler seçilir → şerit › Yüzey › **Ana Yüzey**.
2. Hayalet önizleme gelir. Panelde şu ayarlar var:
   - Sadelik (kontrol noktası sayısı).
   - Uzatma payı.
   - Derece.
3. Sonuç: en büyük sapma (mm) ve en kötü bölge işaretlenir. Zebra (mevcut `analysis.py`) tek tıkla açılır.

**Tampon örneği:**
- Ön yüz tek bir Ana Yüzey'dir: 4 yatay × 4 dikey eğri, plaka çukuru dahil.
- Alt yüz ikinci Ana Yüzey'dir.
- İkisinin arası Geçiş aracıyla birleşir (bölüm 4e).

## 4. Araç 2: Oyuk (hava kanalı, sis farı yuvası, petek açıklığı)

**Ne yapar:** bir ağız eğrisini ana yüzeye izdüşürür, deliği açar, içeri bir duvar çeker ve dudağı yuvarlar. Tek araçtır ama arkasında dört işlem saklanır; her biri listede ayrıca düzenlenebilir.

### a. Ağız eğrisi
- Kapalı bir eğridir. Ön görünüşte düzlemde ya da F9 ile doğrudan yüzeyde çizilir.
- **Köşeleri eğrinin kendisinde yuvarlatılır** (çizimde köşe yuvarlatma). Bu sayede ileride üç yuvarlamanın buluştuğu N kenarlı köşe sorunu kökten ortadan kalkar.

### b. İzdüşüm
- Yön seçenekleri: görünüş yönü, çekme yönü (araç için genelde X) ya da yüzey normali.
- OCC karşılığı: `BRepProj_Projection` ya da `GeomProjLib`. Sonuç, yüzeyin üzerinde UV uzayında bir eğri olur.

### c. Kırp
- İzdüşen eğri yüzeye **iç sınır** olarak eklenir ve delik açılır.
- Yüzeyin iç yapısı değişmez; yansıma bozulmaz. Mevcut "iç içe döngü" mantığı (`core.nest_loops`) burada işe yarar.

### d. Duvar (flanş)
- Ağız kenarından çekme yönü boyunca **derinlik d** ve **eğim açısı α** ile içeri bir yüzey çekilir. Süpürme ya da regle yüzey olur; mevcut `sweep.py` altyapısı kullanılır.
- Taban seçenekleri: **açık** (arkada petek ya da boşluk) veya **kapalı cep** (taban yüzeyi düz ya da ana yüzeyin içe ofseti).

### e. Dudak geçişi
- Ana yüzey ile duvar arasındaki keskin kenar **yarıçap r** ile yuvarlatılır.
- Sürüm 1: OCC kenar yuvarlama (G1).
- Sürüm 2: kendi **G2 geçiş yüzeyimiz**. Her iki yüzeyde r uzaklığında birer hat bulunur; aradaki yüzey bu hatlarda konum, teğet ve eğrilik eşleyerek kurulur (Alias "blend", Rhino "BlendSrf" mantığı). Mevcut `_filling` G1 komşuluğunu zaten kuruyor; G2 için kendi kesit eğrilerimizle örgü yapılır.

### Parametreler
- Derinlik.
- Eğim açısı.
- Dudak yarıçapı ve G1/G2 seçimi.
- Taban: açık / kapalı.
- İzdüşüm yönü.

Hepsi işlem listesinde saklanır, sonradan değiştirilebilir.

### Civic tampon kanalı adım adım
1. Ön yüz Ana Yüzey olarak kurulur (bölüm 3).
2. Ön görünüşte kanal ağzı çizilir: köşeleri 8 mm yuvarlatılmış eğik bir yamuk. Sağ taraf için ayna kullanılır; yeni Ayna sezgisi burada çizime yardım eder.
3. **Oyuk** çalıştırılır:
   - Yön: X.
   - Derinlik: 30 mm.
   - Eğim: 3°.
   - Dudak: r = 2,5 mm, G2.
   - Taban: açık.
4. Petek ya da kanatçıklar ayrı, basit parçalar olarak eklenir (Ekstrüzyon + desen). Dış yüzeyle aynı yüzeyde olmaları gerekmez.
5. Zebra açılır: dudak geçişinde zebra çizgileri kırılmadan dönüyorsa iş tamamdır.

Toplam iş: **bir eğri ve bir araç.** Tel kafesle aynı sonuç onlarca döngü gerektirirdi.

## 5. Görüntü ve denetim

- **Tessellate yoğunluğu:** "kaba / normal / ince" ayarı. Gölgeleme kesin normallerle geldiği için kaba ayar bile pürüzsüz görünür; yoğunluk yalnızca siluet için gerekir.
- **Analiz:** zebra ve eğrilik haritası mevcut. Eklenecekler:
  - Dikiş ya da kenar boyunca G0/G1/G2 sapma ölçümü (derece ve eğrilik oranı).
  - Kontrol noktası gösterimi.

## 6. Aşamalar

| Sürüm | İçerik | Doğrulama |
|---|---|---|
| v0.53 | **Ana Yüzey:** Gordon + yedek plaka yolu, uzatma payı, sapma raporu | Bilinen eğri ağı → yüzey eğrilere < 0,01 mm; iç bölgede eğrilik sürekli (bpy'siz OCC testleri) |
| v0.54 | **Kırp:** izdüşüm (3 yön) + iç sınır, taşır-kırp | Kenar yüzeyde (sapma < tolerans), delikli yüzey geçerli (`BRepCheck`) |
| v0.55 | **Oyuk 1:** duvar (derinlik / eğim / taban) + G1 dudak (OCC) | Dudakta teğet açısı < 0,5°, katı kapalı ise hacim tutarlı |
| v0.56 | **G2 geçiş:** dudak ve iki Ana Yüzey arası geçiş; dikişte G2 ölçümü | Dikiş boyunca eğrilik oranı ≈ 1, zebra görüntüsü |
| v0.57 | İşlem listesi: eğri değişince yeniden oluştur, parametre düzenleme | Eğri sürüklenince sonuç güncel |
| sonra | (İsteğe bağlı) **SubD kafes modu:** eğrilerden dörtgen kafes + Blender Subdivision | — |

Mevcut araçlar kalır:
- Dörtgen yamalar (`quadpatch.py`) ve Dolgu, küçük N kenarlı köşeleri kapatmakta hâlâ en iyi araçlardır.
- Telleri Düzgünleştir (`fair.py`), Ana Yüzey'e girecek eğrileri G2 yapmakta kullanılır.

## 7. Riskler

- **OCC kenar yuvarlama serbest biçimli kırpılmış yüzeylerde zaman zaman başarısız olur.** Bu yüzden v0.56'daki kendi geçiş yüzeyimiz şart. Yeniden deneme ve hayalet önizleme altyapısı zaten var.
- **Gordon ağ uyumsuzluğu:** eğriler tam kesişmezse küçük farklar otomatik düzeltilir, büyükleri hata olarak gösterilir.
- **Süre:** büyük ağlarda hesap saniyeler sürebilir. Mevcut iş kuyruğu (`jobs.py`) ve önizleme / kesin ayrımı kullanılır.
- **Öğrenme:** "taşır ve kırp" alışkanlığı yeni. Araçlar uzatma payını varsayılan olarak kendisi verir.

## 8. Senden beklediğim karar

1. Bu yönü (OCC NURBS ana motor, SubD sonra) onaylıyor musun?
2. İlk sürüm **v0.53 Ana Yüzey** ile mi başlasın? İstersen doğrudan Oyuk'u hızlıca görmek için v0.53 + v0.54'ü birlikte yapabilirim.
3. Tampon için gerçek eğri ağın var mı? Varsa (`devkit/ornekler/civic_tampon_duzeltildi.blend`) testleri onun üstünden kurarım.
