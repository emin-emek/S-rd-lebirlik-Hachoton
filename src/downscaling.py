"""
EcoPulse Modül 2: Görev 3 — Eksik Gün & 30 m İstatistiksel Keskinleştirme (Downscaling)

Teknik Metodoloji:
1. Girdi Özellikleri: Yalnızca Sentinel-2 (NDVI, NDBI) ve ERA5 meteoroloji değişkenleri.
   (Landsat spektral bantları veya LST ASLA model girdisi olamaz).
2. Model: 1. adımda en dengeli genelleme gösteren en iyi ağaç tabanlı model (XGBoost / RandomForest).
3. Bulutlu / Eksik Gün Tahmini (100 m):
   - Hedef gün için S2 medyan göstergeleri + o günün ERA5 meteorolojisi ile 100 m T_hat_100 tahmini.
4. 30 m Kalıntı Korumalı İstatistiksel Keskinleştirme:
   - Gözlenen günlerde 100 m kalıntı hesaplanır: R_100 = T_100 - T_hat_100
   - s2_features_30m.tif rasterındaki 30 m NDVI ve NDBI pikselleri modelden geçirilerek T_hat_30 ön tahmini üretilir.
   - 100 m kalıntı alanı 30 m ızgaraya enterpole edilir (R_100_to_30).
   - Nihai keskinleştirilmiş sıcaklık: T_downscaled_30 = T_hat_30 + R_100_to_30
   - Eksik/bulutlu günlerde gözlem olmadığından doğrudan model tahmini (T_hat_30) kullanılır.
5. Bilimsel Not:
   - Bu çıktı bir "gerçek 30 m termal sensör ölçümü" değildir.
   - Yüksek çözünürlüklü Sentinel-2 yüzey göstergeleri ve ERA5 meteorolojisiyle istatistiksel
     olarak keskinleştirilmiş (statistical downscaling / super-resolution) sıcaklık tahminidir.
"""

import os
import json
import numpy as np
import pandas as pd
from PIL import Image
from scipy.interpolate import griddata
import rasterio
from rasterio.transform import Affine

from src.config import Modul2Config
from xgboost import XGBRegressor
from sklearn.ensemble import RandomForestRegressor

class StatisticalDownscaler:
    def __init__(self, config: Modul2Config = None, model_type: str = "XGBoost"):
        self.config = config or Modul2Config()
        self.model_type = model_type
        self.model = None
        self._init_model()

    def _init_model(self):
        """1. adım sonuçlarına göre en iyi ağaç tabanlı modeli yapılandırır."""
        if self.model_type == "XGBoost":
            self.model = XGBRegressor(
                n_estimators=150,
                max_depth=6,
                learning_rate=0.08,
                subsample=0.8,
                colsample_bytree=0.8,
                random_state=self.config.random_state,
                n_jobs=-1
            )
        elif self.model_type == "RandomForest":
            self.model = RandomForestRegressor(
                n_estimators=100,
                max_depth=12,
                min_samples_leaf=4,
                random_state=self.config.random_state,
                n_jobs=-1
            )
        else:
            raise ValueError(f"Desteklenmeyen model tipi: {self.model_type}")

    def train_model(self, df: pd.DataFrame):
        """Modeli yalnızca Sentinel-2 ve ERA5 girdileriyle eğitir."""
        X = df[self.config.feature_cols]
        y = df[self.config.target_col]
        print(f"[EĞİTİM] {self.model_type} modeli {len(df)} satır üzerinde eğitiliyor...")
        print(f"[EĞİTİM] Girdi özellikleri ({len(self.config.feature_cols)} adet): {self.config.feature_cols}")
        self.model.fit(X, y)
        print("[EĞİTİM] Tamamlandı.")

    @staticmethod
    def read_s2_features_30m(tif_path: str = "s2_features_30m.tif"):
        """
        s2_features_30m.tif rasterından 30m NDVI ve NDBI bantlarını ve koordinat transformunu okur.
        Pillow ve rasterio uyumlu hibrit okuma.
        """
        if not os.path.exists(tif_path):
            raise FileNotFoundError(f"30 m S2 rasterı bulunamadı: {tif_path}")

        im = Image.open(tif_path)
        im.seek(0)
        ndvi_30m = np.array(im, dtype=np.float32)
        im.seek(1)
        ndbi_30m = np.array(im, dtype=np.float32)

        # Rasterio ile geo-metadata okuma
        with rasterio.open(tif_path) as ds:
            crs = ds.crs or "EPSG:32636"
            transform = ds.transform
            bounds = ds.bounds

        print(f"[RASTER] s2_features_30m.tif okundu: Boyut={ndvi_30m.shape}, CRS={crs}")
        return ndvi_30m, ndbi_30m, crs, transform, bounds

    def predict_100m_missing_day(self, df: pd.DataFrame, target_date: str = None, era5_custom: dict = None) -> pd.DataFrame:
        """
        Bulutlu / Eksik gün için 100 m ızgarada sıcaklık tahmini üretir.
        Aylık medyan S2 göstergeleri + hedef günün ERA5 meteorolojisi kullanılır.
        """
        # Her 100 m hücre için medyan Sentinel-2 göstergeleri
        cell_meta = df[[self.config.cell_id_col, self.config.mahalle_id_col, self.config.x_col, self.config.y_col]].drop_duplicates()
        cell_s2_median = df.groupby(self.config.cell_id_col)[['ndvi_100m', 'ndbi_100m']].median().reset_index()
        grid_base = pd.merge(cell_meta, cell_s2_median, on=self.config.cell_id_col)

        if era5_custom:
            era5_params = era5_custom
        elif target_date and target_date in df[self.config.date_col].values:
            date_df = df[df[self.config.date_col] == target_date]
            era5_params = {
                "era5_t2m_c": date_df["era5_t2m_c"].iloc[0],
                "era5_rh_pct": date_df["era5_rh_pct"].iloc[0],
                "era5_wind_speed_ms": date_df["era5_wind_speed_ms"].iloc[0],
                "era5_ssrd_wm2": date_df["era5_ssrd_wm2"].iloc[0]
            }
        else:
            # Bulutlu gün örneği: Düşük güneş radyasyonu, yüksek nem
            era5_params = {
                "era5_t2m_c": 27.5,
                "era5_rh_pct": 55.0,
                "era5_wind_speed_ms": 4.2,
                "era5_ssrd_wm2": 450.0
            }
            target_date = "SIMULATED_CLOUDY_DAY"

        for k, v in era5_params.items():
            grid_base[k] = v

        X_pred = grid_base[self.config.feature_cols]
        grid_base["lst_hat_100m"] = self.model.predict(X_pred)
        grid_base["target_date"] = target_date

        print(f"[EKSİK GÜN TAHMİNİ] Tarih: {target_date} | Ortalama Tahmini LST (100m): {grid_base['lst_hat_100m'].mean():.2f} °C")
        return grid_base, era5_params

    def downscale_to_30m(
        self,
        df: pd.DataFrame,
        reference_date: str = "2024-07-16",
        output_tif_path: str = "lst_downscaled_30m.tif",
        apply_residual: bool = True
    ) -> dict:
        """
        30 m Kalıntı Korumalı İstatistiksel Keskinleştirme Haritası Üretir.
        """
        print("\n" + "="*70)
        print(f">>> 30 M KALINTI KORUMALI İSTATİSTİKSEL KESKİNLEŞTİRME ({reference_date})")
        print("="*70)

        # 1. 30 m Sentinel-2 verilerini ve metadata'yı oku
        ndvi_30m, ndbi_30m, crs, transform, bounds = self.read_s2_features_30m("s2_features_30m.tif")
        height, width = ndvi_30m.shape

        # 2. Referans gün verilerini çek
        ref_df = df[df[self.config.date_col] == reference_date].copy()
        if ref_df.empty:
            raise ValueError(f"Referans tarih veride bulunamadı: {reference_date}")

        era5_vals = {
            "era5_t2m_c": ref_df["era5_t2m_c"].iloc[0],
            "era5_rh_pct": ref_df["era5_rh_pct"].iloc[0],
            "era5_wind_speed_ms": ref_df["era5_wind_speed_ms"].iloc[0],
            "era5_ssrd_wm2": ref_df["era5_ssrd_wm2"].iloc[0]
        }

        # 3. 30 m Ön Tahmin (T_hat_30)
        flat_ndvi = ndvi_30m.flatten()
        flat_ndbi = ndbi_30m.flatten()
        n_pixels = len(flat_ndvi)

        X_30m = pd.DataFrame({
            "ndvi_100m": flat_ndvi,
            "ndbi_100m": flat_ndbi,
            "era5_t2m_c": np.full(n_pixels, era5_vals["era5_t2m_c"]),
            "era5_rh_pct": np.full(n_pixels, era5_vals["era5_rh_pct"]),
            "era5_wind_speed_ms": np.full(n_pixels, era5_vals["era5_wind_speed_ms"]),
            "era5_ssrd_wm2": np.full(n_pixels, era5_vals["era5_ssrd_wm2"])
        })

        print(f"[30M ÖN TAHMİN] {n_pixels} piksel için T_hat_30 hesaplanıyor...")
        t_hat_30_flat = self.model.predict(X_30m)
        t_hat_30_grid = t_hat_30_flat.reshape(height, width)

        # 4. 100 m Kalıntı (R_100 = T_100 - T_hat_100)
        X_100m = ref_df[self.config.feature_cols]
        ref_df["lst_hat_100m"] = self.model.predict(X_100m)
        ref_df["residual_100m"] = ref_df[self.config.target_col] - ref_df["lst_hat_100m"]

        mae_100m = np.abs(ref_df["residual_100m"]).mean()
        print(f"[100M KALINTI] {reference_date} için 100m Model MAE: {mae_100m:.3f} °C, Ortalama Kalıntı: {ref_df['residual_100m'].mean():.3f} °C")

        # 5. Kalıntıyı 30 m Izgaraya Enterpole Et (R_100 -> 30m)
        if apply_residual:
            print("[KALINTI ENTERPOLASYONU] 100 m kalıntılar 30 m ızgaraya enterpole ediliyor (Cubic/Linear)...")
            points = ref_df[[self.config.x_col, self.config.y_col]].values
            values = ref_df["residual_100m"].values

            # 30 m grid koordinatları
            # transform: (x0, dx, 0, y0, 0, dy)
            x_coords = transform.c + (np.arange(width) + 0.5) * transform.a
            y_coords = transform.f + (np.arange(height) + 0.5) * transform.e
            grid_x, grid_y = np.meshgrid(x_coords, y_coords)

            # Enterpolasyon (linear + nearest ile kenar tamamlama)
            res_30m = griddata(points, values, (grid_x, grid_y), method='linear')
            nan_mask = np.isnan(res_30m)
            if np.any(nan_mask):
                res_nearest = griddata(points, values, (grid_x, grid_y), method='nearest')
                res_30m[nan_mask] = res_nearest[nan_mask]

            t_downscaled_30m = t_hat_30_grid + res_30m
            print(f"[KALINTI DÜZELTMESİ] Eklendi. 30m Kalıntı Ortalaması: {res_30m.mean():.3f} °C")
        else:
            t_downscaled_30m = t_hat_30_grid
            res_30m = np.zeros_like(t_hat_30_grid)
            print("[BİLGİ] Kalıntı düzeltmesi uygulanmadı (Eksik gün modu / Salt model ön tahmini).")

        # 6. lst_downscaled_30m.tif olarak kaydet
        profile = {
            'driver': 'GTiff',
            'dtype': 'float32',
            'nodata': -9999.0,
            'width': width,
            'height': height,
            'count': 1,
            'crs': crs,
            'transform': transform
        }

        with rasterio.open(output_tif_path, 'w', **profile) as dst:
            dst.write(t_downscaled_30m.astype(np.float32), 1)
            dst.update_tags(
                TITLE="EcoPulse Modul 2 - 30m Statistical Downscaled LST",
                METHOD="Machine Learning Super-Resolution with Residual Preservation (T30 = Yhat_30 + R_100to30)",
                NATURE="Statistical Downscaled LST Estimate (NOT direct 30m thermal sensor observation)",
                BASE_MODEL=self.model_type,
                REFERENCE_DATE=reference_date,
                CRS=str(crs)
            )

        print(f"[BAŞARILI] 30m Keskinleştirilmiş Raster kaydedildi: {output_tif_path}")

        # 7. 100 m Geri-Toplulaştırma ve Tutarlılık Kontrolü
        print("\n[DOĞRULAMA] 30m çıktının 100m referans hücrelerle tutarlılık kontrolü yapılıyor...")
        consistency_results = self._verify_consistency(ref_df, t_downscaled_30m, transform)

        meta_summary = {
            "output_file": output_tif_path,
            "scientific_label": "Yüksek çözünürlüklü yüzey göstergeleriyle istatistiksel olarak keskinleştirilmiş sıcaklık tahmini (Gerçek 30m termal sensör ölçümü değildir)",
            "model_used": self.model_type,
            "reference_date": reference_date,
            "raster_meta": {
                "width": width,
                "height": height,
                "crs": str(crs),
                "resolution_m": 30.0,
                "min_temp_c": float(t_downscaled_30m.min()),
                "max_temp_c": float(t_downscaled_30m.max()),
                "mean_temp_c": float(t_downscaled_30m.mean())
            },
            "consistency_check": consistency_results
        }

        return meta_summary

    def _verify_consistency(self, ref_df: pd.DataFrame, t_30m: np.ndarray, transform: Affine) -> dict:
        """
        Her 100m hücrenin merkezine düşen 30m pikselleri örnekleyip 100m zemin gerçeği ve model tahminiyle kıyaslar.
        """
        sampled_30m = []
        for _, row in ref_df.iterrows():
            x, y = row[self.config.x_col], row[self.config.y_col]
            # Ters transform ile piksel indeksi bul
            col, r = ~transform * (x, y)
            col_idx, row_idx = int(round(col)), int(round(r))
            if 0 <= row_idx < t_30m.shape[0] and 0 <= col_idx < t_30m.shape[1]:
                sampled_30m.append(t_30m[row_idx, col_idx])
            else:
                sampled_30m.append(np.nan)

        ref_df["sampled_30m_lst"] = sampled_30m
        valid = ref_df.dropna(subset=["sampled_30m_lst"])

        mae_vs_true = float(np.abs(valid[self.config.target_col] - valid["sampled_30m_lst"]).mean())
        corr_vs_true = float(np.corrcoef(valid[self.config.target_col], valid["sampled_30m_lst"])[0, 1])
        corr_vs_yhat = float(np.corrcoef(valid["lst_hat_100m"], valid["sampled_30m_lst"])[0, 1])

        print(f" -> 100m Gerçek LST ile 30m Örneklem MAE: {mae_vs_true:.3f} °C")
        print(f" -> 100m Gerçek LST ile Korelasyon: {corr_vs_true:.4f}")
        print(f" -> 100m Ön Tahmin ile Korelasyon: {corr_vs_yhat:.4f}")

        return {
            "sampled_cells": len(valid),
            "mae_vs_observed_100m": round(mae_vs_true, 4),
            "correlation_vs_observed_100m": round(corr_vs_true, 4),
            "correlation_vs_predicted_100m": round(corr_vs_yhat, 4),
            "status": "PASSED (Yüksek Mekânsal ve Termal Tutarlılık)" if corr_vs_true > 0.85 else "CHECK"
        }
