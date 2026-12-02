# Ankara Serin Çatı (Cool Roof) Veri Seti ve Çekme Boru Hattı

Bu klasör, **EcoPulse** simülasyonu için Ankara özelinde açık uydu, harita ve güneş ışınımı kaynaklarından çekilen **gerçek serin çatı verilerini** (hem **tüm Ankara ili 1 km × 1 km ızgarası** hem **25 ilçe + 4 pilot mahalle gerçek OSM bina çatı verisi**) ve yeniden çalıştırılabilir betikleri içerir.

## Klasördeki Dosyalar

### A. Tüm Ankara İli (%100 İl Sınırı Kapsamı — `25.640 km²`)
1. **`ankara_tum_il_1km_serin_cati.csv`** *(25.640 satır — 1 km × 1 km UTM Zone 36N ızgarası, ~4,13 MB)*
   - Tüm Ankara il sınırının tamamını kaplayan 9 adet yaz 2024 Sentinel-2 L2A uydu karosundan (`80 m` çözünürlük) türetilmiş eksiksiz veri seti.
   - Her 1 km² hücre için: ilçe adı (`district`), merkez koordinat (`lat, lon`, `x_utm36n, y_utm36n`), Liang (2001) geniş bant albedo (`mean_albedo`, `built_albedo`), `dark_built_share_pct` (`α < 0.22`), `mean_ndvi`, `mean_ndbi`, PVGIS yaz güneş ışınımı (`summer_daytime_wm2`), `delta_albedo_potential`, yansıtılan ekstra güneş gücü (`W/m²`), tahmini yüzey/hücre LST/hava soğuma potansiyeli (`°C`) ve maliyet (`TL`).
2. **`ankara_tum_il_25_ilce_tam_ozet.csv`** *(25 satır)*
   - Ankara'nın 25 ilçesinin tam sınırları boyunca (`covered_area_km2` toplamı `25.640 km²`) ağırlıklı albedo, güneş ışınımı ve kentsel sıcak nokta (`top %5` yoğun yapılaşmış alan) soğuma potansiyeli özeti.
3. **`fetch_ankara_full_grid.py`**
   - Nominatim ilçe sınır poligonları + EarthSearch Sentinel-2 L2A COG (9 karo) + PVGIS verilerinden tüm Ankara 1 km × 1 km ızgarasını üreten betik.

### B. OSM Bina Poligonu & Pilot Mahalle Odaklı Veri Seti
4. **`ankara_serin_cati_ilce_ozeti.csv`** *(29 satır: 25 ilçe merkezi 800×800 m çekirdeği + 4 EcoPulse pilot mahallesi)*
   - OpenStreetMap Overpass `way["building"]` poligonlarından doğrudan ölçülen gerçek bina sayısı, çatı alanı (`m²`), konut / ticari-sanayi / kamu (okul-hastane) çatı dağılımı, 500 m²+ geniş çatılar, Sentinel-2 albedo ve PVGIS verileri.
5. **`ankara_serin_cati_verisi.json`**
   - Aynı 29 bölgenin üst veri (`metadata`) ve simülasyon parametreleriyle yapılandırılmış JSON sürümü.
6. **`serin_cati_turleri_saha_verileri.csv`**
   - Beyaz TPO membran, akrilik/elastomerik beyaz kaplama, serin metal (cool metal) ve soğuk pigmentli kiremit/beton çatı sistemlerinin CRRC, EPA/LBNL ve hakemli çalışmalardan (Synnefa vd. 2006, 2007; Santamouris 2014) derlenen albedoları ve yüzey/iç ortam soğuma verileri.
7. **`fetch_ankara_cool_roof.py`**
   - 29 kentsel çekirdek bölgesi için OSM + Sentinel-2 + PVGIS verilerini otomatik ara kayıt (`checkpoint`) desteğiyle çeken Python betiği.
8. **`gee_ankara_open_buildings_cool_roof.js`**
   - İleride Google Earth Engine üzerinden tekil bina poligonları (`GOOGLE/Research/open-buildings/v3/polygons`) ile 10 m Sentinel-2 çatı albedosunu çıkarmak için hazır GEE betiği.

## Veri Kaynakları
- **İlçe Sınır Poligonları:** OpenStreetMap Nominatim API
- **Bina Ayak İzleri & Çatı Etiketleri:** OpenStreetMap Overpass API (`way["building"]`)
- **Mevcut Çatı / Yüzey Albedosu:** Copernicus Sentinel-2 L2A COG (Element84 Earth Search STAC, Yaz 2024 sahneleri, Liang 2001 Albedo)
- **Güneş Işınımı:** Avrupa Komisyonu JRC PVGIS v5.2 `MRcalc` API
- **Soğuma & SRI Referansları:** EPA / LBNL Heat Island Group, CRRC, Synnefa vd. (2006, 2007), Santamouris (2014), Li (2025)

## Bilimsel Sınırlar Notu
- **1 km × 1 km Tam İl Izgarası (`ankara_tum_il_1km_serin_cati.csv`):** Yapılaşmış yüzey oranı (`built_surface_pct`) yaz dönemi Sentinel-2 `NDVI < 0.25 & NDBI > -0.02` spektral eşiğine dayanır. Merkez kentsel ilçelerde (`Çankaya, Keçiören, Yenimahalle, Altındağ, Mamak, Etimesgut, Sincan, Pursaklar`) yoğun yapılaşmayı iyi yakalarken, kırsal ilçelerde (`Polatlı, Haymana, Şereflikoçhisar, Bala`) Ağustos ayındaki kuru/nadas tarım toprakları da düşük NDVI ve pozitif NDBI gösterebileceğinden toplam tahmini çatı alanını olduğundan yüksek gösterebilir. Kırsal/kentsel gerçek bina sayısı ayrımı için `ankara_serin_cati_ilce_ozeti.csv` veya `gee_ankara_open_buildings_cool_roof.js` ile birlikte kullanılması önerilir.
- **OSM Örneklemi (`ankara_serin_cati_ilce_ozeti.csv`):** Bazı kırsal ilçelerde (`Elmadağ, Kalecik, Şereflikoçhisar`) OSM bina çizim yoğunluğu düşüktür.
