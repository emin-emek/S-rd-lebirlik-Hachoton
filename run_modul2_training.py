"""
EcoPulse Modül 2: Giriş ve Çalıştırma Betiği
Görev 1 (Veri Sızıntısız Bölme) ve Görev 2 (Sensörler Arası ML Eğitimi)
"""
import sys
import os
import pandas as pd

# Proje ana dizinini Python yoluna ekle
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src.config import Modul2Config
from src.trainer import InterSensorMLTrainer

def main():
    print("="*75)
    print(" EcoPulse - 2. Kişi (Modül 2: Yapay Zekâ, Keskinleştirme & SHAP)")
    print(" Görev 1 & Görev 2: Veri Sızıntısız Doğrulama ve Sensörler Arası ML Eğitimi")
    print("="*75)
    
    config = Modul2Config()
    trainer = InterSensorMLTrainer(config)
    report = trainer.execute_all()
    
    # Konsol Tablosu Yazdırma
    print("\n" + "#"*75)
    print(" ÖZET KARŞILAŞTIRMA TABLOSU")
    print("#"*75)
    
    print("\n--- [DÜZENEK 1] GİZLİ GÜN TESTİ (TEMPORAL HOLDOUT: 3 YAZ TARİHİ) ---")
    temp_df = pd.DataFrame(report["temporal_holdout_evaluation"]["metrics"]).T
    cols_order = ["MAE", "RMSE", "R2", "MAE_Reduction_%", "RMSE_Reduction_%", "Meets_Target_15_20%"]
    print(temp_df[cols_order].to_string())
    
    print("\n--- [DÜZENEK 2] COĞRAFİ BLOK DOĞRULAMASI (SPATIAL BLOCK CV ORTALAMASI) ---")
    spat_df = pd.DataFrame(report["spatial_block_evaluation"]["average_metrics"]).T
    print(spat_df[cols_order].to_string())
    
    print("\n" + "="*75)
    print(f" Rapor dosyası: {os.path.join(config.output_dir, 'modul2_step1_metrics.json')}")
    print("="*75)

if __name__ == "__main__":
    main()
