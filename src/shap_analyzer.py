"""
EcoPulse Modül 2: Görev 4 — Yerel SHAP Teşhisi ve Yüzey Göstergesi Oranları
100 m hücre ve mahalle bazında:
- TreeExplainer ile SHAP değerlerinin hesabı (phi_NDVI, phi_NDBI, vb.)
- Pozitif yüzey katkıları: p_NDVI = max(0, phi_NDVI), p_NDBI = max(0, phi_NDBI)
- Toplam pozitif katkı S = p_NDVI + p_NDBI
- Göreli oranlar: r_NDVI = p_NDVI / S, r_NDBI = p_NDBI / S (S > 0 ise)
- ZeroDivisionError korumalı güvenli hesaplama (S <= 0 ise r_NDVI=0.0, r_NDBI=0.0)
- ml_shap_100m.csv çıktısının üretimi
"""

import os
import shap
import numpy as np
import pandas as pd
from typing import Tuple, Dict, Any
from src.config import Modul2Config

class LocalSHAPAnalyzer:
    def __init__(self, model, config: Modul2Config = None):
        self.model = model
        self.config = config or Modul2Config()
        self.explainer = None

    def fit_explainer(self, background_data: pd.DataFrame):
        """TreeExplainer'ı yapılandırır."""
        print("[SHAP] TreeExplainer yapılandırılıyor...")
        self.explainer = shap.TreeExplainer(self.model, data=background_data[self.config.feature_cols])

    def compute_local_shap(self, df: pd.DataFrame, target_date: str = "2024-07-16") -> Tuple[pd.DataFrame, Dict[str, Any]]:
        """
        Hedef gün veya temsilci ızgara için yerel SHAP değerlerini ve göreli r_NDVI, r_NDBI oranlarını hesaplar.
        """
        # Hedef gün veya tüm hücrelerin medyan durumu
        if target_date in df[self.config.date_col].values:
            eval_df = df[df[self.config.date_col] == target_date].copy()
            print(f"[SHAP] Analiz tarihi: {target_date} ({len(eval_df)} hücre)")
        else:
            # Tüm benzersiz hücreler için ortalama/temsili durum
            eval_df = df.groupby(self.config.cell_id_col).first().reset_index()
            print(f"[SHAP] Analiz kümesi: Benzersiz hücreler ({len(eval_df)} hücre)")

        X = eval_df[self.config.feature_cols]
        print(f"[SHAP] {len(X)} örneklem için TreeExplainer SHAP değerleri hesaplanıyor...")
        shap_values = self.explainer.shap_values(X)

        # SHAP sütunlarını ekle
        for idx, col in enumerate(self.config.feature_cols):
            eval_df[f"shap_{col}"] = shap_values[:, idx]

        # Model tahmini
        eval_df["lst_pred_100m"] = self.model.predict(X)

        # Pozitif katkılar ve oranlar (r_NDVI, r_NDBI)
        # p_NDVI = max(0, phi_NDVI), p_NDBI = max(0, phi_NDBI)
        phi_ndvi = eval_df["shap_ndvi_100m"].values
        phi_ndbi = eval_df["shap_ndbi_100m"].values

        p_ndvi = np.maximum(0.0, phi_ndvi)
        p_ndbi = np.maximum(0.0, phi_ndbi)
        s_total = p_ndvi + p_ndbi

        # Güvenli bölme (ZeroDivisionError koruması)
        safe_mask = s_total > 1e-6
        r_ndvi = np.zeros_like(p_ndvi)
        r_ndbi = np.zeros_like(p_ndbi)

        r_ndvi[safe_mask] = p_ndvi[safe_mask] / s_total[safe_mask]
        r_ndbi[safe_mask] = p_ndbi[safe_mask] / s_total[safe_mask]

        eval_df["p_ndvi"] = np.round(p_ndvi, 4)
        eval_df["p_ndbi"] = np.round(p_ndbi, 4)
        eval_df["s_total_surface"] = np.round(s_total, 4)
        eval_df["r_ndvi"] = np.round(r_ndvi, 4)
        eval_df["r_ndbi"] = np.round(r_ndbi, 4)
        eval_df["surface_driver"] = np.where(
            ~safe_mask, "None/Meteorology_Dominant",
            np.where(r_ndbi > 0.6, "High_BuiltUp_Dominant",
            np.where(r_ndvi > 0.6, "Vegetation_Dominant", "Mixed"))
        )

        # Mahalle bazında özet
        mahalle_summary = eval_df.groupby([self.config.mahalle_id_col, self.config.mahalle_name_col]).agg({
            "lst_pred_100m": "mean",
            "shap_ndvi_100m": "mean",
            "shap_ndbi_100m": "mean",
            "r_ndvi": "mean",
            "r_ndbi": "mean",
            self.config.cell_id_col: "count"
        }).rename(columns={self.config.cell_id_col: "cell_count"}).reset_index()

        summary_dict = mahalle_summary.to_dict(orient="records")

        # 3. Kişiye teslim edilecek dosya
        output_csv_path = "ml_shap_100m.csv"
        # 3. kişi için gerekli ve net kolonlar
        export_cols = [
            self.config.cell_id_col,
            self.config.mahalle_id_col,
            self.config.mahalle_name_col,
            self.config.x_col,
            self.config.y_col,
            self.config.buffer_col,
            self.config.date_col,
            "ndvi_100m",
            "ndbi_100m",
            self.config.target_col,
            "lst_pred_100m",
            "shap_ndvi_100m",
            "shap_ndbi_100m",
            "shap_era5_t2m_c",
            "shap_era5_rh_pct",
            "shap_era5_wind_speed_ms",
            "shap_era5_ssrd_wm2",
            "p_ndvi",
            "p_ndbi",
            "s_total_surface",
            "r_ndvi",
            "r_ndbi",
            "surface_driver"
        ]
        
        # Kolonların varlığını kontrol et
        final_export_cols = [c for c in export_cols if c in eval_df.columns]
        eval_df[final_export_cols].to_csv(output_csv_path, index=False)
        print(f"[BAŞARILI] ml_shap_100m.csv kaydedildi ({len(eval_df)} satır): {output_csv_path}")

        meta = {
            "output_file": output_csv_path,
            "target_date": target_date,
            "total_cells": len(eval_df),
            "zero_positive_surface_cells": int(np.sum(~safe_mask)),
            "mahalle_summary": summary_dict
        }

        return eval_df, meta
