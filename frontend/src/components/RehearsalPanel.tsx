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

function MeterBar({ label, value }: { label: string; value: number }) {
  const pct = Math.round(Math.max(0, Math.min(1, value)) * 100)
  const color = pct >= 70 ? 'var(--green)' : pct >= 45 ? 'var(--amber)' : 'var(--red)'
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
  const [loading, setLoading] = useState(Boolean(targetRow) && !stale)
  const [recording, setRecording] = useState(false)
  const [recordSecs, setRecordSecs] = useState(0)
  const [error, setError] = useState<string | null>(null)

  const recorderRef = useRef<MediaRecorder | null>(null)
  const streamRef = useRef<MediaStream | null>(null)
  const chunksRef = useRef<Blob[]>([])
  const timerRef = useRef<number | null>(null)
  const inputRef = useRef<HTMLInputElement | null>(null)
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
    return () => {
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

  async function sendTurn(text: string) {
    if (!targetRow || stale || !text.trim() || loading) return
    const cleaned = text.trim()
    const nextHistory: RehearseMessage[] = [...messages, { role: 'user', text: cleaned }]
    setMessages(nextHistory)
    setInput('')
    setLoading(true)
    setError(null)

    try {
      const res = await sendRehearsalTurnApi({
        vendor_type: vendorType,
        row_id: targetRow.id,
        row_description: targetRow.description,
        row_amount: rowAmount,
        flag_label: flagLabel,
        lang,
        history: messages,
        user_text: cleaned,
      })
      setMessages([...nextHistory, { role: 'vendor', text: res.vendor_reply }])
      setMeters(res.meters)
      setCoachTip(res.coach_tip)
      setSuggestions(res.suggested_replies)
      setAudioSrc(res.audio_base64 && res.audio_mime ? `data:${res.audio_mime};base64,${res.audio_base64}` : null)
      if (res.telemetry.length) onTelemetryRef.current(res.telemetry)
    } catch (err: unknown) {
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
    if (!isLiveMode) {
      setError('Live Saaras v4 mic transcription is available in Live Sarvam mode — type your reply or tap a suggestion below.')
      return
    }
    if (!navigator.mediaDevices?.getUserMedia) {
      setError('Microphone recording is not supported in this browser — type or click a reply chip below.')
      return
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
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
        setLoading(true)
        try {
          const tr = await transcribeAudioApi(blob)
          if (tr.telemetry.length) onTelemetryRef.current(tr.telemetry)
          if (tr.transcript.trim()) {
            await sendTurn(tr.transcript)
          } else {
            setError('No speech detected — type your reply or tap a suggestion below.')
          }
        } catch (err: unknown) {
          setError(err instanceof Error ? err.message : 'Transcription failed')
        } finally {
          setLoading(false)
        }
      }
      recorderRef.current = rec
      rec.start()
      setRecording(true)
      setRecordSecs(0)
      timerRef.current = window.setInterval(() => {
        setRecordSecs((s) => {
          if (s + 1 >= 28) {
            rec.stop()
            return 28
          }
          return s + 1
        })
      }, 1000)
    } catch {
      setError('Microphone permission denied — type your reply or tap a quick suggestion below.')
    }
  }

  if (!targetRow) {
    return (
      <p className="card-sub">
        Click <strong>Rehearse</strong> on any flagged row in the ledger above to practice pushing back on that charge. Rows marked clear or abstained after edits are excluded from rehearsal.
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
            Practice at home before calling —{' '}
            {isLiveMode
              ? 'Sarvam Prism steers the vendor response from your tone & specificity.'
              : 'Fixture Demo uses simulated vendor responses & meters until Live Sarvam mode is enabled.'}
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
                <div className="bubble-role">{m.role === 'vendor' ? `${vendorType} vendor` : 'You'}</div>
                <div>{m.text}</div>
              </div>
            ))}
            {loading && <div className="card-sub">Vendor is responding…</div>}
          </div>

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
                  disabled={loading || stale}
                  onClick={() => void sendTurn(s)}
                >
                  Try: {s}
                </button>
              ))}
            </div>
          )}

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
                disabled={loading || stale}
                title={
                  isLiveMode
                    ? 'Push-to-talk (auto-stops at 28s for Saaras v4 REST)'
                    : 'Voice mic requires Live Sarvam mode'
                }
              >
                {recording ? `Stop (${recordSecs}s / 28s)` : 'Mic (≤28s)'}
              </button>
              <input
                id="rehearse-reply-input"
                ref={inputRef}
                value={input}
                placeholder={lang === 'hi-IN' ? 'अपना जवाब लिखें या बोलें…' : 'Type or speak your pushback…'}
                onChange={(e) => setInput(e.target.value)}
                disabled={loading || stale}
              />
              <button type="submit" className="btn btn-primary" disabled={loading || stale || !input.trim()}>
                Send
              </button>
            </div>
          </form>
        </div>

        <div className="meter-card">
          <div className="section-label" style={{ marginTop: 0 }}>
            {meterHeading(meters?.source, isLiveMode)}
          </div>
          {meters ? (
            <>
              <MeterBar label="Anchor Held" value={meters.anchor_held} />
              <MeterBar label="Politeness Kept" value={meters.politeness_kept} />
              <MeterBar label="Spec / Bill Requested" value={meters.spec_requested} />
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
              Reply once to see {isLiveMode ? 'calibrated Prism' : 'simulated'} Anchor, Politeness, and Spec meters.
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
