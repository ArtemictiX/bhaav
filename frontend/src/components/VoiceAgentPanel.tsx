import { useEffect, useRef, useState } from 'react'
import { practiceCall, transcribeAudioApi, type CallScript } from '../api'
import type { LangCode, Quote } from '../types'

interface Props {
  quote: Quote
  live: boolean
  onNote: (text: string) => void
}

export function VoiceAgentPanel(props: Props) {
  const [open, setOpen] = useState(false)
  const [lang, setLang] = useState<LangCode>('en-IN')
  const [interactive, setInteractive] = useState(false)
  const [version, restart] = useState(0)
  const ref = useRef<HTMLDialogElement>(null)
  const desk = props.quote.vendor_type === 'hospital' ? 'billing desk' : 'vendor'
  return <>
    <button className="btn" onClick={() => {
      setInteractive(false)
      setOpen(true)
      ref.current?.showModal()
    }}>Play demo call</button>
    <dialog ref={ref} className="call-sheet" aria-labelledby="call-heading" onClose={() => setOpen(false)}>
      <header><h2 id="call-heading">Call practice</h2>
        <button className="btn" onClick={() => ref.current?.close()}>Close</button>
      </header>
      {open && <>
        <p>Simulation only. No calls placed or savings logged.</p>
        <div className="call-actions">
          <select aria-label="Call language" value={lang} onChange={e => setLang(e.target.value as LangCode)}>
            <option value="en-IN">English</option><option value="hi-IN">हिन्दी</option>
          </select>
          <button className="btn" onClick={() => setInteractive(!interactive)}>
            {interactive ? 'Watch demo' : 'Play the ' + desk}
          </button>
          <button className="text-action" onClick={() => restart(v => v + 1)}>{interactive ? 'Start over' : 'Replay'}</button>
        </div>
        <CallSession key={lang + interactive + version} {...props} lang={lang} interactive={interactive} desk={desk}/>
      </>}
    </dialog>
  </>
}

// Local voices only. Browser voice lists can be empty or populated after page load.
function localVoices(lang: LangCode) {
  return window.speechSynthesis?.getVoices().filter(v => v.localService && v.lang.toLowerCase().startsWith(lang.slice(0, 2))) ?? []
}

function CallSession({ quote, lang, interactive, live, desk, onNote }: Props & {
  lang: LangCode
  interactive: boolean
  desk: string
}) {
  const [script, setScript] = useState<CallScript>()
  const [visible, show] = useState(1)
  const [paused, pause] = useState(false)
  const [captions, setCaptions] = useState(false)
  const [finished, finish] = useState(false)
  const [replies, setReplies] = useState<string[]>([])
  const [draft, setDraft] = useState('')
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [copy, setCopy] = useState('')
  const [saved, setSaved] = useState(false)
  const [declined, setDeclined] = useState(false)
  const request = useRef<AbortController | null>(null)
  const recap = useRef<HTMLTextAreaElement>(null)
  const progress = useRef<HTMLOListElement>(null)
  const hi = lang === 'hi-IN'
  const count = interactive ? (script?.turns.length ?? 0) : visible
  const completed = !!script?.recap && (interactive || finished)

  useEffect(() => {
    if (!script) return
    const sheet = progress.current?.closest('dialog')
    if (count === 1 && sheet) sheet.scrollTop = 0
    else if (sheet) {
      const target = sheet.querySelector('.call-recap, form, [role=alert]') ?? progress.current
      target?.scrollIntoView({ block: 'nearest' })
    }
  }, [script, count, completed, declined, error])

  useEffect(() => {
    const controller = new AbortController()
    request.current = controller
    localVoices(lang)
    practiceCall(quote, lang, interactive ? [] : null, controller.signal)
      .then(data => { if (!controller.signal.aborted) setScript(data) })
      .catch(e => { if (!controller.signal.aborted) setError(e.message) })
    return () => request.current?.abort()
  }, [quote, lang, interactive])

  useEffect(() => {
    if (!script || paused || finished || declined || (interactive && script.recap)) return
    const index = count - 1
    const line = script.turns[index]
    const voices = localVoices(lang)
    let active = true
    let speech: SpeechSynthesisUtterance | undefined
    let timer: number
    function advance() {
      if (!active || interactive) return
      if (count === script?.turns.length) finish(true)
      else show(count + 1)
    }
    function fallback() {
      if (!active) return
      clearTimeout(timer)
      setCaptions(true)
      timer = window.setTimeout(advance, Math.max(1600, line.length * 38))
    }
    if (voices.length && !captions && window.SpeechSynthesisUtterance) {
      const spoken = line.replace(/₹([\d,]+(?:\.\d+)?)/g, (_, n: string) =>
        n.replaceAll(',', '') + (hi ? ' रुपये' : ' rupees'))
      speech = new SpeechSynthesisUtterance(spoken)
      speech.voice = voices[index % 2] ?? voices[0]
      speech.lang = lang
      speech.rate = index % 2 ? 0.92 : 1
      speech.onstart = () => {
        if (!active) return
        clearTimeout(timer)
        timer = window.setTimeout(fallback, 24000)
      }
      speech.onend = () => {
        if (!active) return
        clearTimeout(timer)
        timer = window.setTimeout(advance, 350)
      }
      speech.onerror = fallback
      // Some browsers list a local voice but never start it.
      timer = window.setTimeout(fallback, 1800)
      try { window.speechSynthesis.speak(speech) } catch { fallback() }
    } else fallback()
    return () => {
      active = false
      clearTimeout(timer)
      if (speech) {
        speech.onstart = speech.onend = speech.onerror = null
        window.speechSynthesis.cancel()
      }
    }
  }, [script, count, paused, finished, interactive, lang, captions, hi, declined])

  async function submit() {
    if (busy || !draft.trim()) return
    const controller = new AbortController()
    request.current = controller
    const next = [...replies, draft.trim()]
    setBusy(true)
    setError('')
    try {
      const data = await practiceCall(quote, lang, next, controller.signal)
      if (!controller.signal.aborted) {
        setReplies(next)
        setScript(data)
        setDraft('')
      }
    } catch (e) {
      if (!controller.signal.aborted) setError(e instanceof Error ? e.message : 'Try that reply again.')
    } finally { if (!controller.signal.aborted) setBusy(false) }
  }

  async function copyRecap() {
    if (!recap.current) return
    try {
      await navigator.clipboard.writeText(recap.current.value)
      setCopy('Copied')
    } catch {
      recap.current?.select()
      setCopy('Select and copy the text manually.')
    }
  }

  return <>
    {!script && !error && <p role="status">Checking the ledger…</p>}
    {script && <>
      <div className="call-actions">
        {!interactive && !finished && <>
          <button className="text-action" onClick={() => pause(!paused)}>{paused ? 'Resume' : 'Pause'}</button>
          <button className="text-action" onClick={() => { show(script.turns.length); finish(true) }}>Full transcript</button>
        </>}
        <small>{captions ? 'Text playback' : 'On-device voice'}</small>
      </div>
      <ol className="call-lines" aria-live="polite" lang={lang}>
        {script.turns.slice(0, count).map((line, i) => <li key={i}>
          <strong>{i % 2 ? (interactive ? 'You' : desk === 'vendor' ? 'Vendor' : 'Billing desk') : 'BHAAV'}</strong>
          {line}
        </li>)}
      </ol>
      <ol ref={progress} className="call-checks" lang={lang} aria-label="Practice checks">
        {script.steps.map((step, i) => <li key={step} className={i + 1 < count ? 'checked' : ''}>
          {i + 1 < count ? '✓ ' : '○ '}{step}
        </li>)}
      </ol>
      {declined && <p role="status">Unresolved. Ask for the calculation or package terms in writing before paying.</p>}
      {interactive && !declined && script.suggestion && <form onSubmit={e => { e.preventDefault(); void submit() }}>
        <label htmlFor="vendor-reply">{replies.length ? 'Confirm the readback' : script.kind === 'package' ? 'Offer a written list' : 'State the revised amount'}</label>
        <div className="call-actions">
          <input id="vendor-reply" value={draft} maxLength={96} disabled={busy} autoComplete="off"
            onChange={e => { setDraft(e.target.value); setError('') }}/>
          <button className="btn btn-primary" disabled={busy || !draft.trim()}>Check reply</button>
        </div>
        <button type="button" className="text-action" disabled={busy} onClick={() => {
          setDraft(script.suggestion ?? ''); setError('')
        }}>Use “{script.suggestion}”</button>
        <button type="button" className="text-action" disabled={busy} onClick={() => {
          setError(''); setDeclined(true)
        }}>Decline</button>
        {live && <VoiceInput disabled={busy} onText={setDraft} onError={setError} onBusy={setBusy}/>}
      </form>}
      {completed && <div className="call-recap">
        <label htmlFor="call-recap">WhatsApp follow-up</label>
        <textarea ref={recap} id="call-recap" readOnly lang={lang} rows={3} value={script.recap ?? ''}/>
        <div className="call-actions">
          <button className="btn btn-primary" onClick={copyRecap}>Copy draft</button>
          <button className="text-action" disabled={saved} onClick={() => {
            onNote((script.kind === 'package' ? 'Package exclusions' : script.kind === 'row' ? 'Line amount' : 'Subtotal') +
              (hi ? ' in Hindi' : ' in English') + (interactive ? ' (role play)' : ' (demo)'))
            setSaved(true)
          }}>{saved ? 'Added to Outcomes for this session' : 'Add practice note to Outcomes'}</button>
        </div>
        {copy && <small role="status">{copy}</small>}
      </div>}
    </>}
    {error && <p role="alert">{error}</p>}
  </>
}

function VoiceInput({ disabled, onText, onError, onBusy }: {
  disabled: boolean
  onText: (s: string) => void
  onError: (s: string) => void
  onBusy: (b: boolean) => void
}) {
  const [recording, setRecording] = useState(false)
  const recorder = useRef<MediaRecorder | null>(null)
  const active = useRef<AbortController | null>(null)
  const timer = useRef<number | undefined>(undefined)
  useEffect(() => () => {
    active.current?.abort()
    clearTimeout(timer.current)
    recorder.current?.stream.getTracks().forEach(track => track.stop())
  }, [])
  async function toggle() {
    if (recording) { recorder.current?.stop(); return }
    const controller = new AbortController()
    active.current = controller
    onBusy(true)
    onError('')
    let stream: MediaStream | undefined
    try {
      window.speechSynthesis?.cancel()
      stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      if (controller.signal.aborted) { stream.getTracks().forEach(track => track.stop()); return }
      const rec = new MediaRecorder(stream)
      recorder.current = rec
      const chunks: Blob[] = []
      rec.ondataavailable = e => chunks.push(e.data)
      rec.onstop = async () => {
        clearTimeout(timer.current)
        rec.stream.getTracks().forEach(track => track.stop())
        if (controller.signal.aborted) return
        setRecording(false)
        try {
          const result = await transcribeAudioApi(new Blob(chunks, { type: rec.mimeType }), controller.signal)
          if (!controller.signal.aborted) {
            if (!result.transcript.trim() || result.transcript.length > 96) onError('Type a short reply instead.')
            else onText(result.transcript.trim())
          }
        } catch {
          if (!controller.signal.aborted) onError('Transcription unavailable. Type your reply.')
        } finally { if (!controller.signal.aborted) onBusy(false) }
      }
      rec.start()
      setRecording(true)
      timer.current = window.setTimeout(() => { if (rec.state === 'recording') rec.stop() }, 28000)
    } catch {
      stream?.getTracks().forEach(track => track.stop())
      if (!controller.signal.aborted) { onError('Microphone unavailable. Type your reply.'); onBusy(false) }
    }
  }
  return <div><button type="button" className="btn" disabled={disabled && !recording} onClick={toggle}>
    {recording ? 'Stop and transcribe' : 'Record with Saaras'}
  </button><small> Up to 28 seconds. Review the transcript before submitting.</small></div>
}
