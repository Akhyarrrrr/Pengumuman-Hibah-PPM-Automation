import shutil
import tempfile
import time
import zipfile
from pathlib import Path

import pandas as pd
import streamlit as st

from pdf_generator import (
    MANIFEST_FILENAME,
    ZIP_FILENAME,
    build_pdf_for_person,
    clean_val,
    generate_all_pdfs,
    load_pdf_entry_bytes,
    load_pdf_manifest,
    postprocess_dataframe,
    preserve_nip_raw,
    recipient_label_from_row,
    safe_pdf_basename,
    save_pdf_manifest,
)
from email_sender import send_all_emails, send_email, is_valid_email


# ── Helpers ──────────────────────────────────────────────────────────────────

def _remove_pdf_cache_dir():
    d = st.session_state.get("pdf_cache_dir")
    if d and Path(d).is_dir():
        shutil.rmtree(d, ignore_errors=True)
    st.session_state.pdf_cache_dir = None
    st.session_state.pdf_last_success = None


def _pdf_job_ready():
    c = st.session_state.get("pdf_cache_dir")
    return bool(c) and (Path(c) / MANIFEST_FILENAME).is_file()


def _get_pdf_data():
    c = st.session_state.get("pdf_cache_dir")
    if not c or not Path(c).is_dir():
        return None
    return load_pdf_manifest(c)


# ── Page config ───────────────────────────────────────────────────────────────

st.set_page_config(
    page_title="Pengumuman Hibah Kompetitif Penelitian Unggulan USK 2026",
    page_icon="🎓",
    layout="wide",
)

st.markdown("""
<style>
    .main-header {
        background: linear-gradient(135deg, #1F4E79 0%, #2E86AB 100%);
        padding: 24px 32px; border-radius: 12px;
        margin-bottom: 24px; color: white;
    }
    .main-header h1 { color: white; margin: 0; font-size: 1.8rem; }
    .main-header p  { color: #d0e8f9; margin: 6px 0 0; font-size: 0.95rem; }
    .stat-card {
        background: white; border: 1px solid #e0e0e0;
        border-radius: 10px; padding: 16px 20px;
        text-align: center; box-shadow: 0 2px 6px rgba(0,0,0,.06);
    }
    .stat-card .num { font-size: 2rem; font-weight: 700; color: #1F4E79; }
    .stat-card .lbl { font-size: 0.82rem; color: #666; margin-top: 4px; }
</style>
""", unsafe_allow_html=True)

st.markdown("""
<div class="main-header">
    <h1>🎓 Pengumuman Pelaksanaan/Penerimaan Hibah Kompetitif Penelitian Unggulan USK 2026</h1>
    <p>Sistem otomasi pembuatan & pengiriman surat pengumuman hasil seleksi ke masing-masing pengusul — LPPM USK 2026</p>
</div>
""", unsafe_allow_html=True)


# ── Fragment: Batch downloads ─────────────────────────────────────────────────

@st.fragment
def _fragment_batch_downloads():
    pdf_data = _get_pdf_data()
    if not pdf_data:
        st.warning("Belum ada PDF di cache. Gunakan **Generate Semua PDF** di atas terlebih dahulu.")
        return

    st.markdown("#### ⬇️ Unduh hasil batch")
    st.caption(f"**{len(pdf_data):,}** file siap diunduh.")

    col_dl1, col_dl2 = st.columns(2)
    cache = st.session_state.get("pdf_cache_dir")
    zip_path = Path(cache) / ZIP_FILENAME if cache else None

    with col_dl1:
        if st.button("📦 Buat ZIP semua PDF", key="ppm_btn_build_zip"):
            if not cache or not Path(cache).is_dir():
                st.error("Folder cache hilang. Silakan **Generate Semua PDF** lagi.")
            else:
                with st.spinner("Menggabungkan ke ZIP..."):
                    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
                        for _label, data in pdf_data.items():
                            fname = data.get("attachment_name") or f"Pengumuman_{_label[:40]}.pdf"
                            pth = data.get("pdf_path")
                            if pth and Path(pth).is_file():
                                zf.write(Path(pth), arcname=fname)
                st.success("ZIP siap — gunakan tombol unduh di bawah.")

        if zip_path and zip_path.is_file():
            st.download_button(
                label="⬇️ Download ZIP semua PDF",
                data=zip_path.read_bytes(),
                file_name=ZIP_FILENAME,
                mime="application/zip",
                key="ppm_dl_zip_bytes",
            )

    with col_dl2:
        labels = sorted(pdf_data.keys())
        pick = st.selectbox("Unduh satu PDF:", labels, key="ppm_select_one_pdf")
        row = pdf_data[pick]
        fn = row.get("attachment_name") or "pengumuman_ppm.pdf"
        blob = load_pdf_entry_bytes(row)
        lbl = pick if len(pick) <= 70 else pick[:70] + "…"
        st.download_button(
            label=f"⬇️ Unduh PDF — {lbl}",
            data=blob if blob else b"",
            file_name=fn,
            mime="application/pdf",
            key="ppm_dl_one_pdf",
            disabled=not blob,
        )


# ── Fragment: Email send ──────────────────────────────────────────────────────

@st.fragment
def _fragment_email_send():
    pdf_data = _get_pdf_data()
    if not pdf_data:
        return

    n_ok = sum(1 for d in pdf_data.values() if is_valid_email(d.get("email", "")))
    if n_ok == 0:
        return

    host        = st.session_state.get("ppm_smtp_host", "smtp.gmail.com")
    port        = int(st.session_state.get("ppm_smtp_port", 587) or 587)
    use_tls     = bool(st.session_state.get("ppm_smtp_tls", True))
    require_auth = bool(st.session_state.get("ppm_smtp_require_auth", True))
    user        = st.session_state.get("ppm_smtp_user", "")
    password    = st.session_state.get("ppm_smtp_password", "")
    sender_name = st.session_state.get("ppm_sender_name", "LPPM Universitas Syiah Kuala")
    body_extra  = st.session_state.get("ppm_email_extra_note", "") or ""

    col_send, col_test = st.columns([2, 1])

    with col_test:
        test_to = st.text_input("Email untuk uji coba", placeholder="nama@domain.com", key="ppm_test_email_to")
        if st.button("🧪 Kirim test", key="ppm_btn_test_email"):
            if require_auth and (not user or not password):
                st.error("Karena AUTH aktif, isi email pengirim dan password SMTP.")
            elif not test_to:
                st.error("Isi alamat email test.")
            else:
                first_label = sorted(pdf_data.keys())[0]
                first_data  = pdf_data[first_label]
                test_pdf    = load_pdf_entry_bytes(first_data)
                if not test_pdf:
                    st.error("Berkas PDF tidak ditemukan di cache.")
                else:
                    ok, msg = send_email(
                        host, port, user, password, use_tls,
                        test_to,
                        first_data.get("nama", first_label),
                        first_data.get("fakultas", ""),
                        test_pdf,
                        f"TEST_{first_data.get('attachment_name', 'test.pdf')}",
                        sender_name,
                        body_extra=body_extra,
                        require_auth=require_auth,
                    )
                    if ok:
                        st.success(f"✅ Test terkirim ke {test_to}")
                    else:
                        st.error(f"❌ {msg}")

    with col_send:
        if st.button("📨 Kirim semua email", type="primary", key="ppm_btn_send_all"):
            if require_auth and (not user or not password):
                st.error("Karena AUTH aktif, isi email pengirim dan password SMTP.")
            else:
                smtp_config = {
                    "host": host, "port": port,
                    "user": user, "password": password,
                    "use_tls": use_tls, "require_auth": require_auth,
                    "sender_name": sender_name,
                }
                prog      = st.progress(0, text="Mengirim…")
                status_ph = st.empty()

                def prog_cb(cur, tot, nama, status):
                    if tot:
                        prog.progress(cur / tot, text=f"[{cur}/{tot}] {nama}")
                    status_ph.caption(f"**{status}** — {nama}")

                results = send_all_emails(smtp_config, pdf_data, progress_callback=prog_cb, body_extra=body_extra)
                st.session_state.email_results = results
                prog.progress(1.0, text="Selesai")
                st.rerun()


# ── Session state ─────────────────────────────────────────────────────────────

for k, v in {
    "df": None, "email_results": None,
    "pdf_cache_dir": None, "pdf_last_success": None,
    "uploaded_file_token": None,
    "ppm_smtp_host": "smtp.gmail.com",
    "ppm_smtp_port": 587,
    "ppm_smtp_tls": True,
    "ppm_smtp_require_auth": True,
    "ppm_sender_name": "LPPM Universitas Syiah Kuala",
}.items():
    if k not in st.session_state:
        st.session_state[k] = v


# ═══════════════════════════════════════════════════════════════════════════
# TAB LAYOUT
# ═══════════════════════════════════════════════════════════════════════════
tab1, tab2, tab3, tab4 = st.tabs([
    "📤 Upload Data",
    "📊 Preview Data",
    "📄 Generate PDF",
    "✉️ Kirim Email",
])

# ══════════════════════════════════════════════════
# TAB 1 — Upload Data
# ══════════════════════════════════════════════════
with tab1:
    st.subheader("Upload File Excel")

    col_up1, col_up2 = st.columns(2)

    # ── File utama ────────────────────────────────
    with col_up1:
        st.markdown("##### 📋 Data Proposal Utama")
        uploaded_main = st.file_uploader(
            "File Excel data proposal (.xlsx)",
            type=["xlsx"],
            key="uploader_main",
            help="Kolom wajib: No. Proposal, Kode Skema, Nama, NIP, Fakultas Ketua, Judul, Dana Disetujui (Rp.), Penetapan LPPM",
        )
        st.info("""
**Kolom wajib:**
- `Nama`, `NIP`, `Fakultas Ketua`
- `No. Proposal`, `Kode Skema`, `Judul`
- `Dana Disetujui (Rp.)` *(boleh kosong untuk Tidak Didanai)*
- `Penetapan LPPM` *(Didanai / Tidak Didanai)*
        """)

    # ── File email ────────────────────────────────
    with col_up2:
        st.markdown("##### 📧 Data Email (Opsional)")
        uploaded_email = st.file_uploader(
            "File Excel NIP + Email (.xlsx)",
            type=["xlsx"],
            key="uploader_email",
            help="Cukup 2 kolom: NIP dan Email",
        )
        st.info("""
**Format file email:**
- Kolom `NIP` — harus cocok dengan data utama
- Kolom `Email` — alamat email pengusul

File ini akan di-*merge* ke data utama berdasarkan NIP.
        """)

    # ── Proses upload ─────────────────────────────
    if uploaded_main:
        file_token = f"{uploaded_main.name}|{uploaded_main.size}"
        email_token = f"{uploaded_email.name}|{uploaded_email.size}" if uploaded_email else ""
        combined_token = file_token + "|" + email_token
        is_new = combined_token != st.session_state.uploaded_file_token

        if is_new:
            try:
                REQUIRED = [
                    "No. Proposal", "Kode Skema", "Nama", "NIP",
                    "Fakultas Ketua", "Judul", "Penetapan LPPM",
                ]
                try:
                    df = pd.read_excel(uploaded_main, engine="openpyxl", dtype={"NIP": "string"})
                except Exception:
                    uploaded_main.seek(0)
                    df = pd.read_excel(uploaded_main, engine="openpyxl")

                missing = [c for c in REQUIRED if c not in df.columns]
                if missing:
                    st.error(f"❌ Kolom berikut tidak ditemukan: **{', '.join(missing)}**")
                else:
                    # Merge email jika ada
                    if uploaded_email:
                        try:
                            df_email = pd.read_excel(uploaded_email, engine="openpyxl", dtype={"nip": "string"})
                            df_email.columns = df_email.columns.str.strip().str.lower()
                            if "nip" in df_email.columns and "email" in df_email.columns:
                                df_email = df_email.rename(columns={"nip": "NIP", "email": "Email"})
                                df_email = df_email[["NIP", "Email"]].dropna(subset=["NIP"])
                                df_email["NIP"] = df_email["NIP"].astype(str).str.strip()
                                df["NIP"] = df["NIP"].astype(str).str.strip()
                                df = df.merge(df_email, on="NIP", how="left")
                                st.success(f"✅ File email di-merge: **{df['Email'].notna().sum():,}** baris memiliki email.")
                            else:
                                st.warning("⚠️ File email tidak memiliki kolom NIP dan Email yang sesuai. Diabaikan.")
                        except Exception as e:
                            st.warning(f"⚠️ Gagal membaca file email: {e}") 
                    else:
                        if "Email" not in df.columns:
                            df["Email"] = ""

                    df = postprocess_dataframe(df)
                    st.session_state.df = df
                    st.session_state.uploaded_file_token = combined_token
                    _remove_pdf_cache_dir()
                    st.session_state.email_results = None
                    st.success(f"✅ Data berhasil dimuat! **{len(df):,}** baris proposal.")
            except Exception as e:
                st.error(f"❌ Gagal membaca file: {e}")

        if st.session_state.df is not None:
            df = st.session_state.df
            grp = df.groupby(["_nip_key", "Nama", "Fakultas Ketua"], dropna=False)

            n_orang   = grp.ngroups
            n_didanai = (df["Penetapan LPPM"] == "Didanai").sum()
            n_tidak   = (df["Penetapan LPPM"] == "Tidak Didanai").sum()
            n_email   = df["Email"].notna().sum() if "Email" in df.columns else 0

            c1, c2, c3, c4, c5 = st.columns(5)
            for col, num, lbl, clr in [
                (c1, len(df),      "Total Proposal",    "#1F4E79"),
                (c2, n_orang,      "Pengusul Unik",     "#1F4E79"),
                (c3, n_didanai,    "Didanai",           "#28a745"),
                (c4, n_tidak,      "Tidak Didanai",     "#dc3545"),
                (c5, n_email,      "Email Tersedia",    "#1F4E79"),
            ]:
                col.markdown(f"""
                <div class="stat-card">
                    <div class="num" style="color:{clr}">{num:,}</div>
                    <div class="lbl">{lbl}</div>
                </div>""", unsafe_allow_html=True)

    elif st.session_state.df is not None:
        st.success("✅ Data sudah dimuat. Lihat tab **Preview Data**.")


# ══════════════════════════════════════════════════
# TAB 2 — Preview Data
# ══════════════════════════════════════════════════
with tab2:
    if st.session_state.df is None:
        st.info("⬆️ Upload file terlebih dahulu di tab **Upload Data**.")
    else:
        df = st.session_state.df
        st.subheader("Preview Seluruh Data")

        fc1, fc2, fc3 = st.columns([2, 2, 2])
        with fc1:
            fak_list = sorted(df["Fakultas Ketua"].dropna().unique().tolist())
            fak_filter = st.multiselect("Filter Fakultas", fak_list)
        with fc2:
            status_filter = st.multiselect("Filter Penetapan LPPM", ["Didanai", "Tidak Didanai"])
        with fc3:
            nama_search = st.text_input("Cari Nama", placeholder="Ketik sebagian nama...")

        filtered = df.copy()
        if fak_filter:
            filtered = filtered[filtered["Fakultas Ketua"].isin(fak_filter)]
        if status_filter:
            filtered = filtered[filtered["Penetapan LPPM"].isin(status_filter)]
        if nama_search:
            filtered = filtered[filtered["Nama"].str.contains(nama_search, case=False, na=False)]

        DANA_COL = "Dana Disetujui\n(Rp.)"
        show_cols = ["Nama", "NIP", "Fakultas Ketua", "No. Proposal", "Kode Skema",
                     "Judul", DANA_COL, "Penetapan LPPM"]
        show_cols = [c for c in show_cols if c in filtered.columns]

        st.caption(f"Menampilkan **{len(filtered):,}** dari **{len(df):,}** baris")
        st.dataframe(filtered[show_cols], use_container_width=True, height=480)

        st.markdown("---")
        st.subheader("Ringkasan per Pengusul")
        summary = (
            df.groupby(["_nip_key", "Nama", "NIP", "Fakultas Ketua"], dropna=False)
            .agg(
                jumlah_proposal=("No. Proposal", "count"),
                didanai=("Penetapan LPPM", lambda x: (x == "Didanai").sum()),
                tidak_didanai=("Penetapan LPPM", lambda x: (x == "Tidak Didanai").sum()),
            )
            .reset_index()
            .sort_values("jumlah_proposal", ascending=False)
        )
        if "Email" in df.columns:
            email_map = (
                df.groupby(["_nip_key", "Nama", "Fakultas Ketua"], dropna=False)["Email"]
                .first().reset_index()
            )
            summary = summary.merge(email_map, on=["_nip_key", "Nama", "Fakultas Ketua"], how="left")

        st.dataframe(summary.drop(columns=["_nip_key"], errors="ignore"), use_container_width=True, height=400)


# ══════════════════════════════════════════════════
# TAB 3 — Generate PDF
# ══════════════════════════════════════════════════
with tab3:
    if st.session_state.df is None:
        st.info("⬆️ Upload file terlebih dahulu di tab **Upload Data**.")
    else:
        df = st.session_state.df
        st.subheader("Generate PDF Surat Pengumuman")

        # Preview satu orang
        st.markdown("#### 🔍 Preview PDF per pengusul")
        uniq = df.drop_duplicates(["_nip_key", "Nama", "Fakultas Ketua"], keep="first")
        label_list = sorted([recipient_label_from_row(r) for _, r in uniq.iterrows()])
        selected_label = st.selectbox("Pilih pengusul:", label_list)

        if selected_label:
            row0 = uniq[uniq.apply(recipient_label_from_row, axis=1) == selected_label].iloc[0]
            subset = df[
                (df["_nip_key"] == row0["_nip_key"]) &
                (df["Nama"] == row0["Nama"]) &
                (df["Fakultas Ketua"] == row0["Fakultas Ketua"])
            ]
            first = subset.iloc[0]
            nip_disp = preserve_nip_raw(first.get("NIP", "")) or "-"

            st.markdown(f"""
| Field | Nilai |
|---|---|
| **Nama** | {first['Nama']} |
| **NIP** | {nip_disp} |
| **Fakultas** | {clean_val(first.get('Fakultas Ketua', '-'))} |
| **Jumlah Proposal** | {len(subset)} |
            """)

            col_prev, _ = st.columns([2, 4])
            with col_prev:
                if st.button("📄 Generate PDF Preview"):
                    with st.spinner("Membuat PDF..."):
                        rows = subset.to_dict("records")
                        pdf_bytes = build_pdf_for_person(
                            first["Nama"], nip_disp,
                            clean_val(first.get("Fakultas Ketua", "-")), rows
                        )
                    fname = safe_pdf_basename(nip_disp, first["Nama"])
                    st.download_button(
                        label="⬇️ Download PDF Preview",
                        data=pdf_bytes,
                        file_name=f"Preview_{fname}",
                        mime="application/pdf",
                    )
                    st.success("✅ PDF berhasil dibuat!")

        st.markdown("---")
        st.markdown("#### 🚀 Generate Semua PDF")
        n_pdf = df.groupby(["_nip_key", "Nama", "Fakultas Ketua"], dropna=False).ngroups
        st.info(f"Akan dibuat **{n_pdf:,} file PDF** — satu per kombinasi **NIP + Nama + Fakultas**.")

        if st.button("⚡ Generate Semua PDF", type="primary"):
            progress    = st.progress(0, text="Memulai proses...")
            status_text = st.empty()

            def _on_prog(cur, tot, nama):
                if tot:
                    progress.progress(cur / tot, text=f"[{cur}/{tot}] {nama}")
                    status_text.caption(f"Memproses: **{nama}**")

            _remove_pdf_cache_dir()
            cache_dir = tempfile.mkdtemp(prefix="ppm_reviewer_")
            st.session_state.pdf_cache_dir = cache_dir

            with st.spinner("Generating PDFs..."):
                start    = time.time()
                pdf_data = generate_all_pdfs(df, progress_callback=_on_prog, output_dir=cache_dir)
                elapsed  = time.time() - start

            save_pdf_manifest(cache_dir, pdf_data)
            st.session_state.pdf_last_success = (
                f"**{n_pdf:,} PDF** selesai ({elapsed:.1f} dtk). "
                "Unduh ZIP atau per file di bawah."
            )
            progress.progress(1.0, text="✅ Selesai!")
            status_text.success("Generate selesai!")

        if st.session_state.get("pdf_last_success") and _pdf_job_ready():
            st.success(st.session_state.pdf_last_success)

        if _pdf_job_ready():
            st.markdown("---")
            _fragment_batch_downloads()


# ══════════════════════════════════════════════════
# TAB 4 — Kirim Email
# ══════════════════════════════════════════════════
with tab4:
    if st.session_state.df is None:
        st.info("⬆️ Upload file terlebih dahulu di tab **Upload Data**.")
    elif not _pdf_job_ready():
        st.warning("⚠️ Selesaikan **Generate Semua PDF** di tab **Generate PDF** terlebih dahulu.")
    else:
        pdf_data    = _get_pdf_data() or {}
        n_with_email = sum(1 for d in pdf_data.values() if is_valid_email(d.get("email", "")))
        n_no_email   = len(pdf_data) - n_with_email

        st.subheader("Kirim Email ke Pengusul")

        c1, c2, c3 = st.columns(3)
        for col, num, lbl, clr in [
            (c1, len(pdf_data),  "Total PDF Siap Kirim", "#1F4E79"),
            (c2, n_with_email,   "Memiliki Email",       "#28a745"),
            (c3, n_no_email,     "Tanpa Email",          "#dc3545"),
        ]:
            col.markdown(f"""<div class="stat-card">
                <div class="num" style="color:{clr}">{num:,}</div>
                <div class="lbl">{lbl}</div>
            </div>""", unsafe_allow_html=True)

        if n_with_email == 0:
            st.warning("⚠️ Belum ada email valid. Upload file email di tab **Upload Data** terlebih dahulu.")

        st.markdown("---")
        st.markdown("#### ⚙️ Konfigurasi SMTP")

        with st.expander("📧 Pengaturan Server Email", expanded=True):
            sc1, sc2 = st.columns(2)
            with sc1:
                st.text_input("SMTP Host", placeholder="smtp.gmail.com", key="ppm_smtp_host")
                st.number_input("SMTP Port", min_value=1, max_value=65535, key="ppm_smtp_port")
                st.checkbox("Gunakan STARTTLS", key="ppm_smtp_tls")
                st.checkbox("Gunakan login SMTP (AUTH)", key="ppm_smtp_require_auth")
            with sc2:
                st.text_input("Email Pengirim", placeholder="youremail@gmail.com", key="ppm_smtp_user")
                st.text_input("Password / App Password", type="password", key="ppm_smtp_password")
                st.text_input("Nama Pengirim", key="ppm_sender_name")

        st.markdown("---")
        st.markdown("#### ✉️ Pesan tambahan (opsional)")
        st.text_area(
            "Teks ini disisipkan di badan email setelah salam, sebelum narasi utama.",
            height=100,
            placeholder="Contoh: Mohon konfirmasi penerimaan paling lambat …",
            key="ppm_email_extra_note",
        )

        st.markdown("---")
        if n_with_email > 0:
            st.info(f"Siap mengirim ke **{n_with_email}** penerima (tanpa email akan dilewati otomatis).")
            _fragment_email_send()
        else:
            st.warning("Tambahkan file email di tab **Upload Data** untuk menggunakan fitur ini.")

        # Hasil pengiriman
        if st.session_state.email_results:
            st.markdown("---")
            st.subheader("📊 Hasil Pengiriman Email")
            res_df = pd.DataFrame(st.session_state.email_results)

            ok_count   = (res_df["status"] == "ok").sum()
            skip_count = (res_df["status"] == "skip").sum()
            err_count  = (res_df["status"] == "error").sum()

            r1, r2, r3 = st.columns(3)
            for col, num, lbl, clr in [
                (r1, ok_count,   "Berhasil Terkirim",    "#28a745"),
                (r2, skip_count, "Dilewati (No Email)",  "#6c757d"),
                (r3, err_count,  "Gagal",                "#dc3545"),
            ]:
                col.markdown(f"""<div class="stat-card">
                    <div class="num" style="color:{clr}">{num}</div>
                    <div class="lbl">{lbl}</div>
                </div>""", unsafe_allow_html=True)

            st.dataframe(res_df, use_container_width=True)
            csv = res_df.to_csv(index=False).encode("utf-8")
            st.download_button(
                "⬇️ Download Laporan Pengiriman (CSV)",
                data=csv,
                file_name="laporan_pengiriman_ppm.csv",
                mime="text/csv",
            )
