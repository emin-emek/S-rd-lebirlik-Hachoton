/**
 * EcoPulse Modül C — Etkileşimli Müdahale Senaryosu Karşılaştırma Motoru
 * Bilimsel Literatür Destekli Yüzey (LST) ve Hissedilen Hava Sıcaklığı Soğuma Simülasyonu.
 * 
 * Atıflar:
 * - Ağaçlandırma / Bitki Örtüsü: Wu (2024), He (2025), Selim (2023), Peng (2014), Zhang (2020)
 * - Açık Renkli / Yansıtıcı Asfalt & Kaplama: Kappou (2022), Stüwe (2024), Badin (2021, 2023), Amani (2025)
 * - LST / Hava Sıcaklığı Dönüşümü (%15-30 tepki): Li (2025)
 */

window.EcoScenario = (() => {
  const DEFAULTS = {
    costAgac: 1200,   // 500 - 3.000 TL/m²
    waterAgac: 180,   // 50 - 400 L/m²/yıl
    costSerin: 650,   // 250 - 1.500 TL/m²
    coveragePct: 100  // %10 - %100 müdahale kapsamı
  };

  let currentMahalle = null;
  let lastComputed = null;

  let slCostAgac = null;
  let slWaterAgac = null;
  let slCostSerin = null;
  let slCoverage = null;

  function init() {
    slCostAgac = document.getElementById("sl-cost-agac");
    slWaterAgac = document.getElementById("sl-water-agac");
    slCostSerin = document.getElementById("sl-cost-serin");
    slCoverage = document.getElementById("sl-coverage");
    const resetBtn = document.getElementById("btn-reset-scenario");

    [slCostAgac, slWaterAgac, slCostSerin, slCoverage].forEach((el) => {
      if (el) el.addEventListener("input", recalculate);
    });

    if (resetBtn) {
      resetBtn.addEventListener("click", () => {
        if (slCostAgac) slCostAgac.value = DEFAULTS.costAgac;
        if (slWaterAgac) slWaterAgac.value = DEFAULTS.waterAgac;
        if (slCostSerin) slCostSerin.value = DEFAULTS.costSerin;
        if (slCoverage) slCoverage.value = DEFAULTS.coveragePct;
        recalculate();
      });
    }
  }

  function setMahalle(mahalleSummary) {
    currentMahalle = mahalleSummary;
    recalculate();
  }

  function recalculate() {
    if (!currentMahalle) return;

    const costAgac = Number(slCostAgac ? slCostAgac.value : DEFAULTS.costAgac);
    const waterAgac = Number(slWaterAgac ? slWaterAgac.value : DEFAULTS.waterAgac);
    const costSerin = Number(slCostSerin ? slCostSerin.value : DEFAULTS.costSerin);
    const coveragePct = Number(slCoverage ? slCoverage.value : DEFAULTS.coveragePct);
    const coverageFactor = coveragePct / 100;

    setText("lbl-cost-agac", `${EcoUtils.fmtInt(costAgac)} TL/m²`);
    setText("lbl-water-agac", `${EcoUtils.fmtInt(waterAgac)} L/m²/yıl`);
    setText("lbl-cost-serin", `${EcoUtils.fmtInt(costSerin)} TL/m²`);
    setText("lbl-coverage", `%${coveragePct}`);

    const ws = currentMahalle.web_scenarios || {};
    const baseAlanAgac = Number(ws.agaclandirma?.suitable_area_m2 ?? 0);
    const basePopAgac = Number(ws.agaclandirma?.reached_pop ?? 0);
    const baseAlanSerin = Number(ws.serin_yuzey?.suitable_area_m2 ?? 0);
    const basePopSerin = Number(ws.serin_yuzey?.reached_pop ?? 0);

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

    // Toplam analiz alanı (m²): Her çekirdek hücre 100x100m = 10.000 m²
    const totalAreaM2 = Math.max((Number(currentMahalle.core_cells) || 225) * 10000, 100000);
    
    // Yüzde Örtü / Kaplama Artışı (Δcover %)
    const agacCoverPct = (alanAgac / totalAreaM2) * 100;
    const serinCoverPct = (alanSerin / totalAreaM2) * 100;

    /*
     * 1. AĞAÇLANDIRMA SOĞUMA POTANSİYELİ
     * - He (2025): Her %1 orman/bitki örtüsü doğrudan LST'yi 0.029 - 0.036 °C düşürür.
     * - Wu (2024): Çin şehirlerinde %1 kentsel yeşil artışı LST'yi 0.099 - 0.102 °C azaltır.
     * - Selim (2023) & Peng (2014): Park çekirdeğinde yerel fark 1.0 - 2.5 °C (sıcak dönemde 5 °C'ye kadar).
     * - Li (2025): Hava sıcaklığı yüzey sıcaklığı değişiminin %15 - %30'u kadar tepki verir.
     */
    const lstAgacMin = agacCoverPct * 0.029;
    const lstAgacMax = agacCoverPct * 0.102;
    const airAgacMin = lstAgacMin * 0.15;
    const airAgacMax = lstAgacMax * 0.30;
    const localParkMin = alanAgac > 0 ? 1.0 : 0;
    const localParkMax = alanAgac > 0 ? 2.5 : 0;

    /*
     * 2. SERİN ÇATI / SERİN KAPLAMA / YANSITICI ASFALT SOĞUMA POTANSİYELİ
     * - Kappou (2022) & Badin (2021): Pigmentli/açık renkli asfalt doğrudan yüzeyde 4 - 5 °C serin kalır.
     * - Stüwe (2024) & Amani (2025): Yüksek albedolu yansıtıcı kaplamalar ve beyaz mastik yüzeyde 5.6 - 15 °C soğuma sağlar.
     * - Mahalle LST etkisi: Alan ağırlıklı ortalama = (A_serin / A_toplam) * [4.0 - 10.0 °C].
     * - Li (2025): Hava sıcaklığına yansıma %15 - %30.
     */
    const surfaceSerinMin = alanSerin > 0 ? 4.0 : 0;
    const surfaceSerinMax = alanSerin > 0 ? 12.0 : 0;
    const lstSerinMin = (alanSerin / totalAreaM2) * 4.0;
    const lstSerinMax = (alanSerin / totalAreaM2) * 10.0;
    const airSerinMin = lstSerinMin * 0.15;
    const airSerinMax = lstSerinMax * 0.30;

    lastComputed = {
      params: { costAgac, waterAgac, costSerin, coveragePct },
      totalAreaM2,
      agacCoverPct, serinCoverPct,
      alanAgac, popAgac, maliyetAgac, suAgac, verimAgac,
      lstAgacMin, lstAgacMax, airAgacMin, airAgacMax, localParkMin, localParkMax,
      alanSerin, popSerin, maliyetSerin, suSerin, verimSerin,
      surfaceSerinMin, surfaceSerinMax, lstSerinMin, lstSerinMax, airSerinMin, airSerinMax
    };

    // Update KPI Badges
    setText("sc-card-lst-agac", `-${EcoUtils.fmtDec(lstAgacMin, 2)} ila -${EcoUtils.fmtDec(lstAgacMax, 2)} °C`);
    setText("sc-card-air-agac", `-${EcoUtils.fmtDec(airAgacMin, 2)} ila -${EcoUtils.fmtDec(airAgacMax, 2)} °C`);
    setText("sc-card-local-agac", `-${EcoUtils.fmtDec(localParkMin, 1)} ila -${EcoUtils.fmtDec(localParkMax, 1)} °C`);

    setText("sc-card-lst-serin", `-${EcoUtils.fmtDec(lstSerinMin, 2)} ila -${EcoUtils.fmtDec(lstSerinMax, 2)} °C`);
    setText("sc-card-air-serin", `-${EcoUtils.fmtDec(airSerinMin, 2)} ila -${EcoUtils.fmtDec(airSerinMax, 2)} °C`);
    setText("sc-card-local-serin", `-${EcoUtils.fmtDec(surfaceSerinMin, 1)} ila -${EcoUtils.fmtDec(surfaceSerinMax, 1)} °C`);

    // Update Comparison Table
    setText("sc-alan-agac", `${EcoUtils.fmtInt(alanAgac)} m²`);
    setText("sc-alan-serin", `${EcoUtils.fmtInt(alanSerin)} m²`);

    setText("sc-cover-agac", `+ %${EcoUtils.fmtDec(agacCoverPct, 1)}`);
    setText("sc-cover-serin", `+ %${EcoUtils.fmtDec(serinCoverPct, 1)}`);

    setText("sc-lst-range-agac", `-${EcoUtils.fmtDec(lstAgacMin, 2)} ila -${EcoUtils.fmtDec(lstAgacMax, 2)} °C`);
    setText("sc-lst-range-serin", `-${EcoUtils.fmtDec(lstSerinMin, 2)} ila -${EcoUtils.fmtDec(lstSerinMax, 2)} °C`);

    setText("sc-surface-agac", alanAgac > 0 ? `-${EcoUtils.fmtDec(localParkMin, 1)} ila -${EcoUtils.fmtDec(localParkMax, 1)} °C (Park İçi)` : "0 °C");
    setText("sc-surface-serin", alanSerin > 0 ? `-${EcoUtils.fmtDec(surfaceSerinMin, 1)} ila -${EcoUtils.fmtDec(surfaceSerinMax, 1)} °C (Yüzey)` : "0 °C");

    setText("sc-air-agac", `-${EcoUtils.fmtDec(airAgacMin, 2)} ila -${EcoUtils.fmtDec(airAgacMax, 2)} °C`);
    setText("sc-air-serin", `-${EcoUtils.fmtDec(airSerinMin, 2)} ila -${EcoUtils.fmtDec(airSerinMax, 2)} °C`);

    setText("sc-pop-agac", `${EcoUtils.fmtInt(popAgac)} kişi`);
    setText("sc-pop-serin", `${EcoUtils.fmtInt(popSerin)} kişi`);

    setText("sc-yesil-agac", `+${EcoUtils.fmtInt(alanAgac)} m²`);
    setText("sc-yesil-serin", "0 m²");

    setText("sc-mal-agac", `${EcoUtils.fmtInt(maliyetAgac)} TL`);
    setText("sc-mal-serin", `${EcoUtils.fmtInt(maliyetSerin)} TL`);

    setText("sc-su-agac", `${EcoUtils.fmtInt(suAgac)} L/yıl`);
    setText("sc-su-serin", "0 L/yıl (Sulama Yok)");

    setText("sc-verim-agac", `${EcoUtils.fmtInt(verimAgac)} kişi`);
    setText("sc-verim-serin", `${EcoUtils.fmtInt(verimSerin)} kişi`);
  }

  function setText(id, val) {
    const el = document.getElementById(id);
    if (el) el.textContent = val;
  }

  function getLastComputed() {
    return lastComputed;
  }

  return { init, setMahalle, recalculate, getLastComputed };
})();
