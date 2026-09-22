/**
 * AudioWorklet capture processor.
 *
 * The source is kept as a string and registered from a Blob URL rather than a
 * separate asset file, so it works identically under `vite dev`, `vite build`
 * and any static host, with no bundler configuration and no risk of the module
 * 404-ing at runtime (a failed `addModule` is the classic cause of a recorder
 * that silently captures nothing).
 *
 * Resampling happens here, on the audio thread, so the main thread never has to
 * touch per-sample data. The worklet posts completed 16 kHz float32 chunks plus
 * the RMS level of each chunk for the input meter.
 */

const PROCESSOR_SOURCE = `
const TARGET_SAMPLE_RATE = 16000;
const FRAME_SAMPLES = 512;

class PcmCaptureProcessor extends AudioWorkletProcessor {
  constructor(options) {
    super();
    const opts = (options && options.processorOptions) || {};
    const framesPerChunk = Math.max(1, opts.framesPerChunk || 2);

    this.chunkSamples = FRAME_SAMPLES * framesPerChunk;
    this.step = sampleRate / TARGET_SAMPLE_RATE;
    this.passthrough = Math.abs(this.step - 1) < 1e-9;

    this.out = new Float32Array(this.chunkSamples);
    this.outLen = 0;
    this.prev = 0;
    this.cursor = 0;
    this.running = true;

    this.port.onmessage = (event) => {
      if (event.data && event.data.type === 'stop') this.running = false;
    };
    this.port.postMessage({ type: 'started', sampleRate: sampleRate, step: this.step });
  }

  emit(value) {
    this.out[this.outLen++] = value;
    if (this.outLen === this.chunkSamples) {
      const chunk = this.out.slice(0, this.chunkSamples);
      let sum = 0;
      for (let i = 0; i < chunk.length; i++) sum += chunk[i] * chunk[i];
      const rms = Math.sqrt(sum / chunk.length);
      this.port.postMessage(
        { type: 'chunk', pcm: chunk.buffer, rms: rms },
        [chunk.buffer]
      );
      this.outLen = 0;
    }
  }

  process(inputs) {
    if (!this.running) return false;

    const input = inputs[0];
    if (!input || input.length === 0) return true;

    // Downmix whatever channel count the device delivers.
    const channelCount = input.length;
    const first = input[0];
    if (!first || first.length === 0) return true;

    let block = first;
    if (channelCount > 1) {
      block = new Float32Array(first.length);
      for (let i = 0; i < first.length; i++) {
        let sum = 0;
        for (let c = 0; c < channelCount; c++) sum += input[c][i];
        block[i] = sum / channelCount;
      }
    }

    if (this.passthrough) {
      for (let i = 0; i < block.length; i++) this.emit(block[i]);
      this.prev = block[block.length - 1];
      return true;
    }

    const len = block.length;
    let cursor = this.cursor;
    while (cursor < len) {
      const i0 = Math.floor(cursor);
      const i1 = i0 + 1;
      if (i1 >= len) break;
      const s0 = i0 < 0 ? this.prev : block[i0];
      const s1 = i1 < 0 ? this.prev : block[i1];
      this.emit(s0 + (s1 - s0) * (cursor - i0));
      cursor += this.step;
    }
    this.cursor = cursor - len;
    this.prev = block[len - 1];
    return true;
  }
}

registerProcessor('pcm-capture-processor', PcmCaptureProcessor);
`;

export const WORKLET_PROCESSOR_NAME = "pcm-capture-processor";

let workletUrl = null;

/** Lazily create (and cache) the Blob URL for the worklet module. */
export function getWorkletUrl() {
  if (!workletUrl) {
    workletUrl = URL.createObjectURL(
      new Blob([PROCESSOR_SOURCE], { type: "application/javascript" })
    );
  }
  return workletUrl;
}
