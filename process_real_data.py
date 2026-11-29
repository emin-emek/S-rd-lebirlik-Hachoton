import pandas as pd
import numpy as np

# Load real satellite CSV
df = pd.read_csv('landsat_real_lst_100m.csv')
print(f"Toplam gerçek veri satır sayısı: {len(df)}")
print(f"Sütunlar: {list(df.columns)}")

# Lat, Lon -> UTM EPSG:32636 dönüşümü (Ankara UTM Zone 36N için standart projeksiyon)
try:
    from pyproj import Transformer
    transformer = Transformer.from_crs("EPSG:4326", "EPSG:32636", always_xy=True)
    x, y = transformer.transform(df['lon'].values, df['lat'].values)
    df['x_utm36n'] = np.round(x, 1)
    df['y_utm36n'] = np.round(y, 1)
except ImportError:
    # Pyproj yoksa standart WGS84 -> UTM 36N yaklaşımı
    # Ankara civarı için: (lon-33)*cos(lat)*111320 + 500000, lat*110574
    lon_rad = np.radians(df['lon'])
    lat_rad = np.radians(df['lat'])
    # UTM zone 36 central meridian: 33 deg
    df['x_utm36n'] = 500000 + (df['lon'] - 33.0) * 111320.0 * np.cos(lat_rad)
    df['y_utm36n'] = df['lat'] * 110574.0

# 100m Izgara Hücre Kimliği (cell_id)
df['grid_x'] = (np.round(df['x_utm36n'] / 100.0) * 100).astype(int)
df['grid_y'] = (np.round(df['y_utm36n'] / 100.0) * 100).astype(int)
df['cell_id'] = df['grid_x'].astype(str) + "_" + df['grid_y'].astype(str)

# Mahalle Etiketleme (Demetevler, Cebeci, Yenibatı, Koru)
# Koordinat sınırlarına göre eşleme:
def assign_mahalle(row):
    lat, lon = row['lat'], row['lon']
    if 39.955 <= lat <= 39.980 and 32.785 <= lon <= 32.815:
        return 'Demetevler'
    elif 39.920 <= lat <= 39.945 and 32.860 <= lon <= 32.895:
        return 'Cebeci'
    elif 39.950 <= lat <= 39.978 and 32.698 <= lon <= 32.735:
        return 'Yenibatı'
    elif 39.865 <= lat <= 39.895 and 32.678 <= lon <= 32.718:
        return 'Koru'
    else:
        # En yakın mahalle merkezini ata
        centers = {
            'Demetevler': (39.967, 32.798),
            'Cebeci': (39.932, 32.876),
            'Yenibatı': (39.965, 32.716),
            'Koru': (39.881, 32.698)
        }
        dists = {m: (lat - c[0])**2 + (lon - c[1])**2 for m, c in centers.items()}
        return min(dists, key=dists.get)

df['mahalle_name'] = df.apply(assign_mahalle, axis=1)

print("\nMahalle Dağılımı:")
print(df['mahalle_name'].value_counts())

print(f"\nBenzersiz 100m Hücre Sayısı: {df['cell_id'].nunique()}")
print(f"Benzersiz Tarih Sayısı: {df['date'].nunique()}")
print(f"Sıcaklık Aralığı (°C): {df['lst_celsius'].min():.2f} - {df['lst_celsius'].max():.2f} (Ortalama: {df['lst_celsius'].mean():.2f})")
print(f"NDVI Aralığı: {df['ndvi_100m'].min():.3f} - {df['ndvi_100m'].max():.3f} (Ortalama: {df['ndvi_100m'].mean():.3f})")
print(f"NDBI Aralığı: {df['ndbi_100m'].min():.3f} - {df['ndbi_100m'].max():.3f} (Ortalama: {df['ndbi_100m'].mean():.3f})")

# Temizlenmiş ve zenginleştirilmiş veriyi kaydet
df.to_csv('landsat_real_lst_100m_processed.csv', index=False)
print("\nİşlenmiş gerçek veri başarıyla kaydedildi: 'landsat_real_lst_100m_processed.csv'")
