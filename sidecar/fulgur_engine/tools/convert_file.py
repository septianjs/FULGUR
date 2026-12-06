"""Instant Format Conversion (`convert_file`): konversi lokal non-destruktif."""

from __future__ import annotations

import shutil
import subprocess
import tempfile
import textwrap
import zipfile
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from ..security import SecurityViolationError, non_destructive_output_path, validate_allowed_path
from .search_files import _extract_pdf_text


SUPPORTED_INPUTS = {".docx", ".pptx", ".xlsx", ".jpg", ".jpeg", ".png", ".pdf"}
SUPPORTED_TARGETS = {"pdf", "docx", "pptx", "xlsx", "jpg", "jpeg", "png"}

OFFICE_INPUTS = {".docx", ".pptx", ".xlsx"}
IMAGE_INPUTS = {".jpg", ".jpeg", ".png"}


def find_libreoffice() -> str | None:
    for candidate in (
        shutil.which("soffice"),
        shutil.which("libreoffice"),
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    ):
        if candidate and Path(candidate).exists():
            return str(candidate)
    return None


def _convert_image_with_pillow(source: Path, target: Path, target_fmt: str) -> str:
    from PIL import Image  # type: ignore

    with Image.open(source) as img:
        if target_fmt in ("pdf", "jpg", "jpeg"):
            converted = img.convert("RGB")
        else:
            converted = img.convert("RGBA") if img.mode in ("RGBA", "LA", "P") else img.convert("RGB")

        fmt_name = "PDF" if target_fmt == "pdf" else ("JPEG" if target_fmt in ("jpg", "jpeg") else "PNG")
        save_kwargs: dict[str, Any] = {}
        if fmt_name == "PDF":
            save_kwargs["resolution"] = 100.0
        elif fmt_name == "JPEG":
            save_kwargs["quality"] = 92
        converted.save(str(target), fmt_name, **save_kwargs)

    return "pillow"


def _convert_via_libreoffice(source: Path, target: Path, target_fmt: str) -> str:
    soffice = find_libreoffice()
    if not soffice:
        raise RuntimeError("LibreOffice (soffice) tidak ditemukan di sistem.")

    with tempfile.TemporaryDirectory(prefix="fulgur_conv_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        cmd = [soffice, "--headless"]
        if source.suffix.lower() == ".pdf" and target_fmt in ("docx", "pptx", "xlsx"):
            infilter = {
                "docx": "writer_pdf_import",
                "pptx": "impress_pdf_import",
                "xlsx": "calc_pdf_import",
            }[target_fmt]
            cmd.extend([f"--infilter={infilter}"])

        lo_fmt = "jpg" if target_fmt == "jpeg" else target_fmt
        cmd.extend(["--convert-to", lo_fmt, "--outdir", str(tmp_path), str(source)])

        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=90,
            check=False,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"Konversi LibreOffice gagal: {proc.stderr.strip() or proc.stdout.strip() or proc.returncode}"
            )

        expected = tmp_path / f"{source.stem}.{lo_fmt}"
        if not expected.exists():
            produced = list(tmp_path.glob(f"*.{lo_fmt}"))
            if not produced:
                raise RuntimeError("LibreOffice selesai namun berkas keluaran tidak ditemukan.")
            expected = produced[0]

        shutil.move(str(expected), str(target))

    return "libreoffice"


def _convert_pdf_to_image(source: Path, target: Path, target_fmt: str) -> str:
    # 1. Coba PyMuPDF jika tersedia
    try:
        import fitz  # type: ignore
        from PIL import Image  # type: ignore

        with fitz.open(str(source)) as doc:
            if len(doc) == 0:
                raise RuntimeError("PDF kosong.")
            pix = doc[0].get_pixmap(dpi=150)
            img = Image.frombytes("RGB", [pix.width, pix.height], pix.samples)
            fmt_name = "JPEG" if target_fmt in ("jpg", "jpeg") else "PNG"
            img.save(str(target), fmt_name)
        return "pymupdf"
    except ImportError:
        pass

    # 2. Coba LibreOffice Draw headless
    if find_libreoffice():
        return _convert_via_libreoffice(source, target, target_fmt)

    raise RuntimeError(
        "Konversi PDF ke gambar memerlukan LibreOffice atau PyMuPDF."
    )


def _write_minimal_docx(text: str, target: Path) -> None:
    paragraphs = [line.strip() for line in text.splitlines() if line.strip()] or ["(Dokumen kosong)"]
    para_xml = "".join(
        f"<w:p><w:r><w:t xml:space=\"preserve\">{escape(p)}</w:t></w:r></w:p>"
        for p in paragraphs
    )
    document_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{para_xml}<w:sectPr/></w:body>"
        "</w:document>"
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/word/document.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
        "</Types>"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="word/document.xml"/>'
        "</Relationships>"
    )

    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types)
        zf.writestr("_rels/.rels", rels_xml)
        zf.writestr("word/document.xml", document_xml)


def _convert_pdf_to_office_fallback(source: Path, target: Path, target_fmt: str) -> str:
    text = _extract_pdf_text(source)
    if target_fmt == "docx":
        _write_minimal_docx(text, target)
        return "python-ooxml"

    if target_fmt == "xlsx":
        import openpyxl  # type: ignore

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Extracted PDF"
        lines = [line.strip() for line in text.splitlines() if line.strip()] or ["(Dokumen kosong)"]
        for idx, line in enumerate(lines, start=1):
            ws.cell(row=idx, column=1, value=line)
        wb.save(str(target))
        return "openpyxl"

    if target_fmt == "pptx":
        from pptx import Presentation  # type: ignore

        prs = Presentation()
        layout = prs.slide_layouts[1]
        chunks = textwrap.wrap(text or "(Dokumen kosong)", width=600) or ["(Dokumen kosong)"]
        for idx, chunk in enumerate(chunks[:15], start=1):
            slide = prs.slides.add_slide(layout)
            slide.shapes.title.text = f"{source.stem} - Halaman {idx}"
            slide.placeholders[1].text = chunk
        prs.save(str(target))
        return "python-pptx"

    raise RuntimeError(f"Konversi ke {target_fmt} belum didukung tanpa LibreOffice.")


def convert_file(
    allowed_folders: list[str] | None = None,
    *,
    source_path: str,
    target_format: str,
) -> dict[str, Any]:
    """Konversi berkas lokal (DOCX/PPTX/XLSX/JPG/PNG <-> PDF) secara non-destruktif."""
    source = validate_allowed_path(
        source_path,
        allowed_folders,
        must_exist=True,
        must_be_file=True,
    )

    src_ext = source.suffix.lower()
    tgt_fmt = str(target_format or "").strip().lower().lstrip(".")
    if tgt_fmt == "jpeg":
        tgt_fmt = "jpg"

    if src_ext not in SUPPORTED_INPUTS:
        raise SecurityViolationError(
            f"Format sumber '{src_ext}' belum didukung. Format yang didukung: {', '.join(sorted(SUPPORTED_INPUTS))}."
        )
    if tgt_fmt not in SUPPORTED_TARGETS:
        raise SecurityViolationError(
            f"Format tujuan '{tgt_fmt}' belum didukung. Format yang didukung: {', '.join(sorted(SUPPORTED_TARGETS))}."
        )
    if src_ext.lstrip(".") == tgt_fmt or (src_ext == ".jpeg" and tgt_fmt == "jpg"):
        raise SecurityViolationError("Format tujuan sama dengan format berkas asli.")

    target = non_destructive_output_path(source, tgt_fmt)

    # Jalur konversi
    if src_ext in IMAGE_INPUTS and tgt_fmt in ("pdf", "jpg", "png"):
        engine_used = _convert_image_with_pillow(source, target, tgt_fmt)
    elif src_ext in OFFICE_INPUTS and tgt_fmt == "pdf":
        engine_used = _convert_via_libreoffice(source, target, "pdf")
    elif src_ext == ".pdf" and tgt_fmt in ("jpg", "png"):
        engine_used = _convert_pdf_to_image(source, target, tgt_fmt)
    elif src_ext == ".pdf" and tgt_fmt in ("docx", "pptx", "xlsx"):
        if find_libreoffice():
            try:
                engine_used = _convert_via_libreoffice(source, target, tgt_fmt)
            except Exception:
                engine_used = _convert_pdf_to_office_fallback(source, target, tgt_fmt)
        else:
            engine_used = _convert_pdf_to_office_fallback(source, target, tgt_fmt)
    else:
        # Office <-> Office lain via LibreOffice
        engine_used = _convert_via_libreoffice(source, target, tgt_fmt)

    return {
        "ok": True,
        "source_path": str(source),
        "source_name": source.name,
        "target_path": str(target),
        "target_name": target.name,
        "target_format": tgt_fmt,
        "engine": engine_used,
        "non_destructive": True,
        "size_bytes": target.stat().st_size if target.exists() else 0,
    }
