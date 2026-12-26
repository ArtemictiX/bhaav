import { EditableLineItemTable } from './EditableLineItemTable'
import { money } from '../navigation'
import { useEffect, useRef, useState } from 'react'
import { compareQuotesApi, extractFileApi, fetchCompareSamples } from '../api'
import type { CompareResult, CompareSample, Quote } from '../types'
import { validateAndNormalizeQuote } from '../utils/money'

interface Props {
  isLiveMode: boolean
  current?: Quote
}

function isPositiveDecimal(val: string | null | undefined): boolean {
  if (!val) return false
  const cleaned = val.trim()
  if (!cleaned || cleaned.startsWith('-')) return false
  return /[1-9]/.test(cleaned)
}

export function CompareView({ isLiveMode, current }: Props) {
  const [samples, setSamples] = useState<CompareSample[]>([])
  const [estimate, setEstimate] = useState<Quote | null>(null)
  const [finalBill, setFinalBill] = useState<Quote | null>(null)
  const [result, setResult] = useState<CompareResult | null>(null)
  const [busy, setBusy] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [inputErrors, setInputErrors] = useState<Record<string, string>>({})

  const [side,setSide]=useState<'estimate'|'final'>('estimate')
  const [custom,setCustom]=useState(false)
  const editor=useRef<HTMLDetailsElement>(null)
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

    if ([vEst.normalized,vFin.normalized].some(q=>!q.line_items.length || q.line_items.some(r=>!r.description.trim() || !r.readable || r.amount===null) || q.tax_lines.some(t=>t.amount===null))) {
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

  function startPair(source?:Quote) {
    const empty:Quote={
      vendor_type:source?.vendor_type??'other',document_type:'estimate',
      line_items:[{id:'r1',description:'',item_type:'other',quantity:null,rate:null,amount:null,unit:null,raw_text:null,readable:true}],
      tax_lines:[],discount:null,subtotal_stated:null,total_stated:null,gstin_present:null,terms:{warranty:null,timeline:null,payment:null,old_parts:null},language:null
    }
    setCustom(true)
    setSide(source?'final':'estimate')
    if(editor.current)editor.current.open=true
    void recompute(source??empty,{...empty,document_type:'invoice'})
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
      const blank: Quote = { ...quote, discount:null, line_items: [], total_stated: null, subtotal_stated: null, tax_lines: [] }
      const nextEst = which === 'estimate' ? quote : !custom ? blank : estimate ?? blank
      const nextFinal = which === 'final' ? quote : !custom ? blank : finalBill ?? blank
      setCustom(true)
      setSide(which)
      if(editor.current)editor.current.open=true
      await recompute(nextEst, nextFinal)
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : 'Could not extract uploaded file')
    } finally {
      setBusy(null)
    }
  }

  const doc=side==='estimate'?estimate:finalBill
  const prefix=side==='estimate'?'est.':'fin.'
  const errors=Object.fromEntries(Object.entries(inputErrors).filter(([k])=>k.startsWith(prefix)).map(([k,v])=>[k.slice(prefix.length),v]))
  const hasLedgerConflict = result?.has_conflict ?? false

  return (
    <div>
      <div className="page-title"><h1>Compare bills</h1>
        {samples[0] && <button className="btn" disabled={!!busy} onClick={()=>{setCustom(false);setSide("estimate");void recompute(samples[0].estimate, samples[0].final_bill)}}>Reset sample</button>}
      </div>
      <p className="context">{custom?'Your figures. Confirm any extra work with the vendor.':'Synthetic garage example. Check new charges and price changes.'}</p>
      <div className="tools">
        <button className="btn btn-primary" disabled={loading || !!busy} onClick={()=>startPair()}>Enter both bills</button>
        {current && <button className="btn" disabled={loading || !!busy} onClick={()=>startPair(current)}>Use current quote</button>}
        {isLiveMode && <>
          <input hidden type="file" ref={estFileRef} accept="image/png,image/jpeg,application/pdf" onChange={e=>{const file=e.target.files?.[0];e.target.value='';if(file)void handleUploadDoc('estimate',file)}}/>
          <input hidden type="file" ref={finFileRef} accept="image/png,image/jpeg,application/pdf" onChange={e=>{const file=e.target.files?.[0];e.target.value='';if(file)void handleUploadDoc('final',file)}}/>
          <button disabled={!!busy} className="btn" onClick={()=>estFileRef.current?.click()}>Upload estimate</button>
          <button disabled={!!busy} className="btn" onClick={()=>finFileRef.current?.click()}>Upload final bill</button>
        </>}
      </div>
      <details ref={editor} className="notes pair-editor">
        <summary>Edit estimate and final bill</summary>
        <div className="tools">
          <button className="btn" aria-pressed={side==='estimate'} onClick={()=>setSide('estimate')}>Estimate</button>
          <button className="btn" aria-pressed={side==='final'} onClick={()=>setSide('final')}>Final bill</button>
        </div>
        {doc && estimate && finalBill && <div inert={!!busy}>
          <EditableLineItemTable key={side} quote={doc} rowFlags={[]} reauditing={checking} inputErrors={errors}
            onQuoteChange={q=>void recompute(side==='estimate'?q:estimate,side==='final'?q:finalBill)}/>
          <button className="text-action" onClick={()=>{setSide(side==='estimate'?'final':'estimate');editor.current?.scrollIntoView({block:'start'})}}>
            {side==='estimate'?'Edit final bill':'Edit estimate'}
          </button>
        </div>}
        <button className="text-action" onClick={()=>{if(editor.current){editor.current.open=false;editor.current.querySelector('summary')?.focus()}}}>
          Back to comparison
        </button>
      </details>
      {!result && !busy && !checking && !loading && !error && <p role="status">Complete both documents to see the difference. Enter descriptions, amounts and any tax amounts.</p>}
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

      {result && <section aria-live="polite" className="pair-stats">
        <div>Estimate<strong>{money(result.estimate_total)}</strong><small>Items with tax {money(result.estimate_computed)}</small></div>
        <div>Final bill<strong>{money(result.final_total)}</strong><small>Items with tax {money(result.final_computed)}</small></div>
        <div>Change<strong>{hasLedgerConflict||result.total_delta===null?'On hold':(isPositiveDecimal(result.total_delta)?'+':'')+money(result.total_delta)}</strong>
          <small>{result.total_pct_change==null?'Check the figures':result.total_pct_change+'% vs estimate'}</small>
        </div>
      </section>}


      {result && (
        <div className="changes">
          <div className="card-header">
            <h2 className="card-title">Changes to review</h2>
          </div>
          <div className="deck-body">
            {result.findings.length === 0 ? (
              <p className="card-sub">No differences detected in the compared amounts and items.</p>
            ) : (
              <div className="finding-list">
                {result.findings.map((f, idx) => (
                  <details key={idx} className={`finding-item ${f.severity}`}>
                    <summary className="finding-top">
                      <span className="finding-title">
                        {f.code === 'UNAPPROVED_NEW_ITEM' ? 'Check approval' : f.code==='PRICE_CREEP'?'Price change':f.code==='TOTAL_CREEP'?'Total change':f.code.replace(/_/g, ' ').toLowerCase()} — {f.description}
                      </span>
                      {f.delta && (
                        <span className={`badge ${f.severity}`} style={{ fontFamily: 'var(--mono)' }}>
                          {isPositiveDecimal(f.delta) ? '+' : ''}{money(f.delta)}
                        </span>
                      )}
                    </summary>
                    <p className="finding-msg">{f.message}</p>
                  </details>
                ))}
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
