import { useEffect, useRef, useState } from 'react'
import { familyVoice, previewScript } from '../api'
import type { LangCode, Quote, SpeechLangCode, VoicePreview } from '../types'

async function digest(input: string | ArrayBuffer) {
  const bytes = typeof input === 'string' ? new TextEncoder().encode(input) : input
  const hash = await crypto.subtle.digest('SHA-256', bytes)
  return Array.from(new Uint8Array(hash), b => b.toString(16).padStart(2, '0')).join('')
}

// Decode the browser's native container locally. Downsample to 16 kHz mono 16-bit PCM so mobile
// 44.1/48 kHz recordings stay compact (< 700 KiB) and preserve exact playback duration.
function getAudioContextCtor(): typeof OfflineAudioContext {
  const w = window as Window & { webkitOfflineAudioContext?: typeof OfflineAudioContext }
  const Ctor = window.OfflineAudioContext ?? w.webkitOfflineAudioContext
  if (!Ctor) throw Error('Audio decoding unavailable')
  return Ctor
}

async function wav(blob: Blob) {
  const Ctor = getAudioContextCtor()
  const decoder = new Ctor(1, 1, 16000)
  const audio = await decoder.decodeAudioData(await blob.arrayBuffer())
  if (audio.duration < 3 || audio.duration > 20) throw Error()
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

type Props = { quote: Quote; lang: SpeechLangCode; live: boolean }
export function FamilyVoicePanel(props: Props) {
  const [open, setOpen] = useState(false)
  const [take, reset] = useState(0)
  return <details className="notebook-extra" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>Share in a familiar voice (Content Studio)</summary>
    {open && <Preview key={take} {...props} reset={() => reset(n => n + 1)} />}
  </details>
}

function Preview({ quote, lang, live, reset }: Props & { reset: () => void }) {
  const [script, setScript] = useState<VoicePreview>()
  const [error, fail] = useState(false)
  useEffect(() => {
    const controller = new AbortController()
    previewScript(quote, lang, controller.signal).then(p => {
      if (p.requested_lang !== lang || !p.script.trim()) throw Error()
      if (!controller.signal.aborted) setScript(p)
    }).catch(() => { if (!controller.signal.aborted) fail(true) })
    return () => controller.abort()
  }, [quote, lang])
  if (error) return <p role="alert">Preview unavailable. Check the bill and reopen this section to retry.</p>
  if (!script) return <p role="status">Preparing the script…</p>
  return <>
    <p lang={script.lang}>{script.script}</p>
    {script.lang !== lang && <p>English preview. Choose English or Hindi for an exact script.</p>}
    {live && script.live_enabled && script.challenge_id && script.lang === lang && (lang === 'en-IN' || lang === 'hi-IN')
      ? <Recorder quote={quote} lang={lang} script={script} reset={reset} />
      : <p>Preview only. Recording and voice generation are off.</p>}
  </>
}

function Recorder({ quote, lang, script, reset }: {
  quote: Quote; lang: LangCode; script: VoicePreview; reset: () => void
}) {
  const [phase, setPhase] = useState<'idle'|'opening'|'recording'|'encoding'|'ready'|'sending'|'done'|'error'>('idle')
  const [clip, setClip] = useState<{ url: string; bytes: ArrayBuffer }>()
  const [consent, setConsent] = useState(false)
  const [heard, setHeard] = useState(false)
  const [output, setOutput] = useState<{ url: string; file: File }>()
  const [message, setMessage] = useState('')
  const stop = useRef<() => void>(() => {})
  const lifetime = useRef<AbortController | null>(null)
  useEffect(() => {
    const controller = new AbortController()
    lifetime.current = controller
    function leave() { controller.abort() }
    window.addEventListener('pagehide', leave)
    return () => {
      window.removeEventListener('pagehide', leave)
      leave()
    }
  }, [])

  function temporaryURL(blob: Blob, signal: AbortSignal) {
    signal.throwIfAborted()
    const url = URL.createObjectURL(blob)
    signal.addEventListener('abort', () => URL.revokeObjectURL(url), { once: true })
    return url
  }

  async function record() {
    const signal = lifetime.current!.signal
    setPhase('opening')
    let release = () => {}
    function failed() {
      release()
      if (signal.aborted) return
      setPhase('error')
      setMessage('Check microphone permission and record 4 to 12 seconds of clear speech.')
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      let timer: number
      release = () => {
        window.clearTimeout(timer)
        stream.getTracks().forEach(track => track.stop())
      }
      if (signal.aborted) return release()
      const recorder = new MediaRecorder(stream)
      const chunks: Blob[] = []
      stop.current = () => {
        if (recorder.state === 'recording') recorder.stop()
        release()
      }
      signal.addEventListener('abort', stop.current, { once: true })
      recorder.ondataavailable = e => { if (!signal.aborted) chunks.push(e.data) }
      recorder.onerror = () => { recorder.onstop = null; failed() }
      recorder.onstop = async () => {
        release()
        signal.removeEventListener('abort', stop.current)
        stop.current = () => {}
        if (signal.aborted) return
        setPhase('encoding')
        try {
          const bytes = await wav(new Blob(chunks))
          const url = temporaryURL(new Blob([bytes], { type: 'audio/wav' }), signal)
          setClip({ bytes, url })
          setPhase('ready')
        } catch { failed() }
      }
      recorder.start()
      timer = window.setTimeout(stop.current, 12000)
      setPhase('recording')
    } catch { failed() }
  }

  async function generate() {
    if (!consent || !heard || !clip || !script.challenge_id || phase !== 'ready') return
    const signal = lifetime.current!.signal
    setPhase('sending')
    setConsent(false)
    try {
      const hash = await digest(script.script)
      if (hash !== script.script_sha256) throw Error()
      const binding = await digest(['bhaav-self-voice-v1', lang, hash, await digest(clip.bytes)].join(':'))
      signal.throwIfAborted()
      const bytes = new Uint8Array(clip.bytes)
      let raw = ''
      for (let i = 0; i < bytes.length; i += 8192) raw += String.fromCharCode(...bytes.subarray(i, i + 8192))
      const data = await familyVoice({ quote, lang, consent_own_voice: true,
        consent_statement_sha256: binding,
        challenge_id: script.challenge_id,
        audio_mime: 'audio/wav', audio_base64: btoa(raw) }, signal)
      if (data.lang !== lang || data.script !== script.script || data.source !== 'live' ||
        data.audio_mime !== 'audio/mpeg' || !data.audio_base64) throw Error()
      const file = new File([Uint8Array.from(atob(data.audio_base64), c => c.charCodeAt(0))],
        'bhaav-ai-summary.mp3', { type: data.audio_mime })
      const Ctor = getAudioContextCtor()
      const decoded = await new Ctor(1, 1, 16000).decodeAudioData(await file.arrayBuffer())
      if (!decoded.duration || !decoded.getChannelData(0).some(sample => Math.abs(sample) > 0.001)) throw Error()
      setOutput({ file, url: temporaryURL(file, signal) })
      setPhase('done')
    } catch (err: unknown) {
      if (signal.aborted) return
      setPhase('error')
      const detail = err instanceof Error ? err.message : ''
      setMessage(/expired|already used/i.test(detail)
        ? 'Preview session expired. Click Delete and re-record to refresh the script and record a fresh take.'
        : 'Could not verify a generated summary. Record again to retry.')
    }
  }
  return <>
    <p>Record only your voice for 4 to 12 seconds. Try “Please check the details with me before I pay this bill.”</p>
    <p>BHAAV keeps audio in memory. Closing clears this device’s preview. Sarvam may transcribe and retain your sample under its plan. Cancelling cannot recall sent audio.</p>
    {phase === 'idle' && <button className="btn" onClick={record}>Record my voice</button>}
    {phase === 'recording' && <button className="btn" onClick={() => stop.current()}>Stop recording</button>}
    <div role="status">{phase === 'opening' ? 'Waiting for microphone permission…' :
      phase === 'encoding' ? 'Preparing playback…' : phase === 'sending' ? 'Generating audio…' : message}</div>
    {clip && <>
      <audio aria-label="Your recording" controls src={clip.url} onEnded={() => setHeard(true)} />
      {phase === 'ready' && <>
        <label><input type="checkbox" disabled={!heard} checked={consent} onChange={e => setConsent(e.target.checked)} />
          I have listened to this take. It contains only my voice. I agree to send it and this script to Sarvam for one AI-generated reading.</label>
        <button className="btn btn-primary" disabled={!heard || !consent} onClick={generate}>Generate</button>
      </>}
    </>}
    {output && <>
      <p>AI-generated summary. Check the amounts before sharing.</p>
      <audio controls aria-label="Generated summary" src={output.url} />
      <a className="btn" download={output.file.name} href={output.url}>Download</a>
      {navigator.canShare?.({ files: [output.file] }) && <button className="btn" onClick={() =>
        navigator.share({ files: [output.file] }).catch(() => setMessage('Sharing stopped.'))}>Share</button>}
    </>}
    {phase !== 'idle' && <button className="btn" onClick={reset}>
      {phase === 'sending' ? 'Cancel and delete' : clip ? 'Delete and re-record' : 'Reset'}</button>}
  </>
}
