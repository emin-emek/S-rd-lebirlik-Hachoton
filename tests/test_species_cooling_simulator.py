"""
EcoPulse — Dinamik Kentsel Müdahale Simülatörü Bilimsel Doğrulama Testleri
"""

import json
import os
import subprocess
import unittest

from species_cooling_simulator import (
    load_repo_datasets,
    simulate_neighborhood_scenario,
    enrich_species_biophysics,
)


class TestEcoPulseInterventionSimulator(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ds = load_repo_datasets()

    def test_zero_intervention_produces_exact_zero(self):
        """Kural 14: Müdahale miktarı 0 iken ΔLST, maliyet, su, erişilen nüfus ve MWh kesin 0 olmalı."""
        for code in ("M01", "M02", "M03", "M04"):
            res = simulate_neighborhood_scenario(
                self.ds,
                mahalle_code=code,
                tree_count=0,
                cool_asphalt_m2=0.0,
                cool_roof_m2=0.0,
            )
            self.assertTrue(res["is_zero_intervention"])
            self.assertEqual(res["simulated_lst_c"], res["baseline_lst_c"])
            self.assertEqual(res["tree"]["delta_lst_mid_c"], 0.0)
            self.assertEqual(res["cool_asphalt"]["delta_lst_mid_c"], 0.0)
            self.assertEqual(res["cool_roof"]["delta_lst_mid_c"], 0.0)
            self.assertEqual(res["combined"]["delta_lst_mid_c"], 0.0)
            self.assertEqual(res["combined"]["delta_lst_min_c"], 0.0)
            self.assertEqual(res["combined"]["delta_lst_max_c"], 0.0)
            self.assertEqual(res["combined"]["overlap_adjustment_mid_c"], 0.0)
            self.assertEqual(res["combined"]["total_cost_tl"], 0.0)
            self.assertEqual(res["combined"]["total_water_l_yr"], 0.0)
            self.assertEqual(res["combined"]["reached_pop"], 0)
            self.assertEqual(res["cool_roof"]["reflected_energy_mwh"], 0.0)

    def test_capacity_clamping_never_exceeds_real_osm_s2_limits(self):
        """Kural 5: Girilen ağaç adedi, serin asfalt m² ve serin çatı m² gerçek kapasiteyi aşamaz."""
        res = simulate_neighborhood_scenario(
            self.ds,
            mahalle_code="M01",
            tree_count=999999,
            species_id="celtis_australis",
            cool_asphalt_m2=9999999.0,
            cool_roof_m2=9999999.0,
            roof_filter_mode="shap_dark_025",
        )
        self.assertTrue(res["clamping"]["tree_clamped"])
        self.assertTrue(res["clamping"]["asphalt_clamped"])
        self.assertTrue(res["clamping"]["roof_clamped"])

        cap = res["capacities"]
        self.assertEqual(res["tree"]["count"], cap["max_trees"])
        self.assertLessEqual(res["tree"]["area_m2"], cap["max_open_area_m2"])
        self.assertAlmostEqual(res["cool_asphalt"]["area_m2"], cap["max_asphalt_area_m2"], places=4)
        self.assertAlmostEqual(res["cool_roof"]["area_m2"], cap["max_roof_area_m2"], places=4)
        self.assertLessEqual(res["combined"]["total_area_m2"], res["core_area_m2"])
        self.assertLessEqual(res["combined"]["reached_pop"], res["calibrated_pop_total"])

    def test_species_differences_affect_canopy_cooling_and_water(self):
        """Kural 2: Ağaç türü seçimi taç alanı, gölgeleme, su ihtiyacı ve LST soğutmasını etkiler."""
        # Aynı 100 ağaç: Doğu Çınarı (geniş taçlı yapraklı) vs Mavi Arizona Servisi (dar ibreli)
        platanus = simulate_neighborhood_scenario(
            self.ds, mahalle_code="M03", tree_count=100, species_id="platanus_orientalis"
        )
        cypress = simulate_neighborhood_scenario(
            self.ds, mahalle_code="M03", tree_count=100, species_id="cupressus_arizonica"
        )
        self.assertGreater(platanus["tree"]["area_m2"], cypress["tree"]["area_m2"])
        self.assertGreater(platanus["tree"]["shaded_area_m2"], cypress["tree"]["shaded_area_m2"])
        self.assertLess(platanus["tree"]["delta_lst_mid_c"], cypress["tree"]["delta_lst_mid_c"])  # daha fazla soğuma
        self.assertEqual(platanus["tree"]["cooling_efficiency_factor"], 1.0)
        self.assertEqual(cypress["tree"]["cooling_efficiency_factor"], 0.75)
        self.assertEqual(cypress["tree"]["shade_factor"], 0.75)
        self.assertGreater(platanus["tree"]["water_l_yr"], cypress["tree"]["water_l_yr"])

    def test_single_intervention_has_no_overlap_distortion(self):
        """Tekil müdahalede örtüşme katsayısı kappa = 1,0 olmalı ve birleşik = tekil olmalı."""
        tree_only = simulate_neighborhood_scenario(
            self.ds, mahalle_code="M01", tree_count=300, cool_asphalt_m2=0, cool_roof_m2=0
        )
        self.assertAlmostEqual(tree_only["combined"]["delta_lst_mid_c"], tree_only["tree"]["delta_lst_mid_c"], places=8)
        self.assertAlmostEqual(tree_only["combined"]["overlap_adjustment_mid_c"], 0.0, places=8)
        self.assertEqual(tree_only["combined"]["reached_pop"], tree_only["tree"]["reached_pop"])

        asphalt_only = simulate_neighborhood_scenario(
            self.ds, mahalle_code="M01", tree_count=0, cool_asphalt_m2=100000, cool_roof_m2=0
        )
        self.assertAlmostEqual(asphalt_only["combined"]["delta_lst_mid_c"], asphalt_only["cool_asphalt"]["delta_lst_mid_c"], places=8)
        self.assertEqual(asphalt_only["combined"]["total_water_l_yr"], 0.0)

        roof_only = simulate_neighborhood_scenario(
            self.ds, mahalle_code="M01", tree_count=0, cool_asphalt_m2=0, cool_roof_m2=80000
        )
        self.assertAlmostEqual(roof_only["combined"]["delta_lst_mid_c"], roof_only["cool_roof"]["delta_lst_mid_c"], places=8)
        self.assertEqual(roof_only["combined"]["total_water_l_yr"], 0.0)
        self.assertGreater(roof_only["cool_roof"]["reflected_energy_mwh"], 0.0)

    def test_double_counting_prevention_in_combined_scenario(self):
        """Kural 15: Birleşik senaryoda çift sayım önlenmeli; |birleşik ΔLST| < |naif toplam| olmalı."""
        comb = simulate_neighborhood_scenario(
            self.ds,
            mahalle_code="M01",
            tree_count=600,
            species_id="celtis_australis",
            cool_asphalt_m2=250000,
            pavement_id="coolseal",
            cool_roof_m2=150000,
            roof_material_id="elastomeric_white",
        )
        naive = comb["combined"]["naive_sum_delta_mid_c"]
        net = comb["combined"]["delta_lst_mid_c"]
        self.assertLess(naive, 0.0)
        self.assertLess(net, 0.0)
        self.assertLess(abs(net), abs(naive))
        self.assertGreater(comb["combined"]["overlap_adjustment_mid_c"], 0.0)
        self.assertGreater(comb["combined"]["asphalt_shade_overlap_pct"], 0.0)
        self.assertLess(comb["combined"]["subadditivity_kappa"], 1.0)
        # Nüfus da mahalle toplamını aşmamalı ve naif toplamdan büyük olmamalı
        naive_pop = comb["tree"]["reached_pop"] + comb["cool_asphalt"]["reached_pop"] + comb["cool_roof"]["reached_pop"]
        self.assertLessEqual(comb["combined"]["reached_pop"], comb["calibrated_pop_total"])
        self.assertLessEqual(comb["combined"]["reached_pop"], naive_pop)

    def test_porous_asphalt_preserves_daytime_warming_warning(self):
        """Gözenekli kuru asfalt gündüz ısınma (+ΔLST) davranışı korunmalı."""
        res = simulate_neighborhood_scenario(
            self.ds,
            mahalle_code="M01",
            tree_count=0,
            cool_asphalt_m2=150000,
            pavement_id="porous_dry",
            cool_roof_m2=0,
        )
        self.assertTrue(res["cool_asphalt"]["is_warming_risk"])
        self.assertGreater(res["cool_asphalt"]["delta_lst_mid_c"], 0.0)
        self.assertGreater(res["simulated_lst_c"], res["baseline_lst_c"])

    def test_lst_vs_air_temp_separation(self):
        """Kural 12: Hava sıcaklığı duyarlılığı LST'nin %15-%30 bandında ayrı tutulmalı."""
        res = simulate_neighborhood_scenario(
            self.ds,
            mahalle_code="M02",
            tree_count=400,
            cool_asphalt_m2=150000,
            cool_roof_m2=100000,
        )
        d_min = res["combined"]["delta_lst_min_c"]
        d_max = res["combined"]["delta_lst_max_c"]
        air = res["combined"]["air_temp_sensitivity_c"]
        self.assertAlmostEqual(air["min_c"], d_min * 0.15, places=6)
        self.assertAlmostEqual(air["max_c"], d_max * 0.30, places=6)
        self.assertLess(abs(air["max_c"]), abs(d_max))

    def test_realistic_per_tree_cost_and_root_pit_water(self):
        """Ağaç başı maliyet (OGM fidan + TS 8146 kök çukuru) ve kök bölgesi sulaması gerçekçi olmalı."""
        platanus1 = simulate_neighborhood_scenario(
            self.ds, mahalle_code="M01", tree_count=1, species_id="platanus_orientalis"
        )
        # OGM 2026 Saksılı (599 TL) + TS 8146 3 m² * 850 TL/m² (2.550 TL) = 3.149 TL/ağaç
        self.assertEqual(platanus1["tree"]["cost_tl"], 3149.0)
        # TS 8146 3 m² * 525 L/m²/yıl = 1.575 L/ağaç/yıl
        self.assertEqual(platanus1["tree"]["water_l_yr"], 1575.0)

        cercis1 = simulate_neighborhood_scenario(
            self.ds, mahalle_code="M01", tree_count=1, species_id="cercis_siliquastrum"
        )
        # OGM 2026 Kaplı (91 TL) + TS 8146 2 m² * 850 TL/m² (1.700 TL) = 1.791 TL/ağaç
        self.assertEqual(cercis1["tree"]["cost_tl"], 1791.0)
        self.assertEqual(cercis1["tree"]["water_l_yr"], 1050.0)

    def test_js_syntax_and_python_js_numerical_parity(self):
        """JS dosyalarının sözdizimi hatasız olmalı ve JS computeScenario Python ile birebir eşleşmeli."""
        js_files = [
            "04_web_panel/js/utils.js",
            "04_web_panel/js/warnings.js",
            "04_web_panel/js/scenario.js",
            "04_web_panel/js/cool_roof.js",
            "04_web_panel/js/panel.js",
            "04_web_panel/js/map.js",
            "04_web_panel/js/app.js",
        ]
        for jf in js_files:
            proc = subprocess.run(["node", "--check", jf], capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, f"Syntax error in {jf}: {proc.stderr}")

        # Node üzerinden scenario.js computeScenario() ile Python çıktısını karşılaştır
        py_res = simulate_neighborhood_scenario(
            self.ds,
            mahalle_code="M01",
            regime_id="heatwave_2025_07_10",
            tree_count=450,
            species_id="celtis_australis",
            cool_asphalt_m2=180000,
            pavement_id="coolseal",
            cool_roof_m2=120000,
            roof_material_id="elastomeric_white",
            roof_filter_mode="shap_dark_025",
            cost_tree_tl_per_tree=3275,
            water_tree_l_m2_yr=525,
            cost_asphalt_tl_m2=650,
            cost_roof_tl_m2=450,
        )

        node_script = r"""
const fs = require('fs');
global.window = global;
global.document = {
  getElementById: () => null,
  querySelector: () => null,
  querySelectorAll: () => []
};
eval(fs.readFileSync('04_web_panel/js/utils.js', 'utf8'));
eval(fs.readFileSync('04_web_panel/js/scenario.js', 'utf8'));
const mData = JSON.parse(fs.readFileSync('04_web_panel/data/mahalle_senaryo_ozet.json', 'utf8'));
const presets = JSON.parse(fs.readFileSync('04_web_panel/data/simulation_presets.json', 'utf8'));
const cr = JSON.parse(fs.readFileSync('04_web_panel/data/cool_roof_analysis.json', 'utf8'));
EcoScenario.init({ simulationPresets: presets, coolRoofData: cr, allMahalles: mData.mahalle_summaries });
const m = mData.by_code['M01'];
const reg = presets.climate_regimes.find(r => r.id === 'heatwave_2025_07_10');
const res = EcoScenario.computeScenario(m, {
  speciesId: 'celtis_australis',
  treeCount: 450,
  pavementId: 'coolseal',
  asphaltM2: 180000,
  roofMaterialId: 'elastomeric_white',
  roofScope: 'shap_dark_025',
  roofM2: 120000,
  costAgac: 3275,
  waterAgac: 525,
  costAsphalt: 650,
  costRoof: 450
}, reg);
console.log(JSON.stringify({
  baselineLst: res.baselineLst,
  simulatedLst: res.simulatedLst,
  treeDelta: res.tree.deltaMid,
  asphaltDelta: res.asphalt.deltaMid,
  roofDelta: res.roof.deltaMid,
  combinedDelta: res.combined.deltaMid,
  overlapAdj: res.combined.overlapAdjMid,
  totalCost: res.combined.totalCostTl,
  totalWater: res.combined.totalWaterLYr,
  pop: res.combined.pop,
  mwh: res.roof.reflectedEnergyMwh
}));
"""
        proc = subprocess.run(["node", "-e", node_script], capture_output=True, text=True)
        self.assertEqual(proc.returncode, 0, f"Node parity test failed: {proc.stderr}")
        js_res = json.loads(proc.stdout.strip())

        self.assertAlmostEqual(js_res["baselineLst"], py_res["baseline_lst_c"], places=5)
        self.assertAlmostEqual(js_res["simulatedLst"], py_res["simulated_lst_c"], places=5)
        self.assertAlmostEqual(js_res["treeDelta"], py_res["tree"]["delta_lst_mid_c"], places=6)
        self.assertAlmostEqual(js_res["asphaltDelta"], py_res["cool_asphalt"]["delta_lst_mid_c"], places=6)
        self.assertAlmostEqual(js_res["roofDelta"], py_res["cool_roof"]["delta_lst_mid_c"], places=6)
        self.assertAlmostEqual(js_res["combinedDelta"], py_res["combined"]["delta_lst_mid_c"], places=6)
        self.assertAlmostEqual(js_res["overlapAdj"], py_res["combined"]["overlap_adjustment_mid_c"], places=6)
        self.assertAlmostEqual(js_res["totalCost"], py_res["combined"]["total_cost_tl"], places=2)
        self.assertAlmostEqual(js_res["totalWater"], py_res["combined"]["total_water_l_yr"], places=2)
        self.assertEqual(js_res["pop"], py_res["combined"]["reached_pop"])
        self.assertAlmostEqual(js_res["mwh"], py_res["cool_roof"]["reflected_energy_mwh"], places=4)


if __name__ == "__main__":
    unittest.main(verbosity=2)
