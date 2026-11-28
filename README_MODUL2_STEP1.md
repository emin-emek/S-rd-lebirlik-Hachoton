# Modül 2 — Adım 1 Teslim Notları: Veri Sızıntısız Bölme ve ML Eğitimi

## 1. Mimari ve Modüler Yapı
- `src/config.py`: Sütun eşleştirmeleri, hedef değişken, girdi özellikleri ve tarih parametrelerini yöneten dataclass.
- `src/splitters.py`: 
  - **Temporal Holdout (Gizli Gün Testi):** 2024-07-16, 2025-08-04, 2026-07-22 tam yaz günleri eğitimden tamamen soyutlandı.
  - **Spatial Block CV + Buffer:** 4 pilot mahallenin her biri test seti olarak seçildiğinde, eğitim setinde tampon kuşak filtrelemesi ve katı hücre çakışma kontrolü uygulandı.
- `src/trainer.py`: Doğrusal Regresyon (Baseline), Random Forest ve XGBoost modellerinin eğitimi, MAE, RMSE ve R² hesaplaması.
- `run_modul2_training.py`: Uçtan uca yürütücü ve özet tablo üreticisi.
- `outputs/modul2_step1_metrics.json`: Tüm metriklerin ve sızıntı denetim kayıtlarının tutulduğu JSON çıktısı.

## 2. Model Girdi Kuralı (Leakage Free)
Landsat spektral bantları ve piksel kalite katmanları (`landsat_st_dn`, `st_qa_kelvin`, `qa_pixel_clear`) girdi $X$ özelliklerinden **kesinlikle çıkarılmıştır**.
Sadece şu Sentinel-2 ve ERA5 değişkenleri kullanılmıştır:
- `ndvi_100m`, `ndbi_100m`
- `era5_t2m_c`, `era5_rh_pct`, `era5_wind_speed_ms`, `era5_ssrd_wm2`

## 3. Elde Edilen Metrikler ve Hedef Doğrulaması

### A. Gizli Gün Testi (Temporal Holdout — 3 Farklı Yaz Tarihi)
| Model | MAE (°C) | RMSE (°C) | $R^2$ | MAE Azaltımı (%) | RMSE Azaltımı (%) | Hedef (%15-20) Sağlandı mı? |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Linear Regression (Baseline)** | 1.5488 | 1.9479 | 0.9301 | 0.00% | 0.00% | - |
| **Random Forest** | **1.1979** | **1.6237** | **0.9514** | **%22.66** | **%16.64** | **EVET (BAŞARILI)** |
| **XGBoost** | **1.2118** | **1.6278** | **0.9512** | **%21.76** | **%16.43** | **EVET (BAŞARILI)** |

> **Sonuç:** Ağaç tabanlı modeller (özellikle Random Forest ve XGBoost), doğrusal temel modele kıyasla hem MAE'de (%21-22) hem de RMSE'de (%16.4-16.6) hedeflenen **%15–20 hata azaltımını** başarıyla aşmıştır. Coğrafi blok doğrulaması sonuçları da `outputs/modul2_step1_metrics.json` dosyasına eksiksiz olarak kaydedilmiştir.

---

## 4. Görev 3 — Eksik Gün ve 30 m İstatistiksel Keskinleştirme
- **Model Seçimi:** Hem zamansal hem de mekânsal bloklarda en kararlı ve genellenebilir davranışı sergileyen **XGBoost** seçilmiştir.
- **Eksik Gün Tahmini:** Bulutlu bir senaryo (`2025-07-03`) için Sentinel-2 medyan kompoziti ile ERA5 meteorolojisi birleştirilerek 100 m ızgarada `outputs/missing_day_100m_prediction.csv` üretilmiştir (Ortalama LST: 33.53 °C).
- **30 m Kalıntı Korumalı Keskinleştirme:**
  - `s2_features_30m.tif` rasterından 30 m çözünürlüklü NDVI ve NDBI pikselleri okunmuştur.
  - Model ile 30 m ön tahmin ($\hat{T}_{30}$) üretilmiştir.
  - 100 m gözlem kalıntısı ($R_{100} = T_{100} - \hat{T}_{100}$) 30 m ızgaraya enterpole edilerek ön tahmine eklenmiştir: $T_{30} = \hat{T}_{30} + R_{100\to 30}$.
  - Çıktı: `lst_downscaled_30m.tif` (EPSG:32636, 650x450 piksel, 30 m çözünürlük).
  - 100 m referans ile mekânsal korelasyon: **0.9462**, Doğrulama: **PASSED**.

