# Tahap 3: Rancangan Implementasi Teknis

**Proyek:** Fulgur — AI-Powered Desktop File & Dispatch Assistant

---

## 1. Struktur Modul Implementasi

### A. Python Sidecar (`sidecar/`)
- `fulgur_engine/config.py`: Manajemen konfigurasi lokal JSON di `%APPDATA%\Fulgur\config.json` (fallback `~/.fulgur/config.json`) untuk `allowed_folders`, pengaturan AI (`provider`: `auto` | `ollama` | `openai_compatible`, `model`, `base_url`, `api_key`), dan konfigurasi saluran kirim (`whatsapp`).
- `fulgur_engine/security.py`:
  - `validate_allowed_path(path, allowed_folders)`: Resolusi symlink/relative traversal dan verifikasi prefix direktori yang diizinkan.
  - `safe_target_name(source_path, new_stem)`: Mengunci ekstensi asli dan memastikan tidak menimpa berkas yang sudah ada.
  - `non_destructive_output_path(source_path, target_ext)`: Menghasilkan nama berkas baru (`name.ext`, atau `name (1).ext` bila sudah ada) tanpa menyentuh berkas sumber.
- `fulgur_engine/tools/search_files.py`: Pencarian berbasis nama, ekstensi, rentang `mtime`, serta ekstraksi isi teks PDF (`pypdf`) dan DOCX (`python-docx` / parser XML `word/document.xml` bawaan).
- `fulgur_engine/tools/rename_file.py`: Implementasi aman `rename_file` tanpa overwrite & tanpa mengubah ekstensi.
- `fulgur_engine/tools/convert_file.py`: Konversi lokal dua arah `DOCX / PPTX / XLSX / JPG / PNG <-> PDF` melalui LibreOffice (`soffice --headless`), Microsoft Office COM (opsional di Windows), Pillow (`JPG/PNG -> PDF`), serta ekstraksi/render gambar (`PDF -> PNG/JPG`, `PDF -> DOCX/XLSX`).
- `fulgur_engine/tools/dispatch.py`: Penyimpanan sementara draf persetujuan (`ApprovalStore`) untuk `prepare_dispatch` dan eksekutor `execute_dispatch` via WhatsApp Desktop (URI `whatsapp://send` + penyalinan berkas ke clipboard Windows). Saluran email/Gmail ditolak.
- `fulgur_engine/ai/agent.py`: Orkestrator tool calling multi-turn untuk Ollama (`/api/chat`) maupun OpenAI-compatible (`/chat/completions`), serta parser maksud lokal (*deterministic fallback*) agar perintah dasar tetap bekerja bahkan sebelum API/Ollama dikonfigurasi.
- `fulgur_engine/server.py` & `cli.py`: Server HTTP lokal `127.0.0.1` dengan port dinamis atau terkonfigurasi (`8765` default dev, port acak aman pada sidecar Tauri dengan pesan kesiapan JSON di stdout).

### B. Frontend Vue.js (`src/`)
- `App.vue`: Pengelola state global overlay (`isExpanded`, `messages`, `settings`, `pendingApprovals`, status koneksi sidecar).
- `components/TopHandleBar.vue`: Handle frosted bergaya komponen Figma (lekukan `v` saat expand, puncak `^` saat collapse) + tombol cepat pengaturan dan tombol aksesibilitas pindah posisi.
- `components/ChatTimeline.vue`: Daftar gelembung chat teal dan kartu hasil (`SearchResultsCard`, `RenameResultCard`, `ConvertResultCard`, `DispatchApprovalCard`).
- `components/FloatingInputPill.vue`: Input pill putih kontras tinggi dengan drag-grip, textarea aman-IME, dan tombol kirim lingkaran teal.
- `components/SettingsDialog.vue`: Dialog modal `<dialog closedby="any">` untuk konfigurasi folder aman, AI provider, dan WhatsApp.

### C. Host Desktop Tauri (`src-tauri/`)
- `src-tauri/src/lib.rs`:
  - Menjalankan sidecar `engine` (`tauri-plugin-shell`) dan meneruskan port lokal ke WebView.
  - Menyediakan command `set_overlay_expanded(expanded: bool)` untuk mengubah ukuran jendela secara mulus antara bilah ringkas (`480x104`) dan panel terbuka (`480x580`).
  - Mendaftarkan shortcut global (`Alt+Space`) untuk toggle overlay.
