/**
 * EcoPulse Modül C — Dinamik Müdahale & Yüzey Sıcaklığı (LST) Senaryo Simülatörü
 *
 * Python referans motoru (`species_cooling_simulator.py`) ile birebir aynı
 * bilimsel denklemleri uygular (uydurma katsayı yoktur):
 * - Ağaçlandırma: Adet & Tür (ABB taç alanı, Konarska 2014 / Rahman 2020 gölgeleme,
 *   He 2025 & Wu 2024 LST bandı, Schwaab 2021 yapraklı/ibreli verimliliği, WUCOLS IV su)
 * - Serin Asfalt: m² & Hakemli kaplama türü (Schneider 2023, Materials 2021/2026, Coatings 2019, Buildings 2021)
 * - Serin Çatı: m² & CRRC 3 yıllık yaşlanmış albedo + Sentinel-2 + PVGIS-SARAH3 Haz-Ağu GHI
 * - Çift Sayım Önleme: Ağaç tacı–asfalt gölgeleme örtüşmesi + çoklu müdahale alt-toplamsallık (κ = f_union / f_sum)
 * - Mekânsal Dürüstlük: Parsel koordinatı yoksa mahalle çekirdek ölçeğinde homojen ΔLST (sahte piksel üretilmez)
 */

window.EcoScenario = (() => {
  const TREE_LST_MIN_PER_PCT = 0.029; // He (2025)
  const TREE_LST_MAX_PER_PCT = 0.102; // Wu (2024)
  const AIR_MIN_RATIO = 0.15;         // Li vd. (2025)
  const AIR_MAX_RATIO = 0.30;         // Li vd. (2025)

  const DEFAULTS = {
    regimeId: "summer_mean_2023_2026",
    pavementId: "coolseal",
    roofMaterialId: "elastomeric_white",
    roofScope: "shap_dark_025",
    speciesId: "celtis_australis",
    costAgac: 3275, // TL/ağaç (OGM 2025-2026 fidan + TS 8146 3 m² çukur/dikim)
    waterAgac: 525, // L/m²/yıl (WUCOLS IV; TS 8146 kök alanına uygulanır)
    costAsphalt: 650,
    costRoof: 450
  };

  let presets = null;
  let coolRoofData = null;
  let allMahalles = [];
  let currentMahalle = null;
  let lastComputed = null;
  let breakdownChart = null;
  let simChart = null;
  let onSimUpdateCb = null;
  let onRoofSyncCb = null;
  let isSyncingExternal = false;

  // Mahalle bazlı kullanıcı senaryo durumları (M01..M04)
  const mahalleStates = {};

  // DOM refs
  let selRegime = null;
  let selSpecies = null;
  let inpTreeCount = null;
  let slTreeCount = null;
  let selPavement = null;
  let inpAsphalt = null;
  let slAsphalt = null;
  let selRoofMat = null;
  let selRoofScope = null;
  let inpRoof = null;
  let slRoof = null;
  let slCostAgac = null;
  let slWaterAgac = null;
  let slCostSerin = null;
  let slCostRoof = null;

  function enrichSpecies(sp) {
    if (!sp) return null;
    const catNorm = String(sp.category || "").replace(/İ/g, "i").replace(/I/g, "i").replace(/ı/g, "i").toLowerCase();
    const isConifer = catNorm.startsWith("ibreli");
    const cMin = sp.crown_diameter_m_min;
    const cMax = sp.crown_diameter_m_max;
    const crownIsEstimated = sp.crown_is_estimated !== undefined
      ? Boolean(sp.crown_is_estimated)
      : (cMin === null || cMin === undefined) && (cMax === null || cMax === undefined);
    const dMin = cMin != null ? Number(cMin) : 6.0;
    const dMax = cMax != null ? Number(cMax) : dMin;
    const dMid = Number.isFinite(Number(sp.crown_diameter_mid_m)) ? Number(sp.crown_diameter_mid_m) : (dMin + dMax) / 2;
    const crownArea = Number.isFinite(Number(sp.crown_area_m2)) && Number(sp.crown_area_m2) > 0
      ? Number(sp.crown_area_m2)
      : Math.round(Math.PI * (dMid / 2) ** 2 * 10) / 10;
    const ksRng = Array.isArray(sp.wucols_ks_range) && sp.wucols_ks_range.length === 2 ? sp.wucols_ks_range : [0.4, 0.6];
    const ksMid = Number.isFinite(Number(sp.wucols_ks_mid)) ? Number(sp.wucols_ks_mid) : (Number(ksRng[0]) + Number(ksRng[1])) / 2;
    const wucolsWater = Number.isFinite(Number(sp.wucols_estimated_l_m2_yr))
      ? Number(sp.wucols_estimated_l_m2_yr)
      : Math.round(1050 * ksMid);
    const shadeMid = Number.isFinite(Number(sp.shade_factor_mid))
      ? Number(sp.shade_factor_mid)
      : (isConifer || sp.id === "robinia_pseudoacacia" || sp.id === "cercis_siliquastrum" ? 0.75 : 0.85);
    const effFactor = Number.isFinite(Number(sp.cooling_efficiency_factor))
      ? Number(sp.cooling_efficiency_factor)
      : (isConifer ? 0.75 : (ksMid < 0.45 ? 0.90 : 1.00));

    const rootPitM2 = Number.isFinite(Number(sp.ts8146_root_pit_m2))
      ? Number(sp.ts8146_root_pit_m2)
      : (dMid <= 5.0 ? 2.0 : 3.0);
    const ogmSeedlingTl = Number.isFinite(Number(sp.ogm_seedling_mid_tl)) ? Number(sp.ogm_seedling_mid_tl) : 500;
    const pitPrepTl = Number.isFinite(Number(sp.ts8146_pit_prep_tl)) ? Number(sp.ts8146_pit_prep_tl) : Math.round(rootPitM2 * 850);
    const defaultCostPerTree = Number.isFinite(Number(sp.default_cost_per_tree_tl))
      ? Number(sp.default_cost_per_tree_tl)
      : Math.round(ogmSeedlingTl + pitPrepTl);
    const defaultWaterPerTree = Number.isFinite(Number(sp.default_water_l_per_tree_yr))
      ? Number(sp.default_water_l_per_tree_yr)
      : Math.round(rootPitM2 * wucolsWater);

    return {
      ...sp,
      crown_diameter_mid_m: dMid,
      crown_area_m2: crownArea,
      crown_is_estimated: crownIsEstimated,
      wucols_ks_mid: ksMid,
      wucols_estimated_l_m2_yr: wucolsWater,
      ts8146_root_pit_m2: rootPitM2,
      ogm_seedling_mid_tl: ogmSeedlingTl,
      ts8146_pit_prep_tl: pitPrepTl,
      default_cost_per_tree_tl: defaultCostPerTree,
      default_water_l_per_tree_yr: defaultWaterPerTree,
      shade_factor_mid: shadeMid,
      cooling_efficiency_factor: effFactor
    };
  }

  function getRoofScopeInfo(mahalleCode, scopeMode) {
    const crM = coolRoofData?.by_code?.[mahalleCode];
    if (!crM?.funnel) {
      const m = allMahalles.find((x) => x.code === mahalleCode);
      const bldg = Number(m?.suitability_areas_m2?.building_area_m2 || 0);
      return {
        mode: scopeMode || "all_osm_roof",
        label: "OSM Bina Çatıları",
        maxAreaM2: bldg,
        currentAlbedo: 0.21,
        maxReachedPop: Number(m?.calibrated_pop_total || 0),
        ghiJja: 660
      };
    }
    const f = crM.funnel;
    const d025 = f.dark_threshold_025;
    const d030 = f.dark_threshold_030;
    const ghiJja = Number(crM.pvgis?.summer_jja_ghi_kwh_m2 || 660);

    if (scopeMode === "all_dark_025") {
      return {
        mode: "all_dark_025",
        label: "Tüm Büyük Koyu Çatılar (≥ 300 m², α < 0,25)",
        maxAreaM2: Number(d025.area_m2 || 0),
        currentAlbedo: Number(d025.mean_albedo || 0.21),
        maxReachedPop: Number(d025.reached_pop || 0),
        ghiJja
      };
    }
    if (scopeMode === "all_dark_030") {
      return {
        mode: "all_dark_030",
        label: "Genişletilmiş Koyu Eşik (≥ 300 m², α < 0,30)",
        maxAreaM2: Number(d030.area_m2 || 0),
        currentAlbedo: Number(d030.mean_albedo || 0.21),
        maxReachedPop: Number(d025.reached_pop || 0),
        ghiJja
      };
    }
    if (scopeMode === "all_osm_roof") {
      return {
        mode: "all_osm_roof",
        label: "Tüm OSM Bina Çatıları (Teorik Üst Sınır)",
        maxAreaM2: Number(f.total_roof_area_m2 || 0),
        currentAlbedo: Number(f.scale_eligible_mean_albedo || d025.mean_albedo || 0.21),
        maxReachedPop: Number(d025.reached_pop || 0),
        ghiJja
      };
    }
    return {
      mode: "shap_dark_025",
      label: "SHAP Öncelikli Koyu Çatı (r_NDBI ≥ %40, α < 0,25)",
      maxAreaM2: Number(d025.shap_r_ndbi_40_area_m2 || 0),
      currentAlbedo: Number(d025.shap_r_ndbi_40_mean_albedo || d025.mean_albedo || 0.21),
      maxReachedPop: Number(d025.shap_r_ndbi_40_reached_pop || 0),
      ghiJja
    };
  }

  function getRecommendedSpeciesId(mahalleName) {
    const list = presets?.tree_catalog?.species || [];
    if (!list.length) return DEFAULTS.speciesId;
    const mLow = String(mahalleName || "").toLowerCase();
    const match = list.find((sp) => (sp.recommended_ankara_textures || []).some((t) => t.toLowerCase().includes(mLow)));
    return match ? match.id : list[0].id;
  }

  function getSpeciesById(id) {
    const list = presets?.tree_catalog?.species || [];
    const found = list.find((s) => s.id === id) || list[0];
    return enrichSpecies(found);
  }

  function getPavementById(id) {
    const list = presets?.pavement_options || [];
    return list.find((p) => p.id === id) || list[0] || null;
  }

  function getRoofMaterialById(id) {
    const list = coolRoofData?.materials || [];
    return list.find((m) => m.id === id) || list[0] || {
      id: "elastomeric_white",
      short_name: "Beyaz Elastomerik Boya",
      aged_albedo: 0.70,
      default_cost_tl_m2: 450,
      roof_lst_delta_min_c: -7.0,
      roof_lst_delta_max_c: -12.0,
      crrc_class: "CRRC Rated",
      suitable_roof_types: "Düz/az eğimli teras ve kamu çatıları"
    };
  }

  function getRegimeById(id) {
    const list = presets?.climate_regimes || [];
    return list.find((r) => r.id === id) || list[0] || null;
  }

  function buildBalancedStateForMahalle(mSummary) {
    const code = mSummary.code || `M0${mSummary.mahalle_id}`;
    const mName = mSummary.mahalle_adi || mSummary.mahalle_name || "Demetevler";
    const spId = getRecommendedSpeciesId(mName);
    const sp = getSpeciesById(spId);
    const pav = getPavementById(DEFAULTS.pavementId);
    const roofMat = getRoofMaterialById(DEFAULTS.roofMaterialId);
    const roofScope = getRoofScopeInfo(code, DEFAULTS.roofScope);

    const openMax = Number(mSummary.suitability_areas_m2?.public_open_area_m2 || 0);
    const asphaltMax = Number(mSummary.suitability_areas_m2?.road_parking_area_m2 || 0);
    const roofMax = roofScope.maxAreaM2;
    const maxTrees = sp && sp.crown_area_m2 > 0 ? Math.floor(openMax / sp.crown_area_m2) : 0;

    return {
      speciesId: spId,
      treeCount: Math.round((maxTrees * 0.45) / 10) * 10,
      pavementId: DEFAULTS.pavementId,
      asphaltM2: Math.round((asphaltMax * 0.35) / 1000) * 1000,
      roofMaterialId: roofMat.id,
      roofScope: DEFAULTS.roofScope,
      roofM2: Math.round((roofMax * 0.50) / 1000) * 1000,
      costAgac: sp ? Number(sp.default_cost_per_tree_tl) : DEFAULTS.costAgac,
      waterAgac: sp ? Math.max(50, Math.min(800, Math.round(sp.wucols_estimated_l_m2_yr))) : DEFAULTS.waterAgac,
      costAsphalt: pav ? Number(pav.default_cost_tl_m2) : DEFAULTS.costAsphalt,
      costRoof: Number(roofMat.default_cost_tl_m2 || DEFAULTS.costRoof)
    };
  }

  function buildZeroStateForMahalle(mSummary, prevState) {
    const base = prevState || buildBalancedStateForMahalle(mSummary);
    return {
      ...base,
      treeCount: 0,
      asphaltM2: 0,
      roofM2: 0
    };
  }

  function ensureMahalleState(mSummary) {
    const code = mSummary.code || `M0${mSummary.mahalle_id}`;
    if (!mahalleStates[code]) {
      mahalleStates[code] = buildBalancedStateForMahalle(mSummary);
    }
    return mahalleStates[code];
  }

  function init(options = {}) {
    presets = options.simulationPresets || null;
    coolRoofData = options.coolRoofData || null;
    allMahalles = Array.isArray(options.allMahalles) ? options.allMahalles : [];
    onSimUpdateCb = typeof options.onSimulationUpdate === "function" ? options.onSimulationUpdate : null;
    onRoofSyncCb = typeof options.onRoofSync === "function" ? options.onRoofSync : null;

    selRegime = document.getElementById("sim-climate-regime");
    selSpecies = document.getElementById("sim-tree-species");
    inpTreeCount = document.getElementById("inp-tree-count");
    slTreeCount = document.getElementById("sl-tree-count");
    selPavement = document.getElementById("sim-pavement-type");
    inpAsphalt = document.getElementById("inp-asphalt-m2");
    slAsphalt = document.getElementById("sl-asphalt-m2");
    selRoofMat = document.getElementById("sim-roof-material");
    selRoofScope = document.getElementById("sim-roof-scope");
    inpRoof = document.getElementById("inp-roof-m2");
    slRoof = document.getElementById("sl-roof-m2");
    slCostAgac = document.getElementById("sl-cost-agac");
    slWaterAgac = document.getElementById("sl-water-agac");
    slCostSerin = document.getElementById("sl-cost-serin");
    slCostRoof = document.getElementById("sl-cost-roof");

    const resetBtn = document.getElementById("btn-reset-scenario");
    const presetBtn = document.getElementById("btn-preset-balanced");
    const showMapBtn = document.getElementById("btn-show-sim-map");

    // Initialize states for all 4 neighborhoods
    allMahalles.forEach((m) => ensureMahalleState(m));

    populateStaticSelectors();
    renderOfficialAsphaltContext();

    if (selRegime) selRegime.addEventListener("change", () => recalculate());

    // Tree controls
    if (selSpecies) {
      selSpecies.addEventListener("change", () => {
        if (!currentMahalle) return;
        const st = ensureMahalleState(currentMahalle);
        st.speciesId = selSpecies.value;
        const sp = getSpeciesById(st.speciesId);
        if (sp && slCostAgac && Number.isFinite(sp.default_cost_per_tree_tl)) {
          const clampedC = Math.max(500, Math.min(10000, Number(sp.default_cost_per_tree_tl)));
          st.costAgac = clampedC;
          slCostAgac.value = clampedC;
        }
        if (sp && slWaterAgac && Number.isFinite(sp.wucols_estimated_l_m2_yr)) {
          const clampedW = Math.max(50, Math.min(800, Math.round(sp.wucols_estimated_l_m2_yr)));
          st.waterAgac = clampedW;
          slWaterAgac.value = clampedW;
        }
        recalculate({ checkClampFromSpecies: true });
      });
    }

    if (inpTreeCount) {
      inpTreeCount.addEventListener("input", () => {
        if (!currentMahalle) return;
        const st = ensureMahalleState(currentMahalle);
        const raw = Number(inpTreeCount.value);
        st.treeCount = Number.isFinite(raw) ? Math.max(0, Math.round(raw)) : 0;
        recalculate({ rawTreeRequested: raw });
      });
    }
    if (slTreeCount) {
      slTreeCount.addEventListener("input", () => {
        if (!currentMahalle) return;
        const st = ensureMahalleState(currentMahalle);
        st.treeCount = Math.max(0, Math.round(Number(slTreeCount.value) || 0));
        recalculate();
      });
    }

    // Asphalt controls
    if (selPavement) {
      selPavement.addEventListener("change", () => {
        if (!currentMahalle) return;
        const st = ensureMahalleState(currentMahalle);
        st.pavementId = selPavement.value;
        const pav = getPavementById(st.pavementId);
        if (pav && slCostSerin && Number.isFinite(pav.default_cost_tl_m2)) {
          st.costAsphalt = Math.max(0, Math.min(1500, Number(pav.default_cost_tl_m2)));
          slCostSerin.value = st.costAsphalt;
        }
        recalculate();
      });
    }
    if (inpAsphalt) {
      inpAsphalt.addEventListener("input", () => {
        if (!currentMahalle) return;
        const st = ensureMahalleState(currentMahalle);
        const raw = Number(inpAsphalt.value);
        st.asphaltM2 = Number.isFinite(raw) ? Math.max(0, raw) : 0;
        recalculate({ rawAsphaltRequested: raw });
      });
    }
    if (slAsphalt) {
      slAsphalt.addEventListener("input", () => {
        if (!currentMahalle) return;
        const st = ensureMahalleState(currentMahalle);
        st.asphaltM2 = Math.max(0, Number(slAsphalt.value) || 0);
        recalculate();
      });
    }

    // Roof controls
    if (selRoofMat) {
      selRoofMat.addEventListener("change", () => {
        if (!currentMahalle) return;
        const st = ensureMahalleState(currentMahalle);
        st.roofMaterialId = selRoofMat.value;
        const mat = getRoofMaterialById(st.roofMaterialId);
        if (mat && slCostRoof) {
          st.costRoof = Number(mat.default_cost_tl_m2 || 450);
          slCostRoof.value = st.costRoof;
        }
        notifyRoofSync(st);
        recalculate();
      });
    }
    if (selRoofScope) {
      selRoofScope.addEventListener("change", () => {
        if (!currentMahalle) return;
        const st = ensureMahalleState(currentMahalle);
        st.roofScope = selRoofScope.value;
        notifyRoofSync(st);
        recalculate({ checkClampFromRoofScope: true });
      });
    }
    if (inpRoof) {
      inpRoof.addEventListener("input", () => {
        if (!currentMahalle) return;
        const st = ensureMahalleState(currentMahalle);
        const raw = Number(inpRoof.value);
        st.roofM2 = Number.isFinite(raw) ? Math.max(0, raw) : 0;
        recalculate({ rawRoofRequested: raw });
      });
    }
    if (slRoof) {
      slRoof.addEventListener("input", () => {
        if (!currentMahalle) return;
        const st = ensureMahalleState(currentMahalle);
        st.roofM2 = Math.max(0, Number(slRoof.value) || 0);
        recalculate();
      });
    }

    // Unit cost & water sliders
    if (slCostAgac) {
      slCostAgac.addEventListener("input", () => {
        if (!currentMahalle) return;
        ensureMahalleState(currentMahalle).costAgac = Number(slCostAgac.value);
        recalculate();
      });
    }
    if (slWaterAgac) {
      slWaterAgac.addEventListener("input", () => {
        if (!currentMahalle) return;
        ensureMahalleState(currentMahalle).waterAgac = Number(slWaterAgac.value);
        recalculate();
      });
    }
    if (slCostSerin) {
      slCostSerin.addEventListener("input", () => {
        if (!currentMahalle) return;
        ensureMahalleState(currentMahalle).costAsphalt = Number(slCostSerin.value);
        recalculate();
      });
    }
    if (slCostRoof) {
      slCostRoof.addEventListener("input", () => {
        if (!currentMahalle) return;
        const st = ensureMahalleState(currentMahalle);
        st.costRoof = Number(slCostRoof.value);
        notifyRoofSync(st);
        recalculate();
      });
    }

    // Action buttons
    if (resetBtn) {
      resetBtn.addEventListener("click", () => {
        if (!currentMahalle) return;
        const code = currentMahalle.code || `M0${currentMahalle.mahalle_id}`;
        mahalleStates[code] = buildZeroStateForMahalle(currentMahalle, mahalleStates[code]);
        syncInputsFromState(currentMahalle, mahalleStates[code]);
        recalculate();
      });
    }

    if (presetBtn) {
      presetBtn.addEventListener("click", () => {
        if (!currentMahalle) return;
        const code = currentMahalle.code || `M0${currentMahalle.mahalle_id}`;
        mahalleStates[code] = buildBalancedStateForMahalle(currentMahalle);
        syncInputsFromState(currentMahalle, mahalleStates[code]);
        notifyRoofSync(mahalleStates[code]);
        recalculate();
      });
    }

    if (showMapBtn) {
      showMapBtn.addEventListener("click", () => {
        if (window.EcoMap && typeof window.EcoMap.setAnalysisLayer === "function") {
          window.EcoMap.setAnalysisLayer("sim_lst_c");
        }
      });
    }
  }

  function notifyRoofSync(st) {
    if (isSyncingExternal || !onRoofSyncCb || !st) return;
    onRoofSyncCb({
      materialId: st.roofMaterialId,
      filterMode: st.roofScope,
      unitCost: st.costRoof
    });
  }

  function syncFromCoolRoofModule({ materialId, filterMode, unitCost }) {
    if (!currentMahalle) return;
    isSyncingExternal = true;
    try {
      const st = ensureMahalleState(currentMahalle);
      if (materialId && selRoofMat) {
        st.roofMaterialId = materialId;
        selRoofMat.value = materialId;
      }
      if (filterMode && selRoofScope) {
        st.roofScope = filterMode;
        selRoofScope.value = filterMode;
      }
      if (Number.isFinite(Number(unitCost)) && slCostRoof) {
        st.costRoof = Number(unitCost);
        slCostRoof.value = st.costRoof;
      }
      recalculate({ checkClampFromRoofScope: true });
    } finally {
      isSyncingExternal = false;
    }
  }

  function populateStaticSelectors() {
    if (presets && selRegime && Array.isArray(presets.climate_regimes)) {
      selRegime.innerHTML = presets.climate_regimes
        .map((r) => `<option value="${r.id}">${r.label}</option>`)
        .join("");
      selRegime.value = DEFAULTS.regimeId;
    }

    if (presets && selPavement && Array.isArray(presets.pavement_options)) {
      selPavement.innerHTML = presets.pavement_options
        .map((p) => {
          const tag = p.is_warming_risk
            ? ` (+${EcoUtils.fmtDec(p.delta_min_c, 1)} ila +${EcoUtils.fmtDec(p.delta_max_c, 1)} °C ISINMA)`
            : p.delta_min_c === 0 && p.delta_max_c === 0
              ? " (Baz 0,0 °C)"
              : ` (${EcoUtils.fmtDec(p.delta_min_c, 1)} ila ${EcoUtils.fmtDec(p.delta_max_c, 1)} °C)`;
          return `<option value="${p.id}">${p.name}${tag}</option>`;
        })
        .join("");
      selPavement.value = DEFAULTS.pavementId;
    }

    if (coolRoofData && selRoofMat && Array.isArray(coolRoofData.materials)) {
      selRoofMat.innerHTML = coolRoofData.materials
        .map((m) => `<option value="${m.id}">${m.short_name} (3 Yıllık α = ${EcoUtils.fmtDec(m.aged_albedo, 2)}, ${EcoUtils.fmtDec(m.roof_lst_delta_min_c, 1)} ila ${EcoUtils.fmtDec(m.roof_lst_delta_max_c, 1)} °C)</option>`)
        .join("");
      selRoofMat.value = DEFAULTS.roofMaterialId;
    }

    populateSpeciesSelector("Demetevler", DEFAULTS.speciesId);
  }

  function populateSpeciesSelector(mahalleName, targetSpeciesId = null) {
    if (!selSpecies || !presets?.tree_catalog?.species) return;
    const list = presets.tree_catalog.species.map(enrichSpecies);
    const mLow = (mahalleName || "").toLowerCase();

    const recommended = [];
    const others = [];
    list.forEach((sp) => {
      const texts = (sp.recommended_ankara_textures || []).map((t) => t.toLowerCase());
      if (texts.some((t) => t.includes(mLow))) recommended.push(sp);
      else others.push(sp);
    });

    const optLabel = (sp, star) => {
      const catShort = sp.category === "İbreli" ? "İbreli" : "Yapraklı";
      return `<option value="${sp.id}">${star ? "★ " : ""}${sp.turkish_name} (${sp.latin_name}) — ${catShort}, Taç ${EcoUtils.fmtInt(sp.crown_area_m2)} m²</option>`;
    };

    let html = "";
    if (recommended.length > 0) {
      html += `<optgroup label="★ ${mahalleName} Dokusuna Önerilen Türler">`;
      html += recommended.map((sp) => optLabel(sp, true)).join("");
      html += "</optgroup>";
    }
    if (others.length > 0) {
      html += `<optgroup label="Diğer Doğrulanmış Ankara Türleri">`;
      html += others.map((sp) => optLabel(sp, false)).join("");
      html += "</optgroup>";
    }

    selSpecies.innerHTML = html;
    if (targetSpeciesId && list.some((s) => s.id === targetSpeciesId)) {
      selSpecies.value = targetSpeciesId;
    } else if (recommended.length > 0) {
      selSpecies.value = recommended[0].id;
    }
  }

  function syncInputsFromState(mSummary, st) {
    const mName = mSummary.mahalle_adi || mSummary.mahalle_name || "Demetevler";
    populateSpeciesSelector(mName, st.speciesId);
    if (selPavement) selPavement.value = st.pavementId;
    if (selRoofMat) selRoofMat.value = st.roofMaterialId;
    if (selRoofScope) selRoofScope.value = st.roofScope;
    if (slCostAgac) slCostAgac.value = st.costAgac;
    if (slWaterAgac) slWaterAgac.value = st.waterAgac;
    if (slCostSerin) slCostSerin.value = st.costAsphalt;
    if (slCostRoof) slCostRoof.value = st.costRoof;
  }

  function renderOfficialAsphaltContext() {
    const trBox = document.getElementById("sim-context-turkey");
    const ankBox = document.getElementById("sim-context-ankara");
    const ctx = presets?.official_asphalt_context;
    if (!ctx) return;

    const renderList = (box, items) => {
      if (!box || !Array.isArray(items)) return;
      box.innerHTML = items.map((it) => `
        <div class="bg-white border border-slate-200 rounded px-2 py-1.5">
          <div class="text-[10px] text-slate-500">${it.label}</div>
          <div class="text-xs font-extrabold text-slate-900">${it.value}</div>
          <div class="text-[10px] text-slate-600 leading-tight mt-0.5">${it.detail}</div>
        </div>
      `).join("");
    };
    renderList(trBox, ctx.turkey_highlights);
    renderList(ankBox, ctx.ankara_highlights);
  }

  function setMahalle(mahalleSummary) {
    if (!mahalleSummary) return;
    const prevCode = currentMahalle?.code;
    currentMahalle = mahalleSummary;
    const st = ensureMahalleState(mahalleSummary);
    if (prevCode !== mahalleSummary.code) {
      syncInputsFromState(mahalleSummary, st);
    }
    recalculate();
  }

  /**
   * Saf bilimsel hesaplama çekirdeği (`species_cooling_simulator.py` ile 1:1 eşdeğer)
   */
  function computeScenario(mSummary, st, regimeObj) {
    const code = mSummary.code || `M0${mSummary.mahalle_id}`;
    const mName = mSummary.mahalle_adi || mSummary.mahalle_name || "Demetevler";
    const regime = regimeObj || getRegimeById(selRegime ? selRegime.value : DEFAULTS.regimeId);
    const sp = getSpeciesById(st.speciesId);
    const pav = getPavementById(st.pavementId);
    const roofMat = getRoofMaterialById(st.roofMaterialId);
    const roofScope = getRoofScopeInfo(code, st.roofScope);

    const areas = mSummary.suitability_areas_m2 || {};
    const ws = mSummary.web_scenarios || {};
    const crM = coolRoofData?.by_code?.[code];
    const coreAreaM2 = Number(crM?.core_area_m2 || (Number(mSummary.core_cells) || 225) * 10000);

    const maxOpenAreaM2 = Math.max(0, Number(areas.public_open_area_m2 ?? ws.agaclandirma?.suitable_area_m2 ?? 0));
    const maxAsphaltAreaM2 = Math.max(0, Number(areas.road_parking_area_m2 ?? 0));
    const totalBuildingAreaM2 = Math.max(0, Number(areas.building_area_m2 ?? crM?.funnel?.total_roof_area_m2 ?? 0));
    const maxRoofAreaM2 = Math.max(0, Math.min(roofScope.maxAreaM2, totalBuildingAreaM2 || roofScope.maxAreaM2));

    const crownAreaM2 = Math.max(1, Number(sp?.crown_area_m2 || 28.3));
    const maxTrees = Math.floor(maxOpenAreaM2 / crownAreaM2);

    // Kapasite sınırlama (Clamping)
    const reqTrees = Math.max(0, Math.round(Number(st.treeCount) || 0));
    const appliedTrees = Math.min(reqTrees, maxTrees);
    const treeClamped = reqTrees > maxTrees;

    const reqAsphalt = Math.max(0, Number(st.asphaltM2) || 0);
    const appliedAsphaltM2 = Math.min(reqAsphalt, maxAsphaltAreaM2);
    const asphaltClamped = reqAsphalt > maxAsphaltAreaM2;

    const reqRoof = Math.max(0, Number(st.roofM2) || 0);
    const appliedRoofM2 = Math.min(reqRoof, maxRoofAreaM2);
    const roofClamped = reqRoof > maxRoofAreaM2;

    const rootPitM2 = Number(sp?.ts8146_root_pit_m2 ?? 3.0);
    const unitCostTree = Math.max(0, Number(st.costAgac ?? sp?.default_cost_per_tree_tl ?? DEFAULTS.costAgac));
    const unitWaterTree = Math.max(0, Number(st.waterAgac ?? sp?.wucols_estimated_l_m2_yr ?? DEFAULTS.waterAgac));
    const unitCostAsphalt = Math.max(0, Number(st.costAsphalt ?? pav?.default_cost_tl_m2 ?? DEFAULTS.costAsphalt));
    const unitCostRoof = Math.max(0, Number(st.costRoof ?? roofMat.default_cost_tl_m2 ?? DEFAULTS.costRoof));

    const regStats = regime?.mahalle_stats?.[mName];
    const baselineLst = regStats ? Number(regStats.mean_lst_c) : Number(mSummary.mean_lst_obs_c ?? 42.0);

    // Nüfus tabanları
    const totalPop = Math.max(1, Number(mSummary.calibrated_pop_total || 1));
    const basePopTree = Number(ws.agaclandirma?.reached_pop ?? 0);
    const fullPopSerin = Number(ws.serin_yuzey?.reached_pop ?? totalPop);
    const roadRoofPool = Math.max(maxAsphaltAreaM2 + totalBuildingAreaM2, 1);
    const basePopAsphalt = Math.min(totalPop, fullPopSerin * Math.min(1, maxAsphaltAreaM2 / roadRoofPool));
    const basePopRoof = Math.min(totalPop, roofScope.maxReachedPop);

    // 1. AĞAÇLANDIRMA
    const appliedTreeAreaM2 = appliedTrees > 0 ? Math.min(appliedTrees * crownAreaM2, maxOpenAreaM2) : 0;
    const treeShare = appliedTreeAreaM2 / coreAreaM2;
    const treeCoverPct = treeShare * 100;
    const shadeFactor = Number(sp?.shade_factor_mid ?? 0.85);
    const effFactor = Number(sp?.cooling_efficiency_factor ?? 1.0);
    const shadedAreaM2 = appliedTreeAreaM2 * shadeFactor;

    const treeDeltaMin = appliedTrees > 0 ? -(treeCoverPct * TREE_LST_MIN_PER_PCT * effFactor) : 0;
    const treeDeltaMax = appliedTrees > 0 ? -(treeCoverPct * TREE_LST_MAX_PER_PCT * effFactor) : 0;
    const treeDeltaMid = (treeDeltaMin + treeDeltaMax) / 2;

    // Gerçekçi ağaç başı dikim maliyeti (OGM fidan + TS 8146 kök çukuru/işçilik)
    // ve TS 8146 sulanan kök bölgesi üzerinden WUCOLS IV yıllık sulama suyu:
    const treeCostTl = appliedTrees > 0 ? appliedTrees * unitCostTree : 0;
    const irrigatedRootAreaM2 = appliedTrees > 0 ? appliedTrees * rootPitM2 : 0;
    const treeWaterLYr = appliedTrees > 0 ? irrigatedRootAreaM2 * unitWaterTree : 0;
    const treePop = (appliedTrees > 0 && maxOpenAreaM2 > 0) ? Math.round(basePopTree * (appliedTreeAreaM2 / maxOpenAreaM2)) : 0;

    // 2. SERİN ASFALT
    const asphaltShare = appliedAsphaltM2 / coreAreaM2;
    const asphaltCoverPct = asphaltShare * 100;
    const pavDMin = pav ? Number(pav.delta_min_c) : -5.4;
    const pavDMax = pav ? Number(pav.delta_max_c) : -8.4;
    const pavDMid = pav ? Number(pav.delta_mid_c) : -6.9;

    const asphA = appliedAsphaltM2 > 0 ? asphaltShare * pavDMin : 0;
    const asphB = appliedAsphaltM2 > 0 ? asphaltShare * pavDMax : 0;
    const asphaltDeltaMin = Math.abs(asphA) <= Math.abs(asphB) ? asphA : asphB;
    const asphaltDeltaMax = Math.abs(asphA) <= Math.abs(asphB) ? asphB : asphA;
    const asphaltDeltaMid = appliedAsphaltM2 > 0 ? asphaltShare * pavDMid : 0;

    const asphaltCostTl = appliedAsphaltM2 > 0 ? appliedAsphaltM2 * unitCostAsphalt : 0;
    const asphaltWaterLYr = 0;
    const asphaltPop = (appliedAsphaltM2 > 0 && maxAsphaltAreaM2 > 0) ? Math.round(basePopAsphalt * (appliedAsphaltM2 / maxAsphaltAreaM2)) : 0;

    // 3. SERİN ÇATI
    const roofShare = appliedRoofM2 / coreAreaM2;
    const roofCoverPct = roofShare * 100;
    const currentAlbedo = roofScope.currentAlbedo;
    const agedAlbedo = Number(roofMat.aged_albedo ?? 0.70);
    const deltaAlpha = Math.max(0, agedAlbedo - currentAlbedo);
    const reflectedEnergyMwh = appliedRoofM2 > 0 ? (roofScope.ghiJja * deltaAlpha * appliedRoofM2) / 1000 : 0;

    let roofDeltaMin = 0;
    let roofDeltaMax = 0;
    let roofDeltaMid = 0;
    if (appliedRoofM2 > 0 && deltaAlpha > 0) {
      const rMin = Number(roofMat.roof_lst_delta_min_c ?? -7.0);
      const rMax = Number(roofMat.roof_lst_delta_max_c ?? -12.0);
      roofDeltaMin = roofShare * rMin;
      roofDeltaMax = roofShare * rMax;
      roofDeltaMid = roofShare * ((rMin + rMax) / 2);
    }

    const roofCostTl = appliedRoofM2 > 0 ? appliedRoofM2 * unitCostRoof : 0;
    const roofWaterLYr = 0;
    const roofPop = (appliedRoofM2 > 0 && maxRoofAreaM2 > 0) ? Math.round(basePopRoof * (appliedRoofM2 / maxRoofAreaM2)) : 0;

    // 4. BİRLEŞİK SENARYO & ÖRTÜŞME / ÇİFT SAYIM ÖNLEME
    const groundAreaM2 = Math.max(coreAreaM2 - totalBuildingAreaM2, 1);
    const pTreeGround = appliedTreeAreaM2 > 0 ? Math.min(1, appliedTreeAreaM2 / groundAreaM2) : 0;
    const asphaltShadeOverlapRatio = (appliedTreeAreaM2 > 0 && appliedAsphaltM2 > 0) ? pTreeGround * shadeFactor : 0;
    const effectiveAsphaltShare = asphaltShare * (1 - asphaltShadeOverlapRatio);

    const asphEffMin = asphaltDeltaMin * (1 - asphaltShadeOverlapRatio);
    const asphEffMid = asphaltDeltaMid * (1 - asphaltShadeOverlapRatio);
    const asphEffMax = asphaltDeltaMax * (1 - asphaltShadeOverlapRatio);

    const activeShares = [treeShare, effectiveAsphaltShare, roofShare].filter((x) => x > 0);
    const fSum = activeShares.reduce((a, b) => a + b, 0);
    const kappa = (activeShares.length <= 1 || fSum <= 0)
      ? 1.0
      : (1 - (1 - treeShare) * (1 - effectiveAsphaltShare) * (1 - roofShare)) / fSum;

    function combineDeltas(dTree, dAsphEff, dRoof) {
      const coolingTerms = [dTree, dAsphEff, dRoof].filter((v) => v < 0);
      const warmingTerms = [dTree, dAsphEff, dRoof].filter((v) => v > 0);
      const coolingSum = coolingTerms.reduce((a, b) => a + b, 0);
      const warmingSum = warmingTerms.reduce((a, b) => a + b, 0);
      if (coolingTerms.length >= 2) {
        const coolShares = [];
        if (dTree < 0) coolShares.push(treeShare);
        if (dAsphEff < 0) coolShares.push(effectiveAsphaltShare);
        if (dRoof < 0) coolShares.push(roofShare);
        const csSum = coolShares.reduce((a, b) => a + b, 0);
        const csUnion = 1 - coolShares.reduce((acc, s) => acc * (1 - s), 1);
        const coolKappa = csSum > 0 ? csUnion / csSum : 1.0;
        return coolingSum * coolKappa + warmingSum;
      }
      return coolingSum + warmingSum;
    }

    const isZero = appliedTrees === 0 && appliedAsphaltM2 === 0 && appliedRoofM2 === 0;
    const naiveSumMid = treeDeltaMid + asphaltDeltaMid + roofDeltaMid;
    const combinedDeltaMin = isZero ? 0 : combineDeltas(treeDeltaMin, asphEffMin, roofDeltaMin);
    const combinedDeltaMid = isZero ? 0 : combineDeltas(treeDeltaMid, asphEffMid, roofDeltaMid);
    const combinedDeltaMax = isZero ? 0 : combineDeltas(treeDeltaMax, asphEffMax, roofDeltaMax);
    const overlapAdjMid = isZero ? 0 : (combinedDeltaMid - naiveSumMid);

    const simulatedLst = baselineLst + combinedDeltaMid;
    const simBandLow = baselineLst + Math.min(combinedDeltaMin, combinedDeltaMax);
    const simBandHigh = baselineLst + Math.max(combinedDeltaMin, combinedDeltaMax);

    const totalCostTl = treeCostTl + asphaltCostTl + roofCostTl;
    const totalWaterLYr = treeWaterLYr + asphaltWaterLYr + roofWaterLYr;
    let combinedPop = 0;
    if (!isZero) {
      const p1 = Math.min(1, treePop / totalPop);
      const p2 = Math.min(1, asphaltPop / totalPop);
      const p3 = Math.min(1, roofPop / totalPop);
      combinedPop = Math.round(totalPop * (1 - (1 - p1) * (1 - p2) * (1 - p3)));
    }

    const mkAir = (dMin, dMax) => ({ min: dMin * AIR_MIN_RATIO, max: dMax * AIR_MAX_RATIO });

    return {
      code,
      mName,
      regimeLabel: regime?.short_label || regime?.label || "2023–2026 Yaz Ort.",
      coreAreaM2,
      calibratedPopTotal: Math.round(totalPop),
      baselineLst,
      simulatedLst,
      simBandLow,
      simBandHigh,
      isZero,
      capacities: {
        maxOpenAreaM2,
        maxTrees,
        maxAsphaltAreaM2,
        maxRoofAreaM2,
        roofScopeMode: roofScope.mode,
        roofScopeLabel: roofScope.label
      },
      clamping: { treeClamped, asphaltClamped, roofClamped },
      tree: {
        species: sp,
        count: appliedTrees,
        areaM2: appliedTreeAreaM2,
        irrigatedRootAreaM2,
        rootPitM2,
        unitCostPerTreeTl: unitCostTree,
        waterPerTreeLYr: rootPitM2 * unitWaterTree,
        shadedAreaM2,
        coverPct: treeCoverPct,
        capPct: maxOpenAreaM2 > 0 ? (appliedTreeAreaM2 / maxOpenAreaM2) * 100 : 0,
        deltaMin: treeDeltaMin,
        deltaMid: treeDeltaMid,
        deltaMax: treeDeltaMax,
        air: mkAir(treeDeltaMin, treeDeltaMax),
        costTl: treeCostTl,
        waterLYr: treeWaterLYr,
        pop: treePop
      },
      asphalt: {
        pavement: pav,
        isWarmingRisk: Boolean(pav?.is_warming_risk),
        areaM2: appliedAsphaltM2,
        coverPct: asphaltCoverPct,
        capPct: maxAsphaltAreaM2 > 0 ? (appliedAsphaltM2 / maxAsphaltAreaM2) * 100 : 0,
        deltaMin: asphaltDeltaMin,
        deltaMid: asphaltDeltaMid,
        deltaMax: asphaltDeltaMax,
        air: mkAir(asphaltDeltaMin, asphaltDeltaMax),
        costTl: asphaltCostTl,
        waterLYr: asphaltWaterLYr,
        pop: asphaltPop
      },
      roof: {
        material: roofMat,
        scope: roofScope,
        areaM2: appliedRoofM2,
        coverPct: roofCoverPct,
        capPct: maxRoofAreaM2 > 0 ? (appliedRoofM2 / maxRoofAreaM2) * 100 : 0,
        currentAlbedo,
        agedAlbedo,
        deltaAlpha,
        reflectedEnergyMwh,
        deltaMin: roofDeltaMin,
        deltaMid: roofDeltaMid,
        deltaMax: roofDeltaMax,
        air: mkAir(roofDeltaMin, roofDeltaMax),
        costTl: roofCostTl,
        waterLYr: roofWaterLYr,
        pop: roofPop
      },
      combined: {
        naiveSumMid,
        asphaltShadeOverlapPct: asphaltShadeOverlapRatio * 100,
        kappa,
        overlapAdjMid,
        deltaMin: combinedDeltaMin,
        deltaMid: combinedDeltaMid,
        deltaMax: combinedDeltaMax,
        air: mkAir(combinedDeltaMin, combinedDeltaMax),
        totalAreaM2: appliedTreeAreaM2 + appliedAsphaltM2 + appliedRoofM2,
        totalCoverPct: ((appliedTreeAreaM2 + appliedAsphaltM2 + appliedRoofM2) / coreAreaM2) * 100,
        totalCostTl,
        totalWaterLYr,
        totalWaterM3Yr: totalWaterLYr / 1000,
        pop: combinedPop,
        popPer1M: totalCostTl > 0 ? Math.round(combinedPop / (totalCostTl / 1_000_000)) : 0
      }
    };
  }

  function fmtSignedDelta(v, digits = 2) {
    if (!Number.isFinite(v) || Math.abs(v) < 0.0005) return "0,00 °C";
    const sign = v > 0 ? "+" : "";
    return `${sign}${EcoUtils.fmtDec(v, digits)} °C`;
  }

  function fmtDeltaBand(lo, hi) {
    if (Math.abs(lo) < 0.0005 && Math.abs(hi) < 0.0005) return "0,00 °C";
    const sA = `${lo > 0 ? "+" : ""}${EcoUtils.fmtDec(lo, 2)}`;
    const sB = `${hi > 0 ? "+" : ""}${EcoUtils.fmtDec(hi, 2)}`;
    return `${sA} ila ${sB} °C`;
  }

  function fmtWater(liters) {
    if (liters <= 0) return "0 L/yıl";
    if (liters >= 1_000_000) return `${EcoUtils.fmtDec(liters / 1000, 1)} m³/yıl`;
    return `${EcoUtils.fmtInt(liters)} L/yıl`;
  }

  function recalculate(meta = {}) {
    if (!currentMahalle) return;

    const st = ensureMahalleState(currentMahalle);
    const regime = getRegimeById(selRegime ? selRegime.value : DEFAULTS.regimeId);
    const cur = computeScenario(currentMahalle, st, regime);

    // Kapasite sınırlarını input & slider'lara kilitle
    if (slTreeCount) {
      slTreeCount.max = String(cur.capacities.maxTrees);
      slTreeCount.step = cur.capacities.maxTrees > 500 ? "10" : "5";
      slTreeCount.value = String(cur.tree.count);
    }
    if (inpTreeCount) {
      inpTreeCount.max = String(cur.capacities.maxTrees);
      inpTreeCount.value = String(cur.tree.count);
    }
    st.treeCount = cur.tree.count;

    const maxAsphInt = Math.floor(cur.capacities.maxAsphaltAreaM2);
    const dispAsphInt = Math.min(maxAsphInt, Math.round(cur.asphalt.areaM2));
    if (slAsphalt) {
      slAsphalt.max = String(maxAsphInt);
      slAsphalt.value = String(dispAsphInt);
    }
    if (inpAsphalt) {
      inpAsphalt.max = String(maxAsphInt);
      inpAsphalt.value = String(dispAsphInt);
    }
    st.asphaltM2 = cur.asphalt.areaM2;

    const maxRoofInt = Math.floor(cur.capacities.maxRoofAreaM2);
    const dispRoofInt = Math.min(maxRoofInt, Math.round(cur.roof.areaM2));
    if (slRoof) {
      slRoof.max = String(maxRoofInt);
      slRoof.value = String(dispRoofInt);
    }
    if (inpRoof) {
      inpRoof.max = String(maxRoofInt);
      inpRoof.value = String(dispRoofInt);
    }
    st.roofM2 = cur.roof.areaM2;

    // Kapasite aşım uyarıları
    toggleClampAlert(
      "sim-clamp-tree",
      cur.clamping.treeClamped || (Number(meta.rawTreeRequested) > cur.capacities.maxTrees),
      `Kapasite sınırı uygulandı: ${cur.mName} OSM açık alan kapasitesi (${EcoUtils.fmtInt(cur.capacities.maxOpenAreaM2)} m²) bu tür için en fazla ${EcoUtils.fmtInt(cur.capacities.maxTrees)} ağaç destekler.`
    );
    toggleClampAlert(
      "sim-clamp-asphalt",
      cur.clamping.asphaltClamped || (Number(meta.rawAsphaltRequested) > cur.capacities.maxAsphaltAreaM2),
      `Kapasite sınırı uygulandı: ${cur.mName} OSM yol & otopark alanı en fazla ${EcoUtils.fmtInt(cur.capacities.maxAsphaltAreaM2)} m²'dir.`
    );
    toggleClampAlert(
      "sim-clamp-roof",
      cur.clamping.roofClamped || (Number(meta.rawRoofRequested) > cur.capacities.maxRoofAreaM2),
      `Kapasite sınırı uygulandı: Seçili çatı kapsamı (${cur.capacities.roofScopeLabel}) en fazla ${EcoUtils.fmtInt(cur.capacities.maxRoofAreaM2)} m²'dir.`
    );

    // Birim etiketler
    setText("lbl-cost-agac", `${EcoUtils.fmtInt(st.costAgac)} TL/ağaç`);
    setText("lbl-water-agac", `${EcoUtils.fmtInt(st.waterAgac)} L/m²/yıl (${EcoUtils.fmtInt(cur.tree.waterPerTreeLYr)} L/ağaç)`);
    setText("lbl-cost-serin", `${EcoUtils.fmtInt(st.costAsphalt)} TL/m²`);
    setText("lbl-cost-roof", `${EcoUtils.fmtInt(st.costRoof)} TL/m²`);

    // İklim rejimi şeridi
    if (regime) {
      setText(
        "sim-regime-meta",
        `ERA5 T2m: ${EcoUtils.fmtDec(regime.era5_t2m_c, 1)} °C | Nem: %${EcoUtils.fmtInt(regime.era5_rh_pct)} | Rüzgar: ${EcoUtils.fmtDec(regime.era5_wind_ms, 1)} m/s | Güneş: ${EcoUtils.fmtInt(regime.era5_ssrd_wm2)} W/m²`
      );
      setText("sim-regime-desc", regime.description);
    }

    // Ağaç bloğu detayları
    const sp = cur.tree.species;
    setText("sim-tree-cap-badge", `Maks: ${EcoUtils.fmtInt(cur.capacities.maxTrees)} adet (${EcoUtils.fmtInt(cur.capacities.maxOpenAreaM2)} m²)`);
    const treeSubEl = document.getElementById("sim-tree-area-sub");
    if (treeSubEl) {
      treeSubEl.innerHTML = `<span>Taç: <strong>${EcoUtils.fmtInt(cur.tree.areaM2)} m²</strong> (%${EcoUtils.fmtDec(cur.tree.capPct, 1)} kap.)</span><span>Gölge: <strong>${EcoUtils.fmtInt(cur.tree.shadedAreaM2)} m²</strong></span>`;
    }
    if (sp) {
      const crownLabel = !sp.crown_is_estimated && sp.crown_diameter_m_min && sp.crown_diameter_m_max
        ? `${sp.crown_diameter_m_min}–${sp.crown_diameter_m_max} m (${EcoUtils.fmtInt(sp.crown_area_m2)} m² • %${Math.round(sp.shade_factor_mid * 100)} gölge)`
        : `~${EcoUtils.fmtDec(sp.crown_diameter_mid_m, 1)} m ref.* (${EcoUtils.fmtInt(sp.crown_area_m2)} m² • %${Math.round(sp.shade_factor_mid * 100)} gölge)`;
      setText("sim-sp-crown", crownLabel);
      setText("sim-sp-eff", `${sp.category} • η = ${EcoUtils.fmtDec(sp.cooling_efficiency_factor, 2)} (He/Wu × Schwaab)`);
      setText("sim-sp-wucols", `${sp.wucols_ks_category} • ~${EcoUtils.fmtInt(cur.tree.waterPerTreeLYr)} L/ağaç/yıl (${EcoUtils.fmtInt(cur.tree.rootPitM2)} m² kök)`);
      setText("sim-sp-ogm", `${EcoUtils.fmtInt(cur.tree.unitCostPerTreeTl)} TL/ağaç (${EcoUtils.fmtInt(sp.ogm_seedling_mid_tl)} TL fidan + ${EcoUtils.fmtInt(sp.ts8146_pit_prep_tl)} TL TS 8146)`);
      setText(
        "sim-sp-role",
        `${sp.cooling_role} • TS 8146 boru mesafesi ≥ ${EcoUtils.fmtDec(sp.ts8146_min_pipe_distance_m ?? 2.5, 1)} m.${sp.crown_is_estimated ? " (*ABB PDF'inde taç çapı bulunmadığı için 6 m referans çap kullanıldı.)" : ""}`
      );
    }

    // Asfalt bloğu detayları
    const pav = cur.asphalt.pavement;
    setText("sim-asphalt-cap-badge", `Maks: ${EcoUtils.fmtInt(cur.capacities.maxAsphaltAreaM2)} m²`);
    const asphSubEl = document.getElementById("sim-asphalt-sub");
    if (asphSubEl) {
      asphSubEl.innerHTML = `<span>OSM Yol/Otopark: <strong>%${EcoUtils.fmtDec(cur.asphalt.capPct, 1)}</strong></span><span>Tekil ΔLST: <strong>${fmtSignedDelta(cur.asphalt.deltaMid)}</strong></span>`;
    }
    if (pav) {
      setText("sim-pavement-note", `${pav.note} (${pav.doi})`);
      const warnEl = document.getElementById("sim-porous-warning");
      if (warnEl) warnEl.classList.toggle("hidden", !pav.is_warming_risk);
    }

    // Serin çatı bloğu detayları
    setText("sim-roof-cap-badge", `Maks: ${EcoUtils.fmtInt(cur.capacities.maxRoofAreaM2)} m²`);
    const roofSubEl = document.getElementById("sim-roof-sub");
    if (roofSubEl) {
      roofSubEl.innerHTML = `<span>Uygun Çatı: <strong>%${EcoUtils.fmtDec(cur.roof.capPct, 1)}</strong> (Δα +${EcoUtils.fmtDec(cur.roof.deltaAlpha, 3)})</span><span>Yaz Yansıtılan: <strong>${EcoUtils.fmtDec(cur.roof.reflectedEnergyMwh, 1)} MWh</strong></span>`;
    }
    setText(
      "sim-roof-note",
      `${cur.roof.material.crrc_class} • Mevcut S2 α = ${EcoUtils.fmtDec(cur.roof.currentAlbedo, 3)} → 3 Yıllık Yaşlanmış α = ${EcoUtils.fmtDec(cur.roof.agedAlbedo, 2)} • PVGIS Haz–Ağu GHI: ${EcoUtils.fmtDec(cur.roof.scope.ghiJja, 1)} kWh/m².`
    );

    // Üst 4 KPI Kartı (LST ≠ Hava net ayrımıyla)
    setText("sim-base-lst", `${EcoUtils.fmtDec(cur.baselineLst, 2)} °C`);
    setText("sim-after-lst", `${EcoUtils.fmtDec(cur.simulatedLst, 2)} °C`);
    setText("sim-after-band", cur.isZero ? "Müdahale yok (Baz LST)" : `Band: ${EcoUtils.fmtDec(cur.simBandLow, 2)}–${EcoUtils.fmtDec(cur.simBandHigh, 2)} °C`);
    setText("sim-net-delta", fmtSignedDelta(cur.combined.deltaMid));
    setText("sim-net-band", cur.isZero ? "0 müdahale → 0,00 °C değişim" : `Band: ${fmtDeltaBand(cur.combined.deltaMin, cur.combined.deltaMax)}`);
    setText("sim-air-delta", fmtDeltaBand(cur.combined.air.min, cur.combined.air.max));

    const netEl = document.getElementById("sim-net-delta");
    if (netEl) {
      netEl.classList.toggle("text-red-400", cur.combined.deltaMid > 0.005);
      netEl.classList.toggle("text-teal-300", cur.combined.deltaMid <= 0.005);
    }

    // Örtüşme & Çift Sayım Önleme Özeti
    const ovEl = document.getElementById("sim-overlap-summary");
    if (ovEl) {
      if (cur.isZero) {
        ovEl.textContent = "Tüm müdahaleler 0 olduğu için sıcaklık değişimi, maliyet, su tüketimi ve örtüşme düzeltmesi sıfırdır.";
      } else {
        ovEl.innerHTML =
          `Naif toplam: <strong>${fmtSignedDelta(cur.combined.naiveSumMid)}</strong> → ` +
          `Net birleşik: <strong>${fmtSignedDelta(cur.combined.deltaMid)}</strong> ` +
          `(Çift sayım düzeltmesi: <strong>${fmtSignedDelta(cur.combined.overlapAdjMid)}</strong>). ` +
          `Ağaç–Asfalt gölgeleme örtüşmesi: <strong>%${EcoUtils.fmtDec(cur.combined.asphaltShadeOverlapPct, 1)}</strong> • ` +
          `Çoklu müdahale birleşim katsayısı (Krayenhoff 2021): <strong>κ = ${EcoUtils.fmtDec(cur.combined.kappa, 3)}</strong>.`;
      }
    }

    // 4 Sütunlu Karşılaştırma Tablosu
    setText("sc-alan-agac", `${EcoUtils.fmtInt(cur.tree.count)} adet (${EcoUtils.fmtInt(cur.tree.areaM2)} m²)`);
    setText("sc-alan-asfalt", `${EcoUtils.fmtInt(cur.asphalt.areaM2)} m²`);
    setText("sc-alan-cati", `${EcoUtils.fmtInt(cur.roof.areaM2)} m²`);
    setText("sc-alan-birlesik", `${EcoUtils.fmtInt(cur.combined.totalAreaM2)} m²`);

    setText("sc-cover-agac", `%${EcoUtils.fmtDec(cur.tree.capPct, 0)} / +%${EcoUtils.fmtDec(cur.tree.coverPct, 1)}`);
    setText("sc-cover-asfalt", `%${EcoUtils.fmtDec(cur.asphalt.capPct, 0)} / +%${EcoUtils.fmtDec(cur.asphalt.coverPct, 1)}`);
    setText("sc-cover-cati", `%${EcoUtils.fmtDec(cur.roof.capPct, 0)} / +%${EcoUtils.fmtDec(cur.roof.coverPct, 1)}`);
    setText("sc-cover-birlesik", `+%${EcoUtils.fmtDec(cur.combined.totalCoverPct, 1)} alan`);

    setText("sc-lst-mid-agac", fmtSignedDelta(cur.tree.deltaMid));
    setText("sc-lst-mid-asfalt", fmtSignedDelta(cur.asphalt.deltaMid));
    setText("sc-lst-mid-cati", fmtSignedDelta(cur.roof.deltaMid));
    setText("sc-lst-mid-birlesik", fmtSignedDelta(cur.combined.deltaMid));

    setText("sc-lst-range-agac", fmtDeltaBand(cur.tree.deltaMin, cur.tree.deltaMax));
    setText("sc-lst-range-asfalt", fmtDeltaBand(cur.asphalt.deltaMin, cur.asphalt.deltaMax));
    setText("sc-lst-range-cati", fmtDeltaBand(cur.roof.deltaMin, cur.roof.deltaMax));
    setText("sc-lst-range-birlesik", fmtDeltaBand(cur.combined.deltaMin, cur.combined.deltaMax));

    setText("sc-air-agac", fmtDeltaBand(cur.tree.air.min, cur.tree.air.max));
    setText("sc-air-asfalt", fmtDeltaBand(cur.asphalt.air.min, cur.asphalt.air.max));
    setText("sc-air-cati", fmtDeltaBand(cur.roof.air.min, cur.roof.air.max));
    setText("sc-air-birlesik", fmtDeltaBand(cur.combined.air.min, cur.combined.air.max));

    setText("sc-mal-agac", `${EcoUtils.fmtInt(cur.tree.costTl)} TL`);
    setText("sc-mal-asfalt", `${EcoUtils.fmtInt(cur.asphalt.costTl)} TL`);
    setText("sc-mal-cati", `${EcoUtils.fmtInt(cur.roof.costTl)} TL`);
    setText("sc-mal-birlesik", `${EcoUtils.fmtInt(cur.combined.totalCostTl)} TL`);

    setText("sc-su-agac", fmtWater(cur.tree.waterLYr));
    setText("sc-su-asfalt", "0 L/yıl");
    setText("sc-su-cati", "0 L/yıl");
    setText("sc-su-birlesik", fmtWater(cur.combined.totalWaterLYr));

    setText("sc-pop-agac", `${EcoUtils.fmtInt(cur.tree.pop)} kişi`);
    setText("sc-pop-asfalt", `${EcoUtils.fmtInt(cur.asphalt.pop)} kişi`);
    setText("sc-pop-cati", `${EcoUtils.fmtInt(cur.roof.pop)} kişi`);
    setText("sc-pop-birlesik", `${EcoUtils.fmtInt(cur.combined.pop)} kişi`);

    setText("sc-mwh-cati", `${EcoUtils.fmtDec(cur.roof.reflectedEnergyMwh, 1)} MWh`);
    setText("sc-mwh-birlesik", `${EcoUtils.fmtDec(cur.roof.reflectedEnergyMwh, 1)} MWh`);

    lastComputed = {
      params: { ...st, regimeId: regime?.id },
      ...cur
    };

    // Grafikler
    renderBreakdownChart(cur);
    const allResultsByCode = renderSimChart(regime);

    // Haritayı güncelle — MEKÂNSAL DÜRÜSTLÜK: parsel koordinatı olmadığı için
    // çekirdek hücrelerde mahalle ölçeğinde homojen ΔLST uygulanır (sahte piksel üretilmez).
    if (onSimUpdateCb) {
      const cellMap = regime?.cell_lst || null;
      onSimUpdateCb(
        (cellNorm) => {
          const baseCell = (cellMap && Number.isFinite(cellMap[cellNorm.cell_id]))
            ? Number(cellMap[cellNorm.cell_id])
            : cellNorm.lst_obs_c;
          const mRes = allResultsByCode[cellNorm.mahalle_id];
          // Yalnızca mahalle çekirdek hücrelerine (is_buffer === 0) mahalle ölçeği ΔLST uygula
          const deltaCell = (!cellNorm.is_buffer && mRes) ? mRes.combined.deltaMid : 0;
          return {
            base_c: baseCell,
            sim_c: baseCell + deltaCell,
            delta_c: deltaCell
          };
        },
        {
          activeMahalleCode: cur.code,
          activeMahalleName: cur.mName,
          baselineLst: cur.baselineLst,
          simulatedLst: cur.simulatedLst,
          deltaMid: cur.combined.deltaMid,
          isZero: cur.isZero
        }
      );
    }
  }

  function renderBreakdownChart(cur) {
    const canvas = document.getElementById("simBreakdownChart");
    if (!canvas || typeof Chart === "undefined") return;

    const labels = ["Ağaçlandırma", "Serin Asfalt", "Serin Çatı", "Örtüşme Düz.", "Birleşik Net"];
    const values = [
      Number(cur.tree.deltaMid.toFixed(3)),
      Number(cur.asphalt.deltaMid.toFixed(3)),
      Number(cur.roof.deltaMid.toFixed(3)),
      Number(cur.combined.overlapAdjMid.toFixed(3)),
      Number(cur.combined.deltaMid.toFixed(3))
    ];
    const colors = [
      "#059669",
      cur.asphalt.deltaMid > 0.005 ? "#dc2626" : "#475569",
      "#0284c7",
      "#6366f1",
      cur.combined.deltaMid > 0.005 ? "#b91c1c" : "#0f766e"
    ];

    if (breakdownChart) {
      breakdownChart.data.labels = labels;
      breakdownChart.data.datasets[0].data = values;
      breakdownChart.data.datasets[0].backgroundColor = colors;
      breakdownChart.update("none");
      return;
    }

    breakdownChart = new Chart(canvas.getContext("2d"), {
      type: "bar",
      data: {
        labels,
        datasets: [
          {
            label: "ΔLST (°C)",
            data: values,
            backgroundColor: colors,
            borderRadius: 4
          }
        ]
      },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: (ctx) => ` ${fmtSignedDelta(ctx.raw, 3)}`
            }
          }
        },
        scales: {
          x: {
            ticks: { font: { size: 10 }, callback: (v) => `${v > 0 ? "+" : ""}${v}°` },
            grid: { color: "#e2e8f0" }
          },
          y: {
            ticks: { font: { size: 10, weight: "600" }, color: "#1e293b" },
            grid: { display: false }
          }
        }
      }
    });
  }

  function renderSimChart(regime) {
    const byCode = {};
    const ordered = [...allMahalles].sort((a, b) => (a.priority_rank || 9) - (b.priority_rank || 9));
    const labels = [];
    const baseData = [];
    const simData = [];

    ordered.forEach((m) => {
      const st = ensureMahalleState(m);
      const res = computeScenario(m, st, regime);
      byCode[res.code] = res;
      labels.push(res.mName);
      baseData.push(Number(res.baselineLst.toFixed(2)));
      simData.push(Number(res.simulatedLst.toFixed(2)));
    });

    const canvas = document.getElementById("simCompareChart");
    if (!canvas || typeof Chart === "undefined" || allMahalles.length === 0) return byCode;

    const simColors = ordered.map((m) => {
      const r = byCode[m.code];
      return r && r.combined.deltaMid > 0.005 ? "#dc2626" : "#0d9488";
    });

    if (simChart) {
      simChart.data.labels = labels;
      simChart.data.datasets[0].data = baseData;
      simChart.data.datasets[1].data = simData;
      simChart.data.datasets[1].backgroundColor = simColors;
      simChart.update("none");
      return byCode;
    }

    simChart = new Chart(canvas.getContext("2d"), {
      type: "bar",
      data: {
        labels,
        datasets: [
          {
            label: "Baz Gerçek LST (°C)",
            data: baseData,
            backgroundColor: "#f97316",
            borderRadius: 4
          },
          {
            label: "Simüle LST (°C)",
            data: simData,
            backgroundColor: simColors,
            borderRadius: 4
          }
        ]
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { position: "bottom", labels: { boxWidth: 10, font: { size: 10 } } },
          tooltip: {
            callbacks: {
              label: (ctx) => `${ctx.dataset.label}: ${EcoUtils.fmtDec(ctx.raw, 2)} °C`
            }
          }
        },
        scales: {
          y: {
            suggestedMin: 34,
            suggestedMax: 54,
            ticks: { font: { size: 10 }, callback: (v) => `${v}°` }
          },
          x: {
            ticks: { font: { size: 10, weight: "bold" } },
            grid: { display: false }
          }
        }
      }
    });

    return byCode;
  }

  function toggleClampAlert(id, show, msg) {
    const el = document.getElementById(id);
    if (!el) return;
    if (show) {
      el.textContent = msg;
      el.classList.remove("hidden");
    } else {
      el.classList.add("hidden");
    }
  }

  function setText(id, val) {
    const el = document.getElementById(id);
    if (el) el.textContent = val;
  }

  function selectSpecies(speciesId) {
    if (!selSpecies || !speciesId || !currentMahalle) return;
    selSpecies.value = speciesId;
    const st = ensureMahalleState(currentMahalle);
    st.speciesId = speciesId;
    const sp = getSpeciesById(speciesId);
    if (sp && slCostAgac && Number.isFinite(sp.default_cost_per_tree_tl)) {
      const clampedC = Math.max(500, Math.min(10000, Number(sp.default_cost_per_tree_tl)));
      st.costAgac = clampedC;
      slCostAgac.value = clampedC;
    }
    if (sp && slWaterAgac && Number.isFinite(sp.wucols_estimated_l_m2_yr)) {
      const clamped = Math.max(50, Math.min(800, Math.round(sp.wucols_estimated_l_m2_yr)));
      st.waterAgac = clamped;
      slWaterAgac.value = clamped;
    }
    recalculate({ checkClampFromSpecies: true });
  }

  function resizeCharts() {
    if (breakdownChart) breakdownChart.resize();
    if (simChart) simChart.resize();
  }

  function getLastComputed() {
    return lastComputed;
  }

  return {
    init,
    setMahalle,
    selectSpecies,
    syncFromCoolRoofModule,
    computeScenario,
    recalculate,
    resizeCharts,
    getLastComputed
  };
})();
