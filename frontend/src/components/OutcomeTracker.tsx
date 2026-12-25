import { useEffect, useRef, useState } from 'react'
import type { VendorType } from '../types'
import { formatPaise, normalizeNumericInput, toPaise } from '../utils/money'

interface OutcomeEntry {
  id: string
  label: string
  vendorType: VendorType
  savedAmount: string
  dateLabel: string
}

interface Props {
  vendorType: VendorType
}

const STORAGE_KEY = 'bhaav_confirmed_outcomes_v1'

function loadEntries(): OutcomeEntry[] {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY)
    if (!raw) return []
    const parsed = JSON.parse(raw) as unknown
    if (!Array.isArray(parsed)) return []
    return parsed.filter(
      (e): e is OutcomeEntry =>
        Boolean(e) &&
        typeof e === 'object' &&
        typeof (e as OutcomeEntry).id === 'string' &&
        typeof (e as OutcomeEntry).savedAmount === 'string',
    )
  } catch {
    return []
  }
}

function saveEntries(entries: OutcomeEntry[]): boolean {
  try {
    window.localStorage.setItem(STORAGE_KEY, JSON.stringify(entries))
    return true
  } catch {
    return false
  }
}

export function OutcomeTracker({ vendorType }: Props) {
  const [entries, setEntries] = useState<OutcomeEntry[]>(() => loadEntries())
  const [open, setOpen] = useState(false)
  const [label, setLabel] = useState('')
  const [amount, setAmount] = useState('')
  const [amountError, setAmountError] = useState<string | null>(null)
  const [storageError, setStorageError] = useState<string | null>(null)
  const [storageAlertSeq, setStorageAlertSeq] = useState(0)

  const amountInputRef = useRef<HTMLInputElement | null>(null)
  const storageAlertRef = useRef<HTMLDivElement | null>(null)

  const totalSavedPaise = entries.reduce((acc, e) => acc + toPaise(e.savedAmount), 0n)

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
    if (toPaise(checked.value) <= 0n) {
      setAmountError('Enter a positive ₹ amount confirmed by the vendor.')
      amountInputRef.current?.focus()
      return
    }
    const next: OutcomeEntry[] = [
      {
        id: `${Date.now()}`,
        label: label.trim() || `${vendorType} bill adjustment`,
        vendorType,
        savedAmount: checked.value,
        dateLabel: new Date().toLocaleDateString('en-IN', { day: 'numeric', month: 'short' }),
      },
      ...entries,
    ]
    if (!saveEntries(next)) {
      triggerStorageError('Could not save to this browser. Your entered amount is valid, but site storage is blocked or full. Allow storage and retry.')
      return
    }
    setAmountError(null)
    setStorageError(null)
    setEntries(next)
    setLabel('')
    setAmount('')
    setOpen(false)
  }

  function removeEntry(id: string) {
    const next = entries.filter((e) => e.id !== id)
    if (!saveEntries(next)) {
      triggerStorageError('Could not update this browser. Allow site storage or free space, then retry.')
      return
    }
    setStorageError(null)
    setEntries(next)
  }

  return (
    <section className="card outcome-card" aria-label="Confirmed savings tracker">
      <div className="card-header">
        <div>
          <h2 className="card-title">Did the vendor fix or remove a charge?</h2>
          <span className="card-sub">
            Track your 2027 Save More Money resolution — counts savings only when you confirm the vendor adjusted the bill (stored locally in your browser).
          </span>
        </div>
        <div style={{ display: 'flex', alignItems: 'center', gap: 10, flexWrap: 'wrap' }}>
          <span className="badge green" style={{ fontFamily: 'var(--mono)' }}>
            Confirmed saved: ₹{formatPaise(totalSavedPaise)}
          </span>
          <button
            type="button"
            className="btn btn-sm"
            onClick={() => {
              setOpen((v) => !v)
              setAmountError(null)
              setStorageError(null)
            }}
          >
            {open ? 'Cancel' : 'Yes — log adjustment'}
          </button>
        </div>
      </div>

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
          <button type="submit" className="btn btn-primary btn-sm" style={{ alignSelf: 'flex-end' }}>
            Save Confirmed Outcome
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
            <div key={entry.id} className="outcome-row">
              <div className="outcome-entry-meta">
                <strong>{entry.label}</strong>
                <span className="card-sub">{entry.vendorType}</span>
                <span className="card-sub">{entry.dateLabel}</span>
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
