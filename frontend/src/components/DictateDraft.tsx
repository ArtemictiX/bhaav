import { useEffect, useRef, useState } from 'react'
import { dictateItemsApi } from '../api'
import type { LineItem, TelemetryEvent } from '../types'
import { normalizeNumericInput } from '../utils/money'

type Row = { description: string; amount: string }
type Draft = Row & { selected: boolean; original: string }
type Props = {
  items: LineItem[]
  live: boolean
  onConfirm: (rows: Row[]) => void
  onTelemetry?: (events: TelemetryEvent[]) => void
}

function amountOf(text: string) {
  const result = normalizeNumericInput(text)
  return !result.error && result.value && /^\d{1,9}(\.\d{1,2})?$/.test(result.value) ? result.value : ''
}

function descKey(description: string) {
  return description.normalize().trim().toLowerCase().replace(/[^\p{L}\p{M}\p{N}]+/gu, ' ').trim()
}

function signature(description: string, amount: string) {
  return JSON.stringify([descKey(description),
    amountOf(amount).replace(/^0+(?=\d)/, '').replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '')])
}

export function DictateDraft(props: Props) {
  const [open, setOpen] = useState(false)
  return <details className="dictate-box" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>Dictate line items (Sarvam Dictate)</summary>
    {open && <Entry {...props} />}
  </details>
}

function Entry({ items, live, onConfirm, onTelemetry }: Props) {
  const [text, setText] = useState('')
  const [draft, setDraft] = useState<Draft[]>([])
  const [note, setNote] = useState('')
  const [phase, setPhase] = useState<'idle'|'permission'|'recording'|'parsing'>('idle')
  const [clip, setClip] = useState<Blob>()
  const pending = useRef<AbortController | null>(null)
  const stop = useRef<() => void>(() => {})
  const existing = new Set(items.map(r => signature(r.description, r.amount ?? '')))
  const names = new Set(items.map(r => descKey(r.description)).filter(Boolean))
  const seen = new Set(existing)
  const checked = draft.map(r => {
    const key = signature(r.description, r.amount)
    const duplicate = seen.has(key)
    const nameKey = descKey(r.description)
    const partialDuplicate = !duplicate && !!nameKey && names.has(nameKey)
    if (r.selected) { seen.add(key); names.add(nameKey) }
    return { ...r, duplicate, partialDuplicate, valid: !!r.description.trim() && !!amountOf(r.amount) }
  })
  const chosen = checked.filter(r => r.selected)
  const busy = phase !== 'idle'

  useEffect(() => () => pending.current?.abort(), [])
  function clear() {
    pending.current?.abort()
    setPhase('idle')
    setDraft([])
    setNote('')
    setClip(undefined)
  }

  async function parse() {
    const controller = new AbortController()
    pending.current = controller
    setPhase('parsing')
    setNote('')
    try {
      const result = await dictateItemsApi(clip ? { file: clip } : { sampleText: text }, controller.signal)
      if (controller.signal.aborted) return
      setClip(undefined)
      if (result.telemetry.length) onTelemetry?.(result.telemetry)
      if (clip) setText(result.cleaned_text || result.transcript || '')
      if (!result.items.length) return setNote('No items found. Try typing one charge per line.')
      const used = new Set(items.map(r => descKey(r.description)))
      setDraft(result.items.map(item => {
        const amount = item.amount ?? ''
        const key = descKey(item.description)
        const selected = !item.needs_review && !!amountOf(amount) && !used.has(key)
        if (selected) used.add(key)
        return { description: item.description, amount, selected, original: item.raw_clause }
      }))
      if (result.degraded) setNote('Transcription was incomplete. Check each line against the bill.')
    } catch {
      if (!controller.signal.aborted) setNote('Could not prepare the draft. Check your connection or enter items manually.')
    } finally {
      if (!controller.signal.aborted) setPhase('idle')
    }
  }

  async function record() {
    clear()
    const controller = new AbortController()
    pending.current = controller
    const { signal } = controller
    setPhase('permission')
    let release = () => {}
    function failed() {
      release()
      if (signal.aborted) return
      setNote('Recording unavailable. Check microphone access or type your items.')
      setPhase('idle')
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      let timer: number
      release = () => {
        clearTimeout(timer)
        stream.getTracks().forEach(t => t.stop())
      }
      if (signal.aborted) return release()
      const recorder = new MediaRecorder(stream)
      const chunks: Blob[] = []
      stop.current = () => {
        if (recorder.state === 'recording') recorder.stop()
        release()
      }
      signal.addEventListener('abort', stop.current, { once: true })
      recorder.ondataavailable = e => { if (e.data.size && !signal.aborted) chunks.push(e.data) }
      recorder.onerror = () => { recorder.onstop = null; failed() }
      recorder.onstop = () => {
        release()
        signal.removeEventListener('abort', stop.current)
        stop.current = () => {}
        if (signal.aborted) return
        if (!chunks.length) return failed()
        setClip(new Blob(chunks, { type: recorder.mimeType || 'audio/webm' }))
        setPhase('idle')
      }
      recorder.start()
      setPhase('recording')
      timer = window.setTimeout(stop.current, 25000)
    } catch { failed() }
  }

  function edit(index: number, patch: Partial<Draft>) {
    setDraft(rows => rows.map((r,i) => i === index ? { ...r, ...patch } : r))
  }

  return <div className="bill-entry">
    {!clip && !draft.length && <>
      <p>Type or paste up to 20 charges, one per line. Use digits for prices and leave out personal details. Only confirmed rows change the bill.</p>
      <label>Bill items
        <textarea maxLength={600} rows={3} value={text} disabled={busy}
          placeholder="Wiring 1,700 aur visit fee 300"
          onChange={e => { clear(); setText(e.target.value) }} />
      </label>
      {!text && !busy && <div className="tools">Try an example
        {['Wiring 1,700 aur visit fee 300', 'सामान १३०० और मज़दूरी ७००', 'பொருட்கள் 1500 மற்றும் கூலி 500'].map((sample,i) =>
          <button className="btn" type="button" key={sample} onClick={() => { clear(); setText(sample) }}>
            {['Hinglish','हिन्दी','தமிழ்'][i]}
          </button>)}
      </div>}
    </>}
    {clip && <p>Recording ready. Transcription replaces any typed draft.</p>}
    <div className="tools">
      {!busy && !draft.length && (text.trim() || clip) && <button type="button" className="btn" onClick={parse}>
        {clip ? 'Send to Sarvam for transcription' : 'Preview items'}
      </button>}
      {live && !busy && !clip && !draft.length && <button type="button" className="btn" onClick={record}>Record up to 25 seconds</button>}
      {phase === 'recording' && <button type="button" className="btn" onClick={() => stop.current()}>Stop recording</button>}
      {(clip || busy || !!draft.length) && <button type="button" className="btn" onClick={clear}>{clip ? 'Discard recording' : draft.length ? 'Edit original text' : 'Cancel'}</button>}
    </div>
    <div role="status">{phase === 'parsing' ? 'Preparing draft…' : phase === 'permission' ? 'Waiting for microphone…' : note}</div>
    {!!draft.length && <>
      {checked.map((r,i) => <fieldset key={i}>
        <legend>Item {i + 1}</legend>
        <small dir="auto">{r.original}</small>
        <label>Description<input value={r.description} onChange={e => edit(i, { description: e.target.value, selected: false })} /></label>
        <label>Amount (₹)<input inputMode="decimal" value={r.amount} onChange={e => edit(i, { amount: e.target.value, selected: false })} /></label>
        {r.duplicate && <p>Possible duplicate. Include only if charged separately.</p>}
        {r.partialDuplicate && <p>Same name, different amount. Check both charges before including this one.</p>}
        {!r.valid && <p>Check the description and amount. Enter credits separately in the ledger.</p>}
        <label><input type="checkbox" disabled={!r.valid} checked={r.selected} onChange={e => edit(i,{selected:e.target.checked})}/> Include item {i+1}</label>
      </fieldset>)}
      <p role="status">{chosen.length} selected, {draft.length - chosen.length} skipped</p>
      <button type="button" className="btn btn-primary" disabled={!chosen.length || chosen.some(r => !r.valid)}
        onClick={() => {
          onConfirm(chosen.map(r => ({ description: r.description.trim(), amount: amountOf(r.amount) })))
          clear()
          setText('')
          setNote('Added to ledger. Check updated totals below or use Undo above.')
        }}>
        Confirm and add {chosen.length} {chosen.length === 1 ? 'item' : 'items'}
      </button>
    </>}
  </div>
}
