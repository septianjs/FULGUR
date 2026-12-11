<template>
  <div class="overlay-stage">
    <main
      ref="widgetRef"
      class="fulgur-widget"
      :class="{
        'is-tauri': inTauri,
        'is-browser': !inTauri,
        'has-custom-pos': !inTauri && position.x !== null,
      }"
      :style="widgetPositionStyle"
      aria-label="Asisten Desktop Fulgur"
    >
      <!-- PANEL CHAT + TOP HANDLE BAR (SMART ANIMATE 300ms) -->
      <section
        class="panel-shell"
        :class="{ 'is-expanded': isExpanded }"
        aria-label="Panel obrolan Fulgur"
      >
        <TopHandleBar
          :expanded="isExpanded"
          :is-dragging="isDragging"
          @toggle-expand="toggleExpanded"
          @drag-down="onHandlePointerDown($event)"
          @drag-move="onHandlePointerMove($event)"
          @drag-end="onHandleLostCapture"
        />

        <div
          ref="glassBodyRef"
          class="glass-body"
          :inert="!isExpanded"
          :aria-hidden="isExpanded ? 'false' : 'true'"
        >
          <ChatTimeline
            :messages="messages"
            :loading="loading"
            :busy-approval-id="busyApprovalId"
            @quick-prompt="runQuickPrompt"
            @approve-dispatch="handleApproveDispatch"
            @cancel-dispatch="handleCancelDispatch"
          />
        </div>
      </section>

      <!-- WHITE FLOATING INPUT PILL -->
      <FloatingInputPill
        ref="pillRef"
        v-model="commandInput"
        :loading="loading"
        :is-dragging="isDragging"
        :listening="isListening"
        :speaking="isSpeaking"
        @submit="handleSendCommand({ fromVoice: false })"
        @toggle-voice="handleToggleVoice"
        @drag-down="onHandlePointerDown($event)"
        @drag-move="onHandlePointerMove($event)"
        @drag-end="onHandleLostCapture"
      />
    </main>

    <div
      v-if="inTauri"
      class="resize-grip"
      role="button"
      aria-label="Tarik untuk mengubah ukuran widget"
      title="Tarik untuk mengubah ukuran"
      @pointerdown="startResize"
      @pointerup="finishResize"
      @pointercancel="cancelResize"
    ></div>

    <!-- LIVE STATUS ANNOUNCER -->
    <div class="visually-hidden" aria-live="polite" aria-atomic="true">
      {{ statusMessage }}
    </div>
  </div>
</template>

<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref } from 'vue';
import TopHandleBar from './components/TopHandleBar.vue';
import ChatTimeline from './components/ChatTimeline.vue';
import FloatingInputPill from './components/FloatingInputPill.vue';
import {
  createApiClient,
  isTauriRuntime,
  resolveSidecarBaseUrl,
  syncTauriWindowExpanded,
} from './composables/useFulgurBridge';
import { useWindowDrag } from './composables/useWindowDrag';
import { useVoiceAssistant } from './composables/useVoiceAssistant';

const inTauri = isTauriRuntime();
const widgetRef = ref(null);
const glassBodyRef = ref(null);
const pillRef = ref(null);
let resizeStart = null;

const isExpanded = ref(false);
const commandInput = ref('');
const loading = ref(false);
const busyApprovalId = ref('');
const statusMessage = ref('');
const messages = ref([]);
const voiceApprovalIds = new Set();

let collapseWindowTimer = 0;

let cachedBaseUrl = '';
const apiClient = createApiClient(async () => {
  if (!cachedBaseUrl) {
    cachedBaseUrl = await resolveSidecarBaseUrl();
  }
  return cachedBaseUrl;
});

function announce(text) {
  statusMessage.value = '';
  nextTick(() => {
    statusMessage.value = text;
  });
}

function startResize(event) {
  if (!inTauri || event.button !== 0) return;
  const rect = document.documentElement.getBoundingClientRect();
  resizeStart = { x: event.clientX, y: event.clientY, width: rect.width, height: rect.height };
  event.currentTarget.setPointerCapture(event.pointerId);
  event.preventDefault();
}

async function finishResize(event) {
  if (!resizeStart) return;
  const start = resizeStart;
  resizeStart = null;
  const width = Math.max(432, Math.min(900, start.width + event.clientX - start.x));
  const height = Math.max(84, Math.min(900, start.height + start.y - event.clientY));
  if (width === start.width && height === start.height) return;
  try {
    const { invoke } = await import('@tauri-apps/api/core');
    await invoke('resize_overlay', { width, height });
  } catch (error) {
    console.error('Gagal mengubah ukuran widget Fulgur:', error);
  }
}

function cancelResize() {
  resizeStart = null;
}

const {
  isListening,
  isSpeaking,
  toggleVoice,
  speak,
  stopSpeaking,
} = useVoiceAssistant({
  transcribeAudio(audioBase64) {
    return apiClient.transcribeVoice(audioBase64, 'id-ID');
  },
  synthesizeAudio(text) {
    return apiClient.speakVoice(text);
  },
  onStatus(msg) {
    announce(msg);
  },
  onFinalTranscript(text) {
    commandInput.value = text;
    handleSendCommand({ fromVoice: true });
  },
  async onError(errMsg) {
    await setExpanded(true);
    messages.value.push({
      id: nextMessageId(),
      role: 'assistant',
      content: errMsg,
    });
    announce(errMsg);
  },
});

function handleToggleVoice() {
  if (loading.value) return;
  toggleVoice();
}

const {
  isDragging,
  position,
  onHandlePointerDown,
  onHandlePointerMove,
  onHandleLostCapture,
  didMoveDuringDrag,
  reclampToViewport,
} = useWindowDrag(widgetRef, announce);

const widgetPositionStyle = computed(() => {
  if (inTauri || position.x === null || position.bottom === null) {
    return {};
  }
  return {
    left: `${position.x}px`,
    bottom: `${position.bottom}px`,
    '--widget-bottom': `${position.bottom}px`,
  };
});

function nextPaint() {
  return new Promise((resolve) => {
    requestAnimationFrame(() => requestAnimationFrame(resolve));
  });
}

async function setExpanded(nextValue) {
  if (isExpanded.value === nextValue) return;

  if (collapseWindowTimer) {
    clearTimeout(collapseWindowTimer);
    collapseWindowTimer = 0;
  }

  if (nextValue) {
    // Perluas jendela transparan Tauri terlebih dulu agar animasi buka 300ms ease-in tidak terpotong
    if (inTauri) {
      await syncTauriWindowExpanded(true);
      await nextPaint();
    }
    isExpanded.value = true;
    await nextTick();
    pillRef.value?.focusInput();
    announce('Panel Fulgur dibuka.');
  } else {
    isExpanded.value = false;
    announce('Panel Fulgur diringkas.');
    if (inTauri) {
      const reducedMotion = window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches;
      const delay = reducedMotion ? 130 : 310;
      collapseWindowTimer = window.setTimeout(async () => {
        collapseWindowTimer = 0;
        if (!isExpanded.value) {
          await syncTauriWindowExpanded(false);
        }
      }, delay);
    }
  }
}

function toggleExpanded() {
  if (didMoveDuringDrag()) return;
  setExpanded(!isExpanded.value);
}

function nextMessageId() {
  return `m_${Date.now()}_${Math.random().toString(36).slice(2, 7)}`;
}

async function runQuickPrompt(text) {
  commandInput.value = text;
  await handleSendCommand();
}

async function handleSendCommand({ fromVoice = false } = {}) {
  const text = commandInput.value.trim();
  if (!text || loading.value) return;

  if (!fromVoice) {
    stopSpeaking();
  }

  await setExpanded(true);

  const historySnapshot = messages.value.map((m) => ({
    role: m.role,
    content: m.content,
  }));

  messages.value.push({
    id: nextMessageId(),
    role: 'user',
    content: text,
  });

  commandInput.value = '';
  loading.value = true;

  try {
    const res = await apiClient.sendChat(text, historySnapshot);
    const replyText = res.reply || 'Perintah selesai diproses.';
    const approvals = res.pending_approvals || [];
    if (fromVoice) {
      for (const item of approvals) {
        if (item?.approval_id) {
          voiceApprovalIds.add(item.approval_id);
        }
      }
    }

    messages.value.push({
      id: nextMessageId(),
      role: 'assistant',
      content: replyText,
      toolResults: res.tool_results || [],
      approvals,
    });
    announce('Fulgur telah membalas.');
    if (fromVoice) {
      speak(replyText);
    }
  } catch (err) {
    const fallbackErr =
      'Sidecar Python Fulgur belum merespons. Jalankan `npm run sidecar` (mode dev) atau periksa konfigurasi sidecar.';
    messages.value.push({
      id: nextMessageId(),
      role: 'assistant',
      content: fallbackErr,
    });
    if (fromVoice) {
      speak(fallbackErr);
    }
    console.error('[FulgurChat] Error:', err);
  } finally {
    loading.value = false;
    await nextTick();
    reclampToViewport();
  }
}

function findApprovalRecord(approvalId) {
  for (const msg of messages.value) {
    const found = (msg.approvals || []).find((a) => a.approval_id === approvalId);
    if (found) return found;
  }
  return null;
}

async function handleApproveDispatch(approvalId) {
  const record = findApprovalRecord(approvalId);
  if (!record || busyApprovalId.value) return;

  busyApprovalId.value = approvalId;
  record.error = '';
  try {
    const res = await apiClient.executeDispatch(approvalId);
    if (res.ok) {
      record.status = 'executed';
      let note = res.note || `Berkas berhasil diproses ke ${res.channel.toUpperCase()} (${res.recipient}).`;

      if (inTauri.value && res.clipboard_copied && !res.auto_attached) {
        const hasPhone = Boolean(res.recipient && res.recipient !== 'WhatsApp Desktop');
        try {
          const { invoke } = await import('@tauri-apps/api/core');
          const attached = await invoke('paste_whatsapp_files', { autoSend: hasPhone });
          if (attached) {
            const filesText = (res.sent_files || []).join(', ');
            note = hasPhone
              ? `Berkas (${filesText}) sudah otomatis ditempelkan dan dikirim ke ${res.recipient} melalui WhatsApp Desktop.`
              : `WhatsApp Desktop dibuka dan berkas (${filesText}) sudah otomatis ditempelkan. Pilih kontak tujuan lalu tekan Kirim di WhatsApp.`;
          }
        } catch {
          // Abaikan jika fallback runtime desktop gagal; catatan default tetap ditampilkan
        }
      }

      messages.value.push({
        id: nextMessageId(),
        role: 'assistant',
        content: note,
      });
      announce('Pengiriman berkas berhasil diproses.');
      if (voiceApprovalIds.has(approvalId)) {
        voiceApprovalIds.delete(approvalId);
        speak(note);
      }
    } else {
      record.error = res.error || 'Pengiriman gagal.';
    }
  } catch (err) {
    record.error = err.message || 'Gagal menghubungi engine pengiriman.';
  } finally {
    busyApprovalId.value = '';
  }
}

async function handleCancelDispatch(approvalId) {
  const record = findApprovalRecord(approvalId);
  if (!record || busyApprovalId.value) return;

  busyApprovalId.value = approvalId;
  try {
    await apiClient.cancelDispatch(approvalId);
    record.status = 'cancelled';
    announce('Pengiriman berkas dibatalkan.');
  } finally {
    busyApprovalId.value = '';
  }
}

function onGlobalKeydown(event) {
  if ((event.altKey && event.code === 'Space') || (event.ctrlKey && event.shiftKey && event.key.toLowerCase() === 'f')) {
    event.preventDefault();
    setExpanded(!isExpanded.value);
  }
}

onMounted(async () => {
  window.addEventListener('keydown', onGlobalKeydown);
  if (inTauri) {
    try {
      const { listen } = await import('@tauri-apps/api/event');
      await listen('fulgur://toggle-overlay', () => {
        setExpanded(!isExpanded.value);
      });
    } catch (err) {
      console.debug('[FulgurTauri] Event listener unavailable:', err);
    }
  }
});

onBeforeUnmount(() => {
  window.removeEventListener('keydown', onGlobalKeydown);
  if (collapseWindowTimer) {
    clearTimeout(collapseWindowTimer);
  }
});
</script>
