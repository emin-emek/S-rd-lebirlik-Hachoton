/**
 * EcoPulse App Coordinator — Loads static data & wires Map, Panel, Scenario & Warnings
 */

(async function bootstrapEcoPulse() {
  const loadingEl = document.getElementById("loading-overlay");

  function parseCsv(text) {
    const lines = text.trim().split(/\r?\n/);
    if (lines.length < 2) return [];
    const headers = splitCsvLine(lines[0]);
    return lines.slice(1).map((line) => {
      const cols = splitCsvLine(line);
      const obj = {};
      headers.forEach((h, i) => {
        obj[h] = cols[i] ?? "";
      });
      return obj;
    });
  }

  function splitCsvLine(line) {
    const result = [];
    let cur = "";
    let inQuotes = false;
    for (let i = 0; i < line.length; i++) {
      const ch = line[i];
      if (ch === '"') {
        inQuotes = !inQuotes;
      } else if (ch === "," && !inQuotes) {
        result.push(cur.trim());
        cur = "";
      } else {
        cur += ch;
      }
    }
    result.push(cur.trim());
    return result;
  }

  try {
    const DATA_V = "20261203h";
    const [gridRes, pilotRes, summaryRes, facRes, boundsRes, valRes, sensRes, simRes, speciesRes, coolRoofRes] = await Promise.all([
      fetch(`data/ankara_final_100m.geojson?v=${DATA_V}`),
      fetch(`data/pilot_mahalleler.geojson?v=${DATA_V}`),
      fetch(`data/mahalle_senaryo_ozet.json?v=${DATA_V}`),
      fetch(`data/kritik_tesisler.geojson?v=${DATA_V}`),
      fetch(`data/bounds.json?v=${DATA_V}`),
      fetch(`data/validation_metrics.json?v=${DATA_V}`),
      fetch(`data/sensitivity_report.csv?v=${DATA_V}`),
      fetch(`data/simulation_presets.json?v=${DATA_V}`),
      fetch(`data/ankara_agac_turleri.json?v=${DATA_V}`).catch(() => ({ ok: false })),
      fetch(`data/cool_roof_analysis.json?v=${DATA_V}`).catch(() => ({ ok: false }))
    ]);

    if (!gridRes.ok || !summaryRes.ok) {
      throw new Error("Veri dosyaları yüklenemedi. Lütfen uygulamayı bir web sunucusu (Live Server) üzerinden açın.");
    }

    const [gridGeoJson, pilotGeoJson, summaryData, facilitiesGeoJson, bounds30m, validationMetrics, sensText, simulationPresets, speciesDataset, coolRoofData] =
      await Promise.all([
        gridRes.json(),
        pilotRes.ok ? pilotRes.json() : null,
        summaryRes.json(),
        facRes.ok ? facRes.json() : null,
        boundsRes.ok ? boundsRes.json() : null,
        valRes.ok ? valRes.json() : null,
        sensRes.ok ? sensRes.text() : "",
        simRes.ok ? simRes.json() : null,
        speciesRes.ok ? speciesRes.json() : null,
        coolRoofRes.ok ? coolRoofRes.json() : null
      ]);

    const sensitivityRows = sensText ? parseCsv(sensText) : (summaryData.sensitivity_summary || []);
    const byCode = summaryData.by_code || {};

    // Initialize Modules
    EcoWarnings.init(validationMetrics, sensitivityRows);
    EcoScenario.init({
      simulationPresets,
      coolRoofData,
      allMahalles: summaryData.mahalle_summaries || [],
      onSimulationUpdate: (fn, summaryMeta) => EcoMap.applySimulation(fn, summaryMeta),
      onRoofSync: (payload) => {
        if (window.EcoCoolRoof && typeof EcoCoolRoof.syncFromScenario === "function") {
          EcoCoolRoof.syncFromScenario(payload);
        }
      }
    });
    if (window.EcoCoolRoof && coolRoofData) {
      EcoCoolRoof.init(coolRoofData, {
        onChange: (payload) => {
          if (window.EcoScenario && typeof EcoScenario.syncFromCoolRoofModule === "function") {
            EcoScenario.syncFromCoolRoofModule(payload);
          }
        }
      });
    }
    EcoPanel.init((mahalleCode) => {
      selectMahalle(mahalleCode, false);
    });
    if (typeof EcoPanel.setTreeData === "function") {
      EcoPanel.setTreeData(summaryData.tree_species_standards || null, speciesDataset || null);
    }

    function selectMahalle(mahalleCode, doFly = true) {
      EcoMap.clearCellSelection();
      if (doFly) EcoMap.flyToMahalle(mahalleCode);

      if (mahalleCode === "ALL") {
        // Highlight "Tümü" button, keep current or Demetevler in panel
        highlightNavBtn("ALL");
        return;
      }

      const m = byCode[mahalleCode];
      if (m) {
        highlightNavBtn(mahalleCode);
        EcoPanel.renderMahalle(m);
        EcoScenario.setMahalle(m);
        if (window.EcoCoolRoof) EcoCoolRoof.setMahalle(mahalleCode, null);
      }
    }

    function highlightNavBtn(code) {
      document.querySelectorAll("[data-mahalle-btn]").forEach((btn) => {
        const isActive = btn.getAttribute("data-mahalle-btn") === code;
        btn.classList.toggle("bg-teal-600", isActive);
        btn.classList.toggle("text-white", isActive);
        btn.classList.toggle("border-teal-600", isActive);
        btn.classList.toggle("shadow-sm", isActive);
        btn.classList.toggle("bg-slate-50", !isActive);
        btn.classList.toggle("text-slate-700", !isActive);
        btn.classList.toggle("border-slate-200", !isActive);
      });
    }

    let activeWorkspaceMode = "diagnosis";
    const DEFAULT_PANEL_PCT = { diagnosis: 38, simulator: 48 };
    const customPanelPct = { diagnosis: null, simulator: null };

    function applyPanelWidthPct(pct) {
      const panelCol = document.getElementById("workspace-panel-col");
      if (!panelCol) return;
      const clamped = Math.max(24, Math.min(72, pct));
      panelCol.style.width = `${clamped.toFixed(2)}%`;
    }

    function initWorkspaceResizer() {
      const grid = document.getElementById("workspace-grid");
      const resizer = document.getElementById("workspace-resizer");
      const panelCol = document.getElementById("workspace-panel-col");
      if (!grid || !resizer || !panelCol) return;

      let dragging = false;
      let rafId = null;

      function scheduleLayoutRefresh() {
        if (rafId !== null) return;
        rafId = window.requestAnimationFrame(() => {
          rafId = null;
          if (window.EcoMap && typeof EcoMap.refreshLayout === "function") {
            EcoMap.refreshLayout();
          }
          if (activeWorkspaceMode === "simulator" && window.EcoScenario && typeof EcoScenario.resizeCharts === "function") {
            EcoScenario.resizeCharts();
          }
        });
      }

      function updateWidthFromClientX(clientX) {
        const rect = grid.getBoundingClientRect();
        if (rect.width <= 0) return;
        const minPanelPx = Math.max(320, rect.width * 0.24);
        const maxPanelPx = Math.min(rect.width - 280, rect.width * 0.72);
        const rawPanelPx = rect.right - clientX;
        const clampedPx = Math.max(minPanelPx, Math.min(maxPanelPx, rawPanelPx));
        const pct = (clampedPx / rect.width) * 100;
        customPanelPct[activeWorkspaceMode] = pct;
        panelCol.style.width = `${pct.toFixed(2)}%`;
        scheduleLayoutRefresh();
      }

      resizer.addEventListener("pointerdown", (e) => {
        if (window.innerWidth <= 1024) return;
        dragging = true;
        document.body.classList.add("is-resizing");
        try {
          resizer.setPointerCapture(e.pointerId);
        } catch (_) {}
        updateWidthFromClientX(e.clientX);
        e.preventDefault();
      });

      resizer.addEventListener("pointermove", (e) => {
        if (!dragging) return;
        updateWidthFromClientX(e.clientX);
      });

      function stopDrag(e) {
        if (!dragging) return;
        dragging = false;
        document.body.classList.remove("is-resizing");
        try {
          if (e && e.pointerId !== undefined) resizer.releasePointerCapture(e.pointerId);
        } catch (_) {}
        if (window.EcoMap && typeof EcoMap.refreshLayout === "function") {
          EcoMap.refreshLayout();
        }
        if (activeWorkspaceMode === "simulator" && window.EcoScenario && typeof EcoScenario.resizeCharts === "function") {
          EcoScenario.resizeCharts();
        }
      }

      resizer.addEventListener("pointerup", stopDrag);
      resizer.addEventListener("pointercancel", stopDrag);

      resizer.addEventListener("dblclick", () => {
        if (window.innerWidth <= 1024) return;
        customPanelPct[activeWorkspaceMode] = null;
        applyPanelWidthPct(DEFAULT_PANEL_PCT[activeWorkspaceMode]);
        setTimeout(() => {
          if (window.EcoMap && typeof EcoMap.refreshLayout === "function") EcoMap.refreshLayout();
          if (activeWorkspaceMode === "simulator" && window.EcoScenario && typeof EcoScenario.resizeCharts === "function") {
            EcoScenario.resizeCharts();
          }
        }, 180);
      });
    }

    initWorkspaceResizer();

    function setWorkspaceMode(mode) {
      activeWorkspaceMode = mode === "simulator" ? "simulator" : "diagnosis";
      const isSim = activeWorkspaceMode === "simulator";

      const mapCol = document.getElementById("workspace-map-col");
      const panelCol = document.getElementById("workspace-panel-col");
      const compareBar = document.getElementById("map-compare-bar");
      const diagPanel = document.getElementById("diagnostic-panel");
      const simPanel = document.getElementById("scenario-simulator-panel");
      const crPanel = document.getElementById("cool-roof-panel");
      const spPanel = document.getElementById("species-panel-card");

      if (mapCol && panelCol) {
        const targetPct = customPanelPct[activeWorkspaceMode] ?? DEFAULT_PANEL_PCT[activeWorkspaceMode];
        applyPanelWidthPct(targetPct);
        panelCol.scrollTop = 0;
      }

      if (compareBar) compareBar.classList.toggle("hidden", !isSim);
      if (diagPanel) diagPanel.classList.toggle("hidden", isSim);
      if (crPanel) crPanel.classList.toggle("hidden", isSim);
      if (spPanel) spPanel.classList.toggle("hidden", !isSim);
      if (simPanel) simPanel.classList.toggle("hidden", !isSim);

      // Show simulation map layers (Simüle LST & ΔLST) only in Simulator mode
      document.querySelectorAll('[data-sim-only-layer="true"]').forEach((el) => {
        el.classList.toggle("hidden", !isSim);
      });
      const layerTitleEl = document.getElementById("layer-box-title");
      if (layerTitleEl) {
        layerTitleEl.textContent = isSim ? "Harita Katmanları (10)" : "Harita Katmanları (8)";
      }

      // Highlight top mode buttons (soft light header theme)
      document.querySelectorAll("[data-workspace-mode]").forEach((btn) => {
        const active = btn.getAttribute("data-workspace-mode") === activeWorkspaceMode;
        btn.setAttribute("aria-selected", active ? "true" : "false");
        btn.classList.toggle("bg-teal-600", active);
        btn.classList.toggle("text-white", active);
        btn.classList.toggle("shadow-sm", active);
        btn.classList.toggle("text-slate-600", !active);
        btn.classList.toggle("hover:text-slate-900", !active);
        btn.classList.toggle("hover:bg-white/70", !active);
      });

      if (isSim) {
        // Simülatör moduna geçince harita simüle LST katmanını göstersin
        const curLayer = EcoMap.getActiveLayer();
        if (curLayer !== "sim_lst_c" && curLayer !== "sim_delta_lst_c") {
          EcoMap.setAnalysisLayer("sim_lst_c");
        }
        // Chart.js gizliyken açıldığı için boyutlarını ve veriyi tazele
        setTimeout(() => {
          EcoScenario.recalculate();
          EcoScenario.resizeCharts();
          EcoMap.refreshLayout();
        }, 60);
        setTimeout(() => {
          EcoScenario.resizeCharts();
          EcoMap.refreshLayout();
        }, 250);
      } else {
        // Teşhis moduna dönünce bölünmüş karşılaştırmayı kapat ve haritayı tazele
        if (EcoMap.isSplitComparisonActive()) {
          EcoMap.setCompareMode("before");
        } else if (EcoMap.getActiveLayer() === "sim_lst_c" || EcoMap.getActiveLayer() === "sim_delta_lst_c") {
          EcoMap.setAnalysisLayer("lst_obs_c");
        }
        setTimeout(() => {
          EcoMap.refreshLayout();
        }, 250);
      }
    }

    window.EcoWorkspace = {
      setMode: setWorkspaceMode,
      getMode: () => activeWorkspaceMode
    };

    // Bind Workspace Mode Buttons & Quick Simulator CTA
    document.querySelectorAll("[data-workspace-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        setWorkspaceMode(btn.getAttribute("data-workspace-mode"));
      });
    });
    const goSimBtn = document.getElementById("btn-go-simulator");
    if (goSimBtn) {
      goSimBtn.addEventListener("click", () => setWorkspaceMode("simulator"));
    }
    const roofToSimBtn = document.getElementById("btn-roof-to-simulator");
    if (roofToSimBtn) {
      roofToSimBtn.addEventListener("click", () => {
        setWorkspaceMode("simulator");
        setTimeout(() => {
          const roofInp = document.getElementById("inp-roof-m2");
          if (roofInp) roofInp.scrollIntoView({ behavior: "smooth", block: "center" });
        }, 80);
      });
    }

    // Bind Top-Bar Pilot Neighborhood Shortcut Buttons
    document.querySelectorAll("[data-mahalle-btn]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const code = btn.getAttribute("data-mahalle-btn");
        selectMahalle(code, true);
      });
    });

    // Initialize Map
    EcoMap.init({
      gridGeoJson,
      pilotGeoJson,
      facilitiesGeoJson,
      bounds30m,
      onSelect: ({ mode, cell, mahalleCode }) => {
        const m = byCode[mahalleCode] || byCode.M01;
        if (mode === "cell" && cell) {
          highlightNavBtn(mahalleCode);
          EcoPanel.renderCell(cell, m);
          EcoScenario.setMahalle(m);
          if (window.EcoCoolRoof) EcoCoolRoof.setMahalle(mahalleCode, cell);
        }
      }
    });

    // Default startup selection: highest-risk pilot neighborhood (Demetevler / M01)
    selectMahalle("M01", false);

    if (loadingEl) {
      loadingEl.classList.add("opacity-0", "pointer-events-none");
      setTimeout(() => loadingEl.remove(), 300);
    }
  } catch (err) {
    console.error("EcoPulse başlatma hatası:", err);
    if (loadingEl) {
      loadingEl.innerHTML = `
        <div class="bg-white border border-red-300 rounded-xl p-6 max-w-md text-center shadow-lg">
          <div class="text-red-600 font-bold text-base mb-2">Veri Yükleme Hatası</div>
          <p class="text-slate-600 text-sm">${err.message}</p>
        </div>
      `;
    }
  }
})();
