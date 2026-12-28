import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import { checkReceipt } from '../api'
import { money } from '../navigation'
import type { DiffFinding, Quote } from '../types'
import { normalizeNumericInput, toPaise, validateAndNormalizeQuote } from '../utils/money'
import { EditableLineItemTable } from './EditableLineItemTable'
import { CopyNote } from './ServicePlan'
import './ReceiptCheck.css'
import { ShiftBars } from './VisualEvidence'
const LinkReceipt = lazy(()=>import('./OutcomeTracker').then(m=>({default:m.LinkReceipt})))

export function LineEvidence({ finding, estimate, invoice, blocked }: {
  finding: DiffFinding; estimate: Quote; invoice: Quote; blocked: boolean
}) {
  const [answer, setAnswer] = useState('')
  const sides = [
    { title: 'Estimate', rows: estimate.line_items, id: finding.estimate_row_id },
    { title: 'Final bill', rows: invoice.line_items, id: finding.final_row_id },
  ]
  if (!sides.some(s => s.id != null)) return null
  const line = invoice.line_items.findIndex(r => r.id === finding.final_row_id)
  const question = [
    '',
    'Please send the agreed breakdown and confirm it replaces any earlier charge for this work.',
    'I have no record of approving this change. Could you share the approval or send a corrected bill?',
    'Could you check with the service team and tell me what changed, when and who approved it?',
  ][Number(answer)]
  return <div className="line-evidence">
    <dl>{sides.map(({ title, rows, id }) => {
      const index = rows.findIndex(r => r.id === id)
      const row = rows[index]
      return <div key={title}>
        <dt>{title}{row && ' line ' + (index + 1)}</dt>
        <dd>{row ? <>{row.description}<br/>
          {row.quantity && <>Qty {row.quantity} {row.unit} </>}
          <strong>{money(normalizeNumericInput(row.amount).value)}</strong></> : 'No matched line'}</dd>
      </div>
    })}</dl>
    {!blocked && line >= 0 && ['PRICE_CREEP', 'QTY_INCREASE', 'UNAPPROVED_NEW_ITEM'].includes(finding.code) &&
      <><label className="topic">Did you approve this change?
        <select value={answer} onChange={e => setAnswer(e.target.value)}>
          <option value="">Choose an answer</option><option value="1">Yes</option>
          <option value="2">No</option><option value="3">I’m unsure</option>
        </select>
      </label>
      {question && <CopyNote key={answer} text={'About final bill line ' + (line + 1) + ' (' +
        money(finding.final_amount) + '). ' + question} />}</>}
  </div>
}

export function ReceiptCheck({ invoice, demo, visit }: { invoice: Quote; demo: boolean; visit: boolean }) {
  const [open, setOpen] = useState(false)
  return <details id="corrected-receipt" className="notes receipt-check" onToggle={e => setOpen(e.currentTarget.open)}>
    <summary>Check a corrected receipt</summary>
    {open && <ReceiptForm key={JSON.stringify([invoice, demo, visit])} invoice={invoice} demo={demo} visit={visit} />}
  </details>
}

function ReceiptForm({ invoice, demo, visit }: { invoice: Quote; demo: boolean; visit: boolean }) {
  const [receipt, setReceipt] = useState<Quote>(() => ({
    ...invoice, document_type: 'receipt', ocr_review: null, subtotal_stated: null, total_stated: null,
    tax_lines: [], discount: null,
    line_items: invoice.line_items.filter(row => !['tax','discount'].includes(row.item_type)).map(row => ({
      ...row, quantity: null, rate: null, amount: null, raw_text: null, bbox_norm: undefined,
    })),
  }))
  const [paid, setPaid] = useState('')
  const [confirmed, setConfirmed] = useState(false)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')
  const [cancelled, setCancelled] = useState(false)
  const [result, setResult] = useState<Awaited<ReturnType<typeof checkReceipt>>>()
  const request = useRef<AbortController | null>(null)
  const submitBtn = useRef<HTMLButtonElement>(null)
  const reveal = useRef<HTMLDivElement>(null)
  const failure = useRef<HTMLParagraphElement>(null)
  useEffect(() => {
    if (result) reveal.current?.scrollIntoView({block:'nearest'})
    if (error) failure.current?.scrollIntoView({block:'nearest'})
  }, [result, error])
  useEffect(() => () => request.current?.abort(), [])
  const bill = validateAndNormalizeQuote(invoice).normalized
  const draft = validateAndNormalizeQuote(receipt)
  const payment = normalizeNumericInput(paid)
  function reset() {
    request.current?.abort()
    request.current = null
    setBusy(false)
    setConfirmed(false)
    setCancelled(false)
    setResult(undefined)
    setError('')
  }
  async function check() {
    if (!confirmed || !payment.value || payment.error || busy || request.current || Object.keys(draft.errors).length) return
    const controller = new AbortController()
    request.current = controller
    setCancelled(false)
    setResult(undefined)
    setBusy(true)
    setError('')
    try {
      const data = await checkReceipt(bill, draft.normalized, payment.value, controller.signal)
      const difference = toPaise(data.invoice) - toPaise(data.paid)
      if (toPaise(data.invoice) !== toPaise(bill.total_stated) || toPaise(data.paid) !== toPaise(payment.value) ||
        toPaise(data.reduction) !== (difference > 0n ? difference : 0n)) {
        throw new Error('The response does not match these figures. Please check again.')
      }
      if (!controller.signal.aborted) setResult(data)
    } catch (err) {
      if (!controller.signal.aborted) setError(err instanceof Error ? err.message : 'Receipt check failed.')
    } finally {
      if (request.current === controller) {
        request.current = null
        if (!controller.signal.aborted) setBusy(false)
      }
    }
  }
  if (!bill.total_stated || bill.line_items.some(row => !row.quantity && row.item_type !== 'discount') ||
    bill.ocr_review === 'pending' || bill.ocr_review === 'amounts') return <p>First check the final bill’s quantities, rates and printed total in the editor.</p>
  return <>
    <p>{demo && 'Synthetic example. '}Compare the final bill of {money(bill.total_stated)} with the paid receipt.
      Enter quantities, amounts, any tax or discount and the printed total. Check each name against the receipt.</p>
    {visit && bill.total_stated === '2000' && bill.line_items[2]?.description === 'Visit fee' &&
      <button type="button" className="btn" onClick={() => {
        reset()
        setReceipt({ ...bill, document_type: 'receipt', total_stated: '1700', subtotal_stated: '1700',
          line_items: bill.line_items.map((row, i) => i === 2 ? { ...row, amount: '0', rate: '0' } : row) })
        setPaid('1700')
      }}>Try a sample receipt with the visit fee waived</button>}
    <fieldset className="compare-ledger">
      <legend>Corrected receipt</legend>
      <EditableLineItemTable receiptMode universal quote={receipt} rowFlags={[]} reauditing={false} inputErrors={draft.errors}
        onQuoteChange={q => { reset(); setReceipt(q) }} />
    </fieldset>
    <label className="topic">Full amount paid (₹)
      <input inputMode="decimal" value={paid} onChange={e => { reset(); setPaid(e.target.value) }} />
    </label>
    <label className="receipt-confirm">
      <input type="checkbox" checked={confirmed} onChange={e => { reset(); setConfirmed(e.target.checked) }} />
      {demo ? 'Compare these example figures as the same job paid in full.' :
        'I checked the same vendor, completed work, units and full payment against the receipt.'}
    </label>
    <p>Closing clears this check. Figures go to the BHAAV server for arithmetic only. No savings are logged automatically.</p>
    <button ref={submitBtn} type="button" className="btn btn-primary" disabled={!confirmed || !payment.value || !!payment.error ||
      !!Object.keys(draft.errors).length || busy} onClick={() => void check()}>{busy ? 'Checking…' : 'Check receipt'}</button>
    {busy && <button type="button" className="text-action" onClick={() => {
      request.current?.abort()
      request.current = null
      setBusy(false)
      setCancelled(true)
      window.requestAnimationFrame(() => submitBtn.current?.focus())
    }}>Cancel check</button>}
    {cancelled && !busy && !error && !result &&
      <p role="status">Check cancelled. Your figures are still here.</p>}
    {(payment.error || Object.keys(draft.errors).length > 0 || error) &&
      <p ref={failure} role="alert">{payment.error || Object.values(draft.errors)[0] || error}</p>}
    {result && (() => {
      const extraPaise = toPaise(result.paid) - toPaise(result.invoice)
      const extraRupees = extraPaise > 0n
        ? `${extraPaise / 100n}.${String(extraPaise % 100n).padStart(2, '0')}`
        : null
      const summary = extraRupees
        ? money(extraRupees) + ' higher'
        : result.reduction === '0.00'
          ? 'no reduction'
          : money(result.reduction) + ' lower'
      return <div ref={reveal} role="status" className="resolution">
        <h3>{demo ? 'Example' : 'Entered figures'} — {summary}</h3>
        <div className="shift-labels"><span>Final bill</span><span>Paid</span></div>
        <ShiftBars labels={['Final bill', 'Paid']} rows={[{name:'Same work',before:result.invoice,after:result.paid}]}/>
        <p>Line names, units, quantities and totals reconcile.{' '}
          {demo ? 'Synthetic example only.' : 'Payment is self-reported.'}</p>
        {demo && visit && toPaise(result.reduction)===30000n &&
          <p>In this example, ₹300 saved could buy 30 cups of chai at ₹10 each. Demo savings stay out of Outcomes.</p>}
        {!demo && !visit && toPaise(result.reduction)>0n &&
          <Suspense fallback={<p>Checking pending adjustments…</p>}>
            <LinkReceipt invoice={bill} reduction={result.reduction} paid={result.paid}/>
          </Suspense>}
      </div>
    })()}
  </>
}
