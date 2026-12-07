"""Skema JSON Tool Calling untuk Fulgur (kompatibel OpenAI & Ollama)."""

FULGUR_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "search_files",
            "description": (
                "Memindai berkas di seluruh folder pengguna dan drive lokal laptop (Desktop, Downloads, Documents, D:, dll.) "
                "berdasarkan nama berkas (mendukung pencocokan parsial, tanda pisah spasi/underscore/strip, serta fuzzy), "
                "ekstensi, tanggal modifikasi, atau kata kunci isi teks PDF/DOCX/XLSX."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Kata kunci nama berkas yang singkat dan inti (mis. 'laporan pkl' atau 'Decora', tanpa kata 'file'/'di laptop').",
                    },
                    "extensions": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Daftar ekstensi filter, misalnya ['pdf', 'docx'].",
                    },
                    "modified_after": {
                        "type": "string",
                        "description": "Tanggal minimum modifikasi format YYYY-MM-DD.",
                    },
                    "modified_before": {
                        "type": "string",
                        "description": "Tanggal maksimum modifikasi format YYYY-MM-DD.",
                    },
                    "content_query": {
                        "type": "string",
                        "description": "Kata kunci teks yang dicari secara khusus di dalam isi dokumen PDF/DOCX.",
                    },
                    "folder": {
                        "type": "string",
                        "description": "Nama/alias folder ('Desktop', 'Downloads', 'Documents', 'Drive D') atau path spesifik. Kosongkan untuk mencari di seluruh laptop.",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Batas jumlah hasil maksimal (default 20).",
                    },
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "rename_file",
            "description": (
                "Mengubah nama berkas secara presisi tanpa menimpa berkas lain dan tetap mempertahankan ekstensi aslinya."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "source_path": {
                        "type": "string",
                        "description": "Path lengkap berkas yang akan diubah namanya (harus hasil dari search_files atau diberikan eksplisit).",
                    },
                    "new_name": {
                        "type": "string",
                        "description": "Nama berkas baru (tanpa path direktori; ekstensi asli otomatis dipertahankan).",
                    },
                },
                "required": ["source_path", "new_name"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "convert_file",
            "description": (
                "Mengonversi format berkas secara lokal (DOCX, PPTX, XLSX, JPG, PNG <-> PDF) "
                "dan menyimpan hasilnya sebagai berkas baru berdampingan tanpa mengubah berkas asli."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "source_path": {
                        "type": "string",
                        "description": "Path lengkap berkas sumber.",
                    },
                    "target_format": {
                        "type": "string",
                        "enum": ["pdf", "docx", "pptx", "xlsx", "jpg", "png"],
                        "description": "Format tujuan konversi.",
                    },
                },
                "required": ["source_path", "target_format"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "copy_file",
            "description": (
                "Menyalin berkas ke folder lain atau drive lokal lain (mis. Desktop, Documents, Drive D, atau path folder) "
                "secara non-destruktif tanpa mengubah berkas asli."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "source_path": {
                        "type": "string",
                        "description": "Path lengkap berkas sumber (harus hasil dari search_files atau diberikan eksplisit).",
                    },
                    "destination_folder": {
                        "type": "string",
                        "description": "Nama/alias folder tujuan ('Desktop', 'Downloads', 'Documents', 'Drive D') atau path folder lengkap (mis. 'D:\\Arsip').",
                    },
                },
                "required": ["source_path", "destination_folder"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "move_file",
            "description": (
                "Memindahkan berkas ke folder lain atau drive lokal lain (mis. Desktop, Documents, Drive D, atau path folder) "
                "tanpa menimpa berkas yang sudah ada."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "source_path": {
                        "type": "string",
                        "description": "Path lengkap berkas sumber (harus hasil dari search_files atau diberikan eksplisit).",
                    },
                    "destination_folder": {
                        "type": "string",
                        "description": "Nama/alias folder tujuan ('Desktop', 'Downloads', 'Documents', 'Drive D') atau path folder lengkap (mis. 'D:\\Arsip').",
                    },
                },
                "required": ["source_path", "destination_folder"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "prepare_dispatch",
            "description": (
                "Menyiapkan draf pengiriman berkas ke WhatsApp Desktop dengan kartu konfirmasi Human-in-the-Loop. "
                "Tool ini TIDAK mengirim berkas secara langsung sebelum pengguna menekan persetujuan di UI. "
                "Fulgur hanya mendukung WhatsApp; pengiriman email/Gmail tidak tersedia."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "recipient": {
                        "type": "string",
                        "description": "Nomor WhatsApp tujuan (opsional; kosongkan agar pengguna memilih kontak di WhatsApp).",
                    },
                    "file_paths": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "Daftar path lengkap berkas yang akan dilampirkan.",
                    },
                    "subject": {
                        "type": "string",
                        "description": "Judul singkat pengiriman (opsional).",
                    },
                    "message": {
                        "type": "string",
                        "description": "Isi pesan atau keterangan lampiran.",
                    },
                },
                "required": ["file_paths"],
            },
        },
    },
]
