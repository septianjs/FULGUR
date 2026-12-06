"""Controlled File Dispatch (`prepare_dispatch` & `execute_dispatch`) via WhatsApp Desktop dengan Human-in-the-Loop."""

from __future__ import annotations

import ctypes
import os
import re
import struct
import subprocess
import threading
import time
import uuid
import webbrowser
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from ..security import SecurityViolationError, validate_allowed_path


class ApprovalStore:
    """Penyimpanan sementara draf pengiriman yang wajib dikonfirmasi pengguna via UI."""

    def __init__(self, ttl_seconds: int = 1800) -> None:
        self._lock = threading.Lock()
        self._ttl = ttl_seconds
        self._items: dict[str, dict[str, Any]] = {}

    def _prune_expired(self) -> None:
        now = time.time()
        expired = [k for k, v in self._items.items() if now - v["created_at"] > self._ttl]
        for key in expired:
            del self._items[key]

    def create(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._prune_expired()
            approval_id = uuid.uuid4().hex[:12]
            record = {
                **payload,
                "approval_id": approval_id,
                "status": "pending",
                "created_at": time.time(),
            }
            self._items[approval_id] = record
            return dict(record)

    def get(self, approval_id: str) -> dict[str, Any] | None:
        with self._lock:
            self._prune_expired()
            record = self._items.get(approval_id)
            return dict(record) if record else None

    def mark_status(self, approval_id: str, status: str) -> dict[str, Any] | None:
        with self._lock:
            record = self._items.get(approval_id)
            if not record:
                return None
            record["status"] = status
            return dict(record)


def _normalize_channel(channel: str) -> str:
    """Fulgur hanya mendukung WhatsApp Desktop. Saluran kosong dianggap WhatsApp."""
    ch = str(channel or "").strip().lower()
    if ch in ("", "whatsapp", "wa", "whatsapp_desktop"):
        return "whatsapp"
    if ch in ("email", "gmail", "mail"):
        raise SecurityViolationError(
            "Pengiriman email/Gmail tidak didukung. Fulgur hanya dapat mengirim lewat WhatsApp Desktop."
        )
    raise SecurityViolationError(
        f"Saluran pengiriman '{channel}' tidak didukung. Fulgur hanya mendukung 'whatsapp'."
    )


def normalize_whatsapp_phone(raw: str) -> str:
    """Normalisasi nomor WhatsApp ke format digit internasional (mis. 0812... -> 62812...)."""
    digits = re.sub(r"[^\d]", "", str(raw or ""))
    if not digits:
        return ""
    if digits.startswith("0") and len(digits) >= 8:
        return "62" + digits[1:]
    if len(digits) >= 7:
        return digits
    return ""


def _copy_files_to_clipboard_win32(paths: list[Path]) -> bool:
    """Salin daftar berkas ke Windows clipboard menggunakan Win32 CF_HDROP."""
    CF_HDROP = 15
    GMEM_MOVEABLE = 0x0002

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = ctypes.c_bool
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.restype = ctypes.c_void_p

    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.restype = ctypes.c_bool
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = ctypes.c_bool
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = ctypes.c_bool

    dropfiles_header = struct.pack("<IiiII", 20, 0, 0, 0, 1)
    file_list = "\0".join(str(p.resolve()) for p in paths) + "\0\0"
    payload = dropfiles_header + file_list.encode("utf-16-le")

    hglobal = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(payload))
    if not hglobal:
        return False

    ptr = kernel32.GlobalLock(hglobal)
    if not ptr:
        kernel32.GlobalFree(hglobal)
        return False

    ctypes.memmove(ptr, payload, len(payload))
    kernel32.GlobalUnlock(hglobal)

    opened = False
    for _ in range(5):
        if user32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.05)

    if not opened:
        kernel32.GlobalFree(hglobal)
        return False

    try:
        user32.EmptyClipboard()
        if not user32.SetClipboardData(CF_HDROP, hglobal):
            kernel32.GlobalFree(hglobal)
            return False
        return True
    finally:
        user32.CloseClipboard()


def _copy_files_to_clipboard(paths: list[Path]) -> bool:
    """Salin daftar berkas ke Windows clipboard agar siap ditempel (Ctrl+V) di WhatsApp Desktop."""
    if os.name != "nt" or not paths:
        return False

    try:
        if _copy_files_to_clipboard_win32(paths):
            return True
    except Exception:
        pass

    quoted = ", ".join("'" + str(p).replace("'", "''") + "'" for p in paths)
    ps_cmd = f"Set-Clipboard -LiteralPath @({quoted})"
    try:
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", ps_cmd],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        return proc.returncode == 0
    except Exception:
        return False


def _launch_whatsapp_uri(uri: str) -> None:
    if os.name == "nt":
        os.startfile(uri)  # type: ignore[attr-defined]
    else:
        webbrowser.open(uri)


def _find_whatsapp_window(user32: Any) -> int | None:
    """Cari handle jendela WhatsApp Desktop yang sedang terbuka dan terlihat."""
    fg = user32.GetForegroundWindow()
    if fg:
        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(fg, buf, 256)
        if "whatsapp" in buf.value.lower():
            return int(fg)

    matches: list[int] = []
    EnumWindowsProc = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)

    def _cb(hwnd: int, _lparam: int) -> bool:
        if not user32.IsWindowVisible(hwnd):
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if length <= 0:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        if "whatsapp" in buf.value.lower():
            matches.append(int(hwnd))
            return False
        return True

    user32.EnumWindows(EnumWindowsProc(_cb), 0)
    return matches[0] if matches else None


def _force_focus_window(user32: Any, kernel32: Any, hwnd: int) -> bool:
    """Paksa jendela WhatsApp Desktop ke foreground meski dipanggil dari proses latar belakang."""
    user32.GetForegroundWindow.argtypes = []
    user32.GetForegroundWindow.restype = ctypes.c_void_p
    user32.GetWindowThreadProcessId.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
    user32.GetWindowThreadProcessId.restype = ctypes.c_ulong
    user32.AttachThreadInput.argtypes = [ctypes.c_ulong, ctypes.c_ulong, ctypes.c_bool]
    user32.AttachThreadInput.restype = ctypes.c_bool
    user32.IsIconic.argtypes = [ctypes.c_void_p]
    user32.IsIconic.restype = ctypes.c_bool
    user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    user32.ShowWindow.restype = ctypes.c_bool
    user32.BringWindowToTop.argtypes = [ctypes.c_void_p]
    user32.BringWindowToTop.restype = ctypes.c_bool
    user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
    user32.SetForegroundWindow.restype = ctypes.c_bool
    kernel32.GetCurrentThreadId.argtypes = []
    kernel32.GetCurrentThreadId.restype = ctypes.c_ulong

    SW_RESTORE = 9
    SW_SHOW = 5
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, SW_RESTORE)
    else:
        user32.ShowWindow(hwnd, SW_SHOW)

    fg = user32.GetForegroundWindow()
    if fg and int(fg) == hwnd:
        return True

    cur_tid = kernel32.GetCurrentThreadId()
    fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    attached = False
    if fg_tid and fg_tid != cur_tid:
        attached = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))

    try:
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
    finally:
        if attached:
            user32.AttachThreadInput(cur_tid, fg_tid, False)

    fg_after = user32.GetForegroundWindow()
    if fg_after and int(fg_after) == hwnd:
        return True

    # Fallback: tap Alt (VK_MENU) agar Windows mengizinkan pengalihan fokus
    _send_inputs(user32, [(0x12, False), (0x12, True)])
    user32.SetForegroundWindow(hwnd)
    fg_retry = user32.GetForegroundWindow()
    return bool(fg_retry and int(fg_retry) == hwnd)


def _send_inputs(user32: Any, keys: list[tuple[int, bool]]) -> None:
    """Kirim rangkaian tombol keyboard melalui Win32 SendInput."""
    INPUT_KEYBOARD = 1
    KEYEVENTF_KEYUP = 0x0002

    class MOUSEINPUT(ctypes.Structure):
        _fields_ = [
            ("dx", ctypes.c_long),
            ("dy", ctypes.c_long),
            ("mouseData", ctypes.c_ulong),
            ("dwFlags", ctypes.c_ulong),
            ("time", ctypes.c_ulong),
            ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
        ]

    class KEYBDINPUT(ctypes.Structure):
        _fields_ = [
            ("wVk", ctypes.c_ushort),
            ("wScan", ctypes.c_ushort),
            ("dwFlags", ctypes.c_ulong),
            ("time", ctypes.c_ulong),
            ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
        ]

    class HARDWAREINPUT(ctypes.Structure):
        _fields_ = [
            ("uMsg", ctypes.c_ulong),
            ("wParamL", ctypes.c_ushort),
            ("wParamH", ctypes.c_ushort),
        ]

    class _INPUT_UNION(ctypes.Union):
        _fields_ = [
            ("mi", MOUSEINPUT),
            ("ki", KEYBDINPUT),
            ("hi", HARDWAREINPUT),
        ]

    class INPUT(ctypes.Structure):
        _fields_ = [
            ("type", ctypes.c_ulong),
            ("union", _INPUT_UNION),
        ]

    user32.MapVirtualKeyW.argtypes = [ctypes.c_uint, ctypes.c_uint]
    user32.MapVirtualKeyW.restype = ctypes.c_uint
    user32.SendInput.argtypes = [ctypes.c_uint, ctypes.POINTER(INPUT), ctypes.c_int]
    user32.SendInput.restype = ctypes.c_uint

    arr = (INPUT * len(keys))()
    for idx, (vk, is_up) in enumerate(keys):
        scan = user32.MapVirtualKeyW(vk, 0)
        flags = KEYEVENTF_KEYUP if is_up else 0
        arr[idx].type = INPUT_KEYBOARD
        arr[idx].union.ki = KEYBDINPUT(
            wVk=vk,
            wScan=scan,
            dwFlags=flags,
            time=0,
            dwExtraInfo=None,
        )

    user32.SendInput(len(keys), arr, ctypes.sizeof(INPUT))


def _paste_files_into_whatsapp(timeout_seconds: float = 18.0, *, auto_send: bool = False) -> bool:
    """Tunggu jendela WhatsApp Desktop siap, tempel berkas (Ctrl+V), dan kirim otomatis bila diminta."""
    if os.name != "nt":
        return False

    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        deadline = time.monotonic() + timeout_seconds
        hwnd: int | None = None
        attempts = 0

        while time.monotonic() < deadline:
            hwnd = _find_whatsapp_window(user32)
            if hwnd:
                break
            attempts += 1
            time.sleep(0.3)

        if not hwnd:
            return False

        # Cold-start butuh jeda lebih lama agar chat dari deep-link whatsapp://send termuat penuh
        time.sleep(1.5 if attempts == 0 else 3.0)

        if not _force_focus_window(user32, kernel32, hwnd):
            return False

        time.sleep(0.2)

        VK_CONTROL = 0x11
        VK_V = 0x56
        VK_RETURN = 0x0D

        _send_inputs(
            user32,
            [
                (VK_CONTROL, False),
                (VK_V, False),
                (VK_V, True),
                (VK_CONTROL, True),
            ],
        )

        if auto_send:
            # Tunggu pratinjau lampiran WhatsApp Desktop terbuka lalu tekan Enter untuk mengirim
            time.sleep(1.5)
            _force_focus_window(user32, kernel32, hwnd)
            _send_inputs(user32, [(VK_RETURN, False), (VK_RETURN, True)])

        return True
    except Exception:
        return False


def prepare_dispatch(
    store: ApprovalStore,
    allowed_folders: list[str] | None,
    *,
    channel: str = "whatsapp",
    recipient: str = "",
    file_paths: list[str],
    subject: str = "",
    message: str = "",
) -> dict[str, Any]:
    """Menyiapkan kartu persetujuan Human-in-the-Loop tanpa mengirim berkas apa pun."""
    norm_channel = _normalize_channel(channel)
    clean_recipient = str(recipient or "").strip()
    if "@" in clean_recipient:
        raise SecurityViolationError(
            "Penerima berupa alamat email tidak didukung. Berikan nomor WhatsApp atau kosongkan untuk memilih kontak di WhatsApp."
        )

    if clean_recipient:
        clean_recipient = normalize_whatsapp_phone(clean_recipient) or clean_recipient

    if not file_paths:
        raise SecurityViolationError("Minimal satu berkas lampiran harus dipilih untuk dikirim.")

    validated_files: list[dict[str, Any]] = []
    for raw_path in file_paths:
        path = validate_allowed_path(
            raw_path,
            allowed_folders,
            must_exist=True,
            must_be_file=True,
        )
        validated_files.append(
            {
                "path": str(path),
                "name": path.name,
                "size_bytes": path.stat().st_size,
            }
        )

    record = store.create(
        {
            "channel": norm_channel,
            "recipient": clean_recipient,
            "subject": str(subject or "").strip() or f"Berkas dari Fulgur: {validated_files[0]['name']}",
            "message": str(message or "").strip(),
            "files": validated_files,
        }
    )

    return {
        "ok": True,
        "requires_approval": True,
        **record,
    }


def _send_via_whatsapp(record: dict[str, Any], cfg: dict[str, Any]) -> dict[str, Any]:
    wa_cfg = cfg.get("whatsapp", {})
    raw_phone = str(record.get("recipient") or wa_cfg.get("default_phone") or "").strip()
    phone = normalize_whatsapp_phone(raw_phone)

    file_names = [f["name"] for f in record["files"]]
    file_paths = [Path(f["path"]) for f in record["files"]]
    text = str(record.get("message") or record.get("subject") or "").strip()
    if not text:
        text = f"Mengirim berkas: {', '.join(file_names)}"

    params: dict[str, str] = {"text": text}
    if phone:
        params["phone"] = phone
    uri = f"whatsapp://send?{urlencode(params)}"

    clipboard_copied = _copy_files_to_clipboard(file_paths)
    _launch_whatsapp_uri(uri)
    auto_send_requested = bool(phone)
    auto_attached = (
        _paste_files_into_whatsapp(auto_send=auto_send_requested)
        if clipboard_copied
        else False
    )
    auto_sent = bool(auto_attached and auto_send_requested)

    target_label = phone or "WhatsApp Desktop"
    if clipboard_copied and auto_sent:
        note = (
            f"Berkas ({', '.join(file_names)}) sudah ditempelkan dan dikirim otomatis ke {target_label} melalui WhatsApp Desktop."
        )
    elif clipboard_copied and auto_attached:
        note = (
            f"WhatsApp Desktop dibuka dan berkas ({', '.join(file_names)}) sudah ditempelkan. "
            f"Pilih kontak tujuan lalu tekan Kirim di WhatsApp."
        )
    elif clipboard_copied:
        note = (
            f"WhatsApp Desktop dibuka untuk {target_label}. "
            f"Berkas ({', '.join(file_names)}) sudah disalin ke clipboard — tekan Ctrl+V di jendela WhatsApp untuk melampirkan."
        )
    else:
        note = (
            f"WhatsApp Desktop dibuka untuk {target_label}. "
            f"Silakan lampirkan berkas ({', '.join(file_names)}) secara langsung di jendela WhatsApp."
        )

    return {
        "ok": True,
        "channel": "whatsapp",
        "recipient": target_label,
        "sent_files": file_names,
        "clipboard_copied": clipboard_copied,
        "auto_attached": auto_attached,
        "auto_sent": auto_sent,
        "uri": uri,
        "note": note,
    }


def execute_dispatch(
    store: ApprovalStore,
    cfg: dict[str, Any],
    *,
    approval_id: str,
    confirm: bool = False,
) -> dict[str, Any]:
    """Menjalankan pengiriman berkas hanya setelah persetujuan eksplisit pengguna (Human-in-the-Loop)."""
    if not confirm:
        raise SecurityViolationError(
            "Pengiriman dibatalkan: konfirmasi eksplisit pengguna (confirm=true) wajib diberikan."
        )

    record = store.get(approval_id)
    if not record:
        raise SecurityViolationError(
            f"Permintaan pengiriman '{approval_id}' tidak ditemukan atau sudah kedaluwarsa."
        )

    if record["status"] != "pending":
        raise SecurityViolationError(
            f"Permintaan '{approval_id}' berstatus '{record['status']}' dan tidak dapat dijalankan ulang."
        )

    # Re-validasi ulang setiap berkas sebelum mengirim
    access_mode = str(cfg.get("access_mode") or "full").lower()
    allowed_folders = cfg.get("allowed_folders", []) if access_mode == "restricted" else None
    for file_info in record["files"]:
        validate_allowed_path(
            file_info["path"],
            allowed_folders,
            must_exist=True,
            must_be_file=True,
        )

    if record["channel"] != "whatsapp":
        raise SecurityViolationError(f"Saluran tidak dikenal: {record['channel']}")
    result = _send_via_whatsapp(record, cfg)

    store.mark_status(approval_id, "executed")
    return {
        **result,
        "approval_id": approval_id,
        "status": "executed",
    }


def cancel_dispatch(store: ApprovalStore, *, approval_id: str) -> dict[str, Any]:
    record = store.get(approval_id)
    if not record:
        raise SecurityViolationError(f"Permintaan pengiriman '{approval_id}' tidak ditemukan.")
    store.mark_status(approval_id, "cancelled")
    return {
        "ok": True,
        "approval_id": approval_id,
        "status": "cancelled",
    }
