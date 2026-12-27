import { Success } from '../Notebook'
import { sampleReplies } from './sampleReply'
import { useEffect, useRef, useState } from 'react'
import { translateDraftApi } from '../api'
import {
  SUPPORTED_LANGUAGES,
  type LangCode,
  type LineItem,
  type Question,
  type SpeechLangCode,
  type TelemetryEvent,
  type WhatsAppComposer,
} from '../types'

interface Props {
  replySampleId?: string | null
  questions: Question[]
  whatsappDrafts: Record<string, string>
  whatsappComposer?: WhatsAppComposer | null
  lineItems?: LineItem[]
  lang: LangCode
  isLiveMode?: boolean
  stale?: boolean
  hasInputErrors?: boolean
  onLangChange: (lang: LangCode) => void
  onTelemetry?: (events: TelemetryEvent[]) => void
}

const REGIONAL_LANGUAGES = SUPPORTED_LANGUAGES.filter((l) => l.code !== 'en-IN' && l.code !== 'hi-IN')

export function QuestionsCard({
  replySampleId,
  questions,
  whatsappDrafts,
  whatsappComposer,
  lineItems = [],
  lang,
  isLiveMode = false,
  stale = false,
  hasInputErrors = false,
  onLangChange,
  onTelemetry,
}: Props) {
  const rowNames = new Map(lineItems.map((i) => [i.id, i.description.trim()]))
  const [waLang, setWaLang] = useState<'hinglish' | 'en' | 'hi'>('hinglish')
  const [regionalLang, setRegionalLang] = useState<SpeechLangCode | ''>('')
  const [translatedDraft, setTranslatedDraft] = useState<{
    sourceEn: string
    lang: SpeechLangCode
    text: string
    source: string
  } | null>(null)
  const [translating, setTranslating] = useState(false)
  const [translateErr, setTranslateErr] = useState<string | null>(null)
  const translateAbortRef = useRef<AbortController | null>(null)

  const [copiedText, setCopiedText] = useState('')
  const [copyFailed, setCopyFailed] = useState(false)
  const [pickerOpen, setPickerOpen] = useState(false)

  // Preserve choices across languages and reordering, but show changed evidence again.
  const [hidden, setHidden] = useState<Map<string, string>>(new Map())
  const points = whatsappComposer?.points ?? []
  const selected = points.filter(point => hidden.get(point.id) !== point.en)
  const selectedCount = selected.length
  const rawWa = whatsappDrafts[waLang] || whatsappDrafts.en || ''
  const rawEnWa = whatsappDrafts.en || rawWa
  const numbered = selected.map((point, i) => `${i + 1}. ${point[waLang]}`).join('\n')
  const numberedEn = selected.map((point, i) => `${i + 1}. ${point.en}`).join('\n')
  const baseWa = !whatsappComposer || !points.length
    ? rawWa
    : selectedCount
      ? [whatsappComposer.opener[waLang], numbered, whatsappComposer.closer?.[waLang]]
          .filter(Boolean).join('\n\n')
      : ''
  const baseEnWa = !whatsappComposer || !points.length
    ? rawEnWa
    : selectedCount
      ? [whatsappComposer.opener.en, numberedEn, whatsappComposer.closer?.en]
          .filter(Boolean).join('\n\n')
      : ''

  // A new source invalidates even an in-flight translation.
  const [translationSource, setTranslationSource] = useState(baseEnWa)
  if (translationSource !== baseEnWa) {
    setTranslationSource(baseEnWa)
    setRegionalLang('')
    setTranslatedDraft(null)
    setTranslating(false)
    setTranslateErr(null)
  }
  useEffect(() => () => translateAbortRef.current?.abort(), [baseEnWa])

  const example = !isLiveMode && replySampleId && !stale && whatsappComposer
    ? sampleReplies(whatsappComposer, selected, replySampleId) : null
  if (!isLiveMode && !example && regionalLang) setRegionalLang('')
  const activeRegional =
    regionalLang && translatedDraft && translatedDraft.lang === regionalLang && translatedDraft.sourceEn === baseEnWa
      ? translatedDraft
      : null
  const generated = regionalLang ? (isLiveMode ? activeRegional?.text ?? '' : example?.(regionalLang) ?? '') : baseWa
  const editKey=regionalLang||waLang
  const [edits,setEdits] = useState<Record<string,{base:string,text:string}>>({})
  const edited = edits[editKey]
  const currentWa = edited?.base === generated ? edited.text : generated

  async function handleRegionalChange(next: SpeechLangCode | '') {
    translateAbortRef.current?.abort()
    setRegionalLang(next)
    setTranslateErr(null)
    if (!isLiveMode || !next || !baseEnWa) {
      setTranslatedDraft(null)
      setTranslating(false)
      return
    }
    const controller = new AbortController()
    translateAbortRef.current = controller
    setTranslating(true)
    try {
      const res = await translateDraftApi(baseEnWa, next, controller.signal)
      if (controller.signal.aborted) return
      setTranslatedDraft({
        sourceEn: baseEnWa,
        lang: next,
        text: res.translated_text,
        source: res.source,
      })
      if (res.telemetry.length && onTelemetry) onTelemetry(res.telemetry)
    } catch (err: unknown) {
      if (controller.signal.aborted || (err instanceof DOMException && err.name === 'AbortError')) return
      setRegionalLang('')
      setTranslateErr(err instanceof Error ? err.message : 'Could not translate. Showing your original draft.')
      setTranslatedDraft(null)
    } finally {
      if (!controller.signal.aborted) setTranslating(false)
    }
  }

  const copied = copiedText !== '' && copiedText === currentWa

  function allowChange(){
    if (translating) return false
    if (!Object.keys(edits).length) {setRegionalLang('');return true}
    if (!window.confirm('Changing points replaces edited drafts in all languages. Continue?')) return false
    setRegionalLang('');setEdits({})
    return true
  }

  function togglePoint(point: WhatsAppComposer['points'][number]) {
    if (!allowChange()) return
    setHidden(prev => {
      const next = new Map(prev)
      if (next.get(point.id) === point.en) next.delete(point.id)
      else next.set(point.id, point.en)
      return next
    })
  }

  function handleToggleAllPoints() {
    if (!allowChange()) return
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
              Questions to ask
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
            <strong style={{ fontSize: '0.88rem', color: 'var(--green)' }}>WhatsApp reply</strong>
            <div className="mode-tabs">
              {(['hinglish', 'en', 'hi'] as const).map((k) => (
                <button
                  key={k}
                  type="button"
                  className={`mode-tab ${!regionalLang && waLang === k ? 'active' : ''}`}
                  disabled={stale}
                  onClick={() => {
                    translateAbortRef.current?.abort()
                    setTranslating(false)
                    setRegionalLang('')
                    setTranslateErr(null)
                    setWaLang(k)
                  }}
                >
                  {k === 'hinglish' ? 'Hinglish' : k === 'hi' ? 'हिंदी' : 'English'}
                </button>
              ))}
            </div>
          </div>

          <div className="wa-regional-row">
            <label htmlFor="wa-regional-select" className="card-sub">
              {example ? 'Regional sample reply' : 'Regional translation'}
            </label>
            <select
              id="wa-regional-select"
              className="lang-select"
              value={regionalLang}
              disabled={(!isLiveMode && !example) || stale || translating || !baseEnWa}
              onChange={(e) => void handleRegionalChange(e.target.value as SpeechLangCode | '')}
            >
              <option value="">{isLiveMode || example ? 'Select language (9 more)…' : 'Live translation unavailable'}</option>
              {REGIONAL_LANGUAGES.map((opt) => (
                <option key={opt.code} value={opt.code}>
                  {opt.native} ({opt.name})
                </option>
              ))}
            </select>
            {translating && <span className="card-sub">Translating…</span>}
            {example && <span className="card-sub">Sample replies only. Check the wording before sharing. Editing the bill turns them off.</span>}
            {activeRegional && activeRegional.source === 'fixture' && (
              <span className="card-sub">Sample text only. No live translation was performed.</span>
            )}
            {activeRegional && activeRegional.source === 'abstain' && (
              <span className="card-sub">Kept verified English draft to protect exact rupee amounts.</span>
            )}
          </div>
          {translateErr && (
            <p role="alert" className="wa-error">
              {translateErr}
            </p>
          )}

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

          {generated ? <label className="draft-label">Edit before sharing
            <textarea className="wa-pre" rows={8} value={currentWa} disabled={stale}
              onChange={e=>setEdits({...edits,[editKey]:{base:generated,text:e.target.value}})}/>
            </label> : <p>{points.length?'Select a point to include in the reply.':'No draft available for this quote.'}</p>}
          {currentWa!==generated && <button className="text-action" onClick={()=>setEdits({...edits,[editKey]:{base:generated,text:generated}})}>Restore suggested text</button>}
          {copyFailed && (
            <p role="alert" className="wa-error">
              Clipboard unavailable. Select the draft above and copy it manually.
            </p>
          )}
          <div style={{ display: 'flex', flexWrap: 'wrap', justifyContent: 'space-between', alignItems: 'center', gap: 8 }}>
            <span className="card-sub">Check amounts before sending.</span>
            <button type="button" className="btn btn-primary btn-sm" disabled={stale || !currentWa.trim()} onClick={handleCopy}>
              {hasInputErrors ? 'Fix Ledger First' : stale ? 'Checking amounts…' : copied ? <><Success/> Copied</> : 'Copy reply'}
            </button>
          </div>
        </div>
      </div>
    </div>
  )
}
