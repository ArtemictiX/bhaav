// Decode the browser's native container locally. Downsample to 16 kHz mono 16-bit PCM so mobile
// 44.1/48 kHz recordings stay compact (under 1 MiB for 30 seconds) and preserve exact playback duration.
export function getAudioContextCtor(): typeof OfflineAudioContext {
  const w = window as Window & { webkitOfflineAudioContext?: typeof OfflineAudioContext }
  const Ctor = window.OfflineAudioContext ?? w.webkitOfflineAudioContext
  if (!Ctor) throw Error('Audio decoding unavailable')
  return Ctor
}

export async function voiceWav(blob: Blob, minSeconds: number, maxSeconds: number) {
  const Ctor = getAudioContextCtor()
  const decoder = new Ctor(1, 1, 16000)
  const audio = await decoder.decodeAudioData(await blob.arrayBuffer())
  if (audio.duration < minSeconds || audio.duration > maxSeconds) throw Error()
  const src = audio.getChannelData(0)
  const srcRate = audio.sampleRate || 16000
  const targetRate = srcRate > 16000 ? 16000 : srcRate
  let mono: Float32Array
  if (srcRate > 16000) {
    const outLen = Math.max(1, Math.round(src.length * (targetRate / srcRate)))
    mono = new Float32Array(outLen)
    const ratio = (src.length - 1) / Math.max(1, outLen - 1)
    for (let i = 0; i < outLen; i++) {
      const pos = i * ratio
      const lo = Math.floor(pos)
      const hi = Math.min(src.length - 1, lo + 1)
      mono[i] = src[lo] + (src[hi] - src[lo]) * (pos - lo)
    }
  } else {
    mono = src
  }
  const data = new ArrayBuffer(44 + mono.length * 2)
  const view = new DataView(data)
  function tag(offset: number, text: string) {
    for (let i = 0; i < text.length; i++) view.setUint8(offset + i, text.charCodeAt(i))
  }
  tag(0, 'RIFF')
  view.setUint32(4, data.byteLength - 8, true)
  tag(8, 'WAVEfmt ')
  view.setUint32(16, 16, true)
  view.setUint16(20, 1, true)
  view.setUint16(22, 1, true)
  view.setUint32(24, targetRate, true)
  view.setUint32(28, targetRate * 2, true)
  view.setUint16(32, 2, true)
  view.setUint16(34, 16, true)
  tag(36, 'data')
  view.setUint32(40, data.byteLength - 44, true)
  for (let i = 0; i < mono.length; i++) {
    view.setInt16(44 + i * 2, Math.round(Math.min(1, Math.max(-1, mono[i])) * 32767), true)
  }
  return data
}
