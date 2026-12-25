import { useEffect, useRef, useState } from 'react'
import { compareQuotesApi, extractFileApi, fetchCompareSamples } from '../api'
import type { CompareResult, CompareSample, Quote } from '../types'
import { validateAndNormalizeQuote } from '../utils/money'

interface Props {
  isLiveMode: boolean
}

function isPositiveDecimal(val: string | null | undefined): boolean {
  if (!val) return false
  const cleaned = val.trim()
  if (!cleaned || cleaned.startsWith('-')) return false
  return /[1-9]/.test(cleaned)
}

export function CompareView({ isLiveMode }: Props) {
  const [samples, setSamples] = useState<CompareSample[]>([])
  const [estimate, setEstimate] = useState<Quote | null>(null)
  const [finalBill, setFinalBill] = useState<Quote | null>(null)
  const [result, setResult] = useState<CompareResult | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [inputErrors, setInputErrors] = useState<Record<string, string>>({})

  const estFileRef = useRef<HTMLInputElement | null>(null)
  const finFileRef = useRef<HTMLInputElement | null>(null)
  const [checking, setChecking] = useState(false)
  const [loading, setLoading] = useState(true)
  const [retry, setRetry] = useState(0)
  const reqIdRef = useRef(0)
  const compareAbortRef = useRef<AbortController | null>(null)

  useEffect(() => {
    return () => {
      compareAbortRef.current?.abort()
    }
  }, [])

  useEffect(() => {
    const controller = new AbortController()
    fetchCompareSamples(controller.signal)
      .then((list) => {
        setSamples(list)
        if (list.length > 0) {
          setEstimate(list[0].estimate)
          setFinalBill(list[0].final_bill)
          return compareQuotesApi(list[0].estimate, list[0].final_bill, controller.signal)
        }
        setError("No sample bills available. Retry or upload a pair of bills in live mode.")
        return null
      })
      .then((res) => {
        if (res && reqIdRef.current === 0) setResult(res)
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === 'AbortError') return
        setError(err instanceof Error ? err.message : 'Failed to load compare sample')
      })
      .finally(() => { if (!controller.signal.aborted) setLoading(false) })
    return () => controller.abort()
  }, [retry])

  async function recompute(nextEst: Quote, nextFinal: Quote) {
    compareAbortRef.current?.abort()
    setResult(null)
    setEstimate(nextEst)
    setFinalBill(nextFinal)

    const id = ++reqIdRef.current
    setChecking(false)
    const vEst = validateAndNormalizeQuote(nextEst)
    const vFin = validateAndNormalizeQuote(nextFinal)
    const mergedErrors: Record<string, string> = {}
    for (const [k, v] of Object.entries(vEst.errors)) mergedErrors[`est.${k}`] = v
    for (const [k, v] of Object.entries(vFin.errors)) mergedErrors[`fin.${k}`] = v
    setInputErrors(mergedErrors)

    if (Object.keys(mergedErrors).length > 0) {
      setError(Object.values(mergedErrors)[0])
      return
    }

    if (!vEst.normalized.line_items.length || !vFin.normalized.line_items.length) {
      setError(null)
      return
    }
    const controller = new AbortController()
    compareAbortRef.current = controller
    try {
      setChecking(true)
      setError(null)
      const res = await compareQuotesApi(vEst.normalized, vFin.normalized, controller.signal)
      if (id !== reqIdRef.current) return
      setResult(res)
      setError(null)
    } catch (err: unknown) {
      if (id !== reqIdRef.current || (err instanceof DOMException && err.name === 'AbortError')) return
      setError(err instanceof Error ? err.message : 'Compare failed')
    } finally {
      if (id === reqIdRef.current) setChecking(false)
    }
  }

  function editFinalAmount(rowId: string, val: string) {
    if (!estimate || !finalBill) return
    const nextFinal: Quote = {
      ...finalBill,
      // Clear stale uneditable subtotal_stated when a line item changes so clearing total_stated computes from live rows
      subtotal_stated: null,
      line_items: finalBill.line_items.map((r) =>
        r.id === rowId ? { ...r, amount: val || null } : r,
      ),
    }
    void recompute(estimate, nextFinal)
  }

  function editTotal(which: 'estimate' | 'final', val: string) {
    if (!estimate || !finalBill) return
    const cleaned = val === '' ? null : val
    if (which === 'estimate') {
      void recompute({ ...estimate, subtotal_stated: cleaned === null ? null : estimate.subtotal_stated, total_stated: cleaned }, finalBill)
    } else {
      void recompute(estimate, { ...finalBill, subtotal_stated: cleaned === null ? null : finalBill.subtotal_stated, total_stated: cleaned })
    }
  }

  async function handleUploadDoc(which: 'estimate' | 'final', file: File) {
    if (!isLiveMode) {
      setError(
        'Live document extraction is disabled in Fixture Demo Mode. Edit the sample amounts below to test live server diffs.',
      )
      return
    }
    compareAbortRef.current?.abort()
    setChecking(false)
    ++reqIdRef.current
    setResult(null)
    setBusy(`Reading the ${which === 'estimate' ? 'estimate' : 'final invoice'}…`)
    setError(null)
    try {
      const { quote } = await extractFileApi(file)
      if (!quote.line_items.length) throw new Error('No items found. Try a clearer document.')
      // First upload starts a new pair. Never compare an upload to a demo document.
      const blank: Quote = { ...quote, line_items: [], total_stated: null, subtotal_stated: null, tax_lines: [] }
      const nextEst = which === 'estimate' ? quote : samples.length ? blank : estimate ?? blank
      const nextFinal = which === 'final' ? quote : samples.length ? blank : finalBill ?? blank
      setSamples([])
      await recompute(nextEst, nextFinal)
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Could not extract uploaded file')
    } finally {
      setBusy(null)
    }
  }

  const hasLedgerConflict = result?.has_conflict ?? false

  return (
    <div>
      {samples[0] && (
        <div className="banner amber">
          <div>
            <strong>{samples[0].title}</strong> — Check which charges changed and confirm any new items.
            {!isLiveMode && ' (Fixture Demo: edit amounts below; live file uploads need Live Sarvam mode.)'}
          </div>
          <span className="badge grey">Deterministic Server Diff (Zero LLM)</span>
        </div>
      )}

      {!busy && estimate && finalBill && (!estimate.line_items.length || !finalBill.line_items.length) && (
        <div className="banner amber">Upload the other document to compare this pair.</div>
      )}
      {checking && !busy && <div role="status" className="banner amber">Checking bill totals…</div>}
      {(busy || loading) && <div role="status" className="banner amber">{busy || 'Loading the sample comparison…'}</div>}
      {error && <div className="banner red" role="alert">
          {error}
          {estimate && finalBill && !Object.keys(inputErrors).length && estimate.line_items.length > 0 && finalBill.line_items.length > 0 && (
            <button type="button" className="btn" onClick={() => void recompute(estimate, finalBill)}>Recheck totals</button>
          )}
          {!estimate && <button type="button" className="btn" onClick={() => {
            setError(null)
            setLoading(true)
            setRetry(n => n + 1)
          }}>Retry comparison</button>}
        </div>}
      {result?.has_conflict && (
        <div className="banner amber" role="alert">
          <div>
            <strong>Check the totals before comparing.</strong>
            {result.findings.filter(f => f.code.endsWith('_CONFLICT')).map(f => (
              <div key={f.description}>{f.message}</div>
            ))}
            Check the source document. Correct the amounts or clear the stated total to use the ledger.
          </div>
        </div>
      )}

      {result && (
        <div className="summary-bar">
          <div className="kpi-card">
            <div className="kpi-label">Estimate ({estimate?.total_stated ? 'Stated' : 'Computed'})</div>
            <div className="kpi-value">₹{result.estimate_total}</div>
            <div className="kpi-sub">Ledger total: ₹{result.estimate_computed}</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">Final Bill ({finalBill?.total_stated ? 'Stated' : 'Computed'})</div>
            <div className="kpi-value">₹{result.final_total}</div>
            <div className="kpi-sub">Ledger total: ₹{result.final_computed}</div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">Net Bill Difference</div>
            <div className={`kpi-value ${hasLedgerConflict ? 'amber' : isPositiveDecimal(result.total_delta) ? 'red' : 'green'}`}>
              {result.total_delta === null ? 'On hold' : `${isPositiveDecimal(result.total_delta) ? '+' : ''}₹${result.total_delta}`}
            </div>
            <div className="kpi-sub">
              {hasLedgerConflict
                ? 'Check the amounts above'
                : result.total_pct_change !== null
                  ? `${result.total_pct_change > 0 ? '+' : ''}${result.total_pct_change}% vs estimate`
                  : 'Verified totals'}
            </div>
          </div>
          <div className="kpi-card">
            <div className="kpi-label">Differences Found</div>
            <div className={`kpi-value ${result.findings.length ? 'red' : 'green'}`}>
              {result.findings.length}
            </div>
            <div className="kpi-sub">{result.summary}</div>
          </div>
        </div>
      )}

      {estimate && finalBill && (
        <div className="compare-grid" inert={!!busy}>
          <div className="card">
            <div className="card-header">
              <div>
                <h2 className="card-title">Estimate</h2>
                <span className="card-sub">Original stated total preserved</span>
              </div>
              <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                <input
                  ref={estFileRef}
                  type="file"
                  accept="image/png,image/jpeg,application/pdf"
                  style={{ display: 'none' }}
                  onChange={(e) => {
                    const f = e.target.files?.[0]
                    e.target.value = ''
                    if (f) void handleUploadDoc('estimate', f)
                  }}
                />
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={!isLiveMode}
                  title={isLiveMode ? 'Upload an estimate (PNG, JPEG, or PDF)' : 'Available in Live Sarvam mode'}
                  onClick={() => estFileRef.current?.click()}
                >
                  Upload Estimate
                </button>
              </div>
            </div>
            <div className="table-wrap">
              <table className="ledger-table">
                <thead>
                  <tr>
                    <th>Description</th>
                    <th style={{ textAlign: 'right' }}>Amount (₹)</th>
                  </tr>
                </thead>
                <tbody>
                  {estimate.line_items.map((r) => (
                    <tr key={r.id}>
                      <td>{r.description}</td>
                      <td style={{ textAlign: 'right', fontFamily: 'var(--mono)' }}>
                        {r.amount ? `₹${r.amount}` : '—'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div className="table-totals">
              {result && (
                <span className="card-sub" style={{ marginRight: 'auto' }}>
                  Ledger total: <strong>₹{result.estimate_computed}</strong>
                </span>
              )}
              <div className="total-field">
                <label htmlFor="est-total">Stated Total (₹)</label>
                <input
                  id="est-total"
                  className={inputErrors['est.total_stated'] ? 'cell-invalid' : ''}
                  title={inputErrors['est.total_stated'] ?? ''}
                  value={estimate.total_stated ?? ''}
                  placeholder="—"
                  onChange={(e) => editTotal('estimate', e.target.value)}
                />
              </div>
            </div>
          </div>

          <div className="card">
            <div className="card-header">
              <div>
                <h2 className="card-title">Final Invoice (Editable)</h2>
                <span className="card-sub">Edit amounts or stated total to test live server diff</span>
              </div>
              <div style={{ display: 'flex', gap: 6, alignItems: 'center' }}>
                <input
                  ref={finFileRef}
                  type="file"
                  accept="image/png,image/jpeg,application/pdf"
                  style={{ display: 'none' }}
                  onChange={(e) => {
                    const f = e.target.files?.[0]
                    e.target.value = ''
                    if (f) void handleUploadDoc('final', f)
                  }}
                />
                <button
                  type="button"
                  className="btn btn-sm"
                  disabled={!isLiveMode}
                  title={isLiveMode ? 'Upload a final bill (PNG, JPEG, or PDF)' : 'Available in Live Sarvam mode'}
                  onClick={() => finFileRef.current?.click()}
                >
                  Upload Final Bill
                </button>
              </div>
            </div>
            <div className="table-wrap">
              <table className="ledger-table">
                <thead>
                  <tr>
                    <th>Description</th>
                    <th style={{ textAlign: 'right' }}>Amount (₹)</th>
                  </tr>
                </thead>
                <tbody>
                  {finalBill.line_items.map((r) => {
                    const rowErr = inputErrors[`fin.${r.id}.amount`]
                    return (
                      <tr key={r.id}>
                        <td>{r.description}</td>
                        <td style={{ textAlign: 'right' }}>
                          <input
                            aria-label={`Final amount for ${r.description}`}
                            className={`cell-input cell-num ${rowErr ? 'cell-invalid' : ''}`}
                            title={rowErr ?? ''}
                            value={r.amount ?? ''}
                            onChange={(e) => editFinalAmount(r.id, e.target.value)}
                          />
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
            <div className="table-totals">
              {result && (
                <span className="card-sub" style={{ marginRight: 'auto' }}>
                  Ledger total: <strong>₹{result.final_computed}</strong>
                </span>
              )}
              <div className="total-field">
                <label htmlFor="fin-total">Stated Total (₹)</label>
                <input
                  id="fin-total"
                  className={inputErrors['fin.total_stated'] ? 'cell-invalid' : ''}
                  title={inputErrors['fin.total_stated'] ?? ''}
                  value={finalBill.total_stated ?? ''}
                  placeholder="—"
                  onChange={(e) => editTotal('final', e.target.value)}
                />
              </div>
            </div>
          </div>
        </div>
      )}

      {result && (
        <div className="card">
          <div className="card-header">
            <h2 className="card-title">Changes to review</h2>
          </div>
          <div className="deck-body">
            {result.findings.length === 0 ? (
              <p className="card-sub">No differences detected in the compared amounts and items.</p>
            ) : (
              <div className="finding-list">
                {result.findings.map((f, idx) => (
                  <div key={idx} className={`finding-item ${f.severity}`}>
                    <div className="finding-top">
                      <span className="finding-title">
                        {f.code === 'UNAPPROVED_NEW_ITEM' ? 'CONFIRM AUTHORIZATION' : f.code.replace(/_/g, ' ')} — {f.description}
                      </span>
                      {f.delta && (
                        <span className={`badge ${f.severity}`} style={{ fontFamily: 'var(--mono)' }}>
                          {isPositiveDecimal(f.delta) ? '+' : ''}₹{f.delta}
                        </span>
                      )}
                    </div>
                    <p className="finding-msg">{f.message}</p>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
