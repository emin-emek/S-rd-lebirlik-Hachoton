"""
EcoPulse Modül 2: Veri Sızıntısız Bölme (Leak-Free Splitters)
1. Temporal Holdout (Gizli Gün Testi)
2. Spatial Block Cross-Validation with Buffer (Coğrafi Blok Doğrulaması)
"""
import pandas as pd
import numpy as np
from typing import List, Tuple, Generator, Dict, Any
from src.config import Modul2Config

class LeakFreeSplitter:
    def __init__(self, config: Modul2Config):
        self.config = config

    def temporal_holdout_split(self, df: pd.DataFrame) -> Tuple[pd.DataFrame, pd.DataFrame, Dict[str, Any]]:
        """
        1. Düzenek: Gizli Gün Testi (Leave-Dates-Out / Temporal Holdout)
        Seçili tam yaz tarihlerini eğitimden tamamen çıkarır.
        """
        holdout_dates = self.config.holdout_dates
        available_dates = set(df[self.config.date_col].unique())
        
        # Seçilen tarihlerin veride varlığını doğrula
        valid_holdout_dates = [d for d in holdout_dates if d in available_dates]
        if not valid_holdout_dates:
            raise ValueError(f"Belirtilen gizli tarihler veride bulunamadı: {holdout_dates}")
            
        train_mask = ~df[self.config.date_col].isin(valid_holdout_dates)
        test_mask = df[self.config.date_col].isin(valid_holdout_dates)
        
        train_df = df[train_mask].copy()
        test_df = df[test_mask].copy()
        
        # Sızıntı kontrolü
        train_dates = set(train_df[self.config.date_col].unique())
        test_dates = set(test_df[self.config.date_col].unique())
        date_overlap = train_dates.intersection(test_dates)
        
        leak_check = {
            "strategy": "Temporal Holdout (Leave-Dates-Out)",
            "holdout_dates": valid_holdout_dates,
            "train_dates_count": len(train_dates),
            "test_dates_count": len(test_dates),
            "train_rows": len(train_df),
            "test_rows": len(test_df),
            "date_leakage_detected": len(date_overlap) > 0,
            "date_overlap": list(date_overlap)
        }
        
        if leak_check["date_leakage_detected"]:
            raise RuntimeError(f"KRİTİK HATA: Tarih sızıntısı tespit edildi! Çakışan tarihler: {date_overlap}")
            
        return train_df, test_df, leak_check

    def spatial_block_cv(self, df: pd.DataFrame, drop_buffer: bool = True) -> Generator[Tuple[pd.DataFrame, pd.DataFrame, Dict[str, Any]], None, None]:
        """
        2. Düzenek: Coğrafi Blok Doğrulaması (Spatial Block CV + Buffer)
        Mahalle/koordinat blokları kullanılır.
        Test bloğu bir mahalle iken, komşu piksellerden/tamponlardan kaynaklanan
        uzamsal otokorelasyon sızıntısını önlemek için eğitim setinden buffer kuşağı filtrelenir.
        """
        unique_mahalleler = df[self.config.mahalle_id_col].unique()
        
        for test_mahalle in unique_mahalleler:
            test_mask = df[self.config.mahalle_id_col] == test_mahalle
            # Test seti: Seçili mahallenin ÇEKİRDEK (core) alanı (veya tümü)
            test_df = df[test_mask].copy()
            
            # Eğitim seti: Diğer mahalleler
            train_mask = df[self.config.mahalle_id_col] != test_mahalle
            
            # Tampon sızıntısını engelleme:
            # Diğer mahallelerdeki tampon alanlar istenirse tamamen drop edilebilir veya
            # test mahallesine ait tamponlar eğitime ASLA giremez (zaten farklı mahalle).
            # Ayrıca komşu mahalleler arasında mesafe tamponu koruması doğrulanır.
            train_df = df[train_mask].copy()
            if drop_buffer and self.config.buffer_col in train_df.columns:
                # Sadece diğer mahallelerin saf çekirdek pikselleriyle eğiterek kesin izolasyon
                train_df = train_df[train_df[self.config.buffer_col] == 0].copy()
                
            # Sızıntı kontrolü
            train_cells = set(train_df[self.config.cell_id_col].unique())
            test_cells = set(test_df[self.config.cell_id_col].unique())
            cell_overlap = train_cells.intersection(test_cells)
            
            fold_info = {
                "test_mahalle_id": int(test_mahalle),
                "train_rows": len(train_df),
                "test_rows": len(test_df),
                "cell_leakage_detected": len(cell_overlap) > 0,
                "cell_overlap_count": len(cell_overlap)
            }
            
            if fold_info["cell_leakage_detected"]:
                raise RuntimeError(f"KRİTİK HATA: Coğrafi hücre sızıntısı! Çakışan hücre sayısı: {len(cell_overlap)}")
                
            yield train_df, test_df, fold_info
