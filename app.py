import streamlit as st
import pandas as pd
import re
import plotly.express as px
from thefuzz import process, fuzz

# --- KONFIGURASI HALAMAN ---
st.set_page_config(page_title="Dashboard Supervisi Cuti Bersama 2.0", layout="wide")
st.title("🏥 Dashboard Supervisi Cuti Bersama & Libur Nasional v2.0")

# =====================================================================
# FUNGSI EKSTRAK ANGKA PATEN (TIDAK DIUBAH SAMA SEKALI)
# =====================================================================
def extract_patients(text):
    if pd.isna(text) or str(text).strip() in ['-', '', '0']:
        return 0, 0, 0, 0
        
    text = str(text).lower()
    if any(w in text for w in ['nihil', 'kosong', 'belum ada']):
        return 0, 0, 0, 0
        
    # Pre-cleaning: Bersihkan noise agar angka tidak salah tangkap
    text = text.replace('tidak ada', '0').replace('-', '0')
    text = text.replace(':', ' ').replace('=', ' ') # Standarisasi pemisah
    text = text.replace('(', ' ').replace(')', ' ') # Hilangkan kurung
    text = text.replace(',', ' ')
    text = re.sub(r'\b14[.:]00\b|\b12[.:]00\b', '', text) # Hapus format jam
    text = re.sub(r'pihak ke[- ]?3', 'lainlain', text)    # Amankan angka 3 di "pihak ke 3"
    text = re.sub(r'\b(?:lt|lantai|lat|lt\.)\s*\d+\b', '', text) # Hapus nomor lantai
    text = re.sub(r'\b(?:icu|picu|nicu|hcu|vk|rawat kebidanan|kebidanan)\s*\d+\b', '', text) # Hapus rincian ruang
    
    # Standarisasi format awalan
    text = re.sub(r'\b(?:pasien|orang|jiwa)\s+(bpjs|umum|lainlain)\b', r'\1', text)

    # Mapping ke 3 variabel utama: bpjs, umum, lainlain
    text = re.sub(r'bpjs\s*on\s*process', 'lainlain', text)
    text = re.sub(r'bpjs\s*ketenagakerjaan', 'lainlain', text)
    text = re.sub(r'bpjs\s*tk', 'lainlain', text)
    text = re.sub(r'brs|prognas|asuransi|kjs|jaminan|jamkesda|covid', 'lainlain', text)
    text = re.sub(r'jaminan bpjs', 'bpjs', text)
    text = re.sub(r'non\s*bpjs', 'umum', text)
    text = re.sub(r'lainnya|lain-lain|lain', 'lainlain', text)
    
    bpjs = umum = lain = td = 0
    
    # STRATEGI CERDAS: Split berbasis keyword dan baca Kanan/Kiri
    parts = re.split(r'\b(bpjs|umum|lainlain)\b', text)
    for i in range(len(parts)):
        if parts[i] in ['bpjs', 'umum', 'lainlain']:
            kw = parts[i]
            
            # 1. Cek angka di KANAN keyword
            right_text = parts[i+1] if i+1 < len(parts) else ""
            # Batasi area baca agar tidak menabrak kalimat "Total" atau titik
            right_clean = re.split(r'\btotal\b|\bjumlah\b|\.', right_text)[0]
            nums_right = re.findall(r'\b\d+\b', right_clean)

            if nums_right:
                val = sum(int(n) for n in nums_right)
                if kw == 'bpjs': bpjs += val
                elif kw == 'umum': umum += val
                elif kw == 'lainlain': lain += val
                # Hapus angka yang sudah dihitung agar tidak terambil lagi
                for n in nums_right:
                    parts[i+1] = re.sub(rf'\b{n}\b', '', parts[i+1], count=1)
            else:
                # 2. Jika KANAN kosong, Cek angka di KIRI keyword (Cth: "32 Jaminan BPJS")
                left_text = parts[i-1] if i-1 >= 0 else ""
                nums_left = re.findall(r'\b\d+\b', left_text)
                if nums_left:
                    val = int(nums_left[-1]) # Ambil angka terdekat (paling kanan)
                    if kw == 'bpjs': bpjs += val
                    elif kw == 'umum': umum += val
                    elif kw == 'lainlain': lain += val
                    parts[i-1] = re.sub(rf'\b{val}\b', '', parts[i-1], count=1)

    # STRATEGI FALLBACK: (Jika tidak ada keyword sama sekali, Cth: "26 Pasien")
    if bpjs == 0 and umum == 0 and lain == 0:
        spec_match = re.search(r'\b(?:pasien rawat inap|pasien igd|pasien rajal|pasien rujukan|ranap|rajal|igd)\D*?(\d+)', text)
        if spec_match:
            td = int(spec_match.group(1))
        else:
            nums = re.findall(r'\b\d+\b', text)
            if nums:
                td = int(nums[0])
                
    return bpjs, umum, lain, td

# =====================================================================
# MESIN KHUSUS RUJUKAN & ICD-X PATEN (TIDAK DIUBAH SAMA SEKALI)
# =====================================================================
def extract_rujukan_complex(jumlah_val, kasus_val):
    # --- SYARAT TAMBAHAN: JIKA MASIH RENCANA, ANGGAP 0 ---
    teks_gabungan = f"{str(jumlah_val)} {str(kasus_val)}".lower()
    if "rencana rujuk" in teks_gabungan or "rencana dirujuk" in teks_gabungan:
        return 0, 0, 0, 0

    # 1. Prioritas Pertama: Ambil angka dari kolom "Jumlah Rujukan"
    b, u, l, t = extract_patients(jumlah_val)
    total_jumlah = b + u + l + t
    
    # 2. Prioritas Kedua: Jika jumlah 0 tapi kolom "Kasus" terisi
    if total_jumlah == 0:
        if pd.notna(kasus_val) and str(kasus_val).strip().lower() not in ['-', '', '0', 'nihil', 'kosong', 'tidak ada']:
            kasus_text = str(kasus_val).strip()
            
            # Coba cari apakah petugas menulis angka BPJS/Umum di kolom kasus
            b2, u2, l2, t2 = extract_patients(kasus_text)
            if (b2 + u2 + l2 + t2) > 0:
                return b2, u2, l2, t2
                
            # Jika tidak ada angka spesifik, hitung manual dari pemisah kasus
            numbered_items = re.findall(r'\b[1-9][\.\)]\s*', kasus_text)
            if numbered_items:
                t = len(numbered_items)
            elif '\n' in kasus_text:
                lines = [line for line in kasus_text.split('\n') if line.strip()]
                t = len(lines)
            elif ',' in kasus_text:
                items = [item for item in kasus_text.split(',') if item.strip()]
                t = len(items)
            else:
                t = 1 # Jika ada teks kasus tapi tanpa pemisah, hitung minimal 1 rujukan
                
    return b, u, l, t

def parse_multiple_cases(text):
    if pd.isna(text): return []
    text = str(text).strip()
    if text.lower() in ['-', '', '0', 'nihil', 'kosong', 'tidak ada', 'belum ada']: 
        return []
    
    # 1. Cek pemisah Nomor Urut (Contoh: "1. DBD 2. Typus")
    if re.search(r'\b[1-9][\.\)]\s+', text):
        parts = re.split(r'\b[1-9][\.\)]\s+', text)
        return [p.strip() for p in parts if p.strip()]
    
    # 2. Cek pemisah Enter (Garis Baru)
    if '\n' in text:
        return [p.strip() for p in text.split('\n') if p.strip()]
        
    # 3. Cek pemisah Koma
    if ',' in text:
        return [p.strip() for p in text.split(',') if p.strip()]
        
    # Default: Kembalikan 1 kasus utuh
    return [text]

def translate_icd(diagnosa, df_kamus):
    if pd.isna(diagnosa) or str(diagnosa).strip() in ['-', '']:
        return "Tidak Ada Data", "Tidak Ada Data"
        
    text = str(diagnosa).strip().upper()
    
    # Deteksi ICD Baku (Huruf + 2 Angka + Opsional Desimal Titik) - Ambil kode yang pertama
    icd_matches = re.findall(r'\b[A-Z]\d{2}(?:\.\d{1,2})?\b', text)
    
    if icd_matches:
        kode = icd_matches[0] # Ambil yang paling awal (contoh P20/B24 -> Ambil P20)
        match_kode = df_kamus[df_kamus['no_daftar_terperinci'].astype(str).str.contains(kode, case=False, na=False, regex=False)]
        if not match_kode.empty:
            return match_kode.iloc[0]['jenis_golongan_penyakit'], match_kode.iloc[0]['Kelompok_Penyakit']
    
    # Fallback: Bersihkan dari separator (slash, enter, dll) lalu Fuzzy Match
    clean_text = re.split(r'[/,\n]', text)[0].strip()
    clean_text = re.sub(r'^\d+[\.\)]\s*', '', clean_text) # Hapus nomor urut di awal misal "1. "
    
    match_kode = df_kamus[df_kamus['no_daftar_terperinci'].astype(str).str.contains(clean_text, case=False, na=False, regex=False)]
    if not match_kode.empty:
        return match_kode.iloc[0]['jenis_golongan_penyakit'], match_kode.iloc[0]['Kelompok_Penyakit']
    
    daftar_penyakit = df_kamus['jenis_golongan_penyakit'].dropna().tolist()
    best_match = process.extractOne(clean_text, daftar_penyakit)
    
    if best_match and best_match[1] > 80: 
        row = df_kamus[df_kamus['jenis_golongan_penyakit'] == best_match[0]].iloc[0]
        return row['jenis_golongan_penyakit'], row['Kelompok_Penyakit']
        
    return clean_text, "Belum Terklasifikasi"

def extract_single_number(text):
    if pd.isna(text) or str(text).strip() == '-' or str(text).strip() == '':
        return 0
    if any(w in str(text).lower() for w in ['nihil', 'kosong', 'tidak ada']):
        return 0
    match = re.search(r'(\d+)', str(text))
    return int(match.group(1)) if match else 0

def get_col(df, keyword):
    for col in df.columns:
        if keyword.lower() in col.lower():
            return col
    return None

# 🧽 MESIN CUCI TEKS
def normalize_faskes_name(name):
    if pd.isna(name): return ""
    norm = str(name).strip().upper()
    norm = norm.replace("RS UMUM DAERAH", "RSUD").replace("RS KHUSUS DAERAH", "RSKD").replace("PUSKESMAS PEMBANTU", "PUSTU").replace("TERMINAL TERPADU ", "TERMINAL ") 
    norm = norm.replace("TERMINAL ANGKE", "TERMINAL MUARA ANGKE").replace("PELABUHAN ANGKE", "PELABUHAN MUARA ANGKE")
    norm = norm.replace("TG.", "TANJUNG").replace("TG ", "TANJUNG ").replace("PRIUK", "PRIOK")
    norm = norm.replace("KP.", "KAMPUNG").replace("KP ", "KAMPUNG ")
    norm = norm.replace("PULOGEBANG", "PULO GEBANG").replace("TAMANSARI", "TAMAN SARI").replace("JATIPADANG", "JATI PADANG")
    return norm.strip()

# ✂️ PENGEKSTRAK NAMA INTI
def clean_prefix(name):
    prefixes = ["TERMINAL ", "STASIUN ", "PELABUHAN ", "RSUD ", "RSKD ", "PUSKESMAS ", "PUSTU ", "PKM "]
    res = name
    for p in prefixes:
        if res.startswith(p):
            res = res[len(p):].strip()
            break 
    return res

# 🧠 OTAK PENCOCOKAN
def get_best_match(reported_name, guidance_list):
    if pd.isna(reported_name) or str(reported_name).strip() == '': return reported_name
    rep_str = str(reported_name).strip()
    rep_norm = normalize_faskes_name(rep_str)
    rep_clean = clean_prefix(rep_norm) 
    
    for g in guidance_list:
        if pd.isna(g): continue
        if rep_norm == normalize_faskes_name(g): return str(g).strip()
    for g in guidance_list:
        if pd.isna(g): continue
        if rep_clean == clean_prefix(normalize_faskes_name(g)): return str(g).strip()
            
    guidance_mapping = {}
    for g in guidance_list:
        if pd.isna(g): continue
        g_str = str(g).strip()
        guidance_mapping[clean_prefix(normalize_faskes_name(g_str))] = g_str
        
    if guidance_mapping:
        best_match = process.extractOne(rep_clean, list(guidance_mapping.keys()), scorer=fuzz.ratio)
        if best_match and best_match[1] >= 85: return guidance_mapping[best_match[0]]
    return rep_str 

def get_belum_lapor(guidance_list, standardized_reported_list):
    if not guidance_list: return pd.DataFrame()
    reported_set = set([str(x).strip() for x in standardized_reported_list if pd.notna(x)])
    belum = [{'Nama Faskes/Pos (Guidance)': str(g).strip()} for g in guidance_list if pd.notna(g) and str(g).strip() not in reported_set]
    df_belum = pd.DataFrame(belum)
    if not df_belum.empty: df_belum.index = range(1, len(df_belum) + 1)
    return df_belum

# --- FUNGSI BARU: PENGECEKAN ABSENSI HARIAN (BELUM LAPOR) ---
def get_belum_lapor_harian(df_lap, guidance_list, start_d, end_d, col_tanggal):
    if not guidance_list: return pd.DataFrame()
    guidance_clean = [str(g).strip() for g in guidance_list if pd.notna(g)]
    
    if col_tanggal and start_d and end_d:
        date_range = pd.date_range(start=start_d, end=end_d).date
        reported_set = set()
        
        if not df_lap.empty and col_tanggal in df_lap.columns:
            for _, row in df_lap.iterrows():
                if pd.notna(row[col_tanggal]) and pd.notna(row['Nama_Standard']):
                    reported_set.add((row[col_tanggal].date(), str(row['Nama_Standard']).strip()))
        
        belum = []
        for d in date_range:
            for g in guidance_clean:
                if (d, g) not in reported_set:
                    belum.append({
                        'Tanggal': d.strftime('%d-%m-%Y'), 
                        'Nama Faskes/Pos Kesehatan': g
                    })
    else:
        reported_set = set()
        if not df_lap.empty and 'Nama_Standard' in df_lap.columns:
            reported_set = set([str(x).strip() for x in df_lap['Nama_Standard'] if pd.notna(x)])
        
        belum = [{'Tanggal': '-', 'Nama Faskes/Pos Kesehatan': g} for g in guidance_clean if g not in reported_set]
        
    df_b = pd.DataFrame(belum)
    if not df_b.empty: df_b.index = range(1, len(df_b) + 1)
    return df_b

# --- FUNGSI RENDER SUMMARY ATAS ---
urutan_wilayah = ['Jakarta Pusat', 'Jakarta Utara', 'Jakarta Barat', 'Jakarta Selatan', 'Jakarta Timur', 'Kepulauan Seribu']

def render_top_summary(df_lap, df_guide, col_faskes_guide, nama_kategori, total_pasien, total_rujukan):
    faskes_buka = df_lap['Nama_Standard'].nunique() if not df_lap.empty else 0
    target_wilayah = df_guide.groupby('Wilayah')[col_faskes_guide].nunique().reset_index()
    target_wilayah.rename(columns={col_faskes_guide: f'Jumlah {nama_kategori}'}, inplace=True)

    if not df_lap.empty:
        df_merged = df_lap.drop_duplicates(subset=['Nama_Standard']).merge(
            df_guide[[col_faskes_guide, 'Wilayah']], 
            left_on='Nama_Standard', right_on=col_faskes_guide, how='inner'
        )
        lapor_wilayah = df_merged.groupby('Wilayah')['Nama_Standard'].nunique().reset_index()
        lapor_wilayah.rename(columns={'Nama_Standard': 'Lapor'}, inplace=True)
    else:
        lapor_wilayah = pd.DataFrame(columns=['Wilayah', 'Lapor'])

    df_rekap = target_wilayah.merge(lapor_wilayah, on='Wilayah', how='left').fillna(0)
    df_rekap['Lapor'] = df_rekap['Lapor'].astype(int)
    df_rekap[f'{nama_kategori} belum input'] = df_rekap[f'Jumlah {nama_kategori}'] - df_rekap['Lapor']
    
    df_tabel = df_rekap[['Wilayah', f'Jumlah {nama_kategori}', f'{nama_kategori} belum input']].copy()
    df_tabel['Wilayah'] = pd.Categorical(df_tabel['Wilayah'], categories=urutan_wilayah, ordered=True)
    df_tabel = df_tabel.sort_values('Wilayah').dropna()

    total_row = pd.DataFrame({
        'Wilayah': ['Total'],
        f'Jumlah {nama_kategori}': [df_tabel[f'Jumlah {nama_kategori}'].sum()],
        f'{nama_kategori} belum input': [df_tabel[f'{nama_kategori} belum input'].sum()]
    })
    df_tabel = pd.concat([df_tabel, total_row], ignore_index=True)

    col_m, col_t = st.columns([1, 2])
    with col_m:
        st.info(f"🏥 **{nama_kategori} buka layanan** \n### {faskes_buka}")
        st.success(f"👥 **Total Pasien** \n### {total_pasien}")
        st.warning(f"🔄 **Pasien dirujuk** \n### {total_rujukan}")
    with col_t:
        st.dataframe(df_tabel, use_container_width=True, hide_index=True)
    st.markdown("---")

def box_info(title, df, prefix, icon):
    b = df.get(f'{prefix}_BPJS', pd.Series([0])).sum()
    u = df.get(f'{prefix}_Umum', pd.Series([0])).sum()
    l = df.get(f'{prefix}_Lain', pd.Series([0])).sum()
    t = df.get(f'{prefix}_TD', pd.Series([0])).sum()
    return f"#### {icon} TOTAL {title}: {b+u+l+t}\n\n**BPJS:** {b} | **Umum:** {u} | **Lain:** {l} | **TD:** {t}"

def get_totals_wilayah(df_w, prefix):
    b = df_w.get(f'{prefix}_BPJS', pd.Series([0])).sum()
    u = df_w.get(f'{prefix}_Umum', pd.Series([0])).sum()
    l = df_w.get(f'{prefix}_Lain', pd.Series([0])).sum()
    t = df_w.get(f'{prefix}_TD', pd.Series([0])).sum()
    return b+u+l+t, b, u, l, t

def get_grand_total(df, prefixes):
    tot = 0
    for p in prefixes:
        for s in ['_BPJS', '_Umum', '_Lain', '_TD']:
            if p+s in df.columns: tot += df[p+s].sum()
    return tot

# =====================================================================
# RENDER GRAFIK & TABEL 
# =====================================================================
def render_grafik_tabel(df_data, df_guidance, kategori_nama, col_faskes_laporan, col_faskes_guidance, tab_prefix, x_axis="Wilayah", layout="side-by-side"):
    if df_data.empty or col_faskes_laporan not in df_data.columns: return

    df_map = df_data.merge(df_guidance, left_on=col_faskes_laporan, right_on=col_faskes_guidance, how='left')
    if 'Wilayah' in df_map.columns: df_map['Wilayah'] = df_map['Wilayah'].fillna('Tidak Diketahui')
    else: df_map['Wilayah'] = 'Tidak Diketahui'
    
    bpjs_col, umum_col, lain_col, td_col = f"{kategori_nama}_BPJS", f"{kategori_nama}_Umum", f"{kategori_nama}_Lain", f"{kategori_nama}_TD"
    for col in [bpjs_col, umum_col, lain_col, td_col]:
        if col not in df_map.columns: df_map[col] = 0

    tabel = df_map.groupby(['Wilayah', col_faskes_laporan])[[bpjs_col, umum_col, lain_col, td_col]].sum().reset_index()
    tabel['Total Pasien'] = tabel[bpjs_col] + tabel[umum_col] + tabel[lain_col] + tabel[td_col]
    tabel = tabel.rename(columns={col_faskes_laporan: 'Nama Faskes', bpjs_col: 'BPJS', umum_col: 'Umum', lain_col: 'Lainnya', td_col: 'TD'})
    
    tabel['Wilayah'] = pd.Categorical(tabel['Wilayah'], categories=urutan_wilayah + ['Tidak Diketahui'], ordered=True)
    tabel = tabel.sort_values(['Wilayah', 'Total Pasien'], ascending=[True, False]).reset_index(drop=True)
    tabel.index = tabel.index + 1 
    
    st.markdown(f"#### 📊 {kategori_nama}")
    
    if x_axis == 'Nama Faskes':
        grafik = tabel.groupby(['Wilayah', 'Nama Faskes'])[['BPJS', 'Umum', 'Lainnya', 'TD']].sum().reset_index()
        def get_tipe_trans(nama):
            nama_lower = str(nama).lower()
            if 'stasiun' in nama_lower: return 1
            elif 'pelabuhan' in nama_lower: return 2
            elif 'terminal' in nama_lower: return 3
            return 4
        grafik['Tipe_Urutan'] = grafik['Nama Faskes'].apply(get_tipe_trans)
        grafik = grafik.sort_values(['Wilayah', 'Tipe_Urutan', 'Nama Faskes']).dropna(subset=['Nama Faskes'])
    else:
        grafik = tabel.groupby(x_axis)[['BPJS', 'Umum', 'Lainnya', 'TD']].sum().reset_index()
        
    # KLONING DATA KHUSUS GRAFIK AGAR ANGKA 0 TIDAK DITAMPILKAN (MENCEGAH NUMPUK)
    grafik_plot = grafik.copy()
    for c in ["BPJS", "Umum", "Lainnya", "TD"]:
        grafik_plot[c] = grafik_plot[c].astype(float).replace(0, float('nan'))
            
    fig = px.bar(grafik_plot, x=x_axis, y=["BPJS", "Umum", "Lainnya", "TD"], barmode="group", text_auto=True,
                 title=f"Grafik Pasien {kategori_nama} per {x_axis}", labels={'value':'Jumlah Pasien', 'variable':'Kategori'},
                 color_discrete_sequence=['#2ca02c', '#1f77b4', '#ff7f0e', '#7f7f7f'])
    
    fig.update_layout(xaxis={'categoryorder': 'array', 'categoryarray': grafik[x_axis]})
    fig.update_traces(textposition='outside')
    fig.update_layout(margin=dict(t=50))
    
    if layout == "side-by-side":
        col_chart, col_table = st.columns([6, 4])
        with col_chart:
            st.plotly_chart(fig, use_container_width=True, key=f"chart_{tab_prefix}_{kategori_nama}")
        with col_table:
            st.dataframe(tabel, use_container_width=True, key=f"table_{tab_prefix}_{kategori_nama}")
    else:
        st.plotly_chart(fig, use_container_width=True, key=f"chart_{tab_prefix}_{kategori_nama}")
        st.dataframe(tabel, use_container_width=True, key=f"table_{tab_prefix}_{kategori_nama}")
        
    st.markdown("---")

def get_kecamatan(df_map, default_val='-'):
    col_kec = get_col(df_map, 'Kecamatan')
    if col_kec: return df_map[col_kec].fillna(default_val)
    return default_val

# --- SIDEBAR & MAIN PAGE ---
st.sidebar.header("📁 Upload Data Guidance")
file_rs = st.sidebar.file_uploader("1. Data RSUD/RSKD", type=['xlsx', 'xls'])
file_pkm = st.sidebar.file_uploader("2. Data Puskesmas & Pustu", type=['xlsx', 'xls'])
file_trans = st.sidebar.file_uploader("3. Data Transportasi Publik", type=['xlsx', 'xls'])
file_icd = st.sidebar.file_uploader("4. Kamus ICD X", type=['xlsx', 'xls'])

st.header("📄 Upload Data Laporan (Jawaban Google Form)")
file_laporan = st.file_uploader("Upload File Excel/CSV Jawaban", type=['csv', 'xlsx'])

if file_laporan and file_rs and file_pkm and file_trans and file_icd:
    with st.spinner("Memproses Data..."):
        df_laporan = pd.read_csv(file_laporan) if file_laporan.name.endswith('.csv') else pd.read_excel(file_laporan)
        df_rs = pd.read_excel(file_rs)
        df_pkm = pd.read_excel(file_pkm)
        df_trans = pd.read_excel(file_trans)
        df_icd = pd.read_excel(file_icd)
        
        if 'KOTA/KABUPATEN' in df_pkm.columns: df_pkm = df_pkm.rename(columns={'KOTA/KABUPATEN': 'Wilayah'})
        if 'Kota' in df_pkm.columns: df_pkm = df_pkm.rename(columns={'Kota': 'Wilayah'})
            
        df_pkm_guide = df_pkm[df_pkm['JENIS PUSKESMAS'].astype(str).str.contains('PUSKESMAS', case=False, na=False)].copy() if 'JENIS PUSKESMAS' in df_pkm.columns else df_pkm.copy()
        df_pustu_guide = df_pkm[df_pkm['JENIS PUSKESMAS'].astype(str).str.contains('Pustu|Pembantu', case=False, na=False)].copy() if 'JENIS PUSKESMAS' in df_pkm.columns else pd.DataFrame()

        rs_guidance = df_rs['Nama Fasilitas Layanan Kesehatan'].dropna().tolist() if 'Nama Fasilitas Layanan Kesehatan' in df_rs.columns else []
        pkm_guidance = df_pkm_guide['NAMA PUSKESMAS'].dropna().tolist() if 'NAMA PUSKESMAS' in df_pkm_guide.columns else []
        pustu_guidance = df_pustu_guide['NAMA PUSKESMAS'].dropna().tolist() if 'NAMA PUSKESMAS' in df_pustu_guide.columns else []
        trans_guidance = df_trans['Nama Area Transportasi Publik'].dropna().tolist() if 'Nama Area Transportasi Publik' in df_trans.columns else []

        col_tgl = get_col(df_laporan, 'Tanggal Pelaporan')
        start_date = None
        end_date = None
        
        if col_tgl:
            df_laporan[col_tgl] = pd.to_datetime(df_laporan[col_tgl], errors='coerce')
            st.markdown("---")
            min_date, max_date = df_laporan[col_tgl].min().date(), df_laporan[col_tgl].max().date()
            col_start, col_end = st.columns(2)
            start_date = col_start.date_input("Mulai Tanggal", min_date)
            end_date = col_end.date_input("Sampai Tanggal", max_date)
            mask = (df_laporan[col_tgl].dt.date >= start_date) & (df_laporan[col_tgl].dt.date <= end_date)
            df_filtered = df_laporan.loc[mask].copy()
        else:
            df_filtered = df_laporan.copy()

        col_jenis = get_col(df_filtered, 'Jenis Faskes')
        if col_jenis:
            df_rs_lap = df_filtered[df_filtered[col_jenis].str.contains('RSUD|RSKD', case=False, na=False)].copy()
            df_pkm_lap = df_filtered[df_filtered[col_jenis].str.contains('Puskesmas', case=False, na=False)].copy()
            df_pustu_lap = df_filtered[df_filtered[col_jenis].str.contains('Pustu|Pembantu', case=False, na=False)].copy()
            df_trans_lap = df_filtered[df_filtered[col_jenis].str.contains('Transportasi|Terminal|Stasiun|Pelabuhan', case=False, na=False)].copy()
        else:
            df_rs_lap = df_pkm_lap = df_pustu_lap = df_trans_lap = pd.DataFrame()

        c_nama_rs = get_col(df_rs_lap, 'Nama RSUD/RSKD')
        df_rs_lap['Nama_Standard'] = df_rs_lap[c_nama_rs].apply(lambda x: get_best_match(x, rs_guidance)) if not df_rs_lap.empty and c_nama_rs else None

        c_nama_pkm = get_col(df_pkm_lap, 'Nama Puskesmas')
        df_pkm_lap['Nama_Standard'] = df_pkm_lap[c_nama_pkm].apply(lambda x: get_best_match(x, pkm_guidance)) if not df_pkm_lap.empty and c_nama_pkm else None

        c_nama_pustu = get_col(df_pustu_lap, 'Nama Pustu')
        df_pustu_lap['Nama_Standard'] = df_pustu_lap[c_nama_pustu].apply(lambda x: get_best_match(x, pustu_guidance)) if not df_pustu_lap.empty and c_nama_pustu else None

        c_nama_trans = get_col(df_trans_lap, 'Nama Lokasi Stasiun/Terminal/Pelabuhan') 
        df_trans_lap['Nama_Standard'] = df_trans_lap[c_nama_trans].apply(lambda x: get_best_match(x, trans_guidance)) if not df_trans_lap.empty and c_nama_trans else None

        tab1, tab2, tab3, tab4, tab5, tab6 = st.tabs([
            "1️⃣ Checker Pelaporan", "2️⃣ Rumah Sakit", "3️⃣ Puskesmas", 
            "4️⃣ Pustu", "5️⃣ Transportasi", "6️⃣ Rekap Rujukan"
        ])
        
        # TAB 1: CHECKER PELAPORAN
        with tab1:
            st.subheader("📊 Target vs Realisasi Pelaporan")
            rs_target, pkm_target, pustu_target, trans_target = len(rs_guidance), len(pkm_guidance), len(pustu_guidance), len(trans_guidance)
            
            rs_rep = df_rs_lap['Nama_Standard'].dropna().tolist() if not df_rs_lap.empty else []
            pkm_rep = df_pkm_lap['Nama_Standard'].dropna().tolist() if not df_pkm_lap.empty else []
            pustu_rep = df_pustu_lap['Nama_Standard'].dropna().tolist() if not df_pustu_lap.empty else []
            trans_rep = df_trans_lap['Nama_Standard'].dropna().tolist() if not df_trans_lap.empty else []

            col1, col2, col3, col4 = st.columns(4)
            col1.metric("Rumah Sakit Lapor", f"{df_rs_lap['Nama_Standard'].nunique() if not df_rs_lap.empty else 0} / {rs_target}")
            col2.metric("Puskesmas Lapor", f"{df_pkm_lap['Nama_Standard'].nunique() if not df_pkm_lap.empty else 0} / {pkm_target}")
            col3.metric("Pustu Lapor", f"{df_pustu_lap['Nama_Standard'].nunique() if not df_pustu_lap.empty else 0} / {pustu_target}")
            col4.metric("Area Transportasi", f"{df_trans_lap['Nama_Standard'].nunique() if not df_trans_lap.empty else 0} / {trans_target}")

            st.markdown("---")
            st.subheader("⚠️ Peringatan Duplikasi Data (Input Ganda)")
            def cek_duplikat(df):
                if not df.empty and col_tgl:
                    df['Tgl_Str'] = df[col_tgl].dt.strftime('%d-%m-%Y')
                    dupes = df.groupby(['Tgl_Str', 'Nama_Standard']).size().reset_index(name='Jumlah Input')
                    dupes = dupes[dupes['Jumlah Input'] > 1]
                    if not dupes.empty:
                        dupes.rename(columns={'Nama_Standard': 'Nama Faskes', 'Tgl_Str': 'Tanggal'}, inplace=True)
                        dupes.index = range(1, len(dupes) + 1)
                        return dupes
                return pd.DataFrame()
            
            dupes_rs, dupes_pkm, dupes_pustu, dupes_trans = cek_duplikat(df_rs_lap), cek_duplikat(df_pkm_lap), cek_duplikat(df_pustu_lap), cek_duplikat(df_trans_lap)
            col_dup1, col_dup2 = st.columns(2)
            with col_dup1:
                st.markdown("**🏥 Rumah Sakit**")
                if not dupes_rs.empty: st.dataframe(dupes_rs, use_container_width=True)
                else: st.success("Tidak Ada Data Duplikasi")
                st.markdown("**🏥 Pustu**")
                if not dupes_pustu.empty: st.dataframe(dupes_pustu, use_container_width=True)
                else: st.success("Tidak Ada Data Duplikasi")
            with col_dup2:
                st.markdown("**🏥 Puskesmas**")
                if not dupes_pkm.empty: st.dataframe(dupes_pkm, use_container_width=True)
                else: st.success("Tidak Ada Data Duplikasi")
                st.markdown("**🚌 Area Transportasi Publik**")
                if not dupes_trans.empty: st.dataframe(dupes_trans, use_container_width=True)
                else: st.success("Tidak Ada Data Duplikasi")

            st.markdown("---")
            st.subheader("✅ Daftar Faskes/Pos Kesehatan yang Sudah Lapor")
            
            def get_sudah_lapor(df_lap, df_guide, col_guide):
                if df_lap.empty or 'Nama_Standard' not in df_lap.columns: return pd.DataFrame()
                df_temp = df_lap.copy()
                if col_tgl and col_tgl in df_temp.columns:
                    df_temp['Tanggal'] = df_temp[col_tgl].dt.strftime('%d-%m-%Y')
                else:
                    df_temp['Tanggal'] = '-'
                    
                df_map = df_temp.merge(df_guide, left_on='Nama_Standard', right_on=col_guide, how='left')
                if 'Wilayah' not in df_map.columns: df_map['Wilayah'] = 'Tidak Diketahui'
                else: df_map['Wilayah'] = df_map['Wilayah'].fillna('Tidak Diketahui')
                
                if 'Kecamatan' not in df_map.columns: df_map['Kecamatan'] = '-'
                else: df_map['Kecamatan'] = df_map['Kecamatan'].fillna('-')
                
                res = df_map[['Tanggal', 'Wilayah', 'Kecamatan', 'Nama_Standard']].rename(columns={'Nama_Standard': 'Nama Faskes'})
                res = res.sort_values(['Tanggal', 'Wilayah', 'Kecamatan', 'Nama Faskes']).drop_duplicates()
                res.index = range(1, len(res) + 1)
                return res

            df_sudah_rs = get_sudah_lapor(df_rs_lap, df_rs, 'Nama Fasilitas Layanan Kesehatan')
            df_sudah_pkm = get_sudah_lapor(df_pkm_lap, df_pkm_guide, 'NAMA PUSKESMAS')
            df_sudah_pustu = get_sudah_lapor(df_pustu_lap, df_pustu_guide, 'NAMA PUSKESMAS')
            df_sudah_trans = get_sudah_lapor(df_trans_lap, df_trans, 'Nama Area Transportasi Publik')
            
            col_sudah1, col_sudah2 = st.columns(2)
            with col_sudah1:
                st.markdown("**🏥 Rumah Sakit**")
                if not df_sudah_rs.empty: st.dataframe(df_sudah_rs, use_container_width=True)
                else: st.info("Belum ada pelaporan masuk.")
                
                st.markdown("**🏥 Pustu**")
                if not df_sudah_pustu.empty: st.dataframe(df_sudah_pustu, use_container_width=True)
                else: st.info("Belum ada pelaporan masuk.")
                
            with col_sudah2:
                st.markdown("**🏥 Puskesmas**")
                if not df_sudah_pkm.empty: st.dataframe(df_sudah_pkm, use_container_width=True)
                else: st.info("Belum ada pelaporan masuk.")
                
                st.markdown("**🚌 Area Transportasi Publik**")
                if not df_sudah_trans.empty: st.dataframe(df_sudah_trans, use_container_width=True)
                else: st.info("Belum ada pelaporan masuk.")

            st.markdown("---")
            st.subheader("📝 Daftar Faskes/Pos Kesehatan yang Belum Lapor")
            df_belum_rs = get_belum_lapor_harian(df_rs_lap, rs_guidance, start_date, end_date, col_tgl)
            df_belum_pkm = get_belum_lapor_harian(df_pkm_lap, pkm_guidance, start_date, end_date, col_tgl)
            df_belum_pustu = get_belum_lapor_harian(df_pustu_lap, pustu_guidance, start_date, end_date, col_tgl)
            df_belum_trans = get_belum_lapor_harian(df_trans_lap, trans_guidance, start_date, end_date, col_tgl)
            
            col_bel1, col_bel2 = st.columns(2)
            with col_bel1:
                st.markdown("**🏥 Rumah Sakit**")
                if not df_belum_rs.empty: st.dataframe(df_belum_rs, use_container_width=True)
                else: st.success("Seluruh Rumah Sakit sudah melapor lengkap setiap hari.")
                st.markdown("**🏥 Pustu**")
                if not df_belum_pustu.empty: st.dataframe(df_belum_pustu, use_container_width=True)
                else: st.success("Seluruh Pustu sudah melapor lengkap setiap hari.")
            with col_bel2:
                st.markdown("**🏥 Puskesmas**")
                if not df_belum_pkm.empty: st.dataframe(df_belum_pkm, use_container_width=True)
                else: st.success("Seluruh Puskesmas sudah melapor lengkap setiap hari.")
                st.markdown("**🚌 Area Transportasi Publik**")
                if not df_belum_trans.empty: st.dataframe(df_belum_trans, use_container_width=True)
                else: st.success("Seluruh Area Transportasi sudah melapor lengkap setiap hari.")

        # TAB 2: RUMAH SAKIT
        with tab2:
            st.subheader("🏥 Rumah Sakit - Ringkasan Eksekutif")
            tot_pasien_rs, tot_rujukan_rs = 0, 0
            
            c_igd = get_col(df_rs_lap, 'pasien IGD  shift pagi')
            c_rajal = get_col(df_rs_lap, 'pasien rawat jalan shift pagi')
            c_ranap = get_col(df_rs_lap, 'pasien rawat inap  shift pagi')
            c_rujuk_rs = get_col(df_rs_lap, 'rujukan keluar shift pagi')
            c_rujuk_kasus = get_col(df_rs_lap, 'Kasus yang dirujuk dan fasilitas kesehatan rujukan yang dituju')

            if not df_rs_lap.empty:
                if c_igd: df_rs_lap[['IGD_BPJS', 'IGD_Umum', 'IGD_Lain', 'IGD_TD']] = df_rs_lap[c_igd].apply(lambda x: pd.Series(extract_patients(x)))
                if c_rajal: df_rs_lap[['Rajal_BPJS', 'Rajal_Umum', 'Rajal_Lain', 'Rajal_TD']] = df_rs_lap[c_rajal].apply(lambda x: pd.Series(extract_patients(x)))
                if c_ranap: df_rs_lap[['Ranap_BPJS', 'Ranap_Umum', 'Ranap_Lain', 'Ranap_TD']] = df_rs_lap[c_ranap].apply(lambda x: pd.Series(extract_patients(x)))
                
                if c_rujuk_rs and c_rujuk_kasus:
                    df_rs_lap[['Rujukan_BPJS', 'Rujukan_Umum', 'Rujukan_Lain', 'Rujukan_TD']] = df_rs_lap.apply(lambda row: pd.Series(extract_rujukan_complex(row[c_rujuk_rs], row[c_rujuk_kasus])), axis=1)
                elif c_rujuk_rs:
                    df_rs_lap[['Rujukan_BPJS', 'Rujukan_Umum', 'Rujukan_Lain', 'Rujukan_TD']] = df_rs_lap[c_rujuk_rs].apply(lambda x: pd.Series(extract_rujukan_complex(x, None)))

                tot_pasien_rs = get_grand_total(df_rs_lap, ['IGD', 'Rajal', 'Ranap'])
                tot_rujukan_rs = get_grand_total(df_rs_lap, ['Rujukan'])

            render_top_summary(df_rs_lap, df_rs, 'Nama Fasilitas Layanan Kesehatan', 'Rumah Sakit', tot_pasien_rs, tot_rujukan_rs)
            
            if not df_rs_lap.empty:
                df_map_rs = df_rs_lap.merge(df_rs, left_on='Nama_Standard', right_on='Nama Fasilitas Layanan Kesehatan', how='left')
                df_map_rs['Wilayah'] = df_map_rs['Wilayah'].fillna('Tidak Diketahui')
                
                st.markdown("### 🏆 Kesimpulan Total Rumah Sakit (Semua Wilayah)")
                cr1, cr2, cr3, cr4 = st.columns(4)
                cr1.info(box_info("IGD", df_rs_lap, "IGD", "🏥"))
                cr2.info(box_info("RANAP", df_rs_lap, "Ranap", "🛏️"))
                cr3.info(box_info("RAJAL", df_rs_lap, "Rajal", "🚶"))
                cr4.warning(box_info("RUJUKAN", df_rs_lap, "Rujukan", "🚨"))
                
                st.markdown("---")
                st.markdown("### 📝 Rincian per Wilayah")
                cols = st.columns(3)
                col_idx = 0
                for w in urutan_wilayah + ['Tidak Diketahui']:
                    df_w = df_map_rs[df_map_rs['Wilayah'] == w]
                    if df_w.empty: continue
                    
                    i_t, i_b, i_u, i_l, i_td = get_totals_wilayah(df_w, 'IGD')
                    rn_t, rn_b, rn_u, rn_l, rn_td = get_totals_wilayah(df_w, 'Ranap')
                    rj_t, rj_b, rj_u, rj_l, rj_td = get_totals_wilayah(df_w, 'Rajal')
                    ru_t, ru_b, ru_u, ru_l, ru_td = get_totals_wilayah(df_w, 'Rujukan')
                    
                    with cols[col_idx % 3]:
                        st.success(f"**📍 {w}**\n\n"
                                   f"**IGD:** {i_t} *(B:{i_b} | U:{i_u} | L:{i_l} | TD:{i_td})*\n\n"
                                   f"**Ranap:** {rn_t} *(B:{rn_b} | U:{rn_u} | L:{rn_l} | TD:{rn_td})*\n\n"
                                   f"**Rajal:** {rj_t} *(B:{rj_b} | U:{rj_u} | L:{rj_l} | TD:{rj_td})*\n\n"
                                   f"**Rujukan:** {ru_t} *(B:{ru_b} | U:{ru_u} | L:{ru_l} | TD:{ru_td})*")
                    col_idx += 1

                st.markdown("---")
                render_grafik_tabel(df_rs_lap, df_rs, "IGD", 'Nama_Standard', "Nama Fasilitas Layanan Kesehatan", "rs")
                render_grafik_tabel(df_rs_lap, df_rs, "Rajal", 'Nama_Standard', "Nama Fasilitas Layanan Kesehatan", "rs")
                render_grafik_tabel(df_rs_lap, df_rs, "Ranap", 'Nama_Standard', "Nama Fasilitas Layanan Kesehatan", "rs")
                render_grafik_tabel(df_rs_lap, df_rs, "Rujukan", 'Nama_Standard', "Nama Fasilitas Layanan Kesehatan", "rs")

                # --- PENGELOMPOKKAN TABEL TRANSPARAN RS ---
                st.markdown("### 📋 Rincian Pasien Rumah Sakit (Transparan)")
                df_map_rs['Kecamatan'] = get_kecamatan(df_map_rs)
                table_data = []
                for _, row in df_map_rs.iterrows():
                    cat_rujuk = "-"
                    if c_rujuk_rs and c_rujuk_kasus:
                        val_jml = row[c_rujuk_rs] if pd.notna(row[c_rujuk_rs]) else "-"
                        val_kasus = row[c_rujuk_kasus] if pd.notna(row[c_rujuk_kasus]) else "-"
                        if val_jml != "-" or val_kasus != "-": cat_rujuk = f"Jumlah: {val_jml} | Kasus: {val_kasus}"

                    tgl_val = "-"
                    if col_tgl and col_tgl in row and pd.notna(row[col_tgl]):
                        try: tgl_val = row[col_tgl].strftime('%d-%m-%Y')
                        except: tgl_val = str(row[col_tgl]).split()[0]

                    table_data.append({
                        'Tanggal': tgl_val,
                        'Wilayah': row['Wilayah'],
                        'Kecamatan': row['Kecamatan'],
                        'Nama RS': row['Nama_Standard'] if pd.notna(row['Nama_Standard']) else row[c_nama_rs],
                        
                        'Total IGD': row.get('IGD_BPJS', 0) + row.get('IGD_Umum', 0) + row.get('IGD_Lain', 0) + row.get('IGD_TD', 0), 
                        'IGD (B)': row.get('IGD_BPJS', 0), 'IGD (U)': row.get('IGD_Umum', 0), 'IGD (L)': row.get('IGD_Lain', 0), 'IGD (TD)': row.get('IGD_TD', 0), 
                        'Catatan Asli IGD': row[c_igd] if c_igd and pd.notna(row[c_igd]) else '-',
                        
                        'Total Ranap': row.get('Ranap_BPJS', 0) + row.get('Ranap_Umum', 0) + row.get('Ranap_Lain', 0) + row.get('Ranap_TD', 0), 
                        'Ranap (B)': row.get('Ranap_BPJS', 0), 'Ranap (U)': row.get('Ranap_Umum', 0), 'Ranap (L)': row.get('Ranap_Lain', 0), 'Ranap (TD)': row.get('Ranap_TD', 0), 
                        'Catatan Asli Ranap': row[c_ranap] if c_ranap and pd.notna(row[c_ranap]) else '-',
                        
                        'Total Rajal': row.get('Rajal_BPJS', 0) + row.get('Rajal_Umum', 0) + row.get('Rajal_Lain', 0) + row.get('Rajal_TD', 0), 
                        'Rajal (B)': row.get('Rajal_BPJS', 0), 'Rajal (U)': row.get('Rajal_Umum', 0), 'Rajal (L)': row.get('Rajal_Lain', 0), 'Rajal (TD)': row.get('Rajal_TD', 0), 
                        'Catatan Asli Rajal': row[c_rajal] if c_rajal and pd.notna(row[c_rajal]) else '-',
                        
                        'Total Rujukan': row.get('Rujukan_BPJS', 0) + row.get('Rujukan_Umum', 0) + row.get('Rujukan_Lain', 0) + row.get('Rujukan_TD', 0), 
                        'Catatan Asli Rujukan': cat_rujuk
                    })
                    
                df_rs_table = pd.DataFrame(table_data)
                df_rs_table['Wilayah'] = pd.Categorical(df_rs_table['Wilayah'], categories=urutan_wilayah + ['Tidak Diketahui'], ordered=True)
                
                # Trik sorting tanggal aman agar tidak bentrok string
                df_rs_table['Sort_Date'] = pd.to_datetime(df_rs_table['Tanggal'], format='%d-%m-%Y', errors='coerce')
                df_rs_table = df_rs_table.sort_values(['Wilayah', 'Nama RS', 'Sort_Date'])
                df_rs_table = df_rs_table.drop(columns=['Sort_Date'])
                
                df_rs_table.insert(0, 'No.', range(1, len(df_rs_table) + 1))
                st.dataframe(df_rs_table.set_index(['No.', 'Wilayah', 'Nama RS', 'Tanggal']), use_container_width=True)

        # TAB 3: PUSKESMAS
        with tab3:
            st.subheader("🏡 Puskesmas - Ringkasan Eksekutif")
            tot_pasien_pkm, tot_rujukan_pkm = 0, 0
            
            c_pkm_umum = get_col(df_pkm_lap, 'PKM 12')
            c_pkm_bpjs = get_col(df_pkm_lap, 'PKM 13')
            c_pkm_rb = get_col(df_pkm_lap, 'PKM 14')
            c_pkm_rujukan = get_col(df_pkm_lap, 'PKM 15')
            c_pkm_kasus = get_col(df_pkm_lap, 'PKM 16')

            if not df_pkm_lap.empty:
                if c_pkm_bpjs: df_pkm_lap[['Layanan24Jam_BPJS', 'Layanan24Jam_Umum', 'Layanan24Jam_Lain', 'Layanan24Jam_TD']] = df_pkm_lap[c_pkm_bpjs].apply(lambda x: pd.Series(extract_patients(x)))
                if c_pkm_umum: df_pkm_lap[['Layanan24Jam_Umum_Khusus', 'Layanan24Jam_BPJS_Khusus', 'Layanan24Jam_Lain_Khusus', 'Layanan24Jam_TD_Khusus']] = df_pkm_lap[c_pkm_umum].apply(lambda x: pd.Series(extract_patients(x)))
                
                if c_pkm_bpjs and c_pkm_umum:
                    df_pkm_lap['Layanan24Jam_Umum'] = df_pkm_lap['Layanan24Jam_Umum'] + df_pkm_lap['Layanan24Jam_Umum_Khusus']
                    df_pkm_lap['Layanan24Jam_BPJS'] = df_pkm_lap['Layanan24Jam_BPJS'] + df_pkm_lap['Layanan24Jam_BPJS_Khusus']
                    df_pkm_lap['Layanan24Jam_Lain'] = df_pkm_lap['Layanan24Jam_Lain'] + df_pkm_lap['Layanan24Jam_Lain_Khusus']
                    df_pkm_lap['Layanan24Jam_TD'] = df_pkm_lap['Layanan24Jam_TD'] + df_pkm_lap['Layanan24Jam_TD_Khusus']

                if c_pkm_rb: df_pkm_lap[['RB_BPJS', 'RB_Umum', 'RB_Lain', 'RB_TD']] = df_pkm_lap[c_pkm_rb].apply(lambda x: pd.Series(extract_patients(x)))
                
                if c_pkm_rujukan and c_pkm_kasus:
                    df_pkm_lap[['Rujukan_BPJS', 'Rujukan_Umum', 'Rujukan_Lain', 'Rujukan_TD']] = df_pkm_lap.apply(lambda row: pd.Series(extract_rujukan_complex(row[c_pkm_rujukan], row[c_pkm_kasus])), axis=1)
                elif c_pkm_rujukan:
                    df_pkm_lap[['Rujukan_BPJS', 'Rujukan_Umum', 'Rujukan_Lain', 'Rujukan_TD']] = df_pkm_lap[c_pkm_rujukan].apply(lambda x: pd.Series(extract_rujukan_complex(x, None)))

                tot_pasien_pkm = get_grand_total(df_pkm_lap, ['Layanan24Jam', 'RB'])
                tot_rujukan_pkm = get_grand_total(df_pkm_lap, ['Rujukan'])

            render_top_summary(df_pkm_lap, df_pkm_guide, 'NAMA PUSKESMAS', 'Puskesmas', tot_pasien_pkm, tot_rujukan_pkm)
            
            if not df_pkm_lap.empty:
                df_map_pkm = df_pkm_lap.merge(df_pkm_guide, left_on='Nama_Standard', right_on='NAMA PUSKESMAS', how='left')
                df_map_pkm['Wilayah'] = df_map_pkm['Wilayah'].fillna('Tidak Diketahui')
                
                st.markdown("### 🏆 Kesimpulan Total Puskesmas (Semua Wilayah)")
                cp1, cp2, cp3 = st.columns(3)
                cp1.info(box_info("LAYANAN 24 JAM", df_pkm_lap, "Layanan24Jam", "🚑"))
                cp2.info(box_info("RUANG BERSALIN", df_pkm_lap, "RB", "👶"))
                cp3.warning(box_info("RUJUKAN", df_pkm_lap, "Rujukan", "🚨"))
                
                st.markdown("---")
                st.markdown("### 📝 Rincian per Wilayah")
                cols = st.columns(3)
                col_idx = 0
                for w in urutan_wilayah + ['Tidak Diketahui']:
                    df_w = df_map_pkm[df_map_pkm['Wilayah'] == w]
                    if df_w.empty: continue
                    
                    l24_t, l24_b, l24_u, l24_l, l24_td = get_totals_wilayah(df_w, 'Layanan24Jam')
                    rb_t, rb_b, rb_u, rb_l, rb_td = get_totals_wilayah(df_w, 'RB')
                    ru_t, ru_b, ru_u, ru_l, ru_td = get_totals_wilayah(df_w, 'Rujukan')
                    
                    with cols[col_idx % 3]:
                        st.success(f"**📍 {w}**\n\n"
                                   f"**Layanan 24 Jam:** {l24_t} *(B:{l24_b} | U:{l24_u} | L:{l24_l} | TD:{l24_td})*\n\n"
                                   f"**RB:** {rb_t} *(B:{rb_b} | U:{rb_u} | L:{rb_l} | TD:{rb_td})*\n\n"
                                   f"**Rujukan:** {ru_t} *(B:{ru_b} | U:{ru_u} | L:{ru_l} | TD:{ru_td})*")
                    col_idx += 1

                st.markdown("---")
                render_grafik_tabel(df_pkm_lap, df_pkm, "Layanan24Jam", 'Nama_Standard', "NAMA PUSKESMAS", "pkm")
                render_grafik_tabel(df_pkm_lap, df_pkm, "RB", 'Nama_Standard', "NAMA PUSKESMAS", "pkm")
                render_grafik_tabel(df_pkm_lap, df_pkm, "Rujukan", 'Nama_Standard', "NAMA PUSKESMAS", "pkm")

                # --- PENGELOMPOKKAN TABEL TRANSPARAN PUSKESMAS ---
                st.markdown("### 📋 Rincian Pasien Puskesmas (Transparan)")
                df_map_pkm['Kecamatan'] = get_kecamatan(df_map_pkm)
                table_data = []
                for _, row in df_map_pkm.iterrows():
                    cat_rujuk = "-"
                    if c_pkm_rujukan and c_pkm_kasus:
                        val_jml = row[c_pkm_rujukan] if pd.notna(row[c_pkm_rujukan]) else "-"
                        val_kasus = row[c_pkm_kasus] if pd.notna(row[c_pkm_kasus]) else "-"
                        if val_jml != "-" or val_kasus != "-": cat_rujuk = f"Jumlah: {val_jml} | Kasus: {val_kasus}"

                    tgl_val = "-"
                    if col_tgl and col_tgl in row and pd.notna(row[col_tgl]):
                        try: tgl_val = row[col_tgl].strftime('%d-%m-%Y')
                        except: tgl_val = str(row[col_tgl]).split()[0]

                    table_data.append({
                        'Tanggal': tgl_val,
                        'Wilayah': row['Wilayah'],
                        'Kecamatan': row['Kecamatan'],
                        'Nama Puskesmas': row['Nama_Standard'] if pd.notna(row['Nama_Standard']) else row[c_nama_pkm],
                        
                        'Total 24 Jam': row.get('Layanan24Jam_BPJS', 0) + row.get('Layanan24Jam_Umum', 0) + row.get('Layanan24Jam_Lain', 0) + row.get('Layanan24Jam_TD', 0), 
                        '24 Jam (B)': row.get('Layanan24Jam_BPJS', 0), '24 Jam (U)': row.get('Layanan24Jam_Umum', 0), '24 Jam (L)': row.get('Layanan24Jam_Lain', 0), '24 Jam (TD)': row.get('Layanan24Jam_TD', 0), 
                        'Catatan Asli BPJS': row[c_pkm_bpjs] if c_pkm_bpjs and pd.notna(row[c_pkm_bpjs]) else '-', 
                        'Catatan Asli Umum': row[c_pkm_umum] if c_pkm_umum and pd.notna(row[c_pkm_umum]) else '-',
                        
                        'Total RB': row.get('RB_BPJS', 0) + row.get('RB_Umum', 0) + row.get('RB_Lain', 0) + row.get('RB_TD', 0), 
                        'RB (B)': row.get('RB_BPJS', 0), 'RB (U)': row.get('RB_Umum', 0), 'RB (L)': row.get('RB_Lain', 0), 'RB (TD)': row.get('RB_TD', 0),
                        'Catatan Asli RB': row[c_pkm_rb] if c_pkm_rb and pd.notna(row[c_pkm_rb]) else '-',
                        
                        'Total Rujukan': row.get('Rujukan_BPJS', 0) + row.get('Rujukan_Umum', 0) + row.get('Rujukan_Lain', 0) + row.get('Rujukan_TD', 0), 
                        'Catatan Asli Rujukan': cat_rujuk
                    })
                    
                df_pkm_table = pd.DataFrame(table_data)
                df_pkm_table['Wilayah'] = pd.Categorical(df_pkm_table['Wilayah'], categories=urutan_wilayah + ['Tidak Diketahui'], ordered=True)
                
                # Trik sorting tanggal aman agar tidak bentrok string
                df_pkm_table['Sort_Date'] = pd.to_datetime(df_pkm_table['Tanggal'], format='%d-%m-%Y', errors='coerce')
                df_pkm_table = df_pkm_table.sort_values(['Wilayah', 'Nama Puskesmas', 'Sort_Date'])
                df_pkm_table = df_pkm_table.drop(columns=['Sort_Date'])
                
                df_pkm_table.insert(0, 'No.', range(1, len(df_pkm_table) + 1))
                st.dataframe(df_pkm_table.set_index(['No.', 'Wilayah', 'Nama Puskesmas', 'Tanggal']), use_container_width=True)

        # TAB 4: PUSTU
        with tab4:
            st.subheader("🏘️ Pustu - Ringkasan Eksekutif")
            tot_pasien_pustu, tot_rujukan_pustu = 0, 0
            
            c_pst_umum = get_col(df_pustu_lap, 'Pustu 9')
            c_pst_bpjs = get_col(df_pustu_lap, 'Pustu 10')
            c_pst_rb = get_col(df_pustu_lap, 'Pustu 12')
            c_pst_rujukan = get_col(df_pustu_lap, 'Pustu 13')
            c_pst_kasus = get_col(df_pustu_lap, 'Pustu 14')

            if not df_pustu_lap.empty:
                if c_pst_bpjs: df_pustu_lap[['Rajal_BPJS', 'Rajal_Umum', 'Rajal_Lain', 'Rajal_TD']] = df_pustu_lap[c_pst_bpjs].apply(lambda x: pd.Series(extract_patients(x)))
                if c_pst_umum: df_pustu_lap[['Rajal_Umum_Khusus', 'Rajal_BPJS_Khusus', 'Rajal_Lain_Khusus', 'Rajal_TD_Khusus']] = df_pustu_lap[c_pst_umum].apply(lambda x: pd.Series(extract_patients(x)))
                
                if c_pst_bpjs and c_pst_umum:
                    df_pustu_lap['Rajal_Umum'] = df_pustu_lap['Rajal_Umum'] + df_pustu_lap['Rajal_Umum_Khusus']
                    df_pustu_lap['Rajal_BPJS'] = df_pustu_lap['Rajal_BPJS'] + df_pustu_lap['Rajal_BPJS_Khusus']
                    df_pustu_lap['Rajal_Lain'] = df_pustu_lap['Rajal_Lain'] + df_pustu_lap['Rajal_Lain_Khusus']
                    df_pustu_lap['Rajal_TD'] = df_pustu_lap['Rajal_TD'] + df_pustu_lap['Rajal_TD_Khusus']

                if c_pst_rb: df_pustu_lap[['RB_BPJS', 'RB_Umum', 'RB_Lain', 'RB_TD']] = df_pustu_lap[c_pst_rb].apply(lambda x: pd.Series(extract_patients(x)))
                
                if c_pst_rujukan and c_pst_kasus:
                    df_pustu_lap[['Rujukan_BPJS', 'Rujukan_Umum', 'Rujukan_Lain', 'Rujukan_TD']] = df_pustu_lap.apply(lambda row: pd.Series(extract_rujukan_complex(row[c_pst_rujukan], row[c_pst_kasus])), axis=1)
                elif c_pst_rujukan:
                    df_pustu_lap[['Rujukan_BPJS', 'Rujukan_Umum', 'Rujukan_Lain', 'Rujukan_TD']] = df_pustu_lap[c_pst_rujukan].apply(lambda x: pd.Series(extract_rujukan_complex(x, None)))

                tot_pasien_pustu = get_grand_total(df_pustu_lap, ['Rajal', 'RB'])
                tot_rujukan_pustu = get_grand_total(df_pustu_lap, ['Rujukan'])

            render_top_summary(df_pustu_lap, df_pustu_guide, 'NAMA PUSKESMAS', 'Pustu', tot_pasien_pustu, tot_rujukan_pustu)

            if not df_pustu_lap.empty:
                df_map_pustu = df_pustu_lap.merge(df_pustu_guide, left_on='Nama_Standard', right_on='NAMA PUSKESMAS', how='left')
                df_map_pustu['Wilayah'] = df_map_pustu['Wilayah'].fillna('Tidak Diketahui')
                
                st.markdown("### 🏆 Kesimpulan Total Pustu (Semua Wilayah)")
                cpt1, cpt2, cpt3 = st.columns(3)
                cpt1.info(box_info("RAWAT JALAN", df_pustu_lap, "Rajal", "🚶"))
                cpt2.info(box_info("RUANG BERSALIN", df_pustu_lap, "RB", "👶"))
                cpt3.warning(box_info("RUJUKAN", df_pustu_lap, "Rujukan", "🚨"))
                
                st.markdown("---")
                st.markdown("### 📝 Rincian per Wilayah")
                cols = st.columns(3)
                col_idx = 0
                for w in urutan_wilayah + ['Tidak Diketahui']:
                    df_w = df_map_pustu[df_map_pustu['Wilayah'] == w]
                    if df_w.empty: continue
                    
                    rj_t, rj_b, rj_u, rj_l, rj_td = get_totals_wilayah(df_w, 'Rajal')
                    rb_t, rb_b, rb_u, rb_l, rb_td = get_totals_wilayah(df_w, 'RB')
                    ru_t, ru_b, ru_u, ru_l, ru_td = get_totals_wilayah(df_w, 'Rujukan')
                    
                    with cols[col_idx % 3]:
                        st.success(f"**📍 {w}**\n\n"
                                   f"**Rawat Jalan:** {rj_t} *(B:{rj_b} | U:{rj_u} | L:{rj_l} | TD:{rj_td})*\n\n"
                                   f"**RB:** {rb_t} *(B:{rb_b} | U:{rb_u} | L:{rb_l} | TD:{rb_td})*\n\n"
                                   f"**Rujukan:** {ru_t} *(B:{ru_b} | U:{ru_u} | L:{ru_l} | TD:{ru_td})*")
                    col_idx += 1

                st.markdown("---")
                render_grafik_tabel(df_pustu_lap, df_pkm, "Rajal", 'Nama_Standard', "NAMA PUSKESMAS", "pustu")
                render_grafik_tabel(df_pustu_lap, df_pkm, "RB", 'Nama_Standard', "NAMA PUSKESMAS", "pustu")
                render_grafik_tabel(df_pustu_lap, df_pkm, "Rujukan", 'Nama_Standard', "NAMA PUSKESMAS", "pustu")

                # --- PENGELOMPOKKAN TABEL TRANSPARAN PUSTU ---
                st.markdown("### 📋 Rincian Pasien Pustu (Transparan)")
                df_map_pustu['Kecamatan'] = get_kecamatan(df_map_pustu)
                table_data = []
                for _, row in df_map_pustu.iterrows():
                    cat_rujuk = "-"
                    if c_pst_rujukan and c_pst_kasus:
                        val_jml = row[c_pst_rujukan] if pd.notna(row[c_pst_rujukan]) else "-"
                        val_kasus = row[c_pst_kasus] if pd.notna(row[c_pst_kasus]) else "-"
                        if val_jml != "-" or val_kasus != "-": cat_rujuk = f"Jumlah: {val_jml} | Kasus: {val_kasus}"

                    tgl_val = "-"
                    if col_tgl and col_tgl in row and pd.notna(row[col_tgl]):
                        try: tgl_val = row[col_tgl].strftime('%d-%m-%Y')
                        except: tgl_val = str(row[col_tgl]).split()[0]

                    table_data.append({
                        'Tanggal': tgl_val,
                        'Wilayah': row['Wilayah'],
                        'Kecamatan': row['Kecamatan'],
                        'Nama Pustu': row['Nama_Standard'] if pd.notna(row['Nama_Standard']) else row[c_nama_pustu],
                        
                        'Total Rawat Jalan': row.get('Rajal_BPJS', 0) + row.get('Rajal_Umum', 0), 
                        'Rajal (BPJS)': row.get('Rajal_BPJS', 0), 'Rajal (Umum)': row.get('Rajal_Umum', 0), 
                        'Catatan Asli BPJS': row[c_pst_bpjs] if c_pst_bpjs and pd.notna(row[c_pst_bpjs]) else '-', 
                        'Catatan Asli Umum': row[c_pst_umum] if c_pst_umum and pd.notna(row[c_pst_umum]) else '-',
                        
                        'Total RB': row.get('RB_BPJS', 0) + row.get('RB_Umum', 0) + row.get('RB_Lain', 0) + row.get('RB_TD', 0), 
                        'RB (B)': row.get('RB_BPJS', 0), 'RB (U)': row.get('RB_Umum', 0), 'RB (L)': row.get('RB_Lain', 0), 'RB (TD)': row.get('RB_TD', 0),
                        'Catatan Asli RB': row[c_pst_rb] if c_pst_rb and pd.notna(row[c_pst_rb]) else '-',
                        
                        'Total Rujukan': row.get('Rujukan_BPJS', 0) + row.get('Rujukan_Umum', 0) + row.get('Rujukan_Lain', 0) + row.get('Rujukan_TD', 0), 
                        'Catatan Asli Rujukan': cat_rujuk
                    })
                    
                df_pst_table = pd.DataFrame(table_data)
                df_pst_table['Wilayah'] = pd.Categorical(df_pst_table['Wilayah'], categories=urutan_wilayah + ['Tidak Diketahui'], ordered=True)
                
                # Trik sorting tanggal aman agar tidak bentrok string
                df_pst_table['Sort_Date'] = pd.to_datetime(df_pst_table['Tanggal'], format='%d-%m-%Y', errors='coerce')
                df_pst_table = df_pst_table.sort_values(['Wilayah', 'Nama Pustu', 'Sort_Date'])
                df_pst_table = df_pst_table.drop(columns=['Sort_Date'])
                
                df_pst_table.insert(0, 'No.', range(1, len(df_pst_table) + 1))
                st.dataframe(df_pst_table.set_index(['No.', 'Wilayah', 'Nama Pustu', 'Tanggal']), use_container_width=True)

        # TAB 5: TRANSPORTASI PUBLIK
        with tab5:
            st.subheader("🚉 Transportasi Publik - Ringkasan Eksekutif")
            tot_pasien_trans, tot_rujukan_trans = 0, 0
            
            c_tr_pengemudi = get_col(df_trans_lap, 'pengemudi yang diperiksa')
            c_tr_pemudik = get_col(df_trans_lap, 'selain pengemudi') 
            c_tr_rujukan = get_col(df_trans_lap, 'pasien yang dirujuk (jika ada')
            
            cols_kasus_trans = [col for col in df_trans_lap.columns if 'kasus yang dirujuk dan fasilitas kesehatan rujukan yang dituju' in col.lower()]
            c_tr_kasus = cols_kasus_trans[1] if len(cols_kasus_trans) > 1 else (cols_kasus_trans[0] if cols_kasus_trans else get_col(df_trans_lap, 'dirujuk dan fasilitas'))

            if not df_trans_lap.empty:
                if c_tr_pengemudi: df_trans_lap[['Pengemudi_BPJS', 'Pengemudi_Umum', 'Pengemudi_Lain', 'Pengemudi_TD']] = df_trans_lap[c_tr_pengemudi].apply(lambda x: pd.Series(extract_patients(x)))
                if c_tr_pemudik: df_trans_lap[['Pemudik_BPJS', 'Pemudik_Umum', 'Pemudik_Lain', 'Pemudik_TD']] = df_trans_lap[c_tr_pemudik].apply(lambda x: pd.Series(extract_patients(x)))
                
                if c_tr_rujukan and c_tr_kasus:
                    df_trans_lap[['Rujukan_BPJS', 'Rujukan_Umum', 'Rujukan_Lain', 'Rujukan_TD']] = df_trans_lap.apply(lambda row: pd.Series(extract_rujukan_complex(row[c_tr_rujukan], row[c_tr_kasus])), axis=1)
                elif c_tr_rujukan:
                    df_trans_lap[['Rujukan_BPJS', 'Rujukan_Umum', 'Rujukan_Lain', 'Rujukan_TD']] = df_trans_lap[c_tr_rujukan].apply(lambda x: pd.Series(extract_rujukan_complex(x, None)))

                tot_pasien_trans = get_grand_total(df_trans_lap, ['Pengemudi', 'Pemudik'])
                tot_rujukan_trans = get_grand_total(df_trans_lap, ['Rujukan'])

            render_top_summary(df_trans_lap, df_trans, 'Nama Area Transportasi Publik', 'Transportasi', tot_pasien_trans, tot_rujukan_trans)

            if not df_trans_lap.empty:
                df_map_trans = df_trans_lap.merge(df_trans, left_on='Nama_Standard', right_on='Nama Area Transportasi Publik', how='left')
                df_map_trans['Wilayah'] = df_map_trans['Wilayah'].fillna('Tidak Diketahui')
                
                st.markdown("### 🏆 Kesimpulan Total Transportasi (Semua Wilayah)")
                ct1, ct2, ct3 = st.columns(3)
                ct1.info(box_info("PENGEMUDI", df_trans_lap, "Pengemudi", "🚌"))
                ct2.info(box_info("PEMUDIK", df_trans_lap, "Pemudik", "🎒"))
                ct3.warning(box_info("RUJUKAN", df_trans_lap, "Rujukan", "🚨"))
                
                st.markdown("---")
                st.markdown("### 📝 Rincian per Wilayah")
                cols = st.columns(3)
                col_idx = 0
                for w in urutan_wilayah + ['Tidak Diketahui']:
                    df_w = df_map_trans[df_map_trans['Wilayah'] == w]
                    if df_w.empty: continue
                    
                    pg_t, pg_b, pg_u, pg_l, pg_td = get_totals_wilayah(df_w, 'Pengemudi')
                    pm_t, pm_b, pm_u, pm_l, pm_td = get_totals_wilayah(df_w, 'Pemudik')
                    ru_t, ru_b, ru_u, ru_l, ru_td = get_totals_wilayah(df_w, 'Rujukan')
                    
                    with cols[col_idx % 3]:
                        st.success(f"**📍 {w}**\n\n"
                                   f"**Pengemudi:** {pg_t} *(B:{pg_b} | U:{pg_u} | L:{pg_l} | TD:{pg_td})*\n\n"
                                   f"**Pemudik:** {pm_t} *(B:{pm_b} | U:{pm_u} | L:{pm_l} | TD:{pm_td})*\n\n"
                                   f"**Rujukan:** {ru_t} *(B:{ru_b} | U:{ru_u} | L:{ru_l} | TD:{ru_td})*")
                    col_idx += 1

                st.markdown("---")
                render_grafik_tabel(df_trans_lap, df_trans, "Pengemudi", 'Nama_Standard', "Nama Area Transportasi Publik", "trans", x_axis="Nama Faskes", layout="stacked")
                render_grafik_tabel(df_trans_lap, df_trans, "Pemudik", 'Nama_Standard', "Nama Area Transportasi Publik", "trans", x_axis="Nama Faskes", layout="stacked")
                render_grafik_tabel(df_trans_lap, df_trans, "Rujukan", 'Nama_Standard', "Nama Area Transportasi Publik", "trans", x_axis="Nama Faskes", layout="stacked")

                # --- PENGELOMPOKKAN TABEL TRANSPARAN TRANSPORTASI ---
                st.markdown("### 📋 Rincian Pasien Transportasi Publik (Transparan)")
                df_map_trans['Kecamatan'] = get_kecamatan(df_map_trans)
                table_data = []
                for _, row in df_map_trans.iterrows():
                    cat_rujuk = "-"
                    if c_tr_rujukan and c_tr_kasus:
                        val_jml = row[c_tr_rujukan] if pd.notna(row[c_tr_rujukan]) else "-"
                        val_kasus = row[c_tr_kasus] if pd.notna(row[c_tr_kasus]) else "-"
                        if val_jml != "-" or val_kasus != "-": cat_rujuk = f"Jumlah: {val_jml} | Kasus: {val_kasus}"

                    tgl_val = "-"
                    if col_tgl and col_tgl in row and pd.notna(row[col_tgl]):
                        try: tgl_val = row[col_tgl].strftime('%d-%m-%Y')
                        except: tgl_val = str(row[col_tgl]).split()[0]

                    table_data.append({
                        'Tanggal': tgl_val,
                        'Wilayah': row['Wilayah'],
                        'Kecamatan': row['Kecamatan'],
                        'Nama Posko': row['Nama_Standard'] if pd.notna(row['Nama_Standard']) else row[c_nama_trans],
                        
                        'Total Pengemudi': row.get('Pengemudi_BPJS', 0) + row.get('Pengemudi_Umum', 0) + row.get('Pengemudi_Lain', 0) + row.get('Pengemudi_TD', 0), 
                        'Pengemudi (B)': row.get('Pengemudi_BPJS', 0), 'Pengemudi (U)': row.get('Pengemudi_Umum', 0), 'Pengemudi (L)': row.get('Pengemudi_Lain', 0), 'Pengemudi (TD)': row.get('Pengemudi_TD', 0),
                        'Catatan Asli Pengemudi': row[c_tr_pengemudi] if c_tr_pengemudi and pd.notna(row[c_tr_pengemudi]) else '-',
                        
                        'Total Pemudik': row.get('Pemudik_BPJS', 0) + row.get('Pemudik_Umum', 0) + row.get('Pemudik_Lain', 0) + row.get('Pemudik_TD', 0), 
                        'Pemudik (B)': row.get('Pemudik_BPJS', 0), 'Pemudik (U)': row.get('Pemudik_Umum', 0), 'Pemudik (L)': row.get('Pemudik_Lain', 0), 'Pemudik (TD)': row.get('Pemudik_TD', 0),
                        'Catatan Asli Pemudik': row[c_tr_pemudik] if c_tr_pemudik and pd.notna(row[c_tr_pemudik]) else '-',
                        
                        'Total Rujukan': row.get('Rujukan_BPJS', 0) + row.get('Rujukan_Umum', 0) + row.get('Rujukan_Lain', 0) + row.get('Rujukan_TD', 0), 
                        'Catatan Asli Rujukan': cat_rujuk
                    })
                    
                df_tr_table = pd.DataFrame(table_data)
                df_tr_table['Wilayah'] = pd.Categorical(df_tr_table['Wilayah'], categories=urutan_wilayah + ['Tidak Diketahui'], ordered=True)
                
                # Fungsi penyortir tipe transportasi untuk pengelompokan indeks
                def get_tipe_trans_urutan(nama):
                    nama_lower = str(nama).lower()
                    if 'stasiun' in nama_lower: return 1
                    elif 'pelabuhan' in nama_lower: return 2
                    elif 'terminal' in nama_lower: return 3
                    return 4
                
                df_tr_table['Tipe_Urutan'] = df_tr_table['Nama Posko'].apply(get_tipe_trans_urutan)
                df_tr_table['Sort_Date'] = pd.to_datetime(df_tr_table['Tanggal'], format='%d-%m-%Y', errors='coerce')
                
                df_tr_table = df_tr_table.sort_values(['Wilayah', 'Tipe_Urutan', 'Nama Posko', 'Sort_Date'])
                df_tr_table = df_tr_table.drop(columns=['Tipe_Urutan', 'Sort_Date'])
                
                df_tr_table.insert(0, 'No.', range(1, len(df_tr_table) + 1))
                st.dataframe(df_tr_table.set_index(['No.', 'Wilayah', 'Nama Posko', 'Tanggal']), use_container_width=True)

        # TAB 6: REKAP RUJUKAN
        with tab6:
            st.subheader("📋 Rekapitulasi & Translasi Diagnosa Rujukan (Auto ICD-X)")
            
            def render_rekap_rujukan(df_lap, keyword_kolom_rujukan, title):
                c_kasus = get_col(df_lap, keyword_kolom_rujukan)
                if not df_lap.empty and c_kasus and 'Nama_Standard' in df_lap.columns:
                    total_cols = ['Rujukan_BPJS', 'Rujukan_Umum', 'Rujukan_Lain', 'Rujukan_TD']
                    
                    records = []
                    for _, row in df_lap.iterrows():
                        # FILTER CERDAS: Jika total rujukan 0 atau ada kata "rencana", lompati fasilitas ini!
                        total_rujuk = sum(row.get(c, 0) for c in total_cols) if all(c in row.index for c in total_cols) else 0
                        if total_rujuk <= 0:
                            continue
                            
                        kasus_raw = row[c_kasus]
                        list_kasus = parse_multiple_cases(kasus_raw)
                        
                        for k in list_kasus:
                            k_clean = str(k).strip()
                            if k_clean and k_clean.lower() not in ['-', '0', 'nihil', 'kosong', 'tidak ada']:
                                penyakit, kelompok = translate_icd(k_clean, df_icd)
                                records.append({
                                    'Nama Faskes': row['Nama_Standard'] if pd.notna(row['Nama_Standard']) else "Tidak Diketahui",
                                    c_kasus: k_clean,
                                    'Nama Penyakit (Standar)': penyakit,
                                    'Kelompok Diagnosa': kelompok
                                })
                                
                    if records:
                        st.markdown(f"#### Rujukan {title}")
                        df_tampil = pd.DataFrame(records)
                        df_tampil.index = range(1, len(df_tampil) + 1)
                        st.dataframe(df_tampil, use_container_width=True)
                        
                        # --- GRAFIK KELOMPOK DIAGNOSA ---
                        df_chart = df_tampil['Kelompok Diagnosa'].value_counts().reset_index()
                        df_chart.columns = ['Kelompok Diagnosa', 'Jumlah Kasus']
                        
                        fig = px.bar(df_chart, x='Kelompok Diagnosa', y='Jumlah Kasus', text_auto=True,
                                     title=f"Grafik Kelompok Diagnosa Rujukan {title}",
                                     color='Kelompok Diagnosa')
                        fig.update_traces(textposition='outside')
                        fig.update_layout(margin=dict(t=50), showlegend=False)
                        st.plotly_chart(fig, use_container_width=True)
                        # -------------------------------
                        
                        st.markdown(f"**Kesimpulan {title}:**")
                        kelompok_unik = df_tampil['Kelompok Diagnosa'].dropna().unique()
                        for kelompok in kelompok_unik:
                            if kelompok not in ["Belum Terklasifikasi", "Tidak Ada Data"]:
                                penyakit = df_tampil[df_tampil['Kelompok Diagnosa'] == kelompok]['Nama Penyakit (Standar)'].unique()
                                st.info(f"**{kelompok}** - {', '.join(penyakit)}")
                    else:
                        st.info(f"Belum ada data rujukan valid (di luar rencana) untuk {title}.")
            
            cols_kasus_rekap_trans = [col for col in df_trans_lap.columns if 'kasus yang dirujuk dan fasilitas kesehatan rujukan yang dituju' in col.lower()]
            c_tr_kasus_rekap = cols_kasus_rekap_trans[1] if len(cols_kasus_rekap_trans) > 1 else (cols_kasus_rekap_trans[0] if cols_kasus_rekap_trans else 'dirujuk dan fasilitas')

            render_rekap_rujukan(df_rs_lap, 'Kasus yang dirujuk dan fasilitas kesehatan rujukan yang dituju', 'Rumah Sakit')
            render_rekap_rujukan(df_pkm_lap, 'PKM 16', 'Puskesmas')
            render_rekap_rujukan(df_pustu_lap, 'Pustu 14', 'Pustu')
            render_rekap_rujukan(df_trans_lap, c_tr_kasus_rekap, 'Area Transportasi Publik')