import io
import json
import re
from pathlib import Path

import pandas as pd
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER, TA_JUSTIFY, TA_LEFT
from reportlab.lib.pagesizes import A4, landscape
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import (
    Image,
    LongTable,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

_BASE = Path(__file__).resolve().parent
LOGO_PATH = _BASE / "logo.png"
MANIFEST_FILENAME = "ppm_pdf_manifest.json"
ZIP_FILENAME = "semua_pengumuman_ppm.zip"

LINK_URL = "https://lppm.usk.ac.id/wp-content/uploads/2026/06/805.-Pengumuman-Pelaksana-Penerima-Hibah-PPM-Dana-PTNBH-2026.pdf"
LINK_SHORT = "lppm.usk.ac.id/pengumuman-hibah-ppm-2026"


# ── Manifest helpers ──────────────────────────────────────────────────────────

def _manifest_row(label: str, entry: dict) -> dict:
    return {
        "label": label,
        "nip": str(entry.get("nip", "-")),
        "nama": str(entry.get("nama", "")),
        "fakultas": str(entry.get("fakultas", "-")),
        "email": str(entry.get("email", "-")),
        "proposal_count": int(entry.get("proposal_count", 0)),
        "attachment_name": str(entry.get("attachment_name", "")),
        "pdf_path": str(entry.get("pdf_path", "")),
    }


def save_pdf_manifest(output_dir, pdf_data_dict: dict) -> None:
    root = Path(output_dir)
    root.mkdir(parents=True, exist_ok=True)
    entries = [_manifest_row(lbl, e) for lbl, e in pdf_data_dict.items()]
    payload = {"version": 1, "count": len(entries), "entries": entries}
    path = root / MANIFEST_FILENAME
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def load_pdf_manifest(output_dir) -> dict | None:
    root = Path(output_dir)
    path = root / MANIFEST_FILENAME
    if not path.is_file():
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None
    out = {}
    for row in payload.get("entries", []):
        label = row.get("label")
        if not label:
            continue
        out[label] = {k: v for k, v in row.items() if k != "label"}
    return out or None


def load_pdf_entry_bytes(entry) -> bytes:
    path = entry.get("pdf_path")
    if path:
        p = Path(path)
        if p.is_file():
            return p.read_bytes()
    raw = entry.get("pdf")
    return raw if raw is not None else b""


# ── Data helpers ──────────────────────────────────────────────────────────────

def preserve_nip_raw(val) -> str:
    if pd.isna(val) or val is None:
        return ""
    if isinstance(val, float):
        if val.is_integer():
            return str(int(val))
        s = str(val).strip()
        return s.rstrip("0").rstrip(".") if "." in s else s
    s = str(val).strip()
    if s.lower() in ("nan", "none", "-", ""):
        return ""
    if re.fullmatch(r"\d+\.0", s):
        return s[:-2]
    return s


def clean_val(val) -> str:
    if pd.isna(val) or str(val).strip() in ("-", "", "nan", "NaN", "None"):
        return "-"
    return str(val).strip()


def format_dana(val) -> str:
    """Format angka dana ke Rp. x.xxx.xxx atau '-' jika kosong."""
    try:
        if pd.isna(val):
            return "-"
        n = int(float(val))
        return f"Rp. {n:,}".replace(",", ".")
    except (ValueError, TypeError):
        return "-"


def escape_xml(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def truncate(text: str, max_chars: int = 1800) -> str:
    if len(text) > max_chars:
        return text[:max_chars] + " ...[berlanjut]"
    return text


def postprocess_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()

    # Normalisasi kolom Email
    if "Email" in out.columns:
        out["Email"] = (
            out["Email"]
            .map(lambda x: "" if pd.isna(x) else str(x).strip())
            .replace({"nan": "", "None": ""})
        )

    # Normalisasi NIP
    if "NIP" in out.columns:
        cleaned = out["NIP"].map(preserve_nip_raw)
        out["NIP"] = cleaned
        keys = []
        for idx, n in cleaned.items():
            ns = str(n).strip() if pd.notna(n) and str(n).strip() else ""
            keys.append(ns if ns else f"__NO_NIP_{idx}")
        out["_nip_key"] = keys

    return out


def recipient_label_from_row(row) -> str:
    nip = preserve_nip_raw(row.get("NIP", "")) or "-"
    nama = row.get("Nama", "") or ""
    fak = row.get("Fakultas Ketua", "") or ""
    if pd.isna(nama):
        nama = ""
    if pd.isna(fak):
        fak = ""
    return f"{nama} — NIP {nip} — {fak}"


def safe_pdf_basename(nip: str, nama: str, max_each: int = 60) -> str:
    def part(x):
        s = re.sub(r"[^\w\-.]+", "_", str(x), flags=re.UNICODE).strip("_")
        return (s or "x")[:max_each]
    n = part(nip if nip and nip != "-" else "unknown_nip")
    m = part(nama)
    return f"Pengumuman_PPM_{n}_{m}.pdf"


# ── PDF builder ───────────────────────────────────────────────────────────────

def build_pdf_for_person(nama: str, nip: str, fakultas: str, rows: list) -> bytes:
    buffer = io.BytesIO()
    PAGE = A4  # portrait untuk surat resmi

    doc = SimpleDocTemplate(
        buffer,
        pagesize=PAGE,
        rightMargin=2.0 * cm,
        leftMargin=2.5 * cm,
        topMargin=1.8 * cm,
        bottomMargin=2.0 * cm,
    )

    styles = getSampleStyleSheet()

    s_normal = ParagraphStyle(
        "s_normal", parent=styles["Normal"],
        fontName="Helvetica", fontSize=10, leading=15,
    )
    s_title = ParagraphStyle(
        "s_title", parent=styles["Normal"],
        fontName="Helvetica-Bold", fontSize=13, leading=18,
        alignment=TA_CENTER, spaceAfter=4,
    )
    s_subtitle = ParagraphStyle(
        "s_subtitle", parent=styles["Normal"],
        fontName="Helvetica", fontSize=10, leading=14,
        alignment=TA_CENTER, spaceAfter=2,
    )
    s_info_label = ParagraphStyle(
        "s_info_label", parent=styles["Normal"],
        fontName="Helvetica-Bold", fontSize=10, leading=14,
    )
    s_info_val = ParagraphStyle(
        "s_info_val", parent=styles["Normal"],
        fontName="Helvetica", fontSize=10, leading=14,
    )
    s_body = ParagraphStyle(
        "s_body", parent=styles["Normal"],
        fontName="Helvetica", fontSize=10, leading=16,
        alignment=TA_JUSTIFY, spaceAfter=6,
    )
    s_cell = ParagraphStyle(
        "s_cell", parent=styles["Normal"],
        fontName="Helvetica", fontSize=8.5, leading=11,
        wordWrap="CJK",
    )
    s_cell_center = ParagraphStyle(
        "s_cell_center", parent=styles["Normal"],
        fontName="Helvetica", fontSize=8.5, leading=11,
        alignment=TA_CENTER, wordWrap="CJK",
    )
    s_hdr = ParagraphStyle(
        "s_hdr", parent=styles["Normal"],
        fontName="Helvetica-Bold", fontSize=9, leading=12,
        alignment=TA_CENTER, textColor=colors.white,
    )
    s_footer = ParagraphStyle(
        "s_footer", parent=styles["Normal"],
        fontName="Helvetica", fontSize=9.5, leading=14,
        alignment=TA_JUSTIFY,
    )
    s_link = ParagraphStyle(
        "s_link", parent=styles["Normal"],
        fontName="Helvetica", fontSize=9.5, leading=14,
        textColor=colors.HexColor("#1F4E79"),
    )

    story = []

# ── Header: Logo saja di tengah ──────────────────────────────────────────────
    if LOGO_PATH.is_file() and LOGO_PATH.stat().st_size > 0:
        logo_w = 5 * cm
        logo_h = 3 * cm
        logo = Image(str(LOGO_PATH), width=logo_w, height=logo_h)
        logo.hAlign = "LEFT"
        story.append(logo)
        
    # Garis pemisah header
    story.append(Table(
        [[""]],
        colWidths=[doc.width],
        rowHeights=[2],
        style=TableStyle([
            ("LINEABOVE", (0, 0), (-1, -1), 1.5, colors.HexColor("#1F4E79")),
            ("LINEBELOW", (0, 0), (-1, -1), 0.5, colors.HexColor("#1F4E79")),
            ("TOPPADDING", (0, 0), (-1, -1), 0),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 0),
        ])
    ))
    story.append(Spacer(1, 0.35 * cm))

    # ── Info penerima ─────────────────────────────────────────────────────────
    info_data = [
        [Paragraph("Kepada Yth.", s_info_label), Paragraph(f": {escape_xml(str(nama))}", s_info_val)],
        [Paragraph("NIP", s_info_label), Paragraph(f": {escape_xml(str(nip))}", s_info_val)],
        [Paragraph("Fakultas", s_info_label), Paragraph(f": {escape_xml(str(fakultas))}", s_info_val)],
        [Paragraph("Universitas", s_info_label), Paragraph(": Universitas Syiah Kuala", s_info_val)],
    ]
    info_tbl = Table(info_data, colWidths=[3.8 * cm, None])
    info_tbl.setStyle(TableStyle([
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]))
    story.append(info_tbl)
    story.append(Spacer(1, 0.4 * cm))

    # ── Narasi pembuka ────────────────────────────────────────────────────────
    story.append(Paragraph(
        "Sehubungan dengan telah selesainya proses seleksi proposal Program Hibah Kompetitif "
        "Penelitian dan Pengabdian kepada Masyarakat sumber dana PTNBH USK pendanaan tahun 2026, "
        "maka bersama ini kami sampaikan hasil seleksi tersebut sebagai berikut:",
        s_body,
    ))
    story.append(Spacer(1, 0.3 * cm))

    # ── Tabel proposal ────────────────────────────────────────────────────────
    # Lebar kolom (total ~ doc.width = A4 - margins ≈ 16.5 cm)
    col_w = [2.2 * cm, 2.2 * cm, 6.8 * cm, 2.8 * cm, 2.5 * cm]

    header_row = [
        Paragraph("No. Proposal", s_hdr),
        Paragraph("Kode Skema", s_hdr),
        Paragraph("Judul", s_hdr),
        Paragraph("Dana Disetujui (Rp.)", s_hdr),
        Paragraph("Penetapan LPPM", s_hdr),
    ]
    table_data = [header_row]

    for row in rows:
        dana_raw = row.get("Dana Disetujui\n(Rp.)", None)
        penetapan = clean_val(row.get("Penetapan LPPM", "-"))

        # Jika tidak didanai, dana = "-"
        if penetapan == "Tidak Didanai":
            dana_str = "-"
        else:
            dana_str = format_dana(dana_raw)

        # Warna teks Penetapan
        if penetapan == "Didanai":
            pen_style = ParagraphStyle(
                "pen_ok", parent=s_cell_center,
                textColor=colors.HexColor("#155724"),
                fontName="Helvetica-Bold",
            )
        elif penetapan == "Tidak Didanai":
            pen_style = ParagraphStyle(
                "pen_no", parent=s_cell_center,
                textColor=colors.HexColor("#721c24"),
                fontName="Helvetica-Bold",
            )
        else:
            pen_style = s_cell_center

        table_data.append([
            Paragraph(escape_xml(clean_val(row.get("No. Proposal", "-"))), s_cell_center),
            Paragraph(escape_xml(clean_val(row.get("Kode Skema", "-"))), s_cell_center),
            Paragraph(escape_xml(truncate(clean_val(row.get("Judul", "-")), 400)), s_cell),
            Paragraph(escape_xml(dana_str), s_cell_center),
            Paragraph(escape_xml(penetapan), pen_style),
        ])

    tbl = LongTable(table_data, colWidths=col_w, repeatRows=1, splitByRow=True)
    tbl.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#1F4E79")),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#AAAAAA")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#EBF3FB")]),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
        ("SPLITLAST", (0, 0), (-1, -1), 1),
    ]))
    story.append(tbl)
    story.append(Spacer(1, 0.5 * cm))

    # ── Narasi penutup ────────────────────────────────────────────────────────
    story.append(Paragraph(
        "Informasi status pendanaan proposal dapat diakses melalui akun SIMPPM "
        "(<b>simppm.usk.ac.id</b>) masing-masing pengusul pada menu <b>\"rekap pengusul\"</b>.",
        s_footer,
    ))
    story.append(Spacer(1, 0.3 * cm))

    story.append(Paragraph(
        "Lembaga Penelitian dan Pengabdian kepada Masyarakat Universitas Syiah Kuala "
        "menyampaikan terima kasih kepada seluruh pengusul yang telah berpartisipasi, "
        "serta mengucapkan selamat kepada para pelaksana/penerima pendanaan.",
        s_footer,
    ))
    story.append(Spacer(1, 0.3 * cm))

    story.append(Paragraph(
        "Selanjutnya perlu kami sampaikan bahwa mekanisme penyaluran dana dapat dilihat pada "
        f"link berikut: <a href=\"{LINK_URL}\" color=\"#1F4E79\"><u>{LINK_SHORT}</u></a>",
        s_footer,
    ))

    doc.build(story)
    buffer.seek(0)
    return buffer.read()


# ── Batch generate ────────────────────────────────────────────────────────────

def generate_all_pdfs(df: pd.DataFrame, progress_callback=None, output_dir=None) -> dict:
    """1 PDF per (NIP + Nama + Fakultas Ketua)."""
    if "_nip_key" not in df.columns:
        df = postprocess_dataframe(df)

    out_root = Path(output_dir) if output_dir else None
    if out_root:
        out_root.mkdir(parents=True, exist_ok=True)

    result = {}
    grouped = df.groupby(["_nip_key", "Nama", "Fakultas Ketua"], dropna=False, sort=False)
    total = grouped.ngroups
    used_filenames: set = set()

    for i, (_keys, group) in enumerate(grouped, start=1):
        first = group.iloc[0]
        nama = str(first.get("Nama", "") or "")
        nip = preserve_nip_raw(first.get("NIP", "")) or "-"
        fakultas = clean_val(first.get("Fakultas Ketua", "-"))
        email = clean_val(first.get("Email", "-"))
        rows = group.to_dict("records")

        pdf_bytes = build_pdf_for_person(nama, nip, fakultas, rows)
        label = recipient_label_from_row(first)
        fname = safe_pdf_basename(nip, nama)

        # Hindari duplikat filename
        stem = Path(fname).stem
        unique_fname = fname
        n_try = 0
        while unique_fname in used_filenames:
            n_try += 1
            unique_fname = f"{stem}_{n_try}.pdf"
        used_filenames.add(unique_fname)

        entry = {
            "nip": nip,
            "nama": nama,
            "fakultas": fakultas,
            "email": email,
            "proposal_count": len(rows),
            "attachment_name": unique_fname,
        }
        if out_root:
            dest = out_root / unique_fname
            dest.write_bytes(pdf_bytes)
            entry["pdf_path"] = str(dest.resolve())
        else:
            entry["pdf"] = pdf_bytes

        result[label] = entry
        if progress_callback:
            progress_callback(i, total, nama)

    return result
