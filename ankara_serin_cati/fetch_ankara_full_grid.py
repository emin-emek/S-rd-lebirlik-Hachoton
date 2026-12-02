"""
EcoPulse — Tüm Ankara İli (%100 Kapsam) ESA WorldCover (Sınıf 50 Built-up)
Maskeli 1 km × 1 km Serin Çatı Izgarası & 25 İlçe / 9 Merkez İlçe Özeti

Güncellenmiş Standartlar (4 Pilot Mahalle Modülüyle Birebir Uyumlu):
  1. Kentsel Yapı Maskesi: ESA WorldCover 10m v200 (Sınıf 50 = Built-up).
     Kuru tarım/step alanları (Sınıf 30/40/60) tamamen elenir.
  2. Mevcut Çatı/Yapı Albedosu: Copernicus Sentinel-2 L2A (2024 Yaz, 9 karo)
     Bonafoni & Sekertekin (2020) formülü:
       α = 0.2266*B2 + 0.1236*B3 + 0.1573*B4 + 0.3417*B8 + 0.1170*B11 + 0.0338*B12
  3. Yaz Güneş Işınımı: AB JRC PVGIS v5.3 API (PVGIS-SARAH3, yalnızca Haz–Ağu GHI kWh/m²).
  4. Geri Yansıtılan Yaz Enerjisi (MWh):
       ΔE_yaz = (GHI_Haz-Ağu × max(0, 0.70 − α_mevcut) × A_uygun) / 1000
     (CRRC 3 yıllık yaşlanmış beyaz elastomerik kaplama α_hedef = 0.70)
"""

from __future__ import annotations

import json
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

CENTRAL_9_DISTRICTS = {
    "Altındağ", "Çankaya", "Etimesgut", "Gölbaşı", "Keçiören",
    "Mamak", "Pursaklar", "Sincan", "Yenimahalle",
}

TARGET_COOL_ROOF_ALBEDO = 0.70        # CRRC Elastomerik Beyaz (3-year aged)
COOL_ROOF_COST_TL_PER_M2 = 450.0      # build_real_cool_roof_data.py ile uyumlu birim maliyet
SURFACE_COOLING_MIN_C = 7.0
SURFACE_COOLING_MAX_C = 12.0
AIR_TEMP_RESPONSE_RATIO = 0.22
ROOF_SHARE_OF_BUILT_UP = 0.45         # ESA WorldCover Sınıf 50 (bina+yol) içinde tahmini çatı payı


def load_json(path: str, default: Any) -> Any:
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return default


def save_json(path: str, data: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def fetch_pvgis_sarah3_all(districts: list[dict[str, Any]], cache_path: str) -> dict[str, Any]:
    """Tüm ilçeler için PVGIS-SARAH3 (v5.3) Haz–Tem–Ağu GHI (kWh/m²) çeker."""
    cached = load_json(cache_path, {})
    for idx, d in enumerate(districts, start=1):
        name = d["name"]
        if name in cached and "pvgis_haz_agu_ghi_kwh_m2" in cached[name]:
            continue
        print(f"  [PVGIS-SARAH3] ({idx}/{len(districts)}) {name}...")
        for base_url, db in [
            ("https://re.jrc.ec.europa.eu/api/v5_3/MRcalc", "PVGIS-SARAH3"),
            ("https://re.jrc.ec.europa.eu/api/v5_2/MRcalc", "PVGIS-SARAH2"),
        ]:
            try:
                r = requests.get(
                    base_url,
                    params={"lat": round(d["lat"], 5), "lon": round(d["lon"], 5), "horirrad": 1, "outputformat": "json", "raddatabase": db},
                    timeout=30,
                )
                r.raise_for_status()
                monthly = r.json().get("outputs", {}).get("monthly", [])
                if not monthly:
                    continue
                by_m = {6: [], 7: [], 8: []}
                for m in monthly:
                    mo = int(m.get("month", 0))
                    if mo in by_m and "H(h)_m" in m:
                        by_m[mo].append(float(m["H(h)_m"]))
                jun = float(np.mean(by_m[6]))
                jul = float(np.mean(by_m[7]))
                aug = float(np.mean(by_m[8]))
                jja = jun + jul + aug
                cached[name] = {
                    "source": db,
                    "june_kwh_m2": round(jun, 2),
                    "july_kwh_m2": round(jul, 2),
                    "august_kwh_m2": round(aug, 2),
                    "pvgis_haz_agu_ghi_kwh_m2": round(jja, 2),
                    "summer_daytime_wm2": round((jja * 1000.0) / (92.0 * 13.5), 1),
                }
                save_json(cache_path, cached)
                break
            except Exception as exc:
                print(f"    {db} hata ({name}): {exc}")
                time.sleep(1.5)
        time.sleep(0.3)
    return cached


def points_in_ring(lons: np.ndarray, lats: np.ndarray, ring: list[list[float]]) -> np.ndarray:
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
    assigned = np.full(len(lons), "", dtype=object)
    for d in districts:
        w, s, e, n = d["bbox_wsen"]
        cand = (lons >= w) & (lons <= e) & (lats >= s) & (lats <= n) & (assigned == "")
        if not np.any(cand):
            continue
        idx_cand = np.where(cand)[0]
        clons, clats = lons[idx_cand], lats[idx_cand]
        hit = np.zeros(len(idx_cand), dtype=bool)
        if d["rings"]:
            for ring in d["rings"]:
                hit |= points_in_ring(clons, clats, ring)
        else:
            hit[:] = True
        assigned[idx_cand[hit]] = d["name"]
    return assigned


def load_worldcover_ankara(min_w: float, min_s: float, max_e: float, max_n: float, cache_dir: str) -> list[dict[str, Any]]:
    """
    ESA WorldCover 2021 v200 (Sınıf 50 = Built-up) verisini Ankara bbox penceresinde
    20 m çözünürlükte (overview_level=0) AWS S3'ten okur ve diske önbellekler.
    """
    tile_specs = [
        ("N39E030", 30.0, 39.0, 33.0, 42.0),
        ("N39E033", 33.0, 39.0, 36.0, 42.0),
        ("N36E030", 30.0, 36.0, 33.0, 39.0),
        ("N36E033", 33.0, 36.0, 36.0, 39.0),
    ]
    gdal_env = dict(
        AWS_NO_SIGN_REQUEST="YES",
        GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
        GDAL_HTTP_TIMEOUT="60",
        GDAL_HTTP_MAX_RETRY="4",
        GDAL_HTTP_RETRY_DELAY="2",
        VSI_CACHE="FALSE",
    )
    loaded = []
    with rasterio.Env(**gdal_env):
        for tid, tw, ts, te, tn in tile_specs:
            iw = max(min_w, tw)
            is_ = max(min_s, ts)
            ie = min(max_e, te)
            in_ = min(max_n, tn)
            if iw >= ie or is_ >= in_:
                continue
            npz_path = os.path.join(cache_dir, f"wc_{tid}.npz")
            meta_path = os.path.join(cache_dir, f"wc_{tid}.json")
            if os.path.exists(npz_path) and os.path.exists(meta_path):
                meta = load_json(meta_path, {})
                built_mask = np.load(npz_path)["built"]
                tfm = rasterio.Affine(*meta["transform"])
                loaded.append({
                    "tile": tid,
                    "built": built_mask,
                    "transform": tfm,
                    "height": int(built_mask.shape[0]),
                    "width": int(built_mask.shape[1]),
                    "bounds": tuple(meta["bounds"]),
                })
                continue

            url = f"https://esa-worldcover.s3.eu-central-1.amazonaws.com/v200/2021/map/ESA_WorldCover_10m_2021_v200_{tid}_Map.tif"
            print(f"  [ESA WorldCover 20m] {tid} okunuyor ([{iw:.2f},{is_:.2f},{ie:.2f},{in_:.2f}])...")
            with rasterio.open(url, overview_level=0) as src:
                win = rasterio.windows.from_bounds(iw, is_, ie, in_, src.transform)
                arr = src.read(1, window=win)
                w_tfm = src.window_transform(win)
                built_mask = (arr == 50)
                print(f"    -> şekil={arr.shape}, Sınıf 50 Built-up piksel={int(built_mask.sum()):,}")
                np.savez_compressed(npz_path, built=built_mask)
                save_json(meta_path, {"transform": list(w_tfm)[:6], "bounds": [iw, is_, ie, in_]})
                loaded.append({
                    "tile": tid,
                    "built": built_mask,
                    "transform": w_tfm,
                    "height": arr.shape[0],
                    "width": arr.shape[1],
                    "bounds": (iw, is_, ie, in_),
                })
    return loaded


def sample_worldcover_built(lons: np.ndarray, lats: np.ndarray, wc_tiles: list[dict[str, Any]]) -> np.ndarray:
    """Verilen WGS84 (lon, lat) koordinatlarının ESA WorldCover Sınıf 50 içinde olup olmadığını döner."""
    is_built = np.zeros(len(lons), dtype=bool)
    for wt in wc_tiles:
        iw, is_, ie, in_ = wt["bounds"]
        in_tile = (lons >= iw) & (lons < ie) & (lats > is_) & (lats <= in_)
        if not np.any(in_tile):
            continue
        tfm = wt["transform"]
        # Affine: x = c + a * col -> col = (lon - c) / a; row = (lat - f) / e
        cols = np.floor((lons[in_tile] - tfm.c) / tfm.a).astype(np.int64)
        rows = np.floor((lats[in_tile] - tfm.f) / tfm.e).astype(np.int64)
        valid_rc = (rows >= 0) & (rows < wt["height"]) & (cols >= 0) & (cols < wt["width"])
        idx = np.where(in_tile)[0][valid_rc]
        is_built[idx] = wt["built"][rows[valid_rc], cols[valid_rc]]
    return is_built


def read_full_tile_band(href: str, ov: int) -> tuple[np.ndarray, Any, Any]:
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
                    return src.read(1).astype(np.float32), src.transform, src.crs
        except Exception as exc:
            last_err = exc
            time.sleep(2.0 * (attempt + 1))
    raise RuntimeError(f"Karo okunamadı ({href}): {last_err}")


def main() -> None:
    out_dir = "ankara_serin_cati"
    cache_dir = os.path.join(out_dir, ".cache")
    os.makedirs(cache_dir, exist_ok=True)

    districts = load_json(os.path.join(cache_dir, "full_district_polygons.json"), {})
    if isinstance(districts, dict):
        districts = [districts[d] for d in ANKARA_DISTRICTS if d in districts]

    print("=== 1/4: PVGIS-SARAH3 (HAZ-AĞU) GÜNEŞ IŞINIMI ===")
    pvgis_sarah3 = fetch_pvgis_sarah3_all(districts, os.path.join(cache_dir, "pvgis_sarah3_25.json"))

    min_w = min(d["bbox_wsen"][0] for d in districts)
    min_s = min(d["bbox_wsen"][1] for d in districts)
    max_e = max(d["bbox_wsen"][2] for d in districts)
    max_n = max(d["bbox_wsen"][3] for d in districts)

    print("\n=== 2/4: ESA WORLDCOVER (SINIF 50 BUILT-UP) MASKESİ ===")
    wc_tiles = load_worldcover_ankara(min_w, min_s, max_e, max_n, cache_dir)

    wc_stats_path = os.path.join(cache_dir, "wc_1km_stats.json")
    if os.path.exists(wc_stats_path):
        raw_wc = load_json(wc_stats_path, {})
        wc_cell_stats = {tuple(int(x) for x in k.split("_")): v for k, v in raw_wc.items()}
        print(f"  WorldCover 1 km önbellekten yüklendi: {len(wc_cell_stats)} hücre")
    else:
        print("\n  [WorldCover -> 1 km Izgara] Tüm Ankara Built-up yoğunluğu hesaplanıyor...")
        wc_cell_stats: dict[tuple[int, int], list[int]] = {}
        for wt in wc_tiles:
            h, w = wt["height"], wt["width"]
            tfm = wt["transform"]
            rows_grid = np.arange(h, dtype=np.float64) + 0.5
            cols_grid = np.arange(w, dtype=np.float64) + 0.5
            lons_1d = tfm.c + cols_grid * tfm.a
            lats_1d = tfm.f + rows_grid * tfm.e

            chunk = 400
            for r0 in range(0, h, chunk):
                r1 = min(h, r0 + chunk)
                sub_built = wt["built"][r0:r1, :]
                sub_lats = np.repeat(lats_1d[r0:r1, None], w, axis=1)
                sub_lons = np.repeat(lons_1d[None, :], r1 - r0, axis=0)

                ux, uy = warp_transform("EPSG:4326", "EPSG:32636", sub_lons.ravel(), sub_lats.ravel())
                gx = (np.floor(np.asarray(ux) / 1000.0) * 1000).astype(np.int64)
                gy = (np.floor(np.asarray(uy) / 1000.0) * 1000).astype(np.int64)
                b_flat = sub_built.ravel().astype(np.int32)

                df_c = pd.DataFrame({"gx": gx, "gy": gy, "b": b_flat})
                grp = df_c.groupby(["gx", "gy"], sort=False)["b"].agg(["count", "sum"])
                for (cx, cy), row in grp.iterrows():
                    k = (int(cx), int(cy))
                    if k not in wc_cell_stats:
                        wc_cell_stats[k] = [int(row["count"]), int(row["sum"])]
                    else:
                        wc_cell_stats[k][0] += int(row["count"])
                        wc_cell_stats[k][1] += int(row["sum"])

        save_json(wc_stats_path, {f"{k[0]}_{k[1]}": v for k, v in wc_cell_stats.items()})
        print(f"  WorldCover 1 km aday hücre sayısı: {len(wc_cell_stats)}")

    print("\n=== 3/4: SENTINEL-2 L2A ALBEDO (BONAFONİ & SEKERTEKİN 2020) ===")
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

    ankara_tiles = [
        (tile, it) for tile, it in sorted(best_by_tile.items())
        if any(not (it["bbox"][2] < d["bbox_wsen"][0] or it["bbox"][0] > d["bbox_wsen"][2] or it["bbox"][3] < d["bbox_wsen"][1] or it["bbox"][1] > d["bbox_wsen"][3]) for d in districts)
    ]

    s2_cell_stats: dict[tuple[int, int], list[float]] = {}
    # [n_all, sum_alb_all, sum_ndvi, sum_ndbi, n_wc_built, sum_alb_built, n_dark_025]

    for t_idx, (tile, it) in enumerate(ankara_tiles, start=1):
        tile_cache_path = os.path.join(cache_dir, f"s2_wc_tile_{tile}.json")
        if os.path.exists(tile_cache_path):
            tile_dict = load_json(tile_cache_path, {})
            for sk, sv in tile_dict.items():
                k = tuple(int(x) for x in sk.split("_"))
                if k not in s2_cell_stats or sv[0] > s2_cell_stats[k][0]:
                    s2_cell_stats[k] = sv
            print(f"  [{t_idx}/{len(ankara_tiles)}] Karo {tile} önbellekten yüklendi ({len(tile_dict)} hücre).")
            continue

        print(f"  [{t_idx}/{len(ankara_tiles)}] Karo {tile} ({it['id']}) okunuyor (B02,B03,B04,B08,B11,B12)...")
        try:
            b2, tfm, crs = read_full_tile_band(it["assets"]["blue"]["href"], ov=2)
            b3, _, _ = read_full_tile_band(it["assets"]["green"]["href"], ov=2)
            b4, _, _ = read_full_tile_band(it["assets"]["red"]["href"], ov=2)
            b8, _, _ = read_full_tile_band(it["assets"]["nir"]["href"], ov=2)
            b11, _, _ = read_full_tile_band(it["assets"]["swir16"]["href"], ov=1)
            b12, _, _ = read_full_tile_band(it["assets"]["swir22"]["href"], ov=1)
        except Exception as exc_ov2:
            print(f"    ov=2 hata ({exc_ov2}), ov=3 (160 m) yedek okumaya geçiliyor...")
            b2, tfm, crs = read_full_tile_band(it["assets"]["blue"]["href"], ov=3)
            b3, _, _ = read_full_tile_band(it["assets"]["green"]["href"], ov=3)
            b4, _, _ = read_full_tile_band(it["assets"]["red"]["href"], ov=3)
            b8, _, _ = read_full_tile_band(it["assets"]["nir"]["href"], ov=3)
            b11, _, _ = read_full_tile_band(it["assets"]["swir16"]["href"], ov=2)
            b12, _, _ = read_full_tile_band(it["assets"]["swir22"]["href"], ov=2)

        h, w = b2.shape
        if b11.shape != (h, w):
            b11 = np.resize(b11, (h, w))
        if b12.shape != (h, w):
            b12 = np.resize(b12, (h, w))

        b2 /= 10000.0
        b3 /= 10000.0
        b4 /= 10000.0
        b8 /= 10000.0
        b11 /= 10000.0
        b12 /= 10000.0

        valid = (b2 > 0) & (b3 > 0) & (b4 > 0) & (b8 > 0)
        rows_idx, cols_idx = np.where(valid)
        if len(rows_idx) == 0:
            continue

        xs_utm, ys_utm = rasterio.transform.xy(tfm, rows_idx, cols_idx)
        lons, lats = warp_transform(crs, "EPSG:4326", np.asarray(xs_utm), np.asarray(ys_utm))
        lons, lats = np.asarray(lons, dtype=np.float64), np.asarray(lats, dtype=np.float64)

        in_ank = (lons >= min_w) & (lons <= max_e) & (lats >= min_s) & (lats <= max_n)
        if not np.any(in_ank):
            continue

        rows_idx, cols_idx = rows_idx[in_ank], cols_idx[in_ank]
        lons, lats = lons[in_ank], lats[in_ank]
        if str(crs) != "EPSG:32636":
            ux, uy = warp_transform("EPSG:4326", "EPSG:32636", lons, lats)
            ux, uy = np.asarray(ux), np.asarray(uy)
        else:
            ux = np.asarray(xs_utm)[in_ank]
            uy = np.asarray(ys_utm)[in_ank]

        # ESA WorldCover Sınıf 50 piksel maskesi
        is_wc_built = sample_worldcover_built(lons, lats, wc_tiles)

        b2v, b3v, b4v = b2[rows_idx, cols_idx], b3[rows_idx, cols_idx], b4[rows_idx, cols_idx]
        b8v, b11v, b12v = b8[rows_idx, cols_idx], b11[rows_idx, cols_idx], b12[rows_idx, cols_idx]

        # Bonafoni & Sekertekin (2020) — 4 pilot mahalleyle birebir aynı formül
        albedo = np.clip(
            0.2266 * b2v + 0.1236 * b3v + 0.1573 * b4v + 0.3417 * b8v + 0.1170 * b11v + 0.0338 * b12v,
            0.02, 0.90,
        )
        ndvi = (b8v - b4v) / np.maximum(b8v + b4v, 1e-6)
        ndbi = (b11v - b8v) / np.maximum(b11v + b8v, 1e-6)
        is_dark_025 = is_wc_built & (albedo < 0.25)

        gx = (np.floor(ux / 1000.0) * 1000).astype(np.int64)
        gy = (np.floor(uy / 1000.0) * 1000).astype(np.int64)

        df_p = pd.DataFrame({
            "gx": gx, "gy": gy,
            "alb": albedo, "ndvi": ndvi, "ndbi": ndbi,
            "wb": is_wc_built.astype(np.int32),
            "balb": np.where(is_wc_built, albedo, 0.0),
            "dark25": is_dark_025.astype(np.int32),
        })
        grp = df_p.groupby(["gx", "gy"], sort=False).agg(
            n=("alb", "count"),
            s_alb=("alb", "sum"),
            s_ndvi=("ndvi", "sum"),
            s_ndbi=("ndbi", "sum"),
            n_wb=("wb", "sum"),
            s_balb=("balb", "sum"),
            n_dark25=("dark25", "sum"),
        )
        tile_dict = {}
        for (cx, cy), r in grp.iterrows():
            k = (int(cx), int(cy))
            val = [
                int(r["n"]), float(r["s_alb"]), float(r["s_ndvi"]), float(r["s_ndbi"]),
                int(r["n_wb"]), float(r["s_balb"]), int(r["n_dark25"]),
            ]
            tile_dict[f"{cx}_{cy}"] = val
            if k not in s2_cell_stats or val[0] > s2_cell_stats[k][0]:
                s2_cell_stats[k] = val
        save_json(tile_cache_path, tile_dict)

    print("\n=== 4/4: TEMİZ 1 KM IZGARA & 25 İLÇE / 9 MERKEZ İLÇE ÇIKTISI ===")
    keys = [k for k, v in wc_cell_stats.items() if v[0] >= 500]  # Kısmi sınır kenarları hariç (~2500 piksel/km²)
    gxs = np.array([k[0] + 500.0 for k in keys], dtype=np.float64)
    gys = np.array([k[1] + 500.0 for k in keys], dtype=np.float64)
    clons, clats = warp_transform("EPSG:32636", "EPSG:4326", gxs, gys)
    clons, clats = np.asarray(clons, dtype=np.float64), np.asarray(clats, dtype=np.float64)

    dist_names = assign_districts_vectorized(clons, clats, districts)

    rows = []
    for i, (cx, cy) in enumerate(keys):
        dname = dist_names[i]
        if not dname:
            continue
        wc_tot, wc_built = wc_cell_stats[(cx, cy)]
        wc_built_pct = (wc_built / wc_tot) * 100.0
        wc_built_m2 = (wc_built / wc_tot) * 1_000_000.0
        est_roof_m2 = wc_built_m2 * ROOF_SHARE_OF_BUILT_UP

        s2 = s2_cell_stats.get((cx, cy))
        if s2 and s2[0] > 0:
            n_all, s_alb, s_ndvi, s_ndbi, n_wb, s_balb, n_dark25 = s2
            mean_alb = s_alb / n_all
            mean_ndvi = s_ndvi / n_all
            mean_ndbi = s_ndbi / n_all
            built_alb = (s_balb / n_wb) if n_wb > 0 else mean_alb
            dark_025_pct = (n_dark25 / n_wb) * 100.0 if n_wb > 0 else 0.0
        else:
            mean_alb, mean_ndvi, mean_ndbi, built_alb, dark_025_pct = 0.22, 0.20, 0.0, 0.22, 0.0

        pv = pvgis_sarah3.get(dname, {})
        jja_ghi = float(pv.get("pvgis_haz_agu_ghi_kwh_m2", 665.0))
        summer_wm2 = float(pv.get("summer_daytime_wm2", 535.0))

        # Uygun koyu çatı alanı: WorldCover yapılaşmış çatı alanı * (koyu çatı oranı; S2 yoksa ve WC>0 ise 0.70)
        if wc_built == 0:
            suitable_roof_m2 = 0.0
            delta_alpha = 0.0
            reflected_mwh = 0.0
            reflected_wm2 = 0.0
            est_surf_cool_c = 0.0
            est_lst_drop = 0.0
            est_air_drop = 0.0
        else:
            suit_ratio = (dark_025_pct / 100.0) if (s2 and s2[4] > 0) else (0.75 if built_alb < 0.25 else 0.30)
            suitable_roof_m2 = est_roof_m2 * suit_ratio
            delta_alpha = max(0.0, TARGET_COOL_ROOF_ALBEDO - built_alb)
            # 4 pilot mahalleyle birebir aynı formül: (GHI_Haz-Ağu * Δα * A_uygun) / 1000
            reflected_mwh = (jja_ghi * delta_alpha * suitable_roof_m2) / 1000.0
            reflected_wm2 = delta_alpha * summer_wm2
            albedo_scale = min(1.2, delta_alpha / 0.50)
            est_surf_cool_c = ((SURFACE_COOLING_MIN_C + SURFACE_COOLING_MAX_C) / 2.0) * albedo_scale
            roof_cov_pct = (suitable_roof_m2 / 1_000_000.0) * 100.0
            est_lst_drop = (roof_cov_pct / 100.0) * est_surf_cool_c
            est_air_drop = est_lst_drop * AIR_TEMP_RESPONSE_RATIO

        rows.append({
            "cell_id_1km": f"{cx}_{cy}",
            "x_utm36n": cx,
            "y_utm36n": cy,
            "lat": round(float(clats[i]), 5),
            "lon": round(float(clons[i]), 5),
            "district": dname,
            "is_central_9_district": dname in CENTRAL_9_DISTRICTS,
            "worldcover_built_pct": round(wc_built_pct, 2),
            "worldcover_built_m2": round(wc_built_m2, 0),
            "est_roof_area_m2": round(est_roof_m2, 0),
            "suitable_cool_roof_m2": round(suitable_roof_m2, 0),
            "mean_albedo": round(mean_alb, 4),
            "built_albedo": round(built_alb, 4),
            "koyu_yuzey_025_orani_pct": round(dark_025_pct, 1),
            "mean_ndvi": round(mean_ndvi, 4),
            "mean_ndbi": round(mean_ndbi, 4),
            "pvgis_haz_agu_ghi_kwh_m2": round(jja_ghi, 2),
            "summer_daytime_wm2": round(summer_wm2, 1),
            "delta_albedo_potential": round(delta_alpha, 4),
            "elastomerik_yansitilan_yaz_enerjisi_mwh": round(reflected_mwh, 2),
            "reflected_solar_wm2": round(reflected_wm2, 1),
            "est_roof_surface_cool_c": round(est_surf_cool_c, 2),
            "est_1km_lst_drop_c": round(est_lst_drop, 3),
            "est_air_temp_drop_c": round(est_air_drop, 4),
            "est_capex_tl": round(suitable_roof_m2 * COOL_ROOF_COST_TL_PER_M2, 0),
        })

    df = pd.DataFrame(rows).sort_values(["district", "cell_id_1km"]).reset_index(drop=True)
    grid_csv = os.path.join(out_dir, "ankara_tum_il_1km_serin_cati.csv")
    df.to_csv(grid_csv, index=False, encoding="utf-8-sig")

    # 25 ilçe tam sınır özeti (WorldCover Sınıf 50 + PVGIS-SARAH3 Haz-Ağu MWh)
    dist_rows = []
    # Her ilçe için en yoğun WorldCover Built-up 1km hücresini de kaydet (OSM merkez düzeltmesi için)
    urban_peaks = {}
    for dname, grp in df.groupby("district"):
        n_cells = len(grp)
        tot_built_m2 = float(grp["worldcover_built_m2"].sum())
        tot_roof_m2 = float(grp["est_roof_area_m2"].sum())
        tot_suit_m2 = float(grp["suitable_cool_roof_m2"].sum())
        tot_mwh = float(grp["elastomerik_yansitilan_yaz_enerjisi_mwh"].sum())

        w_built = grp["worldcover_built_pct"].values
        built_albedo_w = float(np.average(grp["built_albedo"], weights=np.maximum(w_built, 0.01)))
        pv = pvgis_sarah3.get(dname, {})
        jja_ghi = float(pv.get("pvgis_haz_agu_ghi_kwh_m2", 665.0))

        peak_row = grp.loc[grp["worldcover_built_pct"].idxmax()]
        urban_peaks[dname] = {
            "lat": float(peak_row["lat"]),
            "lon": float(peak_row["lon"]),
            "peak_built_pct": float(peak_row["worldcover_built_pct"]),
        }

        hot_grp = grp[grp["worldcover_built_pct"] >= 5.0]
        if hot_grp.empty:
            hot_grp = grp.nlargest(max(1, int(n_cells * 0.05)), "worldcover_built_pct")

        dist_rows.append({
            "district": dname,
            "is_central_9": dname in CENTRAL_9_DISTRICTS,
            "covered_area_km2": n_cells,
            "worldcover_built_area_km2": round(tot_built_m2 / 1_000_000.0, 2),
            "worldcover_built_share_pct": round(float(grp["worldcover_built_pct"].mean()), 2),
            "est_total_roof_area_km2": round(tot_roof_m2 / 1_000_000.0, 2),
            "suitable_cool_roof_area_km2": round(tot_suit_m2 / 1_000_000.0, 2),
            "weighted_built_albedo": round(built_albedo_w, 4),
            "mean_koyu_yuzey_025_pct": round(float(np.average(grp["koyu_yuzey_025_orani_pct"], weights=np.maximum(w_built, 0.01))), 1),
            "pvgis_haz_agu_ghi_kwh_m2": round(jja_ghi, 2),
            "mean_delta_albedo": round(max(0.0, TARGET_COOL_ROOF_ALBEDO - built_albedo_w), 4),
            "elastomerik_yansitilan_yaz_enerjisi_mwh": round(tot_mwh, 1),
            "est_urban_core_lst_drop_c": round(float(hot_grp["est_1km_lst_drop_c"].mean()), 2),
            "est_full_capex_million_tl": round(float(grp["est_capex_tl"].sum()) / 1_000_000.0, 1),
        })

    save_json(os.path.join(cache_dir, "worldcover_urban_peaks.json"), urban_peaks)

    df_dist = pd.DataFrame(dist_rows).sort_values("suitable_cool_roof_area_km2", ascending=False).reset_index(drop=True)
    dist_csv = os.path.join(out_dir, "ankara_tum_il_25_ilce_tam_ozet.csv")
    df_dist.to_csv(dist_csv, index=False, encoding="utf-8-sig")

    print(f"\n=== ESA WORLDCOVER TEMİZ ÇIKTILAR HAZIR ===")
    print(f"1 km Izgara: {grid_csv} -> {len(df)} km² ({len(df_dist)} ilçe), boyut: {os.path.getsize(grid_csv)/1e6:.2f} MB")
    print(df_dist[["district", "covered_area_km2", "worldcover_built_area_km2", "suitable_cool_roof_area_km2", "weighted_built_albedo", "elastomerik_yansitilan_yaz_enerjisi_mwh"]].to_string(index=False))


if __name__ == "__main__":
    main()
