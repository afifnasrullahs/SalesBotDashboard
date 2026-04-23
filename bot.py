import csv
import asyncio
import logging
import os
import re
from pathlib import Path
from threading import Lock
from typing import Dict, List, Tuple

from dotenv import load_dotenv
from openpyxl import Workbook, load_workbook
from telegram import Update
from telegram.ext import ApplicationBuilder, CommandHandler, ContextTypes, MessageHandler, filters

FORM_TEMPLATE = """[IDENTITAS]
Tanggal:
Nama Sales:
Outlet:
PIC:
No HP:
Jam IN:
Jam Out:
Lokasi:

[AKTIVITAS]
Produk Ditawarkan:
Status: Order/Tidak

[PENJUALAN]
Nilai Order:
Detail Produk:

[ALASAN]
Jika tidak order:

[NEXT ACTION]
Follow up:
"""

EXAMPLE_FILLED_FORM = """[IDENTITAS]
Tanggal: 23-04-2026
Nama Sales: Budi
Outlet: Toko Maju
PIC: Pak Andi
No HP: 081234567890
Jam IN: 09:00
Jam Out: 17:00
Lokasi: Bandung

[AKTIVITAS]
Produk Ditawarkan: Minuman Energi 250ml
Status: Order

[PENJUALAN]
Nilai Order: 750000
Detail Produk: 5 dus Minuman Energi 250ml

[ALASAN]
Jika tidak order:

[NEXT ACTION]
Follow up: Konfirmasi repeat order minggu depan
"""

CSV_COLUMNS = [
    "tanggal",
    "nama_sales",
    "outlet",
    "pic",
    "no_hp",
    "jam_in",
    "jam_out",
    "lokasi",
    "produk_ditawarkan",
    "status",
    "nilai_order",
    "detail_produk",
    "alasan_tidak_order",
    "next_action",
]

CSV_READ_ALIASES: Dict[str, List[str]] = {
    "tanggal": ["tanggal"],
    "nama_sales": ["nama_sales", "nama"],
    "outlet": ["outlet"],
    "pic": ["pic"],
    "no_hp": ["no_hp", "nohp", "nomor_hp", "nomor_telepon"],
    "jam_in": ["jam_in", "jamin"],
    "jam_out": ["jam_out", "jamout"],
    "lokasi": ["lokasi"],
    "produk_ditawarkan": ["produk_ditawarkan"],
    "status": ["status"],
    "nilai_order": ["nilai_order"],
    "detail_produk": ["detail_produk"],
    "alasan_tidak_order": ["alasan_tidak_order", "jika_tidak_order"],
    "next_action": ["next_action", "follow_up"],
}

BASE_REQUIRED_FIELDS = ["tanggal", "nama_sales", "outlet", "status"]

FIELD_ALIASES = {
    "tanggal": "tanggal",
    "nama_sales": "nama_sales",
    "nama": "nama_sales",
    "outlet": "outlet",
    "pic": "pic",
    "no_hp": "no_hp",
    "nohp": "no_hp",
    "nomor_hp": "no_hp",
    "nomor_telepon": "no_hp",
    "jam_in": "jam_in",
    "jamin": "jam_in",
    "jam_out": "jam_out",
    "jamout": "jam_out",
    "lokasi": "lokasi",
    "produk_ditawarkan": "produk_ditawarkan",
    "status": "status",
    "nilai_order": "nilai_order",
    "detail_produk": "detail_produk",
    "jika_tidak_order": "alasan_tidak_order",
    "alasan_tidak_order": "alasan_tidak_order",
    "follow_up": "next_action",
    "next_action": "next_action",
    "aktivitas_produk_ditawarkan": "produk_ditawarkan",
    "aktivitas_status": "status",
    "penjualan_nilai_order": "nilai_order",
    "penjualan_detail_produk": "detail_produk",
    "alasan_jika_tidak_order": "alasan_tidak_order",
    "alasan_alasan_tidak_order": "alasan_tidak_order",
    "next_action_follow_up": "next_action",
    "next_action_next_action": "next_action",
}

CSV_LOCK = Lock()


def normalize_key(raw_key: str) -> str:
    key = re.sub(r"[^a-z0-9]+", "_", raw_key.strip().lower())
    return key.strip("_")


def normalize_status(raw_status: str) -> str:
    cleaned = raw_status.strip().lower()
    if cleaned in {"order", "ya", "yes"}:
        return "Order"
    if cleaned in {"tidak", "tidak order", "no", "belum"}:
        return "Tidak"
    if cleaned in {"", "order/tidak", "order atau tidak", "-"}:
        return ""
    return raw_status.strip()


def is_placeholder(value: str) -> bool:
    cleaned = value.strip().lower()
    return cleaned in {"", "-", "...", "isi", "isi di sini", "n/a"}


def parse_form(text: str) -> Tuple[Dict[str, str], List[str]]:
    parsed: Dict[str, str] = {
        "tanggal": "",
        "nama_sales": "",
        "outlet": "",
        "pic": "",
        "no_hp": "",
        "jam_in": "",
        "jam_out": "",
        "lokasi": "",
        "produk_ditawarkan": "",
        "status": "",
        "nilai_order": "",
        "detail_produk": "",
        "alasan_tidak_order": "",
        "next_action": "",
    }

    current_section = ""
    lines = text.replace("\r", "").split("\n")

    for raw_line in lines:
        line = raw_line.strip()
        if not line:
            continue

        section_match = re.fullmatch(r"\[(.+?)\]", line)
        if section_match:
            current_section = normalize_key(section_match.group(1))
            continue

        if ":" not in line:
            continue

        key_part, value_part = line.split(":", 1)
        normalized_key = normalize_key(key_part)
        alias_key = normalized_key

        if alias_key not in FIELD_ALIASES and current_section:
            alias_key = f"{current_section}_{normalized_key}"

        canonical_key = FIELD_ALIASES.get(alias_key)
        if not canonical_key:
            continue

        value = value_part.strip()
        if canonical_key == "status":
            value = normalize_status(value)
        elif is_placeholder(value):
            value = ""

        parsed[canonical_key] = value

    missing: List[str] = []
    for field in BASE_REQUIRED_FIELDS:
        if not parsed.get(field):
            missing.append(field)

    status_value = parsed.get("status", "")
    if status_value and status_value not in {"Order", "Tidak"}:
        missing.append("status (isi Order atau Tidak)")

    if status_value == "Order":
        if not parsed.get("nilai_order"):
            missing.append("nilai_order")
        if not parsed.get("detail_produk"):
            missing.append("detail_produk")

    if status_value == "Tidak" and not parsed.get("alasan_tidak_order"):
        missing.append("alasan_tidak_order")

    if status_value == "Tidak" and not parsed.get("nilai_order"):
        parsed["nilai_order"] = "0"

    return parsed, missing


def first_non_empty_value(source_row: Dict[str, str], aliases: List[str]) -> str:
    for key in aliases:
        value = source_row.get(key)
        if value is None:
            continue
        text_value = str(value).strip()
        if text_value:
            return text_value
    return ""


def map_source_row(source_row: Dict[str, str]) -> Dict[str, str]:
    mapped_row: Dict[str, str] = {}
    for target_column, aliases in CSV_READ_ALIASES.items():
        mapped_row[target_column] = first_non_empty_value(source_row, aliases)

    mapped_row["status"] = normalize_status(mapped_row.get("status", ""))
    if mapped_row["status"] == "Tidak" and not mapped_row.get("nilai_order"):
        mapped_row["nilai_order"] = "0"

    return mapped_row


def migrate_csv_schema_if_needed(csv_path: Path) -> None:
    if not csv_path.exists():
        return

    with csv_path.open("r", newline="", encoding="utf-8-sig") as csv_file:
        reader = csv.DictReader(csv_file)
        current_columns = reader.fieldnames or []
        if not current_columns:
            current_rows: List[Dict[str, str]] = []
        else:
            current_rows = list(reader)

    if current_columns == CSV_COLUMNS:
        return

    compatible = any(
        any(alias in current_columns for alias in aliases)
        for aliases in CSV_READ_ALIASES.values()
    )
    if not compatible and current_columns:
        raise ValueError("Kolom CSV saat ini tidak dikenali untuk migrasi otomatis")

    migrated_rows = [map_source_row(row) for row in current_rows]
    temp_csv_path = csv_path.with_suffix(csv_path.suffix + ".tmp")

    with temp_csv_path.open("w", newline="", encoding="utf-8") as csv_file:
        writer = csv.DictWriter(csv_file, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        for migrated_row in migrated_rows:
            writer.writerow(migrated_row)

    temp_csv_path.replace(csv_path)


def migrate_xlsx_schema_if_needed(xlsx_path: Path) -> None:
    if not xlsx_path.exists():
        return

    workbook = load_workbook(xlsx_path)
    worksheet = workbook.active

    header_values = [cell.value for cell in worksheet[1]] if worksheet.max_row >= 1 else []
    normalized_header = [str(value).strip() if value is not None else "" for value in header_values]
    while normalized_header and normalized_header[-1] == "":
        normalized_header.pop()

    if normalized_header == CSV_COLUMNS:
        workbook.close()
        return

    compatible = any(
        any(alias in normalized_header for alias in aliases)
        for aliases in CSV_READ_ALIASES.values()
    )
    if not compatible and normalized_header:
        workbook.close()
        raise ValueError("Kolom XLSX saat ini tidak dikenali untuk migrasi otomatis")

    migrated_rows: List[Dict[str, str]] = []
    if normalized_header:
        for row_values in worksheet.iter_rows(min_row=2, values_only=True):
            source_row: Dict[str, str] = {}
            for index, column_name in enumerate(normalized_header):
                value = row_values[index] if index < len(row_values) else ""
                source_row[column_name] = "" if value is None else str(value)

            if any(str(value).strip() for value in source_row.values()):
                migrated_rows.append(map_source_row(source_row))

    worksheet_title = worksheet.title or "sales_data"
    workbook.close()

    new_workbook = Workbook()
    new_worksheet = new_workbook.active
    new_worksheet.title = worksheet_title
    new_worksheet.append(CSV_COLUMNS)
    for migrated_row in migrated_rows:
        new_worksheet.append([migrated_row.get(column, "") for column in CSV_COLUMNS])
    new_workbook.save(xlsx_path)
    new_workbook.close()


def append_to_csv(csv_path: Path, row: Dict[str, str]) -> None:
    csv_path.parent.mkdir(parents=True, exist_ok=True)

    with CSV_LOCK:
        migrate_csv_schema_if_needed(csv_path)
        file_exists = csv_path.exists()
        with csv_path.open("a", newline="", encoding="utf-8") as csv_file:
            writer = csv.DictWriter(csv_file, fieldnames=CSV_COLUMNS)
            if not file_exists:
                writer.writeheader()
            writer.writerow(row)


def append_to_xlsx(xlsx_path: Path, row: Dict[str, str]) -> None:
    xlsx_path.parent.mkdir(parents=True, exist_ok=True)

    with CSV_LOCK:
        migrate_xlsx_schema_if_needed(xlsx_path)
        if xlsx_path.exists():
            workbook = load_workbook(xlsx_path)
            worksheet = workbook.active
        else:
            workbook = Workbook()
            worksheet = workbook.active
            worksheet.title = "sales_data"
            worksheet.append(CSV_COLUMNS)

        worksheet.append([row.get(column, "") for column in CSV_COLUMNS])
        workbook.save(xlsx_path)
        workbook.close()


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    del context
    if not update.message:
        return

    text = (
        "Halo, saya bot input aktivitas sales.\n\n"
        "Kirim perintah berikut:\n"
        "/form - kirim template form\n"
        "/contoh - contoh pengisian\n"
        "/help - bantuan"
    )
    await update.message.reply_text(text)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await start_command(update, context)


async def form_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    del context
    if not update.message:
        return

    await update.message.reply_text(
        "Silakan copy template di bawah, isi semua bagian yang diperlukan, lalu kirim kembali sebagai chat biasa.\n\n"
        + FORM_TEMPLATE
    )


async def contoh_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    del context
    if not update.message:
        return

    await update.message.reply_text("Contoh pengisian:\n\n" + EXAMPLE_FILLED_FORM)


def build_csv_row(parsed_form: Dict[str, str]) -> Dict[str, str]:
    row = {column: parsed_form.get(column, "").strip() for column in CSV_COLUMNS}
    row["status"] = normalize_status(row.get("status", ""))
    if row["status"] == "Tidak" and not row.get("nilai_order"):
        row["nilai_order"] = "0"
    return row


async def text_form_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.message or not update.message.text:
        return

    parsed_form, missing_fields = parse_form(update.message.text)
    if missing_fields:
        human_missing = ", ".join(missing_fields)
        await update.message.reply_text(
            "Form belum lengkap atau format belum sesuai.\n"
            f"Bagian yang perlu diperbaiki: {human_missing}.\n\n"
            "Kirim /form untuk melihat template lagi."
        )
        return

    csv_path = context.bot_data.get("csv_path")
    if not isinstance(csv_path, Path):
        await update.message.reply_text("Konfigurasi CSV belum benar. Hubungi admin bot.")
        return

    xlsx_path = context.bot_data.get("xlsx_path")
    if xlsx_path is not None and not isinstance(xlsx_path, Path):
        await update.message.reply_text("Konfigurasi XLSX belum benar. Hubungi admin bot.")
        return

    try:
        row = build_csv_row(parsed_form)
        append_to_csv(csv_path, row)
    except Exception:
        logging.exception("Failed to append row to CSV")
        await update.message.reply_text(
            "Terjadi kesalahan saat menyimpan data ke CSV. Coba kirim ulang beberapa saat lagi."
        )
        return

    warning_message = ""
    if isinstance(xlsx_path, Path):
        try:
            append_to_xlsx(xlsx_path, row)
        except Exception:
            logging.exception("Failed to append row to XLSX")
            warning_message = "\nCatatan: Sinkronisasi ke XLSX gagal, tetapi data sudah aman di CSV."

    await update.message.reply_text(
        "Data form berhasil disimpan ke CSV. Terima kasih." + warning_message
    )


def main() -> None:
    load_dotenv()

    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN belum diisi. Cek file .env")

    csv_filename = os.getenv("CSV_FILE", "data_sales.csv").strip() or "data_sales.csv"
    csv_path = Path(csv_filename).expanduser().resolve()
    xlsx_filename = os.getenv("XLSX_FILE", "").strip()
    xlsx_path = Path(xlsx_filename).expanduser().resolve() if xlsx_filename else None

    logging.basicConfig(
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
        level=logging.INFO,
    )

    application = ApplicationBuilder().token(token).build()
    application.bot_data["csv_path"] = csv_path
    application.bot_data["xlsx_path"] = xlsx_path

    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("form", form_command))
    application.add_handler(CommandHandler("contoh", contoh_command))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_form_handler))

    # Python 3.14 no longer creates a default event loop on the main thread.
    try:
        asyncio.get_event_loop()
    except RuntimeError:
        asyncio.set_event_loop(asyncio.new_event_loop())

    application.run_polling()


if __name__ == "__main__":
    main()
