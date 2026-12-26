import { apiUrl, type PracticeLanguage } from './api'
import type { VendorType } from './types'
import micUrl from './samvaad-mic.js?worker&url'

interface Options {
  sector: VendorType
  language: PracticeLanguage
  play: 'customer' | 'desk'
  topic: string
}

export function startConversation(options: Options, status: (message: string) => void,
  reply: (text: string) => void, ended: (message: string) => void) {
  let closed = false
  let ready = false
  let ctx: AudioContext | undefined
  let stream: MediaStream | undefined
  let mic: AudioWorkletNode | undefined
  let ws: WebSocket | undefined
  let timer: number | undefined
  let player: AudioBufferSourceNode | undefined

  function silence() {
    player?.stop()
    player = undefined
  }
  function stop(message = '') {
    if (closed) return
    closed = true
    window.clearTimeout(timer)
    document.removeEventListener('visibilitychange', visibility)
    window.removeEventListener('pagehide', cancel)
    stream?.getTracks().forEach(track => track.stop())
    mic?.port.close()
    mic?.disconnect()
    silence()
    ws?.close()
    void ctx?.close().catch(() => {})
    if (message) ended(message)
  }
  function cancel() { stop('Session ended. You can keep practising with text.') }
  function visibility() { if (document.hidden) cancel() }

  function receive(event: MessageEvent) {
    if (closed || !ctx) return
    try {
      if (event.data instanceof ArrayBuffer) {
        const pcm = new Int16Array(event.data)
        if (!pcm.length || pcm.length > 192000) throw new Error()
        const buffer = ctx.createBuffer(1, pcm.length, 16000)
        const channel = buffer.getChannelData(0)
        for (let i = 0; i < pcm.length; i++) channel[i] = pcm[i] / 32768
        silence()
        const source = ctx.createBufferSource()
        player = source
        source.buffer = buffer
        source.connect(ctx.destination)
        source.onended = () => {
          if (player !== source || closed) return
          player = undefined
          status('Listening. You can interrupt.')
        }
        status('Sahaayak is speaking. You can interrupt.')
        source.start()
        return
      }
      const data = JSON.parse(event.data)
      if (data.type === 'ready') {
        if (data.opening) reply(data.opening)
        ready = true
        status('Listening. You can interrupt.')
      } else if (data.type === 'interrupt') {
        silence()
        status('Listening. You can interrupt.')
      } else if (data.type === 'processing') status('Checking the reply…')
      else if (data.type === 'reply') reply(data.text)
      else cancel()
    } catch { cancel() }
  }

  async function open() {
    try {
      const url = new URL(apiUrl('/api/sahaayak/voice'), location.href)
      if (![location.hostname, url.hostname].every(host => ['localhost','127.0.0.1','[::1]'].includes(host))) {
        stop('Live practice is available on this computer only.')
        return
      }
      url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:'
      status('Waiting for microphone permission…')
      document.addEventListener('visibilitychange', visibility)
      window.addEventListener('pagehide', cancel)
      timer = window.setTimeout(cancel, 20000)
      ctx = new AudioContext({ sampleRate: 16000, latencyHint: 'interactive' })
      await ctx.resume()
      if (closed) return
      await ctx.audioWorklet.addModule(micUrl)
      if (closed) return
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
      })
      if (closed) { stream.getTracks().forEach(track => track.stop()); return }
      stream.getAudioTracks().forEach(track => track.addEventListener('ended', cancel))
      mic = new AudioWorkletNode(ctx, 'practice-mic', { numberOfOutputs: 0 })
      mic.onprocessorerror = cancel
      ctx.createMediaStreamSource(stream).connect(mic)
      mic.port.onmessage = event => {
        if (!closed && ready && ws?.readyState === WebSocket.OPEN) {
          if (ws.bufferedAmount > 32000) { cancel(); return }
          ws.send(event.data)
        }
      }
      status('Connecting to Sarvam…')
      window.clearTimeout(timer)
      timer = window.setTimeout(cancel, 46000)
      ws = new WebSocket(url)
      ws.binaryType = 'arraybuffer'
      ws.onopen = () => { if (!closed) ws?.send(JSON.stringify(options)) }
      ws.onmessage = receive
      ws.onerror = () => stop('Voice unavailable. Continue with text.')
      ws.onclose = e => stop(e.code === 1000 ? 'Session ended.' : 'Voice stopped. Continue with text.')
    } catch {
      stop('Microphone unavailable. Check permissions or continue with text.')
    }
  }
  void open()
  return () => stop()
}
