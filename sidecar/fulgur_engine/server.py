"""Server HTTP+JSON lokal untuk Python Sidecar Fulgur."""

from __future__ import annotations

import json
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import urlparse

from . import __version__
from .ai.agent import FulgurAgent
from .config import load_config, sanitize_config_for_ui, save_config
from .security import SecurityViolationError
from .tools.dispatch import ApprovalStore, cancel_dispatch, execute_dispatch


class FulgurHttpServer(ThreadingHTTPServer):
    allow_reuse_address = True

    def __init__(self, server_address: tuple[str, int]) -> None:
        self.approval_store = ApprovalStore()
        self.agent = FulgurAgent(self.approval_store)
        super().__init__(server_address, FulgurRequestHandler)


class FulgurRequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:
        # Hindari noise log stdout agar protokol JSON readiness sidecar tetap bersih
        return

    def _send_cors_headers(self) -> None:
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, Accept")

    def _send_json(self, status: int, payload: dict[str, Any]) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self._send_cors_headers()
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json_body(self) -> dict[str, Any]:
        length_raw = self.headers.get("Content-Length", "0")
        try:
            length = int(length_raw)
        except ValueError:
            return {}
        if length <= 0:
            return {}
        raw = self.rfile.read(length).decode("utf-8", errors="replace")
        try:
            data = json.loads(raw)
            return data if isinstance(data, dict) else {}
        except json.JSONDecodeError:
            return {}

    def do_OPTIONS(self) -> None:
        self.send_response(HTTPStatus.NO_CONTENT)
        self._send_cors_headers()
        self.send_header("Content-Length", "0")
        self.end_headers()

    def do_GET(self) -> None:
        path = urlparse(self.path).path

        if path == "/api/health":
            cfg = load_config()
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "version": __version__,
                    "ai_mode": self.server.agent.detect_active_mode(cfg),  # type: ignore[attr-defined]
                    "access_mode": cfg.get("access_mode", "full"),
                    "allowed_folders_count": len(cfg.get("allowed_folders", [])),
                    "capabilities": [
                        "search_files",
                        "rename_file",
                        "convert_file",
                        "prepare_dispatch",
                        "execute_dispatch",
                    ],
                },
            )
            return

        if path == "/api/settings":
            cfg = load_config()
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "settings": sanitize_config_for_ui(cfg),
                    "ai_mode": self.server.agent.detect_active_mode(cfg),  # type: ignore[attr-defined]
                },
            )
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Endpoint tidak ditemukan."})

    def do_POST(self) -> None:
        path = urlparse(self.path).path
        body = self._read_json_body()

        if path == "/api/settings":
            saved = save_config(body)
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "settings": sanitize_config_for_ui(saved),
                    "ai_mode": self.server.agent.detect_active_mode(saved),  # type: ignore[attr-defined]
                },
            )
            return

        if path == "/api/chat":
            message = str(body.get("message") or "")
            history = body.get("history")
            if not isinstance(history, list):
                history = []
            result = self.server.agent.chat(message, history)  # type: ignore[attr-defined]
            self._send_json(HTTPStatus.OK, result)
            return

        if path == "/api/dispatch/execute":
            approval_id = str(body.get("approval_id") or "")
            confirm = bool(body.get("confirm", False))
            cfg = load_config()
            try:
                res = execute_dispatch(
                    self.server.approval_store,  # type: ignore[attr-defined]
                    cfg,
                    approval_id=approval_id,
                    confirm=confirm,
                )
                self._send_json(HTTPStatus.OK, res)
            except (SecurityViolationError, FileNotFoundError, RuntimeError) as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
            return

        if path == "/api/dispatch/cancel":
            approval_id = str(body.get("approval_id") or "")
            try:
                res = cancel_dispatch(
                    self.server.approval_store,  # type: ignore[attr-defined]
                    approval_id=approval_id,
                )
                self._send_json(HTTPStatus.OK, res)
            except SecurityViolationError as exc:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": str(exc)})
            return

        if path == "/api/folders/pick":
            picked = _pick_folder_native()
            self._send_json(HTTPStatus.OK, {"ok": True, "folder": picked})
            return

        if path == "/api/voice/transcribe":
            audio_b64 = str(body.get("audio_base64") or "").strip()
            language = str(body.get("language") or "id-ID").strip() or "id-ID"
            if not audio_b64:
                self._send_json(
                    HTTPStatus.BAD_REQUEST,
                    {"ok": False, "error": "Data audio kosong."},
                )
                return
            res = _transcribe_wav_base64(audio_b64, language=language)
            status = HTTPStatus.OK if res.get("ok") or res.get("no_speech") else HTTPStatus.BAD_GATEWAY
            self._send_json(status, res)
            return

        if path == "/api/voice/speak":
            text = str(body.get("text") or "").strip()
            voice = str(body.get("voice") or "id-ID-GadisNeural").strip() or "id-ID-GadisNeural"
            if not text:
                self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": "Teks kosong."})
                return
            res = _synthesize_speech_base64(text, voice=voice)
            status = HTTPStatus.OK if res.get("ok") else HTTPStatus.BAD_GATEWAY
            self._send_json(status, res)
            return

        self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Endpoint tidak ditemukan."})


def _transcribe_wav_base64(audio_b64: str, *, language: str = "id-ID") -> dict[str, Any]:
    import base64
    import io

    try:
        raw_bytes = base64.b64decode(audio_b64)
    except Exception:
        return {"ok": False, "no_speech": True, "error": "Format audio base64 tidak valid."}

    if len(raw_bytes) < 100:
        return {"ok": False, "no_speech": True, "error": "Rekaman suara terlalu singkat."}

    try:
        import speech_recognition as sr  # type: ignore[import-untyped]
    except ImportError:
        return {
            "ok": False,
            "error": "Paket SpeechRecognition belum terpasang di Python sidecar.",
        }

    recognizer = sr.Recognizer()
    try:
        with sr.AudioFile(io.BytesIO(raw_bytes)) as source:
            audio_data = recognizer.record(source)
        text = recognizer.recognize_google(audio_data, language=language)
        cleaned = str(text or "").strip()
        if not cleaned:
            return {"ok": False, "no_speech": True, "error": "Suara tidak terdengar jelas."}
        return {"ok": True, "text": cleaned}
    except sr.UnknownValueError:
        return {"ok": False, "no_speech": True, "error": "Suara tidak terdengar jelas. Silakan coba lagi."}
    except sr.RequestError as exc:
        return {
            "ok": False,
            "error": f"Gagal menghubungi layanan transkripsi suara: {exc}",
        }
    except Exception as exc:
        return {"ok": False, "error": f"Gagal memproses audio: {exc}"}


def _synthesize_speech_base64(text: str, *, voice: str = "id-ID-GadisNeural") -> dict[str, Any]:
    import asyncio
    import base64
    import re

    cleaned = re.sub(r"```[\s\S]*?```", " ", text)
    cleaned = re.sub(r"`([^`]+)`", r"\1", cleaned)
    cleaned = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", cleaned)
    cleaned = re.sub(r"[*_~#>]+", " ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return {"ok": False, "error": "Teks kosong setelah dibersihkan."}

    try:
        import edge_tts  # type: ignore[import-untyped]

        async def _run_tts() -> bytes:
            # Tempo sedikit lebih pelan memberi jeda yang terasa lebih wajar
            # untuk jawaban percakapan, tanpa mengubah karakter suara neural.
            communicate = edge_tts.Communicate(cleaned, voice, rate="+0%", pitch="+0Hz")
            chunks: list[bytes] = []
            async for item in communicate.stream():
                if item.get("type") == "audio" and item.get("data"):
                    chunks.append(item["data"])
            return b"".join(chunks)

        audio_bytes = asyncio.run(_run_tts())
        if audio_bytes:
            return {
                "ok": True,
                "audio_base64": base64.b64encode(audio_bytes).decode("ascii"),
                "mime_type": "audio/mpeg",
            }
    except Exception:
        pass

    return {"ok": False, "error": "Gagal menghasilkan audio balasan."}


def _pick_folder_native() -> str | None:
    try:
        import tkinter as tk
        from tkinter import filedialog

        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        selected = filedialog.askdirectory(title="Pilih Folder yang Diizinkan Fulgur")
        root.destroy()
        return selected or None
    except Exception:
        return None
