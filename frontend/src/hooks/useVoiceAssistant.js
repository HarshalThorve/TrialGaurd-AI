import { useCallback, useEffect, useRef, useState } from "react";

export default function useVoiceAssistant() {
  const ttsSupported =
    typeof window !== "undefined" &&
    "speechSynthesis" in window &&
    typeof window.SpeechSynthesisUtterance !== "undefined";

  const [isSpeaking, setIsSpeaking] = useState(false);
  const speakingIdRef = useRef(null);

  const stopSpeaking = useCallback(() => {
    speakingIdRef.current = null;
    if (ttsSupported) {
      try {
        window.speechSynthesis.cancel();
      } catch {
        // Ignore browser cancel errors.
      }
    }
    setIsSpeaking(false);
  }, [ttsSupported]);

  const speak = useCallback(
    (text, { id = "default" } = {}) => {
      if (!ttsSupported) return;
      const clean = String(text || "").trim();
      if (!clean) return;
      stopSpeaking();
      const utter = new window.SpeechSynthesisUtterance(clean);
      utter.lang = "en-US";
      utter.rate = 1.0;
      utter.pitch = 1.0;
      speakingIdRef.current = id;
      utter.onstart = () => setIsSpeaking(true);
      utter.onend = () => {
        if (speakingIdRef.current === id) {
          speakingIdRef.current = null;
          setIsSpeaking(false);
        }
      };
      utter.onerror = () => {
        if (speakingIdRef.current === id) {
          speakingIdRef.current = null;
          setIsSpeaking(false);
        }
      };
      try {
        window.speechSynthesis.speak(utter);
      } catch {
        setIsSpeaking(false);
      }
    },
    [ttsSupported, stopSpeaking],
  );

  // Stop speech cleanly on unmount.
  useEffect(
    () => () => {
      if (ttsSupported) {
        try {
          window.speechSynthesis.cancel();
        } catch {
          // Ignore.
        }
      }
    },
    [ttsSupported],
  );

  return {
    ttsSupported,
    isSpeaking,
    speak,
    stopSpeaking,
  };
}
