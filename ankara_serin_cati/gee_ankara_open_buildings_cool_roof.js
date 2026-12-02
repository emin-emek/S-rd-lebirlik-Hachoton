/**
 * ==============================================================================
 * ECOPULSE — TÜM ANKARA SERİN ÇATI (BİNA BAZLI) GOOGLE EARTH ENGINE BETİĞİ
 *
 * Amaç: Ankara il sınırları içindeki tekil binalar (Google Open Buildings v3)
 *       üzerine 10 m Sentinel-2 L2A yaz albedosu (Liang 2001), Landsat 8/9 LST
 *       ve ERA5-Land güneş ışınımını bindirip ilçe/100m hücre veya bina bazlı
 *       CSV olarak Google Drive'a aktarmak.
 *
 * Kullanım: https://code.earthengine.google.com/ içine yapıştırıp Run -> Tasks.
 * ==============================================================================
 */

// 1. ANKARA İL SINIRI VE 25 İLÇE (FAO GAUL / OSM yerine yerleşik GAUL Level 2)
var ankara_districts = ee.FeatureCollection('FAO/GAUL/2015/level2')
  .filter(ee.Filter.eq('ADM0_NAME', 'Turkey'))
  .filter(ee.Filter.eq('ADM1_NAME', 'Ankara'));

var ankara_geom = ankara_districts.geometry();

// 2. SENTINEL-2 L2A YAZ MEDYANI & GENİŞ BANT ALBEDO (10 m)
function maskS2(image) {
  var scl = image.select('SCL');
  var mask = scl.eq(4).or(scl.eq(5)).or(scl.eq(6)).or(scl.eq(7));
  return image.updateMask(mask).divide(10000.0);
}

var s2_median = ee.ImageCollection('COPERNICUS/S2_SR_HARMONIZED')
  .filterBounds(ankara_geom)
  .filter(ee.Filter.calendarRange(6, 8, 'month'))
  .filter(ee.Filter.calendarRange(2024, 2024, 'year'))
  .filter(ee.Filter.lt('CLOUDY_PIXEL_PERCENTAGE', 15))
  .map(maskS2)
  .median();

// Liang (2001) Geniş Bant Yüzey / Çatı Albedosu
var albedo = s2_median.expression(
  '0.356 * B2 + 0.130 * B4 + 0.373 * B8 + 0.085 * B11 + 0.072 * B12 - 0.0018', {
    'B2': s2_median.select('B2'),
    'B4': s2_median.select('B4'),
    'B8': s2_median.select('B8'),
    'B11': s2_median.select('B11'),
    'B12': s2_median.select('B12')
  }
).clamp(0.02, 0.90).rename('roof_albedo');

var ndvi = s2_median.normalizedDifference(['B8', 'B4']).rename('ndvi');
var ndbi = s2_median.normalizedDifference(['B11', 'B8']).rename('ndbi');

// 3. LANDSAT 8/9 YAZ ORTALAMA YÜZEY SICAKLIĞI (ST_B10, °C)
function maskLandsatL2(image) {
  var qa = image.select('QA_PIXEL');
  var mask = qa.bitwiseAnd(1 << 1).eq(0)
    .and(qa.bitwiseAnd(1 << 3).eq(0))
    .and(qa.bitwiseAnd(1 << 4).eq(0));
  var lst = image.select('ST_B10').multiply(0.00341802).add(149.0).subtract(273.15).rename('lst_celsius');
  return lst.updateMask(mask);
}

var lst_mean = ee.ImageCollection('LANDSAT/LC08/C02/T1_L2')
  .merge(ee.ImageCollection('LANDSAT/LC09/C02/T1_L2'))
  .filterBounds(ankara_geom)
  .filter(ee.Filter.calendarRange(6, 8, 'month'))
  .filter(ee.Filter.calendarRange(2023, 2024, 'year'))
  .filter(ee.Filter.lt('CLOUD_COVER', 15))
  .map(maskLandsatL2)
  .mean();

// 4. GOOGLE OPEN BUILDINGS v3 (ANKARA TEKİL BİNA POLİGONLARI)
var buildings = ee.FeatureCollection('GOOGLE/Research/open-buildings/v3/polygons')
  .filterBounds(ankara_geom)
  .filter(ee.Filter.gte('confidence', 0.70))
  .filter(ee.Filter.gte('area_in_meters', 40));

// Her binanın üzerine ortalama çatı albedosu ve LST ekle (örnek: Çankaya veya seçili ilçe)
var target_district = ankara_districts.filter(ee.Filter.eq('ADM2_NAME', 'Cankaya'));
var stack = albedo.addBands(lst_mean).addBands(ndvi).addBands(ndbi);

var district_buildings = stack.reduceRegions({
  collection: buildings.filterBounds(target_district.geometry()),
  reducer: ee.Reducer.mean(),
  scale: 10
});

// Dışa Aktarım 1: İlçe bazında serin çatı özeti (Tüm Ankara 25 ilçe)
var dark_roofs = albedo.lt(0.22).and(ndvi.lt(0.25)).rename('dark_built_fraction');
var district_summary = stack.addBands(dark_roofs).reduceRegions({
  collection: ankara_districts,
  reducer: ee.Reducer.mean(),
  scale: 100
});

Export.table.toDrive({
  collection: district_summary,
  description: 'ankara_25_ilce_serin_cati_gee_ozet',
  fileFormat: 'CSV'
});

// Dışa Aktarım 2: Seçili ilçe tekil bina çatı albedosu (tüm ilçe için ilçe adı değiştirilerek çoğaltılabilir)
Export.table.toDrive({
  collection: district_buildings,
  description: 'ankara_cankaya_tekil_bina_serin_cati',
  fileFormat: 'CSV',
  selectors: ['area_in_meters', 'confidence', 'roof_albedo', 'lst_celsius', 'ndvi', 'ndbi']
});

Map.centerObject(ankara_districts, 9);
Map.addLayer(albedo, {min: 0.08, max: 0.45, palette: ['1a1a2e', 'e94560', 'ffd166', 'ffffff']}, 'Sentinel-2 Albedo');
Map.addLayer(ankara_districts, {color: '00b4d8'}, 'Ankara 25 İlçe Sınırı');
