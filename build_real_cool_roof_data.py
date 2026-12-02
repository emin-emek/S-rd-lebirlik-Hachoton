"""
EcoPulse — %100 Gerçek Veri Tabanlı Serin Çatı (Cool Roof) Analiz & Eleme Hunisi Üreticisi

Veri Kaynakları (Tamamı Gerçek & Doğrulanabilir — Sıfır Sentetik/Mock Veri):
  1. Ana Bina Ayak İzleri: OpenStreetMap Overpass API (EPSG:32636 metrik poligonlar)
  2. Mevcut Çatı Albedosu (α_mevcut): Copernicus Sentinel-2 L2A (Microsoft Planetary Computer STAC)
     - 2023–2026 Haziran–Ağustos bulutsuz SCL maskeli medyan kompozit (10 m çözünürlük)
     - Geniş bant albedo: Bonafoni & Sekertekin (2020)
       α = 0.2266*B2 + 0.1236*B3 + 0.1573*B4 + 0.3417*B8 + 0.1170*B11 + 0.0338*B12
     - Karışık piksel koruması: ≥ 300 m² çatı ölçek filtresi + -3 m iç tampon (negative buffer)
  3. Yaz Güneş Işınımı (GHI_Haz-Ağu): AB Ortak Araştırma Merkezi (JRC) PVGIS API (MRcalc, yalnızca Haz–Tem–Ağu)
  4. Malzeme Katsayıları: CRRC (Cool Roof Rating Council) 3 yıllık yaşlanmış (3-year aged) albedo değerleri
  5. EcoPulse 100 m Öncelik & SHAP Izgarası: 04_web_panel/data/ankara_final_100m.geojson

Çıktılar:
  - 04_web_panel/data/cool_roof_analysis.json
  - real_data/ankara_serin_cati_envanteri.csv
"""

import json
import os
import time
import warnings
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import geopandas as gpd
import numpy as np
import pandas as pd
import planetary_computer
import pystac
import rasterio
import requests
from pyproj import Transformer
from pystac_client import Client
from rasterio.enums import Resampling
from rasterio.features import rasterize
from rasterio.transform import from_bounds as transform_from_bounds
from rasterio.windows import from_bounds as window_from_bounds
from shapely.geometry import Polygon, shape
from shapely.ops import polygonize

warnings.filterwarnings("ignore", category=UserWarning)

REPO_ROOT = os.path.dirname(os.path.abspath(__file__))
CACHE_DIR = os.path.join(REPO_ROOT, "outputs", "cache_cool_roof")
os.makedirs(CACHE_DIR, exist_ok=True)

STAC_URL = "https://planetarycomputer.microsoft.com/api/stac/v1"
OVERPASS_ENDPOINTS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://lz4.overpass-api.de/api/interpreter",
]

GDAL_ENV = {
    "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
    "GDAL_HTTP_CONNECTTIMEOUT": "25",
    "GDAL_HTTP_TIMEOUT": "120",
    "GDAL_HTTP_MAX_RETRY": "5",
    "GDAL_HTTP_RETRY_DELAY": "3",
    "VSI_CACHE": "TRUE",
}

# Bonafoni & Sekertekin (2020) Sentinel-2 L2A geniş bant yüzey albedosu katsayıları (toplam = 1.0000)
ALBEDO_WEIGHTS = {
    "B02": 0.2266,
    "B03": 0.1236,
    "B04": 0.1573,
    "B08": 0.3417,
    "B11": 0.1170,
    "B12": 0.0338,
}

# CRRC (Cool Roof Rating Council) 3 yıllık yaşlanmış (3-year aged) hedef albedo & ön fizibilite maliyet katsayıları
CRRC_MATERIALS = [
    {
        "id": "elastomeric_white",
        "name": "Yüksek Yansıtıcılı Beyaz Elastomerik Çatı Kaplaması",
        "short_name": "Beyaz Elastomerik Boya",
        "crrc_class": "Liquid-Applied Elastomeric Roof Coating (CRRC Rated)",
        "initial_albedo": 0.83,
        "aged_albedo": 0.70,
        "thermal_emittance": 0.89,
        "default_cost_tl_m2": 450,
        "roof_lst_delta_min_c": -7.0,
        "roof_lst_delta_max_c": -12.0,
        "suitable_roof_types": "Düz/az eğimli teras çatılar, okul, hastane, kamu ve büyük apartman blokları",
        "source": "CRRC Rated Roof Products Directory (3-year aged benchmark ~0,68–0,72); ÇŞİDB birim fiyat & piyasa referansı",
    },
    {
        "id": "cool_tpo_membrane",
        "name": "Serin Beyaz TPO / PVC veya Serin Bitümlü Membran",
        "short_name": "Serin TPO / Bitümlü Membran",
        "crrc_class": "Single-Ply Cool Membrane / Cap Sheet (CRRC Rated)",
        "initial_albedo": 0.78,
        "aged_albedo": 0.65,
        "thermal_emittance": 0.87,
        "default_cost_tl_m2": 750,
        "roof_lst_delta_min_c": -5.5,
        "roof_lst_delta_max_c": -10.0,
        "suitable_roof_types": "Geniş ticari/kamu çatıları, AVM, depo ve düz betonarme teras çatılar",
        "source": "CRRC Rated Roof Products Directory (3-year aged benchmark ~0,63–0,68); ÇŞİDB su yalıtım pozları referansı",
    },
    {
        "id": "cool_tile_metal",
        "name": "Serin Pigmentli Kiremit / Yüksek Yansıtıcılı Metal Çatı",
        "short_name": "Serin Kiremit / Metal Çatı",
        "crrc_class": "Cool-Color Steep-Slope Tile / PVDF Coated Metal (CRRC Rated)",
        "initial_albedo": 0.50,
        "aged_albedo": 0.45,
        "thermal_emittance": 0.85,
        "default_cost_tl_m2": 950,
        "roof_lst_delta_min_c": -3.5,
        "roof_lst_delta_max_c": -6.5,
        "suitable_roof_types": "Eğimli konut çatıları (Ankara apartman stoku) ve çelik/panel çatı kaplamaları",
        "source": "CRRC Rated Roof Products Directory (steep-slope 3-year aged ~0,40–0,50); üretici teknik föyleri",
    },
]

PUBLIC_LARGE_TAGS = {
    "school", "hospital", "university", "college", "public", "civic", "clinic",
    "kindergarten", "government", "commercial", "industrial", "retail",
    "warehouse", "supermarket", "sports_hall", "stadium", "mosque", "transportation",
}


def load_pilot_cores() -> gpd.GeoDataFrame:
    path = os.path.join(REPO_ROOT, "pilot_mahalleler.geojson")
    gdf = gpd.read_file(path)
    cores = gdf[gdf["is_buffer"] == False].copy()  # noqa: E712
    cores = cores.to_crs("EPSG:32636").reset_index(drop=True)
    return cores


def fetch_pvgis_summer_ghi(lat: float, lon: float, mahalle_name: str) -> dict[str, Any]:
    """AB JRC PVGIS MRcalc API'den yalnızca Haziran–Ağustos yatay güneş ışınımını (kWh/m²) çeker."""
    cache_path = os.path.join(CACHE_DIR, f"pvgis_{mahalle_name.lower()}.json")
    if os.path.exists(cache_path):
        with open(cache_path, "r", encoding="utf-8") as f:
            return json.load(f)

    urls = [
        "https://re.jrc.ec.europa.eu/api/v5_3/MRcalc",
        "https://re.jrc.ec.europa.eu/api/v5_2/MRcalc",
    ]
    last_err = None
    for base_url in urls:
        try:
            params = {
                "lat": round(lat, 5),
                "lon": round(lon, 5),
                "horirrad": 1,
                "outputformat": "json",
                "raddatabase": "PVGIS-SARAH3" if "v5_3" in base_url else "PVGIS-SARAH2",
            }
            resp = requests.get(base_url, params=params, timeout=30)
            resp.raise_for_status()
            payload = resp.json()
            monthly = payload.get("outputs", {}).get("monthly", [])
            if not monthly:
                continue

            # Çok yıllı aylık ortalama (yalnızca Haziran=6, Temmuz=7, Ağustos=8)
            by_month: dict[int, list[float]] = {6: [], 7: [], 8: []}
            years = set()
            for row in monthly:
                m = int(row.get("month", 0))
                if m in by_month and "H(h)_m" in row:
                    by_month[m].append(float(row["H(h)_m"]))
                    if "year" in row:
                        years.add(int(row["year"]))

            jun = float(np.mean(by_month[6]))
            jul = float(np.mean(by_month[7]))
            aug = float(np.mean(by_month[8]))
            summer_total = jun + jul + aug

            result = {
                "source": f"EU JRC PVGIS API ({params['raddatabase']})",
                "api_url": base_url,
                "lat": round(lat, 5),
                "lon": round(lon, 5),
                "years_span": f"{min(years)}–{max(years)}" if years else "climatology",
                "june_kwh_m2": round(jun, 2),
                "july_kwh_m2": round(jul, 2),
                "august_kwh_m2": round(aug, 2),
                "summer_jja_ghi_kwh_m2": round(summer_total, 2),
            }
            with open(cache_path, "w", encoding="utf-8") as f:
                json.dump(result, f, indent=2, ensure_ascii=False)
            return result
        except Exception as e:
            last_err = e
            time.sleep(1.5)

    raise RuntimeError(f"PVGIS API error for {mahalle_name}: {last_err}")


def fetch_osm_buildings(core_poly_utm, mahalle_name: str) -> gpd.GeoDataFrame:
    """Overpass API'den gerçek OSM bina poligonlarını (way + multipolygon relation) indirir."""
    cache_path = os.path.join(CACHE_DIR, f"osm_buildings_{mahalle_name.lower()}.geojson")
    if os.path.exists(cache_path):
        return gpd.read_file(cache_path).to_crs("EPSG:32636")

    core_wgs84 = gpd.GeoSeries([core_poly_utm], crs="EPSG:32636").to_crs("EPSG:4326").iloc[0]
    minx, miny, maxx, maxy = core_wgs84.bounds
    # Küçük 0.0005 deg (~50 m) kenar payı ile sorgula, sonra tam çekirdek poligona kes
    bbox = f"{miny - 0.0005:.6f},{minx - 0.0005:.6f},{maxy + 0.0005:.6f},{maxx + 0.0005:.6f}"
    query = f"""
    [out:json][timeout:60];
    (
      way["building"]({bbox});
      relation["building"]({bbox});
    );
    out body;
    >;
    out skel qt;
    """

    data = None
    last_err = None
    for ep in OVERPASS_ENDPOINTS:
        try:
            resp = requests.post(ep, data={"data": query}, timeout=75, headers={"User-Agent": "EcoPulse-Ankara-UHI/1.0"})
            resp.raise_for_status()
            data = resp.json()
            break
        except Exception as e:
            last_err = e
            time.sleep(2)
    if data is None:
        raise RuntimeError(f"Overpass API failed for {mahalle_name}: {last_err}")

    nodes = {}
    ways = {}
    for el in data.get("elements", []):
        if el["type"] == "node":
            nodes[el["id"]] = (el["lon"], el["lat"])
        elif el["type"] == "way":
            ways[el["id"]] = el

    records = []
    seen_ids = set()

    # 1. Closed ways
    for wid, el in ways.items():
        tags = el.get("tags", {})
        if "building" not in tags:
            continue
        nds = el.get("nodes", [])
        if len(nds) < 4 or nds[0] != nds[-1]:
            continue
        coords = [nodes[n] for n in nds if n in nodes]
        if len(coords) < 4:
            continue
        poly = Polygon(coords)
        if not poly.is_valid:
            poly = poly.buffer(0)
        if poly.is_empty or poly.geom_type not in ("Polygon", "MultiPolygon"):
            continue
        seen_ids.add(f"way/{wid}")
        records.append({
            "osm_id": f"way/{wid}",
            "building": str(tags.get("building", "yes")).lower(),
            "amenity": str(tags.get("amenity", "")).lower(),
            "name": str(tags.get("name", "")),
            "roof_colour": str(tags.get("roof:colour", "")).lower(),
            "roof_material": str(tags.get("roof:material", "")).lower(),
            "geometry": poly,
        })

    # 2. Multipolygon building relations
    for el in data.get("elements", []):
        if el["type"] != "relation":
            continue
        tags = el.get("tags", {})
        if "building" not in tags:
            continue
        rid = f"rel/{el['id']}"
        if rid in seen_ids:
            continue
        outer_lines = []
        for mem in el.get("members", []):
            if mem.get("type") == "way" and mem.get("role", "outer") in ("outer", ""):
                w = ways.get(mem["ref"])
                if not w:
                    continue
                coords = [nodes[n] for n in w.get("nodes", []) if n in nodes]
                if len(coords) >= 2:
                    outer_lines.append(coords)
        if not outer_lines:
            continue
        try:
            from shapely.geometry import LineString
            polys = list(polygonize([LineString(c) for c in outer_lines]))
            if not polys:
                continue
            geom = polys[0] if len(polys) == 1 else gpd.GeoSeries(polys).unary_union
            if not geom.is_valid:
                geom = geom.buffer(0)
            if geom.is_empty:
                continue
            records.append({
                "osm_id": rid,
                "building": str(tags.get("building", "yes")).lower(),
                "amenity": str(tags.get("amenity", "")).lower(),
                "name": str(tags.get("name", "")),
                "roof_colour": str(tags.get("roof:colour", "")).lower(),
                "roof_material": str(tags.get("roof:material", "")).lower(),
                "geometry": geom,
            })
        except Exception:
            continue

    if not records:
        return gpd.GeoDataFrame(columns=["osm_id", "building", "amenity", "name", "geometry"], crs="EPSG:32636")

    gdf = gpd.GeoDataFrame(records, crs="EPSG:4326").to_crs("EPSG:32636")
    # Çekirdek mahalle sınırına kesin kesim
    gdf["geometry"] = gdf.geometry.intersection(core_poly_utm)
    gdf = gdf[~gdf.geometry.is_empty].copy()
    gdf = gdf[gdf.geometry.geom_type.isin(["Polygon", "MultiPolygon"])].copy()
    gdf = gdf.drop_duplicates(subset=["osm_id"]).reset_index(drop=True)
    gdf.to_file(cache_path, driver="GeoJSON")
    return gdf


def fetch_sentinel2_summer_albedo(cores_gdf: gpd.GeoDataFrame) -> tuple[dict[str, dict], dict]:
    """
    Microsoft Planetary Computer STAC üzerinden 2023–2026 Haziran–Ağustos bulutsuz Sentinel-2 L2A
    sahnelerinden 10 m çözünürlüklü Bonafoni & Sekertekin (2020) medyan albedo rasterı üretir.
    """
    meta_cache = os.path.join(CACHE_DIR, "s2_albedo_meta.json")
    all_cached = os.path.exists(meta_cache) and all(
        os.path.exists(os.path.join(CACHE_DIR, f"s2_albedo_{row['mahalle_name'].lower()}.npz"))
        for _, row in cores_gdf.iterrows()
    )

    if all_cached:
        with open(meta_cache, "r", encoding="utf-8") as f:
            s2_meta = json.load(f)
        rasters = {}
        for _, row in cores_gdf.iterrows():
            mname = row["mahalle_name"]
            npz = np.load(os.path.join(CACHE_DIR, f"s2_albedo_{mname.lower()}.npz"))
            rasters[mname] = {
                "albedo": npz["albedo"],
                "bounds": tuple(float(x) for x in npz["bounds"]),
                "nrows": int(npz["albedo"].shape[0]),
                "ncols": int(npz["albedo"].shape[1]),
            }
        return rasters, s2_meta

    print("Querying Planetary Computer STAC for 2023–2026 June–August Sentinel-2 L2A scenes...")
    client = Client.open(STAC_URL)
    bbox_wgs84 = [32.68, 39.87, 32.90, 39.99]

    selected_items = []
    for yr in [2023, 2024, 2025, 2026]:
        search = client.search(
            collections=["sentinel-2-l2a"],
            bbox=bbox_wgs84,
            datetime=f"{yr}-06-01/{yr}-08-31",
            query={"eo:cloud_cover": {"lt": 8.0}},
        )
        items = [it for it in search.items() if "T36TVK" in it.id]
        items.sort(key=lambda it: float(it.properties.get("eo:cloud_cover", 100.0)))
        # Her yıldan en temiz 1 yaz sahnesi (2023–2026 4 yıllık ultra-temiz medyan kompozit)
        selected_items.extend(items[:1])

    if not selected_items:
        raise RuntimeError("No clear Sentinel-2 L2A summer scenes found on Planetary Computer!")

    print(f"Selected {len(selected_items)} ultra-clear Sentinel-2 L2A scenes:", flush=True)
    for it in selected_items:
        print(f"  - {it.id} (date={str(it.datetime)[:10]}, cloud={it.properties.get('eo:cloud_cover')}%)", flush=True)

    # Mahalle başına 10 m grid hedefleri
    box_info = {}
    stacks: dict[str, list[np.ndarray]] = {}
    for _, row in cores_gdf.iterrows():
        mname = row["mahalle_name"]
        min_e, min_n, max_e, max_n = row.geometry.bounds
        min_e = np.floor(min_e / 10.0) * 10.0
        min_n = np.floor(min_n / 10.0) * 10.0
        max_e = np.ceil(max_e / 10.0) * 10.0
        max_n = np.ceil(max_n / 10.0) * 10.0
        ncols = int(round((max_e - min_e) / 10.0))
        nrows = int(round((max_n - min_n) / 10.0))
        box_info[mname] = {"bounds": (min_e, min_n, max_e, max_n), "nrows": nrows, "ncols": ncols}
        stacks[mname] = []

    def _read_single_band(args):
        bname, href = args
        resamp = Resampling.nearest if bname == "SCL" else Resampling.bilinear
        for attempt in range(1, 4):
            try:
                res = {}
                with rasterio.Env(**GDAL_ENV):
                    with rasterio.open(href) as src:
                        src_epsg = src.crs.to_epsg() if src.crs else 32636
                        tr = Transformer.from_crs("EPSG:32636", f"EPSG:{src_epsg}", always_xy=True) if src_epsg != 32636 else None
                        for mname, bi in box_info.items():
                            min_e, min_n, max_e, max_n = bi["bounds"]
                            if tr is not None:
                                xs, ys = tr.transform([min_e, max_e, min_e, max_e], [min_n, min_n, max_n, max_n])
                                w = window_from_bounds(min(xs), min(ys), max(xs), max(ys), transform=src.transform)
                            else:
                                w = window_from_bounds(min_e, min_n, max_e, max_n, transform=src.transform)
                            res[mname] = src.read(
                                1, window=w, out_shape=(bi["nrows"], bi["ncols"]), resampling=resamp
                            )
                return bname, res
            except Exception as e:
                if attempt == 3:
                    raise RuntimeError(f"Band {bname} failed: {e}") from e
                time.sleep(1.5 * attempt)

    used_scene_ids = []
    for it in selected_items:
        t0 = time.time()
        signed = planetary_computer.sign(it)
        pb_str = str(it.properties.get("s2:processing_baseline", "05.00"))
        try:
            offset = 1000.0 if float(pb_str) >= 4.0 else 0.0
        except ValueError:
            offset = 1000.0

        band_args = [(b, signed.assets[b].href) for b in ["SCL", "B02", "B03", "B04", "B08", "B11", "B12"]]
        try:
            with ThreadPoolExecutor(max_workers=7) as ex:
                band_data = dict(ex.map(_read_single_band, band_args))
        except Exception as e:
            print(f"  [WARN] Skipping scene {it.id}: {e}", flush=True)
            continue

        print(f"  [OK] {it.id} loaded 7 bands in {time.time() - t0:.1f}s", flush=True)
        used_scene_ids.append({
            "scene_id": it.id,
            "date": str(it.datetime)[:10],
            "cloud_cover_pct": round(float(it.properties.get("eo:cloud_cover", 0.0)), 2),
        })

        for mname in box_info:
            scl = band_data["SCL"][mname]
            # Bulutsuz kara/kent/bitki sınıfları: 4=Vegetation, 5=Bare/Built-up, 6=Water, 7=Unclassified(urban roofs often fall in 5 or 7)
            clear_mask = np.isin(scl, [4, 5, 7])
            albedo = np.zeros_like(scl, dtype=np.float32)
            valid = clear_mask.copy()
            for bname, weight in ALBEDO_WEIGHTS.items():
                raw = band_data[bname][mname].astype(np.float32)
                valid &= (raw > 0)
                refl = np.clip((raw - offset) / 10000.0, 0.0, 1.0)
                albedo += weight * refl
            albedo = np.where(valid & (albedo > 0.01) & (albedo < 0.95), albedo, np.nan)
            stacks[mname].append(albedo)

    rasters = {}
    for mname, bi in box_info.items():
        if not stacks[mname]:
            raise RuntimeError(f"No valid Sentinel-2 pixels for {mname}")
        med_albedo = np.nanmedian(np.stack(stacks[mname], axis=0), axis=0).astype(np.float32)
        np.savez_compressed(
            os.path.join(CACHE_DIR, f"s2_albedo_{mname.lower()}.npz"),
            albedo=med_albedo,
            bounds=np.array(bi["bounds"], dtype=np.float64),
        )
        rasters[mname] = {
            "albedo": med_albedo,
            "bounds": bi["bounds"],
            "nrows": bi["nrows"],
            "ncols": bi["ncols"],
        }

    s2_meta = {
        "collection": "COPERNICUS/S2_SR_HARMONIZED (Planetary Computer sentinel-2-l2a)",
        "resolution_m": 10,
        "formula": "Bonafoni & Sekertekin (2020): 0.2266*B2 + 0.1236*B3 + 0.1573*B4 + 0.3417*B8 + 0.1170*B11 + 0.0338*B12",
        "scl_kept_classes": [4, 5, 7],
        "scene_count": len(used_scene_ids),
        "scenes": used_scene_ids,
    }
    with open(meta_cache, "w", encoding="utf-8") as f:
        json.dump(s2_meta, f, indent=2, ensure_ascii=False)
    return rasters, s2_meta


def sample_roof_albedo(bldgs_utm: gpd.GeoDataFrame, raster_info: dict) -> gpd.GeoDataFrame:
    """
    Her bina poligonunun mevcut Sentinel-2 medyan albedosunu (-3 m iç tampon korumalı) çıkarır.
    """
    albedo = raster_info["albedo"]
    min_e, min_n, max_e, max_n = raster_info["bounds"]
    nrows, ncols = raster_info["nrows"], raster_info["ncols"]
    transform = transform_from_bounds(min_e, min_n, max_e, max_n, ncols, nrows)

    out = bldgs_utm.copy()
    out["area_m2"] = out.geometry.area
    out["is_public_or_large"] = (
        out["building"].isin(PUBLIC_LARGE_TAGS)
        | out["amenity"].isin({"school", "hospital", "clinic", "university", "college", "kindergarten", "public_building"})
        | (out["area_m2"] >= 1000.0)
    )

    # -3 m iç tampon (karışık piksel koruması)
    inner_geoms = out.geometry.buffer(-3.0)
    out["inner_area_m2"] = inner_geoms.area

    # Yalnızca ölçek uygun (>= 300 m²) veya -3 m iç alanı kalan binalar için piksel örnekle
    eligible_idx = out.index[(out["area_m2"] >= 300.0) | (out["inner_area_m2"] >= 25.0)].tolist()

    # Tek seferde ID rasterı ile hızlı vektörize zonal median
    # Önce -3 m iç tampon geometrilerini rasterize et
    inner_shapes = []
    fallback_shapes = []
    for idx in eligible_idx:
        ig = inner_geoms.loc[idx]
        if not ig.is_empty and ig.area >= 10.0:
            inner_shapes.append((ig, int(idx) + 1))
        else:
            fallback_shapes.append((out.geometry.loc[idx], int(idx) + 1))

    id_ras_inner = (
        rasterize(inner_shapes, out_shape=(nrows, ncols), transform=transform, fill=0, dtype="int32", all_touched=False)
        if inner_shapes
        else np.zeros((nrows, ncols), dtype=np.int32)
    )
    id_ras_center = (
        rasterize(inner_shapes + fallback_shapes, out_shape=(nrows, ncols), transform=transform, fill=0, dtype="int32", all_touched=True)
        if (inner_shapes + fallback_shapes)
        else np.zeros((nrows, ncols), dtype=np.int32)
    )

    # Hızlı groupby ile her bina için medyan albedo
    def _extract_medians(id_ras: np.ndarray) -> dict[int, float]:
        mask = (id_ras > 0) & np.isfinite(albedo)
        if not np.any(mask):
            return {}
        df_pix = pd.DataFrame({"bid": id_ras[mask], "val": albedo[mask]})
        meds = df_pix.groupby("bid")["val"].median()
        return {int(k) - 1: float(v) for k, v in meds.items()}

    med_inner = _extract_medians(id_ras_inner)
    med_touch = _extract_medians(id_ras_center)

    albedo_vals = np.full(len(out), np.nan, dtype=np.float64)
    sample_method = [""] * len(out)
    for idx in eligible_idx:
        if idx in med_inner:
            albedo_vals[idx] = med_inner[idx]
            sample_method[idx] = "inner_minus3m"
        elif idx in med_touch:
            albedo_vals[idx] = med_touch[idx]
            sample_method[idx] = "centroid_touched"

    out["s2_albedo_median"] = albedo_vals
    out["albedo_sample_method"] = sample_method
    return out


def main():
    print("=" * 78)
    print(" EcoPulse — %100 Gerçek Veri Tabanlı Serin Çatı (Cool Roof) Analizi")
    print("=" * 78)

    cores = load_pilot_cores()
    grid_path = os.path.join(REPO_ROOT, "04_web_panel", "data", "ankara_final_100m.geojson")
    grid_gdf = gpd.read_file(grid_path).to_crs("EPSG:32636")
    core_grid = grid_gdf[grid_gdf["is_buffer"] == 0].copy()

    with open(os.path.join(REPO_ROOT, "04_web_panel", "data", "mahalle_senaryo_ozet.json"), "r", encoding="utf-8") as f:
        ozet = json.load(f)
    ozet_by_name = {m["mahalle_name"]: m for m in ozet["mahalle_summaries"]}

    # 1. Sentinel-2 10 m yaz medyan albedo rasterları
    s2_rasters, s2_meta = fetch_sentinel2_summer_albedo(cores)

    mahalle_results = {}
    csv_rows = []
    cell_cool_roof_map = {}

    for _, crow in cores.iterrows():
        mname = crow["mahalle_name"]
        mid = int(crow["mahalle_id"])
        code = f"M0{mid}"
        ilce = crow["ilce"]
        core_poly = crow.geometry
        core_area_m2 = float(core_poly.area)

        # Centroid WGS84 for PVGIS
        c_wgs = gpd.GeoSeries([core_poly.centroid], crs="EPSG:32636").to_crs("EPSG:4326").iloc[0]
        print(f"\n[{code} {mname}] PVGIS + Overpass OSM + Sentinel-2 Albedo işleniyor...")
        pvgis = fetch_pvgis_summer_ghi(c_wgs.y, c_wgs.x, mname)
        print(f"  PVGIS Haz–Ağu GHI: {pvgis['summer_jja_ghi_kwh_m2']} kWh/m² ({pvgis['source']}, {pvgis['years_span']})")

        bldgs = fetch_osm_buildings(core_poly, mname)
        bldgs = sample_roof_albedo(bldgs, s2_rasters[mname])

        total_count = int(len(bldgs))
        total_roof_area = float(bldgs["area_m2"].sum())

        # Adım 2: Ölçek uygun çatılar (>= 300 m²)
        large = bldgs[bldgs["area_m2"] >= 300.0].copy()
        large_count = int(len(large))
        large_roof_area = float(large["area_m2"].sum())
        large_valid = large[large["s2_albedo_median"].notna()].copy()

        # Adım 3: Koyu çatılar (α_mevcut < 0.25 birincil; < 0.30 duyarlılık)
        dark_025 = large_valid[large_valid["s2_albedo_median"] < 0.25].copy()
        dark_030 = large_valid[large_valid["s2_albedo_median"] < 0.30].copy()

        # Adım 4: EcoPulse 100 m öncelik ızgarası & SHAP yapılaşma eşleştirmesi (r_ndbi >= 0.40)
        m_cells = core_grid[core_grid["mahalle_name"] == mname][
            ["cell_id", "r_ndbi", "r_ndvi", "priority_score", "pop_total", "within_300m_critical_facility", "geometry"]
        ].copy()

        # Koyu çatıların (< 0.25) 100 m hücrelerle kesişimi
        if not dark_025.empty:
            inter = gpd.overlay(
                m_cells,
                dark_025[["osm_id", "s2_albedo_median", "is_public_or_large", "geometry"]],
                how="intersection",
                keep_geom_type=False,
            )
            inter = inter[inter.geometry.geom_type.isin(["Polygon", "MultiPolygon"])].copy()
            inter["part_area_m2"] = inter.geometry.area
        else:
            inter = gpd.GeoDataFrame(columns=["cell_id", "part_area_m2", "s2_albedo_median", "r_ndbi", "pop_total"])

        # Tüm < 0.25 koyu çatılar vs SHAP yapılaşma/karma filtreli (r_ndbi >= 0.40)
        shap_inter = inter[inter["r_ndbi"] >= 0.40].copy() if not inter.empty else inter
        ndbi60_inter = inter[inter["r_ndbi"] >= 0.60].copy() if not inter.empty else inter

        dark_025_area = float(dark_025["area_m2"].sum())
        dark_030_area = float(dark_030["area_m2"].sum())
        shap_dark_area = float(shap_inter["part_area_m2"].sum()) if not shap_inter.empty else 0.0
        ndbi60_dark_area = float(ndbi60_inter["part_area_m2"].sum()) if not ndbi60_inter.empty else 0.0

        def _weighted_albedo(df_part: pd.DataFrame, area_col: str) -> float:
            if df_part.empty or df_part[area_col].sum() <= 0:
                return 0.0
            return float(np.average(df_part["s2_albedo_median"], weights=df_part[area_col]))

        mean_albedo_large = _weighted_albedo(large_valid, "area_m2")
        mean_albedo_dark_025 = _weighted_albedo(dark_025, "area_m2")
        mean_albedo_dark_030 = _weighted_albedo(dark_030, "area_m2")
        mean_albedo_shap_025 = _weighted_albedo(shap_inter, "part_area_m2") if not shap_inter.empty else mean_albedo_dark_025

        # Hücre bazlı serin çatı metrikleri (harita & 100 m hücre seçimi için)
        matched_shap_cells = set()
        if not inter.empty:
            for cid, grp in inter.groupby("cell_id"):
                a_cell = float(grp["part_area_m2"].sum())
                alb_cell = float(np.average(grp["s2_albedo_median"], weights=grp["part_area_m2"]))
                r_ndbi_val = float(grp["r_ndbi"].iloc[0])
                is_shap_elig = r_ndbi_val >= 0.40
                if is_shap_elig:
                    matched_shap_cells.add(cid)
                cell_cool_roof_map[cid] = {
                    "dark_roof_area_m2": round(a_cell, 1),
                    "dark_roof_frac": round(min(a_cell / 10000.0, 1.0), 4),
                    "mean_roof_albedo": round(alb_cell, 3),
                    "shap_eligible": bool(is_shap_elig),
                }

        reached_pop_all_dark = float(m_cells[m_cells["cell_id"].isin(inter["cell_id"].unique())]["pop_total"].sum()) if not inter.empty else 0.0
        reached_pop_shap_dark = float(m_cells[m_cells["cell_id"].isin(matched_shap_cells)]["pop_total"].sum()) if matched_shap_cells else 0.0
        public_large_dark_count = int(dark_025["is_public_or_large"].sum())
        public_large_dark_area = float(dark_025.loc[dark_025["is_public_or_large"], "area_m2"].sum())

        m_ozet = ozet_by_name.get(mname, {})
        fac = m_ozet.get("critical_facilities_300m", {"okul": 0, "saglik": 0})
        core_cells_n = int(len(m_cells))
        total_core_grid_m2 = core_cells_n * 10000.0

        print(
            f"  OSM Toplam: {total_count} bina ({total_roof_area:,.0f} m², %{total_roof_area/total_core_grid_m2*100:.1f}) -> "
            f">=300 m²: {large_count} bina ({large_roof_area:,.0f} m², ort α={mean_albedo_large:.3f}) -> "
            f"Koyu (α<0.25): {len(dark_025)} bina ({dark_025_area:,.0f} m², ort α={mean_albedo_dark_025:.3f}) -> "
            f"SHAP (r_NDBI>=40%): {shap_dark_area:,.0f} m² ({len(matched_shap_cells)} hücre)"
        )

        # Örnek malzeme (elastomeric_white, α_aged=0.70) ile özet MWh kontrolü
        ghi = pvgis["summer_jja_ghi_kwh_m2"]
        ex_delta_a = max(0.0, 0.70 - mean_albedo_dark_025)
        ex_mwh_all = (ghi * ex_delta_a * dark_025_area) / 1000.0
        ex_mwh_shap = (ghi * max(0.0, 0.70 - mean_albedo_shap_025) * shap_dark_area) / 1000.0

        res = {
            "code": code,
            "mahalle_id": mid,
            "mahalle_name": mname,
            "ilce": ilce,
            "core_cells": core_cells_n,
            "core_area_m2": round(total_core_grid_m2, 1),
            "pvgis": pvgis,
            "critical_facilities_300m": fac,
            "funnel": {
                "total_buildings_count": total_count,
                "total_roof_area_m2": round(total_roof_area, 1),
                "total_roof_share_pct": round((total_roof_area / total_core_grid_m2) * 100.0, 1),
                "scale_eligible_min_m2": 300,
                "scale_eligible_count": large_count,
                "scale_eligible_area_m2": round(large_roof_area, 1),
                "scale_eligible_mean_albedo": round(mean_albedo_large, 3),
                "dark_threshold_025": {
                    "threshold": 0.25,
                    "count": int(len(dark_025)),
                    "area_m2": round(dark_025_area, 1),
                    "core_share_pct": round((dark_025_area / total_core_grid_m2) * 100.0, 2),
                    "mean_albedo": round(mean_albedo_dark_025, 3),
                    "public_or_large_count": public_large_dark_count,
                    "public_or_large_area_m2": round(public_large_dark_area, 1),
                    "reached_pop": int(round(reached_pop_all_dark)),
                    "shap_r_ndbi_40_area_m2": round(shap_dark_area, 1),
                    "shap_r_ndbi_40_share_pct": round((shap_dark_area / total_core_grid_m2) * 100.0, 2),
                    "shap_r_ndbi_40_mean_albedo": round(mean_albedo_shap_025, 3),
                    "shap_r_ndbi_40_cells": int(len(matched_shap_cells)),
                    "shap_r_ndbi_40_reached_pop": int(round(reached_pop_shap_dark)),
                    "shap_r_ndbi_60_area_m2": round(ndbi60_dark_area, 1),
                },
                "dark_threshold_030": {
                    "threshold": 0.30,
                    "count": int(len(dark_030)),
                    "area_m2": round(dark_030_area, 1),
                    "core_share_pct": round((dark_030_area / total_core_grid_m2) * 100.0, 2),
                    "mean_albedo": round(mean_albedo_dark_030, 3),
                },
            },
            "existing_osm_audit": {
                "existing_panel_building_area_m2": m_ozet.get("suitability_areas_m2", {}).get("building_area_m2", 0.0),
                "existing_panel_road_parking_m2": m_ozet.get("suitability_areas_m2", {}).get("road_parking_area_m2", 0.0),
                "existing_panel_combined_cool_m2": round(
                    float(m_ozet.get("suitability_areas_m2", {}).get("building_area_m2", 0.0))
                    + float(m_ozet.get("suitability_areas_m2", {}).get("road_parking_area_m2", 0.0)),
                    1,
                ),
            },
        }
        mahalle_results[code] = res

        csv_rows.append({
            "mahalle_kodu": code,
            "mahalle_adi": mname,
            "ilce": ilce,
            "cekirdek_alan_m2": int(total_core_grid_m2),
            "osm_toplam_bina_sayisi": total_count,
            "osm_toplam_cati_alani_m2": round(total_roof_area, 1),
            "olcek_uygun_300m2_bina_sayisi": large_count,
            "olcek_uygun_300m2_cati_alani_m2": round(large_roof_area, 1),
            "s2_ort_albedo_300m2": round(mean_albedo_large, 3),
            "koyu_cati_025_bina_sayisi": int(len(dark_025)),
            "koyu_cati_025_alani_m2": round(dark_025_area, 1),
            "koyu_cati_025_ort_albedo": round(mean_albedo_dark_025, 3),
            "shap_uygun_koyu_cati_025_m2": round(shap_dark_area, 1),
            "shap_uygun_hucre_sayisi": int(len(matched_shap_cells)),
            "koyu_cati_030_alani_m2": round(dark_030_area, 1),
            "pvgis_haz_agu_ghi_kwh_m2": pvgis["summer_jja_ghi_kwh_m2"],
            "elastomerik_yansitilan_enerji_tum_koyu_mwh": round(ex_mwh_all, 1),
            "elastomerik_yansitilan_enerji_shap_koyu_mwh": round(ex_mwh_shap, 1),
            "erisilen_nufus_koyu_cati": int(round(reached_pop_all_dark)),
            "erisilen_nufus_shap_koyu_cati": int(round(reached_pop_shap_dark)),
            "okul_300m": fac.get("okul", 0),
            "saglik_300m": fac.get("saglik", 0),
        })

    output_payload = {
        "project": "EcoPulse — %100 Gerçek Veri Tabanlı Serin Çatı (Cool Roof) Analizi",
        "zero_synthetic_data": True,
        "crs": "EPSG:32636 (WGS 84 / UTM Zone 36N — Metrik)",
        "methodology": {
            "building_source": "OpenStreetMap Overpass API (çekirdek poligona EPSG:32636 kesimli bina ayak izleri)",
            "mixed_pixel_guard": "≥ 300 m² ölçek filtresi + -3 m iç tampon (negative buffer) üzerinden 10 m Sentinel-2 piksel örneklemesi",
            "albedo_source": s2_meta,
            "ghi_note": "AB JRC PVGIS API üzerinden yalnızca Haziran–Ağustos (JJA) toplam yatay güneş ışınımı; kış ısıtma yükü yan etkisi nedeniyle yıllık toplam kullanılmaz.",
            "energy_formula": "ΔE_yaz (MWh) = (GHI_Haz-Ağu × max(0, α_hedef_aged − α_mevcut) × A_uygun) / 1000",
            "energy_disclaimer": "Yaz boyunca yüzey tarafından emilmeyip geri yansıtılan güneş enerjisidir; kesin klima elektrik tasarrufu değildir.",
            "lst_disclaimer": "Literatür tabanlı ön değerlendirme aralığıdır; kesin °C düşüşü veya 3B hava sıcaklığı (CFD) simülasyonu değildir.",
            "osm_completeness_note": "OSM Türkiye konut stokunda binaların çoğu building=yes etiketlidir; yapı ayrımı 'kamu/büyük yapı vs. diğer' olarak sadeleştirilmiştir. Pilot dışı genişlemede Overture Maps / Microsoft Building Footprints ile tamamlayıcı kontrol önerilir.",
        },
        "materials": CRRC_MATERIALS,
        "by_code": mahalle_results,
        "cell_dark_roof_025": cell_cool_roof_map,
    }

    out_json = os.path.join(REPO_ROOT, "04_web_panel", "data", "cool_roof_analysis.json")
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(output_payload, f, indent=2, ensure_ascii=False)

    out_csv = os.path.join(REPO_ROOT, "real_data", "ankara_serin_cati_envanteri.csv")
    pd.DataFrame(csv_rows).to_csv(out_csv, index=False, encoding="utf-8-sig")

    print("\n" + "=" * 78)
    print(f"Kaydedildi: {out_json} ({os.path.getsize(out_json)/1024:.1f} KB)")
    print(f"Kaydedildi: {out_csv}")
    print("=" * 78)


if __name__ == "__main__":
    main()
