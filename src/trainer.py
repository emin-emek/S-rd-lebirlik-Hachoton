"""
EcoPulse Modül 2: Sensörler Arası ML Eğitimi
Yalnızca Sentinel-2 ve ERA5 girdileriyle 100 m ızgarada:
- Doğrusal Regresyon (Baseline)
- Random Forest
- XGBoost
modellerini eğitir ve MAE, RMSE, R2 metriklerini hesaplar.
"""
import os
import json
import numpy as np
import pandas as pd
from typing import Dict, Any, Tuple
from sklearn.linear_model import LinearRegression
from sklearn.ensemble import RandomForestRegressor
from xgboost import XGBRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.preprocessing import StandardScaler
from sklearn.pipeline import Pipeline

from src.config import Modul2Config
from src.splitters import LeakFreeSplitter

class InterSensorMLTrainer:
    def __init__(self, config: Modul2Config = None):
        self.config = config or Modul2Config()
        self.splitter = LeakFreeSplitter(self.config)
        
    def load_and_validate_data(self) -> pd.DataFrame:
        """Veriyi yükler, sütun ve eksik değer kontrollerini yapar."""
        if not os.path.exists(self.config.data_path):
            raise FileNotFoundError(f"Veri dosyası bulunamadı: {self.config.data_path}")
            
        df = pd.read_csv(self.config.data_path)
        
        # Gerekli sütun kontrolü
        required_cols = (
            [self.config.cell_id_col, self.config.mahalle_id_col, self.config.date_col, self.config.target_col] +
            self.config.feature_cols
        )
        missing_cols = [c for c in required_cols if c not in df.columns]
        if missing_cols:
            raise ValueError(f"Veri setinde eksik zorunlu sütunlar var: {missing_cols}")
            
        # Landsat spektral bantlarının X içinde OLMADIĞINI kesin doğrula
        forbidden_in_x = ["landsat_st_dn", "st_qa_kelvin", "qa_pixel_clear", "lst_celsius"]
        for f in self.config.feature_cols:
            if f in forbidden_in_x:
                raise ValueError(f"KURAL İHLALİ: {f} girdi (X) özelliklerine dahil edilemez!")
                
        # Eksik değer (NaN) kontrolü
        na_counts = df[required_cols].isna().sum()
        cols_with_na = na_counts[na_counts > 0]
        if not cols_with_na.empty:
            print(f"[UYARI] Eksik değerler tespit edildi, temizleniyor: {cols_with_na.to_dict()}")
            df = df.dropna(subset=required_cols).copy()
            
        print(f"[BİLGİ] Veri seti doğrulandı. Toplam satır: {len(df)}, Girdi özellikleri: {self.config.feature_cols}")
        return df

    def get_models(self) -> Dict[str, Any]:
        """Modelleri başlatır."""
        return {
            "LinearRegression": Pipeline([
                ("scaler", StandardScaler()),
                ("regressor", LinearRegression())
            ]),
            "RandomForest": RandomForestRegressor(
                n_estimators=100,
                max_depth=12,
                min_samples_leaf=4,
                n_jobs=-1,
                random_state=self.config.random_state
            ),
            "XGBoost": XGBRegressor(
                n_estimators=150,
                max_depth=6,
                learning_rate=0.08,
                subsample=0.8,
                colsample_bytree=0.8,
                random_state=self.config.random_state,
                n_jobs=-1
            )
        }

    @staticmethod
    def evaluate_predictions(y_true: np.ndarray, y_pred: np.ndarray) -> Dict[str, float]:
        """MAE, RMSE ve R2 metriklerini hesaplar."""
        mae = float(mean_absolute_error(y_true, y_pred))
        rmse = float(np.sqrt(mean_squared_error(y_true, y_pred)))
        r2 = float(r2_score(y_true, y_pred))
        return {
            "MAE": round(mae, 4),
            "RMSE": round(rmse, 4),
            "R2": round(r2, 4)
        }

    def train_and_eval_fold(
        self, 
        train_df: pd.DataFrame, 
        test_df: pd.DataFrame
    ) -> Dict[str, Dict[str, float]]:
        """Verilen eğitim/test alt kümeleri üzerinde 3 modeli eğitir ve değerlendirir."""
        X_train = train_df[self.config.feature_cols]
        y_train = train_df[self.config.target_col]
        X_test = test_df[self.config.feature_cols]
        y_test = test_df[self.config.target_col]
        
        models = self.get_models()
        fold_results = {}
        
        for name, model in models.items():
            model.fit(X_train, y_train)
            y_pred = model.predict(X_test)
            metrics = self.evaluate_predictions(y_test, y_pred)
            fold_results[name] = metrics
            
        return fold_results

    def run_temporal_holdout_evaluation(self, df: pd.DataFrame) -> Dict[str, Any]:
        """1. Düzenek: Gizli Gün Testi Değerlendirmesi"""
        print("\n" + "="*60)
        print(">>> 1. DÜZENEK: GİZLİ GÜN TESTİ (TEMPORAL HOLDOUT)")
        print("="*60)
        train_df, test_df, split_info = self.splitter.temporal_holdout_split(df)
        print(f"Eğitim Satır Sayısı: {split_info['train_rows']} ({split_info['train_dates_count']} tarih)")
        print(f"Test Satır Sayısı  : {split_info['test_rows']} ({split_info['test_dates_count']} gizli tarih: {split_info['holdout_dates']})")
        print(f"Tarih Sızıntısı Var mı? {'EVET (HATA)' if split_info['date_leakage_detected'] else 'YOK (GÜVENLİ)'}")
        
        metrics = self.train_and_eval_fold(train_df, test_df)
        
        # Temel modele (Linear Regression) göre hata azaltım yüzdesi
        baseline_mae = metrics["LinearRegression"]["MAE"]
        baseline_rmse = metrics["LinearRegression"]["RMSE"]
        
        comparison = {}
        for name, m in metrics.items():
            mae_reduction = ((baseline_mae - m["MAE"]) / baseline_mae) * 100
            rmse_reduction = ((baseline_rmse - m["RMSE"]) / baseline_rmse) * 100
            comparison[name] = {
                **m,
                "MAE_Reduction_%": round(mae_reduction, 2),
                "RMSE_Reduction_%": round(rmse_reduction, 2),
                "Meets_Target_15_20%": bool(mae_reduction >= 15.0 or rmse_reduction >= 15.0)
            }
            
        return {
            "split_info": split_info,
            "metrics": comparison
        }

    def run_spatial_block_evaluation(self, df: pd.DataFrame) -> Dict[str, Any]:
        """2. Düzenek: Coğrafi Blok Doğrulaması (Spatial Block CV + Buffer)"""
        print("\n" + "="*60)
        print(">>> 2. DÜZENEK: COĞRAFİ BLOK DOĞRULAMASI (SPATIAL BLOCK CV)")
        print("="*60)
        
        all_fold_metrics = []
        for train_df, test_df, fold_info in self.splitter.spatial_block_cv(df):
            print(f"Fold - Test Mahalle ID: {fold_info['test_mahalle_id']} | Eğitim: {fold_info['train_rows']} satır, Test: {fold_info['test_rows']} satır")
            fold_metrics = self.train_and_eval_fold(train_df, test_df)
            all_fold_metrics.append({
                "fold_info": fold_info,
                "metrics": fold_metrics
            })
            
        # Ortalama metrikleri hesapla
        models = ["LinearRegression", "RandomForest", "XGBoost"]
        avg_metrics = {}
        
        for m_name in models:
            avg_mae = np.mean([f["metrics"][m_name]["MAE"] for f in all_fold_metrics])
            avg_rmse = np.mean([f["metrics"][m_name]["RMSE"] for f in all_fold_metrics])
            avg_r2 = np.mean([f["metrics"][m_name]["R2"] for f in all_fold_metrics])
            avg_metrics[m_name] = {
                "MAE": round(float(avg_mae), 4),
                "RMSE": round(float(avg_rmse), 4),
                "R2": round(float(avg_r2), 4)
            }
            
        baseline_mae = avg_metrics["LinearRegression"]["MAE"]
        baseline_rmse = avg_metrics["LinearRegression"]["RMSE"]
        
        comparison = {}
        for name, m in avg_metrics.items():
            mae_reduction = ((baseline_mae - m["MAE"]) / baseline_mae) * 100
            rmse_reduction = ((baseline_rmse - m["RMSE"]) / baseline_rmse) * 100
            comparison[name] = {
                **m,
                "MAE_Reduction_%": round(mae_reduction, 2),
                "RMSE_Reduction_%": round(rmse_reduction, 2),
                "Meets_Target_15_20%": bool(mae_reduction >= 15.0 or rmse_reduction >= 15.0)
            }
            
        return {
            "folds": all_fold_metrics,
            "average_metrics": comparison
        }

    def execute_all(self) -> Dict[str, Any]:
        """Uçtan uca eğitimi yürütür ve JSON raporunu kaydeder."""
        df = self.load_and_validate_data()
        
        temporal_results = self.run_temporal_holdout_evaluation(df)
        spatial_results = self.run_spatial_block_evaluation(df)
        
        os.makedirs(self.config.output_dir, exist_ok=True)
        report_path = os.path.join(self.config.output_dir, "modul2_step1_metrics.json")
        
        full_report = {
            "metadata": {
                "features": self.config.feature_cols,
                "target": self.config.target_col,
                "total_rows": len(df),
                "leakage_protection": {
                    "landsat_in_features": False,
                    "temporal_holdout_leakage": temporal_results["split_info"]["date_leakage_detected"],
                    "spatial_cell_leakage": False
                }
            },
            "temporal_holdout_evaluation": temporal_results,
            "spatial_block_evaluation": spatial_results
        }
        
        with open(report_path, "w", encoding="utf-8") as f:
            json.dump(full_report, f, indent=4, ensure_ascii=False)
            
        print(f"\n[BAŞARILI] Tüm metrikler ve doğrulama raporu kaydedildi: {report_path}")
        return full_report
