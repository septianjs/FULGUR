# Tahap 2: Perancangan Sistem & Antarmuka (System & UI Design)

**Proyek:** Fulgur — AI-Powered Desktop File & Dispatch Assistant

---

## 1. Arsitektur Tingkat Tinggi

```
+-----------------------------------------------------------------------+
|                    Windows 10 / 11 Desktop (MSIX)                     |
|                                                                       |
|  +-----------------------------------------------------------------+  |
|  |  Tauri v2 Host (Rust)                                           |  |
|  |  - Frameless Transparent Always-On-Top Window                   |  |
|  |  - Global Shortcut (Alt+Space / Ctrl+Shift+F)                   |  |
|  |  - Dynamic Window Resize (Collapsed Pill <-> Expanded Panel)    |  |
|  |  - Native Dragging (`start_dragging`) & Sidecar Process Manager |  |
|  +-----------------------------+-----------------------------------+  |
|                                | HTTP Localhost (127.0.0.1:port)       |
|                                v                                      |
|  +-----------------------------+-----------------------------------+  |
|  |  Vue.js 3 + Vite WebView UI |  Python Sidecar (`engine.exe`)    |  |
|  |  - TopHandleBar (Chevron)   |  - AI Agent (Ollama / OpenAI API) |  |
|  |  - Glassmorphism Chat Panel |  - Security Path Sandbox          |  |
|  |  - Dispatch Approval Card   |  - search_files / rename_file     |  |
|  |  - White Floating Input Pill|  - convert_file (Local Engine)    |  |
|  |  - Settings Modal Dialog    |  - prepare/execute_dispatch       |  |
|  +-----------------------------+-----------------------------------+  |
+-----------------------------------------------------------------------+
```

---

## 2. Alur Komunikasi & Eksekusi Perintah (Sequence)

### A. Perintah File Lokal (`search_files`, `rename_file`, `convert_file`)
1. Pengguna mengetik perintah di `FloatingInputPill` (mis. *"Ubah nama berkas laporan pkl menjadi Decora"*).
2. Widget otomatis mengembang ke atas (`expanded = true`), menampilkan gelembung pesan pengguna berwarna teal.
3. Vue mengirim `POST /api/chat` ke Python Sidecar (`engine.exe`).
4. `FulgurAgent` memanggil LLM (Ollama atau API OpenAI-compatible) dengan skema 5 tool (`search_files`, `rename_file`, `convert_file`, `prepare_dispatch`, `execute_dispatch`).
5. Tool dieksekusi dengan penjagaan `SecurityGuard`:
   - Memastikan path valid berada dalam `allowed_folders`.
   - Menolak penghapusan, penimpaan file, atau perubahan ekstensi pada `rename_file`.
   - Menghasilkan file baru berdampingan pada `convert_file`.
6. Sidecar mengembalikan balasan teks beserta `tool_results` terstruktur untuk dirender sebagai kartu aksi di `ChatTimeline`.

### B. Alur Pengiriman Terkontrol (Human-in-the-Loop Dispatch)
1. Pengguna memerintahkan pengiriman (mis. *"Kirim file Decora.pdf ke whatsapp"*).
2. AI hanya memanggil `prepare_dispatch(...)` yang membuat entri *pending approval* di memori sidecar dengan `approval_id` unik + ringkasan tujuan & lampiran.
3. Frontend menampilkan `DispatchApprovalCard` berisi saluran (`WhatsApp Desktop`), penerima, subjek/pesan, serta daftar lampiran.
4. Pengiriman **tidak berjalan** hingga pengguna mengklik **"Setujui & Kirim"** (`POST /api/dispatch/execute`) atau membatalkannya (`POST /api/dispatch/cancel`).

---

## 3. Rancangan Antarmuka (Floating Mini-Overlay Widget)

Mengacu pada rancangan komponen visual Fulgur:
1. **Keadaan Ringkas (*Collapsed Pill*):**
   - Lebar ~460px, tinggi ~92px.
   - Bilah pegangan atas tipis berwarna abu-abu frosted dengan puncak segitiga mengarah ke atas (`^`) di tengah untuk membuka panel chat sekaligus area drag jendela.
   - Kolom input putih mengambang (`border-radius: 20px`) dengan placeholder *"Kasih Perintah....."*, drag-grip di sisi kiri, tombol pengaturan ringkas, dan tombol kirim lingkaran teal gelap (`#115e59`) berikon panah kanan (`→`).
2. **Keadaan Terbuka (*Expanded Glassmorphism Panel*):**
   - Lebar ~460px, tinggi ~560px (tumbuh ke atas dari input pill).
   - Panel kaca transparan (`backdrop-filter: blur(22px)`) berbingkai tipis dengan bilah atas berlekuk panah ke bawah (`v`) untuk menutup panel.
   - Gelembung chat kanan (user) dan kiri (Fulgur) bernuansa teal kontras dengan kartu hasil berkas dan kartu konfirmasi dispatch.
3. **Draggable WebView & Aksesibilitas:**
   - Pada Tauri Desktop: drag-grip dan handle atas memanggil `getCurrentWindow().startDragging()`.
   - Pada Pratinjau Browser & Keyboard: mendukung Pointer Capture drag serta pergeseran tombol panah pada handle fokus dengan live-region feedback.
