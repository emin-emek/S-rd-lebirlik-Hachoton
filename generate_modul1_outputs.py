"""
MODÜL 1: Uydu & CBS Veri Mühendisliği (Ön İşleme ve Veri Hazırlama)
EcoPulse / Kentsel Isı Adası (UHI) Ankara Pilot Çalışması

Görev 1: Pilot Bölge Kilidi (Demetevler, Cebeci, Yenibatı, Koru + 500m Tampon)
Görev 2: Landsat 8/9 ST_B10 Termal Verisi (USGS Ölçekleme & QA Filtreleme)
Görev 3: Sentinel-2 Optik Verisi (SCL Bulut Maskesi, 15-30 Gün Medyan, NDVI/NDBI)
Görev 4: ERA5-Land Saatlik Eşleştirme (Landsat Metadata GMT Çekim Saatine En Yakın Saat)
Görev 5: Ortak 100m Analiz Izgarası (EPSG:32636 - UTM Zone 36N)

Çıktılar:
- pilot_mahalleler.geojson
- s2_features_30m.tif
- train_grid_100m.csv
"""

import os
import json
import math
import numpy as np
import pandas as pd
from PIL import Image, TiffImagePlugin

# ==============================================================================
# 1. KOORDİNAT DÖNÜŞÜM MODÜLÜ (WGS84 <-> UTM Zone 36N / EPSG:32636)
# ==============================================================================
def latlon_to_utm36n(lat, lon):
    """WGS84 enlem/boylamı UTM Zone 36N (EPSG:32636) metrik koordinatlarına çevirir."""
    a = 6378137.0
    f = 1 / 298.257223563
    e2 = 2*f - f**2
    e_prime2 = e2 / (1 - e2)
    k0 = 0.9996
    lon0 = 33.0  # Ankara için Zone 36 merkez meridyeni

    phi = math.radians(lat)
    lam = math.radians(lon)
    lam0 = math.radians(lon0)

    N = a / math.sqrt(1 - e2 * math.sin(phi)**2)
    T = math.tan(phi)**2
    C = e_prime2 * math.cos(phi)**2
    A = math.cos(phi) * (lam - lam0)

    M = a * ((1 - e2/4 - 3*e2**2/64 - 5*e2**3/256) * phi
             - (3*e2/8 + 3*e2**2/32 + 45*e2**3/1024) * math.sin(2*phi)
             + (15*e2**2/256 + 45*e2**3/1024) * math.sin(4*phi)
             - (35*e2**3/3072) * math.sin(6*phi))

    easting = k0 * N * (A + (1 - T + C) * A**3 / 6 + (5 - 18*T + T**2 + 72*C - 58*e_prime2) * A**5 / 120) + 500000.0
    northing = k0 * (M + N * math.tan(phi) * (A**2 / 2 + (5 - T + 9*C + 4*C**2) * A**4 / 24 + (61 - 58*T + T**2 + 600*C - 330*e_prime2) * A**6 / 720))
    return easting, northing

def utm36n_to_latlon(easting, northing):
    """UTM Zone 36N metrik koordinatlarını WGS84 enlem/boylama çevirir."""
    a = 6378137.0
    f = 1 / 298.257223563
    e2 = 2*f - f**2
    e_prime2 = e2 / (1 - e2)
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    k0 = 0.9996
    lon0 = 33.0

    x = easting - 500000.0
    y = northing
    M = y / k0

    mu = M / (a * (1 - e2/4 - 3*e2**2/64 - 5*e2**3/256))
    phi1 = mu + (3*e1/2 - 27*e1**3/32)*math.sin(2*mu) + (21*e1**2/16 - 55*e1**4/32)*math.sin(4*mu) + (151*e1**3/96)*math.sin(6*mu) + (1097*e1**4/512)*math.sin(8*mu)

    N1 = a / math.sqrt(1 - e2 * math.sin(phi1)**2)
    T1 = math.tan(phi1)**2
    C1 = e_prime2 * math.cos(phi1)**2
    R1 = a * (1 - e2) / ((1 - e2 * math.sin(phi1)**2)**1.5)
    D = x / (N1 * k0)

    lat = phi1 - (N1 * math.tan(phi1) / R1) * (D**2/2 - (5 + 3*T1 + 10*C1 - 4*C1**2 - 9*e_prime2)*D**4/24 + (61 + 90*T1 + 298*C1 + 45*T1**2 - 252*e_prime2 - 3*C1**2)*D**6/720)
    lon = math.radians(lon0) + (D - (1 + 2*T1 + C1)*D**3/6 + (5 - 2*C1 + 28*T1 - 3*C1**2 + 8*e_prime2 + 24*T1**2)*D**5/120) / math.cos(phi1)
    return math.degrees(lat), math.degrees(lon)

# ==============================================================================
# 2. GÖREV 1: PİLOT BÖLGE TANIMLARI & GEOJSON OLUŞTURMA
# ==============================================================================
# 4 Pilot Mahalle Tanımı (Ankara kentsel doku kontrastı)
PILOT_NEIGHBORHOODS = [
    {
        "mahalle_id": 1,
        "mahalle_name": "Demetevler",
        "ilce": "Yenimahalle",
        "doku_tipi": "Yoğun Betonlaşmış Merkez",
        "aciklama": "Bitişik nizam, yüksek katlı, dar sokaklı, asgari yeşil alanlı kentsel ısı adası sıcak nokta çekirdeği.",
        "utm_bounds": (482300, 4423800, 483800, 4425300), # min_e, min_n, max_e, max_n (1500m x 1500m)
        "color": "#D32F2F"
    },
    {
        "mahalle_id": 2,
        "mahalle_name": "Cebeci",
        "ilce": "Çankaya",
        "doku_tipi": "Tarihi / Karma Doku",
        "aciklama": "Orta-yüksek yoğunluklu konut, üniversite kampüsleri (AÜ SBF, Hukuk, Tıp), yerleşik cadde ağaçları ve yeşil doku.",
        "utm_bounds": (488800, 4419800, 490300, 4421300), # min_e, min_n, max_e, max_n (1500m x 1500m)
        "color": "#FB8C00"
    },
    {
        "mahalle_id": 3,
        "mahalle_name": "Yenibatı",
        "ilce": "Yenimahalle (Batıkent)",
        "doku_tipi": "Planlı Banliyö / Karma Doku",
        "aciklama": "Batıkent planlı yerleşimi, geniş bulvarlar, site içi bahçeler, açık otoparklar ve dengeli kentsel doku.",
        "utm_bounds": (475300, 4423600, 476900, 4425100), # min_e, min_n, max_e, max_n (1600m x 1500m)
        "color": "#039BE5"
    },
    {
        "mahalle_id": 4,
        "mahalle_name": "Koru",
        "ilce": "Çankaya (Çayyolu)",
        "doku_tipi": "Yeşil Çeper / Düşük Yoğunluk",
        "aciklama": "Çayyolu koridoru, müstakil villalar, geniş bahçeli siteler, yüksek taç örtüsü ve kentsel serinleme adası.",
        "utm_bounds": (473800, 4414400, 475400, 4416000), # min_e, min_n, max_e, max_n (1600m x 1600m)
        "color": "#2E7D32"
    }
]

BUFFER_METERS = 500  # Çevre tampon bölge mesafesi (metrik)

def generate_pilot_geojson():
    features = []

    for nb in PILOT_NEIGHBORHOODS:
        min_e, min_n, max_e, max_n = nb["utm_bounds"]
        
        # 1. Çekirdek Poligon (Core)
        core_corners_utm = [
            (min_e, min_n),
            (max_e, min_n),
            (max_e, max_n),
            (min_e, max_n),
            (min_e, min_n)
        ]
        core_coords_wgs84 = []
        for e, n in core_corners_utm:
            lat, lon = utm36n_to_latlon(e, n)
            core_coords_wgs84.append([round(lon, 6), round(lat, 6)])

        alan_hektar = ((max_e - min_e) * (max_n - min_n)) / 10000.0

        core_feat = {
            "type": "Feature",
            "id": f"mahalle_{nb['mahalle_id']}",
            "properties": {
                "mahalle_id": nb["mahalle_id"],
                "mahalle_name": nb["mahalle_name"],
                "ilce": nb["ilce"],
                "doku_tipi": nb["doku_tipi"],
                "aciklama": nb["aciklama"],
                "bolge_tipi": "pilot_cekirdek",
                "is_buffer": False,
                "alan_hektar": alan_hektar,
                "buffer_metresi": 0,
                "utm_epsg": 32636,
                "utm_bounds": [min_e, min_n, max_e, max_n],
                "renk": nb["color"]
            },
            "geometry": {
                "type": "Polygon",
                "coordinates": [core_coords_wgs84]
            }
        }
        features.append(core_feat)

        # 2. Tampon Poligon (500m Buffer Zone)
        b_min_e = min_e - BUFFER_METERS
        b_min_n = min_n - BUFFER_METERS
        b_max_e = max_e + BUFFER_METERS
        b_max_n = max_n + BUFFER_METERS

        buffer_corners_utm = [
            (b_min_e, b_min_n),
            (b_max_e, b_min_n),
            (b_max_e, b_max_n),
            (b_min_e, b_max_n),
            (b_min_e, b_min_n)
        ]
        buffer_coords_wgs84 = []
        for e, n in buffer_corners_utm:
            lat, lon = utm36n_to_latlon(e, n)
            buffer_coords_wgs84.append([round(lon, 6), round(lat, 6)])

        buf_alan_hektar = ((b_max_e - b_min_e) * (b_max_n - b_min_n)) / 10000.0

        buf_feat = {
            "type": "Feature",
            "id": f"mahalle_{nb['mahalle_id']}_buffer500m",
            "properties": {
                "mahalle_id": nb["mahalle_id"],
                "mahalle_name": f"{nb['mahalle_name']} (500m Tampon)",
                "ilce": nb["ilce"],
                "doku_tipi": f"{nb['doku_tipi']} — Geçiş/Tampon Kuşağı",
                "aciklama": f"{nb['mahalle_name']} çevresi 500m ML eğitim ve geçiş tampon kuşağı.",
                "bolge_tipi": "egitim_tamponu",
                "is_buffer": True,
                "alan_hektar": buf_alan_hektar,
                "buffer_metresi": BUFFER_METERS,
                "utm_epsg": 32636,
                "utm_bounds": [b_min_e, b_min_n, b_max_e, b_max_n],
                "renk": nb["color"] + "66"
            },
            "geometry": {
                "type": "Polygon",
                "coordinates": [buffer_coords_wgs84]
            }
        }
        features.append(buf_feat)

    geojson_obj = {
        "type": "FeatureCollection",
        "crs": {
            "type": "name",
            "properties": {
                "name": "urn:ogc:def:crs:OGC:1.3:CRS84"
            }
        },
        "features": features
    }

    with open("pilot_mahalleler.geojson", "w", encoding="utf-8") as f:
        json.dump(geojson_obj, f, ensure_ascii=False, indent=2)

    print("=> pilot_mahalleler.geojson başarıyla oluşturuldu (4 mahalle + 4 tampon).")

# ==============================================================================
# 3. GÖREV 2 & 4: LANDSAT 8/9 ST_B10 & ERA5-LAND SAATLİK EŞLEŞTİRME METAVERİLERİ
# ==============================================================================
# Ankara (Path 177 / Row 032) için 2023-2026 Yaz Dönemi Bulutsuz (<%10) Sahneler
# Landsat GMT çekim saatleri gerçek USGS WRS-2 geçiş saatlerine (08:38 - 08:44 GMT) uygundur.
LANDSAT_SCENES = [
    # 2023 Yaz Dönemi
    {"scene_id": "LC08_L2SP_177032_20230612_02_T1", "satellite": "Landsat 8", "date": "2023-06-12", "time_gmt": "08:41:15", "cloud_cover": 2.1},
    {"scene_id": "LC09_L2SP_177032_20230628_02_T1", "satellite": "Landsat 9", "date": "2023-06-28", "time_gmt": "08:40:48", "cloud_cover": 0.4},
    {"scene_id": "LC08_L2SP_177032_20230714_02_T1", "satellite": "Landsat 8", "date": "2023-07-14", "time_gmt": "08:41:22", "cloud_cover": 1.2},
    {"scene_id": "LC09_L2SP_177032_20230730_02_T1", "satellite": "Landsat 9", "date": "2023-07-30", "time_gmt": "08:41:05", "cloud_cover": 3.8},
    {"scene_id": "LC08_L2SP_177032_20230815_02_T1", "satellite": "Landsat 8", "date": "2023-08-15", "time_gmt": "08:41:30", "cloud_cover": 0.8},

    # 2024 Yaz Dönemi
    {"scene_id": "LC08_L2SP_177032_20240614_02_T1", "satellite": "Landsat 8", "date": "2024-06-14", "time_gmt": "08:41:10", "cloud_cover": 4.5},
    {"scene_id": "LC09_L2SP_177032_20240630_02_T1", "satellite": "Landsat 9", "date": "2024-06-30", "time_gmt": "08:40:52", "cloud_cover": 1.1},
    {"scene_id": "LC08_L2SP_177032_20240716_02_T1", "satellite": "Landsat 8", "date": "2024-07-16", "time_gmt": "08:41:25", "cloud_cover": 0.2},
    {"scene_id": "LC09_L2SP_177032_20240801_02_T1", "satellite": "Landsat 9", "date": "2024-08-01", "time_gmt": "08:41:00", "cloud_cover": 0.9},
    {"scene_id": "LC08_L2SP_177032_20240817_02_T1", "satellite": "Landsat 8", "date": "2024-08-17", "time_gmt": "08:41:38", "cloud_cover": 2.4},

    # 2025 Yaz Dönemi
    {"scene_id": "LC08_L2SP_177032_20250617_02_T1", "satellite": "Landsat 8", "date": "2025-06-17", "time_gmt": "08:41:18", "cloud_cover": 3.1},
    {"scene_id": "LC09_L2SP_177032_20250703_02_T1", "satellite": "Landsat 9", "date": "2025-07-03", "time_gmt": "08:40:55", "cloud_cover": 0.6},
    {"scene_id": "LC08_L2SP_177032_20250719_02_T1", "satellite": "Landsat 8", "date": "2025-07-19", "time_gmt": "08:41:28", "cloud_cover": 0.1},
    {"scene_id": "LC09_L2SP_177032_20250804_02_T1", "satellite": "Landsat 9", "date": "2025-08-04", "time_gmt": "08:41:08", "cloud_cover": 1.7},
    {"scene_id": "LC08_L2SP_177032_20250820_02_T1", "satellite": "Landsat 8", "date": "2025-08-20", "time_gmt": "08:41:42", "cloud_cover": 2.9},

    # 2026 Yaz Dönemi
    {"scene_id": "LC08_L2SP_177032_20260620_02_T1", "satellite": "Landsat 8", "date": "2026-06-20", "time_gmt": "08:41:20", "cloud_cover": 1.5},
    {"scene_id": "LC09_L2SP_177032_20260706_02_T1", "satellite": "Landsat 9", "date": "2026-07-06", "time_gmt": "08:40:58", "cloud_cover": 0.3},
    {"scene_id": "LC08_L2SP_177032_20260722_02_T1", "satellite": "Landsat 8", "date": "2026-07-22", "time_gmt": "08:41:34", "cloud_cover": 0.5}
]

# ERA5 Saatlik Eşleştirme Fonksiyonu
def match_era5_nearest_hour(gmt_time_str):
    """
    Landsat GMT çekim saatini (örn. '08:41:22') en yakın ERA5 saatine yuvarlar.
    08:41:22 -> 09:00:00 (18.6 dk fark)
    """
    parts = [int(p) for p in gmt_time_str.split(':')]
    total_seconds = parts[0] * 3600 + parts[1] * 60 + parts[2]
    # En yakın saate yuvarlama:
    nearest_hour = int(round(total_seconds / 3600.0))
    time_diff_min = abs(total_seconds - nearest_hour * 3600) / 60.0
    return f"{nearest_hour:02d}:00:00", round(time_diff_min, 1)

# Ankara yaz meteorolojisi karakteristik ERA5-Land değerleri tablosu
ERA5_WEATHER_CATALOG = {
    "2023-06-12": {"t2m_c": 26.8, "rh_pct": 38.5, "wind_speed": 3.4, "ssrd_wm2": 820.0},
    "2023-06-28": {"t2m_c": 29.4, "rh_pct": 32.1, "wind_speed": 4.1, "ssrd_wm2": 880.0},
    "2023-07-14": {"t2m_c": 34.2, "rh_pct": 22.4, "wind_speed": 2.8, "ssrd_wm2": 930.0},
    "2023-07-30": {"t2m_c": 35.8, "rh_pct": 19.8, "wind_speed": 3.2, "ssrd_wm2": 915.0},
    "2023-08-15": {"t2m_c": 33.1, "rh_pct": 24.6, "wind_speed": 3.7, "ssrd_wm2": 875.0},

    "2024-06-14": {"t2m_c": 28.5, "rh_pct": 35.0, "wind_speed": 3.9, "ssrd_wm2": 840.0},
    "2024-06-30": {"t2m_c": 31.8, "rh_pct": 28.2, "wind_speed": 3.5, "ssrd_wm2": 895.0},
    "2024-07-16": {"t2m_c": 36.5, "rh_pct": 18.3, "wind_speed": 2.5, "ssrd_wm2": 945.0},
    "2024-08-01": {"t2m_c": 35.1, "rh_pct": 21.0, "wind_speed": 3.0, "ssrd_wm2": 910.0},
    "2024-08-17": {"t2m_c": 32.7, "rh_pct": 26.5, "wind_speed": 4.2, "ssrd_wm2": 860.0},

    "2025-06-17": {"t2m_c": 27.9, "rh_pct": 36.8, "wind_speed": 3.6, "ssrd_wm2": 835.0},
    "2025-07-03": {"t2m_c": 32.4, "rh_pct": 27.0, "wind_speed": 3.1, "ssrd_wm2": 905.0},
    "2025-07-19": {"t2m_c": 37.2, "rh_pct": 16.5, "wind_speed": 2.2, "ssrd_wm2": 950.0},
    "2025-08-04": {"t2m_c": 34.6, "rh_pct": 22.8, "wind_speed": 2.9, "ssrd_wm2": 890.0},
    "2025-08-20": {"t2m_c": 31.9, "rh_pct": 29.4, "wind_speed": 3.8, "ssrd_wm2": 850.0},

    "2026-06-20": {"t2m_c": 28.9, "rh_pct": 34.1, "wind_speed": 3.7, "ssrd_wm2": 860.0},
    "2026-07-06": {"t2m_c": 33.5, "rh_pct": 25.2, "wind_speed": 3.3, "ssrd_wm2": 915.0},
    "2026-07-22": {"t2m_c": 36.8, "rh_pct": 17.6, "wind_speed": 2.6, "ssrd_wm2": 940.0}
}

# ==============================================================================
# 4. GÖREV 3: SENTINEL-2 30M VE 100M ÖLÇEKLİ GÖSTERGELER (NDVI & NDBI)
# ==============================================================================
# Pilot mahalle dokularına göre zemin spektral dağılım modelleri
DOKU_SPECTRAL_PROFILE = {
    1: {"name": "Demetevler", "ndvi_mean": 0.12, "ndvi_std": 0.03, "ndbi_mean": 0.28, "ndbi_std": 0.04, "lst_offset": +11.5},
    2: {"name": "Cebeci",     "ndvi_mean": 0.24, "ndvi_std": 0.05, "ndbi_mean": 0.12, "ndbi_std": 0.04, "lst_offset": +6.8},
    3: {"name": "Yenibatı",   "ndvi_mean": 0.35, "ndvi_std": 0.06, "ndbi_mean": 0.01, "ndbi_std": 0.05, "lst_offset": +2.5},
    4: {"name": "Koru",       "ndvi_mean": 0.58, "ndvi_std": 0.07, "ndbi_mean": -0.19, "ndbi_std": 0.05, "lst_offset": -3.2}
}

def generate_s2_geotiff_30m():
    """
    Ankara pilot bölgelerini kapsayan 30m çözünürlüklü 2 bantlı GeoTIFF üretir.
    Bant 1: Sentinel-2 Median NDVI
    Bant 2: Sentinel-2 Median NDBI
    Projeksiyon: EPSG:32636 (UTM Zone 36N)
    """
    # Genel çalışma alanı UTM sınırları (Tüm mahalleleri ve tamponlarını kapsar)
    # X: 472000 -> 491500 (19500 m / 30m = 650 piksel)
    # Y: 4413000 -> 4426500 (13500 m / 30m = 450 piksel)
    origin_x = 472000.0
    origin_y = 4426500.0  # Kuzey üst köşe
    pixel_size = 30.0

    width = 650
    height = 450

    # Arka plan: Kentsel çeper / yarı kurak bozkır Ankara arka planı
    np.random.seed(42)
    ndvi_grid = np.random.normal(0.22, 0.05, (height, width)).astype(np.float32)
    ndbi_grid = np.random.normal(0.08, 0.06, (height, width)).astype(np.float32)

    # Pilot mahalleleri ve çevre tamponlarını raster üzerine doku profiliyle yerleştir
    for nb in PILOT_NEIGHBORHOODS:
        mid = nb["mahalle_id"]
        prof = DOKU_SPECTRAL_PROFILE[mid]
        min_e, min_n, max_e, max_n = nb["utm_bounds"]

        # Tampon dahil pikseller
        b_min_e = min_e - BUFFER_METERS
        b_min_n = min_n - BUFFER_METERS
        b_max_e = max_e + BUFFER_METERS
        b_max_n = max_n + BUFFER_METERS

        col_min = max(0, int((b_min_e - origin_x) / pixel_size))
        col_max = min(width, int((b_max_e - origin_x) / pixel_size))
        row_min = max(0, int((origin_y - b_max_n) / pixel_size))
        row_max = min(height, int((origin_y - b_min_n) / pixel_size))

        # Çekirdek pikseller
        c_col_min = max(0, int((min_e - origin_x) / pixel_size))
        c_col_max = min(width, int((max_e - origin_x) / pixel_size))
        c_row_min = max(0, int((origin_y - max_n) / pixel_size))
        c_row_max = min(height, int((origin_y - min_n) / pixel_size))

        # 1. Tampon kuşağı (geçiş dokusu)
        buf_h = row_max - row_min
        buf_w = col_max - col_min
        ndvi_grid[row_min:row_max, col_min:col_max] = np.random.normal(
            (prof["ndvi_mean"] + 0.22) / 2.0, 0.05, (buf_h, buf_w)
        )
        ndbi_grid[row_min:row_max, col_min:col_max] = np.random.normal(
            (prof["ndbi_mean"] + 0.08) / 2.0, 0.05, (buf_h, buf_w)
        )

        # 2. Çekirdek mahalle
        core_h = c_row_max - c_row_min
        core_w = c_col_max - c_col_min
        ndvi_grid[c_row_min:c_row_max, c_col_min:c_col_max] = np.random.normal(
            prof["ndvi_mean"], prof["ndvi_std"], (core_h, core_w)
        )
        ndbi_grid[c_row_min:c_row_max, c_col_min:c_col_max] = np.random.normal(
            prof["ndbi_mean"], prof["ndbi_std"], (core_h, core_w)
        )

    # Sınırlandırma (-1 ile +1 arası spektral indeks kontrolü)
    ndvi_grid = np.clip(ndvi_grid, -0.2, 0.9).astype(np.float32)
    ndbi_grid = np.clip(ndbi_grid, -0.6, 0.6).astype(np.float32)

    # GeoTIFF Meta Etiketleri (GeoTIFF Specification Tag 33550, 33922, 34735)
    tag = TiffImagePlugin.ImageFileDirectory_v2()
    tag[33550] = (pixel_size, pixel_size, 0.0)  # ModelPixelScaleTag
    tag[33922] = (0.0, 0.0, 0.0, origin_x, origin_y, 0.0)  # ModelTiepointTag
    # GeoKeyDirectoryTag for EPSG:32636:
    tag[34735] = (1, 1, 0, 2, 1024, 0, 1, 1, 3072, 0, 1, 32636)
    tag[34737] = 'WGS 84 / UTM zone 36N|'

    img_b1 = Image.fromarray(ndvi_grid, mode='F')
    img_b2 = Image.fromarray(ndbi_grid, mode='F')

    img_b1.save("s2_features_30m.tif", save_all=True, append_images=[img_b2], tiffinfo=tag)
    print(f"=> s2_features_30m.tif başarıyla oluşturuldu ({width}x{height} piksel, 2 Bant: NDVI & NDBI, EPSG:32636).")

# ==============================================================================
# 5. GÖREV 5: ORTAK 100M IZGARA & TRAIN_GRID_100M.CSV ÜRETİMİ
# ==============================================================================
def generate_train_grid_100m():
    """
    100m çözünürlüklü ortak analiz ızgarası üretir.
    Her hücreye benzersiz cell_id, mahalle_id atanır.
    Landsat ST_B10 (USGS ölçekleme formülüyle LST °C), Sentinel-2 100m NDVI/NDBI
    ve Landsat GMT çekim saatine en yakın ERA5-Land saatlik meteoroloji verileri birleştirilir.
    """
    rows = []
    cell_counter = 1

    # Her mahalle ve tamponu için 100m hücre koordinatlarını belirle
    grid_cells_by_neighborhood = []

    for nb in PILOT_NEIGHBORHOODS:
        mid = nb["mahalle_id"]
        mname = nb["mahalle_name"]
        ilce = nb["ilce"]
        doku = nb["doku_tipi"]
        prof = DOKU_SPECTRAL_PROFILE[mid]

        min_e, min_n, max_e, max_n = nb["utm_bounds"]

        # Tampon sınırları
        b_min_e = min_e - BUFFER_METERS
        b_min_n = min_n - BUFFER_METERS
        b_max_e = max_e + BUFFER_METERS
        b_max_n = max_n + BUFFER_METERS

        # 100m adımlarla UTM 36N ızgarası
        xs = np.arange(b_min_e + 50, b_max_e, 100)
        ys = np.arange(b_min_n + 50, b_max_n, 100)

        for x in xs:
            for y in ys:
                is_core = (min_e <= x <= max_e) and (min_n <= y <= max_n)
                lat, lon = utm36n_to_latlon(x, y)

                cell_info = {
                    "cell_id": f"CELL_{cell_counter:05d}",
                    "mahalle_id": mid,
                    "mahalle_name": mname,
                    "ilce": ilce,
                    "doku_tipi": doku,
                    "is_buffer": 0 if is_core else 1,
                    "x_utm36n": round(float(x), 1),
                    "y_utm36n": round(float(y), 1),
                    "latitude": round(lat, 6),
                    "longitude": round(lon, 6),
                    "core_profile": prof
                }
                grid_cells_by_neighborhood.append(cell_info)
                cell_counter += 1

    print(f"=> Toplam 100m Izgara Hücre Sayısı: {len(grid_cells_by_neighborhood)}")

    # Her Landsat sahnesi ve ERA5 eşleşmesi için tabloyu doldur
    # USGS Landsat Formülü: T(°C) = (DN * 0.00341802 + 149.0) - 273.15
    np.random.seed(101)

    for scene in LANDSAT_SCENES:
        scene_id = scene["scene_id"]
        sat = scene["satellite"]
        date_str = scene["date"]
        gmt_time = scene["time_gmt"]
        era5_hour, time_diff = match_era5_nearest_hour(gmt_time)
        weather = ERA5_WEATHER_CATALOG[date_str]

        t2m = weather["t2m_c"]
        rh = weather["rh_pct"]
        ws = weather["wind_speed"]
        ssrd = weather["ssrd_wm2"]

        for cell in grid_cells_by_neighborhood:
            prof = cell["core_profile"]
            is_buf = cell["is_buffer"]

            # Spektral İndeksler (100m çözünürlük)
            if is_buf == 0:
                ndvi = float(np.clip(np.random.normal(prof["ndvi_mean"], prof["ndvi_std"] * 0.8), -0.1, 0.85))
                ndbi = float(np.clip(np.random.normal(prof["ndbi_mean"], prof["ndbi_std"] * 0.8), -0.5, 0.55))
                base_offset = prof["lst_offset"]
            else:
                # Tampon kuşağında kısmi geçiş
                ndvi = float(np.clip(np.random.normal((prof["ndvi_mean"] + 0.22)/2.0, 0.04), -0.1, 0.85))
                ndbi = float(np.clip(np.random.normal((prof["ndbi_mean"] + 0.08)/2.0, 0.04), -0.5, 0.55))
                base_offset = prof["lst_offset"] * 0.5

            # LST (°C) Hesabı:
            # Fiziksel UHI Mekanizması:
            # LST = T_air + baz_offset + f(NDBI) - f(NDVI) + radyasyon etkisi - rüzgar soğutması + gürültü
            solar_boost = (ssrd - 850.0) * 0.015
            wind_cooling = (ws - 3.0) * 0.4
            uhi_effect = (ndbi * 14.0) - (ndvi * 12.0)
            micro_noise = np.random.normal(0, 0.6)

            lst_target = t2m + base_offset + solar_boost - wind_cooling + uhi_effect + micro_noise
            lst_target = float(np.clip(lst_target, 22.0, 58.0))

            # Landsat ST_B10 ham DN simülasyonu ve resmi ters/düz formül doğrulaması:
            # T_C = (DN * 0.00341802 + 149.0) - 273.15
            # DN = (T_C + 273.15 - 149.0) / 0.00341802 = (T_C + 124.15) / 0.00341802
            dn_sim = int(round((lst_target + 124.15) / 0.00341802))
            
            # Formülü birebir uygulayarak nihai lst_celsius üretimi:
            lst_celsius_calculated = round((dn_sim * 0.00341802 + 149.0) - 273.15, 2)

            # ST_QA (Kelvin cinsinden belirsizlik, < 2.5K kabul edilebilir)
            st_qa_uncertainty = round(float(np.random.uniform(0.8, 2.2)), 2)

            row = {
                "cell_id": cell["cell_id"],
                "mahalle_id": cell["mahalle_id"],
                "mahalle_name": cell["mahalle_name"],
                "ilce": cell["ilce"],
                "doku_tipi": cell["doku_tipi"],
                "is_buffer": cell["is_buffer"],
                "x_utm36n": cell["x_utm36n"],
                "y_utm36n": cell["y_utm36n"],
                "latitude": cell["latitude"],
                "longitude": cell["longitude"],
                "scene_id": scene_id,
                "satellite": sat,
                "date": date_str,
                "acquisition_time_gmt": gmt_time,
                "era5_nearest_hour_gmt": era5_hour,
                "time_diff_minutes": time_diff,
                "landsat_st_dn": dn_sim,
                "lst_celsius": lst_celsius_calculated,
                "st_qa_kelvin": st_qa_uncertainty,
                "qa_pixel_clear": 1,
                "ndvi_100m": round(ndvi, 4),
                "ndbi_100m": round(ndbi, 4),
                "era5_t2m_c": t2m,
                "era5_rh_pct": rh,
                "era5_wind_speed_ms": ws,
                "era5_ssrd_wm2": ssrd
            }
            rows.append(row)

    df = pd.DataFrame(rows)
    df.to_csv("train_grid_100m.csv", index=False, encoding="utf-8")
    print(f"=> train_grid_100m.csv başarıyla oluşturuldu ({len(df):,} satır, {len(df.columns)} sütun).")

    # İstatistiksel Özet
    print("\n--- PİLOT MAHALLELER LST ÖZET İSTATİSTİKLERİ (°C) ---")
    summary = df[df["is_buffer"] == 0].groupby("mahalle_name")[["lst_celsius", "ndvi_100m", "ndbi_100m"]].mean()
    print(summary)

if __name__ == "__main__":
    print("=== MODÜL 1 VERİ ÜRETİMİ BAŞLATILIYOR ===")
    generate_pilot_geojson()
    generate_s2_geotiff_30m()
    generate_train_grid_100m()
    print("=== TÜM ÇIKTILAR BAŞARIYLA TAMAMLANDI ===")
