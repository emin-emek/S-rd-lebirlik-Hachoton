"""
EcoPulse — Gerçek 2025–2026 Yaz Dönemi Uydu & Meteoroloji Veri Çıkarıcı (2023–2024 GEE ile Birleştirme)

Kaynaklar (Tamamı Gerçek & Açık Veri):
  - 2023–2024: Mevcut landsat_real_lst_100m.csv (Google Earth Engine: 33 tarih, 50.357 gözlem)
  - 2025–2026:
      1. USGS Landsat 8/9 Collection 2 Level-2 (Microsoft Planetary Computer STAC: landsat-c2-l2)
      2. Copernicus Sentinel-2 L2A (Microsoft Planetary Computer STAC: sentinel-2-l2a, PB 04+ offset düzeltmeli)
      3. ECMWF ERA5-Land / ERA5 Saatlik Meteoroloji (Open-Meteo Archive API: models=era5_seamless)

Çoklu işlem (ProcessPoolExecutor) + sahne bazlı disk önbelleği ile kesintisiz çalışır.
"""

import os
import json
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
import numpy as np
import pandas as pd
import requests
import rasterio
from rasterio.windows import from_bounds
from rasterio.enums import Resampling
from pyproj import Transformer
from pystac_client import Client
import planetary_computer


PILOT_BOXES = [
    {"mahalle_id": 1, "mahalle_name": "Demetevler", "bounds": (481800.0, 4423300.0, 484300.0, 4425800.0), "center_ll": (39.9709, 32.8015)},
    {"mahalle_id": 2, "mahalle_name": "Cebeci",     "bounds": (488300.0, 4419300.0, 490800.0, 4421800.0), "center_ll": (39.9350, 32.8777)},
    {"mahalle_id": 3, "mahalle_name": "Yenibatı",   "bounds": (474800.0, 4423100.0, 477400.0, 4425600.0), "center_ll": (39.9690, 32.7201)},
    {"mahalle_id": 4, "mahalle_name": "Koru",       "bounds": (473300.0, 4413900.0, 475900.0, 4416500.0), "center_ll": (39.8865, 32.7029)},
]

STUDY_BBOX_WGS84 = [32.68, 39.87, 32.90, 39.99]
NEW_YEARS = [2025, 2026]
STAC_URL = "https://planetarycomputer.microsoft.com/api/stac/v1"
CACHE_DIR = os.path.join("outputs", "cache_2025_2026")

GDAL_ENV = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "GDAL_HTTP_CONNECTTIMEOUT": "25",
    "GDAL_HTTP_TIMEOUT": "120",
    "GDAL_HTTP_MAX_RETRY": "5",
    "GDAL_HTTP_RETRY_DELAY": "3",
    "VSI_CACHE": "TRUE",
}


def build_cell_meta():
    tr = Transformer.from_crs("EPSG:32636", "EPSG:4326", always_xy=True)
    meta = {}
    for box in PILOT_BOXES:
        min_e, min_n, max_e, max_n = box["bounds"]
        ncols = int(round((max_e - min_e) / 100.0))
        nrows = int(round((max_n - min_n) / 100.0))
        xs = min_e + (np.arange(ncols) + 0.5) * 100.0
        ys = max_n - (np.arange(nrows) + 0.5) * 100.0
        xx, yy = np.meshgrid(xs, ys)
        lons, lats = tr.transform(xx, yy)
        meta[box["mahalle_name"]] = {
            "nrows": nrows,
            "ncols": ncols,
            "bounds": box["bounds"],
            "lats": lats,
            "lons": lons,
        }
    return meta


def read_band_boxes_direct(href: str, cell_meta: dict, resampling: Resampling) -> dict:
    """COG dosyasını 1 kez açıp 4 mahalle kutusunu 100 m hedef boyutta (otomatik retry ile) okur."""
    last_err = None
    for attempt in range(1, 5):
        try:
            out = {}
            with rasterio.Env(**GDAL_ENV):
                with rasterio.open(href) as src:
                    src_crs_epsg = src.crs.to_epsg() if src.crs else 32636
                    tr_to_src = (
                        Transformer.from_crs("EPSG:32636", f"EPSG:{src_crs_epsg}", always_xy=True)
                        if src_crs_epsg != 32636
                        else None
                    )
                    for mname, info in cell_meta.items():
                        nr, nc = info["nrows"], info["ncols"]
                        min_e, min_n, max_e, max_n = info["bounds"]
                        if tr_to_src is not None:
                            xs, ys = tr_to_src.transform([min_e, max_e, min_e, max_e], [min_n, min_n, max_n, max_n])
                            w = from_bounds(min(xs), min(ys), max(xs), max(ys), transform=src.transform)
                        else:
                            w = from_bounds(min_e, min_n, max_e, max_n, transform=src.transform)
                        out[mname] = src.read(1, window=w, out_shape=(nr, nc), resampling=resampling)
            return out
        except Exception as e:
            last_err = e
            time.sleep(2 * attempt)
    raise last_err


def worker_s2_scene(args):
    """Tek Sentinel-2 sahnesini ayrı işlemde (process) işler ve diske önbellekler."""
    item_dict, cell_meta, cache_path = args
    if os.path.exists(cache_path):
        d = np.load(cache_path)
        return item_dict["id"], {m: (d[f"{m}_ndvi"], d[f"{m}_ndbi"]) for m in cell_meta}, True

    import pystac
    item = pystac.Item.from_dict(item_dict)
    signed = planetary_computer.sign(item)
    pb_str = str(item.properties.get("s2:processing_baseline", "05.00"))
    try:
        offset = 1000.0 if float(pb_str) >= 4.0 else 0.0
    except ValueError:
        offset = 1000.0

    scl_map = read_band_boxes_direct(signed.assets["SCL"].href, cell_meta, Resampling.nearest)
    b4_map = read_band_boxes_direct(signed.assets["B04"].href, cell_meta, Resampling.average)
    b8_map = read_band_boxes_direct(signed.assets["B08"].href, cell_meta, Resampling.average)
    b11_map = read_band_boxes_direct(signed.assets["B11"].href, cell_meta, Resampling.average)

    out = {}
    save_dict = {}
    for m in cell_meta:
        scl = scl_map[m]
        b4 = b4_map[m].astype(np.float32)
        b8 = b8_map[m].astype(np.float32)
        b11 = b11_map[m].astype(np.float32)
        valid = np.isin(scl, [4, 5, 7]) & (b4 > 0) & (b8 > 0) & (b11 > 0)
        r4 = np.where(valid, np.maximum(b4 - offset, 0.0) / 10000.0, np.nan)
        r8 = np.where(valid, np.maximum(b8 - offset, 0.0) / 10000.0, np.nan)
        r11 = np.where(valid, np.maximum(b11 - offset, 0.0) / 10000.0, np.nan)
        ndvi = (r8 - r4) / np.where((r8 + r4) > 1e-6, (r8 + r4), np.nan)
        ndbi = (r11 - r8) / np.where((r11 + r8) > 1e-6, (r11 + r8), np.nan)
        out[m] = (ndvi, ndbi)
        save_dict[f"{m}_ndvi"] = ndvi
        save_dict[f"{m}_ndbi"] = ndbi

    np.savez_compressed(cache_path, **save_dict)
    return item_dict["id"], out, False


def worker_landsat_scene(args):
    """Tek Landsat 8/9 C2 L2 sahnesini ayrı işlemde (process) işler ve CSV önbellekler."""
    item_dict, cell_meta, s2_year_arrays, era5_day_map, cache_csv = args
    if os.path.exists(cache_csv):
        return item_dict["id"], cache_csv, True

    import pystac
    item = pystac.Item.from_dict(item_dict)
    signed = planetary_computer.sign(item)
    if "lwir11" not in signed.assets or "qa_pixel" not in signed.assets:
        pd.DataFrame().to_csv(cache_csv, index=False)
        return item_dict["id"], cache_csv, False

    dt_utc = item.datetime
    date_str = dt_utc.strftime("%Y-%m-%d")
    time_str = dt_utc.strftime("%H:%M:%S")
    scene_id = item.id

    dn_map = read_band_boxes_direct(signed.assets["lwir11"].href, cell_meta, Resampling.nearest)
    qa_map = read_band_boxes_direct(signed.assets["qa_pixel"].href, cell_meta, Resampling.nearest)
    stqa_map = (
        read_band_boxes_direct(signed.assets["qa"].href, cell_meta, Resampling.nearest)
        if "qa" in signed.assets
        else {}
    )

    rows = []
    for mname, info in cell_meta.items():
        dn = dn_map[mname].astype(np.float64)
        qa_pix = qa_map[mname].astype(np.uint16)
        st_qa = stqa_map[mname].astype(np.float64) * 0.01 if mname in stqa_map else np.full_like(dn, np.nan)

        clear = (
            (dn > 0)
            & ((qa_pix & (1 << 1)) == 0)
            & ((qa_pix & (1 << 2)) == 0)
            & ((qa_pix & (1 << 3)) == 0)
            & ((qa_pix & (1 << 4)) == 0)
            & ((qa_pix & (1 << 7)) == 0)
        )
        lst = np.where(clear, dn * 0.00341802 + 149.0 - 273.15, np.nan)
        lst = np.where((lst >= 15.0) & (lst <= 65.0), lst, np.nan)
        ndvi_arr, ndbi_arr = s2_year_arrays[mname]
        era = era5_day_map[mname]
        lats, lons = info["lats"], info["lons"]

        r_idx, c_idx = np.where(np.isfinite(lst) & np.isfinite(ndvi_arr) & np.isfinite(ndbi_arr))
        for r, c in zip(r_idx, c_idx):
            rows.append({
                "lat": round(float(lats[r, c]), 6),
                "lon": round(float(lons[r, c]), 6),
                "date": date_str,
                "lst_celsius": round(float(lst[r, c]), 6),
                "ST_QA": round(float(st_qa[r, c]), 2) if np.isfinite(st_qa[r, c]) else 2.1,
                "scene_id": scene_id,
                "acquisition_time_gmt": time_str,
                "ndvi_100m": round(float(ndvi_arr[r, c]), 6),
                "ndbi_100m": round(float(ndbi_arr[r, c]), 6),
                "era5_t2m_c": round(float(era["era5_t2m_c"]), 4),
                "era5_rh_pct": round(float(era["era5_rh_pct"]), 4),
                "era5_wind_speed_ms": round(float(era["era5_wind_speed_ms"]), 4),
                "era5_ssrd_wm2": round(float(era["era5_ssrd_wm2"]), 4),
            })

    pd.DataFrame(rows).to_csv(cache_csv, index=False)
    return item_dict["id"], cache_csv, False


def fetch_era5_2025_2026() -> dict:
    """2025 ve 2026 yazları için Open-Meteo ERA5 saatlik (07:00 GMT — 2023–2024 GEE ile aynı saat) verisini çeker."""
    os.makedirs(CACHE_DIR, exist_ok=True)
    cache_json = os.path.join(CACHE_DIR, "era5_2025_2026.json")
    if os.path.exists(cache_json):
        with open(cache_json, "r", encoding="utf-8") as f:
            print("[1/4] ERA5 2025–2026 önbellekten yüklendi.")
            return json.load(f)

    print("[1/4] Open-Meteo ECMWF ERA5 (2025–2026 Yaz, 07:00 GMT) indiriliyor...")
    lats_csv = ",".join(str(b["center_ll"][0]) for b in PILOT_BOXES)
    lons_csv = ",".join(str(b["center_ll"][1]) for b in PILOT_BOXES)
    by_date_mahalle = {}

    for yr in NEW_YEARS:
        data = None
        for attempt in range(1, 5):
            try:
                r = requests.get(
                    "https://archive-api.open-meteo.com/v1/archive",
                    params={
                        "latitude": lats_csv,
                        "longitude": lons_csv,
                        "start_date": f"{yr}-06-01",
                        "end_date": f"{yr}-08-31",
                        "hourly": "temperature_2m,relative_humidity_2m,wind_speed_10m,shortwave_radiation",
                        "wind_speed_unit": "ms",
                        "timezone": "GMT",
                        "models": "era5_seamless",
                    },
                    timeout=90,
                )
                r.raise_for_status()
                data = r.json()
                break
            except Exception as e:
                print(f"  [UYARI] ERA5 {yr} deneme {attempt}/4: {e}")
                if attempt == 4:
                    raise
                time.sleep(3 * attempt)

        if not isinstance(data, list):
            data = [data]
        for box, entry in zip(PILOT_BOXES, data):
            mname = box["mahalle_name"]
            h = entry["hourly"]
            for i, ts in enumerate(h["time"]):
                if ts.endswith("T07:00"):
                    dt_str = ts[:10]
                    by_date_mahalle.setdefault(dt_str, {})[mname] = {
                        "era5_t2m_c": float(h["temperature_2m"][i]),
                        "era5_rh_pct": float(h["relative_humidity_2m"][i]),
                        "era5_wind_speed_ms": float(h["wind_speed_10m"][i]),
                        "era5_ssrd_wm2": float(h["shortwave_radiation"][i]),
                    }
        print(f"  -> {yr} yazı ERA5 alındı.")

    with open(cache_json, "w", encoding="utf-8") as f:
        json.dump(by_date_mahalle, f)
    return by_date_mahalle


def main():
    t0 = time.time()
    os.makedirs(CACHE_DIR, exist_ok=True)
    print("=" * 84)
    print(" EcoPulse — GERÇEK 2025–2026 UYDU & ERA5 İNDİRME + 2023–2024 BİRLEŞTİRME")
    print("=" * 84)

    cell_meta = build_cell_meta()
    era5_map = fetch_era5_2025_2026()

    cat = Client.open(STAC_URL)

    # 2. Yıl bazlı Sentinel-2 (2025 ve 2026 için en temiz 3'er sahne = 6 sahne)
    print("[2/4] 2025 & 2026 Sentinel-2 L2A yaz medyan NDVI/NDBI hesaplanıyor...")
    s2_tasks = []
    s2_items_by_yr = {}
    for yr in NEW_YEARS:
        items = list(cat.search(
            collections=["sentinel-2-l2a"],
            bbox=STUDY_BBOX_WGS84,
            datetime=f"{yr}-06-01/{yr}-08-31",
            query={"eo:cloud_cover": {"lt": 10}, "s2:mgrs_tile": {"eq": "36TVK"}},
        ).items())
        items.sort(key=lambda it: float(it.properties.get("eo:cloud_cover", 100.0)))
        chosen = items[:3]
        s2_items_by_yr[yr] = [it.id for it in chosen]
        for it in chosen:
            cp = os.path.join(CACHE_DIR, f"s2_{it.id}.npz")
            s2_tasks.append((it.to_dict(), cell_meta, cp))

    s2_results = {}
    with ProcessPoolExecutor(max_workers=6) as ex:
        futs = [ex.submit(worker_s2_scene, t) for t in s2_tasks]
        for fut in as_completed(futs):
            try:
                sid, res, cached = fut.result()
                s2_results[sid] = res
                print(f"  -> S2 tamamlandı: {sid} ({'önbellek' if cached else 'indirildi'})")
            except Exception as e:
                print(f"  [UYARI] Bir S2 sahnesi atlandı: {e}")

    s2_by_year = {}
    for yr in NEW_YEARS:
        s2_by_year[yr] = {}
        ok_sids = [sid for sid in s2_items_by_yr[yr] if sid in s2_results]
        for m in cell_meta:
            nv_stack = [s2_results[sid][m][0] for sid in ok_sids]
            nb_stack = [s2_results[sid][m][1] for sid in ok_sids]
            s2_by_year[yr][m] = (
                np.nanmedian(np.stack(nv_stack, axis=0), axis=0),
                np.nanmedian(np.stack(nb_stack, axis=0), axis=0),
            )
        print(
            f"  => {yr} S2 Medyan hazır ({len(ok_sids)} sahne) | Demetevler NDVI={np.nanmean(s2_by_year[yr]['Demetevler'][0]):.3f}, "
            f"Koru NDVI={np.nanmean(s2_by_year[yr]['Koru'][0]):.3f}"
        )

    # 3. 2025 & 2026 Landsat 8/9 C2 L2 (30 sahne)
    print("[3/4] 2025 & 2026 USGS Landsat 8/9 C2 L2 sahneleri indiriliyor...")
    ls_tasks = []
    for yr in NEW_YEARS:
        items = list(cat.search(
            collections=["landsat-c2-l2"],
            bbox=STUDY_BBOX_WGS84,
            datetime=f"{yr}-06-01/{yr}-08-31",
            query={"eo:cloud_cover": {"lt": 15}, "platform": {"in": ["landsat-8", "landsat-9"]}},
        ).items())
        items.sort(key=lambda it: it.datetime)
        print(f"  -> {yr}: {len(items)} Landsat 8/9 sahnesi kuyruğa alındı.")
        for it in items:
            dstr = it.datetime.strftime("%Y-%m-%d")
            if dstr not in era5_map:
                continue
            cp = os.path.join(CACHE_DIR, f"ls_{it.id}.csv")
            ls_tasks.append((it.to_dict(), cell_meta, s2_by_year[yr], era5_map[dstr], cp))

    csv_paths = []
    done = 0
    with ProcessPoolExecutor(max_workers=6) as ex:
        futs = [ex.submit(worker_landsat_scene, t) for t in ls_tasks]
        for fut in as_completed(futs):
            done += 1
            try:
                sid, cp, cached = fut.result()
                csv_paths.append(cp)
                print(f"  -> [{done:02d}/{len(ls_tasks)}] {sid} ({'önbellek' if cached else 'indirildi'})")
            except Exception as e:
                print(f"  [UYARI] [{done:02d}/{len(ls_tasks)}] sahne atlandı: {e}")

    # 4. 2023–2024 GEE + 2025–2026 Planetary Computer birleştirme
    print("[4/4] 2023–2024 GEE verisi ile 2025–2026 gerçek verisi birleştiriliyor...")
    backup_path = "landsat_real_lst_100m_2023_2024_gee_backup.csv"
    if not os.path.exists(backup_path):
        import shutil
        shutil.copy2("landsat_real_lst_100m.csv", backup_path)
        print(f"  -> Orijinal 2023–2024 GEE dosyası yedeklendi: {backup_path}")

    df_23_24 = pd.read_csv(backup_path)
    new_frames = [pd.read_csv(p) for p in csv_paths if os.path.exists(p) and os.path.getsize(p) > 20]
    df_25_26 = pd.concat(new_frames, ignore_index=True)

    cols = list(df_23_24.columns)
    df_all = pd.concat([df_23_24[cols], df_25_26[cols]], ignore_index=True)
    df_all = df_all.sort_values(["date", "scene_id", "lat", "lon"]).reset_index(drop=True)
    df_all.to_csv("landsat_real_lst_100m.csv", index=False)

    print("\n" + "=" * 84)
    print(f" TAMAMLANDI ({time.time() - t0:.1f} sn)")
    print(f" 2023–2024 satır : {len(df_23_24):,} ({df_23_24['date'].nunique()} tarih)")
    print(f" 2025–2026 satır : {len(df_25_26):,} ({df_25_26['date'].nunique()} tarih)")
    print(f" TOPLAM 2023–2026: {len(df_all):,} satır | {df_all['date'].nunique()} gerçek yaz tarihi ({df_all['date'].min()} – {df_all['date'].max()})")
    print(f" Yıllık dağılım  : {df_all['date'].str[:4].value_counts().sort_index().to_dict()}")
    print(f" LST (°C)        : ort={df_all['lst_celsius'].mean():.2f}, min={df_all['lst_celsius'].min():.2f}, maks={df_all['lst_celsius'].max():.2f}")
    print("=" * 84)


if __name__ == "__main__":
    main()
