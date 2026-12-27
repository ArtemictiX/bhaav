import { useEffect, useRef, useState } from 'react'
import { sendRehearsalTurnApi, startRehearsalApi, transcribeAudioApi } from '../api'
import type {
  LangCode,
  LineItem,
  RehearseMessage,
  RehearseMeters,
  RowFlag,
  TelemetryEvent,
  VendorType,
} from '../types'

interface Props {
  vendorType: VendorType
  targetRow: LineItem | null
  targetFlag?: RowFlag
  normalizedAmount?: string | null
  stale?: boolean
  lang: LangCode
  isLiveMode: boolean
  focusSignal: number
  onLangChange: (lang: LangCode) => void
  onTelemetry: (events: TelemetryEvent[]) => void
}

function formatRupee(raw: string | null | undefined): string {
  if (!raw) return ''
  const cleaned = raw.trim().replace(/^(?:₹|rs\.?|inr)\s*/i, '').replace(/\s*\/-\s*$/, '').trim()
  return cleaned ? `₹${cleaned}` : ''
}

function MeterBar({ label, value, risk = false }: { label: string; value: number; risk?: boolean }) {
  const pct = Math.round(Math.max(0, Math.min(1, value)) * 100)
  const score = risk ? 100 - pct : pct
  const color = score >= 70 ? 'var(--green)' : score >= 45 ? 'var(--amber)' : 'var(--red)'
  return (
    <div className="meter-row">
      <div className="meter-head">
        <span>{label}</span>
        <span style={{ fontFamily: 'var(--mono)', color }}>{pct}%</span>
      </div>
      <div className="meter-track">
        <div className="meter-fill" style={{ width: `${pct}%`, background: color }} />
      </div>
    </div>
  )
}

function meterHeading(source: string | undefined, isLiveMode: boolean): string {
  if (source === 'sarvam-prism') return 'Live Sarvam Prism Meters'
  if (source === 'fallback-105b') return 'Fallback 105B Meters'
  if (source === 'fixture') return 'Simulated Meters (Fixture Mode)'
  if (source === 'abstain') return 'Meters Unavailable (Abstained)'
  return isLiveMode ? 'Live Sarvam Prism Meters' : 'Simulated Meters (Fixture Mode)'
}

export function RehearsalPanel({
  vendorType,
  targetRow,
  targetFlag,
  normalizedAmount,
  stale = false,
  lang,
  isLiveMode,
  focusSignal,
  onLangChange,
  onTelemetry,
}: Props) {
  const [messages, setMessages] = useState<RehearseMessage[]>([])
  const [meters, setMeters] = useState<RehearseMeters | null>(null)
  const [coachTip, setCoachTip] = useState<string>('')
  const [suggestions, setSuggestions] = useState<string[]>([])
  const [audioSrc, setAudioSrc] = useState<string | null>(null)
  const [input, setInput] = useState('')
  const [speechStage, setSpeechStage] = useState<'idle' | 'transcribing' | 'review'>('idle')
  const [loading, setLoading] = useState(Boolean(targetRow) && !stale)
  const [recording, setRecording] = useState(false)
  const [recordSecs, setRecordSecs] = useState(0)
  const [error, setError] = useState<string | null>(null)

  const [localClip,setLocalClip]=useState('')
  const [asking,setAsking]=useState(false)
  const turnRequest=useRef<AbortController | null>(null)
  const mounted=useRef(false)
  useEffect(()=>()=>{if(localClip) URL.revokeObjectURL(localClip)},[localClip])
  const recorderRef = useRef<MediaRecorder | null>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const chunksRef = useRef<Blob[]>([])
  const timerRef = useRef<number | null>(null)
  const inputRef = useRef<HTMLTextAreaElement | null>(null)
  const onTelemetryRef = useRef(onTelemetry)

  useEffect(() => {
    onTelemetryRef.current = onTelemetry
  }, [onTelemetry])

  // Focus input when user clicks "Rehearse ->" from the table
  useEffect(() => {
    if (focusSignal > 0) {
      const id = window.setTimeout(() => inputRef.current?.focus({ preventScroll: true }), 180)
      return () => window.clearTimeout(id)
    }
    return undefined
  }, [focusSignal])

  // Always clean up microphone stream & timers on unmount or navigation
  useEffect(() => {
    mounted.current=true
    return () => {
      mounted.current=false
      turnRequest.current?.abort()
      if (timerRef.current) window.clearInterval(timerRef.current)
      if (recorderRef.current && recorderRef.current.state !== 'inactive') {
        try {
          recorderRef.current.onstop = null
          recorderRef.current.stop()
        } catch {
          // ignore stop error during teardown
        }
      }
      streamRef.current?.getTracks().forEach((t) => t.stop())
      streamRef.current = null
    }
  }, [])

  const rowId = targetRow?.id ?? null
  const rowDesc = targetRow?.description ?? ''
  const rowAmount = normalizedAmount !== undefined ? normalizedAmount : (targetRow?.amount ?? null)
  const flagLabel = targetFlag?.label ?? 'vague_lump_sum'

  useEffect(() => {
    if (!rowId || stale) return
    const controller = new AbortController()
    let active = true

    startRehearsalApi(
      {
        vendor_type: vendorType,
        row_id: rowId,
        row_description: rowDesc,
        row_amount: rowAmount,
        flag_label: flagLabel,
        lang,
      },
      controller.signal,
    )
      .then((res) => {
        if (!active) return
        setMessages([{ role: 'vendor', text: res.vendor_reply }])
        setMeters(null)
        setCoachTip(res.coach_tip)
        setSuggestions(res.suggested_replies)
        setAudioSrc(res.audio_base64 && res.audio_mime ? `data:${res.audio_mime};base64,${res.audio_base64}` : null)
        setError(null)
        if (res.telemetry.length) onTelemetryRef.current(res.telemetry)
      })
      .catch((err: unknown) => {
        if (!active || (err instanceof DOMException && err.name === 'AbortError')) return
        setError(err instanceof Error ? err.message : 'Could not start rehearsal')
      })
      .finally(() => {
        if (active) setLoading(false)
      })

    return () => {
      active = false
      controller.abort()
    }
  }, [rowId, rowDesc, rowAmount, flagLabel, vendorType, lang, stale])

  async function hearOpening() {
    if (!rowId || stale || loading || messages.length !== 1 || !isLiveMode) return
    const controller = new AbortController()
    turnRequest.current = controller
    setLoading(true)
    setError(null)
    try {
      const res = await startRehearsalApi({
        vendor_type: vendorType, row_id: rowId, row_description: rowDesc,
        row_amount: rowAmount, flag_label: flagLabel, lang,
      }, controller.signal, true)
      if (controller.signal.aborted) return
      if (res.audio_base64 && res.audio_mime && res.vendor_reply === messages[0].text) {
        setAudioSrc(`data:${res.audio_mime};base64,${res.audio_base64}`)
      } else setError('Audio unavailable. You can still practise with the text.')
      if (res.telemetry.length) onTelemetryRef.current(res.telemetry)
    } catch (err) {
      if (!controller.signal.aborted) setError(err instanceof Error ? err.message : 'Audio unavailable.')
    } finally {
      if (!controller.signal.aborted) setLoading(false)
    }
  }

  async function sendTurn(text: string) {
    if (!targetRow || stale || !text.trim() || loading) return
    const cleaned = text.trim()
    const nextHistory: RehearseMessage[] = [...messages, { role: 'user', text: cleaned }]
    setMessages(nextHistory)
    setSpeechStage('idle')
    setInput('')
    setLoading(true)
    setError(null)

    try {
      const controller=new AbortController()
      turnRequest.current=controller
      const res = await sendRehearsalTurnApi({
        vendor_type: vendorType,
        row_id: targetRow.id,
        row_description: targetRow.description,
        row_amount: rowAmount,
        flag_label: flagLabel,
        lang,
        history: messages,
        user_text: cleaned,
      },controller.signal)
      if(!mounted.current)return
      setMessages([...nextHistory, { role: 'vendor', text: res.vendor_reply }])
      setMeters(res.meters)
      setCoachTip(res.coach_tip)
      setSuggestions(res.suggested_replies)
      setAudioSrc(res.audio_base64 && res.audio_mime ? `data:${res.audio_mime};base64,${res.audio_base64}` : null)
      if (res.telemetry.length) onTelemetryRef.current(res.telemetry)
    } catch (err: unknown) {
      if (!mounted.current) return
      setMessages(messages)
      setInput(cleaned)
      setError(err instanceof Error ? err.message : 'Turn failed')
    } finally {
      setLoading(false)
    }
  }

  async function toggleMic() {
    if (recording) {
      recorderRef.current?.stop()
      return
    }
    setError(null)

    if (!navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
      setError('Microphone recording is not supported in this browser — type or click a reply chip below.')
      return
    }
    try {
      setAsking(true)
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      if(!mounted.current){stream.getTracks().forEach(t=>t.stop());return}
      streamRef.current = stream
      const rec = new MediaRecorder(stream)
      chunksRef.current = []
      rec.ondataavailable = (e) => {
        if (e.data.size > 0) chunksRef.current.push(e.data)
      }
      rec.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop())
        streamRef.current = null
        if (timerRef.current) window.clearInterval(timerRef.current)
        setRecording(false)
        setRecordSecs(0)
        const blob = new Blob(chunksRef.current, { type: rec.mimeType || 'audio/webm' })
        if(!isLiveMode){
          if(blob.size)setLocalClip(URL.createObjectURL(blob))
          else setError('No audio captured. Try again or type your reply.')
          return
        }
        setSpeechStage('transcribing')
        setLoading(true)
        try {
          if (!mounted.current) return
          const controller=new AbortController()
          turnRequest.current=controller
          const tr = await transcribeAudioApi(blob,controller.signal)
          if (!mounted.current) return
          if (tr.telemetry.length) onTelemetryRef.current(tr.telemetry)
          if (tr.transcript.trim()) {
            setInput(previous => [previous.trim(), tr.transcript.trim()].filter(Boolean).join(' '))
            setSpeechStage('review')
            window.requestAnimationFrame(() => inputRef.current?.focus())
          } else {
            setSpeechStage('idle')
            setError('No speech detected — type your reply or tap a suggestion below.')
          }
        } catch (err: unknown) {
          setSpeechStage('idle')
          setError(err instanceof Error ? err.message : 'Transcription failed')
        } finally {
          setLoading(false)
        }
      }
      recorderRef.current = rec
      rec.start()
      setRecording(true)
      setRecordSecs(0)
      const started=performance.now()
      timerRef.current=window.setInterval(()=>{
        const seconds=Math.floor((performance.now()-started)/1000)
        setRecordSecs(seconds)
        if(seconds>=28 && rec.state==='recording')rec.stop()
      },250)
    } catch {
      streamRef.current?.getTracks().forEach(t=>t.stop())
      setError('Microphone unavailable. Type a reply or choose a suggestion.')
    } finally { if(mounted.current)setAsking(false) }
  }

  if (!targetRow) {
    return (
      <p className="card-sub">
        No eligible charge in this quote. <a href="#home">Choose a sample</a> or check the items.
      </p>
    )
  }

  const displayAmt = formatRupee(rowAmount)

  return (
    <div className={stale ? 'suspended-panel' : ''}>
      {stale && (
        <div className="banner amber" style={{ marginBottom: 12 }}>
          Rehearsal is paused until the latest amounts are checked.
        </div>
      )}
      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 10, flexWrap: 'wrap', marginBottom: 12 }}>
        <div>
          <strong style={{ fontSize: '0.92rem' }}>
            Rehearsing pushback on “{targetRow.description}”
            {displayAmt ? ` (${displayAmt})` : ''}
          </strong>
          <div className="card-sub">

            {isLiveMode
              ? 'Listening or sending a reply uses Sarvam credits. Leave out personal details.'
              : 'Simulated vendor. Listen back locally, then type your answer for feedback.'}
          </div>
        </div>
        <div className="mode-tabs">
          <button
            type="button"
            className={`mode-tab ${lang === 'hi-IN' ? 'active' : ''}`}
            onClick={() => onLangChange('hi-IN')}
          >
            हिंदी {isLiveMode ? '(Bulbul)' : ''}
          </button>
          <button
            type="button"
            className={`mode-tab ${lang === 'en-IN' ? 'active' : ''}`}
            onClick={() => onLangChange('en-IN')}
          >
            English (IN)
          </button>
        </div>
      </div>

      {error && <div className="banner amber">{error}</div>}

      <div className="rehearse-layout">
        <div>
          <div className="chat-box">
            {messages.map((m, i) => (
              <div key={i} className={`bubble ${m.role}`}>
                <div className="bubble-role">{m.role === 'user' ? 'You'
                  : vendorType === 'hospital' ? 'Billing desk'
                  : vendorType === 'import' || vendorType === 'export' ? 'Freight agent'
                  : `${vendorType} vendor`}</div>
                <div>{m.text}</div>
              </div>
            ))}
            {loading && <div className="card-sub" role="status">{speechStage === 'transcribing' ? 'Transcribing your reply…' : 'Vendor is responding…'}</div>}
          </div>

          {isLiveMode && !audioSrc && messages.length === 1 && (
            <button type="button" className="text-action" disabled={asking || recording || loading || stale}
              onClick={() => void hearOpening()}>Hear opening line</button>
          )}
          {audioSrc && (
            <div style={{ marginBottom: 10 }}>
              <audio controls autoPlay src={audioSrc} style={{ width: '100%', height: 34 }} />
            </div>
          )}

          {suggestions.length > 0 && (
            <div className="chip-row">
              {suggestions.map((s, idx) => (
                <button
                  key={idx}
                  type="button"
                  className="reply-chip"
                  disabled={asking || recording || loading || stale}
                  onClick={() => void sendTurn(s)}
                >
                  Try: {s}
                </button>
              ))}
            </div>
          )}

          {localClip && <audio controls src={localClip} aria-label="Your practice recording" />}
          <form
            className="rehearse-form"
            onSubmit={(e) => {
              e.preventDefault()
              void sendTurn(input)
            }}
          >
            <label htmlFor="rehearse-reply-input" className="rehearse-label">
              {lang === 'hi-IN' ? 'अपना जवाब (Your reply)' : 'Your polite pushback reply'}
            </label>
            <div className="rehearse-input-row">
              <button
                type="button"
                className={`btn ${recording ? 'btn-primary' : ''}`}
                onClick={() => void toggleMic()}
                disabled={asking || ((loading || stale) && !recording)}
                title={
                  isLiveMode
                    ? 'Push-to-talk (auto-stops at 28s for Saaras v4 REST)'
                    : 'Record a local practice clip'
                }
              >
                {recording ? `Stop (${recordSecs}s / 28s)` : asking?'Allow microphone…':'Record voice'}
              </button>
              <textarea
                rows={speechStage === 'review' ? 4 : 2}
                id="rehearse-reply-input"
                ref={inputRef}
                value={input}
                placeholder={lang === 'hi-IN' ? 'अपना जवाब लिखें या बोलें…' : 'Type or speak your pushback…'}
                onChange={(e) => setInput(e.target.value)}
                onKeyDown={e => {
                  if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing && speechStage !== 'review') {
                    e.preventDefault()
                    e.currentTarget.form?.requestSubmit()
                  }
                }}
                disabled={asking || recording || loading || stale}
              />
              <button type="submit" className="btn btn-primary" disabled={asking || recording || loading || stale || !input.trim()}>
                Send
              </button>
            </div>
            {speechStage === 'review' && <span className="card-sub" role="status">
              {lang === 'hi-IN' ? 'भेजने से पहले रकम और सामान का नाम जाँच लें।' : 'Check the amount and item name before sending.'}
            </span>}
          </form>
        </div>

        <div className="meter-card">
          <div className="section-label" style={{ marginTop: 0 }}>
            {meterHeading(meters?.source, isLiveMode)}
          </div>
          {meters?.source === 'abstain' ? <p>Couldn’t assess this turn. Try asking for a written breakdown.</p> : meters ? (
            <>
              <MeterBar label="Anchor Held" value={meters.anchor_held} />
              <MeterBar label="Politeness Kept" value={meters.politeness_kept} />
              <MeterBar label="Spec / Bill Requested" value={meters.spec_requested} />
              {meters.amount_grounding != null && <MeterBar label="Amount accuracy" value={meters.amount_grounding} />}
              {meters.escalation_risk != null && <MeterBar label="Escalation risk" value={meters.escalation_risk} risk />}
              {meters.prior_vendor_commitment != null &&
                <MeterBar label="Previous vendor promise" value={meters.prior_vendor_commitment} />}
              {meters.source === 'sarvam-prism' && <p className="card-sub">Practice feedback only. Verify any change on a written bill.</p>}
              <div style={{ marginTop: 10, display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                <span className="card-sub">Vendor posture:</span>
                <span
                  className={`badge ${
                    meters.outcome === 'conceding'
                      ? 'green'
                      : meters.outcome === 'defensive'
                        ? 'red'
                        : 'amber'
                  }`}
                >
                  {meters.outcome.replace(/_/g, ' ')}
                </span>
              </div>
              <div className="card-sub" style={{ marginTop: 6 }}>
                Source: {meters.source}
              </div>
            </>
          ) : (
            <p className="card-sub">
              Reply once to see {isLiveMode ? 'Prism' : 'simulated'} feedback.
            </p>
          )}
          {coachTip && (
            <div style={{ marginTop: 12, paddingTop: 10, borderTop: '1px solid var(--border)', fontSize: '0.8rem' }}>
              <strong>Coach:</strong> {coachTip}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
