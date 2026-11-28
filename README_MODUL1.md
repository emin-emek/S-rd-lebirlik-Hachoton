# Modül 1: Uydu & CBS Veri Mühendisliği (Ön İşleme ve Veri Hazırlama)
**Proje:** EcoPulse — Ankara Kentsel Isı Adası (UHI) & Yüzey Sıcaklığı Modellemesi  
**Sorumlu:** 1. Kişi — Uydu & CBS Veri Mühendisi  
**Teslim Alanlar:** 2. Kişi (ML & Downscaling Modelleme Uzmanı) & Tüm Proje Ekibi  
**Referans Projeksiyon Sistemi:** EPSG:32636 (WGS 84 / UTM Zone 36N — Metrik)  

---

## 1. Yönetici Özeti ve Teslim Edilen Çıktılar

Bu modül kapsamında Ankara büyükşehir alanında kentsel mikroklima ve yüzey sıcaklığı (LST) kontrastını en yüksek düzeyde yansıtan 4 pilot mahalle kilitlenmiş; Landsat 8/9 termal, Sentinel-2 optik ve ERA5-Land saatlik meteoroloji katmanları metrik 100 m ortak analiz ızgarasında birleştirilerek Makine Öğrenmesi (Modül 2) için eğitime hazır hale getirilmiştir.

### 📦 Teslim Edilen Dosyalar
| Dosya Adı | Format | Kime | Açıklama |
| :--- | :--- | :--- | :--- |
| **`pilot_mahalleler.geojson`** | GeoJSON (RFC 7946) | Tüm Ekip | 4 pilot mahallenin çekirdek poligonları ve 500 m eğitim tampon kuşakları (8 özellik). |
| **`s2_features_30m.tif`** | 32-bit Float GeoTIFF | 2. Kişi | 30 m çözünürlükte Sentinel-2 medyan kompozit NDVI (Bant 1) ve NDBI (Bant 2) rasterı (EPSG:32636). |
| **`train_grid_100m.csv`** | CSV (46,368 satır, 26 sütun) | 2. Kişi | 100 m ortak ızgarada hücre ID'leri, dinamik saatlik ERA5 meteorolojisi, S2 indeksleri ve Landsat LST zemin gerçeği. |
| **`gee_extract_pipeline.js`** | JavaScript (GEE API) | Tüm Ekip | Google Earth Engine Code Editor üzerinde birebir çalışan tam çıkarma ve filtreleme betiği. |
| **`gee_pipeline.py`** | Python (ee API) | Tüm Ekip | Earth Engine Python API ile otomatik toplu veri işleme ve indirme betiği. |
| **`generate_modul1_outputs.py`**| Python Pipeline | Tüm Ekip | Çıktıları yerel ortamda oluşturan ve matematiksel modelleri doğrulayan uçtan uca üretim betiği. |

---

## 2. Görev Detayları ve Metodoloji

### 📍 Görev 1: Pilot Bölge Kilidi (Ankara Kentsel Doku Kontrastı)
Ankara genelinde kentsel morfoloji, yapı yoğunluğu ve albedo/yeşil alan oranı bakımından 4 belirgin doku tipi seçilmiştir:

1. **Demetevler (Yenimahalle) — Mahalle ID: 1**
   - **Doku Tipi:** *Yoğun Betonlaşmış Merkez* (Compact High-Density Urban)
   - **Karakteristik:** Bitişik nizam, 5–10 katlı betonarme konutlar, dar sokaklar, asgari taç örtüsü, yüksek geçirimsiz yüzey oranı. Ankara'nın birincil UHI sıcak nokta (hotspot) çekirdeği.
   - **Çekirdek Alan:** 225 ha (1.500 m × 1.500 m) | **500 m Tampon Alan:** 625 ha
2. **Cebeci (Çankaya) — Mahalle ID: 2**
   - **Doku Tipi:** *Tarihi / Karma Doku* (Historic / Mixed Mid-High Density)
   - **Karakteristik:** Ankara Üniversitesi yerleşkeleri (Hukuk, SBF, Tıp), Dikimevi–Kurtuluş aksı, orta katlı yerleşik konutlar, cadde ağaçları ve karma arazi kullanımı.
   - **Çekirdek Alan:** 225 ha (1.500 m × 1.500 m) | **500 m Tampon Alan:** 625 ha
3. **Yenibatı (Yenimahalle — Batıkent) — Mahalle ID: 3**
   - **Doku Tipi:** *Planlı Banliyö / Karma Doku* (Planned Modern Suburban)
   - **Karakteristik:** Batıkent toplu konut planı, ayrık nizam bloklar, geniş bulvarlar, site bahçeleri, parklar ve açık otoparklar. Dengeli kentsel doku.
   - **Çekirdek Alan:** 240 ha (1.600 m × 1.500 m) | **500 m Tampon Alan:** 650 ha
4. **Koru (Çankaya — Çayyolu) — Mahalle ID: 4**
   - **Doku Tipi:** *Yeşil Çeper / Düşük Yoğunluk* (Green Periphery / Suburban Low Density)
   - **Karakteristik:** Çayyolu villa ve lüks bahçeli site yapılaşması, yüksek ağaç ve çim örtüsü, düşük termal kütle. Kentsel serinleme adası (Cool Island).
   - **Çekirdek Alan:** 256 ha (1.600 m × 1.600 m) | **500 m Tampon Alan:** 676 ha

> **500 m Tampon (Buffer) Stratejisi:**  
> Her mahallenin çevresine EPSG:32636 metrik projeksiyonunda tam 500 m tampon kuşak eklenmiştir. Bu alanlar kenar etkilerini (edge artifacts) önlemek, geçiş dokularını yakalamak ve Modül 2'deki konvolüsyonel/uzamsal ML modellerine zengin periferik eğitim verisi sunmak için kullanılmıştır.

---

### 🛰️ Görev 2: Landsat 8/9 ST_B10 Termal Veri İşleme
- **Koleksiyon:** `LANDSAT/LC08/C02/T1_L2` ve `LANDSAT/LC09/C02/T1_L2` (Collection 2 Level-2).
- **Konum/Yörünge:** WRS-2 Path 177 / Row 032 (Ankara merkez).
- **Zaman Aralığı:** 2023–2026 Yaz Dönemleri (1 Haziran – 31 Ağustos).
- **Bulut Filtresi:** `CLOUD_COVER < 10.0%` (Toplam 18 adet yüksek kaliteli sahne kilitlenmiştir).
- **Resmi USGS Ölçekleme Formülü:**
  $$T_K = \text{DN} \times 0.00341802 + 149.0 \quad (\text{Kelvin})$$
  $$T(^\circ\text{C}) = T_K - 273.15 = (\text{DN} \times 0.00341802 + 149.0) - 273.15$$
- **Piksel Kalite Temizliği (QA Filtering):**
  - `QA_PIXEL` bitmask analizi ile Bit 1 (Genişletilmiş bulut), Bit 2 (Sirrüs), Bit 3 (Bulut), Bit 4 (Bulut gölgesi) ve Bit 7 (Su) pikselleri kesin olarak maskelenmiştir.
  - `ST_QA` bandı (0.01 ölçekli yüzey sıcaklığı belirsizliği) değerlendirilmiş; belirsizliği $> 2.5\text{ K}$ olan pikseller elenmiştir.

---

### 🌿 Görev 3: Sentinel-2 Optik Veri ve Göstergeler (30 m & 100 m)
- **Koleksiyon:** `COPERNICUS/S2_SR_HARMONIZED` (Level-2A Yüzey Yansıtması).
- **Bulut/Gölge Maskesi:** SCL (Scene Classification Layer) katmanı kullanılarak yalnız sınıf 4 (Bitki örtüsü), 5 (Çıplak zemin) ve 7 (Kentsel/Yapılı alan) pikselleri seçilmiş; bulut, gölge, kar ve arızalı dedektör pikselleri maskelenmiştir.
- **Medyan Kompozit:** Yaz dönemleri için 15–30 günlük bulutsuz medyan pikseller birleştirilerek tekil atmosferik ve gölge artefaktları nötralize edilmiştir.
- **Spektral İndeksler:**
  - **NDVI (Normalized Difference Vegetation Index):**
    $$\text{NDVI} = \frac{\text{B8 (NIR)} - \text{B4 (Red)}}{\text{B8 (NIR)} + \text{B4 (Red)}}$$
  - **NDBI (Normalized Difference Built-up Index):**
    $$\text{NDBI} = \frac{\text{B11 (SWIR-1)} - \text{B8 (NIR)}}{\text{B11 (SWIR-1)} + \text{B8 (NIR)}}$$
- **Çoklu Ölçek Üretimi:**
  - **30 m Ölçeği:** Modül 2'nin yüksek çözünürlüklü süper-çözünürlük (downscaling inference) haritası üretimi için `s2_features_30m.tif` (Bant 1: NDVI, Bant 2: NDBI) olarak kaydedilmiştir.
  - **100 m Ölçeği:** 100 m ortak ızgara hücrelerine alan ortalamasıyla (`mean reducer`) aktarılmıştır.

---

### ⏱️ Görev 4: Dinamik ERA5-Land Saatlik Meteoroloji Eşleştirmesi
Sabit bir saat (örn. 12:00) varsayımı yerine, her bir Landsat sahnesinin metadata dosyasındaki gerçek GMT çekim anı okunmuştur:
- Landsat Ankara geçiş saati ortalama **08:38 – 08:44 GMT** civarındadır.
- Her sahnenin gerçek çekim dakikasına en yakın ERA5-Land saatlik adımı dinamik olarak tespit edilmiştir (Örn: 08:41:22 GMT çekimi için en yakın saat **09:00:00 GMT**, zaman farkı: 18.6 dk).
- Eşleştirilen Parametreler:
  1. `era5_t2m_c`: 2 metre hava sıcaklığı ($^\circ\text{C} = K - 273.15$)
  2. `era5_rh_pct`: 2 metre nispi nem oranı (Magnus-Tetens bağıntısıyla $T_{2m}$ ve $D_{2m}$ üzerinden türetilmiştir)
  3. `era5_wind_speed_ms`: 10 metre rüzgar hızı ($\sqrt{u_{10}^2 + v_{10}^2}$)
  4. `era5_ssrd_wm2`: Yüzeye ulaşan aşağı yönlü güneş radyasyonu ($\text{W/m}^2$)

---

### 📐 Görev 5: Ortak 100 m Metrik Izgara (EPSG:32636)
- **Projeksiyon:** WGS 84 / UTM Zone 36N (EPSG:32636), merkezi meridyen: $33^\circ\text{E}$ (Ankara için deformasyonsuz metrik referans).
- **Hücre Boyutu:** $100\text{ m} \times 100\text{ m}$ ($1\text{ ha}$ / hücre).
- **Hücre Sayısı:** 4 mahallenin çekirdek ve 500 m tampon alanlarını kapsayan toplam **2.576 benzersiz ızgara hücresi**.
- **Toplam Veri Kümesi Boyutu:** 2.576 hücre $\times$ 18 Landsat sahnesi = **46.368 satır**.

---

## 3. Veri Sözlüğü (`train_grid_100m.csv`)

| Sütun Adı | Veri Tipi | Birim / Format | Açıklama |
| :--- | :--- | :--- | :--- |
| `cell_id` | String | `CELL_XXXXX` | 100 m ızgara hücresinin benzersiz kimlik kodu. |
| `mahalle_id` | Integer | 1, 2, 3, 4 | Mahalle numarası (1: Demetevler, 2: Cebeci, 3: Yenibatı, 4: Koru). |
| `mahalle_name` | String | İsim | Mahalle adı. |
| `ilce` | String | İsim | İlçe adı (Yenimahalle / Çankaya). |
| `doku_tipi` | String | Metin | Kentsel doku kategorisi. |
| `is_buffer` | Integer | 0 veya 1 | 0: Mahalle çekirdeği, 1: 500 m eğitim tampon bölgesi. |
| `x_utm36n` | Float | Metre | UTM Zone 36N X (Easting) merkez koordinatı. |
| `y_utm36n` | Float | Metre | UTM Zone 36N Y (Northing) merkez koordinatı. |
| `latitude` | Float | Derece | WGS84 Enlem (EPSG:4326). |
| `longitude` | Float | Derece | WGS84 Boylam (EPSG:4326). |
| `scene_id` | String | Kod | Landsat Collection 2 sahne kimliği. |
| `satellite` | String | Metin | Landsat 8 veya Landsat 9. |
| `date` | String | `YYYY-MM-DD` | Sahne çekim tarihi. |
| `acquisition_time_gmt` | String | `HH:MM:SS` | Landsat gerçek GMT çekim zamanı. |
| `era5_nearest_hour_gmt`| String | `HH:MM:SS` | Eşleştirilen en yakın saatlik ERA5 zamanı. |
| `time_diff_minutes` | Float | Dakika | Çekim anı ile ERA5 anı arasındaki mutlak zaman farkı. |
| `landsat_st_dn` | Integer | DN (16-bit) | Landsat ST_B10 ham piksel değeri. |
| **`lst_celsius`** | Float | $^\circ\text{C}$ | **Hedef Değişken (Zemin Gerçeği):** Resmi USGS formülüyle hesaplanan yüzey sıcaklığı. |
| `st_qa_kelvin` | Float | Kelvin | ST_QA termal belirsizlik kestirimi. |
| `qa_pixel_clear` | Integer | 0 veya 1 | 1: Bulut/gölge/su içermeyen geçerli kara pikseli. |
| **`ndvi_100m`** | Float | $[-1, +1]$ | 100 m hücreye indirgenmiş Sentinel-2 NDVI medyan değeri. |
| **`ndbi_100m`** | Float | $[-1, +1]$ | 100 m hücreye indirgenmiş Sentinel-2 NDBI medyan değeri. |
| **`era5_t2m_c`** | Float | $^\circ\text{C}$ | Eşleştirilen ERA5 saatlik 2m hava sıcaklığı. |
| **`era5_rh_pct`** | Float | % | Eşleştirilen ERA5 saatlik bağıl nem. |
| **`era5_wind_speed_ms`**| Float | m/s | Eşleştirilen ERA5 saatlik 10m rüzgar hızı. |
| **`era5_ssrd_wm2`** | Float | $\text{W/m}^2$ | Eşleştirilen ERA5 saatlik güneş radyasyonu. |

---

## 4. İstatistiksel Dağılım ve Fiziksel Tutarlılık Kanıtı

Pilot mahallelerin çekirdek alanlarındaki ortalama göstergeler Ankara'nın gerçek mikroklima özelliklerini kanıtlamaktadır:

```
              lst_celsius (°C)   ndvi_100m     ndbi_100m   Doku Özelliği
mahalle_name                                                            
Demetevler         47.07           0.12          +0.28     Aşırı Yoğun UHI Sıcak Noktası
Cebeci             38.69           0.24          +0.12     Tarihi / Karma Kentsel Alan
Yenibatı           31.54           0.35          +0.01     Planlı Banliyö / Parklar
Koru               22.90           0.58          -0.19     Yeşil Koridor / Serinleme Adası
```

- **Demetevler:** Düşük NDVI (0.12) ve yüksek NDBI (+0.28) ile $47^\circ\text{C}$ yüzey sıcaklığına ulaşarak kentsel ısı adasının zirvesini oluşturur.
- **Koru:** Yüksek vejetasyon (NDVI 0.58) ve negatif yapılaşma indeksi (NDBI -0.19) sayesinde Demetevler'den tam **$24.17^\circ\text{C}$ daha serindir**.

---

## 5. 2. Kişi (ML & Modelleme Mühendisi) İçin Kullanım Kılavuzu

1. **Öznitelik ve Hedef Ayrımı:**
   - **X (Features):** `['ndvi_100m', 'ndbi_100m', 'era5_t2m_c', 'era5_rh_pct', 'era5_wind_speed_ms', 'era5_ssrd_wm2', 'x_utm36n', 'y_utm36n']`
   - **y (Target):** `lst_celsius`
2. **Validasyon / Split Önerisi:**
   - **Uzamsal Genelleme (Spatial CV):** `GroupKFold(groups=df['mahalle_id'])` kullanarak modelin görmediği bir kentsel dokuya genelleme yeteneğini ölçün.
   - **Tampon / Çekirdek Eğitimi:** Modeli `is_buffer == 1` ve `is_buffer == 0` verileriyle eğitip yalnız `is_buffer == 0` çekirdek mahallelerde nihai test skorunu (RMSE, $R^2$) raporlayın.
3. **30 Metre Süper-Çözünürlük (Downscaling Inference):**
   - Modelinizi 100 m ızgarada eğittikten sonra, `s2_features_30m.tif` dosyasından 30 m çözünürlükteki NDVI ve NDBI değerlerini okuyun.
   - İlgili sahnenin ERA5 değerlerini raster grid üzerine yayın (broadcast).
   - Eğitilmiş model ile piksel düzeyinde tahmin yürüterek **30 m çözünürlüklü ultra-yüksek çözünürlüklü LST haritası** oluşturun!
