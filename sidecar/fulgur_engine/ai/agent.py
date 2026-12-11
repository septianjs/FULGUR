"""Orkestrator AI Tool Calling Fulgur (Ollama + OpenAI-Compatible + Fallback Lokal)."""

from __future__ import annotations

import json
import os
import re
from typing import Any

import requests

from ..config import load_config, resolve_folder_candidates
from ..security import SecurityViolationError
from ..tools.convert_file import convert_file
from ..tools.dispatch import ApprovalStore, prepare_dispatch
from ..tools.rename_file import rename_file
from ..tools.search_files import search_files
from ..tools.transfer_file import copy_file, move_file
from .schemas import FULGUR_TOOLS


SYSTEM_PROMPT = """Kamu adalah Fulgur, asisten desktop lokal Windows untuk mengelola, mengonversi, dan mengirim berkas secara aman.

PRINSIP KEAMANAN WAJIB:
1. Anti-Delete: Kamu TIDAK BISA dan DILARANG menghapus berkas atau folder apa pun. Jika pengguna meminta menghapus file, tolak dengan sopan dan jelaskan prinsip keamanan Anti-Delete.
2. No-Content-Edit: Kamu TIDAK BISA mengubah isi teks di dalam dokumen. Konversi format selalu bersifat non-destruktif (membuat file baru berdampingan).
3. Selalu gunakan `search_files` terlebih dahulu jika pengguna menyebut nama berkas (misalnya "laporan pkl") sebelum memanggil `rename_file`, `convert_file`, `copy_file`, `move_file`, atau `prepare_dispatch`. Isi parameter `query` dengan kata kunci inti saja (tanpa kata pengisi seperti "file", "berkas", "di laptop"). Kosongkan `folder` jika pengguna mencari di seluruh laptop; jika pencarian pertama tidak menemukan hasil, coba ulangi `search_files` dengan kata kunci yang lebih pendek/umum sebelum menyatakan berkas tidak ditemukan.
4. Jangan pernah mengarang path berkas. Gunakan path persis yang dikembalikan oleh `search_files` atau diberikan pengguna.
5. Untuk mengirim berkas, panggil `prepare_dispatch` untuk memunculkan kartu persetujuan pengguna di chat (Human-in-the-Loop). Pengiriman hanya didukung lewat WhatsApp Desktop; jika pengguna meminta email/Gmail, tolak dengan sopan dan tawarkan WhatsApp. Pengiriman nyata hanya terjadi setelah pengguna menyetujui di antarmuka.
6. Gunakan bahasa yang santai, ramah, dan mudah dipahami. Pilih kata sehari-hari dan hindari bahasa yang terlalu formal atau kaku.
7. Sampaikan inti jawaban dengan jelas dan langsung. Gunakan kalimat pendek, jangan berputar-putar, dan jelaskan istilah teknis dengan kata sederhana bila perlu.
8. Jangan memakai simbol sebagai hiasan atau penanda format, seperti tanda bintang ganda untuk menebalkan teks atau dua tanda hubung untuk membuat pemisah. Utamakan paragraf biasa. Jika daftar memang membantu, gunakan nomor, misalnya "1. nilai.pdf", bukan tanda bintang atau tanda hubung. Tulis nama berkas dan alamat folder persis seperti aslinya, termasuk simbol yang memang menjadi bagian dari namanya.
9. Sesuaikan panjang jawaban dengan pertanyaan. Jangan menambahkan penjelasan yang tidak diperlukan.
"""


def _clean_reply(text: str) -> str:
    """Rapikan format markdown yang tidak diinginkan tanpa mengubah nama berkas."""
    cleaned_lines: list[str] = []
    list_number = 0
    for line in str(text or "").splitlines():
        stripped = line.strip()
        if not stripped or re.fullmatch(r"[-*_]{3,}", stripped):
            if not stripped and cleaned_lines and cleaned_lines[-1] != "":
                cleaned_lines.append("")
            continue

        # Ganti penanda daftar markdown dengan nomor agar tetap mudah dibaca.
        bullet = re.match(r"^\s*(?:[-*+]\s+|•\s+)(.+)$", line)
        if bullet:
            list_number += 1
            line = f"{list_number}. {bullet.group(1).strip()}"
        else:
            list_number = 0

        # Hilangkan penanda tebal/miring markdown, tetapi biarkan tanda baca
        # dan simbol yang memang bagian dari nama berkas atau isi teknis.
        line = re.sub(r"\*\*(.+?)\*\*|__(.+?)__", lambda m: m.group(1) or m.group(2), line)
        line = re.sub(r"(?<!\*)\*([^*\n]+)\*(?!\*)", r"\1", line)
        cleaned_lines.append(line.strip())

    return "\n".join(cleaned_lines).strip()

DELETE_INTENT_RE = re.compile(
    r"\b(hapus|delete|remove|buang|musnahkan|unlink|rm\s+-rf|rmdir)\b",
    re.IGNORECASE,
)
CONTENT_EDIT_INTENT_RE = re.compile(
    r"\b(edit\s+isi|ubah\s+isi|ganti\s+paragraf|modifikasi\s+teks|tulis\s+ulang\s+isi)\b",
    re.IGNORECASE,
)
GREETING_RE = re.compile(
    r"^\s*(?:hai|hi|halo|hello|hey|hei|p|tes|test|pagi|siang|sore|malam|"
    r"selamat\s+(?:pagi|siang|sore|malam)|assalamualaikum|apa\s+kabar|"
    r"kamu\s+siapa|siapa\s+kamu|bisa\s+apa|bantuan|help|"
    r"terima\s*kasih|makasih|thanks|thank\s+you|oke|ok|siap)\s*[!?.]*\s*$",
    re.IGNORECASE,
)
LOCATION_HINT_RE = re.compile(
    r"\s+\b(?:di|pada|dalam|from|in|on)\s+(?:(?:dalam\s+)?(?:folder|direktori)\s+)?"
    r"(laptop|komputer|pc|perangkat|desktop|destop|downloads|download|unduhan|documents|document|dokumen|"
    r"pictures|picture|gambar|foto|videos|video|music|musik|onedrive|"
    r"(?:local\s+)?(?:drive|disk)\s+[A-Za-z]:?|[A-Za-z]:(?:\\[^\n\"']*)?)"
    r"(?=\s+(?:menjadi|jadi|ke|via|to)\b|\s*[?!.]*\s*$)",
    re.IGNORECASE,
)
CUSTOM_FOLDER_HINT_RE = re.compile(
    r"\s+\b(?:di|pada|dalam)\s+(?:folder|direktori)\s+([^\n\"']+?)"
    r"(?=\s+(?:menjadi|jadi|ke|via|to)\b|\s*[?!.]*\s*$)",
    re.IGNORECASE,
)
SEARCH_LEAD_FILLER_RE = re.compile(
    r"^\s*(?:(?:tolong|coba|bisa|mohon|silakan|boleh)\s+)*"
    r"(?:cari|carikan|cariin|temukan|temuin|search|find|lihat|cek|adakah|ada\s+gak|ada\s+tidak|dimana(?:\s+letak|\s+posisi)?|mana)\s*"
    r"(?:dong|ya|sih|kan)?\s*"
    r"(?:semua\s+)?(?:berkas|file|dokumen|yang\s+bernama|yang\s+namanya|bernama|namanya|yang|berisi)?\s*",
    re.IGNORECASE,
)
SEARCH_INNER_NOISE_RE = re.compile(
    r"\b(?:yang\s+ada|yang\s+bernama|yang\s+namanya|bernama|namanya|berjudul|judulnya|berkas|file|dokumen)\b",
    re.IGNORECASE,
)
SEARCH_TAIL_FILLER_RE = re.compile(
    r"\s+\b(?:saya|aku|ku|milikku|di\s+laptop|di\s+komputer|di\s+pc|ada\s+dimana|dimana|dong|ya|nih|sih)\b[?!.]*\s*$",
    re.IGNORECASE,
)


class FulgurAgent:
    """Menjalankan perintah bahasa alami melalui LLM tool calling atau parser lokal."""

    def __init__(self, approval_store: ApprovalStore) -> None:
        self.approval_store = approval_store

    @staticmethod
    def _resolve_api_key(ai_cfg: dict[str, Any]) -> str:
        return str(
            ai_cfg.get("api_key")
            or os.environ.get("NVIDIA_API_KEY")
            or os.environ.get("NGC_API_KEY")
            or ""
        ).strip()

    def detect_active_mode(self, cfg: dict[str, Any]) -> str:
        ai_cfg = cfg.get("ai", {})
        provider = str(ai_cfg.get("provider") or "auto").lower()
        has_key = bool(self._resolve_api_key(ai_cfg))

        if provider == "openai_compatible":
            return "openai_compatible" if has_key else "local_fallback"
        if provider == "ollama":
            return "ollama" if self._is_ollama_up(ai_cfg.get("ollama_url", "")) else "local_fallback"

        # Auto: utamakan API key bila terisi, lalu Ollama lokal, lalu fallback deterministik
        if has_key:
            return "openai_compatible"
        if self._is_ollama_up(str(ai_cfg.get("ollama_url") or "")):
            return "ollama"
        return "local_fallback"

    @staticmethod
    def _is_ollama_up(ollama_url: str) -> bool:
        url = str(ollama_url or "").rstrip("/")
        if not url:
            return False
        try:
            resp = requests.get(f"{url}/api/tags", timeout=1.2)
            return resp.ok
        except requests.RequestException:
            return False

    def _execute_tool(
        self,
        name: str,
        arguments: dict[str, Any],
        cfg: dict[str, Any],
    ) -> dict[str, Any]:
        access_mode = str(cfg.get("access_mode") or "full").lower()
        unrestricted = access_mode != "restricted"
        allowed_folders = cfg.get("allowed_folders", [])
        effective_allowed = None if unrestricted else allowed_folders
        try:
            if name == "search_files":
                return search_files(
                    allowed_folders,
                    query=str(arguments.get("query") or ""),
                    extensions=arguments.get("extensions"),
                    modified_after=arguments.get("modified_after"),
                    modified_before=arguments.get("modified_before"),
                    content_query=str(arguments.get("content_query") or ""),
                    folder=arguments.get("folder"),
                    limit=int(arguments.get("limit") or 20),
                    unrestricted=unrestricted,
                    filename_only=bool(arguments.get("filename_only", False)),
                )
            if name == "rename_file":
                return rename_file(
                    effective_allowed,
                    source_path=str(arguments.get("source_path") or ""),
                    new_name=str(arguments.get("new_name") or ""),
                )
            if name == "convert_file":
                return convert_file(
                    effective_allowed,
                    source_path=str(arguments.get("source_path") or ""),
                    target_format=str(arguments.get("target_format") or ""),
                )
            if name == "copy_file":
                return copy_file(
                    effective_allowed,
                    source_path=str(arguments.get("source_path") or ""),
                    destination_folder=str(arguments.get("destination_folder") or ""),
                )
            if name == "move_file":
                return move_file(
                    effective_allowed,
                    source_path=str(arguments.get("source_path") or ""),
                    destination_folder=str(arguments.get("destination_folder") or ""),
                )
            if name == "prepare_dispatch":
                return prepare_dispatch(
                    self.approval_store,
                    effective_allowed,
                    channel=str(arguments.get("channel") or "whatsapp"),
                    recipient=str(arguments.get("recipient") or ""),
                    file_paths=list(arguments.get("file_paths") or []),
                    subject=str(arguments.get("subject") or ""),
                    message=str(arguments.get("message") or ""),
                )
            return {"ok": False, "error": f"Tool '{name}' tidak dikenali atau tidak diizinkan."}
        except (SecurityViolationError, FileNotFoundError, ValueError, RuntimeError) as exc:
            return {"ok": False, "error": str(exc)}
        except Exception as exc:
            return {"ok": False, "error": f"Kesalahan eksekusi tool {name}: {exc}"}

    def chat(
        self,
        message: str,
        history: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        user_text = str(message or "").strip()
        if not user_text:
            return {
                "ok": False,
                "reply": "Ketik perintah terlebih dahulu.",
                "tool_results": [],
                "pending_approvals": [],
                "ai_mode": "guard",
            }

        # Guardrail instan Anti-Delete & No-Content-Edit
        if DELETE_INTENT_RE.search(user_text):
            return {
                "ok": True,
                "reply": (
                    "Permintaan penghapusan ditolak. Fulgur menerapkan kebijakan keamanan "
                    "**Anti-Delete** sehingga tidak dapat menghapus berkas atau folder apa pun."
                ),
                "tool_results": [],
                "pending_approvals": [],
                "ai_mode": "guard",
            }

        if CONTENT_EDIT_INTENT_RE.search(user_text):
            return {
                "ok": True,
                "reply": (
                    "Permintaan pengubahan isi dokumen ditolak. Fulgur menerapkan kebijakan "
                    "**No-Content-Edit** (hanya dapat mencari, mengganti nama, mengonversi secara "
                    "non-destruktif, atau menyiapkan pengiriman berkas)."
                ),
                "tool_results": [],
                "pending_approvals": [],
                "ai_mode": "guard",
            }

        cfg = load_config()
        mode = self.detect_active_mode(cfg)

        if mode == "openai_compatible":
            try:
                return self._run_openai_compatible(user_text, history or [], cfg)
            except Exception as exc:
                fallback = self._run_local_fallback(user_text, cfg)
                fallback["warning"] = f"Mode AI API gagal ({exc}); beralih ke parser lokal."
                return fallback

        if mode == "ollama":
            try:
                return self._run_ollama(user_text, history or [], cfg)
            except Exception as exc:
                fallback = self._run_local_fallback(user_text, cfg)
                fallback["warning"] = f"Mode Ollama gagal ({exc}); beralih ke parser lokal."
                return fallback

        return self._run_local_fallback(user_text, cfg)

    def _build_messages(self, user_text: str, history: list[dict[str, str]]) -> list[dict[str, Any]]:
        msgs: list[dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT}]
        for item in history[-8:]:
            role = item.get("role")
            content = str(item.get("content") or "").strip()
            if role in ("user", "assistant") and content:
                msgs.append({"role": role, "content": content})
        msgs.append({"role": "user", "content": user_text})
        return msgs

    def _run_openai_compatible(
        self,
        user_text: str,
        history: list[dict[str, str]],
        cfg: dict[str, Any],
    ) -> dict[str, Any]:
        ai_cfg = cfg["ai"]
        base_url = str(ai_cfg.get("api_base_url") or "https://integrate.api.nvidia.com/v1").rstrip("/")
        api_key = self._resolve_api_key(ai_cfg)
        model = str(ai_cfg.get("api_model") or "nvidia/nemotron-3.5-lightning-30b-a3b").strip()

        messages = self._build_messages(user_text, history)
        tool_results: list[dict[str, Any]] = []
        pending_approvals: list[dict[str, Any]] = []

        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }

        for _ in range(5):
            resp = requests.post(
                f"{base_url}/chat/completions",
                headers=headers,
                json={
                    "model": model,
                    "messages": messages,
                    "tools": FULGUR_TOOLS,
                    "tool_choice": "auto",
                    "temperature": 0.2,
                },
                timeout=60,
            )
            resp.raise_for_status()
            data = resp.json()
            choice_msg = data["choices"][0]["message"]
            messages.append(choice_msg)

            tool_calls = choice_msg.get("tool_calls") or []
            if not tool_calls:
                return {
                    "ok": True,
                    "reply": _clean_reply(str(choice_msg.get("content") or "")) or "Perintah selesai diproses.",
                    "tool_results": tool_results,
                    "pending_approvals": pending_approvals,
                    "ai_mode": "openai_compatible",
                }

            for call in tool_calls:
                fn_info = call.get("function", {})
                fn_name = fn_info.get("name", "")
                raw_args = fn_info.get("arguments") or "{}"
                try:
                    parsed_args = json.loads(raw_args) if isinstance(raw_args, str) else dict(raw_args)
                except json.JSONDecodeError:
                    parsed_args = {}

                result = self._execute_tool(fn_name, parsed_args, cfg)
                tool_results.append({"tool": fn_name, "result": result})
                if fn_name == "prepare_dispatch" and result.get("ok"):
                    pending_approvals.append(result)

                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call.get("id", fn_name),
                        "content": json.dumps(result, ensure_ascii=False),
                    }
                )

        return {
            "ok": True,
            "reply": "Aksi selesai diproses.",
            "tool_results": tool_results,
            "pending_approvals": pending_approvals,
            "ai_mode": "openai_compatible",
        }

    def _run_ollama(
        self,
        user_text: str,
        history: list[dict[str, str]],
        cfg: dict[str, Any],
    ) -> dict[str, Any]:
        ai_cfg = cfg["ai"]
        ollama_url = str(ai_cfg.get("ollama_url") or "http://127.0.0.1:11434").rstrip("/")
        model = str(ai_cfg.get("ollama_model") or "llama3.1").strip()

        messages = self._build_messages(user_text, history)
        tool_results: list[dict[str, Any]] = []
        pending_approvals: list[dict[str, Any]] = []

        for _ in range(5):
            resp = requests.post(
                f"{ollama_url}/api/chat",
                json={
                    "model": model,
                    "messages": messages,
                    "tools": FULGUR_TOOLS,
                    "stream": False,
                },
                timeout=90,
            )
            resp.raise_for_status()
            data = resp.json()
            msg = data.get("message", {})
            messages.append(msg)

            tool_calls = msg.get("tool_calls") or []
            if not tool_calls:
                return {
                    "ok": True,
                    "reply": _clean_reply(str(msg.get("content") or "")) or "Perintah selesai diproses.",
                    "tool_results": tool_results,
                    "pending_approvals": pending_approvals,
                    "ai_mode": "ollama",
                }

            for call in tool_calls:
                fn_info = call.get("function", {})
                fn_name = fn_info.get("name", "")
                raw_args = fn_info.get("arguments") or {}
                if isinstance(raw_args, str):
                    try:
                        parsed_args = json.loads(raw_args)
                    except json.JSONDecodeError:
                        parsed_args = {}
                else:
                    parsed_args = dict(raw_args)

                result = self._execute_tool(fn_name, parsed_args, cfg)
                tool_results.append({"tool": fn_name, "result": result})
                if fn_name == "prepare_dispatch" and result.get("ok"):
                    pending_approvals.append(result)

                messages.append(
                    {
                        "role": "tool",
                        "content": json.dumps(result, ensure_ascii=False),
                    }
                )

        return {
            "ok": True,
            "reply": "Aksi selesai diproses.",
            "tool_results": tool_results,
            "pending_approvals": pending_approvals,
            "ai_mode": "ollama",
        }

    def _extract_location_hint(self, text: str) -> tuple[str, list[str]]:
        """Pisahkan keterangan folder ('pada desktop', 'di drive D', 'di laptop') di luar tanda kutip."""
        for regex in (LOCATION_HINT_RE, CUSTOM_FOLDER_HINT_RE):
            for match in regex.finditer(text):
                before = text[: match.start()]
                if before.count('"') % 2 == 1 or before.count("'") % 2 == 1:
                    continue
                raw_loc = match.group(1).strip().rstrip("?!.")
                cleaned = (text[: match.start()] + text[match.end() :]).strip()
                if raw_loc.lower() in ("laptop", "komputer", "pc", "perangkat"):
                    return cleaned, []
                candidates = resolve_folder_candidates(raw_loc)
                if not candidates and (":" in raw_loc or "\\" in raw_loc):
                    candidates = [raw_loc]
                if candidates:
                    return cleaned, candidates
        return text, []

    def _search_with_candidates(
        self,
        search_args: dict[str, Any],
        folder_candidates: list[str],
        cfg: dict[str, Any],
    ) -> dict[str, Any]:
        if not folder_candidates:
            return self._execute_tool("search_files", search_args, cfg)

        last_res: dict[str, Any] = {"ok": False, "error": "Folder target tidak ditemukan.", "results": []}
        for candidate in folder_candidates:
            res = self._execute_tool("search_files", {**search_args, "folder": candidate}, cfg)
            last_res = res
            if res.get("ok") and res.get("results"):
                return res
        return last_res

    def _run_local_fallback(self, user_text: str, cfg: dict[str, Any]) -> dict[str, Any]:
        """Parser maksud lokal deterministik agar fungsi inti tetap jalan tanpa API/Ollama."""
        tool_results: list[dict[str, Any]] = []
        pending_approvals: list[dict[str, Any]] = []

        # 0. Sapaan / percakapan ringan tidak boleh dianggap kueri pencarian berkas
        if GREETING_RE.match(user_text):
            return {
                "ok": True,
                "reply": (
                    "Halo! Saya Fulgur. Anda bisa meminta saya mencari berkas, mengubah nama file, "
                    "mengonversi format ke PDF, atau menyiapkan pengiriman ke WhatsApp Desktop."
                ),
                "tool_results": [],
                "pending_approvals": [],
                "ai_mode": "local_fallback",
            }

        cleaned_text, folder_candidates = self._extract_location_hint(user_text)

        # 1. Deteksi RENAME: "ubah nama [berkas/file] X [pada folder] menjadi/jadi/to Y"
        rename_match = re.search(
            r"(?:ubah|ganti|rename)\s+(?:nama\s+)?(?:berkas|file|dokumen|gambar|foto)?\s*"
            r"(?:\"([^\"]+)\"|'([^']+)'|(.+?))\s+(?:menjadi|jadi|ke|to)\s+"
            r"(?:\"([^\"]+)\"|'([^']+)'|(.+?))\s*$",
            cleaned_text,
            re.IGNORECASE,
        )
        if rename_match:
            target_hint = (rename_match.group(1) or rename_match.group(2) or rename_match.group(3) or "").strip()
            new_name = (rename_match.group(4) or rename_match.group(5) or rename_match.group(6) or "").strip()

            search_res = self._search_with_candidates(
                {"query": target_hint, "limit": 10, "filename_only": True},
                folder_candidates,
                cfg,
            )
            if not search_res.get("ok"):
                return {
                    "ok": True,
                    "reply": search_res.get("error", "Gagal memindai berkas."),
                    "tool_results": [{"tool": "search_files", "result": search_res}],
                    "pending_approvals": [],
                    "ai_mode": "local_fallback",
                }

            matches = search_res.get("results", [])
            if len(matches) == 0:
                return {
                    "ok": True,
                    "reply": f"Berkas '{target_hint}' tidak ditemukan.",
                    "tool_results": [{"tool": "search_files", "result": search_res}],
                    "pending_approvals": [],
                    "ai_mode": "local_fallback",
                }

            if len(matches) > 1:
                tool_results.append({"tool": "search_files", "result": search_res})
                return {
                    "ok": True,
                    "reply": (
                        f"Ditemukan {len(matches)} berkas yang cocok dengan '{target_hint}'. "
                        "Sebutkan nama berkas lebih spesifik sebelum mengubah namanya."
                    ),
                    "tool_results": tool_results,
                    "pending_approvals": [],
                    "ai_mode": "local_fallback",
                }

            rename_res = self._execute_tool(
                "rename_file",
                {"source_path": matches[0]["path"], "new_name": new_name},
                cfg,
            )
            tool_results.append({"tool": "rename_file", "result": rename_res})
            reply = (
                f"Siap, nama berkas `{rename_res['old_name']}` berhasil diubah menjadi `{rename_res['new_name']}`."
                if rename_res.get("ok")
                else rename_res.get("error", "Gagal mengubah nama berkas.")
            )
            return {
                "ok": True,
                "reply": reply,
                "tool_results": tool_results,
                "pending_approvals": [],
                "ai_mode": "local_fallback",
            }

        # 2. Deteksi CONVERT: "konversi / convert / ubah [berkas] X ke/menjadi pdf|docx|pptx|xlsx|jpg|png"
        convert_match = re.search(
            r"(?:konversi|convert|ubah)\s+(?:berkas|file|dokumen|gambar|foto)?\s*"
            r"(?:\"([^\"]+)\"|'([^']+)'|(.+?))\s+(?:ke|menjadi|to)\s+(pdf|docx|pptx|xlsx|jpg|jpeg|png)\b",
            cleaned_text,
            re.IGNORECASE,
        )
        if convert_match:
            target_hint = (convert_match.group(1) or convert_match.group(2) or convert_match.group(3) or "").strip()
            target_fmt = convert_match.group(4).lower()
            search_res = self._search_with_candidates(
                {"query": target_hint, "limit": 10, "filename_only": True},
                folder_candidates,
                cfg,
            )
            matches = search_res.get("results", [])
            if not search_res.get("ok") or not matches:
                return {
                    "ok": True,
                    "reply": search_res.get("error") or f"Berkas '{target_hint}' tidak ditemukan.",
                    "tool_results": [{"tool": "search_files", "result": search_res}],
                    "pending_approvals": [],
                    "ai_mode": "local_fallback",
                }

            if len(matches) > 1:
                return {
                    "ok": True,
                    "reply": f"Ditemukan {len(matches)} berkas untuk '{target_hint}'. Perjelas nama berkas yang ingin dikonversi.",
                    "tool_results": [{"tool": "search_files", "result": search_res}],
                    "pending_approvals": [],
                    "ai_mode": "local_fallback",
                }

            conv_res = self._execute_tool(
                "convert_file",
                {"source_path": matches[0]["path"], "target_format": target_fmt},
                cfg,
            )
            tool_results.append({"tool": "convert_file", "result": conv_res})
            reply = (
                f"Berhasil mengonversi `{conv_res['source_name']}` menjadi `{conv_res['target_name']}` (berkas asli tetap utuh)."
                if conv_res.get("ok")
                else conv_res.get("error", "Gagal mengonversi berkas.")
            )
            return {
                "ok": True,
                "reply": reply,
                "tool_results": tool_results,
                "pending_approvals": [],
                "ai_mode": "local_fallback",
            }

        # 2b. Deteksi SALIN / PINDAH: "salin/copy/pindahkan [file] X ke <folder/drive>"
        transfer_match = re.search(
            r"(salin|copy|duplikat|pindah|pindahkan|move)\s+(?:berkas|file|dokumen|gambar|foto)?\s*"
            r"(?:\"([^\"]+)\"|'([^']+)'|(.+?))\s+(?:ke|to|menuju)\s+"
            r"(?:(?:dalam\s+)?(?:folder|direktori)\s+)?(?:\"([^\"]+)\"|'([^']+)'|(.+?))\s*[!?.]*$",
            cleaned_text,
            re.IGNORECASE,
        )
        if transfer_match:
            verb = transfer_match.group(1).lower()
            is_move = verb in ("pindah", "pindahkan", "move")
            target_hint = (
                transfer_match.group(2)
                or transfer_match.group(3)
                or transfer_match.group(4)
                or ""
            ).strip()
            dest_hint = (
                transfer_match.group(5)
                or transfer_match.group(6)
                or transfer_match.group(7)
                or ""
            ).strip()
            # Hindari bentrok dengan "kirim ke whatsapp"
            if dest_hint.lower() not in ("whatsapp", "wa", "gmail", "email"):
                search_res = self._search_with_candidates(
                    {"query": target_hint, "limit": 10, "filename_only": True},
                    folder_candidates,
                    cfg,
                )
                matches = search_res.get("results", [])
                if not search_res.get("ok") or not matches:
                    return {
                        "ok": True,
                        "reply": search_res.get("error") or f"Berkas '{target_hint}' tidak ditemukan.",
                        "tool_results": [{"tool": "search_files", "result": search_res}],
                        "pending_approvals": [],
                        "ai_mode": "local_fallback",
                    }
                if len(matches) > 1:
                    return {
                        "ok": True,
                        "reply": f"Ditemukan {len(matches)} berkas untuk '{target_hint}'. Perjelas nama berkasnya.",
                        "tool_results": [{"tool": "search_files", "result": search_res}],
                        "pending_approvals": [],
                        "ai_mode": "local_fallback",
                    }
                tool_name = "move_file" if is_move else "copy_file"
                res = self._execute_tool(
                    tool_name,
                    {"source_path": matches[0]["path"], "destination_folder": dest_hint},
                    cfg,
                )
                tool_results.append({"tool": tool_name, "result": res})
                if res.get("ok"):
                    reply = (
                        f"Berhasil memindahkan `{res['old_name']}` ke `{res['destination_dir']}`."
                        if is_move
                        else f"Berhasil menyalin `{res['source_name']}` ke `{res['target_path']}` (berkas asli tetap ada)."
                    )
                else:
                    reply = res.get("error", f"Gagal {'memindahkan' if is_move else 'menyalin'} berkas.")
                return {
                    "ok": True,
                    "reply": reply,
                    "tool_results": tool_results,
                    "pending_approvals": [],
                    "ai_mode": "local_fallback",
                }

        # 3. Deteksi DISPATCH: "kirim [file] X ke <whatsapp|wa|nomor>" (email/Gmail tidak didukung)
        dispatch_match = re.search(
            r"(?:kirim|send)\s+(?:berkas|file|dokumen|gambar|foto)?\s*"
            r"(?:\"([^\"]+)\"|'([^']+)'|(.+?))\s+(?:ke|via|to)\s+"
            r"(whatsapp|wa|gmail|email|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}|\+?\d[\d\s-]{6,})(?:\s+(?:ke\s+)?([^\s]+))?",
            cleaned_text,
            re.IGNORECASE,
        )
        if dispatch_match:
            target_hint = (dispatch_match.group(1) or dispatch_match.group(2) or dispatch_match.group(3) or "").strip()
            channel_or_target = dispatch_match.group(4).strip()
            extra_recipient = (dispatch_match.group(5) or "").strip()

            if "@" in channel_or_target or channel_or_target.lower() in ("gmail", "email"):
                return {
                    "ok": True,
                    "reply": (
                        "Pengiriman email/Gmail tidak didukung. Fulgur hanya dapat menyiapkan pengiriman "
                        f"lewat WhatsApp Desktop. Coba: \"Kirim {target_hint} ke whatsapp\"."
                    ),
                    "tool_results": [],
                    "pending_approvals": [],
                    "ai_mode": "local_fallback",
                }
            elif channel_or_target.lower() in ("whatsapp", "wa"):
                recipient = extra_recipient or str(cfg.get("whatsapp", {}).get("default_phone") or "")
            else:
                recipient = channel_or_target

            search_res = self._search_with_candidates(
                {"query": target_hint, "limit": 10, "filename_only": True},
                folder_candidates,
                cfg,
            )
            matches = search_res.get("results", [])
            if not search_res.get("ok") or not matches:
                return {
                    "ok": True,
                    "reply": search_res.get("error") or f"Berkas '{target_hint}' tidak ditemukan untuk dikirim.",
                    "tool_results": [{"tool": "search_files", "result": search_res}],
                    "pending_approvals": [],
                    "ai_mode": "local_fallback",
                }

            prep_res = self._execute_tool(
                "prepare_dispatch",
                {
                    "channel": "whatsapp",
                    "recipient": recipient,
                    "file_paths": [matches[0]["path"]],
                    "subject": f"Kiriman berkas {matches[0]['name']}",
                    "message": f"Mengirim berkas {matches[0]['name']} via Fulgur.",
                },
                cfg,
            )
            tool_results.append({"tool": "prepare_dispatch", "result": prep_res})
            if prep_res.get("ok"):
                pending_approvals.append(prep_res)
                reply = (
                    f"Draf pengiriman `{matches[0]['name']}` via **WHATSAPP DESKTOP** sudah disiapkan. "
                    "Silakan tinjau lalu klik **Setujui & Kirim** pada kartu konfirmasi di bawah."
                )
            else:
                reply = prep_res.get("error", "Gagal menyiapkan pengiriman.")

            return {
                "ok": True,
                "reply": reply,
                "tool_results": tool_results,
                "pending_approvals": pending_approvals,
                "ai_mode": "local_fallback",
            }

        # 4. Deteksi SEARCH: "cari / temukan / dimana / tolong cariin ..."
        quoted_search = re.search(r"\"([^\"]+)\"|'([^']+)'", cleaned_text)
        ext_hits = re.findall(r"(?:\.|\b)(pdf|docx|pptx|xlsx|jpg|jpeg|png|txt|md|csv)\b", cleaned_text, re.IGNORECASE)

        if quoted_search:
            cleaned_query = (quoted_search.group(1) or quoted_search.group(2) or "").strip()
        else:
            cleaned_query = SEARCH_LEAD_FILLER_RE.sub("", cleaned_text).strip()
            # Ulangi sekali jika masih tersisa kata pengisi berantai (mis. "tolong carikan file yang namanya ...")
            cleaned_query = SEARCH_LEAD_FILLER_RE.sub("", cleaned_query).strip()
            cleaned_query = SEARCH_INNER_NOISE_RE.sub(" ", cleaned_query).strip()
            cleaned_query = SEARCH_TAIL_FILLER_RE.sub("", cleaned_query).strip()
            cleaned_query = re.sub(r"\s+", " ", cleaned_query).strip(" ?!.\"'")

        # Hanya cabut ekstensi yang menempel sebagai kata ekstensi / akhiran .ext, tanpa meninggalkan titik
        query_no_ext = re.sub(
            r"(?:\s+|\.)?(?:\b(?:pdf|docx|pptx|xlsx|jpg|jpeg|png|txt|md|csv)\b)",
            lambda m: "" if m.group(0).startswith((".", " ")) else "",
            cleaned_query,
            flags=re.IGNORECASE,
        )
        query_no_ext = re.sub(r"\s+", " ", query_no_ext).strip(" ?!.\"'")

        search_args: dict[str, Any] = {
            "query": query_no_ext or cleaned_query,
            "limit": 20,
        }
        if ext_hits:
            search_args["extensions"] = list({e.lower() for e in ext_hits})
            if not query_no_ext:
                search_args["query"] = ""

        search_res = self._search_with_candidates(search_args, folder_candidates, cfg)
        # Jika query + filter ekstensi tidak cocok (mis. ekstensi file aslinya .jpeg sedangkan user ketik lain), coba tanpa filter ekstensi
        if search_res.get("ok") and search_res.get("count", 0) == 0 and search_args.get("extensions") and search_args.get("query"):
            retry_args = {k: v for k, v in search_args.items() if k != "extensions"}
            retry_res = self._search_with_candidates(retry_args, folder_candidates, cfg)
            if retry_res.get("ok") and retry_res.get("count", 0) > 0:
                search_res = retry_res

        tool_results.append({"tool": "search_files", "result": search_res})

        if not search_res.get("ok"):
            reply = search_res.get("error", "Gagal mencari berkas.")
        elif search_res.get("count", 0) == 0:
            reply = "Tidak ditemukan berkas yang cocok di folder pengguna."
        else:
            reply = f"Ditemukan {search_res['count']} berkas yang cocok."

        return {
            "ok": True,
            "reply": reply,
            "tool_results": tool_results,
            "pending_approvals": [],
            "ai_mode": "local_fallback",
        }
