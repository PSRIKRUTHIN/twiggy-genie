import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../services/api';

export function useVoice(token) {
  const [recording, setRecording] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const mediaRef = useRef(null);
  const chunksRef = useRef([]);

  const generation = useRef(0);
  const cancelRecording = useCallback(() => {
    generation.current++;
    const recorder = mediaRef.current;
    mediaRef.current = null;
    if (recorder) {
      recorder.onstop = null;
      if (recorder.state === 'recording') recorder.stop();
      recorder.stream.getTracks().forEach(t=>t.stop());
    }
    chunksRef.current = [];
    setRecording(false);
    setTranscribing(false);
  }, []);
  useEffect(() => () => {
    cancelRecording();
    window.speechSynthesis?.cancel();
  }, [cancelRecording]);

  const startRecording = useCallback(async (onError) => {
    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
      onError('Recording is unavailable in this browser. Type your message instead.');
      return;
    }
    const attempt = ++generation.current;
    let stream;
    try {
      stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      if (attempt !== generation.current) { stream.getTracks().forEach(t=>t.stop());return; }
      const recorder = new MediaRecorder(stream);
      chunksRef.current = [];
      recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunksRef.current.push(ev.data);
      };
      recorder.onerror = () => { cancelRecording();onError('Recording stopped. Check your microphone.'); };
      recorder.start();
      mediaRef.current = recorder;
      setRecording(true);
    } catch {
      stream?.getTracks().forEach(t=>t.stop());
      onError('Microphone permission denied or unavailable.');
    }
  }, [cancelRecording]);

  const stopAndTranscribe = useCallback(
    async (onError) => {
      const recorder = mediaRef.current;
      if (!recorder || recorder.state !== 'recording') return null;
      const attempt = generation.current;

      return new Promise((resolve) => {
        recorder.onstop = async () => {
          mediaRef.current = null;
          setRecording(false);
          recorder.stream.getTracks().forEach((t) => t.stop());
          const blob = new Blob(chunksRef.current, { type: recorder.mimeType || 'audio/webm' });
          if (!blob.size) {onError('No audio was recorded.');resolve(null);return;}
          if (!token) {
            onError('Sign in to use Groq Whisper voice transcription.');
            resolve(null);
            return;
          }
          setTranscribing(true);
          try {
            const res = await api.transcribeVoice(token, blob);
            resolve(attempt===generation.current ? res.text : null);
          } catch (err) {
            if (attempt === generation.current) onError(err instanceof Error ? err.message : 'Transcription failed.');
            resolve(null);
          } finally {
            if (attempt === generation.current) setTranscribing(false);
          }
        };
        recorder.stop();
      });
    },
    [token]
  );

  const speak = useCallback((text) => {
    if (typeof window === 'undefined' || !('speechSynthesis' in window)) return;
    window.speechSynthesis.cancel();
    const clean = text.replace(/[*_#`]/g, '');
    const utter = new SpeechSynthesisUtterance(clean);
    utter.lang = /[\u0900-\u097f]/.test(clean) ? 'hi-IN' : 'en-IN';
    utter.rate = 1.02;
    utter.onstart = () => setSpeaking(true);
    utter.onend = () => setSpeaking(false);
    utter.onerror = () => setSpeaking(false);
    window.speechSynthesis.speak(utter);
  }, []);

  const stopSpeaking = useCallback(() => {
    if (typeof window !== 'undefined' && 'speechSynthesis' in window) {
      window.speechSynthesis.cancel();
      setSpeaking(false);
    }
  }, []);

  return {
    recording,
    transcribing,
    speaking,
    startRecording,
    cancelRecording,
    stopAndTranscribe,
    speak,
    stopSpeaking,
  };
}
