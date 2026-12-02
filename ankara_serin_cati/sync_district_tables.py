"""
EcoPulse — Eksik OSM İlçelerini (WorldCover Yoğunluk Merkeziyle) Tamamlama,
9 Merkez İlçe Özeti ve PVGIS-SARAH3 Geri Yansıtılan Yaz Enerjisi (MWh) Senkronizasyonu
"""

from __future__ import annotations

import json
import math
import os
import time
from datetime import datetime, timezone
from typing import Any

import numpy as np
import pandas as pd
import requests

OVERPASS_ENDPOINTS = [
    "https://lz4.overpass-api.de/api/interpreter",
    "https://z.overpass-api.de/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
]

USER_AGENT = "EcoPulse-Ankara-CoolRoof/1.0"
CENTRAL_9_DISTRICTS = [
    "Çankaya", "Yenimahalle", "Etimesgut", "Sincan", "Gölbaşı",
    "Mamak", "Keçiören", "Altındağ", "Pursaklar",
]

TARGET_COOL_ROOF_ALBEDO = 0.70
COOL_ROOF_COST_TL_PER_M2 = 450.0  # CRRC Elastomerik beyaz boya (build_real_cool_roof_data.py uyumlu)
SURFACE_COOLING_MIN_C = 7.0
SURFACE_COOLING_MAX_C = 12.0
AIR_TEMP_RESPONSE_RATIO = 0.22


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
    if len(coords) < 3:
        return 0.0
    lat0, lon0 = coords[0]["lat"], coords[0]["lon"]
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
    dlat = (half_km * 1000.0) / 110574.0
    dlon = (half_km * 1000.0) / (111320.0 * math.cos(math.radians(lat)))
    return (round(lat - dlat, 6), round(lon - dlon, 6), round(lat + dlat, 6), round(lon + dlon, 6))


def classify_building_tag(btype: str, tags: dict[str, Any]) -> str:
    b = (btype or "yes").lower()
    amenity = str(tags.get("amenity", "")).lower()
    if b in ("school", "university", "college", "kindergarten", "hospital", "clinic", "public", "civic", "government") or amenity in ("school", "hospital", "clinic", "university"):
        return "kamu_egitim_saglik"
    if b in ("industrial", "warehouse", "commercial", "retail", "supermarket", "hangar", "manufacture", "office"):
        return "ticari_sanayi"
    if b in ("apartments", "residential", "house", "detached", "semidetached_house", "terrace", "dormitory"):
        return "konut"
    return "diger"


def query_osm_urban_core(name: str, lat: float, lon: float, half_km: float = 0.4) -> dict[str, Any] | None:
    sample_area_m2 = (half_km * 2000.0) ** 2
    s, w, n, e = make_sample_bbox(lat, lon, half_km=half_km)
    query = f"""[out:json][timeout:45];
way["building"]({s},{w},{n},{e});
out tags geom;"""

    elements = None
    for ep in OVERPASS_ENDPOINTS:
        try:
            r = requests.post(ep, data={"data": query}, headers={"User-Agent": USER_AGENT}, timeout=50)
            if r.status_code == 200:
                elements = r.json().get("elements", [])
                break
            else:
                print(f"    {ep} HTTP {r.status_code}")
        except Exception as exc:
            print(f"    {ep} hata: {type(exc).__name__}")
        time.sleep(1.0)

    if elements is None:
        return None

    total_area = 0.0
    cat_areas = {"konut": 0.0, "ticari_sanayi": 0.0, "kamu_egitim_saglik": 0.0, "diger": 0.0}
    cat_counts = {"konut": 0, "ticari_sanayi": 0, "kamu_egitim_saglik": 0, "diger": 0}
    flat_roof_count = 0
    roof_tagged_count = 0
    levels_list = []
    large_roofs_area = 0.0

    for el in elements:
        area = polygon_area_m2(el.get("geometry", []))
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
    return {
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
        "sample_lat": lat,
        "sample_lon": lon,
    }


def fetch_pvgis_sarah3_point(lat: float, lon: float) -> dict[str, Any]:
    r = requests.get(
        "https://re.jrc.ec.europa.eu/api/v5_3/MRcalc",
        params={"lat": round(lat, 5), "lon": round(lon, 5), "horirrad": 1, "outputformat": "json", "raddatabase": "PVGIS-SARAH3"},
        timeout=30,
    )
    r.raise_for_status()
    monthly = r.json()["outputs"]["monthly"]
    by_m = {6: [], 7: [], 8: []}
    for m in monthly:
        mo = int(m.get("month", 0))
        if mo in by_m and "H(h)_m" in m:
            by_m[mo].append(float(m["H(h)_m"]))
    jja = sum(float(np.mean(v)) for v in by_m.values())
    return {
        "source": "PVGIS-SARAH3",
        "pvgis_haz_agu_ghi_kwh_m2": round(jja, 2),
        "summer_daytime_wm2": round((jja * 1000.0) / (92.0 * 13.5), 1),
    }


def main() -> None:
    out_dir = "ankara_serin_cati"
    cache_dir = os.path.join(out_dir, ".cache")

    osm_cache_path = os.path.join(cache_dir, "2_osm_roofs.json")
    osm_data = load_json(osm_cache_path, {})
    peaks = load_json(os.path.join(cache_dir, "worldcover_urban_peaks.json"), {})
    pvgis_sarah3 = load_json(os.path.join(cache_dir, "pvgis_sarah3_25.json"), {})
    s2_data = load_json(os.path.join(cache_dir, "4_s2_albedo.json"), {})
    districts_cache = load_json(os.path.join(cache_dir, "1_districts.json"), {})

    # 1. Eksik / düşük OSM ilçelerini (Kalecik, Elmadağ, Şereflikoçhisar, Ayaş, Kızılcahamam, Beypazarı) gerçek ilçe kent merkeziyle tamamla
    low_osm_districts = ["Kalecik", "Elmadağ", "Şereflikoçhisar", "Ayaş", "Kızılcahamam", "Beypazarı"]
    print("=== 1/3: EKSİK OSM İLÇELERİNİN KENT MERKEZİNDEN TAMAMLANMASI ===")
    for dname in low_osm_districts:
        old_cnt = osm_data.get(dname, {}).get("osm_building_count_sample", 0)
        pk = peaks.get(dname)
        if not pk:
            continue
        print(f"  {dname}: mevcut={old_cnt} bina -> WorldCover kent merkezi ({pk['lat']}, {pk['lon']}, %{pk['peak_built_pct']}) sorgulanıyor...")
        res = query_osm_urban_core(dname, pk["lat"], pk["lon"], half_km=0.4)
        if res and res["osm_building_count_sample"] > old_cnt:
            print(f"    -> GÜNCELLENDİ: {res['osm_building_count_sample']} bina, {res['osm_roof_area_m2_sample']} m² çatı alanı (%{res['roof_coverage_pct']})")
            osm_data[dname] = res
            save_json(osm_cache_path, osm_data)
            if dname in districts_cache:
                districts_cache[dname]["lat"] = pk["lat"]
                districts_cache[dname]["lon"] = pk["lon"]
                save_json(os.path.join(cache_dir, "1_districts.json"), districts_cache)
        else:
            print(f"    -> Mevcut korundu ({old_cnt} bina; yeni={res['osm_building_count_sample'] if res else 'None'})")
        time.sleep(1.0)

    # 2. 4 Pilot mahalle için de PVGIS-SARAH3 cache'le
    pilot_zones = [
        {"zone_id": "PILOT_01", "name": "Demetevler (Pilot)", "district": "Yenimahalle", "lat": 39.9675, "lon": 32.7985, "is_pilot": True},
        {"zone_id": "PILOT_02", "name": "Cebeci (Pilot)", "district": "Çankaya", "lat": 39.9320, "lon": 32.8765, "is_pilot": True},
        {"zone_id": "PILOT_03", "name": "Yenibatı (Pilot)", "district": "Yenimahalle", "lat": 39.9645, "lon": 32.7160, "is_pilot": True},
        {"zone_id": "PILOT_04", "name": "Koru (Pilot)", "district": "Çankaya", "lat": 39.8810, "lon": 32.6980, "is_pilot": True},
    ]
    for pz in pilot_zones:
        if pz["name"] not in pvgis_sarah3:
            pvgis_sarah3[pz["name"]] = fetch_pvgis_sarah3_point(pz["lat"], pz["lon"])
            save_json(os.path.join(cache_dir, "pvgis_sarah3_25.json"), pvgis_sarah3)

    # Tam ilçe tam-alan özetini de oku (25 ilçe)
    full_dist_df = pd.read_csv(os.path.join(out_dir, "ankara_tum_il_25_ilce_tam_ozet.csv"))
    full_dist_map = full_dist_df.set_index("district").to_dict(orient="index")

    # 3. Güncellenmiş 25 İlçe + 4 Pilot (ankara_serin_cati_ilce_ozeti.csv & JSON)
    print("\n=== 2/3: İLÇE TABLOSUNA PVGIS-SARAH3 & YANSITILAN YAZ ENERJİSİ (MWh) EKLENİYOR ===")
    rows = []
    sorted_districts = sorted(districts_cache.keys())
    zones = []
    for idx, dname in enumerate(sorted_districts, start=1):
        drec = districts_cache[dname]
        zones.append({
            "zone_id": f"ILCE_{idx:02d}",
            "name": dname,
            "district": dname,
            "is_pilot": False,
            "lat": drec["lat"],
            "lon": drec["lon"],
        })
    zones.extend(pilot_zones)

    for z in zones:
        name = z["name"]
        dname = z["district"]
        osm = osm_data.get(name, {})
        s2 = s2_data.get(name, {})
        pv = pvgis_sarah3.get(name) or pvgis_sarah3.get(dname, {})
        fd = full_dist_map.get(dname, {})

        # Albedo: tam ilçe WorldCover ağırlıklı albedo varsa ilçe için tercih et, yoksa S2 örneklem albedosu
        cur_albedo = fd.get("weighted_built_albedo") if (not z["is_pilot"] and fd.get("weighted_built_albedo") is not None) else s2.get("s2_built_surface_albedo", 0.20)
        dark_share = s2.get("s2_dark_built_share_pct", 70.0)
        delta_alpha = max(0.0, round(TARGET_COOL_ROOF_ALBEDO - float(cur_albedo), 4))

        roof_area_sample = osm.get("osm_roof_area_m2_sample", 0.0)
        suitability_ratio = min(1.0, max(0.35, (dark_share / 100.0) * 0.85 + 0.25))
        suitable_roof_m2 = round(roof_area_sample * suitability_ratio, 1)

        jja_ghi = float(pv.get("pvgis_haz_agu_ghi_kwh_m2", 665.0))
        summer_wm2 = float(pv.get("summer_daytime_wm2", 535.0))

        # 4 pilot mahalleyle birebir aynı formül: (GHI_Haz-Ağu * Δα * A_uygun) / 1000
        reflected_mwh_sample = round((jja_ghi * delta_alpha * suitable_roof_m2) / 1000.0, 2)
        reflected_wm2 = round(delta_alpha * summer_wm2, 1)

        albedo_scale = min(1.2, delta_alpha / 0.50)
        est_surface_cool_c = round(((SURFACE_COOLING_MIN_C + SURFACE_COOLING_MAX_C) / 2.0) * albedo_scale, 2)
        roof_cover_pct = osm.get("roof_coverage_pct", 0.0) * suitability_ratio
        est_lst_drop_c = round((roof_cover_pct / 100.0) * est_surface_cool_c, 2)
        est_air_drop_c = round(est_lst_drop_c * AIR_TEMP_RESPONSE_RATIO, 3)

        rows.append({
            "zone_id": z["zone_id"],
            "name": name,
            "district": dname,
            "is_pilot_zone": z["is_pilot"],
            "is_central_9_district": dname in CENTRAL_9_DISTRICTS,
            "lat": round(float(z["lat"]), 6),
            "lon": round(float(z["lon"]), 6),
            # Tam ilçe WorldCover & MWh (ilçe bazlı)
            "full_district_area_km2": fd.get("covered_area_km2"),
            "full_district_wc_built_km2": fd.get("worldcover_built_area_km2"),
            "full_district_suitable_roof_km2": fd.get("suitable_cool_roof_area_km2"),
            "full_district_yansitilan_yaz_enerjisi_mwh": fd.get("elastomerik_yansitilan_yaz_enerjisi_mwh"),
            # 800x800m Kentsel Çekirdek OSM Çatı Verisi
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
            # Sentinel-2 + PVGIS-SARAH3 + CRRC Çıktıları
            "s2_scene_id": s2.get("s2_scene_id"),
            "s2_built_surface_albedo": round(float(cur_albedo), 4),
            "s2_dark_built_share_pct": dark_share,
            "pvgis_haz_agu_ghi_kwh_m2": round(jja_ghi, 2),
            "pvgis_summer_daytime_wm2": summer_wm2,
            "target_cool_roof_albedo": TARGET_COOL_ROOF_ALBEDO,
            "delta_albedo_potential": delta_alpha,
            "suitable_roof_area_m2_sample": suitable_roof_m2,
            "elastomerik_yansitilan_yaz_enerjisi_mwh": reflected_mwh_sample,
            "reflected_solar_power_wm2": reflected_wm2,
            "est_roof_surface_cooling_c": est_surface_cool_c,
            "est_urban_core_lst_drop_c": est_lst_drop_c,
            "est_air_temp_drop_c": est_air_drop_c,
            "unit_cost_tl_per_m2": COOL_ROOF_COST_TL_PER_M2,
            "est_capex_sample_tl": round(suitable_roof_m2 * COOL_ROOF_COST_TL_PER_M2, 0),
        })

    df = pd.DataFrame(rows)
    csv_path = os.path.join(out_dir, "ankara_serin_cati_ilce_ozeti.csv")
    df.to_csv(csv_path, index=False, encoding="utf-8-sig")

    json_payload = {
        "metadata": {
            "project": "EcoPulse — Ankara Serin Çatı Veri Seti (Standartlaştırılmış)",
            "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "alignment": "4 Pilot Mahalle modülü (build_real_cool_roof_data.py) ile aynı PVGIS-SARAH3 Haz–Ağu ve CRRC α=0.70 enerji formülü",
            "energy_formula": "ΔE_yaz (MWh) = (pvgis_haz_agu_ghi_kwh_m2 × max(0, 0.70 − α_mevcut) × A_uygun) / 1000",
        },
        "records": rows,
    }
    save_json(os.path.join(out_dir, "ankara_serin_cati_verisi.json"), json_payload)

    # 4. 9 Merkez Kentsel İlçe Temiz Özeti
    print("\n=== 3/3: 9 MERKEZ KENTSEL İLÇE ÖZETİ OLUŞTURULUYOR ===")
    c9_rows = []
    for dname in CENTRAL_9_DISTRICTS:
        fd = full_dist_map[dname]
        osm = osm_data.get(dname, {})
        c9_rows.append({
            "ilce": dname,
            "toplam_ilce_alani_km2": fd["covered_area_km2"],
            "worldcover_sinif50_yapilasmis_alan_km2": fd["worldcover_built_area_km2"],
            "worldcover_yapilasmis_oran_pct": fd["worldcover_built_share_pct"],
            "tahmini_toplam_cati_alani_km2": fd["est_total_roof_area_km2"],
            "uygun_koyu_cati_alani_km2": fd["suitable_cool_roof_area_km2"],
            "s2_bonafoni_ort_albedo": fd["weighted_built_albedo"],
            "koyu_yuzey_025_orani_pct": fd["mean_koyu_yuzey_025_pct"],
            "pvgis_sarah3_haz_agu_ghi_kwh_m2": fd["pvgis_haz_agu_ghi_kwh_m2"],
            "delta_albedo_hedef_070": fd["mean_delta_albedo"],
            "elastomerik_yansitilan_yaz_enerjisi_mwh": fd["elastomerik_yansitilan_yaz_enerjisi_mwh"],
            "kentsel_cekirdek_lst_soguma_potansiyeli_c": fd["est_urban_core_lst_drop_c"],
            "osm_800m_cekirdek_bina_sayisi": osm.get("osm_building_count_sample", 0),
            "osm_800m_cekirdek_cati_alani_m2": osm.get("osm_roof_area_m2_sample", 0.0),
            "osm_800m_cati_ortu_orani_pct": osm.get("roof_coverage_pct", 0.0),
            "tahmini_tam_kapex_milyon_tl": fd["est_full_capex_million_tl"],
        })
    df_c9 = pd.DataFrame(c9_rows)
    c9_path = os.path.join(out_dir, "ankara_9_merkez_ilce_ozeti.csv")
    df_c9.to_csv(c9_path, index=False, encoding="utf-8-sig")

    print("\n=== ÖZET KONTROL ===")
    print("9 Merkez İlçe:")
    print(df_c9[["ilce", "worldcover_sinif50_yapilasmis_alan_km2", "uygun_koyu_cati_alani_km2", "s2_bonafoni_ort_albedo", "pvgis_sarah3_haz_agu_ghi_kwh_m2", "elastomerik_yansitilan_yaz_enerjisi_mwh"]].to_string(index=False))
    print("\nGüncellenen Düşük OSM İlçeleri:")
    print(df[df["name"].isin(low_osm_districts)][["name", "osm_building_count_sample", "osm_roof_area_m2_sample", "roof_coverage_pct", "elastomerik_yansitilan_yaz_enerjisi_mwh"]].to_string(index=False))


if __name__ == "__main__":
    main()
