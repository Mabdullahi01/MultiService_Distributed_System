import cv2
import numpy as np
import pymupdf

QUESTIONS_PER_EXAM = 4
COVER_PAGES = 1
PAGES_PER_SHEET = COVER_PAGES + QUESTIONS_PER_EXAM
GRAY = (0.5, 0.5, 0.5)


class ScanError(ValueError):
    pass


def _render_grayscale(page, zoom):
    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csRGB, alpha=False)
    image = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(pixmap.height, pixmap.width, 3)
    return cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)


def _decode(grayscale, page, zoom, offset=(0, 0)):
    found, values, points, _ = cv2.QRCodeDetector().detectAndDecodeMulti(grayscale)
    if not found or points is None:
        return set(), []
    rects = []
    for qr_points in points:
        qr_points = qr_points.reshape(-1, 2) + offset
        left, right = qr_points[:, 0].min(), qr_points[:, 0].max()
        top, bottom = qr_points[:, 1].min(), qr_points[:, 1].max()
        side = max(right - left, bottom - top) * 1.1
        center_x, center_y = (left + right) / 2, (top + bottom) / 2
        rects.append(pymupdf.Rect(
            page.rect.x0 + (center_x - side / 2) / zoom,
            page.rect.y0 + (center_y - side / 2) / zoom,
            page.rect.x0 + (center_x + side / 2) / zoom,
            page.rect.y0 + (center_y + side / 2) / zoom,
        ))
    return {v for v in values if v}, rects


def _detect_qr_codes(page):
    for zoom in (2, 3):
        values, rects = _decode(_render_grayscale(page, zoom), page, zoom)
        if values:
            return values, rects

    zoom = 3
    grayscale = _render_grayscale(page, zoom)
    height, width = grayscale.shape
    ch, cw = height // 3, width // 3
    all_values, all_rects = set(), []
    for y in (0, height - ch):
        for x in (0, width - cw):
            values, rects = _decode(grayscale[y:y + ch, x:x + cw], page, zoom, offset=(x, y))
            all_values |= values
            all_rects += rects
    return all_values, all_rects


def _remove_qr_codes(page, rects):
    for _ in range(3):
        if not rects:
            return
        for rect in rects:
            page.add_redact_annot(rect, fill=GRAY)
        page.apply_redactions(images=pymupdf.PDF_REDACT_IMAGE_PIXELS)
        _, rects = _detect_qr_codes(page)
    if rects:
        raise ScanError(f"could not remove the QR codes of page {page.number + 1}")


def process_scan(pdf_bytes):
    try:
        document = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise ScanError(f"the file is not a valid PDF ({exc})")

    with document:
        if document.page_count == 0 or document.page_count % PAGES_PER_SHEET:
            raise ScanError(f"the scan has {document.page_count} pages, which is not a multiple of "
                            f"{PAGES_PER_SHEET} (cover + {QUESTIONS_PER_EXAM} questions per sheet)")

        pages, warnings, errors = [], [], []
        for start in range(0, document.page_count, PAGES_PER_SHEET):
            sheet_number = start // PAGES_PER_SHEET + 1
            sheet_values, sheet_pages = set(), []

            for offset in range(PAGES_PER_SHEET):
                page_index = start + offset
                single = pymupdf.open()
                single.insert_pdf(document, from_page=page_index, to_page=page_index)
                page = single[0]
                values, rects = _detect_qr_codes(page)
                if not values:
                    warnings.append(f"page {page_index + 1}: no readable QR code")
                sheet_values |= values
                if offset < COVER_PAGES:
                    single.close()
                    continue
                _remove_qr_codes(page, rects)
                png = page.get_pixmap(matrix=pymupdf.Matrix(1.5, 1.5),
                                      colorspace=pymupdf.csRGB, alpha=False).tobytes("png")
                sheet_pages.append({
                    "question_number": offset - COVER_PAGES + 1,
                    "page_pdf": single.tobytes(garbage=3, deflate=True),
                    "page_png": png,
                })
                single.close()

            if len(sheet_values) != 1:
                found = ", ".join(sorted(sheet_values)) or "none"
                errors.append(f"sheet {sheet_number} (pages {start + 1}-{start + PAGES_PER_SHEET}): "
                              f"expected one QR value, found {found}")
                continue
            value = sheet_values.pop()
            if not value.isdigit():
                errors.append(f"sheet {sheet_number}: QR value '{value}' is not a sheet identifier")
                continue
            for p in sheet_pages:
                p["sheet_id"] = int(value)
            pages.extend(sheet_pages)

        if errors:
            raise ScanError("; ".join(errors))
        return pages, warnings
