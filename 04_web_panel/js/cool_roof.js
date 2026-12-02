/**
 * EcoPulse Modül C1 — %100 Gerçek Veri Tabanlı Serin Çatı (Cool Roof) Eleme Hunisi & Fiziksel Enerji Modülü
 *
 * Kaynaklar:
 *  - OSM Bina Ayak İzleri (Overpass API, EPSG:32636 metrik poligonlar)
 *  - Sentinel-2 L2A (2023–2026 Haz–Ağu bulutsuz 10 m medyan, Bonafoni & Sekertekin 2020 geniş bant albedo, -3 m iç tampon)
 *  - AB JRC PVGIS-SARAH3 API (yalnızca Haziran–Ağustos toplam yatay güneş ışınımı, GHI_Haz-Ağu kWh/m²)
 *  - CRRC (Cool Roof Rating Council) 3 yıllık yaşlanmış (3-year aged) hedef albedo katsayıları
 */

window.EcoCoolRoof = (() => {
  let analysisData = null;
  let currentCode = "M01";
  let currentCell = null;
  let lastComputed = null;

  let selMaterial = null;
  let selFilter = null;
  let slCost = null;
  let onChangeCb = null;
  let isSyncingExternal = false;

  function init(data, options = {}) {
    analysisData = data || null;
    onChangeCb = typeof options.onChange === "function" ? options.onChange : null;
    selMaterial = document.getElementById("cr-material");
    selFilter = document.getElementById("cr-filter-mode");
    slCost = document.getElementById("cr-cost-slider");

    if (!analysisData) return;

    if (selMaterial && Array.isArray(analysisData.materials)) {
      selMaterial.innerHTML = analysisData.materials
        .map(
          (m) =>
            `<option value="${m.id}">${m.short_name} (3 Yıllık Yaşlanmış α = ${EcoUtils.fmtDec(m.aged_albedo, 2)})</option>`
        )
        .join("");
      selMaterial.value = analysisData.materials[0].id;
      if (slCost) slCost.value = analysisData.materials[0].default_cost_tl_m2;
    }

    const notifyChange = () => {
      if (isSyncingExternal || !onChangeCb) return;
      onChangeCb({
        materialId: selMaterial ? selMaterial.value : null,
        filterMode: selFilter ? selFilter.value : null,
        unitCost: slCost ? Number(slCost.value) : null
      });
    };

    if (selMaterial) {
      selMaterial.addEventListener("change", () => {
        const mat = getSelectedMaterial();
        if (mat && slCost) {
          slCost.value = mat.default_cost_tl_m2;
        }
        recalculate();
        notifyChange();
      });
    }
    if (selFilter) {
      selFilter.addEventListener("change", () => {
        recalculate();
        notifyChange();
      });
    }
    if (slCost) {
      slCost.addEventListener("input", () => {
        recalculate();
        notifyChange();
      });
    }
  }

  function syncFromScenario({ materialId, filterMode, unitCost }) {
    isSyncingExternal = true;
    try {
      if (materialId && selMaterial) selMaterial.value = materialId;
      if (filterMode && selFilter && [...selFilter.options].some((o) => o.value === filterMode)) {
        selFilter.value = filterMode;
      }
      if (Number.isFinite(Number(unitCost)) && slCost) slCost.value = Number(unitCost);
      recalculate();
    } finally {
      isSyncingExternal = false;
    }
  }

  function getSelectedMaterial() {
    if (!analysisData?.materials?.length) return null;
    const id = selMaterial ? selMaterial.value : analysisData.materials[0].id;
    return analysisData.materials.find((m) => m.id === id) || analysisData.materials[0];
  }

  function setMahalle(mahalleCode, cellProps = null) {
    if (mahalleCode && analysisData?.by_code?.[mahalleCode]) {
      currentCode = mahalleCode;
    }
    currentCell = cellProps || null;
    recalculate();
  }

  function recalculate() {
    if (!analysisData?.by_code) return;
    const mData = analysisData.by_code[currentCode];
    const mat = getSelectedMaterial();
    if (!mData || !mat) return;

    const filterMode = selFilter ? selFilter.value : "shap_dark_025";
    const unitCost = Number(slCost ? slCost.value : mat.default_cost_tl_m2);
    setText("cr-cost-label", `${EcoUtils.fmtInt(unitCost)} TL/m²`);

    const f = mData.funnel;
    const d025 = f.dark_threshold_025;
    const d030 = f.dark_threshold_030;
    const coreArea = Number(mData.core_area_m2 || 2250000);
    const ghi = Number(mData.pvgis?.summer_jja_ghi_kwh_m2 || 660);

    // Seçilen eleme kademesine göre uygun çatı alanı ve mevcut albedo
    let eligibleArea = d025.shap_r_ndbi_40_area_m2;
    let currentAlbedo = d025.shap_r_ndbi_40_mean_albedo || d025.mean_albedo;
    let reachedPop = d025.shap_r_ndbi_40_reached_pop;
    let modeLabel = "SHAP Öncelikli Koyu Çatı (r_NDBI ≥ %40, α < 0,25)";

    if (filterMode === "all_dark_025") {
      eligibleArea = d025.area_m2;
      currentAlbedo = d025.mean_albedo;
      reachedPop = d025.reached_pop;
      modeLabel = "Tüm Ölçek Uygun Koyu Çatılar (≥ 300 m², α < 0,25)";
    } else if (filterMode === "all_dark_030") {
      eligibleArea = d030.area_m2;
      currentAlbedo = d030.mean_albedo;
      reachedPop = d025.reached_pop;
      modeLabel = "Genişletilmiş Koyu Eşik (≥ 300 m², α < 0,30)";
    }

    const roofFrac = eligibleArea / coreArea;
    const deltaAlpha = Math.max(0, Number(mat.aged_albedo) - Number(currentAlbedo));
    // ΔE_yaz (MWh) = GHI_Haz-Ağu (kWh/m²) * Δα * A_uygun (m²) / 1000
    const reflectedEnergyMwh = (ghi * deltaAlpha * eligibleArea) / 1000.0;
    const totalCostTl = eligibleArea * unitCost;

    // Çatı yüzeyi LST aralığı (CRRC malzemesi) ve alan oranıyla ölçekli mahalle LST aralığı
    const roofLstMin = Math.abs(Number(mat.roof_lst_delta_min_c));
    const roofLstMax = Math.abs(Number(mat.roof_lst_delta_max_c));
    const mahalleLstMin = roofFrac * roofLstMin;
    const mahalleLstMax = roofFrac * roofLstMax;

    // 4 Adımlı Şeffaf Eleme Hunisi (Bar + Metin)
    const totRoof = Math.max(Number(f.total_roof_area_m2 || 1), 1);
    const pctScale = Math.min(100, (f.scale_eligible_area_m2 / totRoof) * 100);
    const pctDark = Math.min(100, (d025.area_m2 / totRoof) * 100);
    const pctShap = Math.min(100, (d025.shap_r_ndbi_40_area_m2 / totRoof) * 100);

    setText("cr-mahalle-badge", `${mData.mahalle_name} • GHI ${EcoUtils.fmtDec(ghi, 1)} kWh/m²`);
    setText(
      "cr-funnel-1-val",
      `${EcoUtils.fmtInt(f.total_roof_area_m2)} m² (${EcoUtils.fmtInt(f.total_buildings_count)} bina • Mahallenin %${EcoUtils.fmtDec(f.total_roof_share_pct, 1)}'i)`
    );
    setText(
      "cr-funnel-2-val",
      `${EcoUtils.fmtInt(f.scale_eligible_area_m2)} m² (${EcoUtils.fmtInt(f.scale_eligible_count)} bina • Ort. α = ${EcoUtils.fmtDec(f.scale_eligible_mean_albedo, 3)})`
    );
    setText(
      "cr-funnel-3-val",
      `${EcoUtils.fmtInt(d025.area_m2)} m² (${EcoUtils.fmtInt(d025.count)} bina • Ort. α = ${EcoUtils.fmtDec(d025.mean_albedo, 3)})`
    );
    setText(
      "cr-funnel-4-val",
      `${EcoUtils.fmtInt(d025.shap_r_ndbi_40_area_m2)} m² (${EcoUtils.fmtInt(d025.shap_r_ndbi_40_cells)} hücre • Mahallenin %${EcoUtils.fmtDec(d025.shap_r_ndbi_40_share_pct, 2)}'i)`
    );

    setBarWidth("cr-funnel-2-bar", pctScale);
    setBarWidth("cr-funnel-3-bar", pctDark);
    setBarWidth("cr-funnel-4-bar", pctShap);

    // 4 Fiziksel & Ekonomik Çıktı Kartı
    setText("cr-energy-mwh", `${EcoUtils.fmtDec(reflectedEnergyMwh, 1)} MWh`);
    setText("cr-albedo-jump", `${EcoUtils.fmtDec(currentAlbedo, 3)} → ${EcoUtils.fmtDec(mat.aged_albedo, 2)} (+${EcoUtils.fmtDec(deltaAlpha, 3)})`);
    setText("cr-cost-total", `${EcoUtils.fmtInt(totalCostTl)} TL`);
    setText("cr-lst-roof", `-${EcoUtils.fmtDec(roofLstMin, 1)} ila -${EcoUtils.fmtDec(roofLstMax, 1)} °C`);
    setText("cr-lst-mahalle", `-${EcoUtils.fmtDec(mahalleLstMin, 2)} ila -${EcoUtils.fmtDec(mahalleLstMax, 2)} °C`);

    // Alt Bağlam Şeridi: Nüfus + Okul/Sağlık + Kamu/Büyük Çatı + Malzeme Kaynağı
    const okul = mData.critical_facilities_300m?.okul ?? 0;
    const saglik = mData.critical_facilities_300m?.saglik ?? 0;
    setText("cr-pop-reached", `${EcoUtils.fmtInt(reachedPop)} kişi`);
    setText("cr-fac-300m", `${okul} Okul, ${saglik} Sağlık`);
    setText("cr-pub-dark", `${EcoUtils.fmtInt(d025.public_or_large_count)} yapı (${EcoUtils.fmtInt(d025.public_or_large_area_m2)} m²)`);
    setText("cr-mat-source", `${mat.crrc_class} • ${mat.suitable_roof_types}`);

    // Audit açıklama notu (999.276 m² ayrımı şeffaflığı)
    const audit = mData.existing_osm_audit;
    if (audit) {
      setText(
        "cr-audit-note",
        `Alan Ayrımı (EPSG:32636): Ham OSM bina (${EcoUtils.fmtInt(audit.existing_panel_building_area_m2)} m²) + yol/otopark (${EcoUtils.fmtInt(audit.existing_panel_road_parking_m2)} m²) = ${EcoUtils.fmtInt(audit.existing_panel_combined_cool_m2)} m². Bu modül yalnızca ≥ 300 m² & düşük albedolu koyu çatıları (${EcoUtils.fmtInt(eligibleArea)} m²) izole eder.`
      );
    }

    // Seçili 100 m Hücre Varsa Hücre Özel Koyu Çatı Kutusu
    const cellBox = document.getElementById("cr-cell-box");
    const cellTxt = document.getElementById("cr-cell-text");
    if (cellBox && cellTxt) {
      if (currentCell && currentCell.cell_id) {
        const cInfo = analysisData.cell_dark_roof_025?.[currentCell.cell_id];
        cellBox.classList.remove("hidden");
        if (cInfo) {
          const cDeltaA = Math.max(0, Number(mat.aged_albedo) - Number(cInfo.mean_roof_albedo));
          const cKwh = ghi * cDeltaA * Number(cInfo.dark_roof_area_m2);
          const cLstMin = Number(cInfo.dark_roof_frac) * roofLstMin;
          const cLstMax = Number(cInfo.dark_roof_frac) * roofLstMax;
          cellTxt.textContent =
            `Hücre ${currentCell.cell_id}: Koyu Çatı = ${EcoUtils.fmtInt(cInfo.dark_roof_area_m2)} m² (f_çatı = %${EcoUtils.fmtDec(cInfo.dark_roof_frac * 100, 1)}) | Ort. α = ${EcoUtils.fmtDec(cInfo.mean_roof_albedo, 3)} | Yaz Geri Yansıtılan: ${EcoUtils.fmtInt(cKwh)} kWh | Hücre LST Aralığı: -${EcoUtils.fmtDec(cLstMin, 2)} ila -${EcoUtils.fmtDec(cLstMax, 2)} °C (${cInfo.shap_eligible ? "SHAP Uygun" : "SHAP r_NDBI < %40"})`;
        } else {
          cellTxt.textContent =
            `Hücre ${currentCell.cell_id}: ≥ 300 m² ve α < 0,25 kriterine uyan koyu büyük çatı tespit edilmedi.`;
        }
      } else {
        cellBox.classList.add("hidden");
      }
    }

    lastComputed = {
      mahalleName: mData.mahalle_name,
      modeLabel,
      materialName: mat.short_name,
      agedAlbedo: mat.aged_albedo,
      currentAlbedo,
      deltaAlpha,
      ghiJjaKwhM2: ghi,
      pvgisSource: mData.pvgis?.source || "EU JRC PVGIS",
      totalRoofAreaM2: f.total_roof_area_m2,
      scaleEligibleAreaM2: f.scale_eligible_area_m2,
      dark025AreaM2: d025.area_m2,
      shapDarkAreaM2: d025.shap_r_ndbi_40_area_m2,
      eligibleAreaM2: eligibleArea,
      reflectedEnergyMwh,
      unitCostTlM2: unitCost,
      totalCostTl,
      roofLstMin,
      roofLstMax,
      mahalleLstMin,
      mahalleLstMax,
      reachedPop,
      okul,
      saglik,
    };
  }

  function setText(id, val) {
    const el = document.getElementById(id);
    if (el) el.textContent = val;
  }

  function setBarWidth(id, pct) {
    const el = document.getElementById(id);
    if (el) el.style.width = `${Math.max(2, Math.min(100, pct))}%`;
  }

  function getLastComputed() {
    return lastComputed;
  }

  return { init, setMahalle, syncFromScenario, recalculate, getLastComputed };
})();
