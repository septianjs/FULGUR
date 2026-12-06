<template>
  <dialog
    ref="dialogRef"
    class="settings-dialog"
    closedby="any"
    aria-labelledby="settingsDialogTitle"
    @close="onDialogClose"
  >
    <div class="settings-dialog-header">
      <h1 id="settingsDialogTitle" class="settings-dialog-title">Pengaturan Lokal Fulgur</h1>
      <button
        type="button"
        class="btn-cancel-subtle"
        aria-label="Tutup pengaturan"
        autofocus
        @click="closeDialog('cancel')"
      >
        Tutup
      </button>
    </div>

    <form class="settings-dialog-body" @submit.prevent="handleSave">
      <!-- 1. Folder Tambahan Opsional (Izin Penuh sudah aktif sejak instalasi) -->
      <fieldset class="settings-fieldset">
        <legend>Akses Folder &amp; Drive Lokal</legend>
        <p style="margin: 0 0 10px; font-size: 11.5px; color: #94a3b8;">
          Izin akses folder pengguna sudah aktif sejak instalasi (Desktop, Documents, Downloads, Pictures, Videos, Music, dan drive lokal tanpa fungsi hapus). Tambahkan folder tambahan opsional jika ingin ikut dipindai otomatis.
        </p>

        <ul v-if="draft.allowed_folders.length" class="folder-chip-list" role="list">
          <li v-for="(folder, idx) in draft.allowed_folders" :key="folder" class="folder-chip">
            <span>{{ folder }}</span>
            <button
              type="button"
              class="mini-action-btn"
              :aria-label="`Hapus folder tambahan ${folder}`"
              @click="removeFolder(idx)"
            >
              Lepas
            </button>
          </li>
        </ul>

        <div class="form-field">
          <label for="new-folder-path">Folder Tambahan (Opsional)</label>
          <div style="display: flex; gap: 6px;">
            <input
              id="new-folder-path"
              v-model="newFolderInput"
              type="text"
              class="form-input"
              placeholder="Contoh: D:\Proyek"
            />
            <button type="button" class="btn-cancel-subtle" @click="addFolderInput">
              Tambah
            </button>
            <button type="button" class="btn-cancel-subtle" @click="pickFolderFromOs">
              Pilih...
            </button>
          </div>
        </div>
      </fieldset>

      <!-- 2. AI Engine Mode -->
      <fieldset class="settings-fieldset">
        <legend>AI Tool Calling (Fleksibel Lokal / API)</legend>
        <div class="radio-group" role="radiogroup" aria-label="Pilih mode penyedia AI">
          <label class="radio-option">
            <input v-model="draft.ai.provider" type="radio" name="ai_provider" value="auto" />
            <span>Otomatis</span>
          </label>
          <label class="radio-option">
            <input v-model="draft.ai.provider" type="radio" name="ai_provider" value="ollama" />
            <span>Ollama Lokal</span>
          </label>
          <label class="radio-option">
            <input v-model="draft.ai.provider" type="radio" name="ai_provider" value="openai_compatible" />
            <span>OpenAI / NVIDIA / Groq API</span>
          </label>
        </div>

        <template v-if="draft.ai.provider !== 'openai_compatible'">
          <div class="form-field">
            <label for="ollama-url">URL Ollama Lokal</label>
            <input id="ollama-url" v-model="draft.ai.ollama_url" type="url" class="form-input" />
          </div>
          <div class="form-field">
            <label for="ollama-model">Model Ollama</label>
            <input id="ollama-model" v-model="draft.ai.ollama_model" type="text" class="form-input" />
          </div>
        </template>

        <template v-if="draft.ai.provider !== 'ollama'">
          <div class="form-field">
            <label for="api-base-url">Base URL API (OpenAI-compatible)</label>
            <input id="api-base-url" v-model="draft.ai.api_base_url" type="url" class="form-input" />
          </div>
          <div class="form-field">
            <label for="api-model">Nama Model API</label>
            <input id="api-model" v-model="draft.ai.api_model" type="text" class="form-input" />
          </div>
          <div class="form-field">
            <label for="api-key-input">API Key</label>
            <div style="display: flex; gap: 6px;">
              <input
                id="api-key-input"
                v-model="draft.ai.api_key"
                :type="showApiKey ? 'text' : 'password'"
                class="form-input"
                autocomplete="off"
                placeholder="Kosongkan jika memakai Ollama / parser lokal"
              />
              <button
                type="button"
                class="btn-cancel-subtle"
                :aria-pressed="showApiKey ? 'true' : 'false'"
                @click="showApiKey = !showApiKey"
              >
                {{ showApiKey ? 'Sembunyi' : 'Lihat' }}
              </button>
            </div>
          </div>
        </template>
      </fieldset>

      <!-- 3. Integrasi Pengiriman (Konfirmasi di Chat) -->
      <fieldset class="settings-fieldset">
        <legend>Integrasi WhatsApp Desktop</legend>
        <div class="form-field">
          <label for="wa-default-phone">Nomor WhatsApp Default (Opsional)</label>
          <input
            id="wa-default-phone"
            v-model="draft.whatsapp.default_phone"
            type="text"
            class="form-input"
            placeholder="Contoh: 081234567890 (kosongkan untuk pilih kontak di WA)"
          />
        </div>
      </fieldset>

      <div class="settings-dialog-footer" style="padding: 8px 0 0; border-top: 0;">
        <button type="button" class="btn-cancel-subtle" @click="closeDialog('cancel')">
          Batal
        </button>
        <button type="submit" class="btn-approve-teal" :disabled="saving">
          {{ saving ? 'Menyimpan...' : 'Simpan Pengaturan' }}
        </button>
      </div>
    </form>
  </dialog>
</template>

<script setup>
import { onBeforeUnmount, onMounted, reactive, ref } from 'vue';

const props = defineProps({
  apiClient: { type: Object, required: true },
});

const emit = defineEmits(['saved', 'closed']);

const dialogRef = ref(null);
const saving = ref(false);
const showApiKey = ref(false);
const newFolderInput = ref('');

const draft = reactive({
  access_mode: 'full',
  allowed_folders: [],
  ai: {
    provider: 'auto',
    ollama_url: 'http://127.0.0.1:11434',
    ollama_model: 'llama3.1',
    api_base_url: 'https://integrate.api.nvidia.com/v1',
    api_key: '',
    api_model: 'nvidia/nemotron-3.5-lightning-30b-a3b',
  },
  whatsapp: {
    default_phone: '',
  },
});

async function openDialog() {
  try {
    const res = await props.apiClient.getSettings();
    if (res.ok && res.settings) {
      draft.access_mode = res.settings.access_mode || 'full';
      draft.allowed_folders = [...(res.settings.allowed_folders || [])];
      Object.assign(draft.ai, res.settings.ai || {});
      Object.assign(draft.whatsapp, res.settings.whatsapp || {});
    }
  } catch (err) {
    console.debug('[FulgurSettings] Gagal memuat pengaturan:', err);
  }
  dialogRef.value?.showModal();
}

function closeDialog(returnValue = 'cancel') {
  dialogRef.value?.close(returnValue);
}

function onDialogClose() {
  if (dialogRef.value) {
    dialogRef.value.returnValue = '';
  }
  emit('closed');
}

function addFolderInput() {
  const val = newFolderInput.value.trim();
  if (!val) return;
  if (!draft.allowed_folders.includes(val)) {
    draft.allowed_folders.push(val);
  }
  newFolderInput.value = '';
}

function removeFolder(idx) {
  draft.allowed_folders.splice(idx, 1);
}

async function pickFolderFromOs() {
  try {
    const res = await props.apiClient.pickFolder();
    if (res.ok && res.folder && !draft.allowed_folders.includes(res.folder)) {
      draft.allowed_folders.push(res.folder);
    }
  } catch (err) {
    console.debug('[FulgurSettings] Pemilih folder tidak tersedia:', err);
  }
}

async function handleSave() {
  saving.value = true;
  try {
    const payload = {
      access_mode: draft.access_mode || 'full',
      allowed_folders: [...draft.allowed_folders],
      ai: { ...draft.ai },
      whatsapp: { ...draft.whatsapp },
    };
    const res = await props.apiClient.saveSettings(payload);
    if (res.ok) {
      emit('saved', res);
      closeDialog('saved');
    }
  } finally {
    saving.value = false;
  }
}

let pressedOutside = false;
function isOutsideDialog(event) {
  const dialog = dialogRef.value;
  if (!dialog) return false;
  const r = dialog.getBoundingClientRect();
  return (
    event.clientX < r.left ||
    event.clientX > r.right ||
    event.clientY < r.top ||
    event.clientY > r.bottom
  );
}
function onPointerDown(e) {
  pressedOutside = isOutsideDialog(e);
}
function onPointerUp(e) {
  if (pressedOutside && isOutsideDialog(e)) {
    closeDialog('cancel');
  }
}

onMounted(() => {
  const dialog = dialogRef.value;
  if (dialog && !('closedBy' in HTMLDialogElement.prototype)) {
    dialog.addEventListener('pointerdown', onPointerDown);
    dialog.addEventListener('pointerup', onPointerUp);
  }
});

onBeforeUnmount(() => {
  const dialog = dialogRef.value;
  if (dialog && !('closedBy' in HTMLDialogElement.prototype)) {
    dialog.removeEventListener('pointerdown', onPointerDown);
    dialog.removeEventListener('pointerup', onPointerUp);
  }
});

defineExpose({ openDialog });
</script>
