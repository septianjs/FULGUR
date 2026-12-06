<template>
  <div ref="scrollContainerRef" id="fulgur-chat-panel" class="chat-timeline">
    <!-- Riwayat Chat & Kartu Hasil Aksi -->
    <template v-for="msg in messages" :key="msg.id">
      <div class="msg-row" :class="msg.role === 'user' ? 'is-user' : 'is-assistant'">
        <div class="msg-bubble">{{ msg.content }}</div>

        <!-- Kartu Hasil Tool Calling -->
        <template v-for="(entry, idx) in msg.toolResults || []" :key="`${msg.id}-tool-${idx}`">
          <!-- Smart File Search Card -->
          <div
            v-if="entry.tool === 'search_files' && entry.result?.ok && entry.result.results?.length"
            class="action-card"
          >
            <div class="action-card-header">
              <span class="action-badge">Pencarian Berkas ({{ entry.result.count }})</span>
              <span class="action-meta">
                {{ entry.result.total_scanned }} berkas dipindai
              </span>
            </div>
            <ul class="file-result-list" role="list">
              <li v-for="file in entry.result.results.slice(0, 6)" :key="file.path" class="file-result-row">
                <div class="filename-split">
                  <span>{{ splitFilename(file.name).stem }}</span>{{ splitFilename(file.name).ext }}
                </div>
                <div class="file-meta-line">
                  <span>{{ file.match_type === 'content' ? 'Cocok Isi Teks' : 'Cocok Nama' }}</span>
                  <span>{{ formatBytes(file.size_bytes) }}</span>
                </div>
                <p v-if="file.snippet" class="file-snippet">{{ file.snippet }}</p>
                <div class="file-quick-actions">
                  <button
                    type="button"
                    class="mini-action-btn"
                    @click="emit('quick-prompt', `Konversi ${file.name} ke PDF`)"
                  >
                    Konversi PDF
                  </button>
                  <button
                    type="button"
                    class="mini-action-btn"
                    @click="emit('quick-prompt', `Kirim ${file.name} ke whatsapp`)"
                  >
                    Kirim WA
                  </button>
                </div>
              </li>
            </ul>
          </div>

          <!-- Safe Rename Card -->
          <div v-else-if="entry.tool === 'rename_file' && entry.result?.ok" class="action-card">
            <div class="action-card-header">
              <span class="action-badge">Rename Aman</span>
              <span class="action-meta">Ekstensi Dipertahankan</span>
            </div>
            <div class="action-detail">
              <div><strong>Dari:</strong> {{ entry.result.old_name }}</div>
              <div class="action-detail-accent"><strong>Menjadi:</strong> {{ entry.result.new_name }}</div>
            </div>
          </div>

          <!-- Instant Format Conversion Card -->
          <div v-else-if="entry.tool === 'convert_file' && entry.result?.ok" class="action-card">
            <div class="action-card-header">
              <span class="action-badge">Konversi Non-Destruktif</span>
              <span class="action-meta">{{ entry.result.engine }}</span>
            </div>
            <div class="action-detail">
              <div><strong>Sumber:</strong> {{ entry.result.source_name }}</div>
              <div class="action-detail-accent"><strong>Hasil Baru:</strong> {{ entry.result.target_name }}</div>
            </div>
          </div>

          <!-- Error Card -->
          <div v-else-if="entry.result && !entry.result.ok" class="action-card">
            <div class="action-card-header">
              <span class="action-badge is-error">Perhatian</span>
            </div>
            <p class="action-error-text">{{ entry.result.error }}</p>
          </div>
        </template>

        <!-- Human-in-the-Loop Dispatch Confirmation Card -->
        <DispatchApprovalCard
          v-for="approval in msg.approvals || []"
          :key="approval.approval_id"
          :approval="approval"
          :busy="busyApprovalId === approval.approval_id"
          @approve="emit('approve-dispatch', $event)"
          @cancel="emit('cancel-dispatch', $event)"
        />
      </div>
    </template>

    <!-- Loading indicator -->
    <div v-if="loading" class="msg-row is-assistant">
      <div class="msg-typing" role="status" aria-live="polite" aria-label="Fulgur memproses">
        <span class="typing-dot"></span>
        <span class="typing-dot"></span>
        <span class="typing-dot"></span>
      </div>
    </div>
  </div>
</template>

<script setup>
import { nextTick, ref, watch } from 'vue';
import DispatchApprovalCard from './DispatchApprovalCard.vue';

const props = defineProps({
  messages: { type: Array, default: () => [] },
  loading: { type: Boolean, default: false },
  busyApprovalId: { type: String, default: '' },
});

const emit = defineEmits(['quick-prompt', 'approve-dispatch', 'cancel-dispatch']);

const scrollContainerRef = ref(null);

function splitFilename(filename) {
  const str = String(filename || '');
  const dotIdx = str.lastIndexOf('.');
  if (dotIdx <= 0) return { stem: str, ext: '' };
  return { stem: str.slice(0, dotIdx), ext: str.slice(dotIdx) };
}

function formatBytes(bytes) {
  const n = Number(bytes || 0);
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / (1024 * 1024)).toFixed(1)} MB`;
}

watch(
  () => [props.messages.length, props.loading],
  async () => {
    await nextTick();
    const el = scrollContainerRef.value;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  },
  { flush: 'post' }
);
</script>
