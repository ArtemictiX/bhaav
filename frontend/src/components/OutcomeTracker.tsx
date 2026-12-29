import { Success } from '../Notebook'
import { ChaiTally } from './ChaiTally'
import { Reminder } from './Reminder'
import { useEffect, useRef, useState } from 'react'
import { BILL_TYPES, type VendorType, type Quote } from '../types'
import { formatPaise, normalizeNumericInput, toPaise } from '../utils/money'

type ProofBasis = 'revised_bill' | 'written_reply' | 'verbal'

const PROOF_LABELS: Record<ProofBasis, string> = {
  revised_bill: 'Revised bill / receipt verified',
  written_reply: 'Written WhatsApp / SMS confirmation',
  verbal: 'Verbal only — request written proof',
}

interface OutcomeEntry {
  id: string
  label: string
  vendorType: VendorType
  savedAmount: string
  dateLabel: string
  proof?: ProofBasis
  confirmedAt?: number
  receiptKey?: string
}

interface Props {
  onProof?: (count:number|null)=>void
  vendorType: VendorType
  practiceNote?: string
}

const STORAGE_KEY = 'bhaav_confirmed_outcomes_v1'

function loadEntries(): { entries: OutcomeEntry[], raw: string | null, damaged: boolean, blocked?: boolean } {
  const empty = { entries: [], raw: null, damaged: false }
  let raw: string | null
  try {
    raw = window.localStorage.getItem(STORAGE_KEY)
  } catch {
    return {...empty,blocked:true}
  }
  if (raw === null) return empty
  try {
    const entries = JSON.parse(raw)
    if (Array.isArray(entries) && entries.every(e =>
      e && typeof e.id === 'string' && typeof e.label === 'string' &&
      typeof e.dateLabel === 'string' && typeof e.vendorType === 'string' &&
      (e.confirmedAt === undefined || (Number.isSafeInteger(e.confirmedAt) && e.confirmedAt>0)) &&
      (e.receiptKey === undefined || (typeof e.receiptKey==='string' && /^[a-f0-9]{64}$/.test(e.receiptKey))) &&
      typeof e.savedAmount === 'string' && /^\d+(?:\.\d{1,2})?$/.test(e.savedAmount) &&
      (e.proof === undefined || e.proof === 'revised_bill' || e.proof === 'written_reply' || e.proof === 'verbal')
    ) && new Set(entries.map(e => e.id)).size === entries.length) {
      return { entries, raw, damaged: false }
    }
  } catch {
    // Preserve the original records if this browser cannot decode them.
  }
  return { ...empty, damaged: true }
}

function storeEntries(initial:ReturnType<typeof loadEntries>, raw:string|null, next:OutcomeEntry[]) {
  if(initial.damaged || initial.blocked)throw new Error('Storage unavailable')
  if(localStorage.getItem(STORAGE_KEY)!==raw)
    throw new Error('Saved adjustments changed in another tab. Reopen Outcomes to load them before retrying.')
  const updated=JSON.stringify(next)
  localStorage.setItem(STORAGE_KEY,updated)
  return updated
}

const pending=(e:OutcomeEntry)=>!e.proof || e.proof==='verbal'
const dateLabel=()=>new Date().toLocaleDateString('en-IN',{day:'numeric',month:'short',year:'numeric'})
const normalLabel=(label:string)=>label.normalize('NFKC').toLowerCase().replace(/\s+/g,' ').trim()

// A local replay guard, never evidence of identity. Exclude descriptions and document identifiers.
export function LinkReceipt({invoice,reduction,paid}:{invoice:Quote;reduction:string;paid:string}) {
  const [initial]=useState(loadEntries)
  const [selected,select]=useState('')
  const [key,setKey]=useState('')
  const [notice,setNotice]=useState('')
  const [linked,setLinked]=useState(false)
  const signature=JSON.stringify([toPaise(invoice.total_stated).toString(),toPaise(paid).toString(),
    invoice.line_items.map(r=>toPaise(r.amount).toString()).sort()])
  useEffect(()=>{
    let valid=true
    if(!crypto.subtle)return
    crypto.subtle.digest('SHA-256',new TextEncoder().encode(signature)).then(buf=>{
      if(valid)setKey(Array.from(new Uint8Array(buf),b=>b.toString(16).padStart(2,'0')).join(''))
    }).catch(()=>{if(valid)setNotice('Could not check for duplicates. Nothing saved.')})
    return ()=>{valid=false}
  },[signature])
  if(initial.blocked || initial.damaged || !crypto.subtle)return <p>Local linking unavailable. Nothing saved.</p>
  if(linked)return <p>Pending adjustment confirmed once. <a href="#outcomes">View savings</a></p>
  if(key && initial.entries.some(e=>e.receiptKey===key))
    return <p>A receipt with these figures is already linked. <a href="#outcomes">Review Outcomes</a></p>
  const matches=initial.entries.filter(e=>toPaise(e.savedAmount)===toPaise(reduction) &&
    (e.vendorType===invoice.vendor_type || ['general','other'].includes(invoice.vendor_type) ||
      ['general','other'].includes(e.vendorType)))
  const options=matches.filter(pending)
  if(!options.length)return <p>{matches.length?'A similar reduction is already recorded.':'No matching pending adjustment.'} <a href="#outcomes">Review Outcomes</a></p>
  function link(){
    const entry=options.find(e=>e.id===selected)
    if(!key || !entry || !window.confirm('Confirm this paid receipt is for “'+entry.label+'” and you have not already counted this reduction?'))return
    try {
      storeEntries(initial,initial.raw,initial.entries.map(e=>e===entry?
        {...e,proof:'revised_bill',receiptKey:key,confirmedAt:Date.now(),dateLabel:dateLabel()}:e))
      setLinked(true)
    }catch{setNotice('Could not update local records. Reopen Outcomes to check storage and retry.')}
  }
  return <div className="receipt-link">
    {matches.length>options.length && <p>A similar amount is already counted. Check for duplicates first.</p>}
    <label>Which pending adjustment is this for?
      <select value={selected} onChange={e=>select(e.target.value)}>
        <option value="">Choose the same job</option>
        {options.map(e=><option key={e.id} value={e.id}>{e.label} / {e.dateLabel} / {BILL_TYPES[e.vendorType]}</option>)}
      </select>
    </label>
    <button type="button" className="btn" disabled={!selected || !key} onClick={link}>Link paid receipt</button>
    {notice && <p role="alert">{notice}</p>}
  </div>
}

export function OutcomeTracker({ onProof, vendorType, practiceNote }: Props) {
  const [category,setCategory]=useState<VendorType>(vendorType)
  const [notice,setNotice] = useState('')
  const [undo,setUndo] = useState<OutcomeEntry|null>(null)
  const [initial] = useState(loadEntries)
  const [entries, setEntries] = useState(initial.entries)
  const snapshot = useRef(initial.raw)

  function saveEntries(next: OutcomeEntry[]): boolean {
    try {
      snapshot.current=storeEntries(initial,snapshot.current,next)
      return true
    } catch (err) {
      triggerStorageError(err instanceof Error && err.message.startsWith('Saved adjustments changed') ? err.message :
        'Storage is blocked or full. Allow storage or free space and retry.')
      return false
    }
  }
  const [open, setOpen] = useState(false)
  const [label, setLabel] = useState('')
  const [amount, setAmount] = useState('')
  const [proof, setProof] = useState<ProofBasis>('verbal')
  const [amountError, setAmountError] = useState<string | null>(null)
  const [storageError, setStorageError] = useState<string | null>(null)
  const [storageAlertSeq, setStorageAlertSeq] = useState(0)

  const amountInputRef = useRef<HTMLInputElement | null>(null)
  const storageAlertRef = useRef<HTMLDivElement | null>(null)

  const [pendingOnly,setPendingOnly]=useState(false)
  const awaiting=entries.filter(pending)
  const pendingPaise = awaiting
    .reduce((acc, e) => acc + toPaise(e.savedAmount), 0n)
  const verifiedCount = entries.filter((e) => e.proof === 'revised_bill' || e.proof === 'written_reply').length
  useEffect(() => {
    onProof?.(initial.damaged || initial.blocked || storageError ? null : verifiedCount)
    return () => onProof?.(null)
  }, [onProof, initial.blocked, initial.damaged, storageError, verifiedCount])

  function exportCsv() {
    if (!entries.length) return
    const safeCell = (val: string) => {
      const s = val.replace(/"/g, '""')
      const guarded = /^[=+\-@\t\r]/.test(s) ? `'${s}` : s
      return `"${guarded}"`
    }
    const header = ['Date', 'Category', 'Description', 'Confirmed INR', 'Verification Basis', 'Pending INR'].join(',')
    const rows = entries.map((e) => [
      safeCell(e.dateLabel),
      safeCell(BILL_TYPES[e.vendorType] ?? 'Other'),
      safeCell(e.label),
      safeCell(e.proof && e.proof !== 'verbal' ? e.savedAmount : '0'),
      safeCell(e.proof ? PROOF_LABELS[e.proof] : 'Unspecified'),
      safeCell(!e.proof || e.proof === 'verbal' ? e.savedAmount : '0'),
    ].join(','))
    const blob = new Blob([[header, ...rows].join('\r\n')], { type: 'text/csv;charset=utf-8' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'bhaav-confirmed-adjustments.csv'
    a.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
    setNotice('Exported CSV locally. Nothing was uploaded.')
  }

  useEffect(() => {
    if (!storageError || storageAlertSeq === 0) return
    window.requestAnimationFrame(() => {
      storageAlertRef.current?.focus({ preventScroll: true })
      storageAlertRef.current?.scrollIntoView({ block: 'nearest' })
    })
  }, [storageError, storageAlertSeq])

  function triggerStorageError(msg: string) {
    setAmountError(null)
    setStorageError(msg)
    setStorageAlertSeq((n) => n + 1)
  }

  function handleLogOutcome(e: React.FormEvent) {
    e.preventDefault()
    setStorageError(null)
    const checked = normalizeNumericInput(amount)
    if (checked.error || !checked.value) {
      setAmountError(checked.error || 'Enter the confirmed ₹ amount removed or corrected by the vendor.')
      amountInputRef.current?.focus()
      return
    }
    if (/\.\d{3,}$/.test(checked.value)) {
      setAmountError('Enter no more than two decimal places for paise.')
      amountInputRef.current?.focus()
      return
    }
    if (toPaise(checked.value) <= 0n) {
      setAmountError('Enter a positive ₹ amount confirmed by the vendor.')
      amountInputRef.current?.focus()
      return
    }
    const description=label.trim() || category+' adjustment'
    const similar=entries.filter(e=>e.vendorType===category && toPaise(e.savedAmount)===toPaise(checked.value))
    if(similar.some(e=>normalLabel(e.label)===normalLabel(description))){
      setAmountError('Already logged. Update the existing adjustment below or give a different job a distinct description.')
      amountInputRef.current?.focus()
      return
    }
    if(similar.length && !window.confirm('You have an adjustment for the same amount in this category. Is this a separate job?'))return
    const next: OutcomeEntry[] = [
      {
        id: `${Date.now()}`,
        label: description,
        vendorType:category,
        savedAmount: checked.value,
        dateLabel: dateLabel(),
        confirmedAt: proof==='verbal' ? undefined : Date.now(),
        proof,
      },
      ...entries,
    ]
    if (!saveEntries(next)) return
    setAmountError(null)
    setStorageError(null)
    setEntries(next)
    setUndo(null)
    setNotice(proof==='verbal'?'Awaiting written confirmation. Excluded from savings.':'Adjustment saved')
    if(proof!=='verbal')setPendingOnly(false)
    setLabel('')
    setProof('verbal')
    setAmount('')
    setOpen(false)
  }

  function confirmProof(entry: OutcomeEntry) {
    if (!window.confirm('Have you received written confirmation of the ₹'+formatPaise(toPaise(entry.savedAmount))+' reduction? This will count it in today’s savings.')) return
    const next=entries.map(e=>e===entry ? {...entry, proof:'written_reply' as const, confirmedAt:Date.now(),
      dateLabel:new Date().toLocaleDateString('en-IN',{day:'numeric',month:'short',year:'numeric'})} : e)
    if(!saveEntries(next))return
    setStorageError(null)
    setEntries(next)
    setUndo(null)
    setNotice('Written confirmation recorded')
    if(!next.some(pending))setPendingOnly(false)
  }

  function removeEntry(id: string) {
    const next = entries.filter((e) => e.id !== id)
    if (!saveEntries(next)) return
    setStorageError(null)
    setUndo(entries.find(entry=>entry.id===id) ?? null)
    setNotice('Adjustment removed')
    if(!next.some(pending))setPendingOnly(false)
    setEntries(next)
    if(!matchMedia('(prefers-reduced-motion: reduce)').matches) {
      const list=document.querySelector('.outcome-list')
      const row=document.getElementById('adjustment-'+id)
      if(row && list) {
        const distance=row.offsetHeight+8
        for(let peer=row.nextElementSibling;peer;peer=peer.nextElementSibling){
          peer.animate([{transform:'translateY('+distance+'px)'},{transform:'translateY(0)'}],{duration:270,easing:'cubic-bezier(.22,1,.36,1)'})
        }
      }
    }
  }
  function restore(){
    if(!undo) return
    const next=[undo,...entries]
    if (!saveEntries(next)) return
    setStorageError(null)
    setEntries(next)
    setUndo(null)
    setNotice('Adjustment restored')
  }

  if (initial.damaged) return (
    <section className="outcome-card">
      <h1>Confirmed savings</h1>
      <p role="alert">Saved adjustments could not be read. The original records are unchanged. Saving is paused to prevent data loss.</p>
    </section>
  )

  return (
    <section className="outcome-card" aria-label="Confirmed savings tracker">
      <div className="page-title"><h1>Confirmed savings</h1>
        <div style={{ display: 'flex', gap: 10, flexWrap: 'wrap' }}>
          {entries.length > 0 && (
            <button type="button" className="btn" onClick={exportCsv}>Export CSV</button>
          )}
          <button className="btn btn-primary" aria-expanded={open} onClick={()=>{
            setOpen(v=>!v);setAmountError(null);setStorageError(null);if(!undo)setNotice('')
          }}>{open?'Cancel':'Log adjustment'}</button>
        </div>
      </div>
      <p className="context">Only log reductions the vendor confirmed. Records stay in this browser.</p>
      <ChaiTally entries={entries}/>
      <div className="follow-up-row">
        {pendingPaise>0n && <span>₹{formatPaise(pendingPaise)} awaiting proof across all dates</span>}
        <Reminder reason={pendingPaise>0n?'proof':'warranty'}/>
      </div>
      {practiceNote && <p className="context">Last practice this session: {practiceNote}. Excluded from savings.</p>}
      {notice && <div key={notice} className="notice" role="status"><Success/>{notice}
        {undo && <button className="text-action" onClick={restore}>Undo</button>}
        <button className="dismiss" aria-label="Dismiss confirmation" onClick={()=>{setNotice('');setUndo(null)}}>×</button></div>}

      {storageError && (
        <div
          ref={storageAlertRef}
          tabIndex={-1}
          role="alert"
          className="outcome-err outcome-storage-err"
        >
          <span>{storageError}</span>
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => setStorageError(null)}
          >
            Dismiss
          </button>
        </div>
      )}

      {open && (
        <form className="outcome-form" onSubmit={handleLogOutcome} noValidate>
          <label className="outcome-field">Category<select value={category} className="lang-select" onChange={e=>setCategory(e.target.value as VendorType)}>
            {Object.entries(BILL_TYPES).map(([key, label]) => <option key={key} value={key}>{label}</option>)}
          </select></label>
          <div className="outcome-field">
            <label htmlFor="outcome-desc">What was adjusted</label>
            <input
              id="outcome-desc"
              maxLength={80}
              className="outcome-input"
              value={label}
              placeholder="e.g. Garage subtotal fixed"
              onChange={(e) => setLabel(e.target.value)}
            />
          </div>
          <div className="outcome-field outcome-field-amt">
            <label htmlFor="outcome-amt">Reduction (₹)</label>
            <input
              ref={amountInputRef}
              id="outcome-amt"
              inputMode="decimal"
              aria-invalid={Boolean(amountError)}
              aria-describedby={amountError ? 'outcome-amt-err' : undefined}
              className={`outcome-input outcome-amt ${amountError ? 'cell-invalid' : ''}`}
              value={amount}
              placeholder="400"
              onChange={(e) => {
                setAmount(e.target.value)
                setAmountError(null)
              }}
            />
          </div>
          <label className="outcome-field">Proof basis<select value={proof} className="lang-select" onChange={e=>setProof(e.target.value as ProofBasis)}>
            {Object.entries(PROOF_LABELS).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
          </select></label>
          <button type="submit" className="btn btn-primary btn-sm" style={{ alignSelf: 'flex-end' }}>
            Save adjustment
          </button>
          {amountError && (
            <div id="outcome-amt-err" role="alert" className="outcome-field-err">
              {amountError}
            </div>
          )}
        </form>
      )}

      {entries.length > 0 && (
        <div className="outcome-list">
          {awaiting.length>0 && verifiedCount>0 && <button type="button" className="text-action"
            aria-pressed={pendingOnly} onClick={()=>setPendingOnly(!pendingOnly)}>
            {pendingOnly?'Show all adjustments':'Awaiting proof only ('+awaiting.length+')'}
          </button>}
          {(pendingOnly && verifiedCount>0 && awaiting.length ? awaiting : entries).map((entry) => (
            <div key={entry.id} id={"adjustment-"+entry.id} className="outcome-row">
              <div className="outcome-entry-meta">
                <strong>{entry.label}</strong>
                <span className="card-sub">{BILL_TYPES[entry.vendorType] ?? 'Other'}</span>
                <span className="card-sub">{entry.dateLabel}</span>
                {entry.proof && (
                  <span className={`badge ${entry.proof === 'verbal' ? 'amber' : 'green'}`}>
                    {entry.receiptKey?'Receipt linked':entry.proof === 'revised_bill' ? 'Revised bill' : entry.proof === 'written_reply' ? 'Written proof' : 'Verbal only'}
                  </span>
                )}
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <span className={entry.proof && entry.proof!=='verbal'?'badge green':'badge amber'} style={{ fontFamily: 'var(--mono)' }}>
                  ₹{formatPaise(toPaise(entry.savedAmount))}
                </span>
                <button
                  type="button"
                  className="btn btn-sm btn-ghost-danger"
                  aria-label={`Remove logged adjustment ${entry.label}`}
                  onClick={() => removeEntry(entry.id)}
                >
                  ×
                </button>
              </div>
              {(!entry.proof || entry.proof==='verbal') && <div className="follow-up-row">
                <Reminder reason="proof" amount={'₹'+formatPaise(toPaise(entry.savedAmount))}/>
                <button type="button" className="text-action" onClick={()=>confirmProof(entry)}>I have written proof</button>
              </div>}
            </div>
          ))}
        </div>
      )}
    </section>
  )
}
