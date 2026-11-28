"""
EcoPulse Modül 3 & 4: Mekânsal Analiz, Demografi & Senaryo Mühendisi
Tüm adımları deterministik olarak çalıştırır ve teslim dosyalarını üretir:
- ankara_final_100m.geojson (EPSG:4326)
- mahalle_senaryo_ozet.json
- sensitivity_report.csv
"""

import os
import sys
import json
import pandas as pd
import geopandas as gpd
from shapely.geometry import box

sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from src.modul3_config import Modul34Config
from src.modul3_demography import transfer_demography_to_grid
from src.modul3_priority_osm import (
    compute_priority_and_sensitivity,
    tag_critical_facilities,
    apply_shap_intervention_matrix,
    compute_osm_suitability_and_scenarios,
)


def build_100m_grid_geodataframe(config: Modul34Config) -> gpd.GeoDataFrame:
    """ml_shap_100m.csv satırlarından EPSG:32636 100m x 100m kare hücre poligonları oluşturur."""
    df = pd.read_csv(config.ml_shap_csv)
    half = config.cell_size_m / 2.0
    geoms = [
        box(x - half, y - half, x + half, y + half)
        for x, y in zip(df["x_utm36n"], df["y_utm36n"])
    ]
    gdf = gpd.GeoDataFrame(df, geometry=geoms, crs=config.metric_crs)
    return gdf


def main():
    print("=" * 80)
    print(" EcoPulse - Modül 3 & 4: Mekânsal Analiz, Demografi & Senaryo Mühendisi")
    print("=" * 80)

    config = Modul34Config()

    # 1. 100m Ortak Izgara Yükleme
    cells_gdf = build_100m_grid_geodataframe(config)
    print(f"[1/5] 100m ortak ızgara yüklendi: {len(cells_gdf)} hücre ({config.metric_crs})")

    # 2. Görev 1: WorldPop 2025 + TÜİK ADNKS 2025 Kalibrasyonu
    print("[2/5] WorldPop 2025 nüfus & yaş grupları (0-14, 65+) aktarılıyor ve TÜİK 2025 ile kalibre ediliyor...")
    demo_gdf, calibration_info = transfer_demography_to_grid(cells_gdf, config)

    # 3. Görev 2: Öncelik İndeksi & Duyarlılık Analizi
    print("[3/5] Öncelik İndeksi (0.40 H + 0.35 E + 0.25 V) ve ±0.10 duyarlılık testi hesaplanıyor...")
    prio_gdf, sens_df = compute_priority_and_sensitivity(demo_gdf, config)
    sens_df.to_csv(config.out_sensitivity_csv, index=False, encoding="utf-8-sig")
    print(f"[KAYDEDİLDİ] {config.out_sensitivity_csv}")

    # 4. Görev 3: Kritik Tesis Yakınlığı Etiketi (300 m)
    print("[4/5] OSM okul ve sağlık tesisleri ile 300m Kritik Tesis Yakınlığı Etiketi ekleniyor...")
    fac_gdf, fac_stats = tag_critical_facilities(prio_gdf, config)

    # 5. Görev 4 & 5: SHAP Müdahale Matrisi + OSM Ön Uygunluk & Parametrik Maliyet/Su
    print("[5/5] SHAP Müdahale Matrisi, OSM ön uygunluk alanları ve parametrik maliyet/su hesaplanıyor...")
    shap_gdf = apply_shap_intervention_matrix(fac_gdf)
    final_gdf, scenario_summary = compute_osm_suitability_and_scenarios(shap_gdf, config)

    # EPSG:4326 GeoJSON çıktısı
    final_wgs84 = final_gdf.to_crs(config.output_crs)
    final_wgs84.to_file(config.out_geojson, driver="GeoJSON")
    print(f"[KAYDEDİLDİ] {config.out_geojson} ({len(final_wgs84)} hücre, CRS={config.output_crs})")

    # mahalle_senaryo_ozet.json çıktısı
    summary_payload = {
        "metadata": {
            "project": "EcoPulse - Ankara Urban Heat Island (UHI)",
            "module": "Modul 3 & 4 - Spatial Analysis, Demography & Scenario Engineering",
            "output_crs": config.output_crs,
            "analysis_crs": config.metric_crs,
            "total_cells": int(len(final_wgs84)),
            "core_cells": int((final_wgs84["is_buffer"] == 0).sum()),
            "data_sources": config.data_sources,
            "tuik_adnks_2025_reference": {
                "province": config.tuik_2025_province_pop,
                "districts": config.tuik_2025_district_pop,
                "mahalle_reference": config.tuik_2025_mahalle_pop,
            },
        },
        "district_calibration": calibration_info,
        "critical_facilities_summary": fac_stats,
        "cost_and_water_parameters": {
            "afforestation_cost_tl_per_m2": config.afforestation_cost_tl_per_m2,
            "afforestation_water_m3_per_m2_yr": config.afforestation_water_m3_per_m2_yr,
            "afforestation_om_tl_per_m2_yr": config.afforestation_om_tl_per_m2_yr,
            "cool_surface_cost_tl_per_m2": config.cool_surface_cost_tl_per_m2,
            "cool_surface_water_m3_per_m2_yr": config.cool_surface_water_m3_per_m2_yr,
            "cool_surface_om_tl_per_m2_yr": config.cool_surface_om_tl_per_m2_yr,
        },
        "sensitivity_summary": sens_df.to_dict(orient="records"),
        "mahalle_summaries": scenario_summary["mahalle_summaries"],
    }

    with open(config.out_summary_json, "w", encoding="utf-8") as f:
        json.dump(summary_payload, f, indent=4, ensure_ascii=False)
    print(f"[KAYDEDİLDİ] {config.out_summary_json}")

    print("\n" + "#" * 80)
    print(" MODÜL 3 & 4 TESLİM ÖZETİ")
    print("#" * 80)
    for m in scenario_summary["mahalle_summaries"]:
        print(
            f"  #{m['priority_rank']} {m['mahalle_name']} ({m['ilce']}) | "
            f"Öncelik={m['mean_priority_score']:.4f} | Nüfus={m['calibrated_pop_total']:,.0f} "
            f"(Hassas={m['calibrated_pop_vulnerable']:,.0f}) | "
            f"SHAP Maliyet={m['scenarios']['shap_recommended']['capex_tl']:,.0f} TL, "
            f"Su={m['scenarios']['shap_recommended']['annual_water_m3']:,.0f} m3/yıl"
        )
    print("=" * 80)


if __name__ == "__main__":
    main()
