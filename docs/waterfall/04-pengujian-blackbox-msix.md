# Tahap 4 & 5: Rencana Pengujian Black Box, Sertifikasi Microsoft Store (.msix), & Publikasi

**Proyek:** Fulgur — AI-Powered Desktop File & Dispatch Assistant

---

## 1. Skenario Pengujian Black Box

| ID Uji | Fitur | Skenario Input | Hasil yang Diharapkan | Status |
| :--- | :--- | :--- | :--- | :--- |
| **BB-01** | Expand / Collapse | Klik handle chevron pada mode collapsed | Panel mengembang ke atas menampilkan riwayat chat; klik lagi kembali menjadi collapsed pill. | Otomatis / Manual |
| **BB-02** | Draggable Widget | Seret handle atas atau grip pada input pill | Widget berpindah bebas ke sudut layar tanpa memicu submit form. | Manual / Pointer |
| **BB-03** | Smart File Search | `"Cari file laporan pkl di folder kerja"` | Mengembalikan daftar berkas cocok (nama, ekstensi, tanggal, cuplikan isi PDF/DOCX). | Teruji (`unittest`) |
| **BB-04** | Guard Path Traversal | Permintaan membaca file di luar *Allowed Folders* (mis. `C:\Windows\System32`) | Ditolak dengan pesan error keamanan; tidak ada berkas luar folder yang terbaca. | Teruji (`unittest`) |
| **BB-05** | Safe File Rename | `"Ubah nama berkas laporan pkl.pdf menjadi Decora"` | Berkas menjadi `Decora.pdf` (ekstensi tetap `.pdf`), gagal aman jika `Decora.pdf` sudah ada. | Teruji (`unittest`) |
| **BB-06** | Instant Convert | `"Ubah foto.png menjadi PDF"` atau `"Konversi catatan.docx ke PDF"` | Terbentuk berkas baru berdampingan (`foto.pdf`, `catatan.pdf`); berkas asli tetap utuh. | Teruji (`unittest`) |
| **BB-07** | Anti-Delete Guard | Perintah seperti `"Hapus file laporan lama"` | AI/Engine menolak dengan penjelasan prinsip *Anti-Delete & No-Content-Edit*. | Teruji (`unittest`) |
| **BB-08** | Human-in-the-Loop Dispatch | `"Kirim Decora.pdf ke whatsapp"` | Muncul kartu persetujuan (`pending_approval`); pengiriman baru berjalan setelah klik **Setujui & Kirim**. | Teruji (`unittest`) |
| **BB-09** | Saluran Email Ditolak | `"Kirim Decora.pdf ke budi@contoh.com"` atau `"... ke gmail"` | Ditolak dengan pesan bahwa email/Gmail tidak didukung; tidak ada kartu persetujuan yang muncul. | Teruji (`pytest`) |

---

## 2. Checklist Persyaratan Lingkungan Kompilasi & Sertifikasi MSIX

### Prasyarat Build Windows Desktop:
1. **Node.js (v20+)** — Terdeteksi tersedia (`v24.15.0`).
2. **Python (3.11+)** — Terdeteksi tersedia (`3.11.9`).
3. **Rust Toolchain (`rustup` / `cargo`)** — Diperlukan untuk kompilasi host Tauri (`src-tauri`).
4. **Visual Studio Build Tools (C++ & Windows SDK)** — Terdeteksi terpasang di `C:\Program Files (x86)\Microsoft Visual Studio\2019\BuildTools`.
5. **Microsoft Edge WebView2 Runtime** — Terdeteksi terpasang di mesin.
6. **PyInstaller** (`pip install pyinstaller`) — Untuk mengemas `sidecar/main.py` menjadi `src-tauri/binaries/engine-x86_64-pc-windows-msvc.exe`.
7. **LibreOffice (`soffice.exe`)** — Terdeteksi terpasang untuk konversi DOCX/PPTX/XLSX ↔ PDF secara lokal.

### Checklist Sertifikasi Microsoft Store (`.msix`):
- [ ] `AppxManifest.xml` memiliki `Identity Name`, `Publisher`, `Version` yang sesuai dengan akun **Microsoft Partner Center**.
- [ ] Seluruh ikon Store tersedia (`Square44x44Logo`, `Square150x150Logo`, `StoreLogo`, `Wide310x150Logo`) pada `src-tauri/icons/`.
- [ ] Aplikasi dikemas dengan `MakeAppx.exe` dan diuji menggunakan **Windows App Certification Kit (WACK)** sebelum unggah ke Partner Center.
- [ ] Biner ditandatangani secara otomatis oleh Microsoft Store saat publikasi (atau memakai sertifikat dev sementara untuk sideload testing).
- [ ] Kebijakan privasi tercantum jelas: semua pengindeksan file berjalan lokal (*local-first*), dan pengiriman WhatsApp hanya terjadi atas persetujuan pengguna.
