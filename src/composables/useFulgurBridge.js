/**
 * Bridge komunikasi antara UI Vue dan Python Sidecar (baik dalam Tauri maupun Web preview).
 */

const DEFAULT_DEV_SIDECAR = 'http://127.0.0.1:8765';

export function isTauriRuntime() {
  return typeof window !== 'undefined' && Boolean(window.__TAURI_INTERNALS__);
}

export async function resolveSidecarBaseUrl() {
  if (isTauriRuntime()) {
    try {
      const { invoke } = await import('@tauri-apps/api/core');
      const port = await invoke('get_sidecar_port');
      if (port) {
        return `http://127.0.0.1:${port}`;
      }
    } catch (err) {
      console.debug('[FulgurBridge] Fallback ke port default sidecar:', err);
    }
  }
  return import.meta.env.VITE_SIDECAR_URL || DEFAULT_DEV_SIDECAR;
}

export async function syncTauriWindowExpanded(expanded) {
  if (!isTauriRuntime()) return;
  try {
    const { invoke } = await import('@tauri-apps/api/core');
    await invoke('set_overlay_expanded', { expanded });
  } catch (err) {
    console.debug('[FulgurBridge] Gagal resize window Tauri:', err);
  }
}

export async function requestTauriStartDragging() {
  if (!isTauriRuntime()) return false;
  try {
    const { getCurrentWindow } = await import('@tauri-apps/api/window');
    await getCurrentWindow().startDragging();
    return true;
  } catch (err) {
    console.debug('[FulgurBridge] startDragging gagal:', err);
    return false;
  }
}

export function createApiClient(getBaseUrl) {
  async function requestJson(path, options = {}) {
    const baseUrl = await getBaseUrl();
    const response = await fetch(`${baseUrl}${path}`, {
      ...options,
      headers: {
        'Content-Type': 'application/json',
        Accept: 'application/json',
        ...(options.headers || {}),
      },
    });

    const data = await response.json().catch(() => ({}));
    if (!response.ok && !data.error) {
      throw new Error(`HTTP ${response.status}`);
    }
    return data;
  }

  return {
    getHealth: () => requestJson('/api/health'),
    getSettings: () => requestJson('/api/settings'),
    saveSettings: (payload) =>
      requestJson('/api/settings', {
        method: 'POST',
        body: JSON.stringify(payload),
      }),
    sendChat: (message, history = []) =>
      requestJson('/api/chat', {
        method: 'POST',
        body: JSON.stringify({ message, history }),
      }),
    executeDispatch: (approvalId) =>
      requestJson('/api/dispatch/execute', {
        method: 'POST',
        body: JSON.stringify({ approval_id: approvalId, confirm: true }),
      }),
    cancelDispatch: (approvalId) =>
      requestJson('/api/dispatch/cancel', {
        method: 'POST',
        body: JSON.stringify({ approval_id: approvalId }),
      }),
    pickFolder: () =>
      requestJson('/api/folders/pick', {
        method: 'POST',
        body: JSON.stringify({}),
      }),
    transcribeVoice: (audioBase64, language = 'id-ID') =>
      requestJson('/api/voice/transcribe', {
        method: 'POST',
        body: JSON.stringify({ audio_base64: audioBase64, language }),
      }),
    speakVoice: (text, voice = 'id-ID-GadisNeural') =>
      requestJson('/api/voice/speak', {
        method: 'POST',
        body: JSON.stringify({ text, voice }),
      }),
  };
}
