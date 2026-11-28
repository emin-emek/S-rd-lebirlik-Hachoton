"""
ECOPULSE - ANKARA KENTSEL ISI ADASI (UHI) PİLOT PROJESİ
MODÜL 1: Python Earth Engine (ee) Pipeline

Kullanım:
    python gee_pipeline.py --project <GEE_PROJECT_ID>

Gereksinimler:
    pip install earthengine-api geopandas rasterio
"""

import argparse
import sys

def run_gee_pipeline(project_id=None):
    try:
        import ee
    except ImportError:
        print("HATA: 'earthengine-api' kütüphanesi yüklü değil. 'pip install earthengine-api' çalıştırınız.")
        return

    try:
        if project_id:
            ee.Initialize(project=project_id)
        else:
            ee.Initialize()
        print("=> Google Earth Engine başarıyla başlatıldı.")
    except Exception as e:
        print(f"HATA: Earth Engine kimlik doğrulaması gerekiyor. 'earthengine authenticate' çalıştırınız. ({e})")
        return

    # 1. Pilot Mahalle Geometrileri
    demetevler = ee.Geometry.Polygon([[[32.7915, 39.9620], [32.8055, 39.9635], [32.8060, 39.9740], [32.7930, 39.9725], [32.7915, 39.9620]]])
    cebeci     = ee.Geometry.Polygon([[[32.8685, 39.9260], [32.8830, 39.9280], [32.8850, 39.9385], [32.8710, 39.9365], [32.8685, 39.9260]]])
    yenibati   = ee.Geometry.Polygon([[[32.7060, 39.9580], [32.7240, 39.9600], [32.7265, 39.9720], [32.7080, 39.9700], [32.7060, 39.9580]]])
    koru       = ee.Geometry.Polygon([[[32.6860, 39.8730], [32.7080, 39.8750], [32.7100, 39.8890], [32.6880, 39.8870], [32.6860, 39.8730]]])

    pilot_fc = ee.FeatureCollection([
        ee.Feature(demetevler, {'mahalle_id': 1, 'mahalle_name': 'Demetevler'}),
        ee.Feature(cebeci,     {'mahalle_id': 2, 'mahalle_name': 'Cebeci'}),
        ee.Feature(yenibati,   {'mahalle_id': 3, 'mahalle_name': 'Yenibatı'}),
        ee.Feature(koru,       {'mahalle_id': 4, 'mahalle_name': 'Koru'})
    ])
    buffered_fc = pilot_fc.map(lambda f: f.buffer(500))
    study_bounds = buffered_fc.geometry().bounds()

    # 2. Landsat 8/9 ST_B10 & QA Maskesi
    def mask_landsat(img):
        qa = img.select('QA_PIXEL')
        dilatedCloud = qa.bitwiseAnd(1 << 1)
        cirrus       = qa.bitwiseAnd(1 << 2)
        cloud        = qa.bitwiseAnd(1 << 3)
        shadow       = qa.bitwiseAnd(1 << 4)
        water        = qa.bitwiseAnd(1 << 7)
        mask = dilatedCloud.eq(0).And(cirrus.eq(0)).And(cloud.eq(0)).And(shadow.eq(0)).And(water.eq(0))

        st_qa = img.select('ST_QA').multiply(0.01)
        uncertainty_mask = st_qa.lte(2.5)

        # USGS Formülü: T(°C) = (DN * 0.00341802 + 149.0) - 273.15
        lst_c = img.select('ST_B10').multiply(0.00341802).add(149.0).subtract(273.15).rename('LST_Celsius')
        return img.addBands(lst_c).addBands(st_qa.rename('ST_QA_Kelvin')).updateMask(mask).updateMask(uncertainty_mask)

    l8 = ee.ImageCollection('LANDSAT/LC08/C02/T1_L2').filterBounds(study_bounds).filter(ee.Filter.calendarRange(6, 8, 'month')).filter(ee.Filter.calendarRange(2023, 2026, 'year')).filter(ee.Filter.lt('CLOUD_COVER', 10))
    l9 = ee.ImageCollection('LANDSAT/LC09/C02/T1_L2').filterBounds(study_bounds).filter(ee.Filter.calendarRange(6, 8, 'month')).filter(ee.Filter.calendarRange(2023, 2026, 'year')).filter(ee.Filter.lt('CLOUD_COVER', 10))
    landsat = l8.merge(l9).map(mask_landsat)
    print(f"=> Landsat Sahne Sayısı: {landsat.size().getInfo()}")

    # 3. Sentinel-2 Medyan & NDVI/NDBI
    def mask_s2(img):
        scl = img.select('SCL')
        mask = scl.eq(4).Or(scl.eq(5)).Or(scl.eq(7))
        return img.updateMask(mask).divide(10000.0)

    s2 = ee.ImageCollection('COPERNICUS/S2_SR_HARMONIZED').filterBounds(study_bounds).filter(ee.Filter.calendarRange(6, 8, 'month')).filter(ee.Filter.calendarRange(2023, 2026, 'year')).map(mask_s2)
    s2_med = s2.median()
    ndvi = s2_med.normalizedDifference(['B8', 'B4']).rename('NDVI')
    ndbi = s2_med.normalizedDifference(['B11', 'B8']).rename('NDBI')
    s2_feats = ndvi.addBands(ndbi).clip(study_bounds)

    print("=> Pipeline başarıyla kuruldu. Export görevlerini başlatabilirsiniz.")

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description="Modül 1 GEE Pipeline")
    parser.add_argument('--project', type=str, default=None, help="Google Cloud / GEE Proje ID")
    args = parser.parse_args()
    run_gee_pipeline(args.project)
