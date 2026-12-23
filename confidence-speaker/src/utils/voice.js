/** The interviewer's voice, using the speech engine built into the browser. */
const KEY = "verbotech_interviewer_voice";

export const voiceSupported = () =>
  typeof window !== "undefined" && "speechSynthesis" in window;

export function voiceEnabled() {
  try {
    return localStorage.getItem(KEY) !== "off";
  } catch {
    return true;
  }
}

export function setVoiceEnabled(on) {
  try {
    localStorage.setItem(KEY, on ? "on" : "off");
  } catch {
    // Private mode: the choice just lasts for this page.
  }
}

export function say(text) {
  if (!voiceSupported() || !text) return;
  window.speechSynthesis.cancel();
  const line = new SpeechSynthesisUtterance(text);
  line.lang = navigator.language || "en-IN";
  // A question in English must be read by an English voice.
  if (!line.lang.startsWith("en")) line.lang = "en-IN";
  line.rate = 0.98;
  window.speechSynthesis.speak(line);
}

export function hush() {
  if (voiceSupported()) window.speechSynthesis.cancel();
}
