"""
EcoPulse Modül 2: Görev 3 Çalıştırma Betiği
Eksik Gün Tahmini ve 30m Kalıntı Korumalı İstatistiksel Keskinleştirme
"""
import sys
import os
import json
import pandas as pd

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.config import Modul2Config
from src.downscaling import StatisticalDownscaler

def main():
    print("="*75)
    print(" EcoPulse - 2. Kişi (Modül 2: Yapay Zekâ, Keskinleştirme & SHAP)")
    print(" Görev 3: Eksik Gün Tahmini & 30 m Kalıntı Korumalı Keskinleştirme")
    print("="*75)

    config = Modul2Config()
    df = pd.read_csv(config.data_path)

    # 1. En iyi ağaç tabanlı model olarak XGBoost seçimi
    downscaler = StatisticalDownscaler(config=config, model_type="XGBoost")
    downscaler.train_model(df)

    # 2. Bulutlu / Eksik Gün Tahmini (100 m)
    cloudy_day_df, era5_cloudy = downscaler.predict_100m_missing_day(df, target_date="2025-07-03")
    cloudy_out_path = os.path.join(config.output_dir, "missing_day_100m_prediction.csv")
    cloudy_day_df.to_csv(cloudy_out_path, index=False)
    print(f"[BAŞARILI] Bulutlu gün 100m tahminleri kaydedildi: {cloudy_out_path}")

    # 3. 30 m Kalıntı Korumalı İstatistiksel Keskinleştirme (Gözlenen Referans Gün)
    # Referans sıcak gün olarak 2024-07-16 seçilmiştir
    downscale_meta = downscaler.downscale_to_30m(
        df=df,
        reference_date="2024-07-16",
        output_tif_path="lst_downscaled_30m.tif",
        apply_residual=True
    )

    # 4. Raporu JSON olarak kaydet
    meta_path = os.path.join(config.output_dir, "modul2_step2_downscaling_metrics.json")
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(downscale_meta, f, indent=4, ensure_ascii=False)

    print("\n" + "#"*75)
    print(" GÖREV 3 TESLİM VE TUTARLILIK ÖZETİ")
    print("#"*75)
    print(f" Çıktı Dosyası          : {downscale_meta['output_file']}")
    print(f" Bilimsel Tanım         : {downscale_meta['scientific_label']}")
    print(f" Taban Model            : {downscale_meta['model_used']}")
    print(f" Çözünürlük & Boyut     : {downscale_meta['raster_meta']['resolution_m']} m | {downscale_meta['raster_meta']['width']}x{downscale_meta['raster_meta']['height']} piksel")
    print(f" Min / Maks / Ort LST   : {downscale_meta['raster_meta']['min_temp_c']:.2f} °C / {downscale_meta['raster_meta']['max_temp_c']:.2f} °C / {downscale_meta['raster_meta']['mean_temp_c']:.2f} °C")
    print(f" 100m Referans Korelasyon: {downscale_meta['consistency_check']['correlation_vs_observed_100m']:.4f}")
    print(f" 100m Referans MAE      : {downscale_meta['consistency_check']['mae_vs_observed_100m']:.3f} °C")
    print(f" Doğrulama Durumu       : {downscale_meta['consistency_check']['status']}")
    print("="*75)

if __name__ == "__main__":
    main()
