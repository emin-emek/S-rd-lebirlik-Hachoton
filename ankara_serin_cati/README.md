# Ankara Serin Çatı (Cool Roof) Veri Seti ve Çekme Boru Hattı

Bu klasör, **EcoPulse** projesi için Ankara'nın tamamı (`25.640 km²` / 25 ilçe) ve 9 merkez kentsel ilçesi özelinde açık uydu, harita ve güneş ışınımı kaynaklarından çekilen **gerçek serin çatı verilerini** içerir. Tüm hesaplamalar, web panelindeki 4 pilot mahalle modülüyle ([build_real_cool_roof_data.py](../build_real_cool_roof_data.py)) aynı bilimsel standartlara oturtulmuştur.

## Standartlaştırılmış Ortak Yöntem
- **Kentsel Yapı Maskesi:** ESA WorldCover 2021 v200 (`Sınıf 50 = Built-up`, 20 m çözünürlük). Kuru tarım ve step alanları (`Sınıf 30/40/60`) tamamen elenmiştir.
- **Mevcut Çatı / Yapı Albedosu:** Copernicus Sentinel-2 L2A (Yaz 2024, 9 karo) üzerinden **Bonafoni & Sekertekin (2020)** geniş bant albedo formülü:
  `α = 0.2266*B2 + 0.1236*B3 + 0.1573*B4 + 0.3417*B8 + 0.1170*B11 + 0.0338*B12`
- **Yaz Güneş Işınımı:** AB JRC PVGIS v5.3 (`PVGIS-SARAH3`) üzerinden yalnızca **Haziran–Ağustos (`pvgis_haz_agu_ghi_kwh_m2`)** yatay güneş ışınımı.
- **Geri Yansıtılan Yaz Enerjisi (MWh):** CRRC 3 yıllık yaşlanmış beyaz elastomerik kaplama (`α_hedef = 0.70`, `450 TL/m²`) ile:
  `ΔE_yaz (MWh) = (pvgis_haz_agu_ghi_kwh_m2 × max(0, 0.70 − α_mevcut) × A_uygun) / 1000`

## Klasördeki Dosyalar

1. **`ankara_9_merkez_ilce_ozeti.csv`** *(9 Merkez Kentsel İlçe — Temiz Özet)*
   - `Çankaya, Yenimahalle, Etimesgut, Sincan, Gölbaşı, Mamak, Keçiören, Altındağ, Pursaklar` ilçeleri için ESA WorldCover Sınıf 50 yapılaşmış alan, tahmini çatı & uygun koyu çatı alanı (`km²`), Bonafoni & Sekertekin (2020) ortalama albedo, `PVGIS-SARAH3` Haz–Ağu ışınım (`kWh/m²`), geri yansıtılan yaz enerjisi (`MWh`) ve 800×800 m OSM çekirdek bina verileri.
2. **`ankara_tum_il_1km_serin_cati.csv`** *(25.640 satır — Tüm Ankara 1 km × 1 km UTM 36N Izgarası)*
   - ESA WorldCover Sınıf 50 ile temizlenmiş tüm il 1 km² serin çatı ve geri yansıtılan yaz enerjisi (`MWh`) tablosu.
3. **`ankara_tum_il_25_ilce_tam_ozet.csv`** *(25 İlçe — Tam İl Sınırı Özeti)*
   - 25 ilçenin tam sınır alanı boyunca WorldCover Sınıf 50 yapılaşmış alan (`km²`), uygun koyu çatı alanı (`km²`), ağırlıklı albedo ve yaz enerjisi (`MWh`) özeti.
4. **`ankara_serin_cati_ilce_ozeti.csv`** & **`ankara_serin_cati_verisi.json`** *(25 İlçe + 4 Pilot)*
   - Her ilçe ve 4 pilot mahalle için hem tam ilçe WorldCover + `PVGIS-SARAH3` MWh değerleri hem 800×800 m OSM bina/tipoloji ölçümleri.
5. **`serin_cati_turleri_saha_verileri.csv`**
   - Beyaz TPO, elastomerik beyaz boya, serin metal ve soğuk pigmentli kiremit türleri için CRRC, EPA/LBNL ve hakemli çalışma (Synnefa vd. 2006, 2007; Santamouris 2014) verileri.
6. **Betikler:**
   - `fetch_ankara_full_grid.py`: ESA WorldCover Sınıf 50 + Sentinel-2 (Bonafoni & Sekertekin 2020) + PVGIS-SARAH3 tam Ankara boru hattı.
   - `fetch_ankara_cool_roof.py` & `sync_district_tables.py`: OSM Overpass kentsel çekirdek + ilçe/9 merkez ilçe tablo üreticisi.
   - `gee_ankara_open_buildings_cool_roof.js`: İsteğe bağlı GEE `Google Open Buildings v3` tekil bina dışa aktarım betiği.

## Şeffaflık & Veri Kalitesi Notları
- **Kırsal Tarım Alanı Düzeltmesi:** İlk sürümdeki spektral NDVI/NDBI eşiği ESA WorldCover Sınıf 50 ile değiştirildi; ör. Polatlı'daki yapılaşmış alan `32,56 km²` (uygun çatı `9,17 km²`), Haymana'daki yapılaşmış alan `12,59 km²` (uygun çatı `4,19 km²`) olarak temizlendi.
- **OSM Çizim Eksikliği (`Elmadağ, Kalecik, Şereflikoçhisar`):** WorldCover uydu verisine göre `%80–85` yapılaşmış olan bu ilçe kent merkezleri yeniden sorgulandığında bile OSM'de gönüllüler tarafından yalnızca `2–5` bina poligonu çizildiği doğrulandı (Beypazarı ise merkez düzeltmesiyle `86`'dan `192` binaya çıktı). Bu nedenle dış ilçelerde çatı/yapı alanı için `ankara_tum_il_25_ilce_tam_ozet.csv` içindeki ESA WorldCover verisi, yoğun kentsel analizler için ise `ankara_9_merkez_ilce_ozeti.csv` kullanılmalıdır.
