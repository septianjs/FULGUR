import { onBeforeUnmount, onMounted, reactive, ref } from 'vue';
import { isTauriRuntime, requestTauriStartDragging } from './useFulgurBridge';

/**
 * Mengelola perpindahan posisi Floating Overlay Widget dengan kolom perintah sebagai tumpuan bawah:
 * - Di Tauri desktop: memanggil window native `startDragging()`.
 * - Di Browser/WebView: Pointer Capture + koordinat `left` & `bottom` agar kolom perintah tidak bergeser saat chat dibuka/ditutup.
 */
export function useWindowDrag(widgetRef, onAnnounce = () => {}) {
  const isDragging = ref(false);
  const position = reactive({
    x: null,
    bottom: null,
  });

  let dragPointerId = null;
  let offsetX = 0;
  let offsetBottom = 0;
  let startX = 0;
  let startY = 0;
  let movedBeyondThreshold = false;

  function clampAndApply(left, bottom) {
    const el = widgetRef.value;
    if (!el || isTauriRuntime()) return;

    const margin = 12;
    const handleReserve = 40;
    const maxLeft = Math.max(margin, window.innerWidth - el.offsetWidth - margin);
    const maxBottom = Math.max(margin, window.innerHeight - el.offsetHeight - handleReserve);

    position.x = Math.max(margin, Math.min(left, maxLeft));
    position.bottom = Math.max(margin, Math.min(bottom, maxBottom));
  }

  function ensureInitializedPosition() {
    const el = widgetRef.value;
    if (!el || isTauriRuntime()) return;
    if (position.x === null || position.bottom === null) {
      const rect = el.getBoundingClientRect();
      position.x = rect.left;
      position.bottom = Math.max(0, window.innerHeight - rect.bottom);
    }
  }

  function reclampToViewport() {
    if (isTauriRuntime() || position.x === null || position.bottom === null) return;
    clampAndApply(position.x, position.bottom);
  }

  async function onHandlePointerDown(event, { allowInteractiveTarget = false } = {}) {
    if (event.button !== 0) return;

    const interactiveChild = event.target.closest('button, input, textarea, select, a');
    if (!allowInteractiveTarget && interactiveChild && interactiveChild !== event.currentTarget) {
      return;
    }

    if (isTauriRuntime()) {
      await requestTauriStartDragging();
      return;
    }

    const el = widgetRef.value;
    const handle = event.currentTarget;
    if (!el || !handle) return;

    ensureInitializedPosition();
    const rect = el.getBoundingClientRect();
    offsetX = event.clientX - rect.left;
    offsetBottom = window.innerHeight - event.clientY - position.bottom;
    startX = event.clientX;
    startY = event.clientY;
    movedBeyondThreshold = false;
    dragPointerId = event.pointerId;

    handle.setPointerCapture?.(event.pointerId);
  }

  function onHandlePointerMove(event) {
    if (isTauriRuntime() || dragPointerId !== event.pointerId) return;
    const handle = event.currentTarget;
    if (!handle?.hasPointerCapture?.(event.pointerId)) return;

    const dx = Math.abs(event.clientX - startX);
    const dy = Math.abs(event.clientY - startY);
    if (!movedBeyondThreshold && dx < 4 && dy < 4) {
      return;
    }

    movedBeyondThreshold = true;
    isDragging.value = true;
    clampAndApply(
      event.clientX - offsetX,
      window.innerHeight - event.clientY - offsetBottom
    );
  }

  function onHandleLostCapture() {
    dragPointerId = null;
    isDragging.value = false;
    setTimeout(() => {
      movedBeyondThreshold = false;
    }, 50);
  }

  function didMoveDuringDrag() {
    return movedBeyondThreshold;
  }

  async function moveByKeyboard(event) {
    const step = event.shiftKey ? 40 : 16;
    const deltas = {
      ArrowLeft: [-step, 0, 'digeser ke kiri'],
      ArrowRight: [step, 0, 'digeser ke kanan'],
      ArrowUp: [0, -step, 'digeser ke atas'],
      ArrowDown: [0, step, 'digeser ke bawah'],
    };

    const action = deltas[event.key];
    if (!action) return;

    event.preventDefault();
    const [dx, dy, label] = action;

    if (isTauriRuntime()) {
      try {
        const { getCurrentWindow, PhysicalPosition } = await import('@tauri-apps/api/window');
        const win = getCurrentWindow();
        const pos = await win.outerPosition();
        await win.setPosition(new PhysicalPosition(Math.max(0, pos.x + dx), Math.max(0, pos.y + dy)));
        onAnnounce(`Widget Fulgur ${label}.`);
      } catch (err) {
        console.debug('[FulgurDrag] Keyboard move gagal di Tauri:', err);
      }
      return;
    }

    ensureInitializedPosition();
    clampAndApply(position.x + dx, position.bottom - dy);
    onAnnounce(`Widget Fulgur ${label}.`);
  }

  onMounted(() => {
    window.addEventListener('resize', reclampToViewport);
  });

  onBeforeUnmount(() => {
    window.removeEventListener('resize', reclampToViewport);
  });

  return {
    isDragging,
    position,
    onHandlePointerDown,
    onHandlePointerMove,
    onHandleLostCapture,
    didMoveDuringDrag,
    moveByKeyboard,
    reclampToViewport,
  };
}
