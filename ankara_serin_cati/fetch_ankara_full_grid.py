"""
EcoPulse — Tüm Ankara İli (%100 Kapsam) 1 km × 1 km Serin Çatı Izgarası & Tam İlçe Özeti

Bu betik, tüm Ankara il sınırının (~25.600 km²) tamamını kapsayacak şekilde:
  1. Nominatim üzerinden Ankara'nın 25 ilçe sınır poligonunu çeker (otomatik ara kayıtlı).
  2. Element84 Earth Search STAC üzerinden Ankara'yı kaplayan tüm 2024 yaz Sentinel-2 L2A
     karolarını (80 m çözünürlük, B02/B04/B08/B11/B12) okuyarak Liang (2001) albedosu,
     NDVI, NDBI, yapılaşmış alan oranı ve koyu çatı/yapı payını hesaplar.
  3. JRC PVGIS güneş ışınımı verisiyle birleştirerek tüm Ankara için 1 km × 1 km (EPSG:32636)
     serin çatı potansiyeli ızgarası ve tam ilçe sınırı özet tablosu üretir.
"""

from __future__ import annotations

import json
import math
import os
import time
from typing import Any

import numpy as np
import pandas as pd
import rasterio
from rasterio.warp import transform as warp_transform
import requests

ANKARA_DISTRICTS = [
    "Akyurt", "Altındağ", "Ayaş", "Bala", "Beypazarı",
    "Çamlıdere", "Çankaya", "Çubuk", "Elmadağ", "Etimesgut",
    "Evren", "Gölbaşı", "Güdül", "Haymana", "Kahramankazan",
    "Kalecik", "Keçiören", "Kızılcahamam", "Mamak", "Nallıhan",
    "Polatlı", "Pursaklar", "Sincan", "Şereflikoçhisar", "Yenimahalle",
]

USER_AGENT = "EcoPulse-Ankara-FullCoolRoof/1.0"
TARGET_COOL_ROOF_ALBEDO = 0.70
SURFACE_COOLING_MIN_C = 5.0
SURFACE_COOLING_MAX_C = 14.0
AIR_TEMP_RESPONSE_RATIO = 0.22
COOL_ROOF_COST_TL_PER_M2 = 550.0


def load_json(path: str, default: Any) -> Any:
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return default


def save_json(path: str, data: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)


def fetch_district_polygons(cache_path: str) -> list[dict[str, Any]]:
    """Ankara'nın 25 ilçesinin basitleştirilmiş sınır poligonlarını Nominatim'den çeker."""
    cached = load_json(cache_path, {})
    out = []
    for idx, name in enumerate(ANKARA_DISTRICTS, start=1):
        if name in cached:
            out.append(cached[name])
            continue
        print(f"  [İlçe Sınırları] ({idx}/{len(ANKARA_DISTRICTS)}) {name}...")
        for attempt in range(3):
            try:
                r = requests.get(
                    "https://nominatim.openstreetmap.org/search",
                    params={
                        "q": f"{name}, Ankara, Turkey",
                        "format": "json",
                        "limit": 5,
                        "polygon_geojson": 1,
                        "polygon_threshold": 0.004,
                    },
                    headers={"User-Agent": USER_AGENT},
                    timeout=25,
                )
                if r.status_code == 200 and r.json():
                    candidates = r.json()
                    item = next(
                        (
                            c for c in candidates
                            if c.get("geojson", {}).get("type") in ("Polygon", "MultiPolygon")
                            and c.get("class") == "boundary"
                        ),
                        next(
                            (c for c in candidates if c.get("geojson", {}).get("type") in ("Polygon", "MultiPolygon")),
                            candidates[0],
                        ),
                    )
                    gj = item.get("geojson", {})
                    gtype = gj.get("type")
                    coords = gj.get("coordinates", [])
                    polys = []
                    if gtype == "Polygon" and coords:
                        polys = [coords[0]]
                    elif gtype == "MultiPolygon" and coords:
                        polys = [p[0] for p in coords if p]
                    bb = [float(x) for x in item["boundingbox"]]  # [s, n, w, e]
                    rec = {
                        "name": name,
                        "lat": float(item["lat"]),
                        "lon": float(item["lon"]),
                        "bbox_wsen": [bb[2], bb[0], bb[3], bb[1]],
                        "rings": polys,
                    }
                    cached[name] = rec
                    save_json(cache_path, cached)
                    out.append(rec)
                    break
            except Exception as exc:
                print(f"    Deneme {attempt+1} hata: {exc}")
                time.sleep(2.0)
        time.sleep(1.1)
    return out


def points_in_ring(lons: np.ndarray, lats: np.ndarray, ring: list[list[float]]) -> np.ndarray:
    """Vektörel ray-casting nokta-poligon içi testi."""
    n = len(ring)
    if n < 3:
        return np.zeros(len(lons), dtype=bool)
    inside = np.zeros(len(lons), dtype=bool)
    p1x, p1y = ring[0]
    for i in range(1, n + 1):
        p2x, p2y = ring[i % n]
        cond_y = (lats > min(p1y, p2y)) & (lats <= max(p1y, p2y))
        if p2y != p1y:
            xinters = (lats - p1y) * (p2x - p1x) / (p2y - p1y) + p1x
        else:
            xinters = np.full_like(lats, p1x)
        cond_x = (lons <= max(p1x, p2x)) & ((p1x == p2x) | (lons <= xinters))
        inside ^= (cond_y & cond_x)
        p1x, p1y = p2x, p2y
    return inside


def assign_districts_vectorized(lons: np.ndarray, lats: np.ndarray, districts: list[dict[str, Any]]) -> np.ndarray:
    """Her koordinat noktasına gerçek Ankara ilçe adını atar; il dışındakiler '' kalır."""
    assigned = np.full(len(lons), "", dtype=object)
    for d in districts:
        w, s, e, n = d["bbox_wsen"]
        cand = (lons >= w) & (lons <= e) & (lats >= s) & (lats <= n) & (assigned == "")
        if not np.any(cand):
            continue
        idx_cand = np.where(cand)[0]
        clons = lons[idx_cand]
        clats = lats[idx_cand]
        hit = np.zeros(len(idx_cand), dtype=bool)
        if d["rings"]:
            for ring in d["rings"]:
                hit |= points_in_ring(clons, clats, ring)
        else:
            hit[:] = True
        assigned[idx_cand[hit]] = d["name"]
    return assigned


def read_full_tile_band(href: str, ov: int) -> tuple[np.ndarray, Any, Any]:
    """Sentinel-2 COG bandının tamamını verilen overview seviyesinde okur."""
    gdal_env = dict(
        AWS_NO_SIGN_REQUEST="YES",
        GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
        GDAL_HTTP_TIMEOUT="60",
        GDAL_HTTP_MAX_RETRY="4",
        GDAL_HTTP_RETRY_DELAY="2",
        VSI_CACHE="FALSE",
    )
    last_err = None
    for attempt in range(3):
        try:
            with rasterio.Env(**gdal_env):
                with rasterio.open(href, overview_level=ov) as src:
                    arr = src.read(1).astype(np.float32)
                    return arr, src.transform, src.crs
        except Exception as exc:
            last_err = exc
            time.sleep(2.0 * (attempt + 1))
    raise RuntimeError(f"Karo okunamadı ({href}): {last_err}")


def main() -> None:
    out_dir = "ankara_serin_cati"
    cache_dir = os.path.join(out_dir, ".cache")
    os.makedirs(cache_dir, exist_ok=True)

    print("=== 1/3: 25 ANKARA İLÇE SINIR POLİGONLARI ===")
    districts = fetch_district_polygons(os.path.join(cache_dir, "full_district_polygons.json"))
    pvgis_cache = load_json(os.path.join(cache_dir, "3_pvgis_solar.json"), {})

    # Ankara ili birleşik dış kutusu
    min_w = min(d["bbox_wsen"][0] for d in districts)
    min_s = min(d["bbox_wsen"][1] for d in districts)
    max_e = max(d["bbox_wsen"][2] for d in districts)
    max_n = max(d["bbox_wsen"][3] for d in districts)
    print(f"  Ankara birleşik bbox: [{min_w:.3f}, {min_s:.3f}, {max_e:.3f}, {max_n:.3f}]")

    print("\n=== 2/3: TÜM ANKARA SENTINEL-2 KAROLARI (80 m) ===")
    sr = requests.post(
        "https://earth-search.aws.element84.com/v1/search",
        json={
            "collections": ["sentinel-2-l2a"],
            "bbox": [min_w, min_s, max_e, max_n],
            "datetime": "2024-06-01T00:00:00Z/2024-08-31T23:59:59Z",
            "query": {"eo:cloud_cover": {"lt": 10}},
            "limit": 100,
        },
        timeout=30,
    ).json()

    best_by_tile: dict[str, dict[str, Any]] = {}
    for it in sr.get("features", []):
        parts = it["id"].split("_")
        tile = parts[1] if len(parts) > 1 else it["id"]
        cc = it["properties"].get("eo:cloud_cover", 100.0)
        if tile not in best_by_tile or cc < best_by_tile[tile]["properties"].get("eo:cloud_cover", 100.0):
            best_by_tile[tile] = it

    # Sadece Ankara poligonlarıyla kesişen karoları filtrele
    ankara_tiles = []
    for tile, it in sorted(best_by_tile.items()):
        tw, ts, te, tn = it["bbox"]
        intersects_any = any(
            not (te < d["bbox_wsen"][0] or tw > d["bbox_wsen"][2] or tn < d["bbox_wsen"][1] or ts > d["bbox_wsen"][3])
            for d in districts
        )
        if intersects_any:
            ankara_tiles.append((tile, it))

    print(f"  Ankara ile kesişen en az bulutlu karo sayısı: {len(ankara_tiles)}")

    cell_accum: dict[tuple[int, int], list[float]] = {}
    # Birikim sütunları: [n_valid, sum_albedo, sum_ndvi, sum_ndbi, n_built, sum_built_albedo, n_dark_built]

    for t_idx, (tile, it) in enumerate(ankara_tiles, start=1):
        print(f"  [{t_idx}/{len(ankara_tiles)}] Karo {tile} ({it['id']}, bulut %{it['properties'].get('eo:cloud_cover', 0):.3f}) okunuyor...")
        b2, tfm, crs = read_full_tile_band(it["assets"]["blue"]["href"], ov=2)
        b4, _, _ = read_full_tile_band(it["assets"]["red"]["href"], ov=2)
        b8, _, _ = read_full_tile_band(it["assets"]["nir"]["href"], ov=2)
        b11, _, _ = read_full_tile_band(it["assets"]["swir16"]["href"], ov=1)
        b12, _, _ = read_full_tile_band(it["assets"]["swir22"]["href"], ov=1)

        h, w = b2.shape
        for nm, arr in [("b11", b11), ("b12", b12)]:
            if arr.shape != (h, w):
                if nm == "b11":
                    b11 = np.resize(arr, (h, w))
                else:
                    b12 = np.resize(arr, (h, w))

        b2 /= 10000.0
        b4 /= 10000.0
        b8 /= 10000.0
        b11 /= 10000.0
        b12 /= 10000.0

        valid = (b2 > 0) & (b4 > 0) & (b8 > 0)
        rows_idx, cols_idx = np.where(valid)
        if len(rows_idx) == 0:
            continue

        xs_utm, ys_utm = rasterio.transform.xy(tfm, rows_idx, cols_idx)
        xs_utm = np.asarray(xs_utm, dtype=np.float64)
        ys_utm = np.asarray(ys_utm, dtype=np.float64)

        # Eğer karo UTM35 ise UTM36'ya dönüştür; ayrıca WGS84 lat/lon al
        lons, lats = warp_transform(crs, "EPSG:4326", xs_utm, ys_utm)
        lons = np.asarray(lons, dtype=np.float64)
        lats = np.asarray(lats, dtype=np.float64)

        in_ank_box = (lons >= min_w) & (lons <= max_e) & (lats >= min_s) & (lats <= max_n)
        if not np.any(in_ank_box):
            continue

        rows_idx = rows_idx[in_ank_box]
        cols_idx = cols_idx[in_ank_box]
        lons = lons[in_ank_box]
        lats = lats[in_ank_box]

        if str(crs) != "EPSG:32636":
            ux, uy = warp_transform("EPSG:4326", "EPSG:32636", lons, lats)
            ux = np.asarray(ux, dtype=np.float64)
            uy = np.asarray(uy, dtype=np.float64)
        else:
            ux = xs_utm[in_ank_box]
            uy = ys_utm[in_ank_box]

        b2v = b2[rows_idx, cols_idx]
        b4v = b4[rows_idx, cols_idx]
        b8v = b8[rows_idx, cols_idx]
        b11v = b11[rows_idx, cols_idx]
        b12v = b12[rows_idx, cols_idx]

        albedo = np.clip(0.356 * b2v + 0.130 * b4v + 0.373 * b8v + 0.085 * b11v + 0.072 * b12v - 0.0018, 0.02, 0.90)
        ndvi = (b8v - b4v) / np.maximum(b8v + b4v, 1e-6)
        ndbi = (b11v - b8v) / np.maximum(b11v + b8v, 1e-6)
        is_built = (ndvi < 0.25) & (ndbi > -0.02)
        is_dark_built = is_built & (albedo < 0.22)

        # 1 km x 1 km UTM36N grid binleme
        gx = (np.floor(ux / 1000.0) * 1000).astype(np.int64)
        gy = (np.floor(uy / 1000.0) * 1000).astype(np.int64)

        df_pix = pd.DataFrame({
            "gx": gx,
            "gy": gy,
            "albedo": albedo,
            "ndvi": ndvi,
            "ndbi": ndbi,
            "built": is_built.astype(np.int32),
            "built_albedo": np.where(is_built, albedo, 0.0),
            "dark_built": is_dark_built.astype(np.int32),
        })
        grp = df_pix.groupby(["gx", "gy"], sort=False).agg(
            n=("albedo", "count"),
            sum_alb=("albedo", "sum"),
            sum_ndvi=("ndvi", "sum"),
            sum_ndbi=("ndbi", "sum"),
            n_built=("built", "sum"),
            sum_built_alb=("built_albedo", "sum"),
            n_dark=("dark_built", "sum"),
        )
        for (cx, cy), row in grp.iterrows():
            key = (int(cx), int(cy))
            if key not in cell_accum:
                cell_accum[key] = [
                    int(row["n"]),
                    float(row["sum_alb"]),
                    float(row["sum_ndvi"]),
                    float(row["sum_ndbi"]),
                    int(row["n_built"]),
                    float(row["sum_built_alb"]),
                    int(row["n_dark"]),
                ]
            else:
                acc = cell_accum[key]
                # Çakışan karo kenarlarında tekrar sayımı önlemek için maksimum gözlem veya toplama yerine ilk/yüksek örneklemi tut
                if int(row["n"]) > acc[0]:
                    cell_accum[key] = [
                        int(row["n"]),
                        float(row["sum_alb"]),
                        float(row["sum_ndvi"]),
                        float(row["sum_ndbi"]),
                        int(row["n_built"]),
                        float(row["sum_built_alb"]),
                        int(row["n_dark"]),
                    ]

    print(f"\n=== 3/3: İL SINIR FİLTRESİ & İLÇE EŞLEŞTİRME ({len(cell_accum)} aday 1km hücre) ===")
    keys = list(cell_accum.keys())
    gxs = np.array([k[0] + 500.0 for k in keys], dtype=np.float64)
    gys = np.array([k[1] + 500.0 for k in keys], dtype=np.float64)
    clons, clats = warp_transform("EPSG:32636", "EPSG:4326", gxs, gys)
    clons = np.asarray(clons, dtype=np.float64)
    clats = np.asarray(clats, dtype=np.float64)

    dist_names = assign_districts_vectorized(clons, clats, districts)

    rows = []
    for i, (cx, cy) in enumerate(keys):
        dname = dist_names[i]
        if not dname:
            continue
        n_pix, s_alb, s_ndvi, s_ndbi, n_built, s_balb, n_dark = cell_accum[(cx, cy)]
        if n_pix < 20:  # Kısmi sınır kenarı filtresi (1 km² ~ 156 adet 80m piksel içerir)
            continue

        mean_alb = s_alb / n_pix
        mean_ndvi = s_ndvi / n_pix
        mean_ndbi = s_ndbi / n_pix
        built_pct = (n_built / n_pix) * 100.0
        # 1 km² = 1.000.000 m²
        est_built_m2 = (n_built / n_pix) * 1_000_000.0
        built_alb = (s_balb / n_built) if n_built > 0 else mean_alb
        dark_share_pct = (n_dark / n_built) * 100.0 if n_built > 0 else 0.0

        pv = pvgis_cache.get(dname, {})
        summer_wm2 = pv.get("pvgis_summer_daytime_wm2", 545.0)
        delta_alpha = max(0.0, TARGET_COOL_ROOF_ALBEDO - built_alb)
        reflected_wm2 = delta_alpha * summer_wm2

        # Yapılaşmış alanda tahmini çatı payı (~%45 bina çatısı + %55 yol/açık sert zemin yaklaşımı)
        est_roof_m2 = est_built_m2 * 0.45
        suitability_ratio = min(1.0, max(0.30, (dark_share_pct / 100.0) * 0.85 + 0.20)) if n_built > 0 else 0.0
        suitable_roof_m2 = est_roof_m2 * suitability_ratio

        albedo_scale = min(1.2, delta_alpha / 0.50)
        est_surf_cool_c = ((SURFACE_COOLING_MIN_C + SURFACE_COOLING_MAX_C) / 2.0) * albedo_scale
        roof_cov_pct = (suitable_roof_m2 / 1_000_000.0) * 100.0
        est_grid_lst_drop = (roof_cov_pct / 100.0) * est_surf_cool_c
        est_air_drop = est_grid_lst_drop * AIR_TEMP_RESPONSE_RATIO

        rows.append({
            "cell_id_1km": f"{cx}_{cy}",
            "x_utm36n": cx,
            "y_utm36n": cy,
            "lat": round(float(clats[i]), 5),
            "lon": round(float(clons[i]), 5),
            "district": dname,
            "built_surface_pct": round(built_pct, 2),
            "est_roof_area_m2": round(est_roof_m2, 0),
            "suitable_cool_roof_m2": round(suitable_roof_m2, 0),
            "mean_albedo": round(mean_alb, 4),
            "built_albedo": round(built_alb, 4),
            "dark_built_share_pct": round(dark_share_pct, 1),
            "mean_ndvi": round(mean_ndvi, 4),
            "mean_ndbi": round(mean_ndbi, 4),
            "summer_daytime_wm2": round(float(summer_wm2), 1),
            "delta_albedo_potential": round(delta_alpha, 4),
            "reflected_solar_wm2": round(reflected_wm2, 1),
            "est_roof_surface_cool_c": round(est_surf_cool_c, 2),
            "est_1km_lst_drop_c": round(est_grid_lst_drop, 3),
            "est_air_temp_drop_c": round(est_air_drop, 4),
            "est_capex_tl": round(suitable_roof_m2 * COOL_ROOF_COST_TL_PER_M2, 0),
        })

    df = pd.DataFrame(rows).sort_values(["district", "cell_id_1km"]).reset_index(drop=True)
    grid_csv = os.path.join(out_dir, "ankara_tum_il_1km_serin_cati.csv")
    df.to_csv(grid_csv, index=False, encoding="utf-8-sig")

    # 25 ilçe tam sınır özeti
    dist_rows = []
    for dname, grp in df.groupby("district"):
        n_cells = len(grp)
        tot_roof_m2 = float(grp["est_roof_area_m2"].sum())
        tot_suit_m2 = float(grp["suitable_cool_roof_m2"].sum())
        w_built = grp["built_surface_pct"].values
        built_albedo_w = float(np.average(grp["built_albedo"], weights=np.maximum(w_built, 0.1)))
        pv = pvgis_cache.get(dname, {})
        dist_rows.append({
            "district": dname,
            "covered_area_km2": n_cells,
            "mean_built_surface_pct": round(float(grp["built_surface_pct"].mean()), 2),
            "est_total_roof_area_km2": round(tot_roof_m2 / 1_000_000.0, 2),
            "suitable_cool_roof_area_km2": round(tot_suit_m2 / 1_000_000.0, 2),
            "weighted_built_albedo": round(built_albedo_w, 4),
            "mean_dark_built_share_pct": round(float(grp["dark_built_share_pct"].mean()), 1),
            "pvgis_annual_ghi_kwh_m2": pv.get("pvgis_annual_ghi_kwh_m2"),
            "pvgis_summer_daytime_wm2": pv.get("pvgis_summer_daytime_wm2"),
            "mean_delta_albedo": round(max(0.0, TARGET_COOL_ROOF_ALBEDO - built_albedo_w), 4),
            "mean_reflected_solar_wm2": round(float(grp["reflected_solar_wm2"].mean()), 1),
            "est_district_lst_drop_c": round(float(grp["est_1km_lst_drop_c"].mean()), 3),
            "est_urban_hotspots_lst_drop_c": round(float(grp.nlargest(max(1, int(n_cells * 0.05)), "built_surface_pct")["est_1km_lst_drop_c"].mean()), 2),
            "est_full_capex_million_tl": round(float(grp["est_capex_tl"].sum()) / 1_000_000.0, 1),
        })

    df_dist = pd.DataFrame(dist_rows).sort_values("suitable_cool_roof_area_km2", ascending=False).reset_index(drop=True)
    dist_csv = os.path.join(out_dir, "ankara_tum_il_25_ilce_tam_ozet.csv")
    df_dist.to_csv(dist_csv, index=False, encoding="utf-8-sig")

    print(f"\n=== TAM ANKARA TAMAMLANDI ===")
    print(f"1 km x 1 km Izgara: {grid_csv} -> {len(df)} km² ({len(df_dist)} ilçe), boyut: {os.path.getsize(grid_csv)/1e6:.2f} MB")
    print(f"Tam İlçe Özeti: {dist_csv}")
    print(df_dist[["district", "covered_area_km2", "suitable_cool_roof_area_km2", "weighted_built_albedo", "est_urban_hotspots_lst_drop_c"]].to_string(index=False))


if __name__ == "__main__":
    main()
