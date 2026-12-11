# Fulgur — AI-Powered Desktop File & Dispatch Assistant

Fulgur adalah asisten desktop Windows 10/11 berarsitektur **local-first** (Tauri + Vue.js 3 + Python Sidecar) dengan antarmuka **Floating Mini-Overlay Widget** bergaya glassmorphism beraksen teal dan floating input pill putih kontras.

## 4 Kemampuan Utama
1. **Smart File Search (`search_files`)**: Memindai folder yang diizinkan berdasarkan nama, ekstensi, tanggal modifikasi, maupun kata kunci teks di dalam dokumen PDF/DOCX/XLSX.
2. **Safe File Rename (`rename_file`)**: Mengubah nama berkas secara presisi tanpa menimpa file lain dan mempertahankan ekstensi asli.
3. **Instant Format Conversion (`convert_file`)**: Mengonversi lokal `DOCX, PPTX, XLSX, JPG, PNG <-> PDF` secara non-destruktif (membuat berkas baru berdampingan).
4. **Controlled File Dispatch (`prepare_dispatch` & `execute_dispatch`)**: Menyiapkan pengiriman berkas ke **WhatsApp Desktop** dengan kartu konfirmasi **Human-in-the-Loop**. Setelah disetujui, Fulgur membuka WhatsApp Desktop dan menyalin berkas ke clipboard; pengguna menempel (`Ctrl+V`) dan menekan kirim sendiri. Pengiriman email/Gmail tidak didukung.

*Keamanan bawaan*: **Anti-Delete** (tidak ada fungsi hapus file) & **No-Content-Edit** (isi dokumen asli tidak dimodifikasi).

---

## Cara Menjalankan (Mode Preview Cepat: Vue + Python Sidecar)

1. Pasang dependensi frontend:
   ```powershell
   npm install
   ```
2. Jalankan Python Sidecar pada terminal pertama:
   ```powershell
   npm run sidecar
   ```
3. Jalankan Vite UI pada terminal kedua:
   ```powershell
   npm run dev
   ```
4. Buka `http://localhost:1420` di browser untuk mencoba Floating Widget (drag grip/handle, expand/collapse `Alt+Space`, Settings, search/rename/convert/dispatch).

## Build Desktop Tauri & Kemasan Microsoft Store (`.msix`)

Prasyarat tambahan untuk compile desktop Windows:
- **Rust Toolchain** (`winget install Rustlang.Rustup`, lalu jalankan `rustup default stable-msvc`)
- **PyInstaller** (`pip install -r sidecar/requirements.txt`)
- **Windows 10/11 SDK** (untuk `MakeAppx.exe`)

Langkah build:
```powershell
.\sidecar\build_sidecar.ps1
npm run tauri dev
```
Untuk kemasan `.msix`:
```powershell
.\msix\package-msix.ps1 -IdentityName "NamaAppAnda" -Publisher "CN=PublisherAnda"
```

Nilai `IdentityName` dan `Publisher` harus sama persis dengan identitas aplikasi yang diberikan Partner Center setelah nama aplikasi didaftarkan. Paket saat ini ditujukan untuk x64 dan versi paket ditentukan di `msix/AppxManifest.xml.template`. Lengkapi juga metadata, kebijakan privasi, dan pengujian Windows App Certification Kit sebelum mengirim paket ke Store.

Fulgur tidak membutuhkan server hosting milik pengembang untuk menjalankan aplikasinya. Untuk menggunakan AI NVIDIA, setiap pengguna harus memiliki API Key NVIDIA sendiri, memasukkannya melalui Pengaturan Fulgur, dan terhubung ke internet. Kunci API tidak disertakan di dalam paket aplikasi.

## Dokumentasi Waterfall
Lihat folder [`docs/waterfall/`](docs/waterfall/01-analisis-kebutuhan.md) untuk dokumen lengkap Tahap 1 s.d. 5.
