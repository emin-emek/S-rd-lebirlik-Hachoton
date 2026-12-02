/**
 * EcoPulse Modül C — Gerçek Veri Tabanlı İklim, Asfalt & Ağaçlandırma Simülatörü
 *
 * Tüm girdiler repodaki doğrulanmış kaynaklardan gelir (sıfır sentetik veri):
 * - Uydu Rejimleri: landsat_real_lst_100m.csv (2023–2026 Yaz Ort., 2024-07-23, 2025-07-10, 2023-08-06)
 * - Asfalt & Serin Kaplama: real_data/asfalt_turleri_saha_soguma_verileri.csv (Schneider 2023, Materials 2021/2026, Coatings 2019, Buildings 2021)
 * - Ağaç Türleri & WUCOLS: 04_web_panel/data/ankara_agac_turleri.json (ABB, OGM 2025-2026, WUCOLS IV, TS 8146)
 * - Resmî Envanter: real_data/turkiye_asfalt_uretim_ve_envanter.csv & real_data/ankara_resmi_asfalt_envanteri.csv
 */

window.EcoScenario = (() => {
  const DEFAULTS = {
    regimeId: "summer_mean_2023_2026",
    pavementId: "coolseal",
    targetScope: "road_and_roof",
    speciesId: "celtis_australis",
    costAgac: 1200,   // TL/m²
    waterAgac: 180,   // L/m²/yıl
    costSerin: 650,   // TL/m²
    coveragePct: 100  // %10 - %100
  };

  let presets = null;
  let allMahalles = [];
  let currentMahalle = null;
  let lastComputed = null;
  let simChart = null;
  let onSimUpdateCb = null;

  // DOM refs
  let selRegime = null;
  let selPavement = null;
  let selScope = null;
  let selSpecies = null;
  let slCostAgac = null;
  let slWaterAgac = null;
  let slCostSerin = null;
  let slCoverage = null;

  function init(options = {}) {
    presets = options.simulationPresets || null;
    allMahalles = Array.isArray(options.allMahalles) ? options.allMahalles : [];
    onSimUpdateCb = typeof options.onSimulationUpdate === "function" ? options.onSimulationUpdate : null;

    selRegime = document.getElementById("sim-climate-regime");
    selPavement = document.getElementById("sim-pavement-type");
    selScope = document.getElementById("sim-target-scope");
    selSpecies = document.getElementById("sim-tree-species");
    slCostAgac = document.getElementById("sl-cost-agac");
    slWaterAgac = document.getElementById("sl-water-agac");
    slCostSerin = document.getElementById("sl-cost-serin");
    slCoverage = document.getElementById("sl-coverage");
    const resetBtn = document.getElementById("btn-reset-scenario");
    const showMapBtn = document.getElementById("btn-show-sim-map");

    populateStaticSelectors();
    renderOfficialAsphaltContext();

    if (selRegime) selRegime.addEventListener("change", recalculate);
    if (selScope) selScope.addEventListener("change", recalculate);
    if (selSpecies) {
      selSpecies.addEventListener("change", () => {
        const sp = getSelectedSpecies();
        if (sp && slWaterAgac && Number.isFinite(sp.wucols_estimated_l_m2_yr)) {
          const clamped = Math.max(50, Math.min(700, Math.round(sp.wucols_estimated_l_m2_yr / 10) * 10));
          slWaterAgac.value = clamped;
        }
        recalculate();
      });
    }
    if (selPavement) {
      selPavement.addEventListener("change", () => {
        const pav = getSelectedPavement();
        if (pav && slCostSerin && Number.isFinite(pav.default_cost_tl_m2)) {
          slCostSerin.value = Math.max(0, Math.min(1500, pav.default_cost_tl_m2));
        }
        recalculate();
      });
    }

    [slCostAgac, slWaterAgac, slCostSerin, slCoverage].forEach((el) => {
      if (el) el.addEventListener("input", recalculate);
    });

    if (resetBtn) {
      resetBtn.addEventListener("click", () => {
        if (selRegime) selRegime.value = DEFAULTS.regimeId;
        if (selPavement) selPavement.value = DEFAULTS.pavementId;
        if (selScope) selScope.value = DEFAULTS.targetScope;
        if (slCostAgac) slCostAgac.value = DEFAULTS.costAgac;
        if (slWaterAgac) slWaterAgac.value = DEFAULTS.waterAgac;
        if (slCostSerin) slCostSerin.value = DEFAULTS.costSerin;
        if (slCoverage) slCoverage.value = DEFAULTS.coveragePct;
        populateSpeciesSelector(currentMahalle?.mahalle_adi || currentMahalle?.mahalle_name || "Demetevler", true);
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

  function populateStaticSelectors() {
    if (!presets) return;

    if (selRegime && Array.isArray(presets.climate_regimes)) {
      selRegime.innerHTML = presets.climate_regimes
        .map((r) => `<option value="${r.id}">${r.label}</option>`)
        .join("");
      selRegime.value = DEFAULTS.regimeId;
    }

    if (selPavement && Array.isArray(presets.pavement_options)) {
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

    populateSpeciesSelector("Demetevler", true);
  }

  function populateSpeciesSelector(mahalleName, selectRecommended = false) {
    if (!selSpecies || !presets?.tree_catalog?.species) return;
    const list = presets.tree_catalog.species;
    const mLow = (mahalleName || "").toLowerCase();

    const recommended = [];
    const others = [];
    list.forEach((sp) => {
      const texts = (sp.recommended_ankara_textures || []).map((t) => t.toLowerCase());
      if (texts.some((t) => t.includes(mLow))) {
        recommended.push(sp);
      } else {
        others.push(sp);
      }
    });

    let html = "";
    if (recommended.length > 0) {
      html += `<optgroup label="★ ${mahalleName} Dokusuna Önerilen Türler">`;
      html += recommended
        .map((sp) => `<option value="${sp.id}">★ ${sp.turkish_name} (${sp.latin_name}) — Ks ${sp.wucols_ks_category}</option>`)
        .join("");
      html += "</optgroup>";
    }
    if (others.length > 0) {
      html += `<optgroup label="Diğer Doğrulanmış Ankara Türleri">`;
      html += others
        .map((sp) => `<option value="${sp.id}">${sp.turkish_name} (${sp.latin_name}) — Ks ${sp.wucols_ks_category}</option>`)
        .join("");
      html += "</optgroup>";
    }

    const prevVal = selSpecies.value;
    selSpecies.innerHTML = html;
    if (selectRecommended && recommended.length > 0) {
      selSpecies.value = recommended[0].id;
    } else if (prevVal && list.some((s) => s.id === prevVal)) {
      selSpecies.value = prevVal;
    }
  }

  function renderOfficialAsphaltContext() {
    const trBox = document.getElementById("sim-context-turkey");
    const ankBox = document.getElementById("sim-context-ankara");
    const ctx = presets?.official_asphalt_context;
    if (!ctx) return;

    if (trBox && Array.isArray(ctx.turkey_highlights)) {
      trBox.innerHTML = ctx.turkey_highlights
        .map((it) => `
          <div class="bg-white border border-slate-200 rounded px-2 py-1.5">
            <div class="text-[10px] text-slate-500">${it.label}</div>
            <div class="text-xs font-extrabold text-slate-900">${it.value}</div>
            <div class="text-[10px] text-slate-600 leading-tight mt-0.5">${it.detail}</div>
          </div>
        `)
        .join("");
    }
    if (ankBox && Array.isArray(ctx.ankara_highlights)) {
      ankBox.innerHTML = ctx.ankara_highlights
        .map((it) => `
          <div class="bg-white border border-slate-200 rounded px-2 py-1.5">
            <div class="text-[10px] text-slate-500">${it.label}</div>
            <div class="text-xs font-extrabold text-slate-900">${it.value}</div>
            <div class="text-[10px] text-slate-600 leading-tight mt-0.5">${it.detail}</div>
          </div>
        `)
        .join("");
    }
  }

  function getSelectedRegime() {
    if (!presets?.climate_regimes?.length) return null;
    const id = selRegime ? selRegime.value : DEFAULTS.regimeId;
    return presets.climate_regimes.find((r) => r.id === id) || presets.climate_regimes[0];
  }

  function getSelectedPavement() {
    if (!presets?.pavement_options?.length) return null;
    const id = selPavement ? selPavement.value : DEFAULTS.pavementId;
    return presets.pavement_options.find((p) => p.id === id) || presets.pavement_options[0];
  }

  function getSelectedSpecies() {
    if (!presets?.tree_catalog?.species?.length) return null;
    const id = selSpecies ? selSpecies.value : DEFAULTS.speciesId;
    return presets.tree_catalog.species.find((s) => s.id === id) || presets.tree_catalog.species[0];
  }

  function setMahalle(mahalleSummary) {
    const prevName = currentMahalle?.mahalle_adi || currentMahalle?.mahalle_name;
    currentMahalle = mahalleSummary;
    const newName = mahalleSummary?.mahalle_adi || mahalleSummary?.mahalle_name || "Demetevler";
    if (prevName !== newName) {
      populateSpeciesSelector(newName, true);
    }
    recalculate();
  }

  function computeMahalleMetrics(mSummary, regime, pav, targetScope, coverageFactor, costAgac, waterAgac, costSerin) {
    const mName = mSummary.mahalle_adi || mSummary.mahalle_name;
    const ws = mSummary.web_scenarios || {};
    const areas = mSummary.suitability_areas_m2 || {};

    const roadArea = Number(areas.road_parking_area_m2 ?? 0);
    const bldgArea = Number(areas.building_area_m2 ?? 0);
    const openArea = Number(areas.public_open_area_m2 ?? ws.agaclandirma?.suitable_area_m2 ?? 0);

    const baseAlanAgac = openArea;
    const baseAlanSerin = targetScope === "road_only"
      ? roadArea
      : Number(ws.serin_yuzey?.suitable_area_m2 ?? (roadArea + bldgArea));

    const totalSerinPool = Math.max(roadArea + bldgArea, 1);
    const basePopAgac = Number(ws.agaclandirma?.reached_pop ?? 0);
    const fullPopSerin = Number(ws.serin_yuzey?.reached_pop ?? mSummary.calibrated_pop_total ?? 0);
    const basePopSerin = targetScope === "road_only"
      ? fullPopSerin * Math.min(1, roadArea / totalSerinPool)
      : fullPopSerin;

    const alanAgac = baseAlanAgac * coverageFactor;
    const popAgac = Math.round(basePopAgac * coverageFactor);
    const alanSerin = baseAlanSerin * coverageFactor;
    const popSerin = Math.round(basePopSerin * coverageFactor);

    const maliyetAgac = alanAgac * costAgac;
    const suAgac = alanAgac * waterAgac;
    const maliyetSerin = alanSerin * costSerin;
    const suSerin = 0;

    const verimAgac = maliyetAgac > 0 ? Math.round(popAgac / (maliyetAgac / 1_000_000)) : 0;
    const verimSerin = maliyetSerin > 0 ? Math.round(popSerin / (maliyetSerin / 1_000_000)) : 0;

    const totalAreaM2 = Math.max((Number(mSummary.core_cells) || 225) * 10000, 100000);
    const agacCoverPct = (alanAgac / totalAreaM2) * 100;
    const serinCoverPct = (alanSerin / totalAreaM2) * 100;
    const serinShare = alanSerin / totalAreaM2;

    // 1. Ağaçlandırma soğuma bandı (He 2025: 0.029 °C/%, Wu 2024: 0.102 °C/%)
    const lstAgacMin = agacCoverPct * 0.029;
    const lstAgacMax = agacCoverPct * 0.102;
    const lstAgacMid = (lstAgacMin + lstAgacMax) / 2;
    const airAgacMin = lstAgacMin * 0.15;
    const airAgacMax = lstAgacMax * 0.30;
    const localParkMin = alanAgac > 0 ? 1.0 : 0;
    const localParkMax = alanAgac > 0 ? 2.5 : 0;

    // 2. Seçilen Asfalt / Serin Kaplama gerçek saha ölçüm bandı (delta_min_c / delta_max_c)
    const dMin = pav ? Number(pav.delta_min_c) : -4.0;
    const dMax = pav ? Number(pav.delta_max_c) : -10.0;
    const dMid = pav ? Number(pav.delta_mid_c) : -7.0;

    // Signed mahalle LST delta (negative = cooling, positive = warming e.g. porous_dry)
    const signedSerinA = serinShare * dMin;
    const signedSerinB = serinShare * dMax;
    const signedSerinLow = Math.min(signedSerinA, signedSerinB);
    const signedSerinHigh = Math.max(signedSerinA, signedSerinB);
    const signedSerinMid = serinShare * dMid;

    // Magnitude fields (kept backward-compatible for cooling displays & print report)
    const lstSerinMin = Math.abs(signedSerinLow) <= Math.abs(signedSerinHigh) ? Math.abs(signedSerinLow) : Math.abs(signedSerinHigh);
    const lstSerinMax = Math.max(Math.abs(signedSerinLow), Math.abs(signedSerinHigh));
    const surfaceSerinMin = alanSerin > 0 ? Math.min(Math.abs(dMin), Math.abs(dMax)) : 0;
    const surfaceSerinMax = alanSerin > 0 ? Math.max(Math.abs(dMin), Math.abs(dMax)) : 0;
    const airSerinMin = lstSerinMin * 0.15;
    const airSerinMax = lstSerinMax * 0.30;

    const regStats = regime?.mahalle_stats?.[mName];
    const baselineLst = regStats ? Number(regStats.mean_lst_c) : Number(mSummary.mean_lst_obs_c ?? 42.0);
    const combinedMidDelta = signedSerinMid - lstAgacMid;
    const simulatedLst = baselineLst + combinedMidDelta;

    return {
      mName,
      totalAreaM2,
      agacCoverPct, serinCoverPct,
      alanAgac, popAgac, maliyetAgac, suAgac, verimAgac,
      lstAgacMin, lstAgacMax, lstAgacMid, airAgacMin, airAgacMax, localParkMin, localParkMax,
      alanSerin, popSerin, maliyetSerin, suSerin, verimSerin,
      surfaceSerinMin, surfaceSerinMax,
      lstSerinMin, lstSerinMax,
      signedSerinLow, signedSerinHigh, signedSerinMid,
      airSerinMin, airSerinMax,
      baselineLst,
      simulatedLst,
      combinedMidDelta,
      isWarmingRisk: Boolean(pav?.is_warming_risk)
    };
  }

  function recalculate() {
    if (!currentMahalle) return;

    const regime = getSelectedRegime();
    const pav = getSelectedPavement();
    const sp = getSelectedSpecies();
    const targetScope = selScope ? selScope.value : DEFAULTS.targetScope;

    const costAgac = Number(slCostAgac ? slCostAgac.value : DEFAULTS.costAgac);
    const waterAgac = Number(slWaterAgac ? slWaterAgac.value : DEFAULTS.waterAgac);
    const costSerin = Number(slCostSerin ? slCostSerin.value : DEFAULTS.costSerin);
    const coveragePct = Number(slCoverage ? slCoverage.value : DEFAULTS.coveragePct);
    const coverageFactor = coveragePct / 100;

    setText("lbl-cost-agac", `${EcoUtils.fmtInt(costAgac)} TL/m²`);
    setText("lbl-water-agac", `${EcoUtils.fmtInt(waterAgac)} L/m²/yıl`);
    setText("lbl-cost-serin", `${EcoUtils.fmtInt(costSerin)} TL/m²`);
    setText("lbl-coverage", `%${coveragePct}`);

    // Meteorology & Regime Info Strip
    if (regime) {
      setText(
        "sim-regime-meta",
        `ERA5 T2m: ${EcoUtils.fmtDec(regime.era5_t2m_c, 1)} °C | Nem: %${EcoUtils.fmtInt(regime.era5_rh_pct)} | Rüzgar: ${EcoUtils.fmtDec(regime.era5_wind_ms, 1)} m/s | Güneş: ${EcoUtils.fmtInt(regime.era5_ssrd_wm2)} W/m²`
      );
      setText("sim-regime-desc", regime.description);
    }

    // Pavement citation & porous asphalt warning
    if (pav) {
      setText("sim-pavement-note", `${pav.note} (${pav.doi})`);
      const warnEl = document.getElementById("sim-porous-warning");
      if (warnEl) warnEl.classList.toggle("hidden", !pav.is_warming_risk);
    }

    // Current mahalle simulation calculation
    const cur = computeMahalleMetrics(
      currentMahalle,
      regime,
      pav,
      targetScope,
      coverageFactor,
      costAgac,
      waterAgac,
      costSerin
    );

    // Tree Species Card readout
    let estTrees = 0;
    if (sp) {
      estTrees = sp.crown_area_m2 > 0 ? Math.round(cur.alanAgac / sp.crown_area_m2) : 0;
      const crownLabel = (sp.crown_diameter_m_min && sp.crown_diameter_m_max)
        ? `${sp.crown_diameter_m_min}–${sp.crown_diameter_m_max} m (Ort. ${EcoUtils.fmtInt(sp.crown_area_m2)} m²)`
        : `~${EcoUtils.fmtDec(sp.crown_diameter_mid_m, 1)} m ref. (Ort. ${EcoUtils.fmtInt(sp.crown_area_m2)} m²)`;
      setText("sim-sp-crown", crownLabel);
      setText("sim-sp-count", `${EcoUtils.fmtInt(estTrees)} adet fidan`);
      setText("sim-sp-wucols", `${sp.wucols_ks_category} (~${EcoUtils.fmtInt(sp.wucols_estimated_l_m2_yr)} L/m²/yıl)`);
      setText("sim-sp-ogm", sp.ogm_price_small_tl || sp.ogm_price_large_tl || "OGM 2026 Bandı");
      setText("sim-sp-role", `${sp.cooling_role} • TS 8146 boru mesafesi ≥ ${EcoUtils.fmtDec(sp.ts8146_min_pipe_distance_m ?? 2.5, 1)} m.`);
    }

    lastComputed = {
      params: { costAgac, waterAgac, costSerin, coveragePct, regimeId: regime?.id, pavementId: pav?.id, targetScope },
      regimeLabel: regime?.short_label || regime?.label || "2023–2026 Yaz Ort.",
      pavementName: pav?.name || "Yüksek Albedolu Serin Kaplama (CoolSeal)",
      pavementDoi: pav?.doi || "",
      speciesName: sp?.turkish_name || "",
      speciesLatin: sp?.latin_name || "",
      estimatedTrees: estTrees,
      ...cur
    };

    // Update Summary KPI Cards
    setText("sc-card-lst-agac", `-${EcoUtils.fmtDec(cur.lstAgacMin, 2)} ila -${EcoUtils.fmtDec(cur.lstAgacMax, 2)} °C`);
    setText("sc-card-air-agac", `-${EcoUtils.fmtDec(cur.airAgacMin, 2)} ila -${EcoUtils.fmtDec(cur.airAgacMax, 2)} °C`);
    setText("sc-card-local-agac", `-${EcoUtils.fmtDec(cur.localParkMin, 1)} ila -${EcoUtils.fmtDec(cur.localParkMax, 1)} °C`);

    const fmtSignedRange = (lo, hi, isWarm) => {
      if (lo === 0 && hi === 0) return "0,00 °C";
      const sLo = `${lo > 0 ? "+" : ""}${EcoUtils.fmtDec(lo, 2)}`;
      const sHi = `${hi > 0 ? "+" : ""}${EcoUtils.fmtDec(hi, 2)}`;
      return isWarm ? `${sLo} ila ${sHi} °C` : `${sHi} ila ${sLo} °C`;
    };

    const lstSerinTxt = fmtSignedRange(cur.signedSerinLow, cur.signedSerinHigh, cur.isWarmingRisk);
    const surfSerinTxt = cur.alanSerin > 0 && (cur.surfaceSerinMin > 0 || cur.surfaceSerinMax > 0)
      ? (cur.isWarmingRisk
        ? `+${EcoUtils.fmtDec(cur.surfaceSerinMin, 1)} ila +${EcoUtils.fmtDec(cur.surfaceSerinMax, 1)} °C`
        : `-${EcoUtils.fmtDec(cur.surfaceSerinMin, 1)} ila -${EcoUtils.fmtDec(cur.surfaceSerinMax, 1)} °C`)
      : "0,0 °C";
    const airSerinTxt = (cur.airSerinMin === 0 && cur.airSerinMax === 0)
      ? "0,00 °C"
      : (cur.isWarmingRisk
        ? `+${EcoUtils.fmtDec(cur.airSerinMin, 2)} ila +${EcoUtils.fmtDec(cur.airSerinMax, 2)} °C`
        : `-${EcoUtils.fmtDec(cur.airSerinMin, 2)} ila -${EcoUtils.fmtDec(cur.airSerinMax, 2)} °C`);

    setText("sc-card-lst-serin", lstSerinTxt);
    setText("sc-card-air-serin", airSerinTxt);
    setText("sc-card-local-serin", surfSerinTxt);

    // Combined Neighborhood Baseline vs Simulated KPI Header
    setText("sim-base-lst", `${EcoUtils.fmtDec(cur.baselineLst, 2)} °C`);
    setText("sim-after-lst", `${EcoUtils.fmtDec(cur.simulatedLst, 2)} °C`);
    const netSign = cur.combinedMidDelta > 0.005 ? "+" : "";
    setText("sim-net-delta", `${netSign}${EcoUtils.fmtDec(cur.combinedMidDelta, 2)} °C`);
    const netEl = document.getElementById("sim-net-delta");
    if (netEl) {
      netEl.classList.toggle("text-red-400", cur.combinedMidDelta > 0.005);
      netEl.classList.toggle("text-teal-300", cur.combinedMidDelta <= 0.005);
    }

    // Update Comparison Table
    setText("sc-alan-agac", `${EcoUtils.fmtInt(cur.alanAgac)} m²`);
    setText("sc-alan-serin", `${EcoUtils.fmtInt(cur.alanSerin)} m²`);
    setText("sc-cover-agac", `+ %${EcoUtils.fmtDec(cur.agacCoverPct, 1)}`);
    setText("sc-cover-serin", `+ %${EcoUtils.fmtDec(cur.serinCoverPct, 1)}`);
    setText("sc-lst-range-agac", `-${EcoUtils.fmtDec(cur.lstAgacMin, 2)} ila -${EcoUtils.fmtDec(cur.lstAgacMax, 2)} °C`);
    setText("sc-lst-range-serin", lstSerinTxt);
    setText("sc-surface-agac", cur.alanAgac > 0 ? `-${EcoUtils.fmtDec(cur.localParkMin, 1)} ila -${EcoUtils.fmtDec(cur.localParkMax, 1)} °C (Park İçi)` : "0 °C");
    setText("sc-surface-serin", `${surfSerinTxt} (${cur.isWarmingRisk ? "Kuru Isınma!" : "Yüzey"})`);
    setText("sc-air-agac", `-${EcoUtils.fmtDec(cur.airAgacMin, 2)} ila -${EcoUtils.fmtDec(cur.airAgacMax, 2)} °C`);
    setText("sc-air-serin", airSerinTxt);
    setText("sc-pop-agac", `${EcoUtils.fmtInt(cur.popAgac)} kişi`);
    setText("sc-pop-serin", `${EcoUtils.fmtInt(cur.popSerin)} kişi`);
    setText("sc-yesil-agac", `+${EcoUtils.fmtInt(cur.alanAgac)} m²`);
    setText("sc-yesil-serin", "0 m²");
    setText("sc-mal-agac", `${EcoUtils.fmtInt(cur.maliyetAgac)} TL`);
    setText("sc-mal-serin", `${EcoUtils.fmtInt(cur.maliyetSerin)} TL`);
    setText("sc-su-agac", `${EcoUtils.fmtInt(cur.suAgac)} L/yıl`);
    setText("sc-su-serin", "0 L/yıl (Sulama Yok)");
    setText("sc-verim-agac", `${EcoUtils.fmtInt(cur.verimAgac)} kişi`);
    setText("sc-verim-serin", `${EcoUtils.fmtInt(cur.verimSerin)} kişi`);

    // Update 4-Mahalle Before/After Chart
    renderSimChart(regime, pav, targetScope, coverageFactor, costAgac, waterAgac, costSerin);

    // Push cell-level simulation formula to map
    if (onSimUpdateCb) {
      const cellMap = regime?.cell_lst || null;
      const dMid = pav ? Number(pav.delta_mid_c) : -6.9;
      onSimUpdateCb((cellNorm) => {
        const baseCell = (cellMap && Number.isFinite(cellMap[cellNorm.cell_id]))
          ? Number(cellMap[cellNorm.cell_id])
          : cellNorm.lst_obs_c;
        const cellImpArea = (targetScope === "road_only"
          ? cellNorm.road_parking_area_m2
          : (cellNorm.road_parking_area_m2 + cellNorm.building_area_m2)) * coverageFactor;
        const cellImpShare = Math.min(cellImpArea / 10000, 1.0);
        const cellGreenPct = Math.min((cellNorm.public_open_area_m2 * coverageFactor) / 10000, 1.0) * 100;
        const cellDeltaSerin = cellImpShare * dMid;
        const cellDeltaAgac = -(cellGreenPct * 0.0655);
        return {
          base_c: baseCell,
          sim_c: baseCell + cellDeltaSerin + cellDeltaAgac
        };
      });
    }
  }

  function renderSimChart(regime, pav, targetScope, coverageFactor, costAgac, waterAgac, costSerin) {
    const canvas = document.getElementById("simCompareChart");
    if (!canvas || typeof Chart === "undefined" || allMahalles.length === 0) return;

    const ordered = [...allMahalles].sort((a, b) => (a.priority_rank || 9) - (b.priority_rank || 9));
    const labels = [];
    const baseData = [];
    const simData = [];

    ordered.forEach((m) => {
      const res = computeMahalleMetrics(m, regime, pav, targetScope, coverageFactor, costAgac, waterAgac, costSerin);
      labels.push(res.mName);
      baseData.push(Number(res.baselineLst.toFixed(2)));
      simData.push(Number(res.simulatedLst.toFixed(2)));
    });

    if (simChart) {
      simChart.data.labels = labels;
      simChart.data.datasets[0].data = baseData;
      simChart.data.datasets[1].data = simData;
      simChart.data.datasets[1].backgroundColor = pav?.is_warming_risk ? "#dc2626" : "#0d9488";
      simChart.update("none");
      return;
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
            backgroundColor: pav?.is_warming_risk ? "#dc2626" : "#0d9488",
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
  }

  function setText(id, val) {
    const el = document.getElementById(id);
    if (el) el.textContent = val;
  }

  function selectSpecies(speciesId) {
    if (!selSpecies || !speciesId) return;
    selSpecies.value = speciesId;
    const sp = getSelectedSpecies();
    if (sp && slWaterAgac && Number.isFinite(sp.wucols_estimated_l_m2_yr)) {
      const clamped = Math.max(50, Math.min(700, Math.round(sp.wucols_estimated_l_m2_yr / 10) * 10));
      slWaterAgac.value = clamped;
    }
    recalculate();
  }

  function getLastComputed() {
    return lastComputed;
  }

  return { init, setMahalle, selectSpecies, recalculate, getLastComputed };
})();
