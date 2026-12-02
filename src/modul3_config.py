"""
EcoPulse Modül 3 & 4 Konfigürasyonu
Mekânsal Analiz, Demografi, Öncelik İndeksi, Kritik Tesis, SHAP Müdahale Matrisi
ve Parametrik Maliyet/Su Senaryo Parametreleri.
"""
from dataclasses import dataclass, field
from typing import Dict, List


@dataclass
class Modul34Config:
    # Girdi Dosyaları
    ml_shap_csv: str = "ml_shap_100m.csv"
    pilot_geojson: str = "pilot_mahalleler.geojson"
    tree_species_json: str = "04_web_panel/data/ankara_agac_turleri.json"

    # İndirilen Ham Veri Klasörleri (Scratch)
    worldpop_dir: str = r"C:\Users\Eylül\.gemini\antigravity\brain\a8731857-f31c-4853-a569-099f24cf0e51\scratch\worldpop"
    osm_dir: str = r"C:\Users\Eylül\.gemini\antigravity\brain\a8731857-f31c-4853-a569-099f24cf0e51\scratch\osm"

    # Çıktı Dosyaları
    out_geojson: str = "ankara_final_100m.geojson"
    out_summary_json: str = "mahalle_senaryo_ozet.json"
    out_sensitivity_csv: str = "sensitivity_report.csv"

    # Referans Projeksiyonlar
    metric_crs: str = "EPSG:32636"
    output_crs: str = "EPSG:4326"
    cell_size_m: float = 100.0

    # TÜİK ADNKS 2025 Resmî Nüfus Verileri (31 Aralık 2025)
    tuik_2025_province_pop: Dict[str, int] = field(default_factory=lambda: {
        "Ankara": 5910320
    })
    tuik_2025_district_pop: Dict[str, int] = field(default_factory=lambda: {
        "Çankaya": 952198,
        "Yenimahalle": 721531
    })
    tuik_2025_mahalle_pop: Dict[str, int] = field(default_factory=lambda: {
        "Demetevler": 27139,
        "Cebeci": 4375,
        "Yenibatı": 17184,
        "Koru": 14010
    })

    # Mahalle -> İlçe Eşleştirmesi
    mahalle_to_ilce: Dict[int, str] = field(default_factory=lambda: {
        1: "Yenimahalle",  # Demetevler
        2: "Çankaya",      # Cebeci
        3: "Yenimahalle",  # Yenibatı (Batıkent)
        4: "Çankaya"       # Koru (Çayyolu)
    })

    # Öncelik İndeksi Ağırlıkları (Baz Senaryo)
    w_H: float = 0.40  # Isı Tehlikesi
    w_E: float = 0.35  # Maruziyet (Nüfus)
    w_V: float = 0.25  # Hassasiyet (0-14 ve 65+ yaş)

    # Kritik Tesis Yakınlık Parametreleri
    critical_buffer_m: float = 300.0
    high_priority_quantile: float = 0.75  # Üst %25 yüksek öncelikli hücreler

    # Parametrik Maliyet ve Su İhtiyacı Katsayıları (Deterministik Model)
    # Kaynak varsayımı: Ankara belediye birim fiyat cetvelleri ve yarı kurak iklim peyzaj sulama normları
    afforestation_cost_tl_per_m2: float = 850.0       # Dikim, toprak ıslahı ve damla sulama kurulumu
    afforestation_water_m3_per_m2_yr: float = 0.60   # Yıllık sulama ihtiyacı (600 L/m2/yıl)
    afforestation_om_tl_per_m2_yr: float = 45.0       # Yıllık sulama + bakım işletme gideri

    cool_surface_cost_tl_per_m2: float = 420.0       # Yüksek albedo serin çatı / serin kaplama
    cool_surface_water_m3_per_m2_yr: float = 0.0     # Sıfır sulama varsayımı
    cool_surface_om_tl_per_m2_yr: float = 0.0        # Sıfır sulama işletme gideri

    # Müdahale uygulanacak uygunluk oranı (ön uygunluk alanının gerçekçi uygulama faktörü)
    # Tam uygun alanın %100'ü yerine örneğin %100 potansiyel üzerinden hesaplanır (parametre = 1.0)
    suitability_application_factor: float = 1.0

    # Veri Kaynağı URL'leri (Şeffaflık ve Doğrulama İçin)
    data_sources: Dict[str, str] = field(default_factory=lambda: {
        "worldpop_total_2025": "https://data.worldpop.org/GIS/Population/Global_2015_2030/R2025A/2025/TUR/v1/100m/constrained/tur_pop_2025_CN_100m_R2025A_v1.tif",
        "worldpop_agesex_2025_dir": "https://data.worldpop.org/GIS/AgeSex_structures/Global_2015_2030/R2025A/2025/TUR/v1/100m/constrained/",
        "tuik_adnks_2025": "https://data.tuik.gov.tr/ (ADNKS 2025 İl/İlçe/Mahalle Nüfus İstatistikleri)",
        "osm_overpass": "https://overpass-api.de/api/interpreter (OpenStreetMap via osmnx 2.2.0)",
        "abb_seffaf_ankara": "https://seffaf.ankara.bel.tr/ & https://ulasav.csb.gov.tr/",
        "abb_tree_guides": "ABB Çevre Koruma ve Kontrol Dairesi Başkanlığı (Ankara İklimine Uygun Yerli Yapraklı & İbreli Ağaç Rehberleri)",
        "ogm_fidan_prices": "https://www.ogm.gov.tr/ (OGM 2025-2026 Fidan Satış Fiyat Listeleri)",
        "wucols_fao56": "UCANR WUCOLS IV & MGM Ankara FAO-56 ETo",
        "ts8146_standard": "TS 8146 Şehiriçi Yol ve Meydan Ağaçlandırması Tasarım ve Dikim Kuralları"
    })
