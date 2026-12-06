<template>
  <form
    class="input-pill-form"
    :class="{ dragging: isDragging }"
    @submit.prevent="submitCommand"
    @pointerdown="emit('drag-down', $event)"
    @pointermove="emit('drag-move', $event)"
    @lostpointercapture="emit('drag-end', $event)"
  >
    <label for="fulgur-command-input" class="visually-hidden">
      Kasih perintah kepada Fulgur
    </label>
    <textarea
      id="fulgur-command-input"
      ref="inputRef"
      :value="modelValue"
      rows="1"
      class="pill-textarea"
      placeholder="Kasih Perintah....."
      @input="onInput"
      @keydown="onKeydown"
    ></textarea>

    <button
      type="submit"
      class="pill-send-btn"
      :aria-disabled="loading || !modelValue.trim() ? 'true' : undefined"
      aria-label="Kirim perintah"
    >
      <svg
        width="14"
        height="14"
        viewBox="0 0 24 24"
        fill="none"
        stroke="currentColor"
        stroke-width="2"
        stroke-linecap="round"
        stroke-linejoin="round"
        aria-hidden="true"
      >
        <path d="M5 12h14" />
        <path d="m12 5 7 7-7 7" />
      </svg>
    </button>
  </form>
</template>

<script setup>
import { ref } from 'vue';

const props = defineProps({
  modelValue: { type: String, default: '' },
  loading: { type: Boolean, default: false },
  isDragging: { type: Boolean, default: false },
});

const emit = defineEmits([
  'update:modelValue',
  'submit',
  'drag-down',
  'drag-move',
  'drag-end',
]);

const inputRef = ref(null);

function onInput(event) {
  emit('update:modelValue', event.target.value);
}

function onKeydown(event) {
  if (event.key === 'Enter' && !event.shiftKey) {
    event.preventDefault();
    // IME-safe enter check (mencegah submit saat konversi karakter IME)
    if (event.isComposing || event.keyCode === 229) {
      return;
    }
    submitCommand();
  }
}

function submitCommand() {
  if (props.loading || !props.modelValue.trim()) return;
  emit('submit');
}

function focusInput() {
  inputRef.value?.focus();
}

defineExpose({ focusInput });
</script>
