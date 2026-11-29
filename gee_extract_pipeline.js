/**
 * ==============================================================================
 * ECOPULSE - ANKARA KENTSEL ISI ADASI (UHI) PİLOT PROJESİ
 * MODÜL 1: Google Earth Engine (GEE) Veri Çıkarma Boru Hattı (Optimize)
 * 
 * - Koleksiyon: Landsat 8 & 9 Collection 2 Level-2 ST_B10 (100m termal)
 * - Dönüşüm: T(K) = DN * 0.00341802 + 149.0; T(°C) = T(K) - 273.15
 * - QA Filtresi: Dilated cloud, cirrus, cloud, cloud shadow, water elendi
 * - Sentinel-2: 15-30 gün medyan SCL maskeli optik kompozit (NDVI, NDBI)
 * - ERA5-Land Hourly: Ön filtreli ve doğrudan eşleştirmeli (Bellek taşması önlendi)
 * - Çıktı: EPSG:32636 / WGS84 100m CSV tablosu (Export.table.toDrive)
 * ==============================================================================
 */

// 1. PİLOT MAHALLELER & 500M TAMPON
var demetevler_poly = ee.Geometry.Polygon([
  [[32.7915, 39.9620], [32.8055, 39.9635], [32.8060, 39.9740], [32.7930, 39.9725], [32.7915, 39.9620]]
]);

var cebeci_poly = ee.Geometry.Polygon([
  [[32.8685, 39.9260], [32.8830, 39.9280], [32.8850, 39.9385], [32.8710, 39.9365], [32.8685, 39.9260]]
]);

var yenibati_poly = ee.Geometry.Polygon([
  [[32.7060, 39.9580], [32.7240, 39.9600], [32.7265, 39.9720], [32.7080, 39.9700], [32.7060, 39.9580]]
]);

var koru_poly = ee.Geometry.Polygon([
  [[32.6860, 39.8730], [32.7080, 39.8750], [32.7100, 39.8890], [32.6880, 39.8870], [32.6860, 39.8730]]
]);

var pilot_features = ee.FeatureCollection([
  ee.Feature(demetevler_poly, {mahalle_id: 1, mahalle_name: 'Demetevler'}),
  ee.Feature(cebeci_poly,     {mahalle_id: 2, mahalle_name: 'Cebeci'}),
  ee.Feature(yenibati_poly,   {mahalle_id: 3, mahalle_name: 'Yenibatı'}),
  ee.Feature(koru_poly,       {mahalle_id: 4, mahalle_name: 'Koru'})
]);

var pilot_buffers = pilot_features.map(function(feat) {
  return feat.buffer(500).set('is_buffer', 1);
});
var all_study_areas = pilot_features.map(function(f){ return f.set('is_buffer', 0); }).merge(pilot_buffers);
var study_region = all_study_areas.geometry().dissolve();
var study_bounds = study_region.bounds();

// 2. LANDSAT 8/9 TERMAL & QA İŞLEME (ST_B10)
function maskLandsatL2(image) {
  var qaPixel = image.select('QA_PIXEL');
  var dilatedCloud = qaPixel.bitwiseAnd(1 << 1);
  var cirrus       = qaPixel.bitwiseAnd(1 << 2);
  var cloud        = qaPixel.bitwiseAnd(1 << 3);
  var shadow       = qaPixel.bitwiseAnd(1 << 4);
  var water        = qaPixel.bitwiseAnd(1 << 7);
  var qaMask = dilatedCloud.eq(0).and(cirrus.eq(0)).and(cloud.eq(0)).and(shadow.eq(0)).and(water.eq(0));

  var stQa = image.select('ST_QA').multiply(0.01);
  var rawDN = image.select('ST_B10');
  var lst_celsius = rawDN.multiply(0.00341802).add(149.0).subtract(273.15).rename('lst_celsius');

  return image.addBands(lst_celsius)
              .addBands({srcImg: stQa.rename('ST_QA'), overwrite: true})
              .updateMask(qaMask);
}

// 2023-2024 Yaz Dönemi, Bulut < %15
var l8 = ee.ImageCollection('LANDSAT/LC08/C02/T1_L2')
  .filterBounds(study_bounds)
  .filter(ee.Filter.calendarRange(6, 8, 'month'))
  .filter(ee.Filter.calendarRange(2023, 2024, 'year'))
  .filter(ee.Filter.lt('CLOUD_COVER', 15));

var l9 = ee.ImageCollection('LANDSAT/LC09/C02/T1_L2')
  .filterBounds(study_bounds)
  .filter(ee.Filter.calendarRange(6, 8, 'month'))
  .filter(ee.Filter.calendarRange(2023, 2024, 'year'))
  .filter(ee.Filter.lt('CLOUD_COVER', 15));

var landsat_col = l8.merge(l9).map(maskLandsatL2).sort('system:time_start');

// 3. SENTINEL-2 MEDYAN & İNDEKSLER (NDVI, NDBI)
function maskS2(image) {
  var scl = image.select('SCL');
  var mask = scl.eq(4).or(scl.eq(5)).or(scl.eq(7));
  return image.updateMask(mask).divide(10000.0);
}

var s2 = ee.ImageCollection('COPERNICUS/S2_SR_HARMONIZED')
  .filterBounds(study_bounds)
  .filter(ee.Filter.calendarRange(6, 8, 'month'))
  .filter(ee.Filter.calendarRange(2023, 2024, 'year'))
  .filter(ee.Filter.lt('CLOUDY_PIXEL_PERCENTAGE', 15))
  .map(maskS2);

var s2_median = s2.median();
var ndvi = s2_median.normalizedDifference(['B8', 'B4']).rename('ndvi_100m');
var ndbi = s2_median.normalizedDifference(['B11', 'B8']).rename('ndbi_100m');
var s2_features = ndvi.addBands(ndbi);

// 4. ERA5-LAND SAATLİK (TARİH VE BÖLGE FİLTRELİ)
var era5_hourly = ee.ImageCollection('ECMWF/ERA5_LAND/HOURLY')
  .filterBounds(study_bounds)
  .filter(ee.Filter.calendarRange(6, 8, 'month'))
  .filter(ee.Filter.calendarRange(2023, 2024, 'year'))
  .select([
    'temperature_2m',
    'dewpoint_temperature_2m',
    'u_component_of_wind_10m',
    'v_component_of_wind_10m',
    'surface_solar_radiation_downwards_hourly'
  ]);

// 5. 100M IZGARA TABLOSU (SAHNE BAZLI DOĞRUDAN EŞLEŞTİRME)
var lonLat = ee.Image.pixelLonLat().rename(['lon', 'lat']);

var extractTable = landsat_col.map(function(landsatImg) {
  var time = landsatImg.get('system:time_start');
  var date = ee.Date(time);
  
  // En yakın saatteki ERA5 görüntüsünü doğrudan al (Join bellek patlamasını önler)
  var era5Candidates = era5_hourly.filterDate(date.advance(-2, 'hour'), date.advance(2, 'hour'));
  var era5Img = ee.Image(era5Candidates.first());
  
  var t2m = era5Img.select('temperature_2m').subtract(273.15).rename('era5_t2m_c');
  var d2m = era5Img.select('dewpoint_temperature_2m').subtract(273.15);
  var rh = d2m.multiply(17.625).divide(d2m.add(243.04)).exp()
    .divide(t2m.multiply(17.625).divide(t2m.add(243.04)).exp())
    .multiply(100.0).rename('era5_rh_pct');
  var ws = era5Img.select('u_component_of_wind_10m').hypot(era5Img.select('v_component_of_wind_10m')).rename('era5_wind_speed_ms');
  var ssrd = era5Img.select('surface_solar_radiation_downwards_hourly').divide(3600.0).rename('era5_ssrd_wm2');

  var sceneDate = landsatImg.date().format('YYYY-MM-dd');
  var sceneTime = landsatImg.date().format('HH:mm:ss');
  var sceneId = landsatImg.get('system:index');

  var combinedImg = landsatImg.select(['lst_celsius', 'ST_QA'])
    .addBands(lonLat)
    .addBands(s2_features)
    .addBands([t2m, rh, ws, ssrd]);

  return combinedImg.sample({
    region: study_region,
    scale: 100,
    projection: 'EPSG:32636',
    geometries: false,
    dropNulls: true
  }).map(function(feat) {
    return feat.set({
      'scene_id': sceneId,
      'date': sceneDate,
      'acquisition_time_gmt': sceneTime
    });
  });
}).flatten();

// GOOGLE DRIVE CSV DIŞA AKTARIMI
Export.table.toDrive({
  collection: extractTable,
  description: 'landsat_real_lst_100m_export_v2',
  fileNamePrefix: 'landsat_real_lst_100m',
  fileFormat: 'CSV',
  selectors: [
    'lat', 'lon', 'date', 'lst_celsius', 'ST_QA', 
    'scene_id', 'acquisition_time_gmt', 
    'ndvi_100m', 'ndbi_100m', 
    'era5_t2m_c', 'era5_rh_pct', 'era5_wind_speed_ms', 'era5_ssrd_wm2'
  ]
});

// KONSOL KONTROLLERİ
print('=== ECOPULSE GEE HAFİF PIPELINE ===');
print('1. Seçilen Landsat Sahne Sayısı:', landsat_col.size());
print('2. İlk Sahne Bilgisi:', landsat_col.first().date().format('YYYY-MM-dd'));
print('3. Örnek 5 Kayıt:', extractTable.limit(5));
print('>>> Lütfen Tasks sekmesinden landsat_real_lst_100m_export_v2 görevini başlatın.');

Map.centerObject(study_region, 12);
Map.addLayer(ndvi, {min: -0.1, max: 0.8, palette: ['blue', 'white', 'green']}, 'Sentinel-2 NDVI');
Map.addLayer(ndbi, {min: -0.5, max: 0.5, palette: ['green', 'yellow', 'red']}, 'Sentinel-2 NDBI');
Map.addLayer(landsat_col.first().select('lst_celsius'), {min: 20, max: 55, palette: ['blue', 'cyan', 'yellow', 'orange', 'red']}, 'Landsat LST (°C)');
Map.addLayer(pilot_features, {color: 'FF0000'}, 'Pilot Mahalleler');
Map.addLayer(pilot_buffers, {color: '00FF00'}, '500m Tampon Bölgeler');
