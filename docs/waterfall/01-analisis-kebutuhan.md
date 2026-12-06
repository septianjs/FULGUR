# Tahap 1: Analisis Kebutuhan Sistem (Software Requirements Specification)

**Proyek:** Fulgur — AI-Powered Desktop File & Dispatch Assistant  
**Target Platform:** Windows 10 / Windows 11 (Distribusi Mandiri Microsoft Store `.msix`, Local-First)  
**Metodologi:** Waterfall

---

## 1. Tujuan & Ruang Lingkup
Fulgur adalah asisten desktop berbasis kecerdasan buatan yang berjalan secara **local-first** di Windows 10/11 tanpa biaya server/hosting terpusat. Pengguna dapat mencari, mengganti nama, mengonversi format, dan mengirimkan berkas melalui perintah bahasa alami pada sebuah jendela **Floating Mini-Overlay Widget**.

---

## 2. Pemangku Kepentingan & Target Pengguna
- **Pekerja Kantoran & Mahasiswa:** Mencari dokumen berdasarkan kata kunci isi PDF/DOCX, merapikan penamaan berkas, dan mengonversi laporan ke PDF sebelum dikirim lewat WhatsApp Desktop.
- **Freelancer & Kreator:** Mengonversi aset gambar (`JPG`/`PNG`) ↔ `PDF` atau materi presentasi (`PPTX`/`XLSX`) secara instan tanpa membuka aplikasi berat.
- **Pengguna Laptop Harian:** Akses cepat lewat shortcut keyboard (`Alt + Space` / `Ctrl + Shift + F`) dalam bentuk bilah input ringkas (*collapsed pill*).

---

## 3. Kebutuhan Fungsional (Functional Requirements)

| Kode | Kemampuan | Deskripsi Kebutuhan |
| :--- | :--- | :--- |
| **FR-01** | **Smart File Search (`search_files`)** | Memindai folder yang diizinkan pengguna (*Allowed Folders*) berdasarkan nama berkas, ekstensi, rentang tanggal modifikasi, serta kata kunci isi teks di dalam berkas PDF, DOCX, TXT, MD, dan CSV. |
| **FR-02** | **Safe File Rename (`rename_file`)** | Mengubah nama berkas secara presisi di dalam folder yang diizinkan, menolak penimpaan berkas yang sudah ada (*anti-overwrite*), dan mempertahankan ekstensi asli berkas secara paksa. |
| **FR-03** | **Instant Format Conversion (`convert_file`)** | Mengonversi format dokumen (`DOCX`, `PPTX`, `XLSX`, `JPG`, `PNG` ↔ `PDF`) secara lokal menggunakan mesin desktop (LibreOffice / Microsoft Office COM / Pillow + pypdf) dan menyimpan hasil sebagai berkas baru berdampingan (*non-destructive*). |
| **FR-04** | **Controlled File Dispatch (`prepare_dispatch` & `execute_dispatch`)** | Menyusun draf pengiriman berkas ke **WhatsApp Desktop** beserta kartu konfirmasi **Human-in-the-Loop** (`prepare_dispatch`). Pengiriman (`execute_dispatch`), yaitu membuka WhatsApp Desktop dan menyalin berkas ke clipboard, hanya berjalan setelah pengguna menekan tombol persetujuan eksplisit. Pengiriman email/Gmail tidak didukung. |
| **FR-05** | **AI Tool Calling Fleksibel** | Mendukung model lokal (**Ollama**) maupun penyedia API OpenAI-compatible (**OpenAI / NVIDIA NIM / Groq / Custom Base URL**) melalui pengaturan lokal, dilengkapi parser deterministik cadangan saat model tidak aktif. |
| **FR-06** | **Floating Mini-Overlay Widget** | Antarmuka frameless transparan (*glassmorphism* beraksen teal + input pill putih kontras), mendukung **Expand/Collapse**, **Draggable WebView**, dan pemanggilan melalui shortcut keyboard global. |
| **FR-07** | **Konfigurasi Lokal & Keamanan Folder** | Pengguna menentukan daftar *Allowed Folders*, penyedia AI, serta nomor WhatsApp default yang disimpan secara lokal di `%APPDATA%\Fulgur`. |

---

## 4. Kebutuhan Non-Fungsional & Prinsip Keamanan

1. **NFR-01 — Anti-Delete Policy:** Sistem tidak menyediakan tool atau endpoint untuk menghapus berkas pengguna (`os.remove`, `unlink`, `shutil.rmtree` dilarang pada berkas pengguna).
2. **NFR-02 — No-Content-Edit Policy:** Sistem tidak memodifikasi isi dokumen asli. Seluruh konversi menghasilkan berkas baru dengan penamaan aman (`nama_converted.pdf`, dst.).
3. **NFR-03 — Path Sandboxing:** Setiap operasi file wajib melewati kanonisasi path (`Path.resolve()`) dan validasi apakah berada di dalam daftar *Allowed Folders* untuk mencegah *path traversal*.
4. **NFR-04 — Human-in-the-Loop Dispatch:** Tidak ada pengiriman berkas ke WhatsApp yang boleh berjalan tanpa `approval_token` yang dikonfirmasi langsung melalui kartu UI.
5. **NFR-05 — Ringan & Responsif:** Frontend Tauri + Vue.js berukuran ringkas dengan animasi GPU-friendly (`transform`, `opacity`) serta mendukung `prefers-reduced-motion` dan kontras WCAG AA.
6. **NFR-06 — Kesiapan Kemasan MSIX:** Struktur biner memisahkan host Tauri (`src-tauri`) dan sidecar Python (`engine.exe` via PyInstaller) sesuai skema `externalBin` untuk sertifikasi Microsoft Store.
