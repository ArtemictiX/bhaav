import { useEffect, useRef, useState } from 'react'
import { dictateItemsApi, type DictateItemsResponse } from '../api'
import { BILL_TYPES, type LineItem, type Quote, type RowFlag, type TaxLine, type TelemetryEvent, type VendorType } from '../types'
import { isAmbiguousNegativeItem, isNegativeNumeric, normalizeNumericInput } from '../utils/money'
import { FlagBadge } from './FlagBadge'

interface Props {
  universal?: boolean
  detected?: VendorType
  dictateAvailable?: boolean
  isLiveMode?: boolean
  quote: Quote
  rowFlags: RowFlag[]
  reauditing: boolean
  inputErrors: Record<string, string>
  highlightedRowIds?: string[]
  onSelectRow?: (rowId: string) => void
  onQuoteChange: (updated: Quote) => void
  onRehearseRow?: (item: LineItem, flag?: RowFlag) => void
  onTelemetry?: (events: TelemetryEvent[]) => void
}

function nextRowId(items: LineItem[]): string {
  let maxNum = 0
  for (const it of items) {
    const m = /^r(\d+)$/.exec(it.id)
    if (m) maxNum = Math.max(maxNum, Number(m[1]))
  }
  return `r${maxNum + 1}`
}

export function EditableLineItemTable({
  universal, detected,
  dictateAvailable = false,
  isLiveMode = false,
  quote,
  rowFlags,
  reauditing,
  inputErrors,
  highlightedRowIds = [],
  onSelectRow,
  onQuoteChange,
  onRehearseRow,
  onTelemetry,
}: Props) {
  const prefix=onRehearseRow?'':'compare-'
  const flagMap = new Map(rowFlags.map((f) => [f.row_id, f]))
  const [dictateText, setDictateText] = useState('Clutch cable 1,200, engine oil 1,850, misc consumables 600')
  const [dictateDraft, setDictateDraft] = useState<DictateItemsResponse | null>(null)
  const [dictateBusy, setDictateBusy] = useState(false)
  const [dictateErr, setDictateErr] = useState('')
  const [recording, setRecording] = useState(false)
  const recorderRef = useRef<MediaRecorder | null>(null)
  const chunksRef = useRef<Blob[]>([])
  const dictateAbortRef = useRef<AbortController | null>(null)

  useEffect(() => () => {
    dictateAbortRef.current?.abort()
    if (recorderRef.current && recorderRef.current.state !== 'inactive') {
      recorderRef.current.stop()
    }
  }, [])

  async function runDictate(opts: { file?: Blob; sampleText?: string }) {
    dictateAbortRef.current?.abort()
    const controller = new AbortController()
    dictateAbortRef.current = controller
    setDictateBusy(true)
    setDictateErr('')
    setDictateDraft(null)
    try {
      const res = await dictateItemsApi(opts, controller.signal)
      if (!controller.signal.aborted) {
        setDictateDraft(res)
        if (res.telemetry.length && onTelemetry) onTelemetry(res.telemetry)
        if (!res.items.length) setDictateErr('No line items detected. Enter or edit the spoken text and try again.')
      }
    } catch (err: unknown) {
      if (!controller.signal.aborted) {
        setDictateErr(err instanceof Error ? err.message : 'Could not parse dictated items.')
      }
    } finally {
      if (!controller.signal.aborted) setDictateBusy(false)
    }
  }

  async function toggleRecord() {
    if (recording) {
      recorderRef.current?.stop()
      setRecording(false)
      return
    }
    setDictateErr('')
    if (!navigator.mediaDevices?.getUserMedia || typeof MediaRecorder === 'undefined') {
      setDictateErr('Microphone recording is unavailable in this browser. Type items below instead.')
      return
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true })
      const mr = new MediaRecorder(stream)
      chunksRef.current = []
      mr.ondataavailable = (ev) => { if (ev.data.size > 0) chunksRef.current.push(ev.data) }
      mr.onstop = () => {
        stream.getTracks().forEach((t) => t.stop())
        const blob = new Blob(chunksRef.current, { type: mr.mimeType || 'audio/webm' })
        if (blob.size > 0) void runDictate({ file: blob })
      }
      recorderRef.current = mr
      mr.start()
      setRecording(true)
      window.setTimeout(() => {
        if (mr.state === 'recording') {
          mr.stop()
          setRecording(false)
        }
      }, 25000)
    } catch {
      setDictateErr('Microphone access was denied. Enter items manually or test spoken text below.')
    }
  }

  function applyDictatedRows() {
    if (!dictateDraft?.items.length) return
    let nextItems = [...quote.line_items]
    // Drop a single untouched blank placeholder row before appending dictated rows.
    if (
      nextItems.length === 1 &&
      !nextItems[0].description.trim() &&
      nextItems[0].amount === null
    ) {
      nextItems = []
    }
    for (const d of dictateDraft.items) {
      nextItems.push({
        id: nextRowId(nextItems),
        description: d.description,
        quantity: '1',
        unit: null,
        rate: null,
        amount: d.amount,
        item_type: 'other',
        raw_text: d.raw_clause || null,
        readable: !d.needs_review && Boolean(d.description.trim()) && d.amount !== null,
      })
    }
    onQuoteChange({ ...quote, line_items: nextItems })
    setDictateDraft(null)
    setDictateErr('')
  }

  function hasValidAmount(raw: string | null | undefined): boolean {
    if (!raw || !raw.trim()) return false
    const checked = normalizeNumericInput(raw)
    return checked.error === null && checked.value !== null
  }

  function updateItem(id: string, patch: Partial<LineItem>) {
    const nextItems = quote.line_items.map((item) => {
      if (item.id !== id) return item
      const updated = { ...item, ...patch }
      if (
        (patch.description !== undefined ||
          patch.amount !== undefined ||
          patch.rate !== undefined ||
          patch.quantity !== undefined ||
          patch.item_type !== undefined) &&
        updated.description.trim() &&
        hasValidAmount(updated.amount) &&
        !isAmbiguousNegativeItem(updated)
      ) {
        updated.readable = true
      }
      return updated
    })
    onQuoteChange({ ...quote, line_items: nextItems })
  }

  function removeRow(id: string) {
    if (quote.line_items.length <= 1) return
    onQuoteChange({
      ...quote,
      line_items: quote.line_items.filter((item) => item.id !== id),
    })
  }

  function addRow() {
    onQuoteChange({
      ...quote,
      line_items: [
        ...quote.line_items,
        {
          id: nextRowId(quote.line_items),
          description: '',
          quantity: '1',
          unit: null,
          rate: null,
          amount: null,
          item_type: 'other',
          raw_text: null,
          readable: true,
        },
      ],
    })
  }

  function updateTax(index: number, patch: Partial<TaxLine>) {
    const nextTaxes = quote.tax_lines.map((t, i) => (i === index ? { ...t, ...patch } : t))
    onQuoteChange({ ...quote, tax_lines: nextTaxes })
  }

  function addTax() {
    onQuoteChange({
      ...quote,
      tax_lines: [...quote.tax_lines, { label: 'GST', rate_percent: null, amount: null }],
    })
  }

  function removeTax(index: number) {
    onQuoteChange({
      ...quote,
      tax_lines: quote.tax_lines.filter((_, i) => i !== index),
    })
  }

  function updateNumericQuoteField(field: 'subtotal_stated' | 'discount' | 'total_stated', value: string) {
    const cleaned = value.trim()
    onQuoteChange({ ...quote, [field]: cleaned === '' ? null : value })
  }

  return (
    <div className="card">
      <div className="card-header">
        <div>
          <h2 id={prefix+'ledger-heading'} tabIndex={-1} className="card-title">Check line items</h2>
          <span className="card-sub">
            Correct a figure to recheck the totals.
          </span>
        </div>
        <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
          {reauditing && <span className="badge grey">Re-auditing…</span>}
          <button type="button" className="btn btn-sm" onClick={addRow}>
            + Add Row
          </button>
        </div>
      </div>

      <div className="bill-type">
        <label>Bill type
          <select className="lang-select" value={quote.vendor_type}
            onChange={e => onQuoteChange({ ...quote, vendor_type: e.target.value as VendorType })}>
            {Object.entries(BILL_TYPES).filter(([key])=>universal || !['general','pharmacy','electrician','electronics','home_service','retail'].includes(key))
              .map(([key, label]) => <option key={key} value={key}>{key==='other' && universal ? 'Auto-detect' : label}</option>)}
          </select>
        </label>
        {quote.vendor_type === 'other' && detected && <small role="status">Using {BILL_TYPES[detected].toLowerCase()} checks. Choose a type to override.</small>}
        {['hospital','lab','pharmacy'].includes(detected ?? quote.vendor_type) && <small>Enter charges only. Omit names, diagnoses, patient IDs and policy numbers.</small>}
        {['import', 'export'].includes(detected ?? quote.vendor_type) && <small>Use INR only. Keep other currencies separate and omit shipment IDs.</small>}
      </div>
      {dictateAvailable && onRehearseRow && (
        <details className="dictate-box">
          <summary>Dictate line items (Sarvam Dictate)</summary>
          <p className="card-sub">
            {isLiveMode
              ? 'Speak up to 25 seconds of line items (e.g. "Clutch cable 1,200, engine oil 1,850"). Review parsed rows before adding.'
              : 'Demo mode parses spoken-style text deterministically into draft rows (live microphone dictation runs in Live Sarvam mode).'}
          </p>
          <div className="dictate-controls">
            {isLiveMode && (
              <button type="button" className="btn btn-sm" disabled={dictateBusy} onClick={() => void toggleRecord()}>
                {recording ? 'Stop recording' : 'Record items (≤25s)'}
              </button>
            )}
            <input
              type="text"
              aria-label="Spoken line items text"
              className="cell-input dictate-input"
              maxLength={600}
              value={dictateText}
              onChange={(e) => { setDictateText(e.target.value); setDictateErr('') }}
            />
            <button
              type="button"
              className="btn btn-sm"
              disabled={dictateBusy || !dictateText.trim()}
              onClick={() => void runDictate({ sampleText: dictateText })}
            >
              {dictateBusy ? 'Parsing…' : 'Parse spoken items'}
            </button>
          </div>
          {dictateErr && <p className="banner amber" role="alert">{dictateErr}</p>}
          {dictateDraft && dictateDraft.items.length > 0 && (
            <div className="dictate-preview" role="status">
              <div className="dictate-preview-head">
                <strong>Parsed {dictateDraft.items.length} draft row(s)</strong>
                <span className="badge grey">Sarvam Dictate ({dictateDraft.source})</span>
              </div>
              <ul className="dictate-list">
                {dictateDraft.items.map((item, idx) => (
                  <li key={idx}>
                    <span>{item.description || '(missing name)'}</span>
                    <strong>{item.amount ? `₹${item.amount}` : 'Check amount'}</strong>
                    {item.needs_review && <span className="badge amber">Needs review</span>}
                  </li>
                ))}
              </ul>
              <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', marginTop: 8 }}>
                <button type="button" className="btn btn-primary btn-sm" onClick={applyDictatedRows}>
                  Add {dictateDraft.items.length} row(s) to ledger
                </button>
                <button type="button" className="btn btn-sm" onClick={() => setDictateDraft(null)}>
                  Cancel
                </button>
              </div>
            </div>
          )}
        </details>
      )}
      <div className="table-wrap">
        <table className="ledger-table responsive-ledger">
          <thead>
            <tr>
              <th>Row</th>
              <th className="col-desc-head">Description</th>
              <th style={{ textAlign: 'right' }}>Qty</th>
              <th style={{ textAlign: 'right' }}>Rate (₹)</th>
              <th style={{ textAlign: 'right' }}>Amount (₹)</th>
              {onRehearseRow && <th>What to check</th>}
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {quote.line_items.map((item, index) => {
              const flag = flagMap.get(item.id)
              const isHighlighted = highlightedRowIds.includes(item.id)
              const ambiguousNegative = isAmbiguousNegativeItem(item)
              const hasNegativeQty = isNegativeNumeric(item.quantity)
              const lowConfidence =
                item.readable &&
                !ambiguousNegative &&
                item.confidence !== null &&
                item.confidence !== undefined &&
                item.confidence < 0.75
              const rowClass = [
                !item.readable || ambiguousNegative
                  ? 'row-unreadable'
                  : flag?.severity === 'red'
                    ? 'row-red'
                    : flag?.severity === 'amber'
                      ? 'row-amber'
                      : '',
                isHighlighted ? 'row-selected' : '',
              ]
                .filter(Boolean)
                .join(' ')
              const canRehearse =
                item.readable &&
                !ambiguousNegative &&
                flag &&
                !['clear', 'unreadable', 'abstain', 'check_negative'].includes(flag.label)
              const canMarkFixed = Boolean(
                item.description.trim() && hasValidAmount(item.amount) && !ambiguousNegative,
              )
              const canMarkDiscount = Boolean(
                item.description.trim() && hasValidAmount(item.amount) && !hasNegativeQty,
              )
              const missingAmountCue =
                item.readable && Boolean(item.description.trim()) && !hasValidAmount(item.amount) && !inputErrors[`${item.id}.amount`]
              const qtyErr = inputErrors[`${item.id}.quantity`]
              const rateErr = inputErrors[`${item.id}.rate`]
              const amtErr = inputErrors[`${item.id}.amount`]

              return (
                <tr
                  key={item.id}
                  className={rowClass}
                  onClick={() => onSelectRow?.(item.id)}
                  onFocus={() => onSelectRow?.(item.id)}
                >
                  <td className="col-id" data-label="Row">
                    <span style={{ fontFamily: 'var(--mono)', fontWeight: 700, color: 'var(--muted)' }}>
                      {index + 1}
                    </span>
                  </td>
                  <td className="col-desc" data-label="Description">
                    {ambiguousNegative ? (
                      <div className="unreadable-banner">
                        <span>
                          <strong>Check negative figure</strong>
                          {' — confirm if this is a credit/discount or edit to a positive charge.'}
                        </span>
                        {item.item_type !== 'discount' && (
                          <button
                            type="button"
                            className="btn btn-sm"
                            disabled={!canMarkDiscount}
                            title={
                              canMarkDiscount
                                ? 'Treat this row as a legitimate credit or discount'
                                : 'Enter a description, non-negative qty, and valid amount first'
                            }
                            onClick={() => updateItem(item.id, { item_type: 'discount', readable: true })}
                          >
                            Mark as Credit/Discount
                          </button>
                        )}
                      </div>
                    ) : !item.readable && (
                      <div className="unreadable-banner">
                        <span>
                          <strong>Could not read this line</strong>
                          {item.raw_text ? ` — ${item.raw_text}` : ''}
                        </span>
                        <button
                          type="button"
                          className="btn btn-sm"
                          disabled={!canMarkFixed}
                          title={
                            canMarkFixed
                              ? 'Mark this line as verified'
                              : 'Enter a description and a valid amount first'
                          }
                          onClick={() => updateItem(item.id, { readable: true })}
                        >
                          Mark Fixed
                        </button>
                      </div>
                    )}
                    <input
                      aria-label={`Row ${index + 1} description (${item.description || 'unnamed'})`}
                      className="cell-input"
                      value={item.description}
                      placeholder={!item.readable ? 'Enter description + amount to fix…' : 'Description'}
                      onChange={(e) => updateItem(item.id, { description: e.target.value })}
                    />
                    {item.item_type === 'discount' && !ambiguousNegative && (
                      <div className="ocr-check-pill" style={{ display: 'inline-flex', alignItems: 'center', gap: 8 }}>
                        <span>Credit / Discount</span>
                        <button
                          type="button"
                          className="text-action"
                          style={{ fontSize: 'inherit' }}
                          onClick={() => updateItem(item.id, { item_type: 'other' })}
                        >
                          Treat as charge
                        </button>
                      </div>
                    )}
                    {lowConfidence && (
                      <div className="ocr-check-pill">
                        Please check ({Math.round((item.confidence ?? 0) * 100)}% OCR confidence)
                      </div>
                    )}
                  </td>
                  <td className="col-qty" data-label="Qty">
                    <input
                      aria-label={`Row ${index + 1} qty (${item.description || 'unnamed'})`}
                      className={`cell-input cell-num cell-qty ${qtyErr ? 'cell-invalid' : ''}`}
                      value={item.quantity ?? ''}
                      placeholder="—"
                      title={qtyErr ?? ''}
                      onChange={(e) => updateItem(item.id, { quantity: e.target.value || null })}
                    />
                  </td>
                  <td className="col-rate" data-label="Rate (₹)">
                    <input
                      aria-label={`Row ${index + 1} rate in rupees (${item.description || 'unnamed'})`}
                      className={`cell-input cell-num ${rateErr ? 'cell-invalid' : ''}`}
                      value={item.rate ?? ''}
                      placeholder="—"
                      title={rateErr ?? ''}
                      onChange={(e) => updateItem(item.id, { rate: e.target.value || null })}
                    />
                  </td>
                  <td className="col-amt" data-label="Amount (₹)">
                    <input
                      aria-label={`Row ${index + 1} amount in rupees (${item.description || 'unnamed'})`}
                      className={`cell-input cell-num ${amtErr ? 'cell-invalid' : ''}`}
                      style={{ fontWeight: 700 }}
                      value={item.amount ?? ''}
                      placeholder="—"
                      title={amtErr ?? (missingAmountCue ? 'Enter line amount so subtotal can be verified' : '')}
                      onChange={(e) => updateItem(item.id, { amount: e.target.value || null })}
                    />
                    {missingAmountCue && (
                      <div className="cell-hint">Amount needed</div>
                    )}
                  </td>
                  {onRehearseRow && <td className="col-flag" data-label="What to check">
                    <FlagBadge flag={flag} />
                  </td>}
                  <td className="col-actions" data-label="Actions">
                    <div className="row-action-group">
                      {onRehearseRow && canRehearse && (
                        <button
                          type="button"
                          className="btn btn-primary btn-sm"
                          aria-label={`Rehearse row ${index + 1}: ${item.description || 'line item'}`}
                          onClick={() => onRehearseRow(item, flag)}
                        >
                          Practice
                        </button>
                      )}
                      {quote.line_items.length > 1 && (
                        <button
                          type="button"
                          className="btn btn-sm btn-ghost-danger"
                          aria-label={`Remove row ${index + 1}: ${item.description || 'line item'}`}
                          title={`Remove row ${index + 1}`}
                          onClick={() => removeRow(item.id)}
                        >
                          ×
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </div>

      {/* Editable tax lines so corrected subtotals can be reconciled cleanly */}
      <div className="tax-editor">
        <div className="tax-editor-head">
          <span className="section-label" style={{ margin: 0 }}>
            Tax Lines ({quote.tax_lines.length})
          </span>
          <button type="button" className="btn btn-sm" onClick={addTax}>
            + Add Tax
          </button>
        </div>
        {quote.tax_lines.length > 0 && (
          <div className="tax-rows">
            {quote.tax_lines.map((tax, idx) => {
              const rateErr = inputErrors[`tax.${idx}.rate_percent`]
              const baseErr = inputErrors[`tax.${idx}.taxable_base`]
              const amtErr = inputErrors[`tax.${idx}.amount`]
              return (
                <div key={idx} className="tax-row">
                  <label>Tax name
                    <input
                      className="tax-input"
                      value={tax.label}
                      placeholder="GST / CGST"
                      aria-label={`Tax ${idx + 1} label`}
                      onChange={(e) => updateTax(idx, { label: e.target.value })}
                    />
                  </label>
                  <label>Rate (%)
                    <input
                      className={`tax-input tax-num ${rateErr ? 'cell-invalid' : ''}`}
                      value={tax.rate_percent ?? ''}
                      placeholder="% rate"
                      title={rateErr ?? ''}
                      aria-label={`Tax ${idx + 1} rate percent`}
                      onChange={(e) => updateTax(idx, { rate_percent: e.target.value || null })}
                    />
                  </label>
                  <label>Amount (₹)
                    <input
                      className={`tax-input tax-num ${amtErr ? 'cell-invalid' : ''}`}
                      value={tax.amount ?? ''}
                      placeholder="₹ amount"
                      title={amtErr ?? ''}
                      aria-label={`Tax ${idx + 1} amount`}
                      onChange={(e) => updateTax(idx, { amount: e.target.value || null })}
                    />
                  </label>
                  <button
                    type="button"
                    className="btn btn-sm btn-ghost-danger"
                    aria-label={`Remove tax ${idx + 1}`}
                    onClick={() => removeTax(idx)}
                  >
                    ×
                  </button>
                  <label className="tax-base">Printed taxable amount (₹)
                    <input
                      className={`tax-input tax-num ${baseErr ? 'cell-invalid' : ''}`}
                      value={tax.taxable_base ?? ''}
                      placeholder="Leave blank if absent"
                      title={baseErr ?? ''}
                      aria-label={`Tax ${idx + 1} printed taxable amount`}
                      onChange={(e) => updateTax(idx, { taxable_base: e.target.value || null })}
                    />
                  </label>
                </div>
              )
            })}
          </div>
        )}
      </div>

      <div className="table-totals">
        <label style={{ display: 'inline-flex', alignItems: 'center', gap: 6, marginRight: 'auto', fontSize: '0.78rem', color: 'var(--muted)' }}>
          <input
            type="checkbox"
            checked={quote.gstin_present === true}
            onChange={(e) => onQuoteChange({ ...quote, gstin_present: e.target.checked })}
          />
          GSTIN printed on bill
        </label>
        <div className="total-field">
          <label htmlFor={prefix+'sub-input'}>Subtotal (₹)</label>
          <input
            id={prefix+'sub-input'}
            className={inputErrors['subtotal_stated'] ? 'cell-invalid' : ''}
            title={inputErrors['subtotal_stated'] ?? ''}
            value={quote.subtotal_stated ?? ''}
            placeholder="—"
            onChange={(e) => updateNumericQuoteField('subtotal_stated', e.target.value)}
          />
        </div>
        <div className="total-field">
            <label htmlFor={prefix+'disc-input'}>{quote.vendor_type === 'hospital' ? 'Advance or discount (₹)' : 'Discount (₹)'}</label>
          <input
            id={prefix+'disc-input'}
            className={inputErrors['discount'] ? 'cell-invalid' : ''}
            title={inputErrors['discount'] ?? ''}
            value={quote.discount ?? ''}
            placeholder="0"
            onChange={(e) => updateNumericQuoteField('discount', e.target.value)}
          />
        </div>
        <div className="total-field">
          <label htmlFor={prefix+'tot-input'}>Total (₹)</label>
          <input
            id={prefix+'tot-input'}
            className={inputErrors['total_stated'] ? 'cell-invalid' : ''}
            title={inputErrors['total_stated'] ?? ''}
            value={quote.total_stated ?? ''}
            placeholder="—"
            onChange={(e) => updateNumericQuoteField('total_stated', e.target.value)}
          />
        </div>
      </div>
    </div>
  )
}
