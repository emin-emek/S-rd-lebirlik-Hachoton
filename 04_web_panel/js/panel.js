/**
 * EcoPulse Modül B — Sağ Teşhis Paneli ("Neden Öncelikli / Neden Isınıyor?")
 * + Chart.js Yatay SHAP Grafiği (chart.update() ile yenileme) + Tek Sayfalık PDF Yazdırma
 */

window.EcoPanel = (() => {
  let shapChart = null;
  let currentSummary = null;
  let currentCell = null;
  let onResetToMahalleCb = null;
  let treeStandards = null;
  let fallbackSpeciesDataset = null;
  let speciesExpanded = false;

  const TEXTURE_NOTES = {
    Demetevler: "Yoğun betonlaşmış / dar sokak sıcak noktası: TS 8146 (≥ 2,5 m boru mesafesi) uyumlu, kökü agresif olmayan ve kuraklığa dirençli türler önceliklidir.",
    Cebeci: "Tarihi / karma doku & kampüs-meydanlar: Bulvar ceplerinde yüksek gölge sağlayan kuraklığa dayanıklı yapraklı türler ve park/kampüs geniş taçlıları öne çıkar.",
    "Yenibatı": "Planlı banliyö & geniş parklar: Maksimum yaz LST soğutması için geniş taçlı yapraklılar (Çınar, Meşe, Dişbudak, Ihlamur) ve açık alan öncüleri uygundur.",
    Koru: "Yeşil çeper & rüzgar/toz perdesi: Düşük su bütçesiyle yıl boyu mikroiklim için ibreli çeper (Karaçam, Sedir, Arizona Servisi) + yapraklı karma dikim önerilir."
  };

  function init(onResetToMahalle) {
    onResetToMahalleCb = onResetToMahalle;

    const resetBtn = document.getElementById("btn-back-mahalle");
    if (resetBtn) {
      resetBtn.addEventListener("click", () => {
        if (onResetToMahalleCb && currentSummary) {
          onResetToMahalleCb(currentSummary.code);
        }
      });
    }

    const printBtn = document.getElementById("btn-print-pdf");
    if (printBtn) {
      printBtn.addEventListener("click", () => {
        buildPrintReport();
        window.print();
      });
    }

    const toggleSpeciesBtn = document.getElementById("btn-toggle-species");
    if (toggleSpeciesBtn) {
      toggleSpeciesBtn.addEventListener("click", () => {
        speciesExpanded = !speciesExpanded;
        if (currentSummary) renderSpecies(currentSummary);
      });
    }

    initShapChart();
  }

  function setTreeData(standards, rawDataset) {
    treeStandards = standards || null;
    fallbackSpeciesDataset = rawDataset || null;
    if (currentSummary) renderSpecies(currentSummary);
  }

  function initShapChart() {
    const ctx = document.getElementById("shapChart");
    if (!ctx || typeof Chart === "undefined") return;

    shapChart = new Chart(ctx, {
      type: "bar",
      data: {
        labels: ["Yapılaşma Yoğunluğu (r_NDBI)", "Bitki Örtüsü Eksikliği (r_NDVI)"],
        datasets: [
          {
            label: "Göreli Pay (%)",
            data: [61.4, 38.6],
            backgroundColor: ["#7c3aed", "#16a34a"],
            borderRadius: 6,
            barThickness: 18
          }
        ]
      },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        animation: { duration: 280 },
        plugins: {
          legend: { display: false },
          tooltip: {
            callbacks: {
              label: (ctxItem) => ` %${EcoUtils.fmtDec(ctxItem.parsed.x, 1)}`
            }
          }
        },
        scales: {
          x: {
            min: 0,
            max: 100,
            ticks: {
              callback: (v) => `%${v}`,
              font: { size: 10 },
              color: "#64748b"
            },
            grid: { color: "#e2e8f0" }
          },
          y: {
            ticks: {
              font: { size: 11, weight: "600" },
              color: "#1e293b"
            },
            grid: { display: false }
          }
        }
      }
    });
  }

  function renderMahalle(mahalleSummary) {
    const changedMahalle = !currentSummary || currentSummary.code !== mahalleSummary.code;
    currentSummary = mahalleSummary;
    currentCell = null;
    if (changedMahalle) speciesExpanded = false;

    renderCommon({
      isCell: false,
      title: mahalleSummary.mahalle_adi,
      subtitle: `${mahalleSummary.ilce} • #${mahalleSummary.priority_rank} Öncelik Sırası`,
      rank: mahalleSummary.priority_rank,
      priority: mahalleSummary.priority_score,
      h: mahalleSummary.h_score,
      e: mahalleSummary.e_score,
      v: mahalleSummary.v_score,
      lstObs: mahalleSummary.mean_lst_obs_c,
      lstPred: mahalleSummary.mean_lst_pred_c,
      pop: mahalleSummary.calibrated_pop_total,
      vulnRatio: mahalleSummary.vulnerable_share,
      rNdbi: mahalleSummary.r_ndbi,
      rNdvi: mahalleSummary.r_ndvi,
      posSurfaceCells: mahalleSummary.positive_surface_cells,
      coreCells: mahalleSummary.core_cells,
      suggestedAction: mahalleSummary.suggested_action,
      facilities: mahalleSummary.critical_facilities_300m,
      summaryTr: mahalleSummary.summary_tr
    });
    renderSpecies(mahalleSummary);
  }

  function renderCell(cellProps, mahalleSummary) {
    const changedMahalle = !currentSummary || (mahalleSummary && currentSummary.code !== mahalleSummary.code);
    currentSummary = mahalleSummary;
    currentCell = cellProps;
    if (changedMahalle) speciesExpanded = false;

    renderCommon({
      isCell: true,
      isBuffer: Boolean(cellProps.is_buffer),
      cellId: cellProps.cell_id,
      title: `${cellProps.mahalle_adi} — Hücre ${cellProps.cell_id}`,
      subtitle: `${mahalleSummary?.ilce || cellProps.ilce} • ${cellProps.is_buffer ? "500 m Tampon Kuşağı" : "Çekirdek Analiz Hücresi"} (100×100 m)`,
      priority: cellProps.priority_score,
      h: cellProps.h_score,
      e: cellProps.e_score,
      v: cellProps.v_score,
      lstPred: cellProps.lst_pred_100m_c,
      lstObs: cellProps.lst_obs_c,
      pop: cellProps.pop_cal,
      vulnRatio: cellProps.vuln_0_14_65plus_ratio,
      rNdbi: cellProps.r_ndbi,
      rNdvi: cellProps.r_ndvi,
      suggestedAction: cellProps.suggested_action,
      nearCritical: cellProps.near_critical_300m,
      nearestDist: cellProps.nearest_critical_facility_m,
      nearestName: cellProps.nearest_facility_name,
      nearestCat: cellProps.nearest_facility_category,
      facilities: mahalleSummary?.critical_facilities_300m,
      summaryTr: mahalleSummary?.summary_tr || ""
    });
    if (mahalleSummary) renderSpecies(mahalleSummary);
  }

  function renderCommon(d) {
    const titleEl = document.getElementById("diag-title");
    const subEl = document.getElementById("diag-subtitle");
    const badgeEl = document.getElementById("diag-priority-badge");
    const backBtn = document.getElementById("btn-back-mahalle");

    if (titleEl) titleEl.textContent = d.title;
    if (subEl) subEl.textContent = d.subtitle;

    if (badgeEl) {
      badgeEl.textContent = `${EcoUtils.fmtDec(d.priority, 2)} / 1,00`;
      badgeEl.classList.remove("bg-red-100", "text-red-800", "border-red-300", "bg-amber-100", "text-amber-800", "border-amber-300", "bg-emerald-100", "text-emerald-800", "border-emerald-300");
      if (d.priority >= 0.65) {
        badgeEl.classList.add("bg-red-100", "text-red-800", "border-red-300");
      } else if (d.priority >= 0.40) {
        badgeEl.classList.add("bg-amber-100", "text-amber-800", "border-amber-300");
      } else {
        badgeEl.classList.add("bg-emerald-100", "text-emerald-800", "border-emerald-300");
      }
    }

    if (backBtn) {
      if (d.isCell) {
        backBtn.classList.remove("hidden");
        backBtn.textContent = `Seçili 100 m Hücre (${d.cellId}) — Mahalle Geneline Dön`;
      } else {
        backBtn.classList.add("hidden");
      }
    }

    // Quick KPI mini strip
    setText("kpi-lst", `${EcoUtils.fmtDec(d.lstPred, 1)} °C`);
    setText("kpi-pop", `${EcoUtils.fmtInt(d.pop)} kişi`);
    setText("kpi-vuln", `%${EcoUtils.fmtDec(d.vulnRatio * 100, 1)}`);

    // H / E / V Progress Bars
    updateBar("h", d.h);
    updateBar("e", d.e);
    updateBar("v", d.v);

    // SHAP Chart (chart.update() without destroy)
    const ndbiPct = Math.round(d.rNdbi * 1000) / 10;
    const ndviPct = Math.round(d.rNdvi * 1000) / 10;
    const zeroSurfaceEl = document.getElementById("shap-zero-note");
    if (zeroSurfaceEl) {
      if ((ndbiPct + ndviPct) <= 0.1) {
        zeroSurfaceEl.textContent = "Pozitif yüzey katkısı ≤ 0 (Bölgesel meteorolojik koşullar baskın).";
        zeroSurfaceEl.classList.remove("hidden");
      } else if (!d.isCell && d.coreCells && d.posSurfaceCells !== undefined && d.posSurfaceCells < d.coreCells * 0.5) {
        const metPct = Math.round(((d.coreCells - d.posSurfaceCells) / d.coreCells) * 100);
        zeroSurfaceEl.textContent = `Çekirdek hücrelerin %${metPct}'inde yüzey katkısı ≤ 0; grafik pozitif ${d.posSurfaceCells} hücre ortalamasını gösterir.`;
        zeroSurfaceEl.classList.remove("hidden");
      } else {
        zeroSurfaceEl.classList.add("hidden");
      }
    }
    if (shapChart) {
      shapChart.data.datasets[0].data = [ndbiPct, ndviPct];
      shapChart.update();
    }

    // Suggested Action Badge
    const actionEl = document.getElementById("diag-action");
    if (actionEl) actionEl.textContent = d.suggestedAction;

    // Critical Facility Proximity Warning Tag
    const critBox = document.getElementById("diag-critical-badge");
    const critText = document.getElementById("diag-critical-text");
    if (critBox && critText) {
      const okul = d.facilities?.okul ?? 0;
      const saglik = d.facilities?.saglik ?? 0;
      if (d.isCell) {
        if (d.nearCritical) {
          critBox.classList.remove("hidden");
          critText.textContent = `Kritik Tesis Yakınlığı (300 m): En yakın ${d.nearestCat} (${d.nearestName}, ${EcoUtils.fmtInt(d.nearestDist)} m) | Mahalle çevresi: ${okul} Okul, ${saglik} Sağlık`;
        } else if (okul + saglik > 0) {
          critBox.classList.remove("hidden");
          critText.textContent = `Bu hücre 300 m dışında (${EcoUtils.fmtInt(d.nearestDist)} m). Mahalle çevresi: ${okul} Okul, ${saglik} Sağlık Tesisi`;
        } else {
          critBox.classList.add("hidden");
        }
      } else if (okul + saglik > 0) {
        critBox.classList.remove("hidden");
        critText.textContent = `Kritik Tesis Yakınlığı (300 m): ${okul} Okul, ${saglik} Sağlık Tesisi`;
      } else {
        critBox.classList.add("hidden");
      }
    }

    // 3-Sentence Turkish Decision Summary (dynamic for both Mahalle & 100 m Cell)
    setText("diag-summary-tr", buildDecisionSummaryTr(d));
  }

  function buildDecisionSummaryTr(d) {
    const okul = d.facilities?.okul ?? 0;
    const saglik = d.facilities?.saglik ?? 0;
    const action = d.suggestedAction || "Karma Paket";
    const isRegional = /Bölgesel/i.test(action);
    const ndbiPct = EcoUtils.fmtDec((d.rNdbi || 0) * 100, 1);
    const ndviPct = EcoUtils.fmtDec((d.rNdvi || 0) * 100, 1);

    if (d.isCell) {
      const zoneLabel = d.isBuffer ? "500 m tampon kuşağı" : "mahalle çekirdeği";
      const s1 =
        `Seçili 100×100 m hücre (${d.cellId} — ${zoneLabel}) için gerçek gözlenen LST ${EcoUtils.fmtDec(d.lstObs, 1)} °C ` +
        `(XGBoost tahmini ${EcoUtils.fmtDec(d.lstPred, 1)} °C), kalibre nüfus ${EcoUtils.fmtInt(d.pop)} kişi ve ` +
        `öncelik puanı ${EcoUtils.fmtDec(d.priority, 2)} / 1,00 olarak hesaplanmıştır.`;
      const s2 = ((d.rNdbi || 0) + (d.rNdvi || 0)) <= 0.001
        ? "Bu hücrede pozitif yerel yüzey SHAP katkısı ≤ 0 olduğundan yüzey ısınması yerel betonlaşma veya bitki eksikliğinden çok bölgesel meteorolojik koşullarla ilişkilidir."
        : `Hücrenin yerel SHAP analizinde pozitif yüzey ısınma katkısı içinde yapılaşma yoğunluğu (r_NDBI) payı %${ndbiPct}, bitki örtüsü eksikliği (r_NDVI) payı %${ndviPct} olarak ölçülmüştür.`;
      const prox = d.nearCritical && d.nearestName
        ? `Bu hücre en yakın kritik tesise (${d.nearestName}, ${EcoUtils.fmtInt(d.nearestDist)} m) 300 m içinde yer almaktadır; `
        : (Number.isFinite(d.nearestDist) ? `En yakın kritik tesis ${EcoUtils.fmtInt(d.nearestDist)} m uzaklıktadır; ` : "");
      const s3 = isRegional
        ? `${prox}yerel yüzey açığı baskın olmadığı için fiziksel yüzey müdahalesi önceliği düşük olup aşırı sıcak günlerde erken uyarı önerilir.`
        : `${prox}bu hücre için öne çıkan ön değerlendirme paketi '${action}' olup uygulama öncesi saha etüdü gereklidir.`;
      return `${s1} ${s2} ${s3}`;
    }

    const s1 =
      `${d.title} çekirdek alanında 2023–2026 yaz dönemi gerçek USGS Landsat 8/9 yüzey sıcaklığı ortalaması ` +
      `${EcoUtils.fmtDec(d.lstObs, 1)} °C (XGBoost tahmini ${EcoUtils.fmtDec(d.lstPred, 1)} °C) olup, ` +
      `${EcoUtils.fmtInt(d.pop)} kalibre nüfus ve %${EcoUtils.fmtDec((d.vulnRatio || 0) * 100, 1)} hassas yaş grubu payı ile ` +
      `öncelik sıralamasında ${d.rank}. sıradadır (Öncelik puanı: ${EcoUtils.fmtDec(d.priority, 2)} / 1,00).`;
    const s2 = (d.posSurfaceCells || 0) > 0
      ? `Gerçek Sentinel-2 ve ERA5 girdileriyle hesaplanan yerel SHAP analizinde ${d.coreCells} çekirdek hücrenin ${d.posSurfaceCells} tanesinde pozitif yüzey ısınma katkısı ölçülmüş; bu hücrelerde göreli yüzey payı yapılaşma (r_NDBI) %${ndbiPct} ve bitki eksikliği (r_NDVI) %${ndviPct} olarak bulunmuştur.`
      : "Çekirdek hücrelerde pozitif yerel yüzey SHAP katkısı ≤ 0 olduğundan yüzey ısınması yerel doku eksikliğinden çok bölgesel meteorolojik koşullarla ilişkilidir.";
    const s3 = isRegional
      ? `Hücrelerin önemli bölümünde yerel beton/yeşil açığı baskın olmadığından (bölgesel meteoroloji baskın) fiziksel yüzey müdahalesi önceliği düşüktür; çevredeki ${okul} okul ve ${saglik} sağlık tesisi için aşırı sıcak dalgalarında erken uyarı ve mevcut yeşil dokunun korunması önerilir.`
      : `Hücre bazlı çoğunluk dağılımı, çevredeki ${okul} okul ve ${saglik} sağlık tesisi ile OSM uygunluk alanları birlikte değerlendirildiğinde öne çıkan ön değerlendirme paketi '${action}' olup, kesin uygulama öncesinde saha etüdü gereklidir.`;
    return `${s1} ${s2} ${s3}`;
  }

  function updateBar(key, val) {
    const pct = Math.max(0, Math.min(100, Math.round(val * 100)));
    const bar = document.getElementById(`bar-${key}`);
    const lbl = document.getElementById(`val-${key}`);
    if (bar) bar.style.width = `${pct}%`;
    if (lbl) lbl.textContent = EcoUtils.fmtDec(val, 2);
  }

  function setText(id, txt) {
    const el = document.getElementById(id);
    if (el) el.textContent = txt;
  }

  function escHtml(str) {
    return String(str ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function getSpeciesForMahalle(mahalleSummary) {
    if (!mahalleSummary) return [];
    let list = Array.isArray(mahalleSummary.recommended_tree_species)
      ? mahalleSummary.recommended_tree_species
      : [];

    if (!list.length && fallbackSpeciesDataset && Array.isArray(fallbackSpeciesDataset.species)) {
      const mLow = String(mahalleSummary.mahalle_adi || mahalleSummary.mahalle_name || "").toLowerCase();
      list = fallbackSpeciesDataset.species
        .filter((sp) => (sp.recommended_ankara_textures || []).some((t) => t.toLowerCase().includes(mLow)))
        .map((sp) => ({
          id: sp.id,
          latin_name: sp.latin_name,
          turkish_name: sp.turkish_name,
          category: sp.category,
          crown_diameter_m: [sp.crown_diameter_m_min, sp.crown_diameter_m_max],
          height_m: [sp.height_m_min, sp.height_m_max],
          wucols_ks_category: sp.wucols_ks_category,
          wucols_ks_range: sp.wucols_ks_range,
          growth_rate: sp.growth_rate,
          maturity_years_range: sp.maturity_years_range,
          drought_tolerance: sp.drought_tolerance,
          root_spread_and_invasiveness: sp.root_spread_and_invasiveness || "",
          ts8146_min_pipe_distance_m: sp.ts8146_min_pipe_distance_m,
          ogm_price_small_tl: sp.ogm_price_small_tl,
          ogm_price_large_tl: sp.ogm_price_large_tl,
          ogm_price_source: sp.ogm_price_source || "",
          cooling_role: sp.cooling_role,
          texture_match: (sp.recommended_ankara_textures || []).find((t) => t.toLowerCase().includes(mLow)) || ""
        }));
    }

    // Prioritize exact texture match, broadleaf summer cooling, and lower root/invasiveness risk
    return [...list].sort((a, b) => {
      const aSpec = /\(.*\)/.test(a.texture_match || "") ? 1 : 0;
      const bSpec = /\(.*\)/.test(b.texture_match || "") ? 1 : 0;
      if (aSpec !== bSpec) return aSpec - bSpec;
      const aRisk = /yüksek riskli|istilacılık yüksek|kırılma riski/i.test(a.root_spread_and_invasiveness || "") ? 1 : 0;
      const bRisk = /yüksek riskli|istilacılık yüksek|kırılma riski/i.test(b.root_spread_and_invasiveness || "") ? 1 : 0;
      if (aRisk !== bRisk) return aRisk - bRisk;
      const aLeaf = a.category === "Yapraklı" ? 0 : 1;
      const bLeaf = b.category === "Yapraklı" ? 0 : 1;
      return aLeaf - bLeaf;
    });
  }

  function formatRangeM(arr, fallbackText) {
    if (!Array.isArray(arr) || arr[0] === null || arr[0] === undefined) return fallbackText;
    const minV = Number(arr[0]);
    const maxV = Number(arr[1]);
    if (!Number.isFinite(minV)) return fallbackText;
    return Number.isFinite(maxV) && maxV !== minV ? `${minV}–${maxV} m` : `${minV} m`;
  }

  function formatPriceLine(sp) {
    const parts = [];
    if (sp.ogm_price_small_tl) parts.push(`Küçük/Tüplü: ${sp.ogm_price_small_tl} TL`);
    if (sp.ogm_price_large_tl) parts.push(`Büyük/Saksılı: ${sp.ogm_price_large_tl} TL`);
    return parts.length ? parts.join(" • ") : "OGM fidanlık teyidi gerekli";
  }

  function renderSpecies(mahalleSummary) {
    const listEl = document.getElementById("species-list");
    const countEl = document.getElementById("species-count-badge");
    const noteEl = document.getElementById("species-mahalle-note");
    const toggleBtn = document.getElementById("btn-toggle-species");
    if (!listEl) return;

    const mName = mahalleSummary.mahalle_adi || mahalleSummary.mahalle_name || "";
    const species = getSpeciesForMahalle(mahalleSummary);

    if (countEl) countEl.textContent = `${species.length} Doğrulanmış Tür`;
    if (noteEl) {
      noteEl.textContent =
        TEXTURE_NOTES[mName] ||
        `${mName} kentsel dokusuna uygun ABB & OGM doğrulanmış soğutucu ağaç türleri.`;
    }

    if (!species.length) {
      listEl.innerHTML = `<div class="text-xs text-slate-500 italic">Bu mahalle için ağaç türü kaydı bulunamadı.</div>`;
      if (toggleBtn) toggleBtn.classList.add("hidden");
      return;
    }

    const previewCount = 3;
    const visible = speciesExpanded ? species : species.slice(0, previewCount);

    listEl.innerHTML = visible.map((sp) => {
      const isLeaf = sp.category === "Yapraklı";
      const catBadge = isLeaf
        ? "bg-emerald-100 text-emerald-800 border-emerald-200"
        : "bg-teal-100 text-teal-800 border-teal-200";
      const parenMatch = (sp.texture_match || "").match(/\(([^)]+)\)/);
      const zoneTag = parenMatch
        ? `<span class="px-1.5 py-0.5 rounded text-[9px] font-semibold bg-slate-100 text-slate-700 border border-slate-200">${escHtml(parenMatch[1])}</span>`
        : "";
      const hasRisk = /yüksek riskli|istilacılık yüksek|kırılma riski/i.test(sp.root_spread_and_invasiveness || "");
      const ksRange = Array.isArray(sp.wucols_ks_range) && sp.wucols_ks_range.length === 2
        ? ` (${EcoUtils.fmtDec(sp.wucols_ks_range[0], 1)}–${EcoUtils.fmtDec(sp.wucols_ks_range[1], 1)})`
        : "";
      const heightTxt = formatRangeM(sp.height_m, "—");
      const crownTxt = formatRangeM(sp.crown_diameter_m, "PDF'te yok");
      const priceTxt = formatPriceLine(sp);

      return `
        <div class="rounded-lg border border-slate-200 bg-slate-50/70 p-2.5 space-y-1.5">
          <div class="flex items-start justify-between gap-2">
            <div class="min-w-0">
              <div class="text-xs font-bold text-slate-900 leading-tight">
                ${escHtml(sp.turkish_name)}
                <span class="font-normal italic text-slate-500 text-[11px]">(${escHtml(sp.latin_name)})</span>
              </div>
              <div class="text-[11px] text-slate-600 leading-snug mt-0.5">${escHtml(sp.cooling_role)}</div>
            </div>
            <div class="flex flex-col items-end gap-1 shrink-0">
              <span class="px-1.5 py-0.5 rounded text-[10px] font-bold border ${catBadge}">${escHtml(sp.category)}</span>
              ${zoneTag}
            </div>
          </div>

          <div class="grid grid-cols-2 gap-x-2 gap-y-1 text-[10px] text-slate-700 pt-1 border-t border-slate-200/80">
            <div><span class="text-slate-500">Boy / Taç:</span> <strong>${escHtml(heightTxt)}</strong> / ${escHtml(crownTxt)}</div>
            <div><span class="text-slate-500">WUCOLS Kₛ:</span> <strong>${escHtml(sp.wucols_ks_category)}</strong>${escHtml(ksRange)}</div>
            <div class="col-span-2"><span class="text-slate-500">Kuraklık:</span> ${escHtml(sp.drought_tolerance)}</div>
            <div class="col-span-2 flex items-center justify-between gap-2">
              <div class="truncate"><span class="text-slate-500">Fidan (2025–26):</span> <span class="font-medium text-slate-800">${escHtml(priceTxt)}</span></div>
              <button type="button" data-pick-species="${escHtml(sp.id)}" class="shrink-0 px-2 py-0.5 rounded bg-emerald-600 hover:bg-emerald-700 text-white text-[10px] font-semibold transition">
                Simülatörde Seç
              </button>
            </div>
          </div>

          ${hasRisk ? `
            <div class="text-[10px] text-amber-900 bg-amber-50 border border-amber-200 rounded px-2 py-1 leading-snug">
              <strong>Kök / Uygulama Uyarısı:</strong> ${escHtml(sp.root_spread_and_invasiveness)}
            </div>
          ` : ""}
        </div>
      `;
    }).join("");

    listEl.querySelectorAll("[data-pick-species]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const spId = btn.getAttribute("data-pick-species");
        if (window.EcoWorkspace && typeof window.EcoWorkspace.setMode === "function") {
          window.EcoWorkspace.setMode("simulator");
        }
        if (window.EcoScenario && typeof window.EcoScenario.selectSpecies === "function") {
          window.EcoScenario.selectSpecies(spId);
          const simSelect = document.getElementById("sim-tree-species");
          if (simSelect) simSelect.scrollIntoView({ behavior: "smooth", block: "center" });
        }
      });
    });

    if (toggleBtn) {
      if (species.length > previewCount) {
        toggleBtn.classList.remove("hidden");
        toggleBtn.textContent = speciesExpanded
          ? "Daha Az Göster"
          : `Tüm ${species.length} Doğrulanmış Türü Göster (+${species.length - previewCount} tür)`;
      } else {
        toggleBtn.classList.add("hidden");
      }
    }
  }

  /**
   * Builds the hidden #print-report container right before window.print()
   */
  function buildPrintReport() {
    const container = document.getElementById("print-report");
    if (!container || !currentSummary) return;

    const s = currentSummary;
    const sc = window.EcoScenario.getLastComputed();
    const cr = window.EcoCoolRoof ? window.EcoCoolRoof.getLastComputed() : null;
    const topSpecies = getSpeciesForMahalle(s).slice(0, 4);
    const okul = s.critical_facilities_300m?.okul ?? 0;
    const saglik = s.critical_facilities_300m?.saglik ?? 0;

    container.innerHTML = `
      <div style="border-bottom:2px solid #0f172a;padding-bottom:8px;margin-bottom:12px;display:flex;justify-content:space-between;align-items:flex-end;">
        <div>
          <div style="font-size:16pt;font-weight:800;color:#0f172a;">EcoPulse — Mahalle İklim Karar Destek Raporu</div>
          <div style="font-size:10pt;color:#475569;">Ankara Pilot Uygulaması • Ön Değerlendirme Çıktısı</div>
        </div>
        <div style="text-align:right;font-size:9pt;color:#475569;">
          <div><strong>Tarih:</strong> ${new Date().toLocaleDateString("tr-TR")}</div>
          <div><strong>Veri Dönemi:</strong> 2023–2026 Yaz</div>
        </div>
      </div>

      <div class="print-card" style="background:#f8fafc;">
        <div style="display:flex;justify-content:space-between;align-items:center;">
          <div>
            <div style="font-size:14pt;font-weight:700;">${s.mahalle_adi} (${s.ilce})${currentCell ? ` — Hücre: ${currentCell.cell_id}` : ""}</div>
            <div style="font-size:9.5pt;color:#475569;margin-top:2px;">
              Öncelik Sırası: #${s.priority_rank} | Tahmini Ort. LST: ${EcoUtils.fmtDec(currentCell ? currentCell.lst_pred_100m_c : s.mean_lst_pred_c, 1)} °C |
              Kalibre Nüfus: ${EcoUtils.fmtInt(currentCell ? currentCell.pop_cal : s.calibrated_pop_total)} kişi |
              300 m Kritik Tesis: ${okul} Okul, ${saglik} Sağlık
            </div>
          </div>
          <div style="font-size:13pt;font-weight:800;padding:6px 12px;border:1.5px solid #0f172a;border-radius:6px;">
            Öncelik: ${EcoUtils.fmtDec(currentCell ? currentCell.priority_score : s.priority_score, 2)} / 1,00
          </div>
        </div>
      </div>

      <div style="display:flex;gap:10px;margin-bottom:10px;">
        <div class="print-card" style="flex:1;margin-bottom:0;">
          <div style="font-weight:700;margin-bottom:6px;">H / E / V Öncelik Bileşenleri</div>
          <div style="font-size:9.5pt;line-height:1.6;">
            <div>Isı Tehlikesi (H — %40): <strong>${EcoUtils.fmtDec(currentCell ? currentCell.h_score : s.h_score, 2)}</strong></div>
            <div>Maruziyet (E — %35): <strong>${EcoUtils.fmtDec(currentCell ? currentCell.e_score : s.e_score, 2)}</strong></div>
            <div>Hassasiyet (V — %25): <strong>${EcoUtils.fmtDec(currentCell ? currentCell.v_score : s.v_score, 2)}</strong></div>
          </div>
        </div>
        <div class="print-card" style="flex:1;margin-bottom:0;">
          <div style="font-weight:700;margin-bottom:6px;">SHAP Yüzey Etken Oranları</div>
          <div style="font-size:9.5pt;line-height:1.6;">
            <div>Yapılaşma Yoğunluğu (r_NDBI): <strong>%${EcoUtils.fmtDec((currentCell ? currentCell.r_ndbi : s.r_ndbi) * 100, 1)}</strong></div>
            <div>Bitki Örtüsü Eksikliği (r_NDVI): <strong>%${EcoUtils.fmtDec((currentCell ? currentCell.r_ndvi : s.r_ndvi) * 100, 1)}</strong></div>
            <div>Önerilen Müdahale: <strong>${currentCell ? currentCell.suggested_action : s.suggested_action}</strong></div>
          </div>
          <div style="font-size:8pt;color:#64748b;margin-top:4px;">Pozitif yüzey SHAP katkıları arasındaki göreli paydır; doğrudan nedensellik göstermez.</div>
        </div>
      </div>

      <div class="print-card">
        <div style="font-weight:700;margin-bottom:4px;">Karar Özeti</div>
        <div style="font-size:9.8pt;line-height:1.45;">${escHtml(document.getElementById("diag-summary-tr")?.textContent || s.summary_tr)}</div>
      </div>

      ${sc && sc.combined ? `
      <div class="print-card">
        <div style="font-weight:700;margin-bottom:4px;">
          Dinamik Kentsel Müdahale Simülasyonu (Ayrı &amp; Birleşik Senaryo — LST ≠ Hava)
          <span style="font-weight:400;font-size:8.5pt;color:#475569;">
            (Rejim: ${escHtml(sc.regimeLabel || "2023–2026 Yaz Ort.")})
          </span>
        </div>
        <div style="font-size:8.5pt;color:#0f172a;margin-bottom:6px;background:#f8fafc;border:1px solid #e2e8f0;padding:4px 8px;border-radius:4px;">
          <strong>Baz Gerçek LST:</strong> ${EcoUtils.fmtDec(sc.baselineLst, 2)} °C →
          <strong>Simüle Ort. LST:</strong> ${EcoUtils.fmtDec(sc.simulatedLst, 2)} °C
          (<strong>Net ΔLST:</strong> ${sc.combined.deltaMid > 0.005 ? "+" : ""}${EcoUtils.fmtDec(sc.combined.deltaMid, 2)} °C |
          <strong>Örtüşme Düz.:</strong> ${sc.combined.overlapAdjMid > 0.0005 ? "+" : ""}${EcoUtils.fmtDec(sc.combined.overlapAdjMid, 2)} °C, κ = ${EcoUtils.fmtDec(sc.combined.kappa, 3)})
          ${sc.tree?.species ? ` | <strong>Seçili Tür:</strong> ${escHtml(sc.tree.species.turkish_name)} (${EcoUtils.fmtInt(sc.tree.count)} adet)` : ""}
        </div>
        <table class="print-table">
          <thead>
            <tr>
              <th>Ölçüt</th>
              <th>Ağaçlandırma</th>
              <th>Serin Asfalt</th>
              <th>Serin Çatı</th>
              <th>Birleşik</th>
            </tr>
          </thead>
          <tbody>
            <tr>
              <td>Uygulanan Miktar / Alan</td>
              <td>${EcoUtils.fmtInt(sc.tree.count)} adet (${EcoUtils.fmtInt(sc.tree.areaM2)} m²)</td>
              <td>${EcoUtils.fmtInt(sc.asphalt.areaM2)} m²</td>
              <td>${EcoUtils.fmtInt(sc.roof.areaM2)} m²</td>
              <td><strong>${EcoUtils.fmtInt(sc.combined.totalAreaM2)} m²</strong></td>
            </tr>
            <tr style="background:#f0fdf4;">
              <td><strong>Mahalle ΔLST (Orta)</strong></td>
              <td><strong>${EcoUtils.fmtDec(sc.tree.deltaMid, 2)} °C</strong></td>
              <td><strong>${sc.asphalt.deltaMid > 0.005 ? "+" : ""}${EcoUtils.fmtDec(sc.asphalt.deltaMid, 2)} °C</strong></td>
              <td><strong>${EcoUtils.fmtDec(sc.roof.deltaMid, 2)} °C</strong></td>
              <td><strong>${sc.combined.deltaMid > 0.005 ? "+" : ""}${EcoUtils.fmtDec(sc.combined.deltaMid, 2)} °C</strong></td>
            </tr>
            <tr>
              <td>İkincil Hava Duyarlılığı (Li 2025: %15–30)</td>
              <td>${EcoUtils.fmtDec(sc.tree.air.min, 2)} ila ${EcoUtils.fmtDec(sc.tree.air.max, 2)} °C</td>
              <td>${EcoUtils.fmtDec(sc.asphalt.air.min, 2)} ila ${EcoUtils.fmtDec(sc.asphalt.air.max, 2)} °C</td>
              <td>${EcoUtils.fmtDec(sc.roof.air.min, 2)} ila ${EcoUtils.fmtDec(sc.roof.air.max, 2)} °C</td>
              <td><strong>${EcoUtils.fmtDec(sc.combined.air.min, 2)} ila ${EcoUtils.fmtDec(sc.combined.air.max, 2)} °C</strong></td>
            </tr>
            <tr>
              <td>Yaklaşık Maliyet (TL)</td>
              <td>${EcoUtils.fmtInt(sc.tree.costTl)} TL</td>
              <td>${EcoUtils.fmtInt(sc.asphalt.costTl)} TL</td>
              <td>${EcoUtils.fmtInt(sc.roof.costTl)} TL</td>
              <td><strong>${EcoUtils.fmtInt(sc.combined.totalCostTl)} TL</strong></td>
            </tr>
            <tr>
              <td>Yıllık Su İhtiyacı (L/yıl)</td>
              <td>${EcoUtils.fmtInt(sc.tree.waterLYr)} L/yıl</td>
              <td>0 L/yıl</td>
              <td>0 L/yıl</td>
              <td><strong>${EcoUtils.fmtInt(sc.combined.totalWaterLYr)} L/yıl</strong></td>
            </tr>
            <tr>
              <td>Tahmini Erişilen Nüfus (kişi)</td>
              <td>${EcoUtils.fmtInt(sc.tree.pop)} kişi</td>
              <td>${EcoUtils.fmtInt(sc.asphalt.pop)} kişi</td>
              <td>${EcoUtils.fmtInt(sc.roof.pop)} kişi</td>
              <td><strong>${EcoUtils.fmtInt(sc.combined.pop)} kişi</strong></td>
            </tr>
          </tbody>
        </table>
      </div>` : ""}

      ${cr ? `
      <div class="print-card">
        <div style="font-weight:700;margin-bottom:5px;">
          Serin Çatı Eleme Hunisi &amp; Yaz Güneş Enerjisi Analizi (OSM + Sentinel-2 Albedo + PVGIS + CRRC)
        </div>
        <div style="font-size:8.8pt;line-height:1.5;color:#1e293b;">
          <div><strong>Eleme Hunisi (EPSG:32636):</strong> Toplam OSM Çatı ${EcoUtils.fmtInt(cr.totalRoofAreaM2)} m² → Ölçek Uygun (≥ 300 m²) ${EcoUtils.fmtInt(cr.scaleEligibleAreaM2)} m² → Koyu Çatı (α &lt; 0,25) ${EcoUtils.fmtInt(cr.dark025AreaM2)} m² → SHAP Öncelikli ${EcoUtils.fmtInt(cr.shapDarkAreaM2)} m²</div>
          <div><strong>Seçili Malzeme:</strong> ${escHtml(cr.materialName)} (3 Yıllık Yaşlanmış α = ${EcoUtils.fmtDec(cr.agedAlbedo, 2)}, Mevcut α = ${EcoUtils.fmtDec(cr.currentAlbedo, 3)}, Δα = +${EcoUtils.fmtDec(cr.deltaAlpha, 3)}) | <strong>PVGIS Haz–Ağu GHI:</strong> ${EcoUtils.fmtDec(cr.ghiJjaKwhM2, 1)} kWh/m²</div>
          <div><strong>Geri Yansıtılan Yaz Enerjisi:</strong> ${EcoUtils.fmtDec(cr.reflectedEnergyMwh, 1)} MWh | <strong>Tahmini Maliyet:</strong> ${EcoUtils.fmtInt(cr.totalCostTl)} TL (Sulama: 0 L) | <strong>Tahmini LST Aralığı:</strong> Çatı -${EcoUtils.fmtDec(cr.roofLstMin, 1)} ila -${EcoUtils.fmtDec(cr.roofLstMax, 1)} °C, Mahalle -${EcoUtils.fmtDec(cr.mahalleLstMin, 2)} ila -${EcoUtils.fmtDec(cr.mahalleLstMax, 2)} °C</div>
        </div>
      </div>` : ""}

      ${topSpecies.length ? `
      <div class="print-card">
        <div style="font-weight:700;margin-bottom:5px;">
          Önerilen Ankara Soğutucu Ağaç Türleri (ABB Rehberleri, OGM 2025–2026 &amp; TS 8146)
        </div>
        <table class="print-table">
          <thead>
            <tr>
              <th>Tür (Türkçe / Latince)</th>
              <th>Boy / Taç</th>
              <th>WUCOLS Kₛ</th>
              <th>OGM 2025–26 Fidan Fiyatı</th>
            </tr>
          </thead>
          <tbody>
            ${topSpecies.map((sp) => `
              <tr>
                <td><strong>${escHtml(sp.turkish_name)}</strong> (<em>${escHtml(sp.latin_name)}</em>)</td>
                <td>${escHtml(formatRangeM(sp.height_m, "—"))} / ${escHtml(formatRangeM(sp.crown_diameter_m, "PDF'te yok"))}</td>
                <td>${escHtml(sp.wucols_ks_category)}</td>
                <td>${escHtml(formatPriceLine(sp))}</td>
              </tr>
            `).join("")}
          </tbody>
        </table>
        <div style="font-size:8pt;color:#475569;margin-top:4px;">
          <strong>TS 8146 &amp; ABB Normu:</strong> Yeraltı borularına ≥ 2,5 m, kaldırım genişliği ≥ 1,5 m; ilk 4 yıl sıcak dönemlerde haftada 1, sonrasında ayda 1 sulama (Ankara ET₀: 900–1.200 mm/yıl).
        </div>
      </div>` : ""}

      <div style="font-size:8pt;color:#475569;border-top:1px solid #cbd5e1;padding-top:6px;line-height:1.4;">
        <strong>Bilimsel Sınırlar & Atıflar:</strong> Gösterilen sıcaklıklar uydu yüzey sıcaklığıdır (LST); hava sıcaklığı ile eşdeğer değildir (Li 2025: hava tepkisi %15–30). Soğuma aralıkları He (2025), Wu (2024), Badin (2021), Kappou (2022) ve Stüwe (2024) literatür ampirik bulgularına dayalı ön fizibilite tahminidir; doğrusal kesin nedensellik iddia edilmez. Nihai yatırımda ENVI-met / CFD mikro-iklim modellemesi gereklidir.<br/>
        Veri Dönemi: 2023–2026 Yaz | Kaynaklar: USGS Landsat 8/9, Copernicus Sentinel-2 & ERA5, WorldPop, TÜİK ADNKS, © OpenStreetMap contributors (ODbL), ABB, OGM 2025–2026, WUCOLS IV, TS 8146.
      </div>
    `;
  }

  return { init, setTreeData, renderMahalle, renderCell };
})();
