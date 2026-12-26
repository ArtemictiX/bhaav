import { useEffect, useRef, useState } from 'react'
import { serviceNoteApi, type ServiceNote } from '../api'
import { money } from '../navigation'
import { normalizeNumericInput } from '../utils/money'
import type { Quote } from '../types'
import './ServicePlan.css'

export interface SavedEstimate {
  quote: Quote
  limit: string
  readyBy: string
  note: ServiceNote
  synthetic: boolean
}

export function CopyNote({ text }: { text: string }) {
  const [status, setStatus] = useState('')
  const ref = useRef<HTMLTextAreaElement>(null)
  async function copy() {
    try {
      await navigator.clipboard.writeText(text)
      setStatus('Copied. Nothing was sent.')
    } catch {
      ref.current?.select()
      setStatus('Select the text and copy it manually.')
    }
  }
  return <div className="service-copy">
    <textarea readOnly aria-label="Message for billing" ref={ref} value={text} rows={5} />
    <button className="text-action" onClick={copy}>Copy message</button>
    <small role="status">{status}</small>
  </div>
}

export function ServicePlan({ quote, synthetic, save, previous }: {
  quote: Quote
  synthetic: boolean
  save: (snapshot: SavedEstimate | undefined) => void
  previous?: SavedEstimate
}) {
  const [extra, setExtra] = useState('0')
  const [readyBy, setReady] = useState('')
  const [preview, setPreview] = useState<SavedEstimate>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const request = useRef<AbortController | null>(null)
  const incomplete = quote.line_items.some(row => !row.readable || row.amount === null || !row.description.trim())
    || quote.tax_lines.some(tax => tax.amount === null)
  useEffect(() => () => request.current?.abort(), [])

  function clear() {
    request.current?.abort()
    setBusy(false)
    setError('')
    setPreview(undefined)
  }

  async function prepare() {
    clear()
    const limit = normalizeNumericInput(extra)
    if (!limit.value || limit.error || !/^\d{1,9}(\.\d{1,2})?$/.test(limit.value)) {
      setError('Enter zero or a positive amount with up to two decimal places.')
      return
    }
    const controller = new AbortController()
    request.current = controller
    setBusy(true)
    try {
      const note = await serviceNoteApi(quote, limit.value, readyBy, controller.signal)
      if (!controller.signal.aborted) setPreview({ quote, limit: limit.value, readyBy, note, synthetic })
    } catch (e) {
      if (!controller.signal.aborted) setError(e instanceof Error ? e.message : 'Please check the estimate.')
    } finally { if (!controller.signal.aborted) setBusy(false) }
  }

  return <details className="notes service-plan">
    <summary>Before work starts</summary>
    {incomplete ? <>
      <p>Some items are incomplete. Ask for a written estimate first, then <a href="#items">fill in the missing details</a>.</p>
      <CopyNote text="Before I decide, could you list the work, what is optional, and the total including any visit fees and taxes? When will it be ready? Please give billing and me the same estimate and check with me before adding anything."/>
    </> : <>
    <p>Ask the service team and billing desk to agree on the work, price and timing. New work always needs a separate check.</p>
    <form onSubmit={e => { e.preventDefault(); void prepare() }}>
      <label>Extra cost before a call (₹)
        <input inputMode="decimal" value={extra} onChange={e => { clear(); setExtra(e.target.value) }} />
        <small>Use zero to check every increase.</small>
      </label>
      <label>Ready by (optional)
        <input type="time" value={readyBy} onChange={e => { clear(); setReady(e.target.value) }}/>
        <small>On the day of service.</small>
      </label>
      <button type="submit" className="btn" disabled={busy}>{busy ? 'Checking…' : 'Prepare request'}</button>
    </form>
    {error && <p className="banner amber" role="alert">{error}</p>}
    {preview && <>
      <p>Estimated {money(preview.note.baseline)}. Ask before exceeding <strong>{money(preview.note.ceiling)}</strong>.</p>
      <CopyNote key={preview.note.message} text={preview.note.message}/>
      {preview !== previous && <button className="btn btn-primary" onClick={() => save(preview)}>
        {previous ? 'Replace saved estimate' : 'Keep for comparison'}
      </button>}
    </>}
    </>}
    {previous && <p role="status">{previous.synthetic ? 'Synthetic estimate' : 'Estimate'} of {money(previous.note.baseline)} kept in this tab until reload. <a href="#compare">Compare bills</a>{' '}
      <small>Forgetting or replacing this estimate resets any comparison using it.</small>
      <button className="text-action" onClick={() => save(undefined)}>Forget estimate</button>
    </p>}
  </details>
}
