<template>
  <div class="action-card approval-card">
    <div class="action-card-header">
      <span class="action-badge is-warning">
        Konfirmasi Pengiriman (Human-in-the-Loop)
      </span>
      <span class="action-badge" v-if="approval.status === 'executed'">
        Terkirim
      </span>
      <span class="action-badge is-error" v-else-if="approval.status === 'cancelled'">
        Dibatalkan
      </span>
    </div>

    <div class="approval-meta-grid">
      <span class="approval-label">Saluran</span>
      <span class="approval-value">WhatsApp Desktop</span>

      <span class="approval-label">Tujuan</span>
      <span class="approval-value">{{ approval.recipient || '(Pilih kontak di WhatsApp Desktop)' }}</span>

      <span v-if="approval.subject" class="approval-label">Subjek</span>
      <span v-if="approval.subject" class="approval-value">{{ approval.subject }}</span>

      <span class="approval-label">Lampiran</span>
      <span class="approval-value">
        <span v-for="(file, idx) in approval.files" :key="file.path">
          {{ file.name }} ({{ formatSize(file.size_bytes) }})<span v-if="idx < approval.files.length - 1">, </span>
        </span>
      </span>
    </div>

    <p v-if="approval.error" class="file-snippet" style="border-color: #f87171; color: #fecaca; margin-bottom: 8px;">
      {{ approval.error }}
    </p>

    <div v-if="approval.status === 'pending'" class="approval-actions">
      <button
        type="button"
        class="btn-cancel-subtle"
        :disabled="busy"
        @click="emit('cancel', approval.approval_id)"
      >
        Batalkan
      </button>
      <button
        type="button"
        class="btn-approve-teal"
        :disabled="busy"
        @click="emit('approve', approval.approval_id)"
      >
        {{ busy ? 'Mengirim...' : 'Setujui & Kirim' }}
      </button>
    </div>
  </div>
</template>

<script setup>
defineProps({
  approval: { type: Object, required: true },
  busy: { type: Boolean, default: false },
});

const emit = defineEmits(['approve', 'cancel']);

function formatSize(bytes) {
  const num = Number(bytes || 0);
  if (num < 1024) return `${num} B`;
  if (num < 1024 * 1024) return `${(num / 1024).toFixed(1)} KB`;
  return `${(num / (1024 * 1024)).toFixed(1)} MB`;
}
</script>
