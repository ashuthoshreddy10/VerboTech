import { TARGET_SAMPLE_RATE } from "./pcmResampler";

/**
 * Builds a playable WAV from the 16 kHz float32 frames the capture worklet
 * already produced.
 *
 * Replay is deliberately client-side: the audio never leaves the browser, so
 * there is no voice recording to store, protect, or retain - which is what
 * docs/security.md asks for. The trade-off is that a session can only be
 * replayed while its Feedback screen is open; it is not an archive.
 */

/** Bytes per second of retained float32 audio, for the cap below. */
const BYTES_PER_SECOND = TARGET_SAMPLE_RATE * 4;

/** Beyond this, retaining the take costs more memory than replay is worth. */
export const MAX_REPLAY_SECONDS = 300;
export const MAX_REPLAY_BYTES = MAX_REPLAY_SECONDS * BYTES_PER_SECOND;

/**
 * Encode mono float32 samples as a 16-bit PCM WAV.
 *
 * @param {Float32Array[]} chunks  frames in capture order
 * @param {number} sampleRate
 * @returns {Blob|null} null when there is nothing to encode
 */
export function encodeWav(chunks, sampleRate = TARGET_SAMPLE_RATE) {
  if (!chunks?.length) return null;

  let totalSamples = 0;
  for (const c of chunks) totalSamples += c.length;
  if (totalSamples === 0) return null;

  const dataBytes = totalSamples * 2; // 16-bit
  const buffer = new ArrayBuffer(44 + dataBytes);
  const view = new DataView(buffer);

  const writeAscii = (offset, text) => {
    for (let i = 0; i < text.length; i++) view.setUint8(offset + i, text.charCodeAt(i));
  };

  // Canonical 44-byte RIFF/WAVE header for mono 16-bit PCM.
  writeAscii(0, "RIFF");
  view.setUint32(4, 36 + dataBytes, true);
  writeAscii(8, "WAVE");
  writeAscii(12, "fmt ");
  view.setUint32(16, 16, true); // PCM chunk size
  view.setUint16(20, 1, true); // format = PCM
  view.setUint16(22, 1, true); // channels
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true); // byte rate
  view.setUint16(32, 2, true); // block align
  view.setUint16(34, 16, true); // bits per sample
  writeAscii(36, "data");
  view.setUint32(40, dataBytes, true);

  let offset = 44;
  for (const chunk of chunks) {
    for (let i = 0; i < chunk.length; i++) {
      // Clamp before scaling: a sample above 1.0 would wrap to a loud click.
      const s = Math.max(-1, Math.min(1, chunk[i]));
      view.setInt16(offset, s < 0 ? s * 0x8000 : s * 0x7fff, true);
      offset += 2;
    }
  }

  return new Blob([buffer], { type: "audio/wav" });
}
