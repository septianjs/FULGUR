# Checklist Sertifikasi & Publikasi Microsoft Store (.msix) — Fulgur

1. **Pendaftaran Identitas Store**:
   - Dapatkan `Package/Identity/Name` dan `Publisher` resmi dari Microsoft Partner Center.
   - Pastikan nomor versi `Version` pada `AppxManifest.xml.template` meningkat di setiap rilis (`0.1.0.0` → `0.1.1.0`).
2. **Aset Visual Store (`msix/Assets/`)**:
   - `Square44x44Logo.png`
   - `Square150x150Logo.png`
   - `StoreLogo.png`
   - `Wide310x150Logo.png`
3. **Pengujian Biner & Sidecar**:
   - Pastikan PyInstaller membangun `engine-x86_64-pc-windows-msvc.exe` tanpa memunculkan jendela konsol (`--noconsole`).
   - Pastikan Tauri `runFullTrust` berjalan bersih di Windows 10 (19041+) dan Windows 11.
4. **Windows App Certification Kit (WACK)**:
   - Jalankan `appcert.exe` pada file `.msix` untuk memvalidasi kepatuhan manifest, ikon, keamanan biner, dan peluncuran bersih.
5. **Privasi, Izin Unduhan/Instalasi, & Keamanan**:
   - Pastikan `broadFileSystemAccess`, `runFullTrust`, `internetClient`, dan `privateNetworkClientServer` dideklarasikan di `AppxManifest.xml.template` sehingga izin diminta saat pengguna mengunduh/menginstal dari Microsoft Store (tanpa perlu izin folder berulang di dalam aplikasi).
   - Jelaskan di halaman daftar Store bahwa Fulgur menerapkan prinsip Anti-Delete (tidak ada fungsi hapus file), No-Content-Edit, dan pengiriman via WhatsApp Desktop tetap memerlukan konfirmasi di chat.
