// 40 ms of mono PCM16 per frame. The AudioContext runs at 16 kHz.
class PracticeMic extends AudioWorkletProcessor {
  frame = new Int16Array(640)
  used = 0
  process(inputs) {
    const mono = inputs[0]?.[0]
    if (mono) {
      for (const sample of mono) {
        this.frame[this.used++] = Math.round(Math.max(-1, Math.min(1, sample)) * 32767)
        if (this.used === this.frame.length) {
          this.port.postMessage(this.frame.buffer, [this.frame.buffer])
          this.frame = new Int16Array(640)
          this.used = 0
        }
      }
    }
    return true
  }
}
registerProcessor('practice-mic', PracticeMic)
