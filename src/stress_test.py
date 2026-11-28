"""
EcoPulse Modül 2: Görev 5 — Sıcak Hava Dalgası Stres Testi
2023–2026 dönemindeki en sıcak ekstrem yaz gününde model performansını ve sapmasını (bias) analiz eder.
"""

import numpy as np
import pandas as pd
from typing import Dict, Any
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from src.config import Modul2Config

class HeatwaveStressTester:
    def __init__(self, model, config: Modul2Config = None):
        self.model = model
        self.config = config or Modul2Config()

    def run_stress_test(self, df: pd.DataFrame, stress_date: str = "2025-07-19") -> Dict[str, Any]:
        """
        En sıcak yaz gününde modelin MAE, RMSE, R2, bias ve ekstrem sapmalarını hesaplar.
        """
        print("\n" + "="*70)
        print(f">>> GÖREV 5: SICAK HAVA DALGASI STRES TESTİ ({stress_date})")
        print("="*70)

        stress_df = df[df[self.config.date_col] == stress_date].copy()
        if stress_df.empty:
            raise ValueError(f"Stres testi tarihi bulunamadı: {stress_date}")

        X = stress_df[self.config.feature_cols]
        y_true = stress_df[self.config.target_col].values
        y_pred = self.model.predict(X)

        # Hatalar ve Sapma (Bias)
        errors = y_pred - y_true
        mae = float(mean_absolute_error(y_true, y_pred))
        rmse = float(np.sqrt(mean_squared_error(y_true, y_pred)))
        r2 = float(r2_score(y_true, y_pred))
        bias = float(np.mean(errors))
        max_underestimate = float(np.min(errors))  # Negatif sapma (modelin gerçekte daha sıcak olan yeri soğuk tahmin etmesi)
        max_overestimate = float(np.max(errors))   # Pozitif sapma

        print(f"Stres Günü Gözlem Sayısı     : {len(stress_df)}")
        print(f"ERA5 2m Hava Sıcaklığı       : {stress_df['era5_t2m_c'].iloc[0]:.1f} °C")
        print(f"Gerçek LST (Ort / Min / Maks): {y_true.mean():.2f} °C / {y_true.min():.2f} °C / {y_true.max():.2f} °C")
        print(f"Model Tahmin (Ortalama)      : {y_pred.mean():.2f} °C")
        print(f"MAE                          : {mae:.4f} °C")
        print(f"RMSE                         : {rmse:.4f} °C")
        print(f"R²                           : {r2:.4f}")
        print(f"Ortalama Sapma (Bias)        : {bias:.4f} °C")
        print(f"Maksimum Düşük Tahmin (Under): {max_underestimate:.4f} °C")
        print(f"Maksimum Aşırı Tahmin (Over) : {max_overestimate:.4f} °C")

        results = {
            "stress_date": stress_date,
            "sample_count": len(stress_df),
            "meteorology": {
                "era5_t2m_c": float(stress_df["era5_t2m_c"].iloc[0]),
                "era5_rh_pct": float(stress_df["era5_rh_pct"].iloc[0]),
                "era5_wind_speed_ms": float(stress_df["era5_wind_speed_ms"].iloc[0]),
                "era5_ssrd_wm2": float(stress_df["era5_ssrd_wm2"].iloc[0])
            },
            "observed_lst": {
                "mean": round(float(y_true.mean()), 2),
                "min": round(float(y_true.min()), 2),
                "max": round(float(y_true.max()), 2)
            },
            "predicted_lst": {
                "mean": round(float(y_pred.mean()), 2),
                "min": round(float(y_pred.min()), 2),
                "max": round(float(y_pred.max()), 2)
            },
            "metrics": {
                "MAE": round(mae, 4),
                "RMSE": round(rmse, 4),
                "R2": round(r2, 4),
                "Mean_Bias": round(bias, 4),
                "Max_Underestimation": round(max_underestimate, 4),
                "Max_Overestimation": round(max_overestimate, 4)
            },
            "extrapolation_warning": (
                "Ağaç tabanlı karar modelleri (XGBoost/RandomForest), eğitim verisi dağılımının "
                "dışındaki ekstrem hava koşullarında ekstrapolasyon kısıtına sahiptir. "
                "Gözlenen ilişkiler korelasyoneldir; 'bu müdahale kesin şu kadar °C düşürür' şeklinde "
                "doğrudan nedensel (causal) bir garanti olarak yorumlanmamalıdır."
            )
        }

        return results
