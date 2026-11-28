# EcoPulse — Karar Destek Paneli (`04_web_panel/`)

GAZİ AiTECH 2026 (Akıllı Şehirler Kategorisi) kapsamında Ankara pilot mahalleleri (**Demetevler, Cebeci, Yenibatı, Koru**) için geliştirilen statik, backend'siz, çevrimdışı çalışabilen web harita ve müdahale karar destek arayüzü.

## Özellikler

- **Modül A — Etkileşimli Harita & 8 Katman Motoru (`js/map.js`):**
  - `L.map('map', { preferCanvas: true })` ile 2.576 adet 100 m analiz hücresi.
  - 6 radyo analiz katmanı (`setStyle` ile anlık stil ve lejant güncellemesi): Gözlenen LST, ML Eksik Gün Tahmini (birebir aynı skala), Öncelik Haritası ($H/E/V$), NDVI, NDBI, Kalibre Nüfus & Hassas Gruplar.
  - 2 ek üst katman: `30 m` İstatistiksel Keskinleştirme PNG bindirmesi (`%0–100` saydamlık kaydırıcısı) ve `300 m` Okul/Sağlık Tesisi katmanı.
  - 4 pilot mahalle için `flyToBounds` kısayol butonları, hover tooltip ve tıklama seçim kilidi.
- **Modül B — Teşhis Paneli (`js/panel.js`):**
  - $H / E / V$ ilerleme çubukları, Chart.js yatay SHAP grafiği (`chart.update()`), 300 m kritik tesis yakınlık etiketi, 3 cümlelik karar özeti ve tek sayfalık `@media print` PDF raporu.
- **Modül C — Senaryo Karşılaştırma Motoru (`js/scenario.js`):**
  - Ağaçlandırma birim maliyeti (`500–3.000 TL/m²`), yıllık sulama (`50–400 L/m²/yıl`) ve serin yüzey maliyeti (`250–1.500 TL/m²`) kaydırıcıları + `"Varsayılana Sıfırla"` ile saf JS deterministik karşılaştırma tablosu.
- **Modül D — Bilimsel Güvenilirlik Katmanı (`js/warnings.js`):**
  - Katmana duyarlı üst uyarı şeridi, `"Yöntem & Sınırlar"` doğrulama/duyarlılık modalı ve veri dönemi / OSM ODbL footer'ı.

## Yerel & Çevrimdışı Çalıştırma (Jüri Yedeği)

Tüm JS/CSS kütüphaneleri (`vendor/`) ve veri dosyaları (`data/`) yerel olarak paketlenmiştir. İnternetsiz ortamda dahi çalışır:

- **Windows tek tık:** `baslat_yerel_panel.bat` dosyasına çift tıklayın (`http://127.0.0.1:8765`).
- **Komut satırı:**
  ```bash
  cd 04_web_panel
  python -m http.server 8765 --bind 127.0.0.1
  ```
- **VS Code Live Server:** `04_web_panel/index.html` üzerinde *Open with Live Server* seçin.

## Ücretsiz Yayınlama (Vercel veya GitHub Pages)

- **Vercel:** Yeni proje oluştururken **Root Directory** olarak `04_web_panel` seçin (Build Command boş, Output Directory `.`).
- **GitHub Pages:** Repo ayarlarından Pages kaynağını seçip `04_web_panel/` içeriğini yayınlayın.
