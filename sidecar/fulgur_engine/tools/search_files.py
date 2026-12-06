"""Smart File Search (`search_files`) dengan pencocokan nama fleksibel & pemindaian cepat."""

from __future__ import annotations

import os
import re
import time
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from ..config import get_default_user_folders, normalize_folders, resolve_folder_candidates
from ..security import is_protected_system_path, resolve_allowed_dirs, validate_allowed_path


SKIP_DIRS_LOWER = {
    ".git",
    "node_modules",
    "vendor",
    "target",
    "dist",
    "build",
    ".next",
    ".nuxt",
    ".cache",
    ".gradle",
    ".cargo",
    ".rustup",
    "__pycache__",
    ".venv",
    "venv",
    "__macosx",
    "appdata",
    "application data",
    "local settings",
    "cookies",
    "nethood",
    "printhood",
    "recent",
    "sendto",
    "templates",
    "start menu",
    "virtualbox vms",
    "vmlogs",
    "genshin impact game",
    "$recycle.bin",
    "system volume information",
    "$windows.~tmp",
    "config.msi",
    "windows",
    "program files",
    "program files (x86)",
    "programdata",
}

TEXT_EXTENSIONS = {".txt", ".md", ".csv", ".json", ".log", ".xml", ".yaml", ".yml"}
CONTENT_SEARCH_EXTENSIONS = {".pdf", ".docx", ".xlsx", ".txt", ".md", ".csv"}
MAX_READ_BYTES = 1_500_000
MAX_CONTENT_FILES = 150
MAX_CONTENT_SECONDS = 3.5
MAX_SCAN_SECONDS = 8.0

# Atribut file cloud OneDrive (hindari unduhan paksa saat memindai isi teks)
FILE_ATTRIBUTE_OFFLINE = 0x00001000
FILE_ATTRIBUTE_RECALL_ON_OPEN = 0x00040000
FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS = 0x00400000

SEP_RE = re.compile(r"[-_.\s()\[\]]+")


def _normalize_text(text: str) -> str:
    return SEP_RE.sub(" ", text.lower()).strip()


def _compact_text(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", text.lower())


def _is_cloud_only_placeholder(stat_result: os.stat_result) -> bool:
    attrs = getattr(stat_result, "st_file_attributes", 0)
    return bool(attrs & (FILE_ATTRIBUTE_OFFLINE | FILE_ATTRIBUTE_RECALL_ON_OPEN | FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS))


def _extract_docx_text(path: Path) -> str:
    try:
        import docx  # type: ignore

        doc = docx.Document(str(path))
        parts = [p.text for p in doc.paragraphs if p.text]
        for table in doc.tables:
            for row in table.rows:
                parts.append(" ".join(cell.text.strip() for cell in row.cells if cell.text.strip()))
        return "\n".join(parts)
    except ImportError:
        pass
    except Exception:
        return ""

    # Fallback stdlib OOXML XML parser
    try:
        with zipfile.ZipFile(path, "r") as zf:
            if "word/document.xml" not in zf.namelist():
                return ""
            xml_bytes = zf.read("word/document.xml")
        root = ET.fromstring(xml_bytes)
        texts = [elem.text for elem in root.iter() if elem.tag.endswith("}t") and elem.text]
        return " ".join(texts)
    except Exception:
        return ""


def _extract_pdf_text(path: Path) -> str:
    try:
        from pypdf import PdfReader  # type: ignore

        reader = PdfReader(str(path))
        return "\n".join((page.extract_text() or "") for page in reader.pages[:40])
    except ImportError:
        pass
    except Exception:
        pass

    try:
        import fitz  # type: ignore

        with fitz.open(str(path)) as doc:
            return "\n".join(page.get_text() for page in doc[:40])
    except ImportError:
        pass
    except Exception:
        pass

    # Fallback ringan untuk PDF teks sederhana / stream literal
    try:
        raw = path.read_bytes()[:MAX_READ_BYTES]
        decoded = raw.decode("latin-1", errors="ignore")
        literals = re.findall(r"\(([^()]{2,200})\)", decoded)
        if literals:
            return " ".join(literals)
        return decoded
    except Exception:
        return ""


def _extract_xlsx_text(path: Path) -> str:
    try:
        import openpyxl  # type: ignore

        wb = openpyxl.load_workbook(str(path), read_only=True, data_only=True)
        chunks: list[str] = []
        for sheet in wb.worksheets[:10]:
            for row in sheet.iter_rows(max_row=200, values_only=True):
                vals = [str(v) for v in row if v is not None]
                if vals:
                    chunks.append(" ".join(vals))
        wb.close()
        return "\n".join(chunks)
    except Exception:
        return ""


def extract_searchable_text(path: Path) -> str:
    ext = path.suffix.lower()
    if ext in TEXT_EXTENSIONS:
        try:
            if path.stat().st_size > MAX_READ_BYTES:
                return path.read_bytes()[:MAX_READ_BYTES].decode("utf-8", errors="ignore")
            return path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            return ""
    if ext == ".docx":
        return _extract_docx_text(path)
    if ext == ".pdf":
        return _extract_pdf_text(path)
    if ext == ".xlsx":
        return _extract_xlsx_text(path)
    return ""


def _build_snippet(text: str, keyword: str, radius: int = 75) -> str:
    if not text or not keyword:
        return ""
    idx = text.lower().find(keyword.lower())
    if idx < 0:
        return ""
    start = max(0, idx - radius)
    end = min(len(text), idx + len(keyword) + radius)
    excerpt = re.sub(r"\s+", " ", text[start:end]).strip()
    if start > 0:
        excerpt = "..." + excerpt
    if end < len(text):
        excerpt = excerpt + "..."
    return excerpt


def _parse_date_boundary(date_str: str | None, *, end_of_day: bool = False) -> float | None:
    if not date_str or not str(date_str).strip():
        return None
    raw = str(date_str).strip()
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        if end_of_day and len(raw) == 10:
            dt = dt.replace(hour=23, minute=59, second=59)
        return dt.timestamp()
    except ValueError:
        return None


def _build_match_entry(
    file_path: Path,
    stat: os.stat_result,
    ext: str,
    match_type: str,
    snippet: str = "",
    score: int = 50,
) -> dict[str, Any]:
    return {
        "path": str(file_path),
        "name": file_path.name,
        "directory": str(file_path.parent),
        "extension": ext.lstrip("."),
        "size_bytes": stat.st_size,
        "modified_at": datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat(),
        "match_type": match_type,
        "snippet": snippet,
        "_score": score,
        "_depth": len(file_path.parts),
    }


def _prepare_query_profile(name_kw: str) -> dict[str, Any]:
    q_lower = name_kw.lower().strip()
    q_norm = _normalize_text(q_lower)
    q_tokens = [t for t in q_norm.split() if t]
    q_compact = _compact_text(q_lower)

    q_stem = q_lower
    q_ext = ""
    dot_idx = q_lower.rfind(".")
    if 0 < dot_idx < len(q_lower) - 1:
        suffix = q_lower[dot_idx:]
        if 2 <= len(suffix) <= 6 and suffix[1:].isalnum():
            q_stem = q_lower[:dot_idx]
            q_ext = suffix

    q_stem_norm = _normalize_text(q_stem)
    q_stem_tokens = [t for t in q_stem_norm.split() if t]

    return {
        "lower": q_lower,
        "norm": q_norm,
        "tokens": q_tokens,
        "compact": q_compact,
        "stem": q_stem,
        "stem_norm": q_stem_norm,
        "stem_tokens": q_stem_tokens,
        "ext": q_ext,
    }


def _score_filename(
    profile: dict[str, Any],
    fname: str,
    ext: str,
    parent_norm: str,
) -> int:
    """Beri skor kecocokan nama berkas (0 = tidak cocok, 100 = persis)."""
    fname_lower = fname.lower()
    stem_lower = fname_lower[: -len(ext)] if ext and fname_lower.endswith(ext) else fname_lower
    q_lower = profile["lower"]

    if fname_lower == q_lower or stem_lower == q_lower:
        return 100

    if fname_lower.startswith(q_lower) or stem_lower.startswith(q_lower):
        return 92

    if q_lower in fname_lower:
        return 86

    fname_norm = _normalize_text(fname_lower)
    q_norm = profile["norm"]
    if q_norm and q_norm in fname_norm:
        return 82

    # Bila query mencantumkan ekstensi (mis. "laporan.pdf" -> stem "laporan", ext ".pdf")
    q_ext = profile["ext"]
    if q_ext and ext == q_ext:
        q_stem_tokens = profile["stem_tokens"]
        if q_stem_tokens and all(tok in _normalize_text(stem_lower) for tok in q_stem_tokens):
            return 78

    q_compact = profile["compact"]
    if len(q_compact) >= 3:
        stem_compact = _compact_text(stem_lower)
        if q_compact == stem_compact:
            return 95
        if q_compact in stem_compact:
            return 74

    q_tokens = profile["tokens"]
    if len(q_tokens) >= 2 and all(tok in fname_norm for tok in q_tokens):
        return 64

    if len(q_tokens) >= 2 and parent_norm:
        combined = f"{parent_norm} {fname_norm}"
        if all(tok in combined for tok in q_tokens):
            return 48

    return 0


def search_files(
    allowed_folders: list[str] | None = None,
    *,
    query: str = "",
    extensions: list[str] | None = None,
    modified_after: str | None = None,
    modified_before: str | None = None,
    content_query: str = "",
    folder: str | None = None,
    limit: int = 20,
    unrestricted: bool = False,
    filename_only: bool = False,
) -> dict[str, Any]:
    """Cari berkas berdasarkan nama, ekstensi, tanggal modifikasi, atau kata kunci isi PDF/DOCX."""
    effective_allowed = None if unrestricted else allowed_folders

    if folder and str(folder).strip():
        raw_folder = str(folder).strip()
        if unrestricted and not Path(raw_folder).expanduser().exists():
            candidates = resolve_folder_candidates(raw_folder)
            if candidates:
                scan_roots = resolve_allowed_dirs(candidates)
            else:
                scan_roots = [validate_allowed_path(raw_folder, effective_allowed, must_exist=True, must_be_file=False)]
        else:
            scan_roots = [validate_allowed_path(raw_folder, effective_allowed, must_exist=True, must_be_file=False)]
    elif unrestricted:
        combined = normalize_folders([*get_default_user_folders(), *(allowed_folders or [])])
        scan_roots = resolve_allowed_dirs(combined)
        if not scan_roots:
            return {
                "ok": False,
                "error": "Tidak ada folder pengguna yang dapat dipindai.",
                "results": [],
                "total_scanned": 0,
            }
    else:
        scan_roots = resolve_allowed_dirs(allowed_folders)
        if not scan_roots:
            return {
                "ok": False,
                "error": "Belum ada folder yang diizinkan atau folder tidak ditemukan.",
                "results": [],
                "total_scanned": 0,
            }

    norm_exts: set[str] = set()
    if extensions:
        for ext in extensions:
            cleaned = str(ext or "").strip().lower()
            if not cleaned:
                continue
            if not cleaned.startswith("."):
                cleaned = "." + cleaned
            norm_exts.add(cleaned)

    after_ts = _parse_date_boundary(modified_after, end_of_day=False)
    before_ts = _parse_date_boundary(modified_before, end_of_day=True)
    name_kw = str(query or "").strip()
    body_kw = str(content_query or "").strip()
    max_results = max(1, min(int(limit or 20), 50))
    profile = _prepare_query_profile(name_kw) if name_kw else None

    matches: list[dict[str, Any]] = []
    content_pool: list[tuple[str, str, str]] = []
    fuzzy_pool: list[tuple[str, str, str]] = []
    seen_paths: set[str] = set()
    visited_dirs: set[str] = set()
    total_scanned = 0
    scan_deadline = time.monotonic() + MAX_SCAN_SECONDS

    # Fase 1: Pemindaian nama file cepat tanpa stat() pada berkas yang tidak relevan
    for root in scan_roots:
        if time.monotonic() > scan_deadline:
            break
        for current_root, dirnames, filenames in os.walk(root):
            if time.monotonic() > scan_deadline:
                break

            try:
                dir_key = os.path.normcase(os.path.realpath(current_root))
            except OSError:
                continue
            if dir_key in visited_dirs:
                dirnames[:] = []
                continue
            visited_dirs.add(dir_key)

            dirnames[:] = [
                d
                for d in dirnames
                if not d.startswith(".")
                and d.lower() not in SKIP_DIRS_LOWER
                and not is_protected_system_path(Path(current_root) / d)
            ]

            parent_norm = _normalize_text(Path(current_root).name) if profile else ""

            for fname in filenames:
                total_scanned += 1
                dot_idx = fname.rfind(".")
                ext = fname[dot_idx:].lower() if dot_idx > 0 else ""

                if norm_exts and ext not in norm_exts:
                    continue

                if body_kw:
                    if ext in CONTENT_SEARCH_EXTENSIONS | TEXT_EXTENSIONS and len(content_pool) < 5_000:
                        content_pool.append((current_root, fname, ext))
                    continue

                if not profile:
                    file_path = Path(current_root) / fname
                    norm_key = os.path.normcase(str(file_path))
                    if norm_key in seen_paths:
                        continue
                    seen_paths.add(norm_key)
                    try:
                        stat = file_path.stat()
                    except OSError:
                        continue
                    if (after_ts is not None and stat.st_mtime < after_ts) or (
                        before_ts is not None and stat.st_mtime > before_ts
                    ):
                        continue
                    matches.append(_build_match_entry(file_path, stat, ext, "filter", score=50))
                    continue

                score = _score_filename(profile, fname, ext, parent_norm)
                if score > 0:
                    file_path = Path(current_root) / fname
                    norm_key = os.path.normcase(str(file_path))
                    if norm_key in seen_paths:
                        continue
                    seen_paths.add(norm_key)
                    try:
                        stat = file_path.stat()
                    except OSError:
                        continue
                    if (after_ts is not None and stat.st_mtime < after_ts) or (
                        before_ts is not None and stat.st_mtime > before_ts
                    ):
                        continue
                    matches.append(_build_match_entry(file_path, stat, ext, "filename", score=score))
                else:
                    if len(profile["compact"]) >= 4 and len(fuzzy_pool) < 60_000:
                        fuzzy_pool.append((current_root, fname, ext))
                    if not filename_only and ext in CONTENT_SEARCH_EXTENSIONS and len(content_pool) < 5_000:
                        content_pool.append((current_root, fname, ext))

    # Fase 1B: Pencocokan fuzzy ringan bila pencarian nama persis/token tidak menemukan hasil
    if profile and not matches and fuzzy_pool and len(profile["compact"]) >= 4:
        q_compact = profile["compact"]
        q_len = len(q_compact)
        max_len_diff = max(4, q_len // 2)
        fuzzy_deadline = time.monotonic() + 1.5
        for current_root, fname, ext in fuzzy_pool:
            if time.monotonic() > fuzzy_deadline:
                break
            stem_raw = fname[: -len(ext)] if ext else fname
            stem_compact = _compact_text(stem_raw)
            if not stem_compact or abs(len(stem_compact) - q_len) > max_len_diff:
                continue
            matcher = SequenceMatcher(None, q_compact, stem_compact)
            if matcher.quick_ratio() < 0.72:
                continue
            ratio = matcher.ratio()
            if ratio >= 0.74:
                file_path = Path(current_root) / fname
                norm_key = os.path.normcase(str(file_path))
                if norm_key in seen_paths:
                    continue
                seen_paths.add(norm_key)
                try:
                    stat = file_path.stat()
                except OSError:
                    continue
                if (after_ts is not None and stat.st_mtime < after_ts) or (
                    before_ts is not None and stat.st_mtime > before_ts
                ):
                    continue
                matches.append(
                    _build_match_entry(
                        file_path,
                        stat,
                        ext,
                        "filename",
                        score=int(ratio * 40),
                    )
                )

    # Fase 2: Ekstraksi teks hanya jika diminta (content_query) atau belum ada kecocokan nama
    search_kw = body_kw or name_kw
    if search_kw and content_pool and (body_kw or not matches):
        content_candidates: list[tuple[Path, os.stat_result, str]] = []
        for current_root, fname, ext in content_pool:
            file_path = Path(current_root) / fname
            try:
                stat = file_path.stat()
            except OSError:
                continue
            if stat.st_size > MAX_READ_BYTES * 4 or _is_cloud_only_placeholder(stat):
                continue
            if (after_ts is not None and stat.st_mtime < after_ts) or (
                before_ts is not None and stat.st_mtime > before_ts
            ):
                continue
            content_candidates.append((file_path, stat, ext))

        content_candidates.sort(key=lambda item: item[1].st_mtime, reverse=True)
        deadline = time.monotonic() + MAX_CONTENT_SECONDS
        for idx, (file_path, stat, ext) in enumerate(content_candidates):
            if idx >= MAX_CONTENT_FILES or time.monotonic() > deadline:
                break
            norm_key = os.path.normcase(str(file_path))
            if norm_key in seen_paths:
                continue
            extracted = extract_searchable_text(file_path)
            if search_kw.lower() in extracted.lower():
                seen_paths.add(norm_key)
                matches.append(
                    _build_match_entry(
                        file_path,
                        stat,
                        ext,
                        "content",
                        _build_snippet(extracted, search_kw),
                        score=20,
                    )
                )
                if len(matches) >= max_results:
                    break

    # Urutkan: kecocokan nama file + relevansi tertinggi -> lokasi lebih dangkal -> terbaru
    matches.sort(key=lambda item: item["modified_at"], reverse=True)
    matches.sort(key=lambda item: item["_depth"])
    matches.sort(key=lambda item: item["_score"], reverse=True)
    matches.sort(key=lambda item: 0 if item["match_type"] == "filename" else 1)

    cleaned_results: list[dict[str, Any]] = []
    for item in matches[:max_results]:
        item.pop("_score", None)
        item.pop("_depth", None)
        cleaned_results.append(item)

    return {
        "ok": True,
        "query": query,
        "content_query": content_query,
        "total_scanned": total_scanned,
        "count": len(cleaned_results),
        "total_matches": len(matches),
        "results": cleaned_results,
    }
