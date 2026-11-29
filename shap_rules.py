"""
MODÜL 4: Yerel SHAP Analizi ve Açıklanabilir Müdahale Kural Motoru (EcoPulse Ankara Pilotu)

Bu betik:
  1. XGBoost modelini eğitir ve shap.TreeExplainer ile yerel SHAP değerlerini hesaplar.
  2. shap_values çıktısının tipini (liste, 2B dizi, 3B dizi) kontrol eder ve doğrular.
  3. Her hücre için yerel pozitif katkıları (pos_ndvi, pos_ndbi) ve göreli oranları (r_NDVI, r_NDBI) türetir:
       pos_ndvi = max(0, phi_NDVI)
       pos_ndbi = max(0, phi_NDBI)
       r_NDVI = pos_ndvi / (pos_ndvi + pos_ndbi), payda sıfırsa 0
       r_NDBI = pos_ndbi / (pos_ndvi + pos_ndbi), payda sıfırsa 0
  4. Kural tablosu:
       - Her iki phi de <= 0 -> "Bölgesel ısı dalgası / acil durum uyarısı"
       - r_NDVI >= 0.60 -> "Ağaçlandırma veya küçük park"
       - r_NDBI >= 0.60 -> "Serin çatı veya serin yüzey kaplaması"
       - Diğer -> "Karma paket"
  5. Her öneriye zorunlu etiketi ekler:
       "Ön değerlendirme — nedensel etki iddiası değildir; kesin uygulama için saha etüdü gereklidir."
  6. Bilimsel dil kuralı:
       Yasak ifadeler ("kaynaklanmaktadır", "neden olmaktadır", "%X derece düşürür", "baskın etkendir")
       kesinlikle kullanılmamış; "ile ilişkilidir" ve "katkısı yüksektir" ifadeleri kullanılmıştır.
  7. Çıktı: hücre bazlı tablo (hücre_id, r_NDVI, r_NDBI, müdahale, açıklama, etiket).
"""

import pandas as pd
import numpy as np
import xgboost as xgb
import shap


# ==============================================================================
# 1. SHAP DİZİ TİPİ VE BOYUT KONTROLÜ
# ==============================================================================
def inspect_and_extract_shap_matrix(shap_output):
    """
    shap_values çıktısının tipini (liste mi, 2B dizi mi, 3B dizi mi) denetler
    ve (n_samples, n_features) boyutunda standart 2B numpy dizisine indeksler.
    """
    print("\n" + "="*80)
    print("SHAP ÇIKTI TİPİ VE BOYUT DENETİMİ:")
    
    # 1. shap.Explanation nesnesi kontrolü
    if hasattr(shap_output, "values"):
        print("  -> shap_output bir 'shap.Explanation' nesnesi olarak tespit edildi.")
        arr = np.array(shap_output.values)
    # 2. Liste kontrolü
    elif isinstance(shap_output, list):
        print(f"  -> shap_output bir 'list' döndü (liste uzunluğu: {len(shap_output)}).")
        print("  -> Regresyon/tekil sınıf için ilk liste elemanı (arr[0]) indeksleniyor.")
        arr = np.array(shap_output[0])
    # 3. Dizi kontrolü
    elif isinstance(shap_output, np.ndarray):
        print(f"  -> shap_output doğrudan 'numpy.ndarray' döndü.")
        arr = shap_output
    else:
        arr = np.array(shap_output)
        
    print(f"  -> Ham SHAP dizi boyutu: {arr.ndim}B | Şekil: {arr.shape}")
    
    # 4. 3B Dizi İndeksleme
    if arr.ndim == 3:
        print("  -> [3B İndeksleme]: Dizi 3 boyutlu (n_samples, n_features, n_outputs).")
        print("     Hedef sıcaklık boyutu (0. indeks) seçilerek 2B matrise indirgeniyor.")
        arr_2d = arr[:, :, 0]
    # 5. 2B Dizi İndeksleme
    elif arr.ndim == 2:
        print("  -> [2B İndeksleme]: Dizi beklenen standart 2 boyutlu yapıda (n_samples, n_features).")
        arr_2d = arr
    else:
        raise ValueError(f"HATA: Beklenmeyen SHAP boyutu tespit edildi: {arr.ndim}B")
        
    print(f"  => Nihai Analiz Matrisi Şekli: {arr_2d.shape} (Hücre: {arr_2d.shape[0]}, Öznitelik: {arr_2d.shape[1]})")
    print("="*80)
    
    return arr_2d


# ==============================================================================
# 2. MODEL EĞİTİMİ VE YEREL SHAP HESAPLAMA
# ==============================================================================
def train_model_and_compute_shap(csv_path="landsat_real_lst_100m_processed.csv"):
    df = pd.read_csv(csv_path)
    
    feature_cols = ['ndvi_100m', 'ndbi_100m', 'era5_t2m_c', 'era5_rh_pct', 'era5_wind_speed_ms', 'era5_ssrd_wm2']
    target_col = 'lst_celsius'
    
    X = df[feature_cols]
    y = df[target_col]
    
    print("\n=> XGBoost Regressor eğitiliyor (n_estimators=150, max_depth=6, lr=0.08)...")
    model = xgb.XGBRegressor(
        n_estimators=150,
        max_depth=6,
        learning_rate=0.08,
        random_state=42,
        n_jobs=-1
    )
    model.fit(X, y)
    print("=> Model eğitimi başarıyla tamamlandı.")
    
    # 2.576 hücrenin yaz dönemi ortalama göstergeleri:
    cell_summary = df.groupby('cell_id').agg({
        'mahalle_name': 'first',
        'ndvi_100m': 'mean',
        'ndbi_100m': 'mean',
        'era5_t2m_c': 'mean',
        'era5_rh_pct': 'mean',
        'era5_wind_speed_ms': 'mean',
        'era5_ssrd_wm2': 'mean',
        'lst_celsius': 'mean'
    }).reset_index()
    
    X_cells = cell_summary[feature_cols]
    
    print("=> shap.TreeExplainer başlatılıyor ve 2.576 hücre için yerel SHAP değerleri hesaplanıyor...")
    explainer = shap.TreeExplainer(model)
    raw_shap_values = explainer.shap_values(X_cells)
    
    # Boyut ve tip denetimi:
    shap_matrix = inspect_and_extract_shap_matrix(raw_shap_values)
    
    return cell_summary, feature_cols, shap_matrix


# ==============================================================================
# 3. KURAL TABLOSU VE MÜDAHALE ÖNERİ MOTORU
# ==============================================================================
def apply_intervention_rules(cell_summary, feature_cols, shap_matrix):
    """
    Yerel pozitif SHAP katkılarını ve oranları hesaplar.
    Tasarım raporu kural motorunu ve zorunlu dürüstlük standartlarını uygular.
    """
    ndvi_idx = feature_cols.index('ndvi_100m')
    ndbi_idx = feature_cols.index('ndbi_100m')
    
    phi_ndvi = shap_matrix[:, ndvi_idx]
    phi_ndbi = shap_matrix[:, ndbi_idx]
    
    # Zorunlu Etiket Metni:
    ZORUNLU_ETIKET = "Ön değerlendirme — nedensel etki iddiası değildir; kesin uygulama için saha etüdü gereklidir."
    
    records = []
    
    for i in range(len(cell_summary)):
        cid = cell_summary.loc[i, 'cell_id']
        m_name = cell_summary.loc[i, 'mahalle_name']
        v_phi = phi_ndvi[i]
        b_phi = phi_ndbi[i]
        
        # 1. Pozitif Katkılar
        pos_ndvi = max(0.0, float(v_phi))
        pos_ndbi = max(0.0, float(b_phi))
        denom = pos_ndvi + pos_ndbi
        
        # 2. Göreli Oranlar (Payda sıfırsa 0)
        if denom > 0.0:
            r_ndvi = pos_ndvi / denom
            r_ndbi = pos_ndbi / denom
        else:
            r_ndvi = 0.0
            r_ndbi = 0.0
            
        # 3. Kural Tablosu ve Yasaklı İfade Denetimi:
        # Yasak ifadeler: "kaynaklanmaktadır", "neden olmaktadır", "%X derece düşürür", "baskın etkendir".
        # İzinli ifadeler: "ile ilişkilidir", "katkısı yüksektir".
        if v_phi <= 0.0 and b_phi <= 0.0:
            mudahale = "Bölgesel ısı dalgası / acil durum uyarısı"
            aciklama = (
                "Yerel yapılı yüzey ve vejetasyon göstergelerinin pozitif termal katkısı tespit edilmemiştir; "
                "ölçülen yüzey sıcaklığı örüntüsü bölgesel makro-meteorolojik ısı dalgası koşulları ile ilişkilidir."
            )
        elif r_ndvi >= 0.60:
            mudahale = "Ağaçlandırma veya küçük park"
            aciklama = (
                f"Model tahmininde bitki örtüsü yoksunluğunun pozitif termal katkısı yüksektir (r_NDVI: %{r_ndvi*100:.1f}); "
                "yüzey sıcaklığı vejetasyon eksikliği ile ilişkilidir."
            )
        elif r_ndbi >= 0.60:
            mudahale = "Serin çatı veya serin yüzey kaplaması"
            aciklama = (
                f"Model tahmininde yapılı geçirimsiz yüzey kütlesinin pozitif termal katkısı yüksektir (r_NDBI: %{r_ndbi*100:.1f}); "
                "yüzey sıcaklığı yüksek yapı yoğunluğu ile ilişkilidir."
            )
        else:
            mudahale = "Karma paket"
            aciklama = (
                f"Hem yapılı çevre kütlesinin (r_NDBI: %{r_ndbi*100:.1f}) hem de bitki örtüsü eksikliğinin (r_NDVI: %{r_ndvi*100:.1f}) "
                "termal katkısı dengelidir; çok bileşenli soğutma müdahalesi ile ilişkilidir."
            )
            
        records.append({
            "hücre_id": cid,
            "mahalle_name": m_name,
            "phi_NDVI": round(v_phi, 4),
            "phi_NDBI": round(b_phi, 4),
            "r_NDVI": round(r_ndvi, 4),
            "r_NDBI": round(r_ndbi, 4),
            "müdahale": mudahale,
            "açıklama": aciklama,
            "etiket": ZORUNLU_ETIKET
        })
        
    result_df = pd.DataFrame(records)
    return result_df


# ==============================================================================
# 4. SONUÇ RAPORLAMA VE ÇIKTI DOSYASI
# ==============================================================================
def main():
    print("=== ECOPULSE SHAP MÜDAHALE KURAL MOTORU BAŞLATILIYOR ===")
    
    cell_summary, feature_cols, shap_matrix = train_model_and_compute_shap("landsat_real_lst_100m_processed.csv")
    rules_df = apply_intervention_rules(cell_summary, feature_cols, shap_matrix)
    
    # İstatistiksel Özet
    print("\n" + "="*80)
    print(f"MÜDAHALE DAĞILIMI ÖZETİ ({len(rules_df):,} HÜCRE):")
    print("="*80)
    summary_counts = rules_df['müdahale'].value_counts()
    for mud, count in summary_counts.items():
        pct = (count / len(rules_df)) * 100.0
        print(f"  - {mud:<45}: {count:5d} hücre (%{pct:5.2f})")
        
    print("\n" + "="*80)
    print("MAHALLE BAZINDA MÜDAHALE DAĞILIMI:")
    print("="*80)
    pivot = pd.crosstab(rules_df['mahalle_name'], rules_df['müdahale'])
    print(pivot.to_string())
    
    # Örnek Çıktı Tablosu:
    print("\n" + "="*80)
    print("ÖRNEK ÇIKTI TABLOSU (HER KURAL TİPİNDEN BİRER HÜCRE):")
    print("="*80)
    sample_rows = rules_df.groupby('müdahale').first().reset_index()
    cols_to_print = ['hücre_id', 'r_NDVI', 'r_NDBI', 'müdahale', 'açıklama']
    print(sample_rows[cols_to_print].to_string(index=False))
    
    # CSV Dışa Aktarımı:
    output_csv = "shap_intervention_rules.csv"
    export_cols = ['hücre_id', 'r_NDVI', 'r_NDBI', 'müdahale', 'açıklama', 'etiket']
    rules_df[export_cols].to_csv(output_csv, index=False, encoding='utf-8')
    print(f"\n=> Hücre bazlı müdahale tablosu başarıyla kaydedildi: {output_csv} ({len(rules_df):,} hücre).")
    print("=== İŞLEM BAŞARIYLA TAMAMLANDI ===")


if __name__ == "__main__":
    main()
