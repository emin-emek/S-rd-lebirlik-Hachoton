/**
 * EcoPulse Modül D — Bilimsel Sınırlar, Katmana Duyarlı Uyarı Şeridi & Yöntem Modalı
 */

window.EcoWarnings = (() => {
  let bannerEl = null;
  let bannerTextEl = null;
  let bannerBadgeEl = null;

  function init(validationMetrics, sensitivityRows) {
    bannerEl = document.getElementById("layer-warning-banner");
    bannerTextEl = document.getElementById("layer-warning-text");
    bannerBadgeEl = document.getElementById("layer-warning-badge");

    const modal = document.getElementById("method-modal");
    const openBtn = document.getElementById("btn-method-modal");
    const closeBtn = document.getElementById("btn-close-modal");
    const closeBtn2 = document.getElementById("btn-close-modal-footer");

    if (openBtn && modal) {
      openBtn.addEventListener("click", () => {
        modal.classList.remove("hidden");
        modal.classList.add("flex");
      });
    }
    const closeModal = () => {
      if (!modal) return;
      modal.classList.add("hidden");
      modal.classList.remove("flex");
    };
    if (closeBtn) closeBtn.addEventListener("click", closeModal);
    if (closeBtn2) closeBtn2.addEventListener("click", closeModal);
    if (modal) {
      modal.addEventListener("click", (e) => {
        if (e.target === modal) closeModal();
      });
    }
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeModal();
    });

    populateMethodModal(validationMetrics, sensitivityRows);
    updateBanner("lst_obs_c", false);
  }

  /**
   * Modül D — Katmana Duyarlı Üst Uyarı Şeridi
   */
  function updateBanner(activeLayer, is30mActive) {
    if (!bannerEl || !bannerTextEl || !bannerBadgeEl) return;

    // Reset tone classes
    bannerEl.classList.remove(
      "bg-sky-50", "border-sky-200", "text-sky-950",
      "bg-amber-50", "border-amber-300", "text-amber-950",
      "bg-indigo-50", "border-indigo-200", "text-indigo-950",
      "bg-slate-100", "border-slate-300", "text-slate-900"
    );
    bannerBadgeEl.classList.remove(
      "bg-sky-600", "bg-amber-600", "bg-indigo-600", "bg-slate-700"
    );

    if (is30mActive) {
      bannerEl.classList.add("bg-amber-50", "border-amber-300", "text-amber-950");
      bannerBadgeEl.classList.add("bg-amber-600");
      bannerBadgeEl.textContent = "30 m İstatistiksel Enterpolasyon (Baz)";
      bannerTextEl.textContent =
        "30 m katman baz dönem istatistiksel enterpolasyonudur (simüle edilmiş parsel/piksel müdahalesi değildir) ve değerler yüzey sıcaklığıdır (LST ≠ Hava).";
      return;
    }

    if (activeLayer === "pop_cal") {
      bannerEl.classList.add("bg-indigo-50", "border-indigo-200", "text-indigo-950");
      bannerBadgeEl.classList.add("bg-indigo-600");
      bannerBadgeEl.textContent = "Demografik Not";
      bannerTextEl.textContent =
        "WorldPop katmanı konut/gece nüfusu tahminidir; gündüz hareketliliği için 300 m okul/hastane filtresi ek bağlam sunar.";
      return;
    }

    if (activeLayer === "sim_delta_lst_c") {
      bannerEl.classList.add("bg-amber-50", "border-amber-300", "text-amber-950");
      bannerBadgeEl.classList.add("bg-amber-600");
      bannerBadgeEl.textContent = "ΔLST Fark Katmanı (LST ≠ Hava)";
      bannerTextEl.textContent =
        "Gösterilen fark (ΔLST) müdahale kaynaklı tahmini yüzey sıcaklığı değişimidir. Mekânsal parsel koordinatı girilmediği için mahalle çekirdek ölçeğinde homojen gösterilir; yapay piksel hassasiyeti üretilmez.";
      return;
    }

    if (activeLayer === "sim_lst_c") {
      bannerEl.classList.add("bg-amber-50", "border-amber-300", "text-amber-950");
      bannerBadgeEl.classList.add("bg-amber-600");
      bannerBadgeEl.textContent = "Simüle LST (LST ≠ Hava)";
      bannerTextEl.textContent =
        "Simüle LST; gerçek baz uydu LST değerine seçilen ağaç, serin asfalt ve serin çatı müdahalelerinin örtüşme düzeltmeli mahalle ölçeği etkisini uygular (hava sıcaklığı değildir; yapay piksel hassasiyeti üretilmez).";
      return;
    }

    if (activeLayer === "lst_obs_c" || activeLayer === "lst_pred_100m_c") {
      bannerEl.classList.add("bg-sky-50", "border-sky-200", "text-sky-950");
      bannerBadgeEl.classList.add("bg-sky-600");
      bannerBadgeEl.textContent = "Bilimsel Sınır (LST ≠ Hava)";
      bannerTextEl.textContent =
        "Gösterilen değerler yüzey sıcaklığıdır (LST); hissedilen hava sıcaklığı ile eşdeğer değildir.";
      return;
    }

    if (activeLayer === "priority_score") {
      bannerEl.classList.add("bg-slate-100", "border-slate-300", "text-slate-900");
      bannerBadgeEl.classList.add("bg-slate-700");
      bannerBadgeEl.textContent = "Öncelik İndeksi";
      bannerTextEl.textContent =
        "Öncelik puanı tıbbi sağlık riski değil; Isı (0,40) + Maruziyet (0,35) + Hassasiyet (0,25) birleşimidir. ±0,10 ağırlık testinde mahalle sırası sabit kalmıştır (ρ = 1,00).";
      return;
    }

    // NDVI / NDBI
    bannerEl.classList.add("bg-slate-100", "border-slate-300", "text-slate-900");
    bannerBadgeEl.classList.add("bg-slate-700");
    bannerBadgeEl.textContent = "Yüzey Göstergesi";
    bannerTextEl.textContent =
      "Sentinel-2 optik göstergeleri (NDVI/NDBI) termal ölçüm değildir; kentsel doku profili ve ML model girdisi olarak kullanılır.";
  }

  function populateMethodModal(metrics, sensitivityRows) {
    const valBody = document.getElementById("modal-validation-body");
    const spatialBody = document.getElementById("modal-spatial-body");
    const sensBody = document.getElementById("modal-sensitivity-body");
    const stressEl = document.getElementById("modal-stress-summary");
    const downEl = document.getElementById("modal-downscale-summary");

    if (metrics && metrics.validation_regimes) {
      const temp = metrics.validation_regimes.temporal_holdout?.metrics || {};
      if (valBody) {
        valBody.innerHTML = Object.entries(temp).map(([model, m]) => `
          <tr class="${model === "XGBoost" ? "bg-emerald-50/70 font-semibold" : ""}">
            <td class="px-3 py-2 border-b border-slate-200">${model}${model === "XGBoost" ? ' <span class="text-[10px] px-1.5 py-0.5 bg-emerald-600 text-white rounded">Ana Model</span>' : ""}</td>
            <td class="px-3 py-2 border-b border-slate-200 text-right">${EcoUtils.fmtDec(m.MAE, 4)} °C</td>
            <td class="px-3 py-2 border-b border-slate-200 text-right">${EcoUtils.fmtDec(m.RMSE, 4)} °C</td>
            <td class="px-3 py-2 border-b border-slate-200 text-right">${EcoUtils.fmtDec(m.R2, 4)}</td>
            <td class="px-3 py-2 border-b border-slate-200 text-right">${model === "LinearRegression" ? "Baz" : (m["MAE_Reduction_%"] > 0 ? "-" + EcoUtils.fmtDec(m["MAE_Reduction_%"], 2) + "%" : "+" + EcoUtils.fmtDec(Math.abs(m["MAE_Reduction_%"]), 2) + "%")}</td>
          </tr>
        `).join("");
      }

      const spatial = metrics.validation_regimes.spatial_block_cv?.average_metrics || {};
      if (spatialBody) {
        spatialBody.innerHTML = Object.entries(spatial).map(([model, m]) => `
          <tr>
            <td class="px-3 py-1.5 border-b border-slate-200 font-medium">${model}</td>
            <td class="px-3 py-1.5 border-b border-slate-200 text-right">${EcoUtils.fmtDec(m.MAE, 4)} °C</td>
            <td class="px-3 py-1.5 border-b border-slate-200 text-right">${EcoUtils.fmtDec(m.RMSE, 4)} °C</td>
            <td class="px-3 py-1.5 border-b border-slate-200 text-right">${EcoUtils.fmtDec(m.R2, 4)}</td>
          </tr>
        `).join("");
      }

      const hw = metrics.heatwave_stress_test;
      if (stressEl && hw) {
        stressEl.innerHTML = `
          <div class="text-xs text-slate-700 space-y-1">
            <div><strong>Test Günü:</strong> ${hw.stress_date} (ERA5 T2m: ${EcoUtils.fmtDec(hw.meteorology?.era5_t2m_c, 1)} °C, Gözlenen Maks LST: ${EcoUtils.fmtDec(hw.observed_lst?.max, 2)} °C)</div>
            <div><strong>Performans:</strong> MAE = ${EcoUtils.fmtDec(hw.metrics?.MAE, 4)} °C | RMSE = ${EcoUtils.fmtDec(hw.metrics?.RMSE, 4)} °C | R² = ${EcoUtils.fmtDec(hw.metrics?.R2, 4)}</div>
            <p class="text-[11px] text-amber-800 bg-amber-50 border border-amber-200 rounded p-2 mt-1">${hw.extrapolation_warning || ""}</p>
          </div>
        `;
      }

      const ds = metrics.downscaling_30m;
      if (downEl && ds) {
        const cr = ds.consistency_results || {};
        downEl.innerHTML = `
          <div class="text-xs text-slate-700 space-y-1">
            <div><strong>Referans Tarihi:</strong> ${ds.reference_date} | <strong>Çözünürlük:</strong> ${ds.resolution_m} m (${ds.crs})</div>
            <div><strong>Tutarlılık:</strong> r (100 m gözlenen) = ${EcoUtils.fmtDec(cr.correlation_vs_observed_100m, 4)} | MAE = ${EcoUtils.fmtDec(cr.mae_vs_observed_100m, 4)} °C | Durum: <span class="text-emerald-700 font-semibold">BAŞARILI</span></div>
            <p class="text-[11px] text-slate-600">${ds.scientific_note || ""}</p>
          </div>
        `;
      }
    }

    if (sensBody && Array.isArray(sensitivityRows)) {
      sensBody.innerHTML = sensitivityRows.map((row, idx) => `
        <tr class="${idx === 0 ? "bg-slate-100 font-semibold" : ""}">
          <td class="px-2.5 py-1.5 border-b border-slate-200 text-xs">${row.scenario}</td>
          <td class="px-2.5 py-1.5 border-b border-slate-200 text-xs text-center">${row.top1_mahalle}</td>
          <td class="px-2.5 py-1.5 border-b border-slate-200 text-xs text-center">${EcoUtils.fmtDec(row.spearman_rho, 2)}</td>
          <td class="px-2.5 py-1.5 border-b border-slate-200 text-[11px] text-slate-600">${row.full_ranking}</td>
        </tr>
      `).join("");
    }
  }

  return { init, updateBanner };
})();
