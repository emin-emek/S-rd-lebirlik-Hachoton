/**
 * EcoPulse Modül C — Etkileşimli Müdahale Senaryosu Karşılaştırma Motoru
 * Tüm hesaplamalar tarayıcıda saf JavaScript ile deterministik olarak yapılır.
 */

window.EcoScenario = (() => {
  const DEFAULTS = {
    costAgac: 1200,   // 500 - 3.000 TL/m²
    waterAgac: 180,   // 50 - 400 L/m²/yıl
    costSerin: 650    // 250 - 1.500 TL/m²
  };

  let currentMahalle = null;
  let lastComputed = null;

  let slCostAgac = null;
  let slWaterAgac = null;
  let slCostSerin = null;

  function init() {
    slCostAgac = document.getElementById("sl-cost-agac");
    slWaterAgac = document.getElementById("sl-water-agac");
    slCostSerin = document.getElementById("sl-cost-serin");
    const resetBtn = document.getElementById("btn-reset-scenario");

    [slCostAgac, slWaterAgac, slCostSerin].forEach((el) => {
      if (el) el.addEventListener("input", recalculate);
    });

    if (resetBtn) {
      resetBtn.addEventListener("click", () => {
        if (slCostAgac) slCostAgac.value = DEFAULTS.costAgac;
        if (slWaterAgac) slWaterAgac.value = DEFAULTS.waterAgac;
        if (slCostSerin) slCostSerin.value = DEFAULTS.costSerin;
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

    setText("lbl-cost-agac", `${EcoUtils.fmtInt(costAgac)} TL/m²`);
    setText("lbl-water-agac", `${EcoUtils.fmtInt(waterAgac)} L/m²/yıl`);
    setText("lbl-cost-serin", `${EcoUtils.fmtInt(costSerin)} TL/m²`);

    const ws = currentMahalle.web_scenarios || {};
    const alanAgac = Number(ws.agaclandirma?.suitable_area_m2 ?? 0);
    const popAgac = Number(ws.agaclandirma?.reached_pop ?? 0);
    const alanSerin = Number(ws.serin_yuzey?.suitable_area_m2 ?? 0);
    const popSerin = Number(ws.serin_yuzey?.reached_pop ?? 0);

    const maliyetAgac = alanAgac * costAgac;
    const suAgac = alanAgac * waterAgac;
    const maliyetSerin = alanSerin * costSerin;
    const suSerin = 0;

    const verimAgac = maliyetAgac > 0 ? Math.round(popAgac / (maliyetAgac / 1_000_000)) : 0;
    const verimSerin = maliyetSerin > 0 ? Math.round(popSerin / (maliyetSerin / 1_000_000)) : 0;

    lastComputed = {
      params: { costAgac, waterAgac, costSerin },
      alanAgac, popAgac, maliyetAgac, suAgac, verimAgac,
      alanSerin, popSerin, maliyetSerin, suSerin, verimSerin
    };

    // Update Table
    setText("sc-alan-agac", `${EcoUtils.fmtInt(alanAgac)} m²`);
    setText("sc-alan-serin", `${EcoUtils.fmtInt(alanSerin)} m²`);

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

  return { init, setMahalle, getLastComputed };
})();
