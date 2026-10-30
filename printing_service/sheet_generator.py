from io import BytesIO
from pathlib import Path

import pymupdf
import qrcode

TEMPLATE_PATH = Path(__file__).resolve().parent / "Exam-template.pdf"
QUESTIONS_PER_EXAM = 4


def add_page_titles(document, title: str) -> None:
    for page in document:
        margin = min(36, page.rect.width * 0.08)
        title_box = pymupdf.Rect(margin, 18, page.rect.width - margin, 48)
        remaining_space = page.insert_textbox(
            title_box,
            title,
            fontsize=12,
            fontname="helv",
            align=pymupdf.TEXT_ALIGN_CENTER,
        )
        if remaining_space < 0:
            raise ValueError(f"Title does not fit on page {page.number + 1}.")


def make_qr_png(value: str) -> bytes:
    if not value:
        raise ValueError("QR code content must not be empty.")
    image_data = BytesIO()
    qrcode.make(value).save(image_data, format="PNG")
    return image_data.getvalue()


def add_qr_code_to_pages(document, qr_png: bytes) -> None:
    for page in document:
        margin = 18
        size = min(72, page.rect.width - 2 * margin, page.rect.height - 2 * margin)
        corner_positions = (
            (margin, margin),
            (page.rect.width - margin - size, margin),
            (margin, page.rect.height - margin - size),
            (page.rect.width - margin - size, page.rect.height - margin - size),
        )
        for x, y in corner_positions:
            page.insert_image(pymupdf.Rect(x, y, x + size, y + size), stream=qr_png)


def pages_per_sheet() -> int:
    with pymupdf.open(TEMPLATE_PATH) as template:
        return template.page_count


def generate_sheets_pdf(sheet_ids, title: str) -> bytes:
    output = pymupdf.open()
    with pymupdf.open(TEMPLATE_PATH) as template:
        for sheet_id in sheet_ids:
            sheet = pymupdf.open()
            sheet.insert_pdf(template)
            add_page_titles(sheet, title)
            add_qr_code_to_pages(sheet, make_qr_png(str(sheet_id)))
            output.insert_pdf(sheet)
            sheet.close()
    data = output.tobytes(garbage=3, deflate=True)
    output.close()
    return data
