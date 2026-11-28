"""
EcoPulse Modül 2 Konfigürasyonu
Sütun eşleştirmeleri, özellikler ve doğrulama ayarları.
"""
from dataclasses import dataclass, field
from typing import List

@dataclass
class Modul2Config:
    data_path: str = "train_grid_100m.csv"
    output_dir: str = "outputs"
    
    # ID ve Meta Sütunlar
    cell_id_col: str = "cell_id"
    mahalle_id_col: str = "mahalle_id"
    mahalle_name_col: str = "mahalle_name"
    date_col: str = "date"
    x_col: str = "x_utm36n"
    y_col: str = "y_utm36n"
    buffer_col: str = "is_buffer"  # 1 = buffer, 0 = core
    
    # Hedef Değişken (Y)
    target_col: str = "lst_celsius"
    
    # Girdi Özellikleri (X) - Kesin kural: SADECE Sentinel-2 ve ERA5
    # Landsat spektral bantları ve landsat_st_dn KESİNLİKLE DAHİL EDİLMEZ!
    feature_cols: List[str] = field(default_factory=lambda: [
        "ndvi_100m",
        "ndbi_100m",
        "era5_t2m_c",
        "era5_rh_pct",
        "era5_wind_speed_ms",
        "era5_ssrd_wm2"
    ])
    
    # Doğrulama 1: Gizli Gün Testi (Temporal Holdout / Leave-Dates-Out)
    # Farklı yaz dönemlerinden temsili tarihler seçilir
    holdout_dates: List[str] = field(default_factory=lambda: [
        "2024-07-16",  # 2024 sıcak yaz günü
        "2025-08-04",  # 2025 sıcak yaz günü
        "2026-07-22"   # 2026 sıcak yaz günü
    ])
    
    # Random State
    random_state: int = 42
