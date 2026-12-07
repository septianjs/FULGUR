"""Safe File Copy & Move (`copy_file` & `move_file`): salin/pindah berkas antar folder atau drive lokal."""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

from ..config import resolve_folder_candidates
from ..security import SecurityViolationError, validate_allowed_path


def _resolve_destination_dir(
    destination_folder: str,
    allowed_folders: list[str] | None = None,
) -> Path:
    raw = str(destination_folder or "").strip()
    if not raw:
        raise SecurityViolationError("Folder atau drive tujuan tidak boleh kosong.")

    # Tangani bentuk seperti "D:" -> "D:\" agar resolve konsisten di Windows
    if len(raw) == 2 and raw[1] == ":" and raw[0].isalpha():
        raw = f"{raw}\\"

    candidates = resolve_folder_candidates(raw)
    if candidates:
        return validate_allowed_path(
            candidates[0],
            allowed_folders,
            must_exist=True,
            must_be_file=False,
        )

    # Jika pengguna memberi path folder baru (mis. D:\Arsip atau Desktop\Tugas)
    dest_candidate = validate_allowed_path(
        raw,
        allowed_folders,
        must_exist=False,
        must_be_file=False,
    )
    if dest_candidate.exists() and not dest_candidate.is_dir():
        raise SecurityViolationError(f"Tujuan bukan berupa folder: '{dest_candidate}'.")

    dest_candidate.mkdir(parents=True, exist_ok=True)
    return dest_candidate


def _next_available_copy_path(dest_dir: Path, filename: str) -> Path:
    candidate = dest_dir / filename
    if not candidate.exists():
        return candidate

    stem = Path(filename).stem
    ext = Path(filename).suffix
    counter = 1
    while True:
        numbered = dest_dir / f"{stem} ({counter}){ext}"
        if not numbered.exists():
            return numbered
        counter += 1


def copy_file(
    allowed_folders: list[str] | None = None,
    *,
    source_path: str,
    destination_folder: str,
) -> dict[str, Any]:
    """Menyalin berkas ke folder atau drive lokal lain tanpa mengubah berkas asli."""
    source = validate_allowed_path(
        source_path,
        allowed_folders,
        must_exist=True,
        must_be_file=True,
    )
    dest_dir = _resolve_destination_dir(destination_folder, allowed_folders)
    target = _next_available_copy_path(dest_dir, source.name)

    shutil.copy2(str(source), str(target))

    return {
        "ok": True,
        "action": "copy",
        "source_path": str(source),
        "source_name": source.name,
        "target_path": str(target),
        "target_name": target.name,
        "destination_dir": str(dest_dir),
        "size_bytes": target.stat().st_size,
    }


def move_file(
    allowed_folders: list[str] | None = None,
    *,
    source_path: str,
    destination_folder: str,
) -> dict[str, Any]:
    """Memindahkan berkas ke folder atau drive lokal lain tanpa menimpa berkas yang sudah ada."""
    source = validate_allowed_path(
        source_path,
        allowed_folders,
        must_exist=True,
        must_be_file=True,
    )
    dest_dir = _resolve_destination_dir(destination_folder, allowed_folders)

    if os.path.normcase(str(source.parent)) == os.path.normcase(str(dest_dir)):
        raise SecurityViolationError("Berkas sudah berada di folder tujuan tersebut.")

    target = dest_dir / source.name
    if target.exists():
        raise SecurityViolationError(
            f"Operasi dibatalkan (Anti-Overwrite): berkas '{target.name}' sudah ada di '{dest_dir}'."
        )

    old_path = str(source)
    old_name = source.name
    moved_path = Path(shutil.move(old_path, str(target)))

    return {
        "ok": True,
        "action": "move",
        "old_path": old_path,
        "old_name": old_name,
        "new_path": str(moved_path),
        "new_name": moved_path.name,
        "destination_dir": str(dest_dir),
        "size_bytes": moved_path.stat().st_size,
    }
