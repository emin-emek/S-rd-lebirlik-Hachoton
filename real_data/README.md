# Gerçek Veri Setleri (`real_data/`)

Bu klasördeki tüm dosyalar **%100 gerçek resmî kurum envanterleri, açık uydu gözlemleri, saatlik meteorolojik arşivler ve hakemli saha/deney makalelerinden** derlenmiştir. Hiçbir sentetik, uydurulmuş veya rastgele üretilmiş veri içermez.

## Dosya Listesi ve Kaynakları

1. **`turkiye_asfalt_uretim_ve_envanter.csv`**
   - **İçerik:** Türkiye geneli BSK üretimi (26,7 milyon ton), katman/tür oranları, Polimer Modifiye BSK (750.000 ton), Taş Mastik Asfalt / SMA (410.000 ton), Sathi Kaplama (235 km²), geri kazanılmış asfalt ve büyükşehir üretimleri.
   - **Kaynaklar:** ASMÜD (2024 İstatistikleri), KGM (01.01.2026 yol ağı envanteri), İSFALT (2024 Faaliyet Raporu s. 50), Ankara Büyükşehir Belediyesi (2024 Faaliyet Raporu), İzmir Büyükşehir Belediyesi (2024).

2. **`asfalt_turleri_saha_soguma_verileri.csv`**
   - **İçerik:** Geleneksel sıcak asfalt (BSK), yüksek albedolu serin kaplama (CoolSeal), inşaat uyumlu yansıtıcı kaplama (CARC), süper ısı yansıtıcı kaplama (SRHRC), renkli kaplamalar, açık renkli agregalı sathi kaplama, gözenekli/geçirgen asfalt (kuru gündüz vs. gece) ve taş mastik asfalt (SMA) için **gerçek saha ve deneysel yüzey sıcaklığı farkları (°C)**.
   - **Kaynaklar (DOI):**
     - `https://doi.org/10.1038/s41467-023-36972-5` (Schneider vd. 2023, *Nature Communications*)
     - `https://doi.org/10.3390/ma19235080` (*Materials* 2026)
     - `https://doi.org/10.3390/coatings9120802` (*Coatings* 2019)
     - `https://doi.org/10.3390/buildings11030094` (*Buildings* 2021)
     - `https://doi.org/10.3390/ma14123431` (*Materials* 2021)
     - `https://doi.org/10.3390/ma19020260` (*Materials* 2026)

3. **`sehir_bazli_gercek_landsat_nasa_power.csv`**
   - **İçerik:** Ankara, İstanbul, İzmir ve Bursa asfalt yol koridorları için USGS Landsat 8/9 C2 L2 gerçek yüzey sıcaklığı (`ST_B10`, `qa_pixel=21824` bulutsuz piksel), NDVI, NDBI ve eşzamanlı saatlik NASA POWER meteoroloji gözlemleri (`air_t2m_c`, `rh_pct`, `wind_ms`, `solar_wm2`).

4. **`ankara_resmi_asfalt_envanteri.csv`**
   - **İçerik:** Ankara ili KGM 4. Bölge otoyol (327,0 km BSK), devlet yolu (639,2 km BSK + 195,7 km sathi) ve il yolu (115,5 km BSK + 483,4 km sathi + 46 km diğer; toplam 1.806,8 km) envanteri, ABB 2024 toplam asfalt serimi (2.545.364 ton) ve Çankaya Belediyesi 2024 verisi (55.696,87 ton).

5. **`ankara_gercek_landsat_yaz2024.csv`**
   - **İçerik:** Ankara'da 8 konum (4 pilot mahalle + 4 ana yol/park referans noktası) için Yaz 2024 bulutsuz (`qa_pixel=21824`) 55 gerçek Landsat 8/9 yüzey sıcaklığı ve eşzamanlı NASA POWER meteoroloji gözlemi.

6. **`4_mahalle_gercek_landsat_2024_sahne_ozet.csv`**
   - **İçerik:** Demetevler, Cebeci, Yenibatı ve Koru pilot mahallelerinin 2024 yazındaki 7 bulutsuz Landsat 8/9 sahnesindeki mahalle bazlı gerçek LST (`ort`, `min`, `max`, `p90`), NDVI, NDBI ve eşzamanlı meteoroloji özeti (28 satır).

7. **`4_mahalle_946_cekirdek_hucre_gercek_veri.csv`**
   - **İçerik:** Web panelindeki 4 mahallenin 946 çekirdek (100 m × 100 m) hücresi için gerçek Yaz 2024 ortalama ve 2024-07-23 Landsat 8 LST, NDVI/NDBI, WorldPop 2025 + TÜİK ADNKS 2025 kalibreli nüfus, OSM bina/yol/açık alan m² verileri ve en yakın gerçek okul/sağlık tesisi mesafeleri.

8. **`ankara_gercek_2024_ml_egitim_100m.csv`**
   - **İçerik:** 2.576 analiz hücresi (çekirdek + tampon) ve Yaz 2024 bulutsuz Landsat 8/9 sahneleri üzerinden 100 m çözünürlüklü 17.670 gerçek gözlemlik uydu + NASA POWER ML eğitim alt kümesi (tam 2023–2026 çok yıllı 100.902 gözlemlik seri ise kök dizindeki `landsat_real_lst_100m.csv` dosyasındadır).
