import { useState } from 'react'
import type { LangCode, LineItem, Question, WhatsAppComposer } from '../types'

interface Props {
  questions: Question[]
  whatsappDrafts: Record<string, string>
  whatsappComposer?: WhatsAppComposer | null
  lineItems?: LineItem[]
  lang: LangCode
  stale?: boolean
  hasInputErrors?: boolean
  onLangChange: (lang: LangCode) => void
}

export function QuestionsCard({
  questions,
  whatsappDrafts,
  whatsappComposer,
  lineItems = [],
  lang,
  stale = false,
  hasInputErrors = false,
  onLangChange,
}: Props) {
  const rowNames = new Map(lineItems.map((i) => [i.id, i.description.trim()]))
  const [waLang, setWaLang] = useState<'hinglish' | 'en' | 'hi'>('hinglish')
  const [copiedText, setCopiedText] = useState('')
  const [copyFailed, setCopyFailed] = useState(false)
  const [pickerOpen, setPickerOpen] = useState(false)

  // Preserve choices across languages and reordering, but show changed evidence again.
  const [hidden, setHidden] = useState<Map<string, string>>(new Map())
  const points = whatsappComposer?.points ?? []
  const selected = points.filter(point => hidden.get(point.id) !== point.en)
  const selectedCount = selected.length
  const rawWa = whatsappDrafts[waLang] || whatsappDrafts.en || ''
  const numbered = selected.map((point, i) => `${i + 1}. ${point[waLang]}`).join('\n')
  const currentWa = !whatsappComposer || !points.length
    ? rawWa
    : selectedCount
      ? [whatsappComposer.opener[waLang], numbered, whatsappComposer.closer?.[waLang]]
          .filter(Boolean).join('\n\n')
      : ''

  const copied = copiedText !== '' && copiedText === currentWa

  function togglePoint(point: WhatsAppComposer['points'][number]) {
    setHidden(prev => {
      const next = new Map(prev)
      if (next.get(point.id) === point.en) next.delete(point.id)
      else next.set(point.id, point.en)
      return next
    })
  }

  function handleToggleAllPoints() {
    setHidden(selectedCount === 0 ? new Map() : new Map(points.map(p => [p.id, p.en])))
  }

  async function handleCopy() {
    if (stale || !currentWa) return
    setCopyFailed(false)
    try {
      await navigator.clipboard.writeText(currentWa)
      setCopiedText(currentWa)
      setTimeout(() => setCopiedText(''), 2000)
    } catch {
      setCopyFailed(true)
      setCopiedText('')
    }
  }

  return (
    <div className={stale ? 'suspended-panel' : ''}>
      {stale && (
        <div className="banner amber" style={{ marginBottom: 12 }}>
          Questions and WhatsApp drafts are paused until the latest amounts are checked.
        </div>
      )}
      <div className="qa-grid">
        <div>
          <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, justifyContent: 'space-between', alignItems: 'center', marginBottom: 10 }}>
            <div className="section-label" style={{ margin: 0 }}>
              Polite Diagnostic Questions (Max 3)
            </div>
            <div className="mode-tabs">
              <button
                type="button"
                className={`mode-tab ${lang === 'hi-IN' ? 'active' : ''}`}
                disabled={stale}
                onClick={() => onLangChange('hi-IN')}
              >
                हिंदी
              </button>
              <button
                type="button"
                className={`mode-tab ${lang === 'en-IN' ? 'active' : ''}`}
                disabled={stale}
                onClick={() => onLangChange('en-IN')}
              >
                English
              </button>
            </div>
          </div>

          {questions.length === 0 ? (
            <p className="card-sub">No issues flagged — no pushback questions needed.</p>
          ) : (
            questions.map((q, idx) => (
              <div key={idx} className="q-card">
                <div style={{ display: 'flex', justifyContent: 'space-between', gap: 8, marginBottom: 4 }}>
                  <span className="badge grey">
                    {q.row_id ? rowNames.get(q.row_id) || 'Line item' : 'Quote term'}
                  </span>
                  <span className="card-sub">{q.source}</span>
                </div>
                <p className="q-local">{lang === 'hi-IN' ? q.text_local : q.text_en}</p>
                {lang === 'hi-IN' && q.text_local !== q.text_en && <p className="q-en">{q.text_en}</p>}
              </div>
            ))
          )}
        </div>

        <div className="wa-box">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <strong style={{ fontSize: '0.88rem', color: '#14532d' }}>Copy-Ready WhatsApp Reply</strong>
            <div className="mode-tabs">
              {(['hinglish', 'en', 'hi'] as const).map((k) => (
                <button
                  key={k}
                  type="button"
                  className={`mode-tab ${waLang === k ? 'active' : ''}`}
                  disabled={stale}
                  onClick={() => setWaLang(k)}
                >
                  {k === 'hinglish' ? 'Hinglish' : k === 'hi' ? 'हिंदी' : 'English'}
                </button>
              ))}
            </div>
          </div>

          {points.length > 0 && (
            <div className="wa-picker-wrap">
              <button
                type="button"
                className="btn btn-sm"
                disabled={stale}
                aria-expanded={pickerOpen}
                onClick={() => setPickerOpen((v) => !v)}
              >
                {pickerOpen
                  ? `Hide points (${selectedCount}/${points.length})`
                  : `Choose points (${selectedCount}/${points.length})`}
              </button>
              {pickerOpen && (
                <div className="wa-picker-list" role="group" aria-label="Select points to include in WhatsApp reply">
                  {points.map(pt => (
                    <label key={pt.id} className="wa-pick">
                      <input
                        type="checkbox"
                        checked={hidden.get(pt.id) !== pt.en}
                        disabled={stale}
                        onChange={() => togglePoint(pt)}
                      />
                      <span>{pt[waLang]}</span>
                    </label>
                  ))}
                  <div style={{ marginTop: 6 }}>
                    <button type="button" className="btn btn-sm" disabled={stale} onClick={handleToggleAllPoints}>
                      {selectedCount === 0 ? 'Select all points' : 'Clear all points'}
                    </button>
                  </div>
                </div>
              )}
            </div>
          )}

          <pre className="wa-pre">
            {currentWa ||
              (points.length > 0 && selectedCount === 0
                ? 'Select at least one point above to build your WhatsApp reply.'
                : 'No draft available. Review the line items and try again.')}
          </pre>
          {copyFailed && (
            <p role="alert" className="wa-error">
              Clipboard unavailable. Select the draft above and copy it manually.
            </p>
          )}
          <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
            <span className="card-sub">Check the amounts before sending.</span>
            <button type="button" className="btn btn-primary btn-sm" disabled={stale || !currentWa} onClick={handleCopy}>
              {hasInputErrors ? 'Fix Ledger First' : stale ? 'Checking amounts…' : copied ? 'Copied!' : 'Copy WhatsApp Text'}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
