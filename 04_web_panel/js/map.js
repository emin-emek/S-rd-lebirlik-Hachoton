/**
 * EcoPulse Modül A — Etkileşimli Harita & 8 Katman Motoru
 * Leaflet preferCanvas: true + 6 GeoJSON stil katmanı + 2 Ek Üst Katman (30m PNG & 300m Tesis)
 */

window.EcoMap = (() => {
  let map = null;
  let beforeMap = null;
  let gridLayer = null;
  let beforeGridLayer = null;
  let pilotOutlineLayer = null;
  let overlay30m = null;
  let facilitiesLayer = null;

  let activeLayerKey = "lst_obs_c";
  let is30mActive = false;
  let isFacilitiesActive = false;
  let isSplitActive = false;
  let isSyncingViewport = false;
  let selectedCellId = null;
  let selectedLayerRef = null;
  let cachedGridGeoJson = null;
  let cachedPilotGeoJson = null;
  let lastSimMeta = null;
  const cellSimLookup = {}; // cell_id -> { base_c, sim_c, delta_c }

  const mahalleBoundsMap = {}; // mahalle_id ("M01"..) -> L.LatLngBounds
  let allPilotBounds = null;
  let onSelectCallback = null;
  let cleanFacilities = [];

  function haversineMeters(lat1, lon1, lat2, lon2) {
    const R = 6371000;
    const toRad = (d) => (d * Math.PI) / 180;
    const dLat = toRad(lat2 - lat1);
    const dLon = toRad(lon2 - lon1);
    const a =
      Math.sin(dLat / 2) ** 2 +
      Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2;
    return 2 * R * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a));
  }

  function init({ gridGeoJson, pilotGeoJson, facilitiesGeoJson, bounds30m, onSelect }) {
    onSelectCallback = onSelect;
    cachedGridGeoJson = gridGeoJson;
    cachedPilotGeoJson = pilotGeoJson;
    cleanFacilities = (facilitiesGeoJson && facilitiesGeoJson.features) ? facilitiesGeoJson.features : [];

    map = L.map("map", {
      preferCanvas: true,
      zoomControl: true,
      minZoom: 10,
      maxZoom: 18
    });

    // OpenStreetMap base layer styled via CSS grayscale filter (zero API key watermark)
    const osmTiles = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors',
      maxZoom: 19
    }).addTo(map);

    let tileErrors = 0;
    osmTiles.on("tileerror", () => {
      tileErrors += 1;
      if (tileErrors === 1) {
        const offEl = document.getElementById("offline-map-badge");
        if (offEl) offEl.classList.remove("hidden");
      }
    });

    // 1. Pilot Mahalle Sınırları & Etiketleri
    if (pilotGeoJson && pilotGeoJson.features) {
      const bufferFeatures = pilotGeoJson.features.filter((f) => f.properties?.is_buffer);
      if (bufferFeatures.length > 0) {
        L.geoJSON(
          { type: "FeatureCollection", features: bufferFeatures },
          {
            interactive: false,
            style: {
              color: "#64748b",
              weight: 1,
              dashArray: "3, 5",
              fillOpacity: 0
            }
          }
        ).addTo(map);
      }

      const coreFeatures = pilotGeoJson.features.filter((f) => !f.properties?.is_buffer);
      pilotOutlineLayer = L.geoJSON(
        { type: "FeatureCollection", features: coreFeatures },
        {
          interactive: false,
          style: {
            color: "#0f172a",
            weight: 2,
            dashArray: "6, 4",
            fillOpacity: 0
          },
          onEachFeature: (feature, layer) => {
            const p = feature.properties || {};
            const code = `M0${p.mahalle_id}`;
            const b = layer.getBounds();
            mahalleBoundsMap[code] = b;
            allPilotBounds = allPilotBounds ? allPilotBounds.extend(b) : L.latLngBounds(b.getSouthWest(), b.getNorthEast());

            const center = b.getCenter();
            L.marker([b.getNorth(), center.lng], {
              interactive: false,
              icon: L.divIcon({
                className: "mahalle-label-wrapper",
                html: `<span class="mahalle-label-icon">${p.mahalle_name}</span>`,
                iconSize: [0, 0],
                iconAnchor: [40, 18]
              })
            }).addTo(map);
          }
        }
      ).addTo(map);
    }

    // 2. 100 m Izgara Katmanı (6 analiz katmanı tek GeoJSON üzerinden setStyle ile)
    gridLayer = L.geoJSON(gridGeoJson, {
      style: styleFeature,
      onEachFeature: (feature, layer) => {
        const norm = EcoUtils.normalizeCellProps(feature.properties);
        feature._norm = norm;

        layer.bindTooltip("", {
          sticky: true,
          direction: "top",
          className: "eco-tooltip",
          opacity: 0.96
        });

        layer.on("mouseover", () => {
          const cfg = EcoUtils.LAYER_CONFIG[activeLayerKey];
          layer.setTooltipContent(cfg.formatTooltip(norm));
          if (norm.cell_id !== selectedCellId) {
            layer.setStyle({
              weight: 1.8,
              color: "#0f172a",
              fillOpacity: norm.is_buffer ? 0.65 : 0.92
            });
          }
        });

        layer.on("mouseout", () => {
          if (norm.cell_id !== selectedCellId) {
            gridLayer.resetStyle(layer);
          }
        });

        layer.on("click", (e) => {
          L.DomEvent.stopPropagation(e);
          selectCellLayer(layer, norm);
        });
      }
    }).addTo(map);

    if (pilotOutlineLayer) {
      pilotOutlineLayer.bringToFront();
    }

    // Başlangıç kadrajı: 4 pilot mahalle sağdaki katman kutusunun altında kalmadan tek ekranda
    if (allPilotBounds && allPilotBounds.isValid()) {
      map.fitBounds(allPilotBounds, {
        paddingTopLeft: [24, 24],
        paddingBottomRight: [275, 36]
      });
    } else {
      map.setView([39.935, 32.79], 12);
    }

    // 3. Ek Katman 1: 30 m İstatistiksel Keskinleştirme (PNG Overlay)
    if (bounds30m && Array.isArray(bounds30m.bounds)) {
      overlay30m = L.imageOverlay("data/lst_30m.png", bounds30m.bounds, {
        opacity: 0.75,
        interactive: false
      });
    }

    // 4. Ek Katman 2: 300 m Okul ve Hastane Katmanı
    if (facilitiesGeoJson && facilitiesGeoJson.features) {
      const group = L.layerGroup();
      facilitiesGeoJson.features.forEach((ft) => {
        const [lon, lat] = ft.geometry.coordinates;
        const p = ft.properties || {};
        const isSchool = p.type === "okul";
        const color = isSchool ? "#2563eb" : "#dc2626";

        // 300 m tampon çemberi (kesikli, çok hafif şeffaf)
        L.circle([lat, lon], {
          radius: 300,
          color: color,
          weight: 1.2,
          dashArray: "4, 4",
          fillColor: color,
          fillOpacity: 0.05,
          interactive: false
        }).addTo(group);

        // Tesis noktası
        const marker = L.circleMarker([lat, lon], {
          radius: 5,
          color: "#ffffff",
          weight: 1.5,
          fillColor: color,
          fillOpacity: 0.95
        });
        marker.bindPopup(
          `<div style="font-size:12px;">
            <div style="font-weight:700;color:${color}">${p.category_label || (isSchool ? "Okul" : "Sağlık Tesisi")}</div>
            <div>${p.name || "Tesis"}</div>
          </div>`
        );
        marker.addTo(group);
      });
      facilitiesLayer = group;
    }

    bindMapControls();
    updateLegend();
  }

  function styleFeature(feature) {
    const norm = feature._norm || EcoUtils.normalizeCellProps(feature.properties);
    const fill = EcoUtils.getColorForLayer(activeLayerKey, norm);
    const isSelected = norm.cell_id === selectedCellId;

    return {
      fillColor: fill,
      fillOpacity: isSelected ? 0.95 : (norm.is_buffer ? 0.42 : 0.80),
      color: isSelected ? "#000000" : "rgba(15, 23, 42, 0.14)",
      weight: isSelected ? 3 : 0.5
    };
  }

  function selectCellLayer(layer, norm) {
    const prev = selectedLayerRef;
    selectedCellId = norm.cell_id;
    selectedLayerRef = layer;

    if (prev && prev !== layer) {
      gridLayer.resetStyle(prev);
    }
    layer.setStyle({
      weight: 3,
      color: "#000000",
      fillOpacity: 0.95
    });
    if (layer.bringToFront) layer.bringToFront();

    // En yakın temiz kritik tesisi (sadece okul/hastane) hesapla
    let enrichedNorm = norm;
    if (cleanFacilities.length > 0 && layer.getBounds) {
      const c = layer.getBounds().getCenter();
      let bestDist = Infinity;
      let bestFac = null;
      for (const ft of cleanFacilities) {
        const [fLon, fLat] = ft.geometry.coordinates;
        const d = haversineMeters(c.lat, c.lng, fLat, fLon);
        if (d < bestDist) {
          bestDist = d;
          bestFac = ft.properties;
        }
      }
      if (bestFac) {
        enrichedNorm = {
          ...norm,
          nearest_critical_facility_m: Math.round(bestDist),
          nearest_facility_name: bestFac.name,
          nearest_facility_category: bestFac.category_label,
          near_critical_300m: bestDist <= 300
        };
      }
    }

    if (onSelectCallback) {
      onSelectCallback({ mode: "cell", cell: enrichedNorm, mahalleCode: enrichedNorm.mahalle_id });
    }
  }

  function clearCellSelection() {
    const prev = selectedLayerRef;
    selectedCellId = null;
    selectedLayerRef = null;
    if (prev && gridLayer) {
      gridLayer.resetStyle(prev);
    }
  }

  function setAnalysisLayer(layerKey) {
    activeLayerKey = layerKey;
    const radio = document.querySelector(`input[name="analysis-layer"][value="${layerKey}"]`);
    if (radio && !radio.checked) radio.checked = true;
    if (gridLayer) {
      gridLayer.setStyle(styleFeature);
      if (selectedLayerRef && selectedLayerRef.bringToFront) {
        selectedLayerRef.bringToFront();
      }
    }
    updateLegend();
    updateCompareBarHighlight();
    EcoWarnings.updateBanner(activeLayerKey, is30mActive);
  }

  function ensureBeforeMap() {
    if (beforeMap || !cachedGridGeoJson) return;
    beforeMap = L.map("map-before", {
      preferCanvas: true,
      zoomControl: true,
      minZoom: 10,
      maxZoom: 18
    });

    L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
      attribution: '&copy; OpenStreetMap',
      maxZoom: 19
    }).addTo(beforeMap);

    if (cachedPilotGeoJson && cachedPilotGeoJson.features) {
      const coreFeatures = cachedPilotGeoJson.features.filter((f) => !f.properties?.is_buffer);
      L.geoJSON(
        { type: "FeatureCollection", features: coreFeatures },
        {
          interactive: false,
          style: { color: "#0f172a", weight: 2, dashArray: "6, 4", fillOpacity: 0 }
        }
      ).addTo(beforeMap);
    }

    beforeGridLayer = L.geoJSON(cachedGridGeoJson, {
      style: (feature) => {
        const norm = feature._norm || EcoUtils.normalizeCellProps(feature.properties);
        const simRec = cellSimLookup[norm.cell_id];
        const baseVal = simRec ? simRec.base_c : norm.lst_obs_c;
        const fill = EcoUtils.getColorForLayer("lst_obs_c", { ...norm, lst_obs_c: baseVal });
        return {
          fillColor: fill,
          fillOpacity: norm.is_buffer ? 0.42 : 0.82,
          color: "rgba(15, 23, 42, 0.14)",
          weight: 0.5
        };
      },
      onEachFeature: (feature, layer) => {
        const norm = EcoUtils.normalizeCellProps(feature.properties);
        feature._norm = norm;
        layer.bindTooltip("", { sticky: true, direction: "top", className: "eco-tooltip", opacity: 0.96 });
        layer.on("mouseover", () => {
          const simRec = cellSimLookup[norm.cell_id];
          const baseVal = simRec ? simRec.base_c : norm.lst_obs_c;
          layer.setTooltipContent(`${norm.mahalle_adi} | Öncesi (Baz LST): ${EcoUtils.fmtDec(baseVal, 1)} °C`);
        });
      }
    }).addTo(beforeMap);

    // Bidirectional pan/zoom sync
    map.on("move", () => {
      if (!isSplitActive || isSyncingViewport || !beforeMap) return;
      isSyncingViewport = true;
      beforeMap.setView(map.getCenter(), map.getZoom(), { animate: false });
      isSyncingViewport = false;
    });
    beforeMap.on("move", () => {
      if (!isSplitActive || isSyncingViewport || !map) return;
      isSyncingViewport = true;
      map.setView(beforeMap.getCenter(), beforeMap.getZoom(), { animate: false });
      isSyncingViewport = false;
    });
  }

  function setCompareMode(mode) {
    const beforeWrap = document.getElementById("map-before-wrap");
    const afterBadge = document.getElementById("split-after-badge");
    const layerBox = document.getElementById("layer-control-box");
    const layerBoxBody = document.getElementById("layer-box-body");

    if (mode === "split") {
      isSplitActive = true;
      if (beforeWrap) beforeWrap.classList.remove("hidden");
      if (afterBadge) afterBadge.classList.remove("hidden");
      if (layerBox) {
        layerBox.classList.remove("top-2", "sm:top-3");
        layerBox.classList.add("top-12");
      }
      if (layerBoxBody) layerBoxBody.classList.add("hidden");
      ensureBeforeMap();
      setAnalysisLayer("sim_lst_c");
      setTimeout(() => {
        if (map) map.invalidateSize();
        if (beforeMap && map) {
          beforeMap.invalidateSize();
          isSyncingViewport = true;
          beforeMap.setView(map.getCenter(), map.getZoom(), { animate: false });
          isSyncingViewport = false;
        }
      }, 40);
    } else {
      isSplitActive = false;
      if (beforeWrap) beforeWrap.classList.add("hidden");
      if (afterBadge) afterBadge.classList.add("hidden");
      if (layerBox) {
        layerBox.classList.remove("top-12");
        layerBox.classList.add("top-2", "sm:top-3");
      }
      if (mode === "before") setAnalysisLayer("lst_obs_c");
      else if (mode === "after") setAnalysisLayer("sim_lst_c");
      else if (mode === "delta") setAnalysisLayer("sim_delta_lst_c");
      setTimeout(() => {
        if (map) map.invalidateSize();
      }, 40);
    }
    updateCompareBarHighlight();
  }

  function updateCompareBarHighlight() {
    document.querySelectorAll("[data-map-mode]").forEach((btn) => {
      const m = btn.getAttribute("data-map-mode");
      const active =
        (m === "split" && isSplitActive) ||
        (!isSplitActive && m === "before" && activeLayerKey === "lst_obs_c") ||
        (!isSplitActive && m === "after" && activeLayerKey === "sim_lst_c") ||
        (!isSplitActive && m === "delta" && activeLayerKey === "sim_delta_lst_c");
      btn.classList.toggle("bg-teal-600", active);
      btn.classList.toggle("text-white", active);
      btn.classList.toggle("border-teal-700", active);
      if (m !== "split") {
        btn.classList.toggle("bg-slate-50", !active);
        btn.classList.toggle("text-slate-700", !active);
      } else {
        btn.classList.toggle("bg-teal-50", !active);
        btn.classList.toggle("text-teal-900", !active);
      }
    });
  }

  function applySimulation(computeCellSimFn, summaryMeta = null) {
    if (!gridLayer || typeof computeCellSimFn !== "function") return;
    lastSimMeta = summaryMeta || lastSimMeta;

    gridLayer.eachLayer((layer) => {
      const norm = layer.feature?._norm;
      if (!norm) return;
      const res = computeCellSimFn(norm);
      if (res) {
        norm.sim_base_c = res.base_c;
        norm.sim_lst_c = res.sim_c;
        norm.sim_delta_lst_c = Number.isFinite(res.delta_c) ? res.delta_c : (res.sim_c - res.base_c);
        cellSimLookup[norm.cell_id] = {
          base_c: norm.sim_base_c,
          sim_c: norm.sim_lst_c,
          delta_c: norm.sim_delta_lst_c
        };
      }
    });

    if (activeLayerKey === "sim_lst_c" || activeLayerKey === "sim_delta_lst_c") {
      gridLayer.setStyle(styleFeature);
      if (selectedLayerRef && selectedLayerRef.bringToFront) {
        selectedLayerRef.bringToFront();
      }
    }

    if (beforeGridLayer) {
      beforeGridLayer.setStyle((feature) => {
        const norm = feature._norm || EcoUtils.normalizeCellProps(feature.properties);
        const simRec = cellSimLookup[norm.cell_id];
        const baseVal = simRec ? simRec.base_c : norm.lst_obs_c;
        const fill = EcoUtils.getColorForLayer("lst_obs_c", { ...norm, lst_obs_c: baseVal });
        return {
          fillColor: fill,
          fillOpacity: norm.is_buffer ? 0.42 : 0.82,
          color: "rgba(15, 23, 42, 0.14)",
          weight: 0.5
        };
      });
    }

    if (lastSimMeta) {
      const sign = lastSimMeta.deltaMid > 0.005 ? "+" : "";
      const deltaTxt = Math.abs(lastSimMeta.deltaMid) < 0.0005 ? "0,00 °C" : `${sign}${EcoUtils.fmtDec(lastSimMeta.deltaMid, 2)} °C`;
      const sumEl = document.getElementById("map-compare-summary");
      if (sumEl) {
        sumEl.textContent = `${lastSimMeta.activeMahalleName}: ${EcoUtils.fmtDec(lastSimMeta.baselineLst, 2)} → ${EcoUtils.fmtDec(lastSimMeta.simulatedLst, 2)} °C (${deltaTxt} • Mahalle ölçeği)`;
      }
      const bEl = document.getElementById("split-before-val");
      const aEl = document.getElementById("split-after-val");
      const dEl = document.getElementById("split-delta-val");
      if (bEl) bEl.textContent = `${EcoUtils.fmtDec(lastSimMeta.baselineLst, 2)} °C`;
      if (aEl) aEl.textContent = `${EcoUtils.fmtDec(lastSimMeta.simulatedLst, 2)} °C`;
      if (dEl) dEl.textContent = `Δ ${deltaTxt}`;
    }
  }

  function toggle30mOverlay(enabled) {
    is30mActive = enabled;
    if (overlay30m) {
      if (enabled) {
        overlay30m.addTo(map);
      } else if (map.hasLayer(overlay30m)) {
        map.removeLayer(overlay30m);
      }
    }
    const sliderWrap = document.getElementById("opacity-30m-wrap");
    if (sliderWrap) {
      sliderWrap.classList.toggle("opacity-45", !enabled);
    }
    EcoWarnings.updateBanner(activeLayerKey, is30mActive);
  }

  function toggleFacilitiesLayer(enabled) {
    isFacilitiesActive = enabled;
    if (facilitiesLayer) {
      if (enabled) {
        facilitiesLayer.addTo(map);
      } else if (map.hasLayer(facilitiesLayer)) {
        map.removeLayer(facilitiesLayer);
      }
    }
  }

  function flyToMahalle(mahalleCode) {
    if (!map) return;
    if (mahalleCode === "ALL") {
      if (allPilotBounds && allPilotBounds.isValid()) {
        map.flyToBounds(allPilotBounds, {
          paddingTopLeft: [24, 24],
          paddingBottomRight: [275, 36],
          duration: 0.7
        });
      }
      return;
    }
    const b = mahalleBoundsMap[mahalleCode];
    if (b && b.isValid()) {
      map.flyToBounds(b, {
        paddingTopLeft: [40, 40],
        paddingBottomRight: [280, 40],
        duration: 0.7,
        maxZoom: 15
      });
    }
  }

  function updateLegend() {
    const cfg = EcoUtils.LAYER_CONFIG[activeLayerKey];
    if (!cfg) return;
    const titleEl = document.getElementById("legend-title");
    const barEl = document.getElementById("legend-gradient");
    const minEl = document.getElementById("legend-min");
    const midEl = document.getElementById("legend-mid");
    const maxEl = document.getElementById("legend-max");
    const note30El = document.getElementById("legend-30m-note");

    if (titleEl) titleEl.textContent = cfg.title;
    if (barEl) barEl.style.background = EcoUtils.stopsToCssGradient(cfg.stops);
    if (minEl) minEl.textContent = cfg.minLabel;
    if (midEl) midEl.textContent = cfg.midLabel;
    if (maxEl) maxEl.textContent = cfg.maxLabel;
    if (note30El) note30El.classList.toggle("hidden", !is30mActive);
  }

  function bindMapControls() {
    document.querySelectorAll('input[name="analysis-layer"]').forEach((radio) => {
      radio.addEventListener("change", (e) => {
        if (e.target.checked) setAnalysisLayer(e.target.value);
      });
    });

    const chk30m = document.getElementById("chk-30m-overlay");
    const rng30m = document.getElementById("rng-30m-opacity");
    const lbl30m = document.getElementById("lbl-30m-opacity");

    if (chk30m) {
      chk30m.addEventListener("change", (e) => {
        toggle30mOverlay(e.target.checked);
        updateLegend();
      });
    }
    if (rng30m) {
      rng30m.addEventListener("input", (e) => {
        const pct = Number(e.target.value);
        if (lbl30m) lbl30m.textContent = `${pct}%`;
        if (overlay30m) overlay30m.setOpacity(pct / 100);
      });
    }

    const chkFac = document.getElementById("chk-facilities");
    if (chkFac) {
      chkFac.addEventListener("change", (e) => toggleFacilitiesLayer(e.target.checked));
    }

    // Mobile/tablet collapsible layer box
    const toggleBoxBtn = document.getElementById("btn-toggle-layers");
    const layerBoxBody = document.getElementById("layer-box-body");
    if (toggleBoxBtn && layerBoxBody) {
      toggleBoxBtn.addEventListener("click", () => {
        layerBoxBody.classList.toggle("hidden");
      });
    }

    // Before/After/Delta/Split comparison toolbar
    document.querySelectorAll("[data-map-mode]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const mode = btn.getAttribute("data-map-mode");
        if (mode === "split" && isSplitActive) {
          setCompareMode("after");
        } else {
          setCompareMode(mode);
        }
      });
    });
    updateCompareBarHighlight();
  }

  function refreshLayout() {
    if (map) map.invalidateSize();
    if (beforeMap && isSplitActive) {
      beforeMap.invalidateSize();
      if (map) {
        isSyncingViewport = true;
        beforeMap.setView(map.getCenter(), map.getZoom(), { animate: false });
        isSyncingViewport = false;
      }
    }
  }

  return {
    init,
    flyToMahalle,
    clearCellSelection,
    setAnalysisLayer,
    setCompareMode,
    applySimulation,
    refreshLayout,
    getActiveLayer: () => activeLayerKey,
    isSplitComparisonActive: () => isSplitActive
  };
})();
