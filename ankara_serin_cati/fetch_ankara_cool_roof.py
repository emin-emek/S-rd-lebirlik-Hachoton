"""
EcoPulse — Ankara Serin Çatı (Cool Roof) Veri Çekme ve Özetleme Boru Hattı

Bu betik, Ankara'nın 25 ilçesi ve 4 EcoPulse pilot mahallesi için serin çatı
simülasyonunda kullanılacak verileri açık kaynaklardan çeker ve birleştirir:
  1. Nominatim & OpenStreetMap (Overpass API): İlçe merkezleri, bina sayıları,
     bina tipolojisi (konut / ticari-sanayi / okul-hastane-kamu), çatı alanı (m²)
     ve çatı şekli etiketleri (800m x 800m kentsel çekirdek örneklemi).
  2. Element84 Earth Search (Sentinel-2 L2A COG): Yaz dönemi (Haziran-Ağustos)
     bantlarından (B02, B04, B08, B11, B12) Liang (2001) geniş bant albedo,
     NDVI, NDBI ve yapılaşmış alan (çatı/yüzey) mevcut albedosu.
  3. Avrupa Komisyonu JRC PVGIS API + Literatür/CRRC Katsayıları: Gerçek
     güneş ışınımı (kWh/m² ve W/m²), albedo artış potansiyeli (Δα), yansıtılan
     ekstra güneş gücü (W/m²), tahmini yüzey soğuması (°C) ve maliyet verileri.

Özellikler:
  - İlçe bazlı otomatik ara kayıt (checkpoint) tutar; kesinti olursa kaldığı yerden devam eder.
  - Sadece Python standart kütüphaneleri + requests, numpy, pandas, rasterio kullanır.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import time
from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd
import rasterio
from rasterio.warp import transform_bounds
import requests

ANKARA_DISTRICTS = [
    "Akyurt", "Altındağ", "Ayaş", "Bala", "Beypazarı",
    "Çamlıdere", "Çankaya", "Çubuk", "Elmadağ", "Etimesgut",
    "Evren", "Gölbaşı", "Güdül", "Haymana", "Kahramankazan",
    "Kalecik", "Keçiören", "Kızılcahamam", "Mamak", "Nallıhan",
    "Polatlı", "Pursaklar", "Sincan", "Şereflikoçhisar", "Yenimahalle",
]

PILOT_ZONES = [
    {"zone_id": "PILOT_01", "name": "Demetevler (Pilot)", "district": "Yenimahalle", "lat": 39.9675, "lon": 32.7985, "is_pilot": True},
    {"zone_id": "PILOT_02", "name": "Cebeci (Pilot)", "district": "Çankaya", "lat": 39.9320, "lon": 32.8765, "is_pilot": True},
    {"zone_id": "PILOT_03", "name": "Yenibatı (Pilot)", "district": "Yenimahalle", "lat": 39.9645, "lon": 32.7160, "is_pilot": True},
    {"zone_id": "PILOT_04", "name": "Koru (Pilot)", "district": "Çankaya", "lat": 39.8810, "lon": 32.6980, "is_pilot": True},
]

OVERPASS_ENDPOINTS = [
    "https://lz4.overpass-api.de/api/interpreter",
    "https://z.overpass-api.de/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

USER_AGENT = "EcoPulse-Ankara-CoolRoof/1.0 (https://github.com/emin-emek/S-rd-lebirlik-Hachoton)"

# CRRC & Literatür Serin Çatı Referans Katsayıları
TARGET_COOL_ROOF_ALBEDO = 0.70        # Yaşlanmış yüksek yansıtıcılı beyaz kaplama (CRRC)
COOL_ROOF_COST_TL_PER_M2 = 550.0      # Akrilik/elastomerik beyaz serin çatı kaplama birim maliyeti
SURFACE_COOLING_MIN_C = 5.0           # Yüzey soğuma alt sınırı
SURFACE_COOLING_MAX_C = 14.0          # Yüzey soğuma üst sınırı
AIR_TEMP_RESPONSE_RATIO = 0.22        # LST -> Hava sıcaklığı yansıma oranı ort. (Li 2025: %15-30)


def load_json(path: str, default: Any) -> Any:
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    return default


def save_json(path: str, data: Any) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def polygon_area_m2(coords: list[dict[str, float]]) -> float:
    """OSM way geometry koordinat listesi [{'lat': ..., 'lon': ...}] için Shoelace alan (m²)."""
    if len(coords) < 3:
        return 0.0
    lat0 = coords[0]["lat"]
    lon0 = coords[0]["lon"]
    cos_lat = math.cos(math.radians(lat0))
    xs = [(c["lon"] - lon0) * 111320.0 * cos_lat for c in coords]
    ys = [(c["lat"] - lat0) * 110574.0 for c in coords]
    area = 0.0
    n = len(xs)
    for i in range(n):
        j = (i + 1) % n
        area += xs[i] * ys[j] - xs[j] * ys[i]
    return abs(area) * 0.5


def make_sample_bbox(lat: float, lon: float, half_km: float = 0.4) -> tuple[float, float, float, float]:
    """Merkez koordinat etrafında (south, west, north, east) kutusu üretir."""
    dlat = (half_km * 1000.0) / 110574.0
    dlon = (half_km * 1000.0) / (111320.0 * math.cos(math.radians(lat)))
    return (round(lat - dlat, 6), round(lon - dlon, 6), round(lat + dlat, 6), round(lon + dlon, 6))


def fetch_districts_nominatim(cache_path: str) -> list[dict[str, Any]]:
    """1. Adım: Nominatim üzerinden Ankara'nın 25 ilçe merkezi ve sınır kutularını çeker."""
    cached = load_json(cache_path, {})
    results = []

    for idx, name in enumerate(ANKARA_DISTRICTS, start=1):
        key = f"ILCE_{idx:02d}"
        if name in cached:
            results.append(cached[name])
            continue

        print(f"  [Nominatim] ({idx}/{len(ANKARA_DISTRICTS)}) {name} çekiliyor...")
        for attempt in range(3):
            try:
                r = requests.get(
                    "https://nominatim.openstreetmap.org/search",
                    params={
                        "q": f"{name}, Ankara, Turkey",
                        "format": "json",
                        "limit": 1,
                        "addressdetails": 1,
                    },
                    headers={"User-Agent": USER_AGENT},
                    timeout=20,
                )
                if r.status_code == 200 and r.json():
                    item = r.json()[0]
                    bb = [float(x) for x in item["boundingbox"]]  # [south, north, west, east]
                    lat_c = float(item["lat"])
                    lon_c = float(item["lon"])
                    h_km = abs(bb[1] - bb[0]) * 110.574
                    w_km = abs(bb[3] - bb[2]) * 111.320 * math.cos(math.radians(lat_c))
                    rec = {
                        "zone_id": key,
                        "name": name,
                        "district": name,
                        "is_pilot": False,
                        "lat": round(lat_c, 6),
                        "lon": round(lon_c, 6),
                        "bbox_swne": [round(bb[0], 5), round(bb[2], 5), round(bb[1], 5), round(bb[3], 5)],
                        "approx_bbox_area_km2": round(h_km * w_km, 1),
                    }
                    cached[name] = rec
                    save_json(cache_path, cached)
                    results.append(rec)
                    break
            except Exception as e:
                print(f"    Deneme {attempt+1} hata: {e}")
                time.sleep(2)
        time.sleep(1.1)

    for pz in PILOT_ZONES:
        results.append({
            **pz,
            "bbox_swne": list(make_sample_bbox(pz["lat"], pz["lon"], half_km=0.5)),
            "approx_bbox_area_km2": 1.0,
        })
    return results


def classify_building_tag(btype: str, tags: dict[str, Any]) -> str:
    """OSM bina türünü serin çatı öncelik kategorisine ayırır."""
    b = (btype or "yes").lower()
    amenity = str(tags.get("amenity", "")).lower()
    if b in ("school", "university", "college", "kindergarten", "hospital", "clinic", "public", "civic", "government") or amenity in ("school", "hospital", "clinic", "university"):
        return "kamu_egitim_saglik"
    if b in ("industrial", "warehouse", "commercial", "retail", "supermarket", "hangar", "manufacture", "office"):
        return "ticari_sanayi"
    if b in ("apartments", "residential", "house", "detached", "semidetached_house", "terrace", "dormitory"):
        return "konut"
    return "diger"


def fetch_osm_roofs(zones: list[dict[str, Any]], cache_path: str) -> dict[str, Any]:
    """
    2. Adım: Her ilçe/pilot kentsel çekirdeği (800m x 800m örneklem = 640.000 m²) için
    OpenStreetMap Overpass'ten gerçek bina ayak izlerini, çatı alanlarını (m²),
    bina türlerini ve çatı etiketlerini çeker.
    """
    cached = load_json(cache_path, {})
    half_km = 0.4  # 800m x 800m
    sample_area_m2 = (half_km * 2000.0) ** 2  # 640,000 m²

    for idx, z in enumerate(zones, start=1):
        name = z["name"]
        if name in cached and cached[name].get("osm_status") == "ok":
            continue

        s, w, n, e = make_sample_bbox(z["lat"], z["lon"], half_km=half_km)
        query = f"""[out:json][timeout:50];
way["building"]({s},{w},{n},{e});
out tags geom;"""

        print(f"  [OSM Overpass] ({idx}/{len(zones)}) {name} bina/çatı verisi çekiliyor...")
        elements = None
        for ep in OVERPASS_ENDPOINTS:
            try:
                r = requests.post(
                    ep,
                    data={"data": query},
                    headers={"User-Agent": USER_AGENT},
                    timeout=45,
                )
                if r.status_code == 200:
                    elements = r.json().get("elements", [])
                    break
                else:
                    print(f"    {ep} HTTP {r.status_code}")
            except Exception as exc:
                print(f"    {ep} hata: {type(exc).__name__}")
            time.sleep(1.0)

        if elements is None:
            print(f"    UYARI: {name} için OSM verisi alınamadı.")
            continue

        total_area = 0.0
        cat_areas = {"konut": 0.0, "ticari_sanayi": 0.0, "kamu_egitim_saglik": 0.0, "diger": 0.0}
        cat_counts = {"konut": 0, "ticari_sanayi": 0, "kamu_egitim_saglik": 0, "diger": 0}
        flat_roof_count = 0
        roof_tagged_count = 0
        levels_list = []
        large_roofs_area = 0.0

        for el in elements:
            geom = el.get("geometry", [])
            area = polygon_area_m2(geom)
            if area <= 5.0 or area > 250_000.0:
                continue
            tags = el.get("tags", {})
            cat = classify_building_tag(tags.get("building", "yes"), tags)
            total_area += area
            cat_areas[cat] += area
            cat_counts[cat] += 1
            if area >= 500.0:
                large_roofs_area += area
            if "roof:shape" in tags or "roof:material" in tags or "roof:colour" in tags:
                roof_tagged_count += 1
                if tags.get("roof:shape") == "flat":
                    flat_roof_count += 1
            if "building:levels" in tags:
                try:
                    lv = float(str(tags["building:levels"]).split(";")[0].strip())
                    if 1 <= lv <= 60:
                        levels_list.append(lv)
                except ValueError:
                    pass

        n_bld = sum(cat_counts.values())
        cached[name] = {
            "osm_status": "ok",
            "sample_bbox_area_m2": sample_area_m2,
            "osm_building_count_sample": n_bld,
            "osm_roof_area_m2_sample": round(total_area, 1),
            "roof_coverage_pct": round((total_area / sample_area_m2) * 100.0, 2),
            "mean_roof_area_m2": round(total_area / n_bld, 1) if n_bld > 0 else 0.0,
            "large_roofs_500m2_plus_area_m2": round(large_roofs_area, 1),
            "roof_area_konut_m2": round(cat_areas["konut"], 1),
            "roof_area_ticari_sanayi_m2": round(cat_areas["ticari_sanayi"], 1),
            "roof_area_kamu_m2": round(cat_areas["kamu_egitim_saglik"], 1),
            "roof_area_diger_m2": round(cat_areas["diger"], 1),
            "osm_roof_tagged_count": roof_tagged_count,
            "osm_flat_roof_tagged_count": flat_roof_count,
            "mean_building_levels": round(float(np.mean(levels_list)), 2) if levels_list else None,
        }
        save_json(cache_path, cached)
        print(f"    -> {n_bld} bina, {round(total_area, 1)} m² çatı alanı (%{round((total_area / sample_area_m2) * 100.0, 1)})")
        time.sleep(1.0)

    return cached


def fetch_pvgis_solar(zones: list[dict[str, Any]], cache_path: str) -> dict[str, Any]:
    """
    3. Adım: JRC PVGIS API üzerinden her ilçe ve pilot bölge için gerçek aylık/yıllık
    güneş ışınımını (kWh/m²) ve yaz dönemi ortalama güneş gücünü (W/m²) çeker.
    """
    cached = load_json(cache_path, {})

    for idx, z in enumerate(zones, start=1):
        name = z["name"]
        if name in cached:
            continue

        print(f"  [PVGIS Güneş] ({idx}/{len(zones)}) {name} ışınım verisi çekiliyor...")
        for attempt in range(3):
            try:
                r = requests.get(
                    "https://re.jrc.ec.europa.eu/api/v5_2/MRcalc",
                    params={
                        "lat": z["lat"],
                        "lon": z["lon"],
                        "horirrad": 1,
                        "optrad": 1,
                        "startyear": 2020,
                        "endyear": 2020,
                        "outputformat": "json",
                    },
                    timeout=25,
                )
                if r.status_code == 200:
                    monthly = r.json()["outputs"]["monthly"]
                    annual_ghi = sum(m["H(h)_m"] for m in monthly)
                    summer_months = [m for m in monthly if m["month"] in (6, 7, 8)]
                    summer_ghi = sum(m["H(h)_m"] for m in summer_months)
                    summer_daytime_wm2 = (summer_ghi * 1000.0) / (92.0 * 13.5)
                    summer_24h_wm2 = (summer_ghi * 1000.0) / (92.0 * 24.0)
                    cached[name] = {
                        "pvgis_annual_ghi_kwh_m2": round(annual_ghi, 1),
                        "pvgis_summer_jja_ghi_kwh_m2": round(summer_ghi, 1),
                        "pvgis_summer_daytime_wm2": round(summer_daytime_wm2, 1),
                        "pvgis_summer_24h_wm2": round(summer_24h_wm2, 1),
                    }
                    save_json(cache_path, cached)
                    break
            except Exception as e:
                print(f"    Deneme {attempt+1} hata: {e}")
                time.sleep(2)
        time.sleep(0.5)

    return cached


def _read_s2_band_window(href: str, ov: int, bbox_wgs84: tuple[float, float, float, float]) -> np.ndarray:
    """COG bandından pencere okur; geçici S3 ağ hatalarına karşı 3 kez yeniden dener."""
    w, s, e, n = bbox_wgs84
    gdal_env = dict(
        AWS_NO_SIGN_REQUEST="YES",
        GDAL_DISABLE_READDIR_ON_OPEN="EMPTY_DIR",
        GDAL_HTTP_TIMEOUT="45",
        GDAL_HTTP_MAX_RETRY="4",
        GDAL_HTTP_RETRY_DELAY="2",
        VSI_CACHE="FALSE",
    )
    last_err: Exception | None = None
    for attempt in range(3):
        try:
            with rasterio.Env(**gdal_env):
                with rasterio.open(href, overview_level=ov) as src:
                    left, bottom, right, top = transform_bounds("EPSG:4326", src.crs, w, s, e, n)
                    win = rasterio.windows.from_bounds(left, bottom, right, top, src.transform)
                    return src.read(1, window=win).astype(np.float32)
        except Exception as exc:
            last_err = exc
            time.sleep(2.0 * (attempt + 1))
    raise RuntimeError(f"Sentinel-2 band okunamadı ({href}): {last_err}")


def fetch_sentinel2_albedo(zones: list[dict[str, Any]], cache_path: str) -> dict[str, Any]:
    """
    4. Adım: Element84 Earth Search STAC üzerinden 2024 yaz Sentinel-2 L2A COG
    bantlarını (B02, B04, B08, B11, B12) okuyup Liang (2001) geniş bant
    yüzey/çatı albedosu, NDVI ve NDBI hesaplar.
    """
    cached = load_json(cache_path, {})
    pending = [z for z in zones if z["name"] not in cached]
    if not pending:
        return cached

    print(f"  [Sentinel-2 STAC] {len(pending)} bölge için yaz uydu görüntüleri aranıyor...")
    stac_res = requests.post(
        "https://earth-search.aws.element84.com/v1/search",
        json={
            "collections": ["sentinel-2-l2a"],
            "bbox": [30.8, 38.7, 33.9, 40.7],
            "datetime": "2024-06-01T00:00:00Z/2024-08-31T23:59:59Z",
            "query": {"eo:cloud_cover": {"lt": 12}},
            "limit": 100,
        },
        timeout=30,
    )
    stac_res.raise_for_status()
    items = stac_res.json().get("features", [])
    items.sort(key=lambda x: x["properties"].get("eo:cloud_cover", 100.0))
    print(f"  [Sentinel-2 STAC] {len(items)} az bulutlu yaz sahnesi bulundu.")

    band_keys = ["blue", "red", "nir", "swir16", "swir22"]

    for idx, z in enumerate(zones, start=1):
        name = z["name"]
        if name in cached:
            continue

        s, w, n, e = make_sample_bbox(z["lat"], z["lon"], half_km=1.2)
        matched_item = None
        for it in items:
            ib = it["bbox"]
            if ib[0] <= w and ib[1] <= s and ib[2] >= e and ib[3] >= n:
                matched_item = it
                break
        if matched_item is None:
            for it in items:
                ib = it["bbox"]
                if not (ib[2] < w or ib[0] > e or ib[3] < s or ib[1] > n):
                    matched_item = it
                    break

        if matched_item is None:
            print(f"    UYARI: {name} için Sentinel-2 sahnesi bulunamadı.")
            continue

        print(f"  [Sentinel-2 COG] ({idx}/{len(zones)}) {name} <- {matched_item['id']} (bulut %{matched_item['properties'].get('eo:cloud_cover', 0):.2f})")

        try:
            bands = {}
            target_shape = None
            for bk in band_keys:
                href = matched_item["assets"][bk]["href"]
                ov = 2 if bk in ("blue", "red", "nir") else 1
                arr = _read_s2_band_window(href, ov, (w, s, e, n))
                if target_shape is None:
                    target_shape = arr.shape
                elif arr.shape != target_shape:
                    arr = np.resize(arr, target_shape)
                bands[bk] = arr / 10000.0

            b2, b4, b8, b11, b12 = bands["blue"], bands["red"], bands["nir"], bands["swir16"], bands["swir22"]
            valid = (b2 > 0) & (b4 > 0) & (b8 > 0)
            if valid.sum() == 0:
                print(f"    UYARI: {name} geçerli piksel yok.")
                continue

            albedo = 0.356 * b2 + 0.130 * b4 + 0.373 * b8 + 0.085 * b11 + 0.072 * b12 - 0.0018
            albedo = np.clip(albedo, 0.02, 0.90)

            ndvi = (b8 - b4) / np.maximum(b8 + b4, 1e-6)
            ndbi = (b11 - b8) / np.maximum(b11 + b8, 1e-6)

            built_mask = valid & (ndvi < 0.25) & (ndbi > -0.05)
            if built_mask.sum() < 5:
                built_mask = valid & (ndvi < 0.30)
            if built_mask.sum() < 3:
                built_mask = valid

            built_albedo = float(np.mean(albedo[built_mask]))
            dark_roof_share = float(np.mean(albedo[built_mask] < 0.22) * 100.0)
            all_albedo = float(np.mean(albedo[valid]))

            cached[name] = {
                "s2_scene_id": matched_item["id"],
                "s2_date": matched_item["properties"].get("datetime", "")[:10],
                "s2_cloud_pct": round(float(matched_item["properties"].get("eo:cloud_cover", 0.0)), 3),
                "s2_mean_albedo_all": round(all_albedo, 4),
                "s2_built_surface_albedo": round(built_albedo, 4),
                "s2_dark_built_share_pct": round(dark_roof_share, 1),
                "s2_mean_ndvi": round(float(np.mean(ndvi[valid])), 4),
                "s2_mean_ndbi": round(float(np.mean(ndbi[valid])), 4),
            }
            save_json(cache_path, cached)
            print(f"    -> albedo={round(built_albedo, 3)}, koyu yapı oranı=%{round(dark_roof_share, 1)}")
        except Exception as exc:
            print(f"    HATA ({name}): {type(exc).__name__}: {exc}")

    return cached


def build_final_outputs(
    zones: list[dict[str, Any]],
    osm_data: dict[str, Any],
    pvgis_data: dict[str, Any],
    s2_data: dict[str, Any],
    out_dir: str,
) -> None:
    """Tüm veri kaynaklarını birleştirip CSV ve JSON çıktıları üretir."""
    rows = []
    for z in zones:
        name = z["name"]
        osm = osm_data.get(name, {})
        pv = pvgis_data.get(name, {})
        s2 = s2_data.get(name, {})

        cur_albedo = s2.get("s2_built_surface_albedo")
        dark_share = s2.get("s2_dark_built_share_pct")
        delta_alpha = max(0.0, round(TARGET_COOL_ROOF_ALBEDO - cur_albedo, 4)) if cur_albedo is not None else None

        roof_area_sample = osm.get("osm_roof_area_m2_sample", 0.0)
        if dark_share is not None:
            suitability_ratio = min(1.0, max(0.35, (dark_share / 100.0) * 0.85 + 0.25))
        else:
            suitability_ratio = 0.75
        suitable_roof_m2 = round(roof_area_sample * suitability_ratio, 1)

        summer_wm2 = pv.get("pvgis_summer_daytime_wm2")
        reflected_wm2 = round(delta_alpha * summer_wm2, 1) if (delta_alpha is not None and summer_wm2 is not None) else None

        albedo_scale = min(1.2, (delta_alpha / 0.50)) if delta_alpha is not None else 1.0
        est_surface_cool_c = round(((SURFACE_COOLING_MIN_C + SURFACE_COOLING_MAX_C) / 2.0) * albedo_scale, 2)
        roof_cover_pct = osm.get("roof_coverage_pct", 0.0) * suitability_ratio
        est_district_lst_drop_c = round((roof_cover_pct / 100.0) * est_surface_cool_c, 2)
        est_air_temp_drop_c = round(est_district_lst_drop_c * AIR_TEMP_RESPONSE_RATIO, 3)

        est_capex_tl = round(suitable_roof_m2 * COOL_ROOF_COST_TL_PER_M2, 0)

        rows.append({
            "zone_id": z["zone_id"],
            "name": name,
            "district": z["district"],
            "is_pilot_zone": z["is_pilot"],
            "lat": z["lat"],
            "lon": z["lon"],
            "approx_district_area_km2": z.get("approx_bbox_area_km2"),
            # Kaynak 1: OSM Bina / Çatı (800m x 800m kentsel çekirdek)
            "sample_window_m2": osm.get("sample_bbox_area_m2", 640_000.0),
            "osm_building_count_sample": osm.get("osm_building_count_sample", 0),
            "osm_roof_area_m2_sample": roof_area_sample,
            "roof_coverage_pct": osm.get("roof_coverage_pct", 0.0),
            "mean_roof_area_m2": osm.get("mean_roof_area_m2", 0.0),
            "large_roofs_500m2_plus_m2": osm.get("large_roofs_500m2_plus_area_m2", 0.0),
            "roof_area_konut_m2": osm.get("roof_area_konut_m2", 0.0),
            "roof_area_ticari_sanayi_m2": osm.get("roof_area_ticari_sanayi_m2", 0.0),
            "roof_area_kamu_m2": osm.get("roof_area_kamu_m2", 0.0),
            "mean_building_levels": osm.get("mean_building_levels"),
            "osm_roof_tagged_count": osm.get("osm_roof_tagged_count", 0),
            "osm_flat_roof_tagged_count": osm.get("osm_flat_roof_tagged_count", 0),
            # Kaynak 2: Sentinel-2 Albedo
            "s2_scene_id": s2.get("s2_scene_id"),
            "s2_date": s2.get("s2_date"),
            "s2_built_surface_albedo": cur_albedo,
            "s2_mean_albedo_all": s2.get("s2_mean_albedo_all"),
            "s2_dark_built_share_pct": dark_share,
            "s2_mean_ndvi": s2.get("s2_mean_ndvi"),
            "s2_mean_ndbi": s2.get("s2_mean_ndbi"),
            # Kaynak 3: PVGIS Güneş & Serin Çatı Simülasyon Çıktıları
            "pvgis_annual_ghi_kwh_m2": pv.get("pvgis_annual_ghi_kwh_m2"),
            "pvgis_summer_jja_ghi_kwh_m2": pv.get("pvgis_summer_jja_ghi_kwh_m2"),
            "pvgis_summer_daytime_wm2": summer_wm2,
            "target_cool_roof_albedo": TARGET_COOL_ROOF_ALBEDO,
            "delta_albedo_potential": delta_alpha,
            "suitable_roof_area_m2_sample": suitable_roof_m2,
            "reflected_solar_power_wm2": reflected_wm2,
            "est_roof_surface_cooling_c": est_surface_cool_c,
            "est_urban_core_lst_drop_c": est_district_lst_drop_c,
            "est_air_temp_drop_c": est_air_temp_drop_c,
            "unit_cost_tl_per_m2": COOL_ROOF_COST_TL_PER_M2,
            "est_capex_sample_tl": est_capex_tl,
        })

    df = pd.DataFrame(rows)
    csv_path = os.path.join(out_dir, "ankara_serin_cati_ilce_ozeti.csv")
    df.to_csv(csv_path, index=False, encoding="utf-8-sig")

    json_payload = {
        "metadata": {
            "project": "EcoPulse — Ankara Serin Çatı Veri Seti",
            "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "scope": "Ankara'nın 25 ilçesi (800m x 800m kentsel çekirdek örneklemi) + 4 EcoPulse pilot mahallesi",
            "sources": {
                "1_boundaries": "OpenStreetMap Nominatim API",
                "2_roof_footprints": "OpenStreetMap Overpass API (way[building])",
                "3_satellite_albedo": "Copernicus Sentinel-2 L2A (Element84 Earth Search STAC, 2024 Yaz, Liang 2001 Albedo)",
                "4_solar_radiation": "Avrupa Komisyonu JRC PVGIS v5.2 MRcalc API",
                "5_cooling_parameters": "CRRC Yaşlanmış Beyaz Kaplama (α=0.70), Li (2025) LST-Hava oranı",
            },
            "parameters": {
                "target_cool_roof_albedo": TARGET_COOL_ROOF_ALBEDO,
                "unit_cost_tl_per_m2": COOL_ROOF_COST_TL_PER_M2,
                "surface_cooling_range_c": [SURFACE_COOLING_MIN_C, SURFACE_COOLING_MAX_C],
                "air_temp_response_ratio": AIR_TEMP_RESPONSE_RATIO,
            },
        },
        "records": rows,
    }
    json_path = os.path.join(out_dir, "ankara_serin_cati_verisi.json")
    save_json(json_path, json_payload)
    print(f"\n=== TAMAMLANDI ===\nCSV: {csv_path} ({len(df)} kayıt)\nJSON: {json_path}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Ankara Serin Çatı Veri Çekme Boru Hattı")
    parser.add_argument("--out-dir", default="ankara_serin_cati", help="Çıktı klasörü")
    parser.add_argument("--cache-dir", default="ankara_serin_cati/.cache", help="Ara kayıt (checkpoint) klasörü")
    args = parser.parse_args()

    os.makedirs(args.out_dir, exist_ok=True)
    os.makedirs(args.cache_dir, exist_ok=True)

    print("=== 1/4: ANKARA İLÇE MERKEZLERİ (NOMINATIM) ===")
    zones = fetch_districts_nominatim(os.path.join(args.cache_dir, "1_districts.json"))

    print("\n=== 2/4: ÇATI VE BİNA AYAK İZLERİ (OSM OVERPASS) ===")
    osm_data = fetch_osm_roofs(zones, os.path.join(args.cache_dir, "2_osm_roofs.json"))

    print("\n=== 3/4: GÜNEŞ IŞINIMI VERİLERİ (JRC PVGIS) ===")
    pvgis_data = fetch_pvgis_solar(zones, os.path.join(args.cache_dir, "3_pvgis_solar.json"))

    print("\n=== 4/4: MEVCUT ÇATI ALBEDOSU (SENTINEL-2 L2A COG) ===")
    s2_data = fetch_sentinel2_albedo(zones, os.path.join(args.cache_dir, "4_s2_albedo.json"))

    build_final_outputs(zones, osm_data, pvgis_data, s2_data, args.out_dir)


if __name__ == "__main__":
    main()
