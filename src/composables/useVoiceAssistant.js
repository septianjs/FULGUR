import { onBeforeUnmount, ref } from 'vue';

function cleanTextForSpeech(raw) {
  return String(raw || '')
    .replace(/```[\s\S]*?```/g, ' ')
    .replace(/`([^`]+)`/g, '$1')
    .replace(/\[([^\]]+)\]\([^)]+\)/g, '$1')
    .replace(/[*_~#>]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();
}

function summarizeTextForSpeech(raw) {
  const text = String(raw || '').trim();
  if (!text) return '';

  const lines = text.split(/\r?\n/).map((line) => line.trim()).filter(Boolean);
  const listItems = lines
    .filter((line) => /^(?:\d+[.)]|[-*•])\s+/.test(line))
    .map((line) => line.replace(/^(?:\d+[.)]|[-*•])\s+/, '').trim());

  if (listItems.length > 2) {
    const intro = lines.find((line) => !/^(?:\d+[.)]|[-*•])\s+/.test(line));
    const keyPoints = listItems.slice(0, 2).join('. ');
    return `${intro ? `${intro} ` : 'Intinya, '}${keyPoints}. Ada ${listItems.length - 2} poin lainnya.`;
  }

  const sentences = text.match(/[^.!?]+[.!?]*/g)?.map((part) => part.trim()).filter(Boolean) || [text];
  let summary = sentences.slice(0, 2).join(' ');
  if (summary.length > 240) {
    summary = `${summary.slice(0, 237).replace(/\s+\S*$/, '')}...`;
  }
  return sentences.length > 2 ? `Intinya, ${summary}` : summary;
}

function pickIndonesianVoice(synth) {
  const voices = synth.getVoices?.() || [];
  return (
    voices.find((v) => v.lang?.toLowerCase() === 'id-id') ||
    voices.find((v) => v.lang?.toLowerCase().startsWith('id')) ||
    null
  );
}

function downsampleTo16k(chunks, inputSampleRate) {
  let totalLength = 0;
  for (const c of chunks) totalLength += c.length;
  const merged = new Float32Array(totalLength);
  let offset = 0;
  for (const c of chunks) {
    merged.set(c, offset);
    offset += c.length;
  }

  const targetRate = 16000;
  if (inputSampleRate === targetRate) {
    return merged;
  }

  const ratio = inputSampleRate / targetRate;
  const newLength = Math.max(1, Math.round(merged.length / ratio));
  const result = new Float32Array(newLength);
  for (let i = 0; i < newLength; i += 1) {
    const start = Math.floor(i * ratio);
    const end = Math.min(merged.length, Math.floor((i + 1) * ratio));
    let sum = 0;
    let count = 0;
    for (let j = start; j < end; j += 1) {
      sum += merged[j];
      count += 1;
    }
    result[i] = count > 0 ? sum / count : merged[Math.min(start, merged.length - 1)];
  }
  return result;
}

function encodeWavBase64(samples, sampleRate = 16000) {
  const buffer = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(buffer);

  const writeStr = (offset, str) => {
    for (let i = 0; i < str.length; i += 1) {
      view.setUint8(offset + i, str.charCodeAt(i));
    }
  };

  writeStr(0, 'RIFF');
  view.setUint32(4, 36 + samples.length * 2, true);
  writeStr(8, 'WAVE');
  writeStr(12, 'fmt ');
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true);
  view.setUint16(22, 1, true);
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  writeStr(36, 'data');
  view.setUint32(40, samples.length * 2, true);

  let offset = 44;
  for (let i = 0; i < samples.length; i += 1) {
    const clamped = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(offset, clamped < 0 ? clamped * 0x8000 : clamped * 0x7fff, true);
    offset += 2;
  }

  const bytes = new Uint8Array(buffer);
  let binary = '';
  const chunkSize = 0x8000;
  for (let i = 0; i < bytes.length; i += chunkSize) {
    binary += String.fromCharCode(...bytes.subarray(i, i + chunkSize));
  }
  return btoa(binary);
}

export function useVoiceAssistant({
  transcribeAudio,
  synthesizeAudio,
  onFinalTranscript,
  onError,
  onStatus,
} = {}) {
  const isListening = ref(false);
  const isSpeaking = ref(false);
  const isSupported = ref(
    typeof navigator !== 'undefined' && Boolean(navigator.mediaDevices?.getUserMedia),
  );

  let mediaStream = null;
  let audioContext = null;
  let sourceNode = null;
  let processorNode = null;
  let silentGain = null;
  let recordedChunks = [];
  let hasDetectedSpeech = false;
  let initialGraceTimer = 0;
  let silenceTimer = 0;
  let isStopping = false;
  let activeAudio = null;
  let playbackContext = null;
  let activePlaybackNodes = [];
  let speakSeq = 0;

  function disconnectPlaybackNodes() {
    for (const node of activePlaybackNodes) {
      try {
        node.disconnect();
      } catch {
        // Ignore nodes that are already disconnected.
      }
    }
    activePlaybackNodes = [];
  }

  async function playWithSubtleReverb(audio) {
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) {
      await audio.play();
      return;
    }

    try {
      playbackContext ||= new AudioCtx();
      if (playbackContext.state === 'suspended') await playbackContext.resume();

      const source = playbackContext.createMediaElementSource(audio);
      const dry = playbackContext.createGain();
      const wet = playbackContext.createGain();
      const reverb = playbackContext.createConvolver();
      const length = Math.floor(playbackContext.sampleRate * 0.42);
      const impulse = playbackContext.createBuffer(2, length, playbackContext.sampleRate);

      for (let channel = 0; channel < impulse.numberOfChannels; channel += 1) {
        const samples = impulse.getChannelData(channel);
        for (let i = 0; i < length; i += 1) {
          const fade = Math.pow(1 - i / length, 5);
          samples[i] = (Math.random() * 2 - 1) * fade;
        }
      }

      reverb.buffer = impulse;
      dry.gain.value = 0.94;
      wet.gain.value = 0.08;
      source.connect(dry);
      dry.connect(playbackContext.destination);
      source.connect(reverb);
      reverb.connect(wet);
      wet.connect(playbackContext.destination);
      activePlaybackNodes = [source, dry, wet, reverb];
      await audio.play();
    } catch {
      disconnectPlaybackNodes();
      // Keep the voice usable if the browser cannot apply the effect.
      await audio.play();
    }
  }

  function clearTimers() {
    if (initialGraceTimer) {
      clearTimeout(initialGraceTimer);
      initialGraceTimer = 0;
    }
    if (silenceTimer) {
      clearTimeout(silenceTimer);
      silenceTimer = 0;
    }
  }

  function cleanupAudioGraph() {
    clearTimers();
    if (processorNode) {
      processorNode.onaudioprocess = null;
      try {
        processorNode.disconnect();
      } catch {
        // ignore
      }
      processorNode = null;
    }
    if (sourceNode) {
      try {
        sourceNode.disconnect();
      } catch {
        // ignore
      }
      sourceNode = null;
    }
    if (silentGain) {
      try {
        silentGain.disconnect();
      } catch {
        // ignore
      }
      silentGain = null;
    }
    if (mediaStream) {
      for (const track of mediaStream.getTracks()) {
        track.stop();
      }
      mediaStream = null;
    }
    if (audioContext) {
      const ctx = audioContext;
      audioContext = null;
      ctx.close().catch(() => {});
    }
  }

  function stopSpeaking() {
    speakSeq += 1;
    if (activeAudio) {
      try {
        activeAudio.pause();
        activeAudio.src = '';
      } catch {
        // ignore
      }
      activeAudio = null;
      disconnectPlaybackNodes();
    }
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      try {
        window.speechSynthesis.cancel();
      } catch {
        // Abaikan kegagalan cancel TTS
      }
    }
    isSpeaking.value = false;
  }

  function speakWithBrowserSynthesis(cleaned) {
    if (typeof window === 'undefined' || !('speechSynthesis' in window)) return false;
    try {
      const synth = window.speechSynthesis;
      if (synth.paused) {
        synth.resume();
      }
      const utterance = new SpeechSynthesisUtterance(cleaned);
      utterance.lang = 'id-ID';
      utterance.rate = 1.02;
      utterance.pitch = 1.0;

      const idVoice = pickIndonesianVoice(synth);
      if (idVoice) {
        utterance.voice = idVoice;
      }

      utterance.onstart = () => {
        isSpeaking.value = true;
      };
      utterance.onend = () => {
        isSpeaking.value = false;
      };
      utterance.onerror = () => {
        isSpeaking.value = false;
      };

      synth.speak(utterance);
      return true;
    } catch {
      isSpeaking.value = false;
      return false;
    }
  }

  async function speak(text) {
    const cleaned = cleanTextForSpeech(summarizeTextForSpeech(text));
    if (!cleaned) return false;

    stopSpeaking();
    const mySeq = speakSeq;

    if (synthesizeAudio) {
      try {
        isSpeaking.value = true;
        const res = await synthesizeAudio(cleaned);
        if (mySeq !== speakSeq) return false;
        if (res?.ok && res.audio_base64) {
          const mime = res.mime_type || 'audio/mpeg';
          const audio = new Audio(`data:${mime};base64,${res.audio_base64}`);
          activeAudio = audio;
          audio.onended = () => {
            if (activeAudio === audio) activeAudio = null;
            disconnectPlaybackNodes();
            isSpeaking.value = false;
          };
          audio.onerror = () => {
            if (activeAudio === audio) activeAudio = null;
            disconnectPlaybackNodes();
            isSpeaking.value = false;
          };
          await playWithSubtleReverb(audio);
          return true;
        }
      } catch {
        if (mySeq !== speakSeq) return false;
        activeAudio = null;
        isSpeaking.value = false;
      }
    }

    return speakWithBrowserSynthesis(cleaned);
  }

  async function stopListening({ submit = true } = {}) {
    if (!isListening.value || isStopping) return;
    isStopping = true;
    isListening.value = false;

    const sampleRate = audioContext?.sampleRate || 16000;
    const chunks = recordedChunks;
    const spoke = hasDetectedSpeech;
    recordedChunks = [];
    hasDetectedSpeech = false;

    cleanupAudioGraph();

    if (!submit || !chunks.length || !spoke) {
      isStopping = false;
      if (submit && !spoke) {
        onError?.('Tidak ada suara yang terdeteksi. Silakan klik mikrofon dan berbicara.');
      }
      return;
    }

    try {
      onStatus?.('Mengenali suara...');
      const pcm16k = downsampleTo16k(chunks, sampleRate);
      const audioBase64 = encodeWavBase64(pcm16k, 16000);
      const res = await transcribeAudio?.(audioBase64);
      if (res?.ok && res.text) {
        onFinalTranscript?.(res.text);
      } else {
        onError?.(res?.error || 'Suara tidak terdengar jelas. Silakan coba lagi.');
      }
    } catch (err) {
      onError?.(err?.message || 'Gagal memproses rekaman suara.');
    } finally {
      isStopping = false;
    }
  }

  async function startListening() {
    if (!navigator?.mediaDevices?.getUserMedia) {
      onError?.('Mikrofon tidak tersedia di lingkungan ini.');
      return false;
    }

    stopSpeaking();

    if (isListening.value) {
      await stopListening({ submit: true });
      return true;
    }

    try {
      mediaStream = await navigator.mediaDevices.getUserMedia({
        audio: {
          channelCount: 1,
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
        },
      });
    } catch {
      onError?.('Izin mikrofon ditolak atau tidak ditemukan. Aktifkan akses mikrofon untuk fitur suara.');
      return false;
    }

    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    if (!AudioCtx) {
      cleanupAudioGraph();
      onError?.('AudioContext tidak didukung di browser/WebView ini.');
      return false;
    }

    recordedChunks = [];
    hasDetectedSpeech = false;
    isStopping = false;

    audioContext = new AudioCtx();
    if (audioContext.state === 'suspended') {
      await audioContext.resume().catch(() => {});
    }

    sourceNode = audioContext.createMediaStreamSource(mediaStream);
    processorNode = audioContext.createScriptProcessor(4096, 1, 1);
    silentGain = audioContext.createGain();
    silentGain.gain.value = 0;

    isListening.value = true;
    onStatus?.('Mendengarkan suara...');

    // Waktu tunggu awal 10 detik agar pengguna sempat mulai berbicara
    initialGraceTimer = window.setTimeout(() => {
      if (isListening.value && !hasDetectedSpeech) {
        stopListening({ submit: true });
      }
    }, 10000);

    processorNode.onaudioprocess = (event) => {
      if (!isListening.value) return;
      const input = event.inputBuffer.getChannelData(0);
      recordedChunks.push(new Float32Array(input));

      let sumSq = 0;
      for (let i = 0; i < input.length; i += 1) {
        sumSq += input[i] * input[i];
      }
      const rms = Math.sqrt(sumSq / input.length);

      if (rms > 0.012) {
        hasDetectedSpeech = true;
        if (initialGraceTimer) {
          clearTimeout(initialGraceTimer);
          initialGraceTimer = 0;
        }
        if (silenceTimer) {
          clearTimeout(silenceTimer);
        }
        // Tunggu 2 detik diam setelah kalimat selesai sebelum mengirim
        silenceTimer = window.setTimeout(() => {
          if (isListening.value) {
            stopListening({ submit: true });
          }
        }, 2000);
      }
    };

    sourceNode.connect(processorNode);
    processorNode.connect(silentGain);
    silentGain.connect(audioContext.destination);
    return true;
  }

  function toggleVoice() {
    if (isSpeaking.value) {
      stopSpeaking();
      return;
    }
    if (isListening.value) {
      stopListening({ submit: true });
    } else {
      startListening();
    }
  }

  onBeforeUnmount(() => {
    if (isListening.value) {
      stopListening({ submit: false });
    } else {
      cleanupAudioGraph();
    }
    stopSpeaking();
    if (playbackContext) {
      const ctx = playbackContext;
      playbackContext = null;
      ctx.close().catch(() => {});
    }
  });

  return {
    isListening,
    isSpeaking,
    isSupported,
    startListening,
    stopListening,
    toggleVoice,
    speak,
    stopSpeaking,
  };
}
