/**
 * Streaming linear resampler + fixed-size framer.
 *
 * The microphone runs at the hardware rate (44.1 kHz or 48 kHz on virtually
 * every machine) while Silero VAD, Whisper and HuBERT all require 16 kHz mono.
 * Forcing `new AudioContext({ sampleRate: 16000 })` is not a safe way to get
 * there: several browsers either refuse the rate or return silence from
 * `createMediaStreamSource` when the context rate differs from the track rate.
 * So we always run the context at its native rate and convert here.
 *
 * The resampler is stateful across blocks. `_prev` holds the final sample of
 * the previous block and `_cursor` the fractional read position, which lets a
 * sample interpolate across a block boundary instead of restarting at zero and
 * injecting a click every 128 samples.
 */

export const TARGET_SAMPLE_RATE = 16000;
export const FRAME_SAMPLES = 512; // 32 ms at 16 kHz - Silero's window size

export class PcmResampler {
  /**
   * @param {number} sourceRate    native AudioContext sample rate
   * @param {number} framesPerChunk how many 512-sample frames to emit at once
   */
  constructor(sourceRate, framesPerChunk = 2) {
    this.sourceRate = sourceRate;
    this.step = sourceRate / TARGET_SAMPLE_RATE;
    this.chunkSamples = FRAME_SAMPLES * Math.max(1, framesPerChunk);

    this._prev = 0;
    this._cursor = 0; // read position within the current block; may be negative
    this._out = new Float32Array(this.chunkSamples);
    this._outLen = 0;
    this._passthrough = Math.abs(this.step - 1) < 1e-9;
  }

  /**
   * Feed one block of mono float32 samples.
   * @param {Float32Array} block
   * @returns {Float32Array[]} zero or more completed chunks (owned by caller)
   */
  push(block) {
    const chunks = [];
    if (!block || block.length === 0) return chunks;

    const emit = (value) => {
      this._out[this._outLen++] = value;
      if (this._outLen === this.chunkSamples) {
        chunks.push(this._out.slice(0, this.chunkSamples));
        this._outLen = 0;
      }
    };

    if (this._passthrough) {
      for (let i = 0; i < block.length; i++) emit(block[i]);
      this._prev = block[block.length - 1];
      return chunks;
    }

    const len = block.length;
    let cursor = this._cursor;

    while (cursor < len) {
      const i0 = Math.floor(cursor);
      const i1 = i0 + 1;
      // i1 === len means the right-hand sample lives in the next block.
      if (i1 >= len) break;
      const s0 = i0 < 0 ? this._prev : block[i0];
      const s1 = i1 < 0 ? this._prev : block[i1];
      emit(s0 + (s1 - s0) * (cursor - i0));
      cursor += this.step;
    }

    // Carry the unconsumed fraction into the next block's coordinate space.
    this._cursor = cursor - len;
    this._prev = block[len - 1];
    return chunks;
  }

  /** Emit whatever is buffered, zero-padded to a whole chunk. */
  flush() {
    if (this._outLen === 0) return null;
    const tail = new Float32Array(this._outLen);
    tail.set(this._out.subarray(0, this._outLen));
    this._outLen = 0;
    return tail;
  }
}

/** Root-mean-square level of a frame, in dBFS (-120 for digital silence). */
export function rmsDbfs(samples) {
  if (!samples || samples.length === 0) return -120;
  let sum = 0;
  for (let i = 0; i < samples.length; i++) sum += samples[i] * samples[i];
  const rms = Math.sqrt(sum / samples.length);
  if (rms <= 1e-9) return -120;
  return 20 * Math.log10(rms);
}

/** Map a dBFS reading onto a 0..1 meter scale (-60 dBFS floor). */
export function dbfsToMeter(db) {
  return Math.max(0, Math.min(1, (db + 60) / 60));
}
