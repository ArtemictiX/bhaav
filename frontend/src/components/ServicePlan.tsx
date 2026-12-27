import { useEffect, useRef, useState } from 'react'
import { previewBudget, serviceNoteApi, type BudgetPreview, type ServiceNote } from '../api'
import { money } from '../navigation'
import { normalizeNumericInput } from '../utils/money'
import { SUPPORTED_LANGUAGES, type Quote, type SpeechLangCode } from '../types'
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

// Local templates keep personal goals out of translation requests and vendor drafts.
const goalText: Record<SpeechLangCode, (gap: string, monthly: string, months: string) => string> = {
  'en-IN': (g,m,n) => `You need ${g} more. Set aside ${m} per month for ${n} months.`,
  'hi-IN': (g,m,n) => `अभी ${g} और चाहिए। ${n} महीने तक हर महीने ${m} अलग रखें।`,
  'bn-IN': (g,m,n) => `আরও ${g} দরকার। ${n} মাস ধরে প্রতি মাসে ${m} আলাদা করে রাখুন।`,
  'ta-IN': (g,m,n) => `இன்னும் ${g} தேவை. ${n} மாதங்களுக்கு ஒவ்வொரு மாதமும் ${m} ஒதுக்கி வையுங்கள்.`,
  'te-IN': (g,m,n) => `ఇంకా ${g} కావాలి. ${n} నెలల పాటు ప్రతి నెలా ${m} పక్కన పెట్టండి.`,
  'mr-IN': (g,m,n) => `आणखी ${g} हवे आहेत. ${n} महिने दर महिन्याला ${m} बाजूला ठेवा.`,
  'gu-IN': (g,m,n) => `હજુ ${g} જોઈએ છે. ${n} મહિના સુધી દર મહિને ${m} અલગ રાખો.`,
  'kn-IN': (g,m,n) => `ಇನ್ನೂ ${g} ಬೇಕು. ${n} ತಿಂಗಳವರೆಗೆ ಪ್ರತಿ ತಿಂಗಳು ${m} ತೆಗೆದಿಡಿ.`,
  'ml-IN': (g,m,n) => `ഇനിയും ${g} വേണം. ${n} മാസം ഓരോ മാസവും ${m} മാറ്റിവയ്ക്കുക.`,
  'pa-IN': (g,m,n) => `ਹੋਰ ${g} ਦੀ ਲੋੜ ਹੈ। ${n} ਮਹੀਨਿਆਂ ਲਈ ਹਰ ਮਹੀਨੇ ${m} ਵੱਖਰੇ ਰੱਖੋ।`,
  'od-IN': (g,m,n) => `ଆଉ ${g} ଦରକାର। ${n} ମାସ ପାଇଁ ପ୍ରତି ମାସରେ ${m} ଅଲଗା ରଖନ୍ତୁ।`,
}

function BudgetCheck({ quote, sector }: {quote: Quote, sector: string}) {
  const [language, setLanguage] = useState<SpeechLangCode>('en-IN')
  const [target, setTarget] = useState('')
  const [reserve, setReserve] = useState('')
  const [chosen, setChosen] = useState<string[]>([])
  const [plan, setPlan] = useState<BudgetPreview>()
  const [period, setPeriod] = useState<'monthly_3'|'monthly_6'|'monthly_12'>('monthly_3')
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const pending = useRef<AbortController | null>(null)
  useEffect(() => () => pending.current?.abort(), [])
  const allowSelection = !['hospital','lab','pharmacy','landlord'].includes(sector)
    && !quote.line_items.some(r => r.item_type === 'discount')
    && !/[1-9]/.test(quote.discount ?? '')
  function reset() {
    pending.current?.abort()
    setPlan(undefined)
    setBusy(false)
    setError('')
  }
  async function calculate() {
    reset()
    const input = normalizeNumericInput(target)
    if (input.error || !input.value || !/^\d{1,9}(\.\d{1,2})?$/.test(input.value)) {
      setError('Enter your budget in rupees with up to two decimal places.')
      return
    }
    let reserveVal = ''
    if (reserve.trim()) {
      const rIn = normalizeNumericInput(reserve)
      if (rIn.error || !rIn.value || !/^\d{1,9}(\.\d{1,2})?$/.test(rIn.value)) {
        setError('Enter zero or a positive reserve in rupees with up to two decimal places.')
        return
      }
      reserveVal = rIn.value
    }
    const controller = new AbortController()
    pending.current = controller
    setBusy(true)
    try {
      const result = await previewBudget(quote, input.value, chosen, controller.signal, reserveVal || undefined)
      if (!controller.signal.aborted) setPlan(result)
    } catch (e) {
      if (!controller.signal.aborted) setError(e instanceof Error ? e.message : 'Check the estimate and try again.')
    } finally { if (!controller.signal.aborted) setBusy(false) }
  }
  return <details className="budget-check">
    <summary>Check against my budget</summary>
    <form onSubmit={e => { e.preventDefault(); void calculate() }}>
      <label>My budget (₹)
        <input inputMode="decimal" value={target} onChange={e => { reset(); setTarget(e.target.value) }}/>
        <small>BHAAV checks this amount on its server. It stays out of the message and AI requests.</small>
      </label>
      <label>Keep aside / reserve (₹, optional)
        <input inputMode="decimal" placeholder="0" value={reserve} onChange={e => { reset(); setReserve(e.target.value) }}/>
        <small>Optional safety buffer left untouched. Stays out of AI and vendor messages.</small>
      </label>
      {allowSelection && <fieldset>
        <legend>Which charges would you like to ask about?</legend>
        {quote.line_items.map((row, i) => row.readable && row.item_type !== 'tax' && row.item_type !== 'discount'
          && !row.amount?.trim().startsWith('-') && /[1-9]/.test(row.amount ?? '') &&
          <label key={row.id}><input type="checkbox" checked={chosen.includes(row.id)}
            onChange={e => { reset(); setChosen(e.target.checked ? [...chosen, row.id] : chosen.filter(x => x !== row.id)) }}/>
            <span>{i+1}. {row.description}</span><strong>{money(row.amount)}</strong>
          </label>)}
      </fieldset>}
      <button className="btn" disabled={busy}>{busy ? 'Checking…' : 'Check budget'}</button>
    </form>
    {error && <p className="banner amber" role="alert">{error}</p>}
    {plan && <>
      <div role="status">
        {plan.reserve && /[1-9]/.test(plan.reserve) && plan.spendable && (
          <p>{!/[1-9]/.test(plan.spendable) && plan.funding_gap && plan.funding_gap !== plan.baseline
            ? <>Your reserve of {money(plan.reserve)} exceeds your budget. You have <strong>{money(plan.spendable)}</strong> available for this bill.</>
            : <>Spendable cap <strong>{money(plan.spendable)}</strong> (keeping {money(plan.reserve)} aside).</>}</p>
        )}
        <p>Estimate {money(plan.baseline)}{chosen.length > 0 && <> less {money(plan.selected)} in selected charges</>}.{' '}
          <strong>{money(plan.projected)}</strong> is {/[1-9]/.test(plan.shortfall)
            ? money(plan.shortfall) + ' over budget' : /[1-9]/.test(plan.headroom)
              ? money(plan.headroom) + ' under budget' : 'exactly on budget'}.</p>
        {chosen.length > 0 && <p>This assumes the selected work is optional and other charges and taxes stay the same. Ask for a revised quote before deciding.</p>}
      </div>
      {plan.funding_gap && /[1-9]/.test(plan.funding_gap) && plan[period] &&
        !['hospital','lab','pharmacy','landlord'].includes(sector) &&
        <details className="bill-goal">
          <summary>Plan for the full quote</summary>
          <p>If the work can wait, plan for every charge and keep your reserve intact. Recheck the price before booking.</p>
          <label>Time to set money aside
            <select value={period} onChange={e => setPeriod(e.target.value as typeof period)}>
              <option value="monthly_3">3 months</option>
              <option value="monthly_6">6 months</option>
              <option value="monthly_12">12 months</option>
            </select>
          </label>
          <label>Plan language
            <select value={language} onChange={e => setLanguage(e.target.value as SpeechLangCode)}>
              {SUPPORTED_LANGUAGES.map(l => <option key={l.code} value={l.code}>{l.native}</option>)}
            </select>
          </label>
          <p role="status" lang={language}>{goalText[language](money(plan.funding_gap), money(plan[period]), period.split('_')[1])}</p>
        </details>}
      <CopyNote key={plan.message} text={plan.message}/>
    </>}
  </details>
}

interface PlanProps {
  budgetEnabled: boolean
  sector: string
  quote: Quote
  synthetic: boolean
  save: (snapshot: SavedEstimate | undefined) => void
  previous?: SavedEstimate
}

export function ServicePlan(props: PlanProps) {
  // Keep the disclosure open, but never reuse a cancelled request or draft
  // when the user edits an estimate and then restores its old values.
  return <details className="notes service-plan">
    <summary>Before work starts</summary>
    <PlanForm key={JSON.stringify(props.quote)} {...props}/>
  </details>
}

function PlanForm({ quote, synthetic, save, previous, budgetEnabled, sector }: PlanProps) {
  const [extra, setExtra] = useState('0')
  const [readyBy, setReady] = useState('')
  const [preview, setPreview] = useState<SavedEstimate>()
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const request = useRef<AbortController | null>(null)
  const pendingSource = quote.ocr_review === 'pending'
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

  return <>
    {pendingSource ? <>
      <p>Confirm all pages, amounts and credits against the original in <a href="#items">Items</a> before planning a budget or setting a spending limit.</p>
    </> : incomplete ? <>
      <p>Some items are incomplete. Ask for a written estimate first, then <a href="#items">fill in the missing details</a>.</p>
      <CopyNote text="Before I decide, could you list the work, what is optional, and the total including any visit fees and taxes? When will it be ready? Please give billing and me the same estimate and check with me before adding anything."/>
    </> : <>
    {budgetEnabled && <BudgetCheck quote={quote} sector={sector}/>}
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
  </>
}
