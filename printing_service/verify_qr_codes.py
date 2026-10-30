import sys
from collections import defaultdict

import cv2
import numpy as np
import pymupdf

PAGES_PER_SHEET = 5


def read_page_qr_values(page):
    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(2, 2), colorspace=pymupdf.csRGB, alpha=False)
    image = np.frombuffer(pixmap.samples, dtype=np.uint8).reshape(pixmap.height, pixmap.width, 3)
    grayscale = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    found, values, _, _ = cv2.QRCodeDetector().detectAndDecodeMulti(grayscale)
    return {v for v in values if v} if found else set()


def main(paths):
    sheets_by_value = defaultdict(list)
    problems = []

    for path in paths:
        with pymupdf.open(path) as document:
            if document.page_count % PAGES_PER_SHEET:
                problems.append(f"{path}: {document.page_count} pages is not a multiple of {PAGES_PER_SHEET}")
            for start in range(0, document.page_count, PAGES_PER_SHEET):
                sheet_number = start // PAGES_PER_SHEET + 1
                sheet_values = set()
                for page_index in range(start, min(start + PAGES_PER_SHEET, document.page_count)):
                    values = read_page_qr_values(document[page_index])
                    if not values:
                        problems.append(f"{path}: page {page_index + 1} has no readable QR code")
                    sheet_values |= values
                if len(sheet_values) > 1:
                    problems.append(f"{path}: sheet {sheet_number} has different QR values {sorted(sheet_values)}")
                for value in sheet_values:
                    sheets_by_value[value].append((path, sheet_number))
                print(f"{path}  sheet {sheet_number:3}: QR = {', '.join(sorted(sheet_values)) or '-'}")

    for value, sheets in sheets_by_value.items():
        if len(sheets) > 1:
            where = ", ".join(f"{p} sheet {n}" for p, n in sheets)
            problems.append(f"QR value '{value}' is used by {len(sheets)} sheets: {where}")

    print()
    print(f"{sum(len(s) for s in sheets_by_value.values())} sheets checked, "
          f"{len(sheets_by_value)} distinct QR values.")
    if problems:
        print("PROBLEMS FOUND:")
        for problem in problems:
            print("  -", problem)
        return 1
    print("OK: every page is readable and every sheet has a unique QR code.")
    return 0


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("usage: python verify_qr_codes.py file.pdf [file.pdf ...]")
        sys.exit(2)
    sys.exit(main(sys.argv[1:]))
