<template>
  <div
    ref="barRef"
    class="top-handle-bar"
    :class="{ 'is-expanded': expanded, dragging: isDragging }"
    @click="onBarClick"
    @pointerdown="emit('drag-down', $event)"
    @pointermove="emit('drag-move', $event)"
    @lostpointercapture="emit('drag-end', $event)"
    @contextmenu.prevent="emit('open-settings')"
  >
    <svg
      class="handle-svg"
      :viewBox="`0 0 ${barWidth} 23`"
      width="100%"
      height="23"
      aria-hidden="true"
    >
      <!-- Area pengisi kaca tipis di bawah lekukan garis saat panel terbuka -->
      <path
        v-if="progress > 0"
        :d="glassFillPath"
        fill="rgba(255, 255, 255, 0.085)"
        :opacity="progress"
      />
      <!-- Garis tepi kiri & kanan zona notch yang menyambung mulus ke panel kaca -->
      <path
        v-if="progress > 0"
        :d="glassSideStrokesPath"
        fill="none"
        stroke="rgba(255, 255, 255, 0.22)"
        stroke-width="1"
        :opacity="progress"
      />

      <!-- Bilah abu-abu utama (#d9d9d9) yang membulat di bawah (collapse) / atas (expand) -->
      <path :d="capBarPath" fill="#d9d9d9" />
      <!-- Puncak/lekukan segitiga tengah bilah -->
      <path :d="capNotchPath" fill="#d9d9d9" />

      <!-- Garis kontur tipis di atas (collapse) / di bawah (expand) mengikuti lekukan -->
      <path
        :d="outlineStrokePath"
        fill="none"
        stroke="rgba(255, 255, 255, 0.42)"
        stroke-width="1.2"
        stroke-linejoin="miter"
      />
    </svg>

    <!-- Area klik aksesibel tanpa simbol/teks tambahan -->
    <button
      type="button"
      class="handle-chevron-btn"
      :aria-expanded="expanded ? 'true' : 'false'"
      aria-controls="fulgur-chat-panel"
      :aria-label="expanded ? 'Tutup tampilan chat Fulgur' : 'Buka tampilan chat Fulgur'"
      @click="emit('toggle-expand')"
    ></button>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue';

const props = defineProps({
  expanded: { type: Boolean, default: false },
  isDragging: { type: Boolean, default: false },
});

const emit = defineEmits(['toggle-expand', 'open-settings', 'drag-down', 'drag-move', 'drag-end']);

function onBarClick(event) {
  if (event.target.closest('button')) return;
  emit('toggle-expand');
}

const barRef = ref(null);
const barWidth = ref(386);
const progress = ref(props.expanded ? 1 : 0);

let rafId = 0;
let resizeObserver = null;

function lerp(a, b, t) {
  return a + (b - a) * t;
}

// Evaluasi tepat kurva cubic-bezier CSS (ease-in: (0.42, 0, 1, 1), ease-out: (0, 0, 0.58, 1))
function sampleCubicBezier(p1x, p1y, p2x, p2y, x) {
  if (x <= 0) return 0;
  if (x >= 1) return 1;
  const cx = 3 * p1x;
  const bx = 3 * (p2x - p1x) - cx;
  const ax = 1 - cx - bx;
  const cy = 3 * p1y;
  const by = 3 * (p2y - p1y) - cy;
  const ay = 1 - cy - by;

  let t = x;
  for (let i = 0; i < 6; i += 1) {
    const xEst = ((ax * t + bx) * t + cx) * t - x;
    const dx = (3 * ax * t + 2 * bx) * t + cx;
    if (Math.abs(xEst) < 1e-5 || Math.abs(dx) < 1e-6) break;
    t -= xEst / dx;
    t = Math.max(0, Math.min(1, t));
  }
  return ((ay * t + by) * t + cy) * t;
}

function animateNotch(toExpanded) {
  if (rafId) {
    cancelAnimationFrame(rafId);
    rafId = 0;
  }

  const target = toExpanded ? 1 : 0;
  const reducedMotion =
    typeof window !== 'undefined' &&
    window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches;

  if (reducedMotion) {
    progress.value = target;
    return;
  }

  const startVal = progress.value;
  if (startVal === target) return;

  const duration = 300;
  const startTime = performance.now();

  function tick(now) {
    const rawT = Math.min(1, (now - startTime) / duration);
    // Buka: Smart Animate ease-in 300ms | Tutup: Smart Animate ease-out 300ms
    const easedT = toExpanded
      ? sampleCubicBezier(0.42, 0, 1, 1, rawT)
      : sampleCubicBezier(0, 0, 0.58, 1, rawT);

    progress.value = startVal + (target - startVal) * easedT;

    if (rawT < 1) {
      rafId = requestAnimationFrame(tick);
    } else {
      progress.value = target;
      rafId = 0;
    }
  }

  rafId = requestAnimationFrame(tick);
}

watch(
  () => props.expanded,
  (nextVal) => {
    animateNotch(nextVal);
  }
);

const capBarPath = computed(() => {
  const w = barWidth.value;
  const t = progress.value;
  const yTop = lerp(11, 0, t);
  const yBot = lerp(23, 12, t);
  const rTop = lerp(0, 12, t);
  const rBot = lerp(12, 0, t);

  return (
    `M ${rTop} ${yTop} ` +
    `L ${w - rTop} ${yTop} ` +
    `Q ${w} ${yTop} ${w} ${yTop + rTop} ` +
    `L ${w} ${yBot - rBot} ` +
    `Q ${w} ${yBot} ${w - rBot} ${yBot} ` +
    `L ${rBot} ${yBot} ` +
    `Q 0 ${yBot} 0 ${yBot - rBot} ` +
    `L 0 ${yTop + rTop} ` +
    `Q 0 ${yTop} ${rTop} ${yTop} Z`
  );
});

const capNotchPath = computed(() => {
  const cx = barWidth.value / 2;
  const yTip = lerp(2.5, 20.5, progress.value);
  return `M ${cx - 8} 11.5 L ${cx} ${yTip} L ${cx + 8} 11.5 Z`;
});

const outlineStrokePath = computed(() => {
  const w = barWidth.value;
  const cx = w / 2;
  const t = progress.value;
  const yLine = lerp(9, 14, t);
  const yTip = lerp(0.5, 22.5, t);
  return `M 0.5 ${yLine} L ${cx - 8.5} ${yLine} L ${cx} ${yTip} L ${cx + 8.5} ${yLine} L ${w - 0.5} ${yLine}`;
});

const glassFillPath = computed(() => {
  const w = barWidth.value;
  const cx = w / 2;
  const t = progress.value;
  const yLine = lerp(9, 14, t);
  const yTip = lerp(0.5, 22.5, t);
  return (
    `M 0.5 ${yLine} L ${cx - 8.5} ${yLine} L ${cx} ${yTip} ` +
    `L ${cx + 8.5} ${yLine} L ${w - 0.5} ${yLine} L ${w - 0.5} 23 L 0.5 23 Z`
  );
});

const glassSideStrokesPath = computed(() => {
  const w = barWidth.value;
  const yLine = lerp(9, 14, progress.value);
  return `M 0.5 ${yLine} L 0.5 23 M ${w - 0.5} ${yLine} L ${w - 0.5} 23`;
});

onMounted(() => {
  const el = barRef.value;
  if (el) {
    barWidth.value = Math.max(120, Math.round(el.clientWidth || 386));
    if (typeof ResizeObserver !== 'undefined') {
      resizeObserver = new ResizeObserver((entries) => {
        for (const entry of entries) {
          const w = Math.round(entry.contentRect.width);
          if (w >= 120) {
            barWidth.value = w;
          }
        }
      });
      resizeObserver.observe(el);
    }
  }
});

onBeforeUnmount(() => {
  if (rafId) cancelAnimationFrame(rafId);
  resizeObserver?.disconnect();
});
</script>
