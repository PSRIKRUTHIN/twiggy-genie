import { useCallback, useRef, useState } from 'react';
import { api } from '../services/api';

export function useVoice(token) {
  const [recording, setRecording] = useState(false);
  const [transcribing, setTranscribing] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const mediaRef = useRef(null);
  const chunksRef = useRef([]);

  const startRecording = useCallback(async (onError) => {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const recorder = new MediaRecorder(stream);
      chunksRef.current = [];
      recorder.ondataavailable = (ev) => {
        if (ev.data.size > 0) chunksRef.current.push(ev.data);
      };
      recorder.start();
      mediaRef.current = recorder;
      setRecording(true);
    } catch {
      onError('Microphone permission denied or unavailable.');
    }
  }, []);

  const stopAndTranscribe = useCallback(
    async (onError) => {
      const recorder = mediaRef.current;
      if (!recorder) return null;

      return new Promise((resolve) => {
        recorder.onstop = async () => {
          setRecording(false);
          recorder.stream.getTracks().forEach((t) => t.stop());
          const blob = new Blob(chunksRef.current, { type: 'audio/webm' });
          if (!token) {
            onError('Sign in to use Groq Whisper voice transcription.');
            resolve(null);
            return;
          }
          setTranscribing(true);
          try {
            const res = await api.transcribeVoice(token, blob);
            resolve(res.text);
          } catch (err) {
            onError(err instanceof Error ? err.message : 'Transcription failed.');
            resolve(null);
          } finally {
            setTranscribing(false);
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
    stopAndTranscribe,
    speak,
    stopSpeaking,
  };
}
