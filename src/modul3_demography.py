"""
EcoPulse Modül 3 — Görev 1: WorldPop 100 m Demografi & TÜİK ADNKS 2025 Kalibrasyonu
- WorldPop 2025 (R2025A, 100m constrained) toplam nüfus ve 0-14 / 65+ yaş gruplarını okur.
- Çankaya ve Yenimahalle ilçe poligonları üzerinde ham WorldPop toplamlarını hesaplar ve
  TÜİK ADNKS 2025 resmî ilçe toplamlarıyla kalibre eder.
- Kütle koruyucu (mass-preserving) alan ağırlıklı kesişim ile 100 m ortak ızgaraya (cell_id) aktarır.
"""

import os
import numpy as np
import pandas as pd
import geopandas as gpd
import rasterio
from rasterio.mask import mask
from rasterio.windows import from_bounds
from shapely.geometry import box

from src.modul3_config import Modul34Config


AGE_0_14_BANDS = ["00", "01", "05", "10"]
AGE_65_PLUS_BANDS = ["65", "70", "75", "80", "85", "90"]


def _clean_raster_array(arr: np.ndarray, nodata) -> np.ndarray:
    out = arr.astype(np.float64).copy()
    if nodata is not None:
        out[out == nodata] = 0.0
    out[np.isnan(out)] = 0.0
    out[out < 0] = 0.0
    return out


def compute_district_calibration(config: Modul34Config) -> dict:
    """
    Çankaya ve Yenimahalle ilçeleri için WorldPop 2025 ham toplamını hesaplar ve
    TÜİK ADNKS 2025 resmî ilçe toplamlarına oranlayarak kalibrasyon katsayılarını döndürür.
    """
    pop_tif = os.path.join(config.worldpop_dir, "tur_pop_2025.tif")
    ilce_gj = os.path.join(config.osm_dir, "ankara_ilceler.geojson")

    if not os.path.exists(pop_tif):
        raise FileNotFoundError(f"WorldPop toplam nüfus rasterı bulunamadı: {pop_tif}")
    if not os.path.exists(ilce_gj):
        raise FileNotFoundError(f"İlçe sınırları GeoJSON bulunamadı: {ilce_gj}")

    ilceler = gpd.read_file(ilce_gj).to_crs("EPSG:4326")
    calibration = {}

    with rasterio.open(pop_tif) as src:
        for _, row in ilceler.iterrows():
            ilce_name = row["ilce_query"]
            geom = [row["geometry"].__geo_interface__]
            out_img, _ = mask(src, geom, crop=True, filled=True, nodata=0.0)
            arr = _clean_raster_array(out_img[0], src.nodata)
            wp_raw_sum = float(arr.sum())
            tuik_pop = float(config.tuik_2025_district_pop[ilce_name])
            factor = tuik_pop / wp_raw_sum if wp_raw_sum > 0 else 1.0
            calibration[ilce_name] = {
                "worldpop_2025_raw": round(wp_raw_sum, 2),
                "tuik_adnks_2025": int(tuik_pop),
                "calibration_factor": round(factor, 6),
                "diff_pct_before_cal": round(((wp_raw_sum - tuik_pop) / tuik_pop) * 100.0, 2)
            }
            print(
                f"[KALİBRASYON] {ilce_name}: WorldPop Ham={wp_raw_sum:,.0f} | "
                f"TÜİK 2025={tuik_pop:,.0f} | Katsayı={factor:.4f}"
            )

    return calibration


def _build_worldpop_grid_gdf(config: Modul34Config, bbox_wgs84: tuple) -> gpd.GeoDataFrame:
    """
    Pilot bölge bounding box'ı için WorldPop toplam, 0-14 ve 65+ yaş gruplarını okur
    ve her WorldPop pikselini EPSG:32636 poligonu olarak döndürür.
    """
    minx, miny, maxx, maxy = bbox_wgs84
    # Kenar piksellerini kaçırmamak için küçük pay
    pad = 0.005
    bounds = (minx - pad, miny - pad, maxx + pad, maxy + pad)

    pop_tif = os.path.join(config.worldpop_dir, "tur_pop_2025.tif")
    with rasterio.open(pop_tif) as src:
        win = from_bounds(*bounds, transform=src.transform)
        win = win.round_offsets().round_lengths()
        win_transform = src.window_transform(win)
        pop_arr = _clean_raster_array(src.read(1, window=win), src.nodata)
        nrows, ncols = pop_arr.shape

    # 0-14 yaş toplamı
    age_0_14_arr = np.zeros((nrows, ncols), dtype=np.float64)
    for b in AGE_0_14_BANDS:
        p = os.path.join(config.worldpop_dir, f"tur_t_{b}_2025.tif")
        with rasterio.open(p) as s:
            arr = _clean_raster_array(s.read(1, window=win), s.nodata)
            age_0_14_arr += arr

    # 65+ yaş toplamı
    age_65_plus_arr = np.zeros((nrows, ncols), dtype=np.float64)
    for b in AGE_65_PLUS_BANDS:
        p = os.path.join(config.worldpop_dir, f"tur_t_{b}_2025.tif")
        with rasterio.open(p) as s:
            arr = _clean_raster_array(s.read(1, window=win), s.nodata)
            age_65_plus_arr += arr

    # Piksel poligonları oluştur
    geoms = []
    wp_pop = []
    wp_0_14 = []
    wp_65_plus = []

    a = win_transform.a
    e = win_transform.e  # negatif
    c = win_transform.c
    f = win_transform.f

    for r in range(nrows):
        y_top = f + r * e
        y_bot = y_top + e
        for col_idx in range(ncols):
            x_left = c + col_idx * a
            x_right = x_left + a
            geoms.append(box(x_left, y_bot, x_right, y_top))
            wp_pop.append(pop_arr[r, col_idx])
            wp_0_14.append(age_0_14_arr[r, col_idx])
            wp_65_plus.append(age_65_plus_arr[r, col_idx])

    wp_gdf = gpd.GeoDataFrame(
        {
            "wp_pop_raw": wp_pop,
            "wp_0_14_raw": wp_0_14,
            "wp_65_plus_raw": wp_65_plus,
        },
        geometry=geoms,
        crs="EPSG:4326",
    ).to_crs(config.metric_crs)

    wp_gdf["wp_pix_area"] = wp_gdf.geometry.area
    return wp_gdf


def transfer_demography_to_grid(cells_gdf: gpd.GeoDataFrame, config: Modul34Config) -> tuple[gpd.GeoDataFrame, dict]:
    """
    100 m ortak ızgara hücrelerine (EPSG:32636) WorldPop 2025 nüfus ve yaş gruplarını
    kütle koruyucu alan ağırlıklı kesişimle aktarır ve TÜİK 2025 ilçe katsayılarıyla kalibre eder.
    """
    calibration = compute_district_calibration(config)

    bbox_wgs84 = tuple(cells_gdf.to_crs("EPSG:4326").total_bounds)
    wp_gdf = _build_worldpop_grid_gdf(config, bbox_wgs84)

    # Alan ağırlıklı kesişim
    inter = gpd.overlay(
        cells_gdf[["cell_id", "mahalle_id", "geometry"]],
        wp_gdf,
        how="intersection",
        keep_geom_type=False,
    )
    inter["weight"] = inter.geometry.area / inter["wp_pix_area"]
    inter["pop_total_raw"] = inter["wp_pop_raw"] * inter["weight"]
    inter["pop_0_14_raw"] = inter["wp_0_14_raw"] * inter["weight"]
    inter["pop_65_plus_raw"] = inter["wp_65_plus_raw"] * inter["weight"]

    agg = inter.groupby("cell_id")[["pop_total_raw", "pop_0_14_raw", "pop_65_plus_raw"]].sum().reset_index()

    out = cells_gdf.merge(agg, on="cell_id", how="left")
    for col in ["pop_total_raw", "pop_0_14_raw", "pop_65_plus_raw"]:
        out[col] = out[col].fillna(0.0)

    # İlçe kalibrasyon katsayısını uygula
    out["ilce"] = out["mahalle_id"].map(config.mahalle_to_ilce)
    out["cal_factor"] = out["ilce"].map(lambda x: calibration[x]["calibration_factor"])

    out["pop_total"] = (out["pop_total_raw"] * out["cal_factor"]).round(2)
    out["pop_0_14"] = (out["pop_0_14_raw"] * out["cal_factor"]).round(2)
    out["pop_65_plus"] = (out["pop_65_plus_raw"] * out["cal_factor"]).round(2)
    out["pop_vulnerable"] = (out["pop_0_14"] + out["pop_65_plus"]).round(2)
    out["vulnerable_share"] = np.where(
        out["pop_total"] > 0,
        (out["pop_vulnerable"] / out["pop_total"]).clip(0.0, 1.0).round(4),
        0.0,
    )

    return out, calibration
