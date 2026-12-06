"""Guardrails keamanan Fulgur: Perlindungan Direktori Sistem, Anti-Delete, & Non-Overwrite."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Iterable


INVALID_WIN_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
RESERVED_WIN_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    "COM1", "COM2", "COM3", "COM4", "COM5", "COM6", "COM7", "COM8", "COM9",
    "LPT1", "LPT2", "LPT3", "LPT4", "LPT5", "LPT6", "LPT7", "LPT8", "LPT9",
}


class SecurityViolationError(ValueError):
    """Dilempar ketika aksi melanggar kebijakan sistem, anti-delete, atau anti-overwrite."""


def _protected_system_dirs() -> list[Path]:
    """Direktori sistem inti OS yang tetap dilindungi walaupun izin folder pengguna penuh."""
    if os.name != "nt":
        return [Path("/System"), Path("/bin"), Path("/sbin"), Path("/usr/bin"), Path("/usr/sbin")]

    sys_drive = os.environ.get("SystemDrive", "C:") + os.sep
    candidates = [
        os.environ.get("WINDIR") or os.path.join(sys_drive, "Windows"),
        os.environ.get("ProgramFiles") or os.path.join(sys_drive, "Program Files"),
        os.environ.get("ProgramFiles(x86)") or os.path.join(sys_drive, "Program Files (x86)"),
        os.environ.get("ProgramData") or os.path.join(sys_drive, "ProgramData"),
    ]
    dirs: list[Path] = []
    for raw in candidates:
        if raw:
            try:
                dirs.append(Path(raw).resolve(strict=False))
            except OSError:
                continue
    return dirs


def is_protected_system_path(candidate: Path) -> bool:
    try:
        resolved = candidate.resolve(strict=False)
    except OSError:
        return True

    resolved_norm = os.path.normcase(str(resolved))
    for sys_dir in _protected_system_dirs():
        sys_str = os.path.normcase(str(sys_dir))
        if resolved_norm == sys_str or resolved_norm.startswith(sys_str.rstrip("\\/") + os.sep):
            return True

    parts_upper = {p.upper() for p in resolved.parts}
    if "$RECYCLE.BIN" in parts_upper or "SYSTEM VOLUME INFORMATION" in parts_upper:
        return True

    return False


def resolve_allowed_dirs(allowed_folders: Iterable[str] | None) -> list[Path]:
    dirs: list[Path] = []
    for folder in allowed_folders or []:
        text = str(folder or "").strip()
        if not text:
            continue
        p = Path(text).expanduser().resolve(strict=False)
        if p.exists() and p.is_dir():
            dirs.append(p)
    return dirs


def is_within_allowed_dirs(candidate: Path, allowed_dirs: list[Path]) -> bool:
    if not allowed_dirs:
        return False

    try:
        resolved = candidate.resolve(strict=False)
    except OSError:
        return False

    resolved_norm = os.path.normcase(str(resolved))
    for base in allowed_dirs:
        base_str = os.path.normcase(str(base.resolve(strict=False)))
        if resolved_norm == base_str:
            return True
        if resolved_norm.startswith(base_str.rstrip("\\/") + os.sep):
            return True
    return False


def validate_allowed_path(
    raw_path: str,
    allowed_folders: Iterable[str] | None = None,
    *,
    must_exist: bool = True,
    must_be_file: bool = False,
) -> Path:
    if not raw_path or not str(raw_path).strip():
        raise SecurityViolationError("Path berkas tidak boleh kosong.")

    candidate = Path(str(raw_path).strip()).expanduser().resolve(strict=False)

    # Selalu lindungi direktori inti OS Windows
    if is_protected_system_path(candidate):
        raise SecurityViolationError(
            f"Akses ditolak: '{raw_path}' termasuk direktori sistem operasi yang dilindungi."
        )

    # Jika allowed_folders diberikan secara eksplisit (mode terbatas/pengujian), terapkan pembatasan tersebut.
    # Jika kosong/None (izin penuh sejak instalasi), seluruh folder pengguna & drive lokal dapat diakses.
    explicit_list = [str(f).strip() for f in (allowed_folders or []) if str(f or "").strip()]
    if explicit_list:
        allowed_dirs = resolve_allowed_dirs(explicit_list)
        if not allowed_dirs or not is_within_allowed_dirs(candidate, allowed_dirs):
            raise SecurityViolationError(
                f"Akses ditolak: '{raw_path}' berada di luar daftar folder yang diizinkan."
            )

    if must_exist and not candidate.exists():
        raise FileNotFoundError(f"Berkas atau folder tidak ditemukan: '{candidate}'.")

    if must_be_file and not candidate.is_file():
        raise SecurityViolationError(f"Target bukan berkas reguler: '{candidate}'.")

    return candidate


def _validate_filename_stem(stem: str) -> str:
    cleaned = stem.strip().rstrip(". ")
    if not cleaned:
        raise SecurityViolationError("Nama berkas baru tidak boleh kosong.")
    if INVALID_WIN_CHARS.search(cleaned):
        raise SecurityViolationError(
            "Nama berkas mengandung karakter terlarang (< > : \" / \\ | ? *)."
        )
    if cleaned.upper() in RESERVED_WIN_NAMES:
        raise SecurityViolationError(f"Nama berkas '{cleaned}' adalah nama sistem Windows yang terlarang.")
    return cleaned


def safe_rename_target(source: Path, new_name: str) -> Path:
    """Bangun path rename baru dengan ekstensi asli terkunci & tanpa menimpa file lain."""
    raw = str(new_name or "").strip()
    if not raw:
        raise SecurityViolationError("Nama baru tidak boleh kosong.")

    if "/" in raw or "\\" in raw:
        raise SecurityViolationError(
            "Rename tidak boleh memindahkan lokasi direktori berkas. Gunakan nama berkas saja."
        )

    orig_ext = source.suffix
    if orig_ext and raw.lower().endswith(orig_ext.lower()):
        stem = raw[: -len(orig_ext)]
    else:
        # Cegah perubahan ekstensi secara tidak sengaja (mis. .pdf diganti menjadi .exe/.txt)
        supplied_ext = Path(raw).suffix
        if supplied_ext and orig_ext and supplied_ext.lower() != orig_ext.lower():
            raise SecurityViolationError(
                f"Ekstensi asli '{orig_ext}' wajib dipertahankan dan tidak dapat diubah menjadi '{supplied_ext}'."
            )
        stem = raw

    safe_stem = _validate_filename_stem(stem)
    target = source.with_name(f"{safe_stem}{orig_ext}")

    if os.path.normcase(str(target)) == os.path.normcase(str(source)):
        raise SecurityViolationError("Nama baru sama persis dengan nama berkas saat ini.")

    if target.exists():
        raise SecurityViolationError(
            f"Operasi dibatalkan (Anti-Overwrite): berkas '{target.name}' sudah ada di folder tersebut."
        )

    return target


def non_destructive_output_path(source: Path, target_ext: str) -> Path:
    """Bangun path keluaran konversi baru berdampingan tanpa menimpa berkas yang ada."""
    ext = target_ext.lower()
    if not ext.startswith("."):
        ext = f".{ext}"

    stem = source.stem
    candidate = source.with_name(f"{stem}{ext}")
    if not candidate.exists():
        return candidate

    counter = 1
    while True:
        numbered = source.with_name(f"{stem} ({counter}){ext}")
        if not numbered.exists():
            return numbered
        counter += 1
