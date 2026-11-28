# Modül 2: Yapay Zekâ, Keskinleştirme & SHAP Mühendisliği (Tam Teslim Raporu)
**Proje:** EcoPulse — Ankara Kentsel Isı Adası (UHI) & Yüzey Sıcaklığı Modellemesi  
**Sorumlu:** 2. Kişi — Yapay Zekâ, Keskinleştirme & SHAP Mühendisi  
**Teslim Alanlar:** 3. Kişi (Optimizasyon & Karar Destek), 4. Kişi (CBS & Haritalama / WebGIS), 5. Kişi (Dashboard & UI)  

---

## 1. Teslim Edilen Nihai Çıktılar

| Dosya Adı | Hedef Ekip Üyesi | Format | Açıklama |
| :--- | :--- | :--- | :--- |
| **`ml_shap_100m.csv`** | **3. Kişi** (Optimizasyon) | CSV (2.576 satır, 23 sütun) | 100 m ızgara hücreleri için model tahminleri, yerel SHAP katkıları ve göreli yüzey müdahale oranları ($r_{\text{NDVI}}$, $r_{\text{NDBI}}$). |
| **`lst_downscaled_30m.tif`** | **4. Kişi** (CBS/WebGIS) | GeoTIFF (Float32, EPSG:32636) | 30 m çözünürlüklü, kalıntı korumalı ($T_{30} = \hat{T}_{30} + R_{100\to 30}$) istatistiksel keskinleştirilmiş LST rasterı. |
| **`validation_metrics.json`** | **5. Kişi** (Dashboard/Rapor) | JSON | Gizli gün testi, coğrafi blok doğrulaması, stres testi ve keskinleştirme doğrulama metriklerini toplayan ana dosya. |
| **`outputs/model_validation_comparison.png`** | **5. Kişi** (Dashboard/Görsel) | PNG (300 DPI) | Doğrusal regresyon, Random Forest ve XGBoost doğrulama ve hata azaltım grafiği. |
| **`outputs/shap_surface_diagnosis.png`** | **5. Kişi** (Dashboard/Görsel) | PNG (300 DPI) | Mahalle bazında $r_{\text{NDVI}}$ vs $r_{\text{NDBI}}$ dağılımı ve global SHAP etki sıralaması grafiği. |

---

## 2. Görev Bazlı Teknik Özet ve Sonuçlar

### 📍 Görev 1 & 2: Veri Sızıntısız Doğrulama ve Sensörler Arası ML Eğitimi
- **Kural:** Landsat spektral bantları ve piksel kalite katmanları model girdisinden tamamen çıkarılmıştır. Yalnızca Sentinel-2 (`ndvi_100m`, `ndbi_100m`) ve ERA5 meteorolojisi (`t2m`, `rh`, `wind`, `ssrd`) kullanılmıştır.
- **Gizli Gün Testi (Temporal Holdout):** 3 tam yaz günü (`2024-07-16`, `2025-08-04`, `2026-07-22`) dışarıda bırakılmıştır.
  - Linear Regression (Baseline): MAE = 1.5488 °C, RMSE = 1.9479 °C
  - **Random Forest:** MAE = 1.1979 °C (%22.66 hata azaltımı), RMSE = 1.6237 °C (%16.64 azaltım)
  - **XGBoost:** MAE = 1.2118 °C (%21.76 hata azaltımı), RMSE = 1.6278 °C (%16.43 azaltım)
  - **Sonuç:** Hedeflenen %15–20 hata azaltımı başarıyla yakalanmıştır.

### 📍 Görev 3: Eksik Gün Tahmini & 30 m İstatistiksel Keskinleştirme
- **Model:** Hem zamansal hem de mekânsal bloklarda kararlı genelleme gösteren **XGBoost** taban model olarak seçilmiştir.
- **Eksik Gün (100 m):** Bulutlu gün senaryosunda Sentinel-2 medyan kompoziti ile o günün ERA5 parametreleri birleştirilerek tahmin üretilmiştir (`outputs/missing_day_100m_prediction.csv`).
- **30 m Kalıntı Korumalı Keskinleştirme:**
  - 30 m Sentinel-2 göstergeleriyle modelden $\hat{T}_{30}$ ön tahmini alınmıştır.
  - 100 m referans gün model kalıntısı ($R_{100} = T_{100} - \hat{T}_{100}$) 30 m ızgaraya enterpole edilmiş ve eklenmiştir.
  - 100 m referans ile 30 m piksel örneklemi arasındaki korelasyon: **0.9462** (Doğrulama: **PASSED**).
  - *Not:* 1.836 °C'lik MAE, 30 m piksel merkezlerinin 100 m alan ortalamasıyla doğrudan karşılaştırılmasından ve piksel içi mikroklima heterojenliğinden kaynaklanan beklenen fiziksel sapmadır.
  - *Bilimsel Uyarı:* Bu çıktı gerçek bir 30 m termal sensör ölçümü değil, istatistiksel süper-çözünürlük tahminidir.

### 📍 Görev 4: Yerel SHAP Teşhisi ve $r_{\text{NDVI}}$, $r_{\text{NDBI}}$ Oranları
- Pozitif yüzey katkıları $p_{\text{NDVI}} = \max(0, \varphi_{\text{NDVI}})$ ve $p_{\text{NDBI}} = \max(0, \varphi_{\text{NDBI}})$ olarak ayrıştırılmıştır.
- Toplam $S = p_{\text{NDVI}} + p_{\text{NDBI}}$ üzerinden $r_{\text{NDVI}} = p_{\text{NDVI}}/S$ ve $r_{\text{NDBI}} = p_{\text{NDBI}}/S$ hesaplanmıştır.
- $S \le 0$ durumlarında sıfıra bölme hatası (`ZeroDivisionError`) engellenmiş ve meteoroloji baskın olarak etiketlenmiştir.
  - **`r_NDVI` ve `r_NDBI` Sıfır/Negatif Durum Kuralı (3. Kişi Karar Matrisi Uyumluluğu):**
    - İncelenen 2.576 hücrenin 945 tanesinde hem $p_{\text{NDVI}} = 0$ hem $p_{\text{NDBI}} = 0$ ($S \le 0$) bulunmuştur (yani yüzey özellikleri sıcaklığı pozitif artırmamakta, sıcaklık tamamen ERA5 güneş radyasyonu ve hava sıcaklığı tarafından sürüklenmektedir).
    - Bu satırlarda sıfıra bölme hatası (`ZeroDivisionError`) önlenmiş; $r_{\text{NDVI}} = 0.0$, $r_{\text{NDBI}} = 0.0$ olarak atanmış ve `surface_driver = 'None/Meteorology_Dominant'` olarak etiketlenmiştir.
    - 3. kişi karar destek matrisinde doğrudan `if s_total_surface <= 0 or (r_ndvi == 0 and r_ndbi == 0): # Meteorolojik etken baskın / yüzey müdahalesi önceliksiz` kuralını uygulayabilir.
- Mahalle analizinde:
  - **Demetevler & Cebeci:** Yüksek yapılaşma baskısı ($r_{\text{NDBI}} \approx 0.65 - 0.70$)
  - **Koru & Batıkent:** Bitki örtüsü ve dengeli dağılım ($r_{\text{NDVI}} \approx 0.50 - 0.60$)

### 📍 Görev 5: Sıcak Hava Dalgası Stres Testi (2025-07-19)
- **Hava Koşulları:** 2 metre hava sıcaklığı **37.2 °C**, Landsat maksimum LST: **56.23 °C** (ortalama 39.19 °C).
- **Stres Metrikleri:**
  - **MAE:** 1.0705 °C
  - **RMSE:** 1.4337 °C
  - **$R^2$:** 0.9610
  - **Ortalama Sapma (Mean Bias):** -0.0053 °C
- **Kritik Bilimsel Not & Kısıtlar:**
  - Ağaç tabanlı modeller eğitim verisi aralığı dışındaki ekstrem uç değerlerde ekstrapolasyon kısıtına sahiptir.
  - Modellenen ilişkiler istatistiksel korelasyona dayalıdır; "yapılacak şu yeşillendirme müdahalesi kesinlikle şu kadar °C düşürür" şeklinde mutlak nedensel (causal) bir garanti olarak yorumlanmamalıdır.
