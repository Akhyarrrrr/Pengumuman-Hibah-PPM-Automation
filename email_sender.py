import re
import smtplib
from email import encoders
from email.mime.base import MIMEBase
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from pdf_generator import load_pdf_entry_bytes


def is_valid_email(email: str) -> bool:
    if not email or email in ("-", "nan", "None", ""):
        return False
    pattern = r"^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$"
    return bool(re.match(pattern, email.strip()))


def send_email(
    smtp_host: str,
    smtp_port: int,
    smtp_user: str,
    smtp_password: str,
    use_tls: bool,
    recipient_email: str,
    recipient_name: str,
    fakultas: str,
    pdf_bytes: bytes,
    attachment_name: str,
    sender_name: str = "LPPM Universitas Syiah Kuala",
    body_extra: str = "",
    require_auth: bool = True,
):
    msg = MIMEMultipart()
    from_addr = (smtp_user or "").strip()
    msg["From"] = f"{sender_name} <{from_addr}>" if from_addr else sender_name
    msg["To"] = recipient_email
    msg["Subject"] = f"Pengumuman Hasil Seleksi Hibah PPM PTNBH USK 2026 - {recipient_name}"

    extra = (body_extra or "").strip()
    extra_block = f"\n{extra}\n" if extra else ""

    body = f"""Yth. {recipient_name}
{fakultas}
Universitas Syiah Kuala
{extra_block}
Sehubungan dengan telah selesainya proses seleksi proposal Program Hibah Kompetitif Penelitian dan Pengabdian kepada Masyarakat sumber dana PTNBH USK pendanaan tahun 2026, maka bersama ini kami sampaikan hasil seleksi tersebut melalui lampiran surat ini.

Informasi status pendanaan proposal dapat diakses melalui akun SIMPPM (simppm.usk.ac.id) masing-masing pengusul pada menu "rekap pengusul".

Lembaga Penelitian dan Pengabdian kepada Masyarakat Universitas Syiah Kuala menyampaikan terima kasih kepada seluruh pengusul yang telah berpartisipasi, serta mengucapkan selamat kepada para pelaksana/penerima pendanaan.

Selanjutnya perlu kami sampaikan bahwa mekanisme penyaluran dana dapat dilihat pada link berikut:
https://lppm.usk.ac.id/wp-content/uploads/2026/06/805.-Pengumuman-Pelaksana-Penerima-Hibah-PPM-Dana-PTNBH-2026.pdf

Hormat kami,
{sender_name}
"""
    msg.attach(MIMEText(body, "plain", "utf-8"))

    part = MIMEBase("application", "octet-stream")
    part.set_payload(pdf_bytes)
    encoders.encode_base64(part)
    part.add_header("Content-Disposition", f'attachment; filename="{attachment_name}"')
    msg.attach(part)

    server = smtplib.SMTP(smtp_host, smtp_port, timeout=30)
    try:
        server.ehlo()
        if use_tls:
            server.starttls()
            server.ehlo()
        auth_supported = bool(server.has_extn("auth"))
        if require_auth:
            if not auth_supported:
                return False, "SMTP AUTH extension not supported by server"
            server.login(smtp_user, smtp_password)
        elif auth_supported and smtp_user and smtp_password:
            server.login(smtp_user, smtp_password)

        sender_addr = from_addr or "no-reply@localhost"
        server.sendmail(sender_addr, recipient_email, msg.as_string())
        return True, "Berhasil dikirim"
    except Exception as e:
        return False, str(e)
    finally:
        try:
            server.quit()
        except Exception:
            pass


def send_all_emails(smtp_config: dict, pdf_data_dict: dict, progress_callback=None, body_extra: str = "") -> list:
    results = []
    total = len(pdf_data_dict)

    for i, (_label, data) in enumerate(pdf_data_dict.items()):
        nama = data.get("nama", "")
        email = data.get("email", "-")

        if not is_valid_email(email):
            status, msg = "skip", "Email tidak tersedia"
        else:
            attachment_name = data.get("attachment_name") or f"Pengumuman_PPM_{str(nama).replace(' ', '_')}.pdf"
            pdf_bytes = load_pdf_entry_bytes(data)
            if not pdf_bytes:
                status, msg = "error", "File PDF tidak ditemukan di disk"
                results.append({"nama": nama, "nip": data.get("nip", "-"), "email": email, "status": status, "pesan": msg})
                if progress_callback:
                    progress_callback(i + 1, total, nama, status)
                continue

            ok, msg = send_email(
                smtp_host=smtp_config["host"],
                smtp_port=smtp_config["port"],
                smtp_user=smtp_config["user"],
                smtp_password=smtp_config["password"],
                use_tls=smtp_config.get("use_tls", True),
                recipient_email=email,
                recipient_name=nama,
                fakultas=data.get("fakultas", ""),
                pdf_bytes=pdf_bytes,
                attachment_name=attachment_name,
                sender_name=smtp_config.get("sender_name", "LPPM Universitas Syiah Kuala"),
                body_extra=body_extra,
                require_auth=smtp_config.get("require_auth", True),
            )
            status = "ok" if ok else "error"

        results.append({"nama": nama, "nip": data.get("nip", "-"), "email": email, "status": status, "pesan": msg})
        if progress_callback:
            progress_callback(i + 1, total, nama, status)

    return results
