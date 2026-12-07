"""Konfigurasi lokal Fulgur (%APPDATA%\\Fulgur\\config.json)."""

from __future__ import annotations

import copy
import json
import os
import string
from pathlib import Path
from typing import Any


DEFAULT_CONFIG: dict[str, Any] = {
    "install_permission_granted": True,
    "access_mode": "full",  # full (izin saat instalasi) | restricted (khusus allowed_folders)
    "allowed_folders": [],
    "ai": {
        "provider": "openai_compatible",  # Dikunci ke NVIDIA NIM (fallback lokal tetap aktif jika offline)
        "ollama_url": "http://127.0.0.1:11434",
        "ollama_model": "llama3.1",
        "api_base_url": "https://integrate.api.nvidia.com/v1",
        "api_key": "",
        "api_model": "nvidia/nemotron-3.5-lightning-30b-a3b",
    },
    "whatsapp": {
        "default_phone": "",
    },
}


def get_app_data_dir() -> Path:
    custom_path = os.environ.get("FULGUR_CONFIG_PATH")
    if custom_path:
        return Path(custom_path).expanduser().resolve().parent

    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "Fulgur"

    return Path.home() / ".fulgur"


def get_config_path() -> Path:
    custom_path = os.environ.get("FULGUR_CONFIG_PATH")
    if custom_path:
        return Path(custom_path).expanduser().resolve()
    return get_app_data_dir() / "config.json"


def _deep_merge(base: dict[str, Any], incoming: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(base)
    for key, value in incoming.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def normalize_folders(folders: list[str] | None) -> list[str]:
    if not folders:
        return []

    seen: set[str] = set()
    cleaned: list[str] = []
    for raw in folders:
        text = str(raw or "").strip()
        if not text:
            continue
        try:
            resolved = str(Path(text).expanduser().resolve(strict=False))
        except OSError:
            continue
        norm_key = os.path.normcase(resolved)
        if norm_key in seen:
            continue
        seen.add(norm_key)
        cleaned.append(resolved)
    return cleaned


def _read_windows_shell_folders() -> dict[str, str]:
    """Baca path asli Windows (termasuk folder yang dialihkan ke OneDrive) dari registry."""
    if os.name != "nt":
        return {}
    mapping: dict[str, str] = {}
    try:
        import winreg

        reg_keys = {
            "desktop": "Desktop",
            "documents": "Personal",
            "downloads": "{374DE290-123F-4565-9164-39C4925E467B}",
            "pictures": "My Pictures",
            "videos": "My Video",
            "music": "My Music",
        }
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
        ) as key:
            for alias, reg_name in reg_keys.items():
                try:
                    raw_val, _ = winreg.QueryValueEx(key, reg_name)
                    expanded = os.path.expandvars(str(raw_val or "").strip())
                    if expanded:
                        mapping[alias] = expanded
                except OSError:
                    continue
    except Exception:
        return {}
    return mapping


def _get_secondary_drives() -> list[str]:
    """Kembalikan drive lokal non-sistem (mis. D:\\, E:\\) agar file di luar C: ikut terindeks."""
    if os.name != "nt":
        return []
    sys_drive = os.path.normcase(os.environ.get("SystemDrive", "C:").rstrip("\\/") + "\\")
    drives: list[str] = []
    for letter in string.ascii_uppercase:
        root = f"{letter}:\\"
        if os.path.normcase(root) == sys_drive:
            continue
        try:
            if os.path.exists(root) and os.path.isdir(root):
                drives.append(root)
        except OSError:
            continue
    return drives


def resolve_folder_candidates(hint: str) -> list[str]:
    """Petakan nama folder umum ('desktop', 'downloads', 'drive d', dll.) atau path ke direktori yang ada."""
    raw = str(hint or "").strip().strip('"\'')
    if not raw:
        return []

    lowered = raw.lower().strip()

    # Dukungan penyebutan drive: "drive d", "disk d", "local disk d", "d:"
    if len(lowered) in (2, 3) and lowered[0].isalpha() and lowered[1] == ":":
        drive_root = f"{lowered[0].upper()}:\\"
        if Path(drive_root).exists():
            sys_drive = os.environ.get("SystemDrive", "C:").rstrip("\\/").upper()
            if lowered[0].upper() == sys_drive[0]:
                return [str(Path.home())]
            return [drive_root]

    if lowered.startswith(("drive ", "disk ", "local disk ")):
        tail = lowered.split()[-1].rstrip(":")
        if len(tail) == 1 and tail.isalpha():
            drive_root = f"{tail.upper()}:\\"
            if Path(drive_root).exists():
                return [drive_root]

    alias_map = {
        "desktop": "desktop",
        "destop": "desktop",
        "downloads": "downloads",
        "download": "downloads",
        "unduhan": "downloads",
        "documents": "documents",
        "document": "documents",
        "dokumen": "documents",
        "pictures": "pictures",
        "picture": "pictures",
        "gambar": "pictures",
        "foto": "pictures",
        "videos": "videos",
        "video": "videos",
        "music": "music",
        "musik": "music",
        "onedrive": "onedrive",
    }

    canonical = alias_map.get(lowered)
    candidates: list[str] = []

    if canonical:
        shell_map = _read_windows_shell_folders()
        if canonical in shell_map:
            candidates.append(shell_map[canonical])

        home = Path.home()
        subdir_name = {
            "desktop": "Desktop",
            "downloads": "Downloads",
            "documents": "Documents",
            "pictures": "Pictures",
            "videos": "Videos",
            "music": "Music",
            "onedrive": "OneDrive",
        }[canonical]

        if canonical != "onedrive":
            candidates.append(str(home / "OneDrive" / subdir_name))
        candidates.append(str(home / subdir_name))
    else:
        candidates.append(raw)
        # Jika pengguna menyebut nama subfolder tanpa path penuh (mis. "di folder BSI" / "di folder tugas")
        if "\\" not in raw and "/" not in raw and ":" not in raw:
            shell_map = _read_windows_shell_folders()
            home = Path.home()
            base_parents = [
                shell_map.get("desktop", ""),
                shell_map.get("documents", ""),
                shell_map.get("downloads", ""),
                str(home),
                *_get_secondary_drives(),
            ]
            for parent in base_parents:
                if parent:
                    candidates.append(str(Path(parent) / raw))

    existing: list[str] = []
    for item in normalize_folders(candidates):
        p = Path(item)
        try:
            if p.exists() and p.is_dir():
                existing.append(str(p))
        except OSError:
            continue
    return existing


def get_default_user_folders() -> list[str]:
    """Kumpulkan folder utama pengguna, profil rumah, dan drive non-sistem di laptop."""
    shell_map = _read_windows_shell_folders()
    home = Path.home()

    candidates: list[str] = [
        shell_map.get("desktop", ""),
        shell_map.get("downloads", ""),
        shell_map.get("documents", ""),
        shell_map.get("pictures", ""),
        shell_map.get("videos", ""),
        shell_map.get("music", ""),
        str(home / "Desktop"),
        str(home / "Downloads"),
        str(home / "Documents"),
        str(home / "OneDrive" / "Desktop"),
        str(home / "OneDrive" / "Documents"),
        str(home),
        *_get_secondary_drives(),
    ]

    found: list[str] = []
    for item in normalize_folders(candidates):
        p = Path(item)
        try:
            if p.exists() and p.is_dir():
                found.append(str(p))
        except OSError:
            continue

    return found


def _load_project_model_override() -> dict[str, Any]:
    """Baca override model opsional dari file fulgur.model.json di root proyek."""
    if os.environ.get("FULGUR_CONFIG_PATH"):
        return {}
    project_file = Path(__file__).resolve().parents[2] / "fulgur.model.json"
    if not project_file.exists():
        return {}
    try:
        data = json.loads(project_file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def load_config() -> dict[str, Any]:
    path = get_config_path()
    raw: dict[str, Any] = {}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                raw = loaded
        except (OSError, json.JSONDecodeError):
            raw = {}

    # Abaikan konfigurasi legacy (telegram, gmail) agar tidak mencemari skema baru
    raw.pop("telegram", None)
    raw.pop("gmail", None)

    cfg = _deep_merge(DEFAULT_CONFIG, raw)
    project_override = _load_project_model_override()
    if project_override:
        cfg = _deep_merge(cfg, project_override)
    if not str(cfg["ai"].get("api_key") or "").strip():
        env_key = os.environ.get("FULGUR_NVIDIA_API_KEY") or os.environ.get("NVIDIA_API_KEY") or ""
        if env_key.strip():
            cfg["ai"]["api_key"] = env_key.strip()
    cfg["allowed_folders"] = normalize_folders(cfg.get("allowed_folders", []))
    return cfg


def save_config(new_data: dict[str, Any]) -> dict[str, Any]:
    current = load_config()
    incoming = copy.deepcopy(new_data)
    incoming.pop("telegram", None)
    incoming.pop("gmail", None)

    # Pertahankan secret lama jika frontend mengirim placeholder kosong / masked
    ai_in = incoming.get("ai")
    if isinstance(ai_in, dict):
        key_val = ai_in.get("api_key")
        if key_val == "__KEEP__":
            ai_in["api_key"] = current["ai"].get("api_key", "")

    merged = _deep_merge(current, incoming)
    merged["allowed_folders"] = normalize_folders(merged.get("allowed_folders", []))

    path = get_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(merged, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    return merged


def sanitize_config_for_ui(cfg: dict[str, Any]) -> dict[str, Any]:
    """Kembalikan konfigurasi aman untuk UI tanpa membeberkan secret mentah."""
    safe = copy.deepcopy(cfg)
    raw_api_key = str(safe["ai"].get("api_key") or "")

    safe["ai"]["has_api_key"] = bool(raw_api_key)
    safe["ai"]["api_key"] = "__KEEP__" if raw_api_key else ""
    return safe
