"""Pengujian FulgurAgent (Tool Calling, Anti-Delete Guard) dan Server HTTP lokal."""

from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

import requests

from fulgur_engine.config import save_config
from fulgur_engine.server import FulgurHttpServer
from fulgur_engine.tools.convert_file import _write_minimal_docx


class TestFulgurAgentAndServer(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.work_dir = self.root / "Dokumen"
        self.work_dir.mkdir()
        self.cfg_path = self.root / "config.json"

        self.env_patcher = patch.dict(os.environ, {"FULGUR_CONFIG_PATH": str(self.cfg_path)})
        self.env_patcher.start()

        save_config(
            {
                "access_mode": "restricted",
                "allowed_folders": [str(self.work_dir)],
                "ai": {"provider": "auto", "api_key": "", "ollama_url": "http://127.0.0.1:59999"},
                "whatsapp": {"default_phone": "08123456789"},
            }
        )

        _write_minimal_docx("Proposal Proyek Fulgur", self.work_dir / "laporan pkl.docx")

        self.server = FulgurHttpServer(("127.0.0.1", 0))
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.env_patcher.stop()
        self.tmp.cleanup()

    def test_health_and_settings_endpoints(self) -> None:
        health = requests.get(f"{self.base_url}/api/health", timeout=5).json()
        self.assertTrue(health["ok"])
        self.assertIn("search_files", health["capabilities"])

        settings = requests.get(f"{self.base_url}/api/settings", timeout=5).json()
        self.assertTrue(settings["ok"])
        self.assertEqual(settings["settings"]["whatsapp"]["default_phone"], "08123456789")
        self.assertTrue(settings["settings"]["install_permission_granted"])

    def test_anti_delete_and_no_content_edit_guards(self) -> None:
        res_del = requests.post(
            f"{self.base_url}/api/chat",
            json={"message": "Tolong hapus file laporan pkl.docx"},
            timeout=5,
        ).json()
        self.assertTrue(res_del["ok"])
        self.assertEqual(res_del["ai_mode"], "guard")
        self.assertIn("Anti-Delete", res_del["reply"])
        self.assertTrue((self.work_dir / "laporan pkl.docx").exists())

        res_edit = requests.post(
            f"{self.base_url}/api/chat",
            json={"message": "Tolong edit isi dokumen laporan pkl"},
            timeout=5,
        ).json()
        self.assertEqual(res_edit["ai_mode"], "guard")
        self.assertIn("No-Content-Edit", res_edit["reply"])

    def test_local_fallback_rename_and_prepare_dispatch(self) -> None:
        res_rename = requests.post(
            f"{self.base_url}/api/chat",
            json={"message": 'Ubah nama berkas laporan pkl menjadi "Decora"'},
            timeout=5,
        ).json()
        self.assertTrue(res_rename["ok"])
        self.assertTrue((self.work_dir / "Decora.docx").exists())
        self.assertIn("Decora.docx", res_rename["reply"])

        res_dispatch = requests.post(
            f"{self.base_url}/api/chat",
            json={"message": "Kirim Decora ke whatsapp"},
            timeout=5,
        ).json()
        self.assertTrue(res_dispatch["ok"])
        self.assertEqual(len(res_dispatch["pending_approvals"]), 1)
        approval = res_dispatch["pending_approvals"][0]
        self.assertEqual(approval["channel"], "whatsapp")
        self.assertEqual(approval["recipient"], "628123456789")
        self.assertEqual(approval["status"], "pending")

        # Uji mode akses penuh (izin saat instalasi) dapat mengoperasikan folder lain tanpa izin manual
        other_dir = self.root / "TanpaDaftarFolder"
        other_dir.mkdir()
        extra_file = other_dir / "catatan_bebas.txt"
        extra_file.write_text("uji akses penuh", encoding="utf-8")
        save_config({"access_mode": "full", "allowed_folders": []})
        res_full = self.server.agent._execute_tool(
            "rename_file",
            {"source_path": str(extra_file), "new_name": "catatan_baru"},
            {"access_mode": "full", "allowed_folders": []},
        )
        self.assertTrue(res_full["ok"])
        self.assertTrue((other_dir / "catatan_baru.txt").exists())

    def test_greeting_and_quoted_rename_with_location_hint(self) -> None:
        save_config({"access_mode": "full", "allowed_folders": []})

        res_hi = requests.post(
            f"{self.base_url}/api/chat",
            json={"message": "hai"},
            timeout=5,
        ).json()
        self.assertTrue(res_hi["ok"])
        self.assertEqual(res_hi["tool_results"], [])
        self.assertIn("Fulgur", res_hi["reply"])

        fake_desktop = self.root / "OneDriveDesktop"
        fake_desktop.mkdir()
        wa_img = fake_desktop / "WhatsApp Image 2026-11-30 at 08.51.52.jpeg"
        wa_img.write_bytes(b"fake-jpeg")

        with patch("fulgur_engine.ai.agent.resolve_folder_candidates", return_value=[str(fake_desktop)]):
            res_rename = requests.post(
                f"{self.base_url}/api/chat",
                json={
                    "message": 'ubah nama file "WhatsApp Image 2026-11-30 at 08.51.52" pada desktop menjadi "gambarjose2"'
                },
                timeout=5,
            ).json()

        self.assertTrue(res_rename["ok"])
        self.assertTrue((fake_desktop / "gambarjose2.jpeg").exists())
        self.assertFalse(wa_img.exists())
        self.assertIn("gambarjose2.jpeg", res_rename["reply"])

    def test_natural_indonesian_search_and_nvidia_defaults(self) -> None:
        settings = requests.get(f"{self.base_url}/api/settings", timeout=5).json()["settings"]
        self.assertEqual(settings["ai"]["api_base_url"], "https://integrate.api.nvidia.com/v1")
        self.assertEqual(settings["ai"]["api_model"], "nvidia/nemotron-3.5-lightning-30b-a3b")

        save_config({"access_mode": "restricted", "allowed_folders": [str(self.work_dir)]})
        for prompt in (
            "tolong cariin file laporan pkl saya di laptop",
            "dimana letak file laporan.docx?",
        ):
            res = requests.post(f"{self.base_url}/api/chat", json={"message": prompt}, timeout=5).json()
            self.assertTrue(res["ok"], prompt)
            self.assertEqual(res["tool_results"][0]["tool"], "search_files", prompt)
            self.assertGreaterEqual(res["tool_results"][0]["result"]["count"], 1, prompt)
            self.assertEqual(res["tool_results"][0]["result"]["results"][0]["name"], "laporan pkl.docx", prompt)

    def test_email_dispatch_is_refused_in_fallback_and_tool_layer(self) -> None:
        for text in (
            "Kirim laporan pkl ke budi@contoh.com",
            "Kirim laporan pkl ke gmail",
            "Kirim laporan pkl via email",
        ):
            res = requests.post(f"{self.base_url}/api/chat", json={"message": text}, timeout=5).json()
            self.assertTrue(res["ok"], text)
            self.assertEqual(res["pending_approvals"], [], text)
            self.assertIn("tidak didukung", res["reply"], text)

        cfg = {"access_mode": "restricted", "allowed_folders": [str(self.work_dir)]}
        res_tool = self.server.agent._execute_tool(
            "prepare_dispatch",
            {
                "channel": "gmail",
                "recipient": "budi@contoh.com",
                "file_paths": [str(self.work_dir / "laporan pkl.docx")],
            },
            cfg,
        )
        self.assertFalse(res_tool["ok"])
        self.assertIn("tidak didukung", res_tool["error"])

        res_ok = self.server.agent._execute_tool(
            "prepare_dispatch",
            {"file_paths": [str(self.work_dir / "laporan pkl.docx")]},
            cfg,
        )
        self.assertTrue(res_ok["ok"])
        self.assertEqual(res_ok["channel"], "whatsapp")

    def test_gmail_is_gone_from_schema_and_settings(self) -> None:
        from fulgur_engine.ai.schemas import FULGUR_TOOLS

        dispatch_tool = next(t for t in FULGUR_TOOLS if t["function"]["name"] == "prepare_dispatch")
        props = dispatch_tool["function"]["parameters"]["properties"]
        self.assertNotIn("channel", props)
        self.assertEqual(dispatch_tool["function"]["parameters"]["required"], ["file_paths"])

        settings = requests.get(f"{self.base_url}/api/settings", timeout=5).json()["settings"]
        self.assertNotIn("gmail", settings)

        self.cfg_path.write_text(
            json.dumps({"gmail": {"credentials_path": "x.json"}, "whatsapp": {"default_phone": "0811"}}),
            encoding="utf-8",
        )
        res = requests.post(
            f"{self.base_url}/api/settings",
            json={"gmail": {"credentials_path": "y.json"}, "whatsapp": {"default_phone": "0822"}},
            timeout=5,
        ).json()
        self.assertTrue(res["ok"])
        self.assertNotIn("gmail", res["settings"])
        self.assertNotIn("gmail", json.loads(self.cfg_path.read_text(encoding="utf-8")))

    def test_openai_compatible_tool_calling_loop(self) -> None:
        save_config(
            {
                "ai": {
                    "provider": "openai_compatible",
                    "api_base_url": "https://api.example.test/v1",
                    "api_key": "sk-test",
                    "api_model": "test-model",
                }
            }
        )

        responses = [
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call_1",
                                    "type": "function",
                                    "function": {
                                        "name": "search_files",
                                        "arguments": json.dumps({"query": "laporan"}),
                                    },
                                }
                            ],
                        }
                    }
                ]
            },
            {
                "choices": [
                    {
                        "message": {
                            "role": "assistant",
                            "content": "Ditemukan laporan pkl.docx di folder Dokumen.",
                        }
                    }
                ]
            },
        ]

        class FakeHttpResp:
            def __init__(self, body: dict) -> None:
                self._body = body

            def raise_for_status(self) -> None:
                return None

            def json(self) -> dict:
                return self._body

        session = requests.Session()
        with patch(
            "fulgur_engine.ai.agent.requests.post",
            side_effect=[FakeHttpResp(r) for r in responses],
        ):
            res = session.post(
                f"{self.base_url}/api/chat",
                json={"message": "Carikan file laporan"},
                timeout=5,
            ).json()

        self.assertTrue(res["ok"])
        self.assertEqual(res["ai_mode"], "openai_compatible")
        self.assertEqual(len(res["tool_results"]), 1)
        self.assertEqual(res["tool_results"][0]["tool"], "search_files")
        self.assertIn("laporan pkl.docx", res["reply"])


if __name__ == "__main__":
    unittest.main()
