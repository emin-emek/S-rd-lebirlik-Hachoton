# Ankara Serin Çatı (Cool Roof) Veri Seti ve Çekme Boru Hattı

Bu klasör, **EcoPulse** simülasyonu için Ankara'nın **25 ilçesi** ve **4 pilot mahallesi** (`Demetevler`, `Cebeci`, `Yenibatı`, `Koru`) özelinde açık uydu, harita ve güneş ışınımı kaynaklarından çekilen **gerçek serin çatı verilerini** ve yeniden çalıştırılabilir veri çekme betiğini içerir.

## Klasördeki Dosyalar

1. **`ankara_serin_cati_ilce_ozeti.csv`** *(29 satır, 38 sütun)*
   - 25 Ankara ilçesi + 4 pilot mahalle için birleştirilmiş tablo.
   - **OSM Bina/Çatı:** 800 m × 800 m (`640.000 m²`) kentsel çekirdek örneklemindeki gerçek bina sayısı, toplam çatı alanı (`m²`), çatı örtü oranı (`%`), konut / ticari-sanayi / kamu (okul-hastane) çatı dağılımı ve 500 m² üstü geniş çatılar.
   - **Sentinel-2 Uydu Albedosu:** Yaz 2024 bulutsuz Sentinel-2 L2A sahnelerinden (`B02, B04, B08, B11, B12`) Liang (2001) geniş bant albedo formülüyle ölçülen mevcut yapılaşmış yüzey/çatı albedosu (`s2_built_surface_albedo`) ve koyu çatı/yapı oranı (`%`, `α < 0.22`).
   - **PVGIS Güneş Işınımı & Serin Çatı Potansiyeli:** Yıllık ve yaz dönemi (Haziran–Ağustos) güneş ışınımı (`kWh/m²`, `W/m²`), hedef serin çatı albedosu (`0.70`) ile elde edilen `Δα`, yansıtılan güneş gücü (`W/m²`), tahmini yüzey/hava soğuma potansiyeli (`°C`) ve tahmini uygulama maliyeti (`TL`).

2. **`ankara_serin_cati_verisi.json`**
   - Aynı 29 bölgenin üst veri (`metadata`), kaynaklar ve simülasyon parametreleriyle birlikte doğrudan web/Python simülasyonuna bağlanabilir JSON sürümü.

3. **`serin_cati_turleri_saha_verileri.csv`**
   - Beyaz TPO membran, akrilik/elastomerik beyaz serin kaplama, serin metal (cool metal) ve soğuk pigmentli kiremit/beton çatı sistemlerinin CRRC, EPA/LBNL ve hakemli çalışmalardan (Synnefa, Santamouris & Akbari 2006/2007/2014) derlenen albedoları, yüzey/iç ortam soğuma verileri ve uygun bina tipleri.

4. **`fetch_ankara_cool_roof.py`**
   - Tüm veriyi sıfırdan (veya kaldığı yerden `checkpoint` desteğiyle) yeniden çeken Python betiği.

## Veri Kaynakları

- **İlçe Merkezleri & Sınır Kutuları:** OpenStreetMap Nominatim API
- **Bina Ayak İzleri & Çatı Etiketleri:** OpenStreetMap Overpass API (`way["building"]`)
- **Mevcut Çatı / Yapı Albedosu:** Copernicus Sentinel-2 L2A COG (Element84 Earth Search STAC, Yaz 2024 sahneleri)
- **Güneş Işınımı:** Avrupa Komisyonu JRC PVGIS v5.2 `MRcalc` API
- **Soğuma & SRI Referansları:** EPA / LBNL Heat Island Group, Cool Roof Rating Council (CRRC), Synnefa vd. (2006, 2007), Santamouris (2014), Li (2025)

## Yeniden Çalıştırma

```bash
python ankara_serin_cati/fetch_ankara_cool_roof.py
```

## Bilimsel Sınırlar Notu
- OSM'de bazı kırsal ilçelerde (ör. `Elmadağ`, `Kalecik`, `Şereflikoçhisar`) bina poligonu çizim yoğunluğu düşüktür ve Nominatim ilçe merkez koordinatını ilçe genel merkezine atayabilmektedir; bu nedenle bu bölgelerdeki `osm_building_count_sample` değeri düşük çıkabilmektedir.
- Sentinel-2 `s2_built_surface_albedo` ölçümü 80 m genel görünüm (overview) piksellerinden yapılaşmış alan maskesiyle hesaplanmıştır; ilçe/mahalle ölçeğinde mevcut çatı/yüzey koyuluğunu karşılaştırmak için uygundur.
