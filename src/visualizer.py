"""
EcoPulse Modül 2: Doğrulama ve SHAP Görselleri Üreticisi
5. kişiye sunulacak grafikleri (model karşılaştırmaları, SHAP analizleri) oluşturur.
"""

import os
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import seaborn as sns
import pandas as pd
import numpy as np

def generate_visualizations(report_step1: dict, shap_df: pd.DataFrame, stress_report: dict, output_dir: str = "outputs"):
    os.makedirs(output_dir, exist_ok=True)
    sns.set_theme(style="whitegrid", palette="muted")
    plt.rcParams["font.sans-serif"] = "DejaVu Sans"
    
    # 1. Grafik: Model Karşılaştırması (Temporal Holdout vs Spatial Block)
    fig, axes = plt.subplots(1, 2, figsize=(14, 5))
    
    # Temporal Holdout
    temp_metrics = report_step1["temporal_holdout_evaluation"]["metrics"]
    models = list(temp_metrics.keys())
    temp_maes = [temp_metrics[m]["MAE"] for m in models]
    temp_rmses = [temp_metrics[m]["RMSE"] for m in models]
    
    x = np.arange(len(models))
    width = 0.35
    
    axes[0].bar(x - width/2, temp_maes, width, label='MAE (°C)', color='#2b5c8f')
    axes[0].bar(x + width/2, temp_rmses, width, label='RMSE (°C)', color='#e06666')
    axes[0].set_title('Gizli Gün Testi (Temporal Holdout) Hata Metrikleri', fontsize=12, fontweight='bold')
    axes[0].set_xticks(x)
    axes[0].set_xticklabels(models, rotation=15)
    axes[0].set_ylabel('Hata (°C)')
    axes[0].legend()
    axes[0].grid(True, linestyle='--', alpha=0.6)
    
    # Spatial Block CV Ortalama
    spat_metrics = report_step1["spatial_block_evaluation"]["average_metrics"]
    spat_maes = [spat_metrics[m]["MAE"] for m in models]
    spat_rmses = [spat_metrics[m]["RMSE"] for m in models]
    
    axes[1].bar(x - width/2, spat_maes, width, label='MAE (°C)', color='#2b5c8f')
    axes[1].bar(x + width/2, spat_rmses, width, label='RMSE (°C)', color='#e06666')
    axes[1].set_title('Coğrafi Blok Doğrulaması (Spatial Block CV) Hata Metrikleri', fontsize=12, fontweight='bold')
    axes[1].set_xticks(x)
    axes[1].set_xticklabels(models, rotation=15)
    axes[1].set_ylabel('Hata (°C)')
    axes[1].legend()
    axes[1].grid(True, linestyle='--', alpha=0.6)
    
    plt.tight_layout()
    chart1_path = os.path.join(output_dir, "model_validation_comparison.png")
    plt.savefig(chart1_path, dpi=300)
    plt.close()
    print(f"[GRAFİK] Model doğrulama grafiği kaydedildi: {chart1_path}")

    # 2. Grafik: Mahalle Bazlı SHAP Yüzey Oranları (r_NDVI vs r_NDBI)
    fig, axes = plt.subplots(1, 2, figsize=(15, 6))
    
    # Mahalle bazında ortalama r_NDVI ve r_NDBI
    mahalle_avg = shap_df.groupby("mahalle_name")[["r_ndvi", "r_ndbi"]].mean().reset_index()
    m_names = mahalle_avg["mahalle_name"].tolist()
    r_ndvi_vals = mahalle_avg["r_ndvi"].tolist()
    r_ndbi_vals = mahalle_avg["r_ndbi"].tolist()
    
    x_m = np.arange(len(m_names))
    axes[0].bar(x_m, r_ndvi_vals, 0.4, label='r_NDVI (Bitki Örtüsü Payı)', color='#27ae60')
    axes[0].bar(x_m, r_ndbi_vals, 0.4, bottom=r_ndvi_vals, label='r_NDBI (Yapılaşma Payı)', color='#d35400')
    axes[0].set_title('Mahalle Bazında Pozitif Yüzey Katkı Oranları (r_NDVI & r_NDBI)', fontsize=12, fontweight='bold')
    axes[0].set_xticks(x_m)
    axes[0].set_xticklabels(m_names, rotation=20)
    axes[0].set_ylabel('Göreli Pay Oranı (0.0 - 1.0)')
    axes[0].set_ylim(0, 1.05)
    axes[0].legend(loc='upper right')
    axes[0].grid(True, linestyle='--', alpha=0.5)

    # SHAP Feature Importance (Tüm özelliklerin mutlak ortalaması)
    shap_cols = [c for c in shap_df.columns if c.startswith("shap_")]
    mean_abs_shap = shap_df[shap_cols].abs().mean().sort_values(ascending=True)
    clean_labels = [c.replace("shap_", "") for c in mean_abs_shap.index]
    
    axes[1].barh(clean_labels, mean_abs_shap.values, color='#34495e')
    axes[1].set_title('Özelliklerin Ortalama Mutlak SHAP Etkisi (|SHAP|)', fontsize=12, fontweight='bold')
    axes[1].set_xlabel('Ortalama Mutlak Sıcaklık Etkisi (°C)')
    axes[1].grid(True, linestyle='--', alpha=0.5)

    plt.tight_layout()
    chart2_path = os.path.join(output_dir, "shap_surface_diagnosis.png")
    plt.savefig(chart2_path, dpi=300)
    plt.close()
    print(f"[GRAFİK] SHAP yüzey teşhis grafiği kaydedildi: {chart2_path}")

    return [chart1_path, chart2_path]
