import pandas as pd
import json

df = pd.read_csv('train_grid_100m.csv')
print(f"train_grid_100m.csv shape: {df.shape}")
print("Sütunlar:", list(df.columns))
print("\nÖrnek Kayıt (İlk satır):")
for k, v in df.iloc[0].to_dict().items():
    print(f"  {k}: {v}")

print("\nMahallelere göre hücre dağılımı (Örneklem büyüklüğü):")
print(df.groupby(['mahalle_name', 'is_buffer']).size())

with open('pilot_mahalleler.geojson', 'r', encoding='utf-8') as f:
    gj = json.load(f)

print(f"\nGeoJSON Toplam Feature Sayısı: {len(gj['features'])}")
for feat in gj['features']:
    p = feat['properties']
    print(f"- {p['mahalle_name']} | Tip: {p['bolge_tipi']} | Alan: {p['alan_hektar']} ha | Renk: {p['renk']}")
