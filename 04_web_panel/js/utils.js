/**
 * EcoPulse Web Panel — Utilities, Schema Adapter & Color Scales
 * Supports both canonical contract names (lst_obs_c, h_score, ...)
 * and repository column names (lst_celsius, H_heat, ...).
 */

window.EcoUtils = (() => {
  const trIntFmt = new Intl.NumberFormat("tr-TR", { maximumFractionDigits: 0 });
  const trDec1Fmt = new Intl.NumberFormat("tr-TR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
  const trDec2Fmt = new Intl.NumberFormat("tr-TR", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

  function fmtInt(n) {
    const val = Number(n);
    return Number.isFinite(val) ? trIntFmt.format(Math.round(val)) : "0";
  }

  function fmtDec(n, digits = 2) {
    const val = Number(n);
    if (!Number.isFinite(val)) return "—";
    if (digits === 1) return trDec1Fmt.format(val);
    return trDec2Fmt.format(val);
  }

  /**
   * Normalizes a GeoJSON cell properties object so every downstream
   * module can rely on stable canonical keys.
   */
  function normalizeCellProps(raw) {
    if (!raw) return {};
    const mIdNum = Number(raw.mahalle_id);
    const mahalleCode = typeof raw.mahalle_id === "string" && raw.mahalle_id.startsWith("M")
      ? raw.mahalle_id
      : (Number.isFinite(mIdNum) ? `M0${mIdNum}` : "M01");

    const nearCrit = raw.near_critical_300m !== undefined
      ? Boolean(raw.near_critical_300m)
      : Boolean(raw.within_300m_critical_facility);

    return {
      raw,
      cell_id: raw.cell_id || "—",
      mahalle_id: mahalleCode,
      mahalle_num: Number.isFinite(mIdNum) ? mIdNum : 1,
      mahalle_adi: raw.mahalle_adi || raw.mahalle_name || "Bilinmiyor",
      ilce: raw.ilce || "",
      is_buffer: Number(raw.is_buffer) === 1,
      lst_obs_c: Number(raw.lst_obs_c ?? raw.lst_celsius ?? 0),
      lst_pred_100m_c: Number(raw.lst_pred_100m_c ?? raw.lst_pred_100m ?? 0),
      sim_base_c: Number(raw.lst_obs_c ?? raw.lst_celsius ?? 0),
      sim_lst_c: Number(raw.lst_obs_c ?? raw.lst_celsius ?? 0),
      sim_delta_lst_c: 0,
      ndvi: Number(raw.ndvi ?? raw.ndvi_100m ?? 0),
      ndbi: Number(raw.ndbi ?? raw.ndbi_100m ?? 0),
      r_ndvi: Number(raw.r_ndvi ?? 0),
      r_ndbi: Number(raw.r_ndbi ?? 0),
      s_total_surface: Number(raw.s_total_surface ?? (Number(raw.r_ndvi ?? 0) + Number(raw.r_ndbi ?? 0))),
      pop_cal: Number(raw.pop_cal ?? raw.pop_total ?? 0),
      vuln_0_14_65plus_ratio: Number(raw.vuln_0_14_65plus_ratio ?? raw.vulnerable_share ?? 0),
      pop_vulnerable: Number(raw.pop_vulnerable ?? 0),
      h_score: Number(raw.h_score ?? raw.H_heat ?? 0),
      e_score: Number(raw.e_score ?? raw.E_exposure ?? 0),
      v_score: Number(raw.v_score ?? raw.V_vulnerability ?? 0),
      priority_score: Number(raw.priority_score ?? 0),
      near_critical_300m: nearCrit,
      nearest_critical_facility_m: raw.nearest_critical_facility_m !== undefined ? Number(raw.nearest_critical_facility_m) : null,
      nearest_facility_name: raw.nearest_facility_name || "",
      nearest_facility_category: raw.nearest_facility_category || "",
      suggested_action: raw.suggested_action || raw.intervention_type || "Karma Paket",
      building_area_m2: Number(raw.building_area_m2 ?? 0),
      road_parking_area_m2: Number(raw.road_parking_area_m2 ?? 0),
      public_open_area_m2: Number(raw.public_open_area_m2 ?? 0)
    };
  }

  /**
   * Piecewise linear RGB interpolation across color stops.
   * stops: Array<[value, [r, g, b]]>
   */
  function interpolateColor(val, stops) {
    if (!Number.isFinite(val)) return "#cbd5e1";
    if (val <= stops[0][0]) {
      const [r, g, b] = stops[0][1];
      return `rgb(${r},${g},${b})`;
    }
    const last = stops[stops.length - 1];
    if (val >= last[0]) {
      const [r, g, b] = last[1];
      return `rgb(${r},${g},${b})`;
    }
    for (let i = 0; i < stops.length - 1; i++) {
      const [v0, c0] = stops[i];
      const [v1, c1] = stops[i + 1];
      if (val >= v0 && val <= v1) {
        const t = (val - v0) / (v1 - v0 || 1);
        const r = Math.round(c0[0] + t * (c1[0] - c0[0]));
        const g = Math.round(c0[1] + t * (c1[1] - c0[1]));
        const b = Math.round(c0[2] + t * (c1[2] - c0[2]));
        return `rgb(${r},${g},${b})`;
      }
    }
    return "#cbd5e1";
  }

  function stopsToCssGradient(stops) {
    const minV = stops[0][0];
    const maxV = stops[stops.length - 1][0];
    const span = maxV - minV || 1;
    const parts = stops.map(([v, [r, g, b]]) => {
      const pct = Math.round(((v - minV) / span) * 100);
      return `rgb(${r},${g},${b}) ${pct}%`;
    });
    return `linear-gradient(to right, ${parts.join(", ")})`;
  }

  // Exact matching thermal scale for both Gözlenen LST and ML Eksik Gün Tahmini
  const LST_STOPS = [
    [22, [254, 240, 217]],
    [28, [253, 212, 158]],
    [34, [253, 187, 132]],
    [40, [252, 141, 89]],
    [46, [227, 74, 51]],
    [54, [179, 0, 0]]
  ];

  // Diverging ΔLST scale: Cooling (-4°C deep blue) -> Neutral (0°C light slate) -> Warming (+2°C red)
  const DELTA_LST_STOPS = [
    [-4.0, [12, 74, 110]],
    [-2.5, [2, 132, 199]],
    [-1.2, [56, 189, 248]],
    [-0.3, [186, 230, 253]],
    [0.0, [241, 245, 249]],
    [0.5, [253, 186, 116]],
    [2.0, [220, 38, 38]]
  ];

  // Priority score: Light cream -> Orange -> Dark Maroon (0.00 - 1.00)
  const PRIORITY_STOPS = [
    [0.0, [255, 247, 236]],
    [0.3, [253, 212, 158]],
    [0.55, [252, 141, 89]],
    [0.75, [215, 48, 31]],
    [1.0, [103, 0, 13]]
  ];

  // NDVI: Light brown -> Yellow -> Dark green (-0.2 to +0.7)
  const NDVI_STOPS = [
    [-0.2, [166, 97, 26]],
    [0.1, [223, 194, 125]],
    [0.3, [246, 232, 195]],
    [0.45, [128, 205, 193]],
    [0.55, [53, 151, 143]],
    [0.7, [0, 104, 55]]
  ];

  // NDBI: Light gray -> Lilac -> Dark purple (-0.3 to +0.4)
  const NDBI_STOPS = [
    [-0.3, [241, 245, 249]],
    [-0.1, [226, 218, 240]],
    [0.05, [190, 169, 222]],
    [0.2, [136, 86, 167]],
    [0.4, [74, 20, 134]]
  ];

  // Population: Ice blue -> Dark navy (0 to 320)
  const POP_STOPS = [
    [0, [240, 249, 255]],
    [60, [186, 230, 253]],
    [130, [96, 165, 250]],
    [220, [37, 99, 235]],
    [320, [15, 23, 94]]
  ];

  const LAYER_CONFIG = {
    lst_obs_c: {
      key: "lst_obs_c",
      title: "Gözlenen Yüzey Sıcaklığı (LST)",
      shortLabel: "Gözlenen LST",
      unit: "°C",
      stops: LST_STOPS,
      minLabel: "22 °C",
      midLabel: "38 °C",
      maxLabel: "54+ °C",
      formatTooltip: (p) => `${p.mahalle_adi} | Gözlenen LST: ${fmtDec(p.lst_obs_c, 1)} °C`
    },
    lst_pred_100m_c: {
      key: "lst_pred_100m_c",
      title: "ML Eksik Gün Tahmini (100 m LST)",
      shortLabel: "ML Tahmini LST",
      unit: "°C",
      stops: LST_STOPS,
      minLabel: "22 °C",
      midLabel: "38 °C",
      maxLabel: "54+ °C",
      formatTooltip: (p) => `${p.mahalle_adi} | ML Tahmin LST: ${fmtDec(p.lst_pred_100m_c, 1)} °C`
    },
    sim_lst_c: {
      key: "sim_lst_c",
      title: "Simüle Edilmiş Yüzey Sıcaklığı (LST)",
      shortLabel: "Simüle LST",
      unit: "°C",
      stops: LST_STOPS,
      minLabel: "22 °C",
      midLabel: "38 °C",
      maxLabel: "54+ °C",
      formatTooltip: (p) => {
        const base = Number.isFinite(p.sim_base_c) ? p.sim_base_c : p.lst_obs_c;
        const sim = Number.isFinite(p.sim_lst_c) ? p.sim_lst_c : base;
        const diff = sim - base;
        const sign = diff > 0.005 ? "+" : "";
        const scopeTag = p.is_buffer ? "Tampon (0,00 °C)" : "Mahalle ölçeği ΔLST";
        return `${p.mahalle_adi} | Baz: ${fmtDec(base, 1)} °C → Simüle: ${fmtDec(sim, 1)} °C (${sign}${fmtDec(diff, 2)} °C • ${scopeTag})`;
      }
    },
    sim_delta_lst_c: {
      key: "sim_delta_lst_c",
      title: "Müdahale Kaynaklı Yüzey Sıcaklığı Farkı (ΔLST)",
      shortLabel: "ΔLST Farkı",
      unit: "°C",
      stops: DELTA_LST_STOPS,
      minLabel: "-4,0 °C (Soğuma)",
      midLabel: "0,0 °C",
      maxLabel: "+2,0 °C (Isınma)",
      formatTooltip: (p) => {
        const diff = Number.isFinite(p.sim_delta_lst_c) ? p.sim_delta_lst_c : 0;
        const sign = diff > 0.005 ? "+" : "";
        const scopeTag = p.is_buffer
          ? "Tampon kuşağı (müdahale dışı)"
          : "Mahalle çekirdek ölçeği (homojen ΔLST)";
        return `${p.mahalle_adi} | ΔLST: ${sign}${fmtDec(diff, 2)} °C | ${scopeTag}`;
      }
    },
    priority_score: {
      key: "priority_score",
      title: "İnsan Odaklı Öncelik Puanı (H/E/V)",
      shortLabel: "Öncelik Puanı",
      unit: "",
      stops: PRIORITY_STOPS,
      minLabel: "0,00 (Düşük)",
      midLabel: "0,50",
      maxLabel: "1,00 (Kritik)",
      formatTooltip: (p) => `${p.mahalle_adi} | Öncelik: ${fmtDec(p.priority_score, 2)} / 1,00`
    },
    ndvi: {
      key: "ndvi",
      title: "Bitki Örtüsü İndeksi (NDVI)",
      shortLabel: "NDVI",
      unit: "",
      stops: NDVI_STOPS,
      minLabel: "-0,20",
      midLabel: "+0,25",
      maxLabel: "+0,70",
      formatTooltip: (p) => `${p.mahalle_adi} | NDVI: ${fmtDec(p.ndvi, 2)}`
    },
    ndbi: {
      key: "ndbi",
      title: "Yapılaşma Yoğunluğu (NDBI)",
      shortLabel: "NDBI",
      unit: "",
      stops: NDBI_STOPS,
      minLabel: "-0,30",
      midLabel: "+0,05",
      maxLabel: "+0,40",
      formatTooltip: (p) => `${p.mahalle_adi} | NDBI: ${fmtDec(p.ndbi, 2)}`
    },
    pop_cal: {
      key: "pop_cal",
      title: "Kalibre Nüfus & Hassas Yaş Grubu",
      shortLabel: "Nüfus",
      unit: "kişi/ha",
      stops: POP_STOPS,
      minLabel: "0 kişi",
      midLabel: "160 kişi",
      maxLabel: "320+ kişi",
      formatTooltip: (p) =>
        `${p.mahalle_adi} | Nüfus: ${fmtInt(p.pop_cal)} kişi (0–14/65+: %${fmtDec(p.vuln_0_14_65plus_ratio * 100, 1)})`
    }
  };

  function getColorForLayer(layerKey, normProps) {
    const cfg = LAYER_CONFIG[layerKey] || LAYER_CONFIG.lst_obs_c;
    const val = normProps[cfg.key];
    return interpolateColor(val, cfg.stops);
  }

  return {
    fmtInt,
    fmtDec,
    normalizeCellProps,
    LAYER_CONFIG,
    getColorForLayer,
    stopsToCssGradient
  };
})();
