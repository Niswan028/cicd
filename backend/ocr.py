"""Optional local OCR module (FR-6.1 .. FR-6.5). Runs strictly offline when IO initiates."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

from backend.config import DEFAULT_OCR_CONFIDENCE_THRESHOLD, OCR_EXTRACT_DIR


def is_tesseract_available() -> bool:
    return shutil.which("tesseract") is not None


def run_local_ocr_for_file(
    conn: Any, case_id: int, file_row: dict[str, Any], file_path: Path,
    confidence_threshold: float = DEFAULT_OCR_CONFIDENCE_THRESHOLD,
) -> dict[str, Any]:
    """
    Page-by-page local OCR storing separate extract labeled 'processed extract (OCR)'.
    Gracefully reports if local Tesseract binary is unavailable (optional FR-6).
    """
    if not is_tesseract_available():
        return {
            "status": "OCR_ENGINE_MISSING",
            "message": "Optional local OCR engine (Tesseract) is not installed on this computer. File remains safely marked 'needs OCR' (FR-6.1). Install Tesseract offline to enable page-by-page OCR.",
            "pages_processed": 0,
        }

    import pytesseract
    from PIL import Image

    out_dir = OCR_EXTRACT_DIR / f"case_{case_id}" / f"file_{file_row['id']}"
    out_dir.mkdir(parents=True, exist_ok=True)
    pages_out = []

    if file_path.suffix.lower() == ".pdf":
        import fitz

        doc = fitz.open(str(file_path))
        for idx in range(len(doc)):
            pix = doc[idx].get_pixmap(dpi=200)
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            res = _ocr_image(img, idx + 1, out_dir, confidence_threshold, pytesseract)
            pages_out.append(res)
        doc.close()
    else:
        img = Image.open(file_path)
        pages_out.append(_ocr_image(img, 1, out_dir, confidence_threshold, pytesseract))

    with conn.cursor() as cur:
        for p in pages_out:
            cur.execute(
                """
                INSERT INTO ocr_pages
                    (case_id, file_id, page_number, extracted_text, confidence_score,
                     flagged_low_confidence, extract_file_path)
                VALUES (%s,%s,%s,%s,%s,%s,%s)
                ON CONFLICT (file_id, page_number) DO UPDATE
                SET extracted_text=EXCLUDED.extracted_text, confidence_score=EXCLUDED.confidence_score,
                    flagged_low_confidence=EXCLUDED.flagged_low_confidence, processed_at=NOW()
                """,
                (case_id, file_row["id"], p["page_number"], p["text"], p["confidence"], p["flagged"], p["extract_path"]),
            )
            cur.execute(
                """
                INSERT INTO generic_documents (case_id, file_id, source_file, source_ref, content_text, is_ocr, ocr_confidence)
                VALUES (%s,%s,%s,%s,%s,TRUE,%s)
                """,
                (case_id, file_row["id"], file_row["file_name"], f"OCR Page {p['page_number']}",
                 f"processed extract (OCR)\n{p['text']}", p["confidence"]),
            )
    return {"status": "COMPLETED", "pages_processed": len(pages_out), "pages": pages_out}


def _ocr_image(img: Any, page_num: int, out_dir: Path, threshold: float, pytesseract: Any) -> dict[str, Any]:
    data = pytesseract.image_to_data(img, output_type=pytesseract.Output.DICT)
    words = []
    confs = []
    for txt, conf in zip(data["text"], data["conf"]):
        if str(txt).strip():
            words.append(str(txt).strip())
            try:
                cval = float(conf)
                if cval >= 0:
                    confs.append(cval)
            except ValueError:
                pass
    text = " ".join(words)
    avg_conf = round(sum(confs) / len(confs), 2) if confs else 0.0
    flagged = avg_conf < threshold
    epath = out_dir / f"page_{page_num}_ocr_extract.txt"
    epath.write_text(
        f"processed extract (OCR) | Page {page_num} | Confidence: {avg_conf}%\n{'='*50}\n{text}\n",
        encoding="utf-8",
    )
    return {"page_number": page_num, "text": text, "confidence": avg_conf, "flagged": flagged, "extract_path": str(epath)}
