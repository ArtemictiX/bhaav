import { Success } from '../Notebook'
import { useEffect, useRef, useState } from 'react'
import { BILL_TYPES, type VendorType } from '../types'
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

export function OutcomeTracker({ onProof, vendorType, practiceNote }: Props) {
  const [category,setCategory]=useState<VendorType>(vendorType)
  const [notice,setNotice] = useState('')
  const [undo,setUndo] = useState<OutcomeEntry|null>(null)
  const [initial] = useState(loadEntries)
  const [entries, setEntries] = useState(initial.entries)
  const snapshot = useRef(initial.raw)

  function saveEntries(next: OutcomeEntry[]): boolean {
    try {
      if (initial.damaged || window.localStorage.getItem(STORAGE_KEY) !== snapshot.current) {
        triggerStorageError('Saved adjustments changed in another tab. Reopen Outcomes to load them before retrying.')
        return false
      }
      const raw = JSON.stringify(next)
      window.localStorage.setItem(STORAGE_KEY, raw)
      snapshot.current = raw
      return true
    } catch {
      triggerStorageError('Storage is blocked or full. Allow storage or free space and retry.')
      return false
    }
  }
  const [open, setOpen] = useState(false)
  const [label, setLabel] = useState('')
  const [amount, setAmount] = useState('')
  const [proof, setProof] = useState<ProofBasis>('revised_bill')
  const [amountError, setAmountError] = useState<string | null>(null)
  const [storageError, setStorageError] = useState<string | null>(null)
  const [storageAlertSeq, setStorageAlertSeq] = useState(0)

  const amountInputRef = useRef<HTMLInputElement | null>(null)
  const storageAlertRef = useRef<HTMLDivElement | null>(null)

  const totalSavedPaise = entries.reduce((acc, e) => acc + toPaise(e.savedAmount), 0n)
  const verifiedPaise = entries
    .filter((e) => e.proof === 'revised_bill' || e.proof === 'written_reply')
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
    const header = ['Date', 'Category', 'Description', 'Confirmed INR', 'Verification Basis'].join(',')
    const rows = entries.map((e) => [
      safeCell(e.dateLabel),
      safeCell(BILL_TYPES[e.vendorType] ?? 'Other'),
      safeCell(e.label),
      safeCell(e.savedAmount),
      safeCell(e.proof ? PROOF_LABELS[e.proof] : 'Unspecified'),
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
    const next: OutcomeEntry[] = [
      {
        id: `${Date.now()}`,
        label: label.trim() || `${category} adjustment`,
        vendorType:category,
        savedAmount: checked.value,
        dateLabel: new Date().toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }),
        proof,
      },
      ...entries,
    ]
    if (!saveEntries(next)) return
    setAmountError(null)
    setStorageError(null)
    setEntries(next)
    setUndo(null)
    setNotice('Adjustment saved')
    setLabel('')
    setAmount('')
    setOpen(false)
  }

  function removeEntry(id: string) {
    const next = entries.filter((e) => e.id !== id)
    if (!saveEntries(next)) return
    setStorageError(null)
    setUndo(entries.find(entry=>entry.id===id) ?? null)
    setNotice('Adjustment removed')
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
      <div className="saved-total">
        ₹{formatPaise(totalSavedPaise)}{' '}
        <small>
          {entries.length===1?'1 adjustment':entries.length+' adjustments'}
          {verifiedCount > 0 && ` · ₹${formatPaise(verifiedPaise)} with written/bill proof`}
        </small>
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
            <label htmlFor="outcome-amt">Confirmed ₹ saved</label>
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
          {entries.map((entry) => (
            <div key={entry.id} id={"adjustment-"+entry.id} className="outcome-row">
              <div className="outcome-entry-meta">
                <strong>{entry.label}</strong>
                <span className="card-sub">{BILL_TYPES[entry.vendorType] ?? 'Other'}</span>
                <span className="card-sub">{entry.dateLabel}</span>
                {entry.proof && (
                  <span className={`badge ${entry.proof === 'verbal' ? 'amber' : 'green'}`}>
                    {entry.proof === 'revised_bill' ? 'Bill verified' : entry.proof === 'written_reply' ? 'Written proof' : 'Verbal only'}
                  </span>
                )}
              </div>
              <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                <span className="badge green" style={{ fontFamily: 'var(--mono)' }}>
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
            </div>
          ))}
        </div>
      )}
    </section>
  )
}
