"""
EcoPulse Modül 3 & 4 — Görev 2, 3, 4 ve 5:
- Görev 2: Isı Tehlikesi (H), Maruziyet (E), Hassasiyet (V) normalizasyonu,
           Öncelik Puanı = 0.40 H + 0.35 E + 0.25 V ve ±0.10 Duyarlılık Analizi
- Görev 3: OSM Kritik Tesisler (Okul & Sağlık) ve yüksek öncelikli hücrelerin
           300 m çevresine "Kritik Tesis Yakınlığı Etiketi" (puana karıştırılmadan)
- Görev 4: SHAP Müdahale Matrisi (r_NDVI / r_NDBI kuralları)
- Görev 5: OSM Bina, Yol/Otopark, Kamusal Açık Alan ön uygunluk alanları (m2) ve
           deterministik parametrik maliyet / yıllık sulama / birim bütçe başına erişilen nüfus
"""

import os
import json
import numpy as np
import pandas as pd
import geopandas as gpd
from scipy.stats import spearmanr

from src.modul3_config import Modul34Config


def _minmax_norm(series: pd.Series) -> pd.Series:
    s = series.astype(float)
    s_min, s_max = s.min(), s.max()
    if s_max - s_min < 1e-12:
        return pd.Series(np.zeros(len(s)), index=s.index)
    return (s - s_min) / (s_max - s_min)


def compute_priority_and_sensitivity(gdf: gpd.GeoDataFrame, config: Modul34Config) -> tuple[gpd.GeoDataFrame, pd.DataFrame]:
    """
    Görev 2: H, E, V bileşenlerini [0, 1] aralığına normalize eder,
    Öncelik Puanı = 0.40 H + 0.35 E + 0.25 V hesaplar ve
    ±0.10 ağırlık değişimleriyle mahalle sıralama kararlılığını test eder.
    """
    out = gdf.copy()
    out["H_heat"] = _minmax_norm(out["lst_pred_100m"]).round(4)
    out["E_exposure"] = _minmax_norm(out["pop_total"]).round(4)
    # Rapor Bölüm 6.2: V_i = 0.5 * norm(hassas_yaş_oranı) + 0.5 * (1 - NDVI_norm)
    vuln_share_col = "vulnerable_share" if "vulnerable_share" in out.columns else "vuln_0_14_65plus_ratio"
    ndvi_col = "ndvi_100m" if "ndvi_100m" in out.columns else "ndvi"
    out["V_vulnerability"] = (
        0.5 * _minmax_norm(out[vuln_share_col]) + 0.5 * (1.0 - _minmax_norm(out[ndvi_col]))
    ).round(4)

    out["priority_score"] = (
        config.w_H * out["H_heat"]
        + config.w_E * out["E_exposure"]
        + config.w_V * out["V_vulnerability"]
    ).round(4)

    # Çekirdek hücreler üzerinden baz mahalle sıralaması
    core = out[out["is_buffer"] == 0].copy()
    base_mahalle = core.groupby(["mahalle_id", "mahalle_name"])["priority_score"].mean().reset_index()
    base_mahalle = base_mahalle.sort_values("priority_score", ascending=False).reset_index(drop=True)
    base_mahalle["rank"] = base_mahalle.index + 1
    base_ranks = base_mahalle.set_index("mahalle_id")["rank"]
    base_top1 = base_mahalle.iloc[0]["mahalle_name"]

    # Duyarlılık senaryoları: her ağırlığı ±0.10 değiştir, kalan 1-w'yi diğer iki ağırlığa orantılı dağıt
    scenarios = [
        ("Baz (0.40 / 0.35 / 0.25)", 0.40, 0.35, 0.25),
    ]
    base_w = {"H": 0.40, "E": 0.35, "V": 0.25}
    for key in ["H", "E", "V"]:
        for delta in [+0.10, -0.10]:
            w_new = round(base_w[key] + delta, 4)
            rem = 1.0 - w_new
            others = [k for k in ["H", "E", "V"] if k != key]
            other_sum = sum(base_w[k] for k in others)
            w_dict = {key: w_new}
            for ok in others:
                w_dict[ok] = round(rem * (base_w[ok] / other_sum), 4)
            label = f"{key} {'+0.10' if delta > 0 else '-0.10'} ({w_dict['H']:.2f}/{w_dict['E']:.2f}/{w_dict['V']:.2f})"
            scenarios.append((label, w_dict["H"], w_dict["E"], w_dict["V"]))

    sens_rows = []
    for label, wh, we, wv in scenarios:
        scores = wh * core["H_heat"] + we * core["E_exposure"] + wv * core["V_vulnerability"]
        tmp = core[["mahalle_id", "mahalle_name"]].copy()
        tmp["s"] = scores
        m_grp = tmp.groupby(["mahalle_id", "mahalle_name"])["s"].mean().reset_index()
        m_grp = m_grp.sort_values("s", ascending=False).reset_index(drop=True)
        m_grp["rank"] = m_grp.index + 1

        cur_ranks = m_grp.set_index("mahalle_id")["rank"].reindex(base_ranks.index)
        rho, _ = spearmanr(base_ranks.values, cur_ranks.values)
        ranking_str = " > ".join(
            f"{r['mahalle_name']} ({r['s']:.4f})" for _, r in m_grp.iterrows()
        )
        sens_rows.append({
            "scenario": label,
            "w_H": wh,
            "w_E": we,
            "w_V": wv,
            "top1_mahalle": m_grp.iloc[0]["mahalle_name"],
            "top1_stable": bool(m_grp.iloc[0]["mahalle_name"] == base_top1),
            "spearman_rho": round(float(rho), 4),
            "full_ranking": ranking_str,
        })

    sens_df = pd.DataFrame(sens_rows)
    return out, sens_df


def tag_critical_facilities(gdf: gpd.GeoDataFrame, config: Modul34Config) -> tuple[gpd.GeoDataFrame, dict]:
    """
    Görev 3: OSM okul ve sağlık tesislerini yükler; demografik/öncelik puanına karıştırmadan
    yüksek öncelikli hücrelerin 300 m çevresine "Kritik Tesis Yakınlığı Etiketi" ekler.
    """
    out = gdf.copy()
    schools_path = os.path.join(config.osm_dir, "osm_schools.geojson")
    health_path = os.path.join(config.osm_dir, "osm_health.geojson")

    fac_frames = []
    school_count = 0
    health_count = 0
    if os.path.exists(schools_path):
        sg = gpd.read_file(schools_path).to_crs(config.metric_crs)
        sg["facility_category"] = "Okul / Eğitim"
        school_count = len(sg)
        fac_frames.append(sg[["name", "facility_category", "geometry"]])
    if os.path.exists(health_path):
        hg = gpd.read_file(health_path).to_crs(config.metric_crs)
        hg["facility_category"] = "Sağlık Tesisi"
        health_count = len(hg)
        fac_frames.append(hg[["name", "facility_category", "geometry"]])

    if not fac_frames:
        out["nearest_critical_facility_m"] = np.nan
        out["nearest_facility_category"] = "Yok"
        out["nearest_facility_name"] = ""
        out["is_high_priority"] = False
        out["critical_facility_proximity_label"] = "Tesis Bulunamadı"
        return out, {"schools": 0, "health": 0}

    fac_gdf = gpd.GeoDataFrame(pd.concat(fac_frames, ignore_index=True), crs=config.metric_crs)
    fac_gdf["name"] = fac_gdf["name"].fillna("İsimsiz Tesis")

    # Hücre merkezleri ile en yakın tesis mesafesi (EPSG:32636 metre)
    centroids = gpd.GeoDataFrame(
        out[["cell_id"]].copy(),
        geometry=out.geometry.centroid,
        crs=config.metric_crs,
    )
    joined = gpd.sjoin_nearest(
        centroids,
        fac_gdf,
        how="left",
        distance_col="nearest_critical_facility_m",
    )
    # Birden fazla eşit mesafeli tesis varsa ilkini al
    joined = joined.drop_duplicates(subset=["cell_id"], keep="first")

    out = out.merge(
        joined[["cell_id", "nearest_critical_facility_m", "facility_category", "name"]].rename(
            columns={
                "facility_category": "nearest_facility_category",
                "name": "nearest_facility_name",
            }
        ),
        on="cell_id",
        how="left",
    )
    out["nearest_critical_facility_m"] = out["nearest_critical_facility_m"].round(1)

    q75 = float(out["priority_score"].quantile(config.high_priority_quantile))
    out["is_high_priority"] = out["priority_score"] >= q75
    out["within_300m_critical_facility"] = out["nearest_critical_facility_m"] <= config.critical_buffer_m

    # Yüksek öncelikli hücrelerin 300 m çevresi etiketi (puana karıştırılmaz)
    out["critical_facility_proximity_label"] = np.where(
        out["is_high_priority"] & out["within_300m_critical_facility"],
        "Kritik Tesis Yakınlığı (Yüksek Öncelik + ≤300m)",
        np.where(
            out["within_300m_critical_facility"],
            "Tesis Yakını (≤300m)",
            "Standart",
        ),
    )

    stats = {
        "schools_count": school_count,
        "health_count": health_count,
        "total_facilities": len(fac_gdf),
        "high_priority_threshold_q75": round(q75, 4),
        "high_priority_cells": int(out["is_high_priority"].sum()),
        "high_priority_within_300m_count": int(
            (out["is_high_priority"] & out["within_300m_critical_facility"]).sum()
        ),
    }
    return out, stats


def apply_shap_intervention_matrix(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """
    Görev 4: 2. kişiden gelen r_NDVI / r_NDBI oranlarını kural matrisine bağlar:
      - r_NDVI >= 0.60 -> Ağaçlandırma / Küçük Park
      - r_NDBI >= 0.60 -> Serin Çatı / Serin Kaplama
      - %40-60 arası -> Karma Paket
      - her ikisi <= 0 -> Bölgesel Isı Dalgası / Acil Durum Uyarısı
    """
    out = gdf.copy()

    def _classify(row):
        r_ndvi = float(row["r_ndvi"])
        r_ndbi = float(row["r_ndbi"])
        s_tot = float(row.get("s_total_surface", r_ndvi + r_ndbi))
        if (r_ndvi <= 0.0 and r_ndbi <= 0.0) or s_tot <= 0.0:
            return "Bölgesel Isı Dalgası / Acil Durum Uyarısı"
        if r_ndvi >= 0.60:
            return "Ağaçlandırma / Küçük Park"
        if r_ndbi >= 0.60:
            return "Serin Çatı / Serin Kaplama"
        return "Karma Paket"

    out["intervention_type"] = out.apply(_classify, axis=1)
    return out


def _load_ankara_species(config: Modul34Config) -> list[dict]:
    """Ankara soğutma adayı ağaç türleri veri setini yükler."""
    candidates = [
        config.tree_species_json,
        "04_web_panel/data/ankara_agac_turleri.json",
        "data/ankara_agac_turleri.json",
    ]
    path = next((p for p in candidates if p and os.path.exists(p)), None)
    if not path:
        return []
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    return data.get("species", [])


def _recommend_species_for_mahalle(mahalle_name: str, species_list: list[dict]) -> list[dict]:
    """Mahalle dokusuna uygun doğrulanmış Ankara soğutucu ağaç türlerini seçer."""
    m_low = mahalle_name.lower()
    recs = []
    for sp in species_list:
        textures = sp.get("recommended_ankara_textures", [])
        matched = [t for t in textures if m_low in t.lower()]
        if matched:
            recs.append({
                "id": sp["id"],
                "latin_name": sp["latin_name"],
                "turkish_name": sp["turkish_name"],
                "category": sp["category"],
                "crown_diameter_m": [sp["crown_diameter_m_min"], sp["crown_diameter_m_max"]],
                "height_m": [sp["height_m_min"], sp["height_m_max"]],
                "wucols_ks_category": sp["wucols_ks_category"],
                "wucols_ks_range": sp["wucols_ks_range"],
                "growth_rate": sp["growth_rate"],
                "maturity_years_range": sp["maturity_years_range"],
                "drought_tolerance": sp["drought_tolerance"],
                "root_spread_and_invasiveness": sp.get("root_spread_and_invasiveness", ""),
                "ts8146_min_pipe_distance_m": sp["ts8146_min_pipe_distance_m"],
                "ogm_price_small_tl": sp["ogm_price_small_tl"],
                "ogm_price_large_tl": sp["ogm_price_large_tl"],
                "ogm_price_source": sp.get("ogm_price_source", ""),
                "cooling_role": sp["cooling_role"],
                "texture_match": matched[0],
            })
    return recs


def compute_osm_suitability_and_scenarios(gdf: gpd.GeoDataFrame, config: Modul34Config) -> tuple[gpd.GeoDataFrame, dict]:
    """
    Görev 5: OSM bina ayak izleri, yol/otopark ve kamusal açık alan katmanlarıyla
    ön uygunluk alanlarını (m2) hesaplar; deterministik maliyet, yıllık sulama (m3),
    erişilen nüfus ve birim bütçe başına erişilen nüfus tablolarını üretir.
    """
    out = gdf.copy()
    cells_base = out[["cell_id", "geometry"]].copy()

    def _intersect_area(geojson_name: str, is_road_layer: bool = False) -> pd.Series:
        path = os.path.join(config.osm_dir, geojson_name)
        if not os.path.exists(path):
            return pd.Series(np.zeros(len(out)), index=out["cell_id"])
        layer = gpd.read_file(path).to_crs(config.metric_crs)
        if is_road_layer:
            # Çizgi yolları sınıfına göre metrik genişlikle buffer'la; poligon otoparkları koru
            geoms = []
            for _, r in layer.iterrows():
                g = r.geometry
                if g.geom_type in ("LineString", "MultiLineString"):
                    hw = str(r.get("highway", ""))
                    if hw in ("motorway", "trunk", "primary"):
                        buf_r = 6.0  # 12m genişlik
                    elif hw in ("secondary", "tertiary"):
                        buf_r = 4.5  # 9m genişlik
                    elif hw in ("residential", "unclassified", "living_street"):
                        buf_r = 3.5  # 7m genişlik
                    else:
                        buf_r = 1.5  # 3m yaya/servis
                    geoms.append(g.buffer(buf_r))
                elif g.geom_type in ("Polygon", "MultiPolygon"):
                    geoms.append(g)
            layer = gpd.GeoDataFrame(geometry=geoms, crs=config.metric_crs)
        else:
            layer = layer[layer.geometry.geom_type.isin(["Polygon", "MultiPolygon"])].copy()

        if layer.empty:
            return pd.Series(np.zeros(len(out)), index=out["cell_id"])

        # Kesişim al ve hücre bazında birleştir (çakışan poligonları double-count etmemek için dissolve/clip)
        inter = gpd.overlay(cells_base, layer[["geometry"]], how="intersection", keep_geom_type=False)
        if inter.empty:
            return pd.Series(np.zeros(len(out)), index=out["cell_id"])
        # Her hücre içindeki geometrileri unary_union ile birleştir ki üst üste binen katmanlar 2 kez sayılmasın
        area_map = inter.groupby("cell_id")["geometry"].apply(lambda gs: gs.unary_union.area)
        return area_map.reindex(out["cell_id"]).fillna(0.0)

    bldg_area = _intersect_area("osm_buildings.geojson", is_road_layer=False)
    road_area = _intersect_area("osm_roads_parking.geojson", is_road_layer=True)
    open_area = _intersect_area("osm_open_spaces.geojson", is_road_layer=False)

    cell_area_m2 = config.cell_size_m * config.cell_size_m  # 10,000 m2

    out["building_area_m2"] = bldg_area.values.clip(0.0, cell_area_m2).round(1)
    # Yol/otopark alanı bina dışındaki alanla sınırlandırılır
    max_road = (cell_area_m2 - out["building_area_m2"]).clip(lower=0.0)
    out["road_parking_area_m2"] = np.minimum(road_area.values, max_road).round(1)
    # Kamusal açık alan kalan boşlukla sınırlandırılır
    max_open = (cell_area_m2 - out["building_area_m2"] - out["road_parking_area_m2"]).clip(lower=0.0)
    out["public_open_area_m2"] = np.minimum(open_area.values, max_open).round(1)

    # Hücre bazında SHAP-tabanlı önerilen senaryo maliyeti ve sulaması
    cool_eligible = (out["building_area_m2"] + out["road_parking_area_m2"]) * config.suitability_application_factor
    green_eligible = out["public_open_area_m2"] * config.suitability_application_factor

    def _cell_cost_water(row, idx):
        itype = row["intervention_type"]
        ce = float(cool_eligible.iloc[idx])
        ge = float(green_eligible.iloc[idx])
        if itype == "Ağaçlandırma / Küçük Park":
            cost = ge * config.afforestation_cost_tl_per_m2
            water = ge * config.afforestation_water_m3_per_m2_yr
            om = ge * config.afforestation_om_tl_per_m2_yr
            elig = ge
        elif itype == "Serin Çatı / Serin Kaplama":
            cost = ce * config.cool_surface_cost_tl_per_m2
            water = 0.0
            om = 0.0
            elig = ce
        elif itype == "Karma Paket":
            cost = (ge * config.afforestation_cost_tl_per_m2) + (ce * config.cool_surface_cost_tl_per_m2)
            water = ge * config.afforestation_water_m3_per_m2_yr
            om = ge * config.afforestation_om_tl_per_m2_yr
            elig = ge + ce
        else:
            # Bölgesel Isı Dalgası / Acil Durum Uyarısı -> fiziksel kaplama/dikim yok
            cost, water, om, elig = 0.0, 0.0, 0.0, 0.0
        return pd.Series([round(elig, 1), round(cost, 2), round(water, 2), round(om, 2)])

    cw = pd.DataFrame([_cell_cost_water(row, i) for i, (_, row) in enumerate(out.iterrows())], index=out.index)
    cw.columns = ["eligible_area_m2", "estimated_capex_tl", "annual_water_m3", "annual_om_tl"]
    out = pd.concat([out, cw], axis=1)

    # Mahalle bazında senaryo özetleri (Çekirdek hücreler: is_buffer == 0)
    core = out[out["is_buffer"] == 0].copy()
    species_list = _load_ankara_species(config)
    mahalle_summaries = []

    for (m_id, m_name), grp in core.groupby(["mahalle_id", "mahalle_name"]):
        tot_pop = float(grp["pop_total"].sum())
        vuln_pop = float(grp["pop_vulnerable"].sum())
        tot_green = float(grp["public_open_area_m2"].sum())
        tot_cool = float((grp["building_area_m2"] + grp["road_parking_area_m2"]).sum())

        # 1. SHAP-Tabanlı Hibrit Senaryo (önerilen)
        shap_capex = float(grp["estimated_capex_tl"].sum())
        shap_water = float(grp["annual_water_m3"].sum())
        shap_om = float(grp["annual_om_tl"].sum())
        shap_reached_pop = float(grp.loc[grp["intervention_type"] != "Bölgesel Isı Dalgası / Acil Durum Uyarısı", "pop_total"].sum())

        # 2. Tam Ağaçlandırma / Küçük Park Senaryosu (tüm kamusal açık alanlara)
        aff_capex = tot_green * config.afforestation_cost_tl_per_m2
        aff_water = tot_green * config.afforestation_water_m3_per_m2_yr
        aff_om = tot_green * config.afforestation_om_tl_per_m2_yr
        aff_reached_pop = float(grp.loc[grp["public_open_area_m2"] > 0, "pop_total"].sum())

        # 3. Tam Serin Çatı / Serin Kaplama Senaryosu (sıfır sulama)
        cool_capex = tot_cool * config.cool_surface_cost_tl_per_m2
        cool_water = 0.0
        cool_om = 0.0
        cool_reached_pop = float(grp.loc[(grp["building_area_m2"] + grp["road_parking_area_m2"]) > 0, "pop_total"].sum())

        def _per_1m(pop_val, capex_val):
            return round((pop_val / (capex_val / 1_000_000.0)), 2) if capex_val > 0 else 0.0

        mahalle_summaries.append({
            "mahalle_id": int(m_id),
            "mahalle_name": m_name,
            "ilce": config.mahalle_to_ilce[int(m_id)],
            "core_cells": int(len(grp)),
            "mean_lst_pred_c": round(float(grp["lst_pred_100m"].mean()), 2),
            "mean_priority_score": round(float(grp["priority_score"].mean()), 4),
            "calibrated_pop_total": round(tot_pop, 0),
            "calibrated_pop_0_14": round(float(grp["pop_0_14"].sum()), 0),
            "calibrated_pop_65_plus": round(float(grp["pop_65_plus"].sum()), 0),
            "calibrated_pop_vulnerable": round(vuln_pop, 0),
            "high_priority_cells": int(grp["is_high_priority"].sum()),
            "critical_facility_nearby_high_priority_cells": int(
                (grp["is_high_priority"] & grp["within_300m_critical_facility"]).sum()
            ),
            "intervention_distribution": grp["intervention_type"].value_counts().to_dict(),
            "suitability_areas_m2": {
                "building_area_m2": round(float(grp["building_area_m2"].sum()), 1),
                "road_parking_area_m2": round(float(grp["road_parking_area_m2"].sum()), 1),
                "public_open_area_m2": round(tot_green, 1),
            },
            "scenarios": {
                "shap_recommended": {
                    "capex_tl": round(shap_capex, 2),
                    "annual_water_m3": round(shap_water, 2),
                    "annual_om_tl": round(shap_om, 2),
                    "reached_population": round(shap_reached_pop, 0),
                    "pop_per_1m_tl": _per_1m(shap_reached_pop, shap_capex),
                },
                "afforestation_only": {
                    "capex_tl": round(aff_capex, 2),
                    "annual_water_m3": round(aff_water, 2),
                    "annual_om_tl": round(aff_om, 2),
                    "reached_population": round(aff_reached_pop, 0),
                    "pop_per_1m_tl": _per_1m(aff_reached_pop, aff_capex),
                },
                "cool_surface_zero_water": {
                    "capex_tl": round(cool_capex, 2),
                    "annual_water_m3": round(cool_water, 2),
                    "annual_om_tl": round(cool_om, 2),
                    "reached_population": round(cool_reached_pop, 0),
                    "pop_per_1m_tl": _per_1m(cool_reached_pop, cool_capex),
                },
            },
            "recommended_tree_species": _recommend_species_for_mahalle(m_name, species_list),
        })

    # Öncelik puanına göre sırala
    mahalle_summaries.sort(key=lambda x: x["mean_priority_score"], reverse=True)
    for idx, item in enumerate(mahalle_summaries, start=1):
        item["priority_rank"] = idx

    return out, {"mahalle_summaries": mahalle_summaries}
