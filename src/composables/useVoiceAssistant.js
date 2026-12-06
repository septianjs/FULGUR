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

function pickIndonesianVoice(synth) {
  const voices = synth.getVoices?.() || [];
  return (
    voices.find((v) => v.lang?.toLowerCase() === 'id-id') ||
    voices.find((v) => v.lang?.toLowerCase().startsWith('id')) ||
    null
  );
}

export function useVoiceAssistant({ onTranscript, onFinalTranscript, onError } = {}) {
  const isListening = ref(false);
  const isSpeaking = ref(false);
  const isSupported = ref(
    typeof window !== 'undefined' &&
      Boolean(window.SpeechRecognition || window.webkitSpeechRecognition),
  );

  let recognition = null;
  let finalBuffer = '';
  let lastInterim = '';

  function stopSpeaking() {
    if (typeof window === 'undefined' || !('speechSynthesis' in window)) return;
    try {
      window.speechSynthesis.cancel();
    } catch {
      // Abaikan kegagalan cancel TTS
    }
    isSpeaking.value = false;
  }

  function speak(text) {
    if (typeof window === 'undefined' || !('speechSynthesis' in window)) return false;
    const cleaned = cleanTextForSpeech(text);
    if (!cleaned) return false;

    stopSpeaking();

    try {
      const synth = window.speechSynthesis;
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

  function stopListening() {
    if (!recognition) {
      isListening.value = false;
      return;
    }
    try {
      recognition.stop();
    } catch {
      isListening.value = false;
    }
  }

  function startListening() {
    const SpeechRec =
      typeof window !== 'undefined'
        ? window.SpeechRecognition || window.webkitSpeechRecognition
        : null;

    if (!SpeechRec) {
      onError?.('Browser/WebView ini belum mendukung pengenalan suara (SpeechRecognition).');
      return false;
    }

    stopSpeaking();

    if (isListening.value) {
      stopListening();
      return true;
    }

    finalBuffer = '';
    lastInterim = '';
    recognition = new SpeechRec();
    recognition.lang = 'id-ID';
    recognition.interimResults = true;
    recognition.continuous = false;
    recognition.maxAlternatives = 1;

    recognition.onstart = () => {
      isListening.value = true;
    };

    recognition.onresult = (event) => {
      let interim = '';
      for (let i = event.resultIndex; i < event.results.length; i += 1) {
        const res = event.results[i];
        const transcript = res[0]?.transcript || '';
        if (res.isFinal) {
          finalBuffer = `${finalBuffer} ${transcript}`.trim();
        } else {
          interim = `${interim} ${transcript}`.trim();
        }
      }
      lastInterim = interim;
      const combined = [finalBuffer, interim].filter(Boolean).join(' ').trim();
      if (combined) {
        onTranscript?.(combined);
      }
    };

    recognition.onerror = (event) => {
      isListening.value = false;
      const errCode = event?.error || 'unknown';
      if (errCode === 'aborted' || errCode === 'no-speech') {
        return;
      }
      if (errCode === 'not-allowed' || errCode === 'service-not-allowed') {
        onError?.('Izin mikrofon ditolak. Aktifkan akses mikrofon untuk menggunakan fitur suara.');
      } else {
        onError?.(`Gagal mengenali suara (${errCode}).`);
      }
    };

    recognition.onend = () => {
      isListening.value = false;
      const committed = (finalBuffer || lastInterim).trim();
      finalBuffer = '';
      lastInterim = '';
      if (committed) {
        onFinalTranscript?.(committed);
      }
    };

    try {
      recognition.start();
      return true;
    } catch {
      isListening.value = false;
      onError?.('Tidak dapat memulai perekaman suara.');
      return false;
    }
  }

  function toggleVoice() {
    if (isSpeaking.value) {
      stopSpeaking();
      return;
    }
    if (isListening.value) {
      stopListening();
    } else {
      startListening();
    }
  }

  onBeforeUnmount(() => {
    stopListening();
    stopSpeaking();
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
