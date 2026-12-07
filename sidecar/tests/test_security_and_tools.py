"""Pengujian keamanan, sandbox, dan 4 kemampuan inti Fulgur."""

from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

from fulgur_engine.security import SecurityViolationError, validate_allowed_path
from fulgur_engine.tools.convert_file import _write_minimal_docx, convert_file, find_libreoffice
from fulgur_engine.tools.dispatch import (
    ApprovalStore,
    cancel_dispatch,
    execute_dispatch,
    prepare_dispatch,
)
from fulgur_engine.tools.rename_file import rename_file
from fulgur_engine.tools.search_files import search_files


class TestFulgurSecurityAndTools(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.allowed_dir = self.root / "AllowedWork"
        self.outside_dir = self.root / "OutsideSecret"
        self.allowed_dir.mkdir()
        self.outside_dir.mkdir()
        self.allowed = [str(self.allowed_dir)]

        # Siapkan file uji
        (self.allowed_dir / "catatan.txt").write_text(
            "Anggaran kuartal ketiga dan jadwal pengiriman Decora.",
            encoding="utf-8",
        )
        _write_minimal_docx(
            "Laporan PKL Semester Akhir\nImplementasi arsitektur lokal Fulgur.",
            self.allowed_dir / "laporan_pkl.docx",
        )
        (self.outside_dir / "rahasia.txt").write_text("rahasia sistem", encoding="utf-8")

        # Gambar PNG uji
        img = Image.new("RGB", (64, 64), color=(15, 118, 110))
        img.save(self.allowed_dir / "poster.png", "PNG")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_path_sandbox_blocks_outside_and_traversal(self) -> None:
        outside_file = self.outside_dir / "rahasia.txt"
        with self.assertRaises(SecurityViolationError):
            validate_allowed_path(str(outside_file), self.allowed)

        traversal = self.allowed_dir / ".." / "OutsideSecret" / "rahasia.txt"
        with self.assertRaises(SecurityViolationError):
            validate_allowed_path(str(traversal), self.allowed)

        # Tolak akses direktori sistem operasi walaupun dalam mode akses penuh (izin instalasi)
        sys_target = Path(os.environ.get("WINDIR", r"C:\Windows")) / "System32" / "drivers" / "etc" / "hosts"
        if os.name == "nt" and sys_target.exists():
            with self.assertRaises(SecurityViolationError):
                validate_allowed_path(str(sys_target), None)

        # Dalam mode akses penuh (None / []), path pengguna otomatis diizinkan tanpa perlu izin folder
        resolved_outside = validate_allowed_path(str(outside_file), None)
        self.assertEqual(resolved_outside, outside_file.resolve())

    def test_search_files_by_filename_extension_and_docx_content(self) -> None:
        by_name = search_files(self.allowed, query="laporan")
        self.assertTrue(by_name["ok"])
        self.assertEqual(by_name["count"], 1)
        self.assertEqual(by_name["results"][0]["name"], "laporan_pkl.docx")

        by_content = search_files(self.allowed, content_query="arsitektur lokal Fulgur")
        self.assertTrue(by_content["ok"])
        self.assertEqual(by_content["count"], 1)
        self.assertEqual(by_content["results"][0]["match_type"], "content")
        self.assertIn("Fulgur", by_content["results"][0]["snippet"])

        by_ext = search_files(self.allowed, extensions=["png"])
        self.assertEqual(by_ext["count"], 1)
        self.assertEqual(by_ext["results"][0]["name"], "poster.png")

        # Pencocokan spasi vs underscore, compact (tanpa spasi), dan typo ringan (fuzzy)
        (self.allowed_dir / "gambarjose2.jpeg").write_bytes(b"img")
        by_space = search_files(self.allowed, query="laporan pkl")
        self.assertEqual(by_space["results"][0]["name"], "laporan_pkl.docx")

        by_compact = search_files(self.allowed, query="gambar jose")
        self.assertEqual(by_compact["results"][0]["name"], "gambarjose2.jpeg")

        by_ext_in_query = search_files(self.allowed, query="laporan.docx")
        self.assertEqual(by_ext_in_query["results"][0]["name"], "laporan_pkl.docx")

        by_fuzzy = search_files(self.allowed, query="laporn pkl")
        self.assertEqual(by_fuzzy["results"][0]["name"], "laporan_pkl.docx")

    def test_rename_file_preserves_extension_and_refuses_overwrite(self) -> None:
        source = self.allowed_dir / "laporan_pkl.docx"
        res = rename_file(self.allowed, source_path=str(source), new_name="Decora")
        self.assertTrue(res["ok"])
        self.assertEqual(res["new_name"], "Decora.docx")
        self.assertTrue((self.allowed_dir / "Decora.docx").exists())
        self.assertFalse(source.exists())

        # Tolak perubahan ekstensi secara eksplisit
        with self.assertRaises(SecurityViolationError):
            rename_file(
                self.allowed,
                source_path=str(self.allowed_dir / "Decora.docx"),
                new_name="Decora.exe",
            )

        # Tolak penimpaan file yang sudah ada
        (self.allowed_dir / "bentrok.docx").write_bytes(b"existing")
        with self.assertRaises(SecurityViolationError):
            rename_file(
                self.allowed,
                source_path=str(self.allowed_dir / "Decora.docx"),
                new_name="bentrok",
            )

    def test_convert_image_to_pdf_is_non_destructive(self) -> None:
        src = self.allowed_dir / "poster.png"
        res = convert_file(self.allowed, source_path=str(src), target_format="pdf")
        self.assertTrue(res["ok"])
        self.assertTrue(res["non_destructive"])
        self.assertEqual(res["target_name"], "poster.pdf")
        self.assertTrue(src.exists())
        self.assertTrue(Path(res["target_path"]).exists())

        # Konversi kedua tidak menimpa poster.pdf yang sudah ada
        res2 = convert_file(self.allowed, source_path=str(src), target_format="pdf")
        self.assertEqual(res2["target_name"], "poster (1).pdf")
        self.assertTrue(Path(res2["target_path"]).exists())

    def test_convert_docx_to_pdf_if_libreoffice_present(self) -> None:
        if not find_libreoffice():
            self.skipTest("LibreOffice tidak terpasang di lingkungan uji.")
        src = self.allowed_dir / "laporan_pkl.docx"
        res = convert_file(self.allowed, source_path=str(src), target_format="pdf")
        self.assertTrue(res["ok"])
        self.assertEqual(res["target_name"], "laporan_pkl.pdf")
        self.assertTrue(src.exists())
        self.assertTrue(Path(res["target_path"]).exists())
        self.assertGreater(res["size_bytes"], 0)

    def test_dispatch_requires_human_approval_before_sending(self) -> None:
        store = ApprovalStore()
        src = self.allowed_dir / "catatan.txt"
        draft = prepare_dispatch(
            store,
            self.allowed,
            channel="whatsapp",
            recipient="081234567890",
            file_paths=[str(src)],
            message="Laporan terbaru",
        )
        self.assertTrue(draft["ok"])
        self.assertTrue(draft["requires_approval"])
        self.assertEqual(draft["status"], "pending")
        self.assertEqual(draft["channel"], "whatsapp")
        self.assertEqual(draft["recipient"], "6281234567890")

        cfg = {
            "access_mode": "restricted",
            "allowed_folders": self.allowed,
            "whatsapp": {"default_phone": "081234567890"},
        }

        # Tanpa confirm=True wajib ditolak
        with self.assertRaises(SecurityViolationError):
            execute_dispatch(store, cfg, approval_id=draft["approval_id"], confirm=False)

        # Dengan confirm=True baru menyalin berkas ke clipboard, membuka WhatsApp Desktop URI, dan menempelkan berkas
        with (
            patch("fulgur_engine.tools.dispatch._copy_files_to_clipboard", return_value=True) as mock_clip,
            patch("fulgur_engine.tools.dispatch._launch_whatsapp_uri") as mock_launch,
            patch("fulgur_engine.tools.dispatch._paste_files_into_whatsapp", return_value=True) as mock_paste,
        ):
            sent = execute_dispatch(store, cfg, approval_id=draft["approval_id"], confirm=True)
            self.assertTrue(sent["ok"])
            self.assertEqual(sent["status"], "executed")
            self.assertEqual(sent["channel"], "whatsapp")
            self.assertTrue(sent["clipboard_copied"])
            self.assertTrue(sent["auto_attached"])
            self.assertTrue(sent["auto_sent"])
            self.assertIn("whatsapp://send?", sent["uri"])
            self.assertIn("phone=6281234567890", sent["uri"])
            mock_clip.assert_called_once()
            mock_launch.assert_called_once()
            mock_paste.assert_called_once_with(auto_send=True)

        # Tidak boleh dijalankan ulang setelah status executed
        with self.assertRaises(SecurityViolationError):
            execute_dispatch(store, cfg, approval_id=draft["approval_id"], confirm=True)

        # Telegram sudah digantikan oleh WhatsApp
        with self.assertRaises(SecurityViolationError):
            prepare_dispatch(
                store,
                self.allowed,
                channel="telegram",
                recipient="12345",
                file_paths=[str(src)],
            )

    def test_cancel_dispatch_prevents_execution(self) -> None:
        store = ApprovalStore()
        src = self.allowed_dir / "catatan.txt"
        draft = prepare_dispatch(
            store,
            self.allowed,
            channel="whatsapp",
            recipient="081234567890",
            file_paths=[str(src)],
        )
        cancelled = cancel_dispatch(store, approval_id=draft["approval_id"])
        self.assertEqual(cancelled["status"], "cancelled")

        with self.assertRaises(SecurityViolationError):
            execute_dispatch(
                store,
                {"allowed_folders": self.allowed},
                approval_id=draft["approval_id"],
                confirm=True,
            )

    def test_dispatch_is_whatsapp_only_and_rejects_email(self) -> None:
        store = ApprovalStore()
        src = self.allowed_dir / "catatan.txt"

        # Saluran email/Gmail ditolak, dengan nama apa pun
        for channel in ("gmail", "email", "mail", "Gmail"):
            with self.assertRaises(SecurityViolationError, msg=channel):
                prepare_dispatch(
                    store,
                    self.allowed,
                    channel=channel,
                    recipient="user@example.com",
                    file_paths=[str(src)],
                )

        # Penerima berupa alamat email ditolak walau saluran WhatsApp
        with self.assertRaises(SecurityViolationError):
            prepare_dispatch(
                store,
                self.allowed,
                channel="whatsapp",
                recipient="user@example.com",
                file_paths=[str(src)],
            )

        # Saluran dan penerima boleh dikosongkan: default WhatsApp, kontak dipilih di aplikasi WA
        draft = prepare_dispatch(store, self.allowed, file_paths=[str(src)])
        self.assertEqual(draft["channel"], "whatsapp")
        self.assertEqual(draft["recipient"], "")
        self.assertEqual(draft["status"], "pending")

        # Tidak ada sisa modul pengiriman email di engine
        import fulgur_engine.tools.dispatch as dispatch_module

        self.assertFalse(hasattr(dispatch_module, "_send_via_gmail"))

    def test_copy_and_move_file_between_folders_with_safety_guards(self) -> None:
        from fulgur_engine.tools.transfer_file import copy_file, move_file

        src = self.allowed_dir / "catatan.txt"
        dest_copy = self.allowed_dir / "arsip_salin"
        dest_copy.mkdir(exist_ok=True)
        dest_move = self.allowed_dir / "arsip_pindah"
        dest_move.mkdir(exist_ok=True)

        # Copy bersifat non-destruktif & otomatis membuat salinan baru jika sudah ada
        c1 = copy_file(self.allowed, source_path=str(src), destination_folder=str(dest_copy))
        self.assertTrue(c1["ok"])
        self.assertTrue(src.exists())
        self.assertTrue(Path(c1["target_path"]).exists())

        c2 = copy_file(self.allowed, source_path=str(src), destination_folder=str(dest_copy))
        self.assertTrue(c2["ok"])
        self.assertEqual(c2["target_name"], "catatan (1).txt")

        # Move memindahkan berkas ke folder tujuan dan menolak overwrite jika nama sama sudah ada
        copied_file = Path(c1["target_path"])
        m1 = move_file(self.allowed, source_path=str(copied_file), destination_folder=str(dest_move))
        self.assertTrue(m1["ok"])
        self.assertFalse(copied_file.exists())
        self.assertTrue(Path(m1["new_path"]).exists())

        with self.assertRaises(SecurityViolationError):
            move_file(self.allowed, source_path=str(src), destination_folder=str(dest_move))

        # Ditolak menyalin ke folder di luar allowed_folders / direktori sistem
        with self.assertRaises(SecurityViolationError):
            copy_file(self.allowed, source_path=str(src), destination_folder=str(self.outside_dir))


if __name__ == "__main__":
    unittest.main()
