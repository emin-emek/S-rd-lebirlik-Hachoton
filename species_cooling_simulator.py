"""
EcoPulse — Tür Bazlı Dinamik Kentsel Müdahale & Yüzey Sıcaklığı (LST) Simülatörü
================================================================================

Bu modül, EcoPulse karar destek sisteminin bilimsel referans simülasyon motorudur
ve web panelindeki (`04_web_panel/js/scenario.js`) hesaplamalarla birebir aynı
denklemleri uygular.

Bilimsel Kaynaklar & Dayanaklar (Uydurma Katsayı Yoktur):
1. Ağaçlandırma / Kentsel Yeşil Alan LST Duyarlılığı:
   - He vd. (2025) & Wu vd. (2024): +%1 kentsel ağaç/yeşil örtü artışı mahalle
     ortalama yaz yüzey sıcaklığını (LST) 0,029 ila 0,102 °C düşürür.
   - Schwaab vd. (2021, Nature Communications): 293 Avrupa kenti uydu LST analizi;
     geniş yapraklı (Yapraklı) ağaçlar yaz gündüz LST soğutmasında ibrelilere
     (İbreli) kıyasla daha etkilidir (ibreli görece verimlilik ~0,75x).
   - Rahman vd. (2020, Urban Forestry & Urban Greening) & Konarska vd. (2014):
     Yapraklı taç gölgeleme geçirgenlik azaltımı ~%75–90, ibreli ~%70–80;
     terleme (transpirasyon) katkısı WUCOLS IV su kullanım sınıfı (Ks) ile ilişkilidir.
   - ABB Tür Rehberleri, OGM 2025–2026 Fidan Fiyatları, UCANR WUCOLS IV,
     MGM Ankara FAO-56 ET0 (900–1.200 mm/yıl) ve TS 8146 Altyapı Standardı.
2. Serin Asfalt / Kaplama Saha Ölçümleri:
   - Schneider vd. (2023, Nature Communications — CoolSeal: -5,4 ila -8,4 °C)
   - Materials (2026 — CARC: -6,3 ila -9,4 °C), Coatings (2019 — SRHRC: -7,0 °C)
   - Richard vd. (2015) / Buildings (2021 — Açık Sathi Kaplama: -1,1 ila -7,0 °C)
   - Materials (2021 — Gözenekli Asfalt kuru gündüz: +1,0 ila +5,0 °C ISINMA)
3. Serin Çatı (Cool Roof):
   - OSM bina ayak izleri (EPSG:32636), Sentinel-2 L2A 10 m yaz albedosu
     (Bonafoni & Sekertekin 2020), AB JRC PVGIS-SARAH3 Haz–Ağu GHI ve CRRC
     3 yıllık yaşlanmış (aged) albedo & çatı LST fark aralıkları.
4. Örtüşme / Çift Sayım Önleme:
   - Ağaç tacı – serin asfalt radyatif gölgeleme örtüşmesi: zemin (çatı dışı)
     alan üzerinde olasılıksal kesişim (p_tree * shade_factor) kadar asfaltın
     doğrudan güneş radyasyonu tepkisi azaltılır.
   - Çoklu müdahale alt-toplamsallık (Krayenhoff vd. 2021, Env. Res. Letters):
     2 veya 3 müdahale eşzamanlı uygulandığında alan birleşimi / alan toplamı
     (inclusion-exclusion kappa = f_union / f_sum) oranı uygulanır; tek müdahalede
     kappa = 1,000 olup etkisi değiştirilmez.
5. LST ≠ Hava Sıcaklığı:
   - Tüm temel çıktılar uydu yüzey sıcaklığıdır (LST, °C). Hissedilen hava
     sıcaklığı duyarlılığı yalnızca ayrı bir ikincil literatür bandı olarak
     (Li vd. 2025: ΔLST'nin %15–30'u) raporlanır.
"""

from __future__ import annotations

import json
import math
import os
from dataclasses import dataclass, asdict
from typing import Any, Dict, Optional

REPO_ROOT = os.path.dirname(os.path.abspath(__file__))

# Literatür ve repo sabitleri (He 2025, Wu 2024, Li 2025, TS 8146, mahalle_senaryo_ozet.json)
TREE_LST_COOLING_MIN_PER_PCT = 0.029   # °C / +%1 örtü (He 2025 alt sınır)
TREE_LST_COOLING_MAX_PER_PCT = 0.102   # °C / +%1 örtü (Wu 2024 üst sınır)
AIR_RESPONSE_MIN_RATIO = 0.15          # Li vd. (2025) alt sınır
AIR_RESPONSE_MAX_RATIO = 0.30          # Li vd. (2025) üst sınır
DEFAULT_ANKARA_ETO_MM_YR = 1050.0      # MGM Ankara FAO-56 ET0 [900, 1200] orta değer
REPO_SITE_PREP_TL_M2 = 850.0           # mahalle_senaryo_ozet.json afforestation_cost_tl_per_m2
TS8146_ROOT_PIT_NORMAL_M2 = 3.0        # TS 8146 normal ağaç açık kök alanı (m²)
TS8146_ROOT_PIT_SMALL_M2 = 2.0         # TS 8146 küçük taçlı ağaç açık kök alanı (m²)

# 04_web_panel/data/ankara_agac_turleri.json içindeki OGM 2025-2026 / piyasa fidan
# fiyat aralıklarının (kentsel büyük/saksılı/rootball öncelikli, yoksa kaplı küçük)
# doğrulanmış orta değerleri (TL/fidan) ve kaynak etiketleri:
VERIFIED_SEEDLING_PRICES_TL: Dict[str, tuple[float, str]] = {
    "celtis_australis": (725.0, "OGM 2025–2026 Rootball bandı (250–1.200 TL ort.)"),
    "sophora_japonica": (505.0, "2025–2026 piyasa >100 cm ref. (350–660 TL ort.)"),
    "platanus_orientalis": (599.0, "OGM 2026 Saksılı <6 boy (599 TL)"),
    "tilia_tomentosa": (900.0, "OGM 2025–2026 Rootball 10–12 cm (500–1.300 TL ort.)"),
    "acer_platanoides": (725.0, "OGM 2025–2026 Rootball bandı (250–1.200 TL ort.)"),
    "fraxinus_excelsior": (439.0, "OGM 2025–2026 Rootball 12–20 cm (366–512 TL ort.)"),
    "quercus_robur": (514.0, "OGM 2026 Rootball 10–16 cm (430–599 TL ort.)"),
    "robinia_pseudoacacia": (808.0, "OGM 2025–2026 Rootball 18–20 cm (673–942 TL ort.)"),
    "cercis_siliquastrum": (91.0, "OGM 2026 Kaplı 2+2 (91 TL; büyük boy listede yok)"),
    "catalpa_bignonioides": (430.0, "OGM 2026 Saksılı <6 boy (430 TL)"),
    "acer_negundo": (1975.0, "2025–2026 büyük boy piyasa ref. (350–3.600 TL ort.)"),
    "pinus_nigra": (1079.0, "OGM Eskişehir 2026 Saksılı 125–150 cm (1.079 TL)"),
    "cedrus_libani": (60.0, "OGM 2026 Kaplı 1+3 (60 TL; büyük boy listede yok)"),
    "cupressus_arizonica": (1050.0, "2025–2026 saksılı 100–150 cm ref. (500–1.600 TL ort.)"),
}


def enrich_species_biophysics(sp: Dict[str, Any]) -> Dict[str, Any]:
    """
    Repodaki doğrulanmış tür kaydına literatür tabanlı gölgeleme oranı ve
    fonksiyonel soğutma verimliliği alanlarını (uydurma katsayı olmadan) ekler.
    """
    category = str(sp.get("category") or "Yapraklı")
    cat_ascii = category.replace("İ", "i").replace("I", "i").replace("ı", "i").lower()
    is_conifer = cat_ascii.startswith("ibreli")
    sp_id = str(sp.get("id") or "")

    c_min = sp.get("crown_diameter_m_min")
    c_max = sp.get("crown_diameter_m_max")
    crown_is_estimated = (c_min is None and c_max is None)
    d_min = float(c_min) if c_min is not None else 6.0
    d_max = float(c_max) if c_max is not None else d_min
    d_mid = (d_min + d_max) / 2.0
    crown_area_m2 = round(math.pi * (d_mid / 2.0) ** 2, 1)

    ks_rng = sp.get("wucols_ks_range") or [0.4, 0.6]
    ks_mid = round(sum(float(x) for x in ks_rng) / len(ks_rng), 2)
    wucols_l_m2_yr = int(round(DEFAULT_ANKARA_ETO_MM_YR * ks_mid))

    # Gölgeleme geçirgenlik azaltımı (Konarska vd. 2014; Rahman vd. 2020)
    if is_conifer:
        shade_min, shade_max = 0.70, 0.80
        shade_source = "Konarska vd. (2014) & Rahman vd. (2020) — ibreli yaz taç gölgelemesi (%70–80)"
    elif sp_id in ("robinia_pseudoacacia", "cercis_siliquastrum"):
        shade_min, shade_max = 0.70, 0.80
        shade_source = "Konarska vd. (2014) & Rahman vd. (2020) — küçük/seyrek yapraklı taç (%70–80)"
    else:
        shade_min, shade_max = 0.80, 0.90
        shade_source = "Konarska vd. (2014) & Rahman vd. (2020) — yoğun geniş yapraklı taç (%80–90)"
    shade_mid = round((shade_min + shade_max) / 2.0, 2)

    # Fonksiyonel yaz LST soğutma verimliliği (Schwaab vd. 2021; Rahman vd. 2020)
    # He (2025) – Wu (2024) üst sınırını ASLA aşmaz (<= 1.00).
    if is_conifer:
        eff_factor = 0.75
        eff_note = "İbreli tür: yaz gündüz LST soğutma verimliliği geniş yapraklılara göre ~%25 daha düşük (Schwaab vd. 2021, Nature Communications)."
    elif ks_mid < 0.45:
        eff_factor = 0.90
        eff_note = "Kuraklığa uyumlu yapraklı (düşük-orta WUCOLS Ks): gölgeleme yüksek, kurak öğle terleme katkısı daha temkinli (Rahman vd. 2020)."
    else:
        eff_factor = 1.00
        eff_note = "Geniş yapraklı (orta WUCOLS Ks): tam He (2025)–Wu (2024) kentsel gölgeleme ve evapotranspirasyon bandı."

    # TS 8146 dikim çukuru / açık kök alanı (küçük taç <= 5 m -> 2 m², normal -> 3 m²)
    root_pit_m2 = TS8146_ROOT_PIT_SMALL_M2 if d_mid <= 5.0 else TS8146_ROOT_PIT_NORMAL_M2
    seedling_tl, seedling_price_basis = VERIFIED_SEEDLING_PRICES_TL.get(
        sp_id, (500.0, "OGM 2025–2026 genel fidanlık referansı")
    )
    pit_prep_tl = round(root_pit_m2 * REPO_SITE_PREP_TL_M2)
    default_cost_per_tree_tl = int(round(seedling_tl + pit_prep_tl))
    default_water_l_per_tree_yr = int(round(root_pit_m2 * wucols_l_m2_yr))

    return {
        **sp,
        "crown_diameter_mid_m": round(d_mid, 1),
        "crown_area_m2": crown_area_m2,
        "crown_is_estimated": crown_is_estimated,
        "wucols_ks_mid": ks_mid,
        "wucols_estimated_l_m2_yr": wucols_l_m2_yr,
        "ts8146_root_pit_m2": root_pit_m2,
        "ogm_seedling_mid_tl": round(seedling_tl, 1),
        "ogm_seedling_price_basis": seedling_price_basis,
        "ts8146_pit_prep_tl": pit_prep_tl,
        "default_cost_per_tree_tl": default_cost_per_tree_tl,
        "default_water_l_per_tree_yr": default_water_l_per_tree_yr,
        "shade_factor_min": shade_min,
        "shade_factor_max": shade_max,
        "shade_factor_mid": shade_mid,
        "shade_source": shade_source,
        "cooling_efficiency_factor": eff_factor,
        "cooling_efficiency_note": eff_note,
    }


def load_repo_datasets(base_dir: Optional[str] = None) -> Dict[str, Any]:
    """Repodaki doğrulanmış JSON veri setlerini yükler."""
    root = base_dir or REPO_ROOT
    data_dir = os.path.join(root, "04_web_panel", "data")
    with open(os.path.join(data_dir, "mahalle_senaryo_ozet.json"), "r", encoding="utf-8") as f:
        mahalle_data = json.load(f)
    with open(os.path.join(data_dir, "simulation_presets.json"), "r", encoding="utf-8") as f:
        presets = json.load(f)
    with open(os.path.join(data_dir, "cool_roof_analysis.json"), "r", encoding="utf-8") as f:
        cool_roof = json.load(f)
    return {
        "mahalle_data": mahalle_data,
        "presets": presets,
        "cool_roof": cool_roof,
    }


def get_roof_scope_info(cool_roof_mahalle: Dict[str, Any], filter_mode: str = "shap_dark_025") -> Dict[str, Any]:
    """Seçilen çatı uygunluk filtresine göre gerçek OSM + Sentinel-2 çatı kapasitesini döndürür."""
    f = cool_roof_mahalle["funnel"]
    d025 = f["dark_threshold_025"]
    d030 = f["dark_threshold_030"]

    if filter_mode == "all_dark_025":
        return {
            "mode": "all_dark_025",
            "label": "Tüm Büyük Koyu Çatılar (≥ 300 m², α < 0,25)",
            "max_area_m2": float(d025["area_m2"]),
            "current_albedo": float(d025["mean_albedo"]),
            "max_reached_pop": float(d025["reached_pop"]),
        }
    if filter_mode == "all_dark_030":
        return {
            "mode": "all_dark_030",
            "label": "Genişletilmiş Koyu Eşik (≥ 300 m², α < 0,30)",
            "max_area_m2": float(d030["area_m2"]),
            "current_albedo": float(d030["mean_albedo"]),
            "max_reached_pop": float(d025["reached_pop"]),
        }
    if filter_mode == "all_osm_roof":
        return {
            "mode": "all_osm_roof",
            "label": "Tüm OSM Bina Çatıları (Teorik Üst Sınır)",
            "max_area_m2": float(f["total_roof_area_m2"]),
            "current_albedo": float(f.get("scale_eligible_mean_albedo") or d025["mean_albedo"]),
            "max_reached_pop": float(d025["reached_pop"]),
        }
    # Varsayılan önerilen: shap_dark_025
    return {
        "mode": "shap_dark_025",
        "label": "SHAP Öncelikli Koyu Çatı (r_NDBI ≥ %40, α < 0,25)",
        "max_area_m2": float(d025["shap_r_ndbi_40_area_m2"]),
        "current_albedo": float(d025.get("shap_r_ndbi_40_mean_albedo") or d025["mean_albedo"]),
        "max_reached_pop": float(d025["shap_r_ndbi_40_reached_pop"]),
    }


def simulate_neighborhood_scenario(
    datasets: Dict[str, Any],
    mahalle_code: str = "M01",
    regime_id: str = "summer_mean_2023_2026",
    tree_count: int = 0,
    species_id: str = "celtis_australis",
    cool_asphalt_m2: float = 0.0,
    pavement_id: str = "coolseal",
    cool_roof_m2: float = 0.0,
    roof_material_id: str = "elastomeric_white",
    roof_filter_mode: str = "shap_dark_025",
    cost_tree_tl_per_tree: Optional[float] = None,
    water_tree_l_m2_yr: Optional[float] = None,
    cost_asphalt_tl_m2: Optional[float] = None,
    cost_roof_tl_m2: Optional[float] = None,
) -> Dict[str, Any]:
    """
    Seçilen mahalle için ağaçlandırma, serin asfalt ve serin çatı müdahalelerini
    ayrı ayrı ve örtüşme düzeltmeli birleşik senaryo olarak hesaplar.
    """
    m_summary = datasets["mahalle_data"]["by_code"][mahalle_code]
    m_name = m_summary.get("mahalle_adi") or m_summary.get("mahalle_name")
    presets = datasets["presets"]
    cool_roof_all = datasets["cool_roof"]
    cr_mahalle = cool_roof_all["by_code"][mahalle_code]

    # Seçilen referanslar
    regime = next((r for r in presets["climate_regimes"] if r["id"] == regime_id), presets["climate_regimes"][0])
    pav = next((p for p in presets["pavement_options"] if p["id"] == pavement_id), presets["pavement_options"][0])
    raw_sp = next((s for s in presets["tree_catalog"]["species"] if s["id"] == species_id), presets["tree_catalog"]["species"][0])
    sp = enrich_species_biophysics(raw_sp)
    roof_mat = next((m for m in cool_roof_all["materials"] if m["id"] == roof_material_id), cool_roof_all["materials"][0])
    roof_scope = get_roof_scope_info(cr_mahalle, roof_filter_mode)

    # Gerçek OSM & Sentinel-2 kapasiteleri (EPSG:32636)
    core_cells = int(m_summary.get("core_cells") or 225)
    core_area_m2 = float(cr_mahalle.get("core_area_m2") or (core_cells * 10000.0))
    areas = m_summary.get("suitability_areas_m2") or {}
    ws = m_summary.get("web_scenarios") or {}

    max_open_area_m2 = max(0.0, float(areas.get("public_open_area_m2") or 0.0))
    max_asphalt_area_m2 = max(0.0, float(areas.get("road_parking_area_m2") or 0.0))
    total_building_area_m2 = max(0.0, float(areas.get("building_area_m2") or cr_mahalle["funnel"]["total_roof_area_m2"]))
    max_roof_area_m2 = max(0.0, min(float(roof_scope["max_area_m2"]), total_building_area_m2))

    crown_area_m2 = max(1.0, float(sp["crown_area_m2"]))
    max_trees = int(math.floor(max_open_area_m2 / crown_area_m2))

    # Girdileri kapasite sınırlarına kilitle (negatif veya kapasite üstü engellenir)
    req_trees = max(0, int(round(tree_count)))
    applied_trees = min(req_trees, max_trees)
    tree_clamped = req_trees > max_trees

    req_asphalt = max(0.0, float(cool_asphalt_m2))
    applied_asphalt_m2 = min(req_asphalt, max_asphalt_area_m2)
    asphalt_clamped = req_asphalt > max_asphalt_area_m2

    req_roof = max(0.0, float(cool_roof_m2))
    applied_roof_m2 = min(req_roof, max_roof_area_m2)
    roof_clamped = req_roof > max_roof_area_m2

    # Birim maliyet ve su parametreleri (gerçek OGM fidan + TS 8146 kök çukuru verileri)
    root_pit_m2 = float(sp["ts8146_root_pit_m2"])
    unit_cost_tree = float(sp["default_cost_per_tree_tl"]) if cost_tree_tl_per_tree is None else max(0.0, float(cost_tree_tl_per_tree))
    unit_water_tree = float(sp["wucols_estimated_l_m2_yr"]) if water_tree_l_m2_yr is None else max(0.0, float(water_tree_l_m2_yr))
    unit_cost_asphalt = float(pav["default_cost_tl_m2"]) if cost_asphalt_tl_m2 is None else max(0.0, float(cost_asphalt_tl_m2))
    unit_cost_roof = float(roof_mat["default_cost_tl_m2"]) if cost_roof_tl_m2 is None else max(0.0, float(cost_roof_tl_m2))

    # Baz gerçek LST (seçili uydu iklim rejimi)
    reg_stats = (regime.get("mahalle_stats") or {}).get(m_name)
    baseline_lst_c = float(reg_stats["mean_lst_c"]) if reg_stats else float(m_summary.get("mean_lst_obs_c") or 42.0)

    # Nüfus tabanları
    total_pop = max(1.0, float(m_summary.get("calibrated_pop_total") or 1.0))
    base_pop_tree = float((ws.get("agaclandirma") or {}).get("reached_pop") or 0.0)
    full_pop_serin = float((ws.get("serin_yuzey") or {}).get("reached_pop") or total_pop)
    road_roof_pool = max(max_asphalt_area_m2 + total_building_area_m2, 1.0)
    base_pop_asphalt = min(total_pop, full_pop_serin * min(1.0, max_asphalt_area_m2 / road_roof_pool))
    base_pop_roof = min(total_pop, float(roof_scope["max_reached_pop"]))

    # ------------------------------------------------------------------
    # 1. AĞAÇLANDIRMA (Tekil Etki)
    # ------------------------------------------------------------------
    applied_tree_area_m2 = min(applied_trees * crown_area_m2, max_open_area_m2) if applied_trees > 0 else 0.0
    tree_share = applied_tree_area_m2 / core_area_m2
    tree_cover_pct = tree_share * 100.0
    shade_factor = float(sp["shade_factor_mid"])
    eff_factor = float(sp["cooling_efficiency_factor"])
    shaded_area_m2 = applied_tree_area_m2 * shade_factor

    # Negatif değer = soğuma (LST düşüşü)
    tree_delta_min_c = -(tree_cover_pct * TREE_LST_COOLING_MIN_PER_PCT * eff_factor) if applied_trees > 0 else 0.0
    tree_delta_max_c = -(tree_cover_pct * TREE_LST_COOLING_MAX_PER_PCT * eff_factor) if applied_trees > 0 else 0.0
    tree_delta_mid_c = (tree_delta_min_c + tree_delta_max_c) / 2.0

    # Gerçekçi ağaç başı dikim maliyeti (OGM fidan + TS 8146 2-3 m² çukur/toprak/işçilik)
    # ve TS 8146 sulanan kök bölgesi üzerinden WUCOLS IV yıllık sulama suyu:
    tree_cost_tl = applied_trees * unit_cost_tree if applied_trees > 0 else 0.0
    irrigated_root_area_m2 = applied_trees * root_pit_m2 if applied_trees > 0 else 0.0
    tree_water_l_yr = irrigated_root_area_m2 * unit_water_tree if applied_trees > 0 else 0.0
    tree_pop = round(base_pop_tree * (applied_tree_area_m2 / max_open_area_m2)) if (applied_trees > 0 and max_open_area_m2 > 0) else 0

    # ------------------------------------------------------------------
    # 2. SERİN ASFALT (Tekil Etki)
    # ------------------------------------------------------------------
    asphalt_share = applied_asphalt_m2 / core_area_m2
    asphalt_cover_pct = asphalt_share * 100.0
    pav_d_min = float(pav["delta_min_c"])
    pav_d_max = float(pav["delta_max_c"])
    pav_d_mid = float(pav["delta_mid_c"])

    asphalt_delta_a = asphalt_share * pav_d_min if applied_asphalt_m2 > 0 else 0.0
    asphalt_delta_b = asphalt_share * pav_d_max if applied_asphalt_m2 > 0 else 0.0
    # Mutlak büyüklükçe küçük (muhafazakâr) -> büyük (iyimser/uç) sıralaması
    if abs(asphalt_delta_a) <= abs(asphalt_delta_b):
        asphalt_delta_min_c, asphalt_delta_max_c = asphalt_delta_a, asphalt_delta_b
    else:
        asphalt_delta_min_c, asphalt_delta_max_c = asphalt_delta_b, asphalt_delta_a
    asphalt_delta_mid_c = asphalt_share * pav_d_mid if applied_asphalt_m2 > 0 else 0.0

    asphalt_cost_tl = applied_asphalt_m2 * unit_cost_asphalt if applied_asphalt_m2 > 0 else 0.0
    asphalt_water_l_yr = 0.0
    asphalt_pop = round(base_pop_asphalt * (applied_asphalt_m2 / max_asphalt_area_m2)) if (applied_asphalt_m2 > 0 and max_asphalt_area_m2 > 0) else 0

    # ------------------------------------------------------------------
    # 3. SERİN ÇATI (Tekil Etki — CRRC + Sentinel-2 Albedo + PVGIS)
    # ------------------------------------------------------------------
    roof_share = applied_roof_m2 / core_area_m2
    roof_cover_pct = roof_share * 100.0
    current_albedo = float(roof_scope["current_albedo"])
    aged_albedo = float(roof_mat["aged_albedo"])
    delta_alpha = max(0.0, aged_albedo - current_albedo)
    ghi_jja = float((cr_mahalle.get("pvgis") or {}).get("summer_jja_ghi_kwh_m2") or 660.0)
    reflected_energy_mwh = (ghi_jja * delta_alpha * applied_roof_m2) / 1000.0 if applied_roof_m2 > 0 else 0.0

    if applied_roof_m2 > 0 and delta_alpha > 0:
        roof_d_min = float(roof_mat["roof_lst_delta_min_c"])  # ör. -7.0
        roof_d_max = float(roof_mat["roof_lst_delta_max_c"])  # ör. -12.0
        roof_d_mid = (roof_d_min + roof_d_max) / 2.0
        roof_delta_min_c = roof_share * roof_d_min
        roof_delta_max_c = roof_share * roof_d_max
        roof_delta_mid_c = roof_share * roof_d_mid
    else:
        roof_delta_min_c = 0.0
        roof_delta_max_c = 0.0
        roof_delta_mid_c = 0.0

    roof_cost_tl = applied_roof_m2 * unit_cost_roof if applied_roof_m2 > 0 else 0.0
    roof_water_l_yr = 0.0
    roof_pop = round(base_pop_roof * (applied_roof_m2 / max_roof_area_m2)) if (applied_roof_m2 > 0 and max_roof_area_m2 > 0) else 0

    # ------------------------------------------------------------------
    # 4. BİRLEŞİK SENARYO & ÖRTÜŞME / ÇİFT SAYIM ÖNLEME
    # ------------------------------------------------------------------
    # Adım 4a: Ağaç Tacı – Serin Asfalt Radyatif Gölgeleme Örtüşmesi
    # Zemin alanı (çatı dışı) üzerinde ağaç tacı asfaltı gölgelediğinde,
    # gölgelenen paydaki asfaltın doğrudan güneş ışınımı kaynaklı ΔLST tepkisi
    # iki kez sayılmaz.
    ground_area_m2 = max(core_area_m2 - total_building_area_m2, 1.0)
    p_tree_ground = min(1.0, applied_tree_area_m2 / ground_area_m2) if applied_tree_area_m2 > 0 else 0.0
    asphalt_shade_overlap_ratio = p_tree_ground * shade_factor if (applied_tree_area_m2 > 0 and applied_asphalt_m2 > 0) else 0.0
    effective_asphalt_share = asphalt_share * (1.0 - asphalt_shade_overlap_ratio)

    asphalt_eff_min_c = asphalt_delta_min_c * (1.0 - asphalt_shade_overlap_ratio)
    asphalt_eff_mid_c = asphalt_delta_mid_c * (1.0 - asphalt_shade_overlap_ratio)
    asphalt_eff_max_c = asphalt_delta_max_c * (1.0 - asphalt_shade_overlap_ratio)

    # Adım 4b: Çoklu Müdahale Alt-Toplamsallık (Inclusion-Exclusion Kappa)
    # Tek müdahalede kappa == 1.0; >=2 müdahalede 0 < kappa < 1 (Krayenhoff vd. 2021).
    active_shares = [s for s in (tree_share, effective_asphalt_share, roof_share) if s > 0]
    f_sum = sum(active_shares)
    if len(active_shares) <= 1 or f_sum <= 0.0:
        kappa = 1.0
    else:
        f_union = 1.0 - (1.0 - tree_share) * (1.0 - effective_asphalt_share) * (1.0 - roof_share)
        kappa = f_union / f_sum

    # Kuru gözenekli asfalt gibi ısınma riskli (+ΔLST) bir seçenek varsa ısınma
    # etkisini yapay olarak bastırma; yalnızca soğutucu terimlere kappa uygula.
    def combine_deltas(d_tree: float, d_asph_eff: float, d_roof: float) -> float:
        cooling_terms = [x for x in (d_tree, d_asph_eff, d_roof) if x < 0]
        warming_terms = [x for x in (d_tree, d_asph_eff, d_roof) if x > 0]
        cooling_sum = sum(cooling_terms)
        warming_sum = sum(warming_terms)
        if len(cooling_terms) >= 2:
            # Sadece soğutan müdahalelerin kendi kappa oranını kullan
            cool_shares = []
            if d_tree < 0:
                cool_shares.append(tree_share)
            if d_asph_eff < 0:
                cool_shares.append(effective_asphalt_share)
            if d_roof < 0:
                cool_shares.append(roof_share)
            cs_sum = sum(cool_shares)
            cs_union = 1.0
            for s in cool_shares:
                cs_union *= (1.0 - s)
            cs_union = 1.0 - cs_union
            cool_kappa = (cs_union / cs_sum) if cs_sum > 0 else 1.0
            return cooling_sum * cool_kappa + warming_sum
        return cooling_sum + warming_sum

    naive_sum_mid_c = tree_delta_mid_c + asphalt_delta_mid_c + roof_delta_mid_c
    combined_delta_min_c = combine_deltas(tree_delta_min_c, asphalt_eff_min_c, roof_delta_min_c)
    combined_delta_mid_c = combine_deltas(tree_delta_mid_c, asphalt_eff_mid_c, roof_delta_mid_c)
    combined_delta_max_c = combine_deltas(tree_delta_max_c, asphalt_eff_max_c, roof_delta_max_c)

    # Sıfır müdahale kesin garantisi
    is_zero_intervention = (applied_trees == 0 and applied_asphalt_m2 == 0.0 and applied_roof_m2 == 0.0)
    if is_zero_intervention:
        combined_delta_min_c = 0.0
        combined_delta_mid_c = 0.0
        combined_delta_max_c = 0.0
        overlap_adjustment_mid_c = 0.0
    else:
        overlap_adjustment_mid_c = combined_delta_mid_c - naive_sum_mid_c

    simulated_lst_c = baseline_lst_c + combined_delta_mid_c
    simulated_lst_min_c = baseline_lst_c + min(combined_delta_min_c, combined_delta_max_c)
    simulated_lst_max_c = baseline_lst_c + max(combined_delta_min_c, combined_delta_max_c)

    # Birleşik maliyet, su ve çift sayımsız erişilen nüfus
    total_cost_tl = tree_cost_tl + asphalt_cost_tl + roof_cost_tl
    total_water_l_yr = tree_water_l_yr + asphalt_water_l_yr + roof_water_l_yr
    if is_zero_intervention:
        combined_pop = 0
    else:
        p1 = min(1.0, tree_pop / total_pop)
        p2 = min(1.0, asphalt_pop / total_pop)
        p3 = min(1.0, roof_pop / total_pop)
        combined_pop = round(total_pop * (1.0 - (1.0 - p1) * (1.0 - p2) * (1.0 - p3)))

    def air_band(d_min: float, d_max: float) -> Dict[str, float]:
        # LST ≠ Hava Sıcaklığı: Li vd. (2025) %15–30 ikincil duyarlılık bandı
        a_lo = d_min * AIR_RESPONSE_MIN_RATIO
        a_hi = d_max * AIR_RESPONSE_MAX_RATIO
        return {"min_c": a_lo, "max_c": a_hi}

    return {
        "mahalle_code": mahalle_code,
        "mahalle_name": m_name,
        "regime_id": regime["id"],
        "regime_label": regime.get("short_label") or regime.get("label"),
        "core_area_m2": core_area_m2,
        "calibrated_pop_total": round(total_pop),
        "baseline_lst_c": baseline_lst_c,
        "simulated_lst_c": simulated_lst_c,
        "simulated_lst_band_c": [simulated_lst_min_c, simulated_lst_max_c],
        "is_zero_intervention": is_zero_intervention,
        "spatial_note": (
            "Mekânsal parsel/ağaç koordinatı girilmediği için müdahale kaynaklı ΔLST "
            "mahalle çekirdek ölçeğinde homojen hesaplanır; yapay piksel hassasiyeti üretilmez."
        ),
        "capacities": {
            "max_open_area_m2": max_open_area_m2,
            "max_trees": max_trees,
            "max_asphalt_area_m2": max_asphalt_area_m2,
            "max_roof_area_m2": max_roof_area_m2,
            "roof_scope_mode": roof_scope["mode"],
            "roof_scope_label": roof_scope["label"],
        },
        "clamping": {
            "tree_clamped": tree_clamped,
            "asphalt_clamped": asphalt_clamped,
            "roof_clamped": roof_clamped,
        },
        "tree": {
            "species_id": sp["id"],
            "species_name": sp["turkish_name"],
            "species_latin": sp["latin_name"],
            "category": sp["category"],
            "crown_diameter_mid_m": sp["crown_diameter_mid_m"],
            "crown_area_m2": crown_area_m2,
            "crown_is_estimated": sp["crown_is_estimated"],
            "shade_factor": shade_factor,
            "cooling_efficiency_factor": eff_factor,
            "wucols_ks_category": sp["wucols_ks_category"],
            "ts8146_root_pit_m2": root_pit_m2,
            "unit_cost_per_tree_tl": unit_cost_tree,
            "water_l_per_tree_yr": root_pit_m2 * unit_water_tree,
            "count": applied_trees,
            "area_m2": applied_tree_area_m2,
            "irrigated_root_area_m2": irrigated_root_area_m2,
            "shaded_area_m2": shaded_area_m2,
            "cover_pct": tree_cover_pct,
            "delta_lst_min_c": tree_delta_min_c,
            "delta_lst_mid_c": tree_delta_mid_c,
            "delta_lst_max_c": tree_delta_max_c,
            "air_temp_sensitivity_c": air_band(tree_delta_min_c, tree_delta_max_c),
            "cost_tl": tree_cost_tl,
            "water_l_yr": tree_water_l_yr,
            "reached_pop": tree_pop,
        },
        "cool_asphalt": {
            "pavement_id": pav["id"],
            "pavement_name": pav["name"],
            "is_warming_risk": bool(pav.get("is_warming_risk")),
            "area_m2": applied_asphalt_m2,
            "cover_pct": asphalt_cover_pct,
            "surface_delta_min_c": pav_d_min if applied_asphalt_m2 > 0 else 0.0,
            "surface_delta_max_c": pav_d_max if applied_asphalt_m2 > 0 else 0.0,
            "delta_lst_min_c": asphalt_delta_min_c,
            "delta_lst_mid_c": asphalt_delta_mid_c,
            "delta_lst_max_c": asphalt_delta_max_c,
            "air_temp_sensitivity_c": air_band(asphalt_delta_min_c, asphalt_delta_max_c),
            "cost_tl": asphalt_cost_tl,
            "water_l_yr": asphalt_water_l_yr,
            "reached_pop": asphalt_pop,
        },
        "cool_roof": {
            "material_id": roof_mat["id"],
            "material_name": roof_mat["short_name"],
            "area_m2": applied_roof_m2,
            "cover_pct": roof_cover_pct,
            "current_albedo": current_albedo,
            "aged_albedo": aged_albedo,
            "delta_alpha": delta_alpha,
            "ghi_jja_kwh_m2": ghi_jja,
            "reflected_energy_mwh": reflected_energy_mwh,
            "delta_lst_min_c": roof_delta_min_c,
            "delta_lst_mid_c": roof_delta_mid_c,
            "delta_lst_max_c": roof_delta_max_c,
            "air_temp_sensitivity_c": air_band(roof_delta_min_c, roof_delta_max_c),
            "cost_tl": roof_cost_tl,
            "water_l_yr": roof_water_l_yr,
            "reached_pop": roof_pop,
        },
        "combined": {
            "naive_sum_delta_mid_c": naive_sum_mid_c,
            "asphalt_shade_overlap_pct": asphalt_shade_overlap_ratio * 100.0,
            "subadditivity_kappa": kappa,
            "overlap_adjustment_mid_c": overlap_adjustment_mid_c,
            "delta_lst_min_c": combined_delta_min_c,
            "delta_lst_mid_c": combined_delta_mid_c,
            "delta_lst_max_c": combined_delta_max_c,
            "air_temp_sensitivity_c": air_band(combined_delta_min_c, combined_delta_max_c),
            "total_area_m2": applied_tree_area_m2 + applied_asphalt_m2 + applied_roof_m2,
            "total_cover_pct": ((applied_tree_area_m2 + applied_asphalt_m2 + applied_roof_m2) / core_area_m2) * 100.0,
            "total_cost_tl": total_cost_tl,
            "total_water_l_yr": total_water_l_yr,
            "total_water_m3_yr": total_water_l_yr / 1000.0,
            "reached_pop": combined_pop,
            "pop_per_1m_tl": round(combined_pop / (total_cost_tl / 1_000_000.0)) if total_cost_tl > 0 else 0,
        },
    }


if __name__ == "__main__":
    ds = load_repo_datasets()
    zero_res = simulate_neighborhood_scenario(ds, mahalle_code="M01", tree_count=0, cool_asphalt_m2=0, cool_roof_m2=0)
    sample_res = simulate_neighborhood_scenario(
        ds,
        mahalle_code="M01",
        tree_count=500,
        species_id="celtis_australis",
        cool_asphalt_m2=150000,
        pavement_id="coolseal",
        cool_roof_m2=100000,
        roof_material_id="elastomeric_white",
    )
    print("Zero intervention check:", zero_res["combined"]["delta_lst_mid_c"], zero_res["combined"]["total_cost_tl"], zero_res["combined"]["total_water_l_yr"])
    print(
        f"Demetevler sample: Base {sample_res['baseline_lst_c']:.2f} C -> Sim {sample_res['simulated_lst_c']:.2f} C "
        f"(Net {sample_res['combined']['delta_lst_mid_c']:.2f} C, Naive {sample_res['combined']['naive_sum_delta_mid_c']:.2f} C, "
        f"Overlap adj {sample_res['combined']['overlap_adjustment_mid_c']:+.3f} C)"
    )
