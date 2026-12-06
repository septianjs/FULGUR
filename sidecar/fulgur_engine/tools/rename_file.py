"""Safe File Rename (`rename_file`): ubah nama tanpa menimpa & tetap jaga ekstensi."""

from __future__ import annotations

from typing import Any

from ..security import safe_rename_target, validate_allowed_path


def rename_file(
    allowed_folders: list[str] | None = None,
    *,
    source_path: str,
    new_name: str,
) -> dict[str, Any]:
    """Mengubah nama berkas secara presisi tanpa menimpa berkas lain dan mempertahankan ekstensi asli."""
    source = validate_allowed_path(
        source_path,
        allowed_folders,
        must_exist=True,
        must_be_file=True,
    )
    target = safe_rename_target(source, new_name)

    old_name = source.name
    old_path = str(source)
    source.rename(target)

    return {
        "ok": True,
        "old_path": old_path,
        "old_name": old_name,
        "new_path": str(target),
        "new_name": target.name,
        "directory": str(target.parent),
        "extension_preserved": target.suffix.lower() == source.suffix.lower(),
    }
