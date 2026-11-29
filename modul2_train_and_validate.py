"""
MODÜL 2: Makine Öğrenmesi & Doğrulama Pipeline'ı (EcoPulse Ankara Pilotu)

Bu betik iki bağımsız ve zorlu doğrulama stratejisini uçtan uca yürütür:
  (A) Gizli Gün Testi (Temporal Leave-Days-Out):
      Seçilen tam yaz günleri eğitimden tamamen çıkarılır (GroupKFold ile date sütununa göre).
      Hiçbir pikseli eğitime sızdırılmaz.
  (B) Mekânsal Blok Doğrulaması (Spatial Block CV with Buffer Gap):
      Ankara pilot bölgesi 1 km x 1 km bloklara ayrılır. Test bloğu ile eğitim pikselleri
      arasında en az 1 km koruma tamponu (buffer gap) bırakılır. Tampon pikselleri
      ne eğitimde ne testte kullanılır. Rastgele piksel bölmesi kesinlikle uygulanmaz.

Modeller:
  1. LinearRegression (Temel Model)
  2. RandomForestRegressor (n_estimators=100, max_depth=12, random_state=42)
  3. XGBRegressor (n_estimators=150, max_depth=6, learning_rate=0.08, random_state=42)

Metrikler: MAE, RMSE, R² ve Temel Modele Göre % İyileşme:
  iyileşme% = (temel - model) / temel * 100
"""

import pandas as pd
import numpy as np
from sklearn.linear_model import LinearRegression
from sklearn.ensemble import RandomForestRegressor
from xgboost import XGBRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import GroupKFold
from scipy.spatial.distance import cdist


def load_and_prepare_data(csv_path="landsat_real_lst_100m_processed.csv"):
    df = pd.read_csv(csv_path)
    
    # Kural gereği sızıntısız temiz öznitelikler:
    # landsat_st_dn, x_utm36n, y_utm36n, latitude, longitude, cell_id KESİNLİKLE MODELE GİRMEZ!
    feature_cols = [
        'ndvi_100m', 'ndbi_100m', 
        'era5_t2m_c', 'era5_rh_pct', 'era5_wind_speed_ms', 'era5_ssrd_wm2'
    ]
    target_col = 'lst_celsius'
    
    return df, feature_cols, target_col


def run_strategy_a_hidden_days(df, feature_cols, target_col, n_splits=6):
    """
    (A) Gizli Gün Testi:
    18 sahne / 6 katlama = Her katlamada tam 3 gün (ve tüm pikselleri) eğitimden çıkarılır.
    """
    print("\n" + "="*80)
    print("STRATEJİ A: GİZLİ GÜN TESTİ (TEMPORAL LEAVE-DAYS-OUT)")
    print(f"-> 18 tarih GroupKFold (k={n_splits}) ile bölündü; her katlamada tam 3 gün test setine ayrıldı.")
    print("="*80)
    
    gkf = GroupKFold(n_splits=n_splits)
    
    models = {
        "LinearRegression (Temel)": LinearRegression(),
        "RandomForest": RandomForestRegressor(n_estimators=100, max_depth=12, random_state=42, n_jobs=-1),
        "XGBoost": XGBRegressor(n_estimators=150, max_depth=6, learning_rate=0.08, random_state=42, n_jobs=-1)
    }
    
    fold_metrics = {m: {"mae": [], "rmse": [], "r2": []} for m in models}
    
    X = df[feature_cols]
    y = df[target_col]
    groups = df['date']
    
    for fold, (train_idx, test_idx) in enumerate(gkf.split(X, y, groups=groups), 1):
        test_dates = df.iloc[test_idx]['date'].unique()
        X_train, y_train = X.iloc[train_idx], y.iloc[train_idx]
        X_test, y_test = X.iloc[test_idx], y.iloc[test_idx]
        
        print(f"Katlama {fold}: Test Günleri: {list(test_dates)} | Test Piksel: {len(X_test)} | Eğitim Piksel: {len(X_train)}")
        
        for name, model in models.items():
            model.fit(X_train, y_train)
            preds = model.predict(X_test)
            fold_metrics[name]["mae"].append(mean_absolute_error(y_test, preds))
            fold_metrics[name]["rmse"].append(np.sqrt(mean_squared_error(y_test, preds)))
            fold_metrics[name]["r2"].append(r2_score(y_test, preds))
            
    summary_a = {}
    base_mae = np.mean(fold_metrics["LinearRegression (Temel)"]["mae"])
    base_rmse = np.mean(fold_metrics["LinearRegression (Temel)"]["rmse"])
    
    for name in models:
        mae = np.mean(fold_metrics[name]["mae"])
        rmse = np.mean(fold_metrics[name]["rmse"])
        r2 = np.mean(fold_metrics[name]["r2"])
        mae_imp = ((base_mae - mae) / base_mae) * 100.0
        rmse_imp = ((base_rmse - rmse) / base_rmse) * 100.0
        summary_a[name] = {
            "MAE": round(mae, 4),
            "RMSE": round(rmse, 4),
            "R2": round(r2, 4),
            "MAE_Imp_%": round(mae_imp, 2),
            "RMSE_Imp_%": round(rmse_imp, 2)
        }
        
    return summary_a


def run_strategy_b_spatial_blocks(df, feature_cols, target_col):
    """
    (B) Mekânsal Blok Doğrulaması:
    Ankara pilot bölgesi 1 km x 1 km bloklara ayrılır. Test bloğu ile eğitim pikselleri
    arasında en az 1 km mesafe bırakılır. Tampon pikselleri eğitimden ve testten çıkarılır.
    """
    print("\n" + "="*80)
    print("STRATEJİ B: MEKÂNSAL BLOK DOĞRULAMASI (1 KM × 1 KM BLOKLAR + 1 KM TAMPON BOŞLUĞU)")
    print("-> Test bloğu çevresindeki 1 km tampon içindeki pikseller ne eğitimde ne testte kullanılmıştır.")
    print("="*80)
    
    # 1 km x 1 km blok ID'leri
    df['block_x'] = np.floor(df['x_utm36n'] / 1000.0).astype(int)
    df['block_y'] = np.floor(df['y_utm36n'] / 1000.0).astype(int)
    df['block_id'] = df['block_x'].astype(str) + '_' + df['block_y'].astype(str)
    
    unique_cells = df[['cell_id', 'x_utm36n', 'y_utm36n', 'block_id', 'mahalle_name']].drop_duplicates().set_index('cell_id')
    
    # 4 ana pilot mahallenin merkezindeki temsilci 1 km x 1 km çekirdek bloklar:
    core_blocks = ['482_4424', '489_4420', '475_4424', '474_4415']
    
    models = {
        "LinearRegression (Temel)": LinearRegression(),
        "RandomForest": RandomForestRegressor(n_estimators=100, max_depth=12, random_state=42, n_jobs=-1),
        "XGBoost": XGBRegressor(n_estimators=150, max_depth=6, learning_rate=0.08, random_state=42, n_jobs=-1)
    }
    
    fold_metrics = {m: {"mae": [], "rmse": [], "r2": []} for m in models}
    
    for fold, block in enumerate(core_blocks, 1):
        test_cells = unique_cells[unique_cells['block_id'] == block]
        other_cells = unique_cells[unique_cells['block_id'] != block]
        
        # Test bloğuna en yakın mesafe (Öklid, metre cinsinden):
        dists = cdist(other_cells[['x_utm36n', 'y_utm36n']].values, test_cells[['x_utm36n', 'y_utm36n']].values).min(axis=1)
        
        buffer_cells = other_cells[dists < 1000.0]
        train_cells = other_cells[dists >= 1000.0]
        
        mahalle_name = test_cells['mahalle_name'].iloc[0]
        print(f"Katlama {fold}: Test Bloğu: {block} ({mahalle_name})")
        print(f"  Test Hücreleri: {len(test_cells)} | 1km Tampon (Elenen): {len(buffer_cells)} | Eğitim Hücreleri: {len(train_cells)}")
        
        train_df = df[df['cell_id'].isin(train_cells.index)]
        test_df = df[df['cell_id'].isin(test_cells.index)]
        
        X_train, y_train = train_df[feature_cols], train_df[target_col]
        X_test, y_test = test_df[feature_cols], test_df[target_col]
        
        for name, model in models.items():
            model.fit(X_train, y_train)
            preds = model.predict(X_test)
            fold_metrics[name]["mae"].append(mean_absolute_error(y_test, preds))
            fold_metrics[name]["rmse"].append(np.sqrt(mean_squared_error(y_test, preds)))
            fold_metrics[name]["r2"].append(r2_score(y_test, preds))
            
    summary_b = {}
    base_mae = np.mean(fold_metrics["LinearRegression (Temel)"]["mae"])
    base_rmse = np.mean(fold_metrics["LinearRegression (Temel)"]["rmse"])
    
    for name in models:
        mae = np.mean(fold_metrics[name]["mae"])
        rmse = np.mean(fold_metrics[name]["rmse"])
        r2 = np.mean(fold_metrics[name]["r2"])
        mae_imp = ((base_mae - mae) / base_mae) * 100.0
        rmse_imp = ((base_rmse - rmse) / base_rmse) * 100.0
        summary_b[name] = {
            "MAE": round(mae, 4),
            "RMSE": round(rmse, 4),
            "R2": round(r2, 4),
            "MAE_Imp_%": round(mae_imp, 2),
            "RMSE_Imp_%": round(rmse_imp, 2)
        }
        
    return summary_b


def print_unified_table(summary_a, summary_b):
    print("\n" + "="*95)
    print("MODEL EĞİTİM VE DOĞRULAMA SONUÇLARI (TEK TABLO)")
    print("="*95)
    
    headers = [
        "Doğrulama Stratejisi", "Model", "MAE (°C)", "RMSE (°C)", "R²", "MAE İyileşme %", "RMSE İyileşme %", "Hedef Durumu (%15-20)"
    ]
    fmt = "{:<25} | {:<24} | {:<8} | {:<9} | {:<7} | {:<14} | {:<15} | {:<15}"
    print(fmt.format(*headers))
    print("-" * 135)
    
    # Strategy A
    for name, m in summary_a.items():
        if "Temel" in name:
            target_status = "Referans (Temel)"
            mae_str = "-"
            rmse_str = "-"
        else:
            achieved = (m["MAE_Imp_%"] >= 15.0) and (m["RMSE_Imp_%"] >= 15.0)
            target_status = "ULAŞILDI" if achieved else "ULAŞILAMADI"
            mae_str = f"%{m['MAE_Imp_%']:+.2f}"
            rmse_str = f"%{m['RMSE_Imp_%']:+.2f}"
            
        print(fmt.format("Strateji A (Gizli Gün)", name, f"{m['MAE']:.4f}", f"{m['RMSE']:.4f}", f"{m['R2']:.4f}", mae_str, rmse_str, target_status))
        
    print("-" * 135)
    
    # Strategy B
    for name, m in summary_b.items():
        if "Temel" in name:
            target_status = "Referans (Temel)"
            mae_str = "-"
            rmse_str = "-"
        else:
            achieved = (m["MAE_Imp_%"] >= 15.0) and (m["RMSE_Imp_%"] >= 15.0)
            target_status = "ULAŞILDI" if achieved else "ULAŞILAMADI"
            mae_str = f"%{m['MAE_Imp_%']:+.2f}"
            rmse_str = f"%{m['RMSE_Imp_%']:+.2f}"
            
        print(fmt.format("Strateji B (Mekânsal Blok)", name, f"{m['MAE']:.4f}", f"{m['RMSE']:.4f}", f"{m['R2']:.4f}", mae_str, rmse_str, target_status))
        
    print("=" * 135)


if __name__ == "__main__":
    df, features, target = load_and_prepare_data("landsat_real_lst_100m_processed.csv")
    summary_a = run_strategy_a_hidden_days(df, features, target, n_splits=6)
    summary_b = run_strategy_b_spatial_blocks(df, features, target)
    print_unified_table(summary_a, summary_b)
