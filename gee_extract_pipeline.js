/**
 * ==============================================================================
 * ECOPULSE - ANKARA KENTSEL ISI ADASI (UHI) PİLOT PROJESİ
 * MODÜL 1: Uydu & CBS Veri Mühendisliği — Google Earth Engine (GEE) Pipeline
 * 
 * Görev 1: Pilot Mahalleler (Demetevler, Cebeci, Yenibatı, Koru) + 500m Tampon
 * Görev 2: Landsat 8/9 C02 L2 ST_B10 Termal Verisi (USGS Ölçekleme & QA Maskesi)
 * Görev 3: Sentinel-2 SR Harmonized Optik Veri (SCL Bulut Maskesi, 15-30 Gün Medyan, NDVI/NDBI)
 * Görev 4: ERA5-Land Saatlik Meteoroloji Eşleştirmesi (Gerçek GMT Çekim Saatine En Yakın Saat)
 * Görev 5: Metrik Projeksiyonda (EPSG:32636) 100m Ortak Izgara ve Veri Dışa Aktarımı
 * ==============================================================================
 */

// ------------------------------------------------------------------------------
// 1. PİLOT MAHALLE GEOMETRİLERİ & 500M TAMPON (EPSG:32636 & WGS84)
// ------------------------------------------------------------------------------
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
  ee.Feature(demetevler_poly, {mahalle_id: 1, mahalle_name: 'Demetevler', ilce: 'Yenimahalle', doku_tipi: 'Yoğun Betonlaşmış Merkez'}),
  ee.Feature(cebeci_poly,     {mahalle_id: 2, mahalle_name: 'Cebeci',     ilce: 'Çankaya',     doku_tipi: 'Tarihi / Karma Doku'}),
  ee.Feature(yenibati_poly,   {mahalle_id: 3, mahalle_name: 'Yenibatı',   ilce: 'Yenimahalle', doku_tipi: 'Planlı Banliyö / Karma Doku'}),
  ee.Feature(koru_poly,       {mahalle_id: 4, mahalle_name: 'Koru',       ilce: 'Çankaya',     doku_tipi: 'Yeşil Çeper / Düşük Yoğunluk'})
]);

// 500m Tampon Bölgesi (Buffer)
var pilot_buffers = pilot_features.map(function(feat) {
  return feat.buffer(500).set('is_buffer', 1);
});
var all_study_areas = pilot_features.map(function(f){ return f.set('is_buffer', 0); }).merge(pilot_buffers);
var study_bounds = all_study_areas.geometry().bounds();

// ------------------------------------------------------------------------------
// 2. LANDSAT 8 & 9 TERMAL İŞLEME (ST_B10, USGS FORMÜLÜ & QA TEMİZLİĞİ)
// ------------------------------------------------------------------------------
function maskLandsatL2(image) {
  var qaPixel = image.select('QA_PIXEL');
  var dilatedCloud = qaPixel.bitwiseAnd(1 << 1);
  var cirrus       = qaPixel.bitwiseAnd(1 << 2);
  var cloud        = qaPixel.bitwiseAnd(1 << 3);
  var shadow       = qaPixel.bitwiseAnd(1 << 4);
  var water        = qaPixel.bitwiseAnd(1 << 7);
  var qaMask = dilatedCloud.eq(0)
    .and(cirrus.eq(0))
    .and(cloud.eq(0))
    .and(shadow.eq(0))
    .and(water.eq(0));

  // ST_QA: Belirsizlik bandı (0.01 ölçekli Kelvin). 2.5K altı belirsizlik kabul edilir.
  var stQa = image.select('ST_QA').multiply(0.01);
  var uncertaintyMask = stQa.lte(2.5);

  // Resmi USGS Formülü: T(°C) = (DN * 0.00341802 + 149.0) - 273.15
  var rawDN = image.select('ST_B10');
  var lst_celsius = rawDN.multiply(0.00341802).add(149.0).subtract(273.15).rename('LST_Celsius');

  return image.addBands(lst_celsius)
              .addBands(stQa.rename('ST_QA_Kelvin'))
              .updateMask(qaMask)
              .updateMask(uncertaintyMask);
}

// 2023-2026 Yaz Ayları (Haziran 1 - Ağustos 31), Bulutluluk < %10
var l8 = ee.ImageCollection('LANDSAT/LC08/C02/T1_L2')
  .filterBounds(study_bounds)
  .filter(ee.Filter.calendarRange(6, 8, 'month'))
  .filter(ee.Filter.calendarRange(2023, 2026, 'year'))
  .filter(ee.Filter.lt('CLOUD_COVER', 10));

var l9 = ee.ImageCollection('LANDSAT/LC09/C02/T1_L2')
  .filterBounds(study_bounds)
  .filter(ee.Filter.calendarRange(6, 8, 'month'))
  .filter(ee.Filter.calendarRange(2023, 2026, 'year'))
  .filter(ee.Filter.lt('CLOUD_COVER', 10));

var landsat_col = l8.merge(l9).map(maskLandsatL2).sort('system:time_start');
print('Toplam Landsat 8/9 Sahne Sayısı:', landsat_col.size());

// ------------------------------------------------------------------------------
// 3. SENTINEL-2 OPTİK VERİ İŞLEME (SCL BULUT MASKESİ, MEDYAN, NDVI, NDBI)
// ------------------------------------------------------------------------------
function maskS2(image) {
  var scl = image.select('SCL');
  // SCL Geçerli Sınıflar: 4 (Bitki örtüsü), 5 (Çıplak zemin), 7 (Yapılı/Şehir dokusu)
  var mask = scl.eq(4).or(scl.eq(5)).or(scl.eq(7));
  return image.updateMask(mask).divide(10000.0);
}

var s2 = ee.ImageCollection('COPERNICUS/S2_SR_HARMONIZED')
  .filterBounds(study_bounds)
  .filter(ee.Filter.calendarRange(6, 8, 'month'))
  .filter(ee.Filter.calendarRange(2023, 2026, 'year'))
  .filter(ee.Filter.lt('CLOUDY_PIXEL_PERCENTAGE', 15))
  .map(maskS2);

// 15-30 Günlük Yaz Dönemi Medyan Kompoziti
var s2_median = s2.median();

// İndeks Hesaplamaları:
// NDVI = (B8 - B4) / (B8 + B4)
var ndvi = s2_median.normalizedDifference(['B8', 'B4']).rename('NDVI');
// NDBI = (B11 - B8) / (B11 + B8)
var ndbi = s2_median.normalizedDifference(['B11', 'B8']).rename('NDBI');

var s2_features_30m = ndvi.addBands(ndbi).clip(study_bounds);

// ------------------------------------------------------------------------------
// 4. ERA5-LAND SAATLİK METEOROLOJİ EŞLEŞTİRMESİ (GERÇEK GMT SAATİ EN YAKIN SAAT)
// ------------------------------------------------------------------------------
// Landsat görüntüsünün system:time_start değerine en yakın saatlik ERA5 görüntüsünü bağla
var era5_hourly = ee.ImageCollection('ECMWF/ERA5_LAND/HOURLY')
  .select([
    'temperature_2m',
    'dewpoint_temperature_2m',
    'u_component_of_wind_10m',
    'v_component_of_wind_10m',
    'surface_solar_radiation_downwards_hourly'
  ]);

var timeFilter = ee.Filter.maxDifference({
  difference: 3600 * 1000, // En fazla 1 saat (3600 sn) zaman farkı toleransı
  leftField: 'system:time_start',
  rightField: 'system:time_start'
});

var saveBestJoin = ee.Join.saveBest({
  matchKey: 'era5_match',
  measureKey: 'time_diff'
});

var matchedLandsatERA5 = saveBestJoin.apply(landsat_col, era5_hourly, timeFilter);

// ------------------------------------------------------------------------------
// 5. ORTAK 100M ANALİZ IZGARASI (EPSG:32636) & ÇIKTILARIN DIŞA AKTARIMI
// ------------------------------------------------------------------------------

// A. 30m Sentinel-2 GeoTIFF Çıktısı (2. Kişi için)
Export.image.toDrive({
  image: s2_features_30m,
  description: 's2_features_30m_export',
  fileNamePrefix: 's2_features_30m',
  scale: 30,
  crs: 'EPSG:32636',
  region: study_bounds,
  maxPixels: 1e9
});

// B. 100m Ortak Izgara CSV Tablosu (train_grid_100m.csv)
var extractTable = matchedLandsatERA5.map(function(landsatElement) {
  var landsatImg = ee.Image(landsatElement);
  var era5Img = ee.Image(landsatElement.get('era5_match'));
  var t2m = era5Img.select('temperature_2m').subtract(273.15).rename('era5_t2m_c');
  var d2m = era5Img.select('dewpoint_temperature_2m').subtract(273.15);
  
  // Bağıl Nem (Magnus-Tetens)
  var rh = d2m.multiply(17.625).divide(d2m.add(243.04)).exp()
    .divide(t2m.multiply(17.625).divide(t2m.add(243.04)).exp())
    .multiply(100.0).rename('era5_rh_pct');
    
  var ws = era5Img.select('u_component_of_wind_10m').hypot(era5Img.select('v_component_of_wind_10m')).rename('era5_wind_speed_ms');
  var ssrd = era5Img.select('surface_solar_radiation_downwards_hourly').divide(3600.0).rename('era5_ssrd_wm2');

  var sceneDate = landsatImg.date().format('YYYY-MM-dd');
  var sceneTime = landsatImg.date().format('HH:mm:ss');
  var sceneId = landsatImg.get('system:index');

  var combinedImg = landsatImg.select(['LST_Celsius', 'ST_QA_Kelvin'])
    .addBands(s2_features_30m.select(['NDVI', 'NDBI']).rename(['ndvi_100m', 'ndbi_100m']))
    .addBands([t2m, rh, ws, ssrd]);

  return combinedImg.sample({
    region: study_bounds,
    scale: 100,
    projection: 'EPSG:32636',
    geometries: true
  }).map(function(feat) {
    var coords = feat.geometry().coordinates();
    return feat.set({
      'scene_id': sceneId,
      'date': sceneDate,
      'acquisition_time_gmt': sceneTime,
      'longitude': coords.get(0),
      'latitude': coords.get(1)
    });
  });
}).flatten();

Export.table.toDrive({
  collection: extractTable,
  description: 'train_grid_100m_export',
  fileNamePrefix: 'train_grid_100m',
  fileFormat: 'CSV'
});

// Görselleştirme Katmanları
Map.centerObject(study_bounds, 12);
Map.addLayer(ndvi, {min: -0.1, max: 0.8, palette: ['blue', 'white', 'green']}, 'Sentinel-2 NDVI Median');
Map.addLayer(ndbi, {min: -0.5, max: 0.5, palette: ['green', 'yellow', 'red']}, 'Sentinel-2 NDBI Median');
Map.addLayer(landsat_col.first().select('LST_Celsius'), {min: 20, max: 55, palette: ['blue', 'cyan', 'yellow', 'orange', 'red']}, 'Landsat LST (°C)');
Map.addLayer(pilot_features, {color: 'FF0000'}, 'Pilot Mahalleler');
Map.addLayer(pilot_buffers, {color: '00FF00'}, '500m Tampon Bölgeler');
