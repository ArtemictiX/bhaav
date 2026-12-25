import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { analyzeFile, analyzeSample, fetchHealth, fetchSamples, reauditQuote, speakVerdictApi } from './api'
import { CompareView } from './components/CompareView'
import { EditableLineItemTable } from './components/EditableLineItemTable'
import { FindingsPanel } from './components/FindingsPanel'
import { OutcomeTracker } from './components/OutcomeTracker'
import { QuestionsCard } from './components/QuestionsCard'
import { RehearsalPanel } from './components/RehearsalPanel'
import { TelemetryStrip } from './components/TelemetryStrip'
import type {
  AnalyzeResponse,
  HealthResponse,
  LangCode,
  LineItem,
  Quote,
  RowFlag,
  SampleMeta,
  TelemetryEvent,
  VerdictSpeakResponse,
} from './types'
import { validateAndNormalizeQuote } from './utils/money'

const SAMPLE_PRIORITY: Record<string, number> = {
  synthetic_garage: 0,
  synthetic_landlord: 1,
  synthetic_contractor: 2,
}

function sortSamples(list: SampleMeta[]): SampleMeta[] {
  return [...list].sort((a, b) => {
    const pa = SAMPLE_PRIORITY[a.id] ?? 99
    const pb = SAMPLE_PRIORITY[b.id] ?? 99
    return pa !== pb ? pa - pb : a.id.localeCompare(b.id)
  })
}

function makeManualEmptyQuote(): Quote {
  return {
    document_type: 'estimate',
    vendor_type: 'other',
    line_items: [
      {
        id: 'r1',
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
    subtotal_stated: null,
    tax_lines: [],
    discount: null,
    total_stated: null,
    gstin_present: null,
    terms: { warranty: null, timeline: null, payment: null, old_parts: null },
    language: 'en-IN',
  }
}

export default function App() {
  const [topView, setTopView] = useState<'audit' | 'compare'>('audit')
  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [samples, setSamples] = useState<SampleMeta[]>([])
  const [activeSampleId, setActiveSampleId] = useState<string | null>(null)
  const [uploadedFile, setUploadedFile] = useState<File | null>(null)
  const [imagePreviewUrl, setImagePreviewUrl] = useState<string | null>(null)
  const [zoomed, setZoomed] = useState(false)

  const [lang, setLang] = useState<LangCode>('hi-IN')
  const [analysis, setAnalysis] = useState<AnalyzeResponse | null>(null)
  const [quote, setQuote] = useState<Quote | null>(null)
  const [telemetry, setTelemetry] = useState<TelemetryEvent[]>([])
  const [loadingStage, setLoadingStage] = useState<string | null>(null)
  const [reauditing, setReauditing] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [inputErrors, setInputErrors] = useState<Record<string, string>>({})
  const [auditStale, setAuditStale] = useState(false)

  const [deckTab, setDeckTab] = useState<'findings' | 'questions' | 'rehearse'>('findings')
  const [rehearseRowId, setRehearseRowId] = useState<string | null>(null)
  const [rehearseFocusSignal, setRehearseFocusSignal] = useState(0)
  const [highlightedRowIds, setHighlightedRowIds] = useState<string[]>([])
  const [verdictSpeech, setVerdictSpeech] = useState<VerdictSpeakResponse | null>(null)
  const [verdictSpeaking, setVerdictSpeaking] = useState(false)
  const [loadingElapsedSecs, setLoadingElapsedSecs] = useState(0)
  const [docSessionId, setDocSessionId] = useState(0)

  const debounceRef = useRef<number | null>(null)
  const analyzeAbortRef = useRef<AbortController | null>(null)
  const auditAbortRef = useRef<AbortController | null>(null)
  const voiceAbortRef = useRef<AbortController | null>(null)
  const analyzeSeqRef = useRef(0)
  const auditSeqRef = useRef(0)
  const voiceSeqRef = useRef(0)
  const invalidateVerdict = useCallback(() => {
    voiceAbortRef.current?.abort()
    voiceAbortRef.current = null
    ++voiceSeqRef.current
    setVerdictSpeaking(false)
    setVerdictSpeech(null)
  }, [])
  const objectUrlRef = useRef<string | null>(null)
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const cameraInputRef = useRef<HTMLInputElement | null>(null)
  const deckSectionRef = useRef<HTMLElement | null>(null)
  const langRef = useRef<LangCode>(lang)

  const isLiveMode = Boolean(health && health.mode === 'live' && health.key_configured)

  useEffect(() => {
    langRef.current = lang
  }, [lang])

  useEffect(() => {
    if (!loadingStage) return
    const started = Date.now()
    const id = window.setInterval(() => {
      setLoadingElapsedSecs(Math.max(1, Math.floor((Date.now() - started) / 1000)))
    }, 1000)
    return () => {
      window.clearInterval(id)
      setLoadingElapsedSecs(0)
    }
  }, [loadingStage])

  useEffect(() => {
    return () => {
      if (debounceRef.current) window.clearTimeout(debounceRef.current)
      analyzeAbortRef.current?.abort()
      auditAbortRef.current?.abort()
      voiceAbortRef.current?.abort()
      if (objectUrlRef.current) URL.revokeObjectURL(objectUrlRef.current)
    }
  }, [])

  const setPreviewSafely = useCallback((nextUrl: string | null, isObjectUrl: boolean) => {
    if (objectUrlRef.current) {
      URL.revokeObjectURL(objectUrlRef.current)
      objectUrlRef.current = null
    }
    if (isObjectUrl && nextUrl) {
      objectUrlRef.current = nextUrl
    }
    setImagePreviewUrl(nextUrl)
  }, [])

  const handleSelectSample = useCallback(
    async (sample: SampleMeta) => {
      analyzeAbortRef.current?.abort()
      auditAbortRef.current?.abort()
      if (debounceRef.current) window.clearTimeout(debounceRef.current)
      const controller = new AbortController()
      analyzeAbortRef.current = controller
      const seq = ++analyzeSeqRef.current

      setLoadingStage('Checking sample charges…')
      setError(null)
      setInputErrors({})
      setAuditStale(false)
      setActiveSampleId(sample.id)
      setDocSessionId((n) => n + 1)
      setUploadedFile(null)
      setPreviewSafely(sample.image_url, false)
      setAnalysis(null)
      invalidateVerdict()
      ++auditSeqRef.current
      setReauditing(false)
      setQuote(null)
      setTelemetry([])
      setRehearseRowId(null)
      setHighlightedRowIds([])

      try {
        const res = await analyzeSample(sample.id, langRef.current, controller.signal)
        if (seq !== analyzeSeqRef.current) return
        setAnalysis(res)
        setQuote(res.quote)
        setTelemetry(res.telemetry)
        setDeckTab('findings')
      } catch (err: unknown) {
        if (seq !== analyzeSeqRef.current || (err instanceof DOMException && err.name === 'AbortError')) return
        setError(err instanceof Error ? err.message : 'Could not analyze sample')
      } finally {
        if (seq === analyzeSeqRef.current) setLoadingStage(null)
      }
    },
    [setPreviewSafely, invalidateVerdict],
  )

  useEffect(() => {
    const controller = new AbortController()
    fetchHealth(controller.signal)
      .then(setHealth)
      .catch(() => {})
    fetchSamples(controller.signal)
      .then((list) => {
        const ordered = sortSamples(list)
        setSamples(ordered)
        if (ordered.length > 0) {
          void handleSelectSample(ordered[0])
        }
      })
      .catch((err: unknown) => {
        if (err instanceof DOMException && err.name === 'AbortError') return
        setError(err instanceof Error ? err.message : 'Backend unreachable')
      })
    return () => controller.abort()
  }, [handleSelectSample])

  async function handleFileSelected(file: File, force = false) {
    analyzeAbortRef.current?.abort()
    auditAbortRef.current?.abort()
    if (debounceRef.current) window.clearTimeout(debounceRef.current)
    const controller = new AbortController()
    analyzeAbortRef.current = controller
    const seq = ++analyzeSeqRef.current

    setError(null)
    setInputErrors({})
    setAuditStale(false)
    setActiveSampleId(null)
    setDocSessionId((n) => n + 1)
    setUploadedFile(file)
    setPreviewSafely(file.type.startsWith('image/') ? URL.createObjectURL(file) : null, file.type.startsWith('image/'))
    setAnalysis(null)
    invalidateVerdict()
    ++auditSeqRef.current
    setReauditing(false)
    setQuote(null)
    setTelemetry([])
    setRehearseRowId(null)

    if (!isLiveMode) {
      // Honest up-front fixture demo fallback (no futile API call or backend-env error leak)
      setError('Live OCR extraction is disabled in Fixture Demo Mode. Enter items manually beside your image or choose a preloaded sample above.')
      return
    }

    setLoadingStage('Reading the document and checking the charges…')
    try {
      const res = await analyzeFile(file, langRef.current, force, controller.signal)
      if (seq !== analyzeSeqRef.current) return
      setAnalysis(res)
      setQuote(res.quote)
      setTelemetry(res.telemetry)
      setDeckTab('findings')
    } catch (err: unknown) {
      if (seq !== analyzeSeqRef.current || (err instanceof DOMException && err.name === 'AbortError')) return
      const msg = err instanceof Error ? err.message : 'Upload failed'
      setError(msg.includes('BHAAV_MODE=fixture') ? 'Live OCR extraction is disabled in Fixture Demo Mode. Enter items manually beside your photo.' : msg)
    } finally {
      if (seq === analyzeSeqRef.current) setLoadingStage(null)
    }
  }

  function handleQuoteEdited(nextQuote: Quote) {
    invalidateVerdict()
    auditAbortRef.current?.abort()
    ++auditSeqRef.current
    setAuditStale(true)
    setReauditing(false)
    setQuote(nextQuote)
    if (debounceRef.current) window.clearTimeout(debounceRef.current)

    const { normalized, errors } = validateAndNormalizeQuote(nextQuote)
    setInputErrors(errors)
    if (Object.keys(errors).length > 0) {
      setError(Object.values(errors)[0])
      return
    }

    // Clear prior validation error immediately while scheduling fresh server audit
    setError(null)
    debounceRef.current = window.setTimeout(async () => {
      auditAbortRef.current?.abort()
      const controller = new AbortController()
      auditAbortRef.current = controller
      const seq = ++auditSeqRef.current
      setReauditing(true)
      try {
        const nextAudit = await reauditQuote(normalized, langRef.current, activeSampleId, controller.signal)
        if (seq !== auditSeqRef.current) return
        setError(null)
        setAuditStale(false)
        setAnalysis((prev) =>
          prev
            ? { ...prev, quote: normalized, audit: nextAudit }
            : {
                sample_id: null,
                preflight: {
                  is_quote_document: null,
                  is_legible: null,
                  is_cropped: null,
                  totals_visible: null,
                  writing_style: null,
                  writing_style_confidence: null,
                  proceed_recommended: true,
                  warnings: [],
                  source: 'abstain',
                },
                quote: normalized,
                audit: nextAudit,
                telemetry: nextAudit.telemetry,
              },
        )
        setTelemetry((prev) => [...prev.slice(-6), ...nextAudit.telemetry])
      } catch (err: unknown) {
        if (seq !== auditSeqRef.current || (err instanceof DOMException && err.name === 'AbortError')) return
        setAuditStale(true)
        setError(err instanceof Error ? err.message : 'Re-audit failed')
      } finally {
        if (seq === auditSeqRef.current) setReauditing(false)
      }
    }, 500)
  }

  async function handleLangSwitch(nextLang: LangCode) {
    setLang(nextLang)
    langRef.current = nextLang
    if (!quote || auditStale) return
    const { normalized, errors } = validateAndNormalizeQuote(quote)
    if (Object.keys(errors).length > 0) return

    auditAbortRef.current?.abort()
    const controller = new AbortController()
    auditAbortRef.current = controller
    const seq = ++auditSeqRef.current
    setReauditing(true)
    try {
      const nextAudit = await reauditQuote(normalized, nextLang, activeSampleId, controller.signal)
      if (seq !== auditSeqRef.current) return
      setError(null)
      setAuditStale(false)
      setAnalysis((prev) => (prev ? { ...prev, audit: nextAudit } : prev))
    } catch (err: unknown) {
      if (seq !== auditSeqRef.current || (err instanceof DOMException && err.name === 'AbortError')) return
      setAuditStale(true)
      setError(err instanceof Error ? err.message : 'Could not update language')
    } finally {
      if (seq === auditSeqRef.current) setReauditing(false)
    }
  }

  function handleStartManualEntry(keepAttachedPhoto = false) {
    analyzeAbortRef.current?.abort()
    auditAbortRef.current?.abort()
    if (debounceRef.current) window.clearTimeout(debounceRef.current)
    ++analyzeSeqRef.current
    ++auditSeqRef.current

    const blank = makeManualEmptyQuote()
    setActiveSampleId(null)
    setDocSessionId((n) => n + 1)
    if (!keepAttachedPhoto) {
      setUploadedFile(null)
      setPreviewSafely(null, false)
    }
    setAnalysis(null)
    setTelemetry([])
    setRehearseRowId(null)
    setHighlightedRowIds([])
    invalidateVerdict()
    setDeckTab('findings')
    setError(null)
    setInputErrors({})
    setAuditStale(false)
    handleQuoteEdited(blank)
  }

  const sourceCardRef = useRef<HTMLDivElement | null>(null)

  async function handleSpeakVerdict(targetLang: LangCode) {
    if (!quote || auditStale || verdictSpeaking) return
    const { normalized, errors } = validateAndNormalizeQuote(quote)
    if (Object.keys(errors).length > 0) return
    voiceAbortRef.current?.abort()
    const controller = new AbortController()
    voiceAbortRef.current = controller
    const seq = ++voiceSeqRef.current
    setVerdictSpeaking(true)
    try {
      const res = await speakVerdictApi(normalized, targetLang, controller.signal)
      if (seq !== voiceSeqRef.current) return
      setVerdictSpeech(res)
      if (res.telemetry.length) {
        setTelemetry((prev) => [...prev.slice(-8), ...res.telemetry])
      }
    } catch (err: unknown) {
      if (seq !== voiceSeqRef.current || (err instanceof DOMException && err.name === 'AbortError')) return
      setError(err instanceof Error ? err.message : 'Could not synthesize verdict')
    } finally {
      if (seq === voiceSeqRef.current) setVerdictSpeaking(false)
    }
  }

  function handleHighlightRows(rowIds: string[]) {
    setHighlightedRowIds(rowIds)
    window.requestAnimationFrame(() => {
      sourceCardRef.current?.scrollIntoView({ block: 'nearest' })
    })
  }

  function handleRehearseRow(item: LineItem, _flag?: RowFlag) {
    setHighlightedRowIds([item.id])
    setRehearseRowId(item.id)
    setDeckTab('rehearse')
    setRehearseFocusSignal((n) => n + 1)
    window.requestAnimationFrame(() => {
      deckSectionRef.current?.scrollIntoView({ block: 'start' })
    })
  }

  const audit = analysis?.audit
  const preflight = analysis?.preflight

  const normalizedQuoteState = useMemo(
    () => (quote ? validateAndNormalizeQuote(quote) : null),
    [quote],
  )

  const liveRehearseRow = useMemo(() => {
    if (!quote || !audit) return null
    const flagMap = new Map(audit.row_flags.map((f) => [f.row_id, f]))
    const isEligible = (item: LineItem) => {
      if (!item.readable) return false
      const flag = flagMap.get(item.id)
      return Boolean(flag && !['clear', 'unreadable', 'abstain'].includes(flag.label))
    }
    if (rehearseRowId) {
      const match = quote.line_items.find((i) => i.id === rehearseRowId)
      if (match && isEligible(match)) return match
      return null
    }
    return quote.line_items.find(isEligible) ?? null
  }, [quote, audit, rehearseRowId])

  const liveRehearseFlag = useMemo(() => {
    if (!audit || !liveRehearseRow) return undefined
    return audit.row_flags.find((f) => f.row_id === liveRehearseRow.id)
  }, [audit, liveRehearseRow])

  const liveRehearseNormalizedAmount = useMemo(() => {
    if (!liveRehearseRow || !normalizedQuoteState) return null
    const normItem = normalizedQuoteState.normalized.line_items.find((i) => i.id === liveRehearseRow.id)
    return normItem?.amount ?? null
  }, [liveRehearseRow, normalizedQuoteState])

  const redMathCount = useMemo(
    () => (audit ? audit.math_findings.filter((f) => f.severity === 'red').length : 0),
    [audit],
  )
  const amberMathCount = useMemo(
    () => (audit ? audit.math_findings.filter((f) => f.severity === 'amber').length : 0),
    [audit],
  )

  const mathDiscrepancyDisplay = audit?.math_discrepancy_total
  const mathDiscrepancyConflict = Boolean(audit?.math_discrepancy_conflict)
  const clarifyExposureDisplay = audit?.clarify_exposure_total
  const hasClarifications = Boolean(clarifyExposureDisplay && /[1-9]/.test(clarifyExposureDisplay))
  const unreadableCount = useMemo(
    () =>
      quote
        ? quote.line_items.filter(
            (i) => i.item_type !== 'tax' && i.item_type !== 'discount' && (!i.readable || i.amount === null),
          ).length
        : 0,
    [quote],
  )
  const clarifyRowCount = useMemo(
    () =>
      audit
        ? audit.row_flags.filter(
            (f) => !['clear', 'abstain', 'unreadable', 'math_mismatch'].includes(f.label),
          ).length
        : 0,
    [audit],
  )
  const boxedItems = useMemo(
    () =>
      quote
        ? quote.line_items
            .map((item, idx) => ({ item, rowNum: idx + 1 }))
            .filter(({ item }) => Array.isArray(item.bbox_norm) && item.bbox_norm.length === 4)
        : [],
    [quote],
  )

  function handleStageClick(e: React.MouseEvent<HTMLDivElement>) {
    if (boxedItems.length === 0) return
    const rect = e.currentTarget.getBoundingClientRect()
    if (rect.width <= 0 || rect.height <= 0) return
    const nx = (e.clientX - rect.left) / rect.width
    const ny = (e.clientY - rect.top) / rect.height
    const match = boxedItems.find(({ item }) => {
      const [x1, y1, x2, y2] = item.bbox_norm!
      return nx >= x1 && nx <= x2 && ny >= y1 && ny <= y2
    })
    if (match) {
      setHighlightedRowIds([match.item.id])
    }
  }

  const verdictHeadline = useMemo(() => {
    if (!quote || !audit) return null
    if (auditStale || reauditing) return 'The verdict is paused until the edited amounts are checked.'
    if (audit.verdict_en && audit.verdict_en.trim()) return audit.verdict_en
    if (audit.math_status === 'inconclusive') {
      return 'Fill in the missing amounts to check the total.'
    }
    if (mathDiscrepancyConflict) {
      return 'Multiple calculations conflict on this bill. Review each flagged check before paying.'
    }
    if (redMathCount > 0) {
      return mathDiscrepancyDisplay && /[1-9]/.test(mathDiscrepancyDisplay)
        ? `The figures differ by ₹${mathDiscrepancyDisplay}.`
        : 'Review the flagged calculations before confirming the bill.'
    }
    if (amberMathCount > 0) return 'Review the highlighted items before confirming.'
    return 'No arithmetic mismatch found.'
  }, [quote, audit, auditStale, reauditing, mathDiscrepancyConflict, redMathCount, amberMathCount, mathDiscrepancyDisplay])

  const showEmptyOrManualFallback =
    !loadingStage &&
    ((analysis !== null && (!quote || quote.line_items.length === 0) && preflight?.proceed_recommended !== false) ||
      (error !== null && uploadedFile !== null && !quote))

  return (
    <div className="app-shell">
      <header className="topbar">
        <div>
          <div className="brand-wrap">
            <h1 className="brand-title">BHAAV</h1>
            <span className="brand-devanagari">भाव</span>
          </div>
          <p className="brand-tag">
            Check quote totals and GST, then ask for a breakdown in Hindi or English.
          </p>
        </div>

        <div className="topbar-controls">
          <div className="mode-tabs">
            <button
              type="button"
              aria-pressed={topView === 'audit'}
              className={`mode-tab ${topView === 'audit' ? 'active' : ''}`}
              onClick={() => setTopView('audit')}
            >
              Audit quote
            </button>
            <button
              type="button"
              aria-pressed={topView === 'compare'}
              className={`mode-tab ${topView === 'compare' ? 'active' : ''}`}
              onClick={() => setTopView('compare')}
            >
              Compare bills
            </button>
          </div>
          {health && (
            <span className={`status-pill ${isLiveMode ? 'live' : ''}`}>
              <span className="status-dot" />
              {isLiveMode ? 'Live Sarvam' : 'Fixture Demo Mode'}
            </span>
          )}
        </div>
      </header>

      {topView === 'compare' ? (
        <CompareView isLiveMode={isLiveMode} />
      ) : (
        <>
          <section className="intake-bar">
            <label className="mobile-samples">
              Try a sample
              <select
                value={activeSampleId ?? ''}
                onChange={(event) => {
                  const sample = samples.find(s => s.id === event.target.value)
                  if (sample) void handleSelectSample(sample)
                }}
              >
                <option value="" disabled>Choose a sample</option>
                {samples.map(s => <option key={s.id} value={s.id}>{s.title.replace(/\s*\(DEMO-\d+\)$/, '')}</option>)}
              </select>
            </label>
            <div className="sample-switcher">
              <div className="sample-strip" role="group" aria-label="Preloaded sample quotes">
                {samples.map((s) => (
                  <button
                    key={s.id}
                    type="button"
                    aria-pressed={activeSampleId === s.id}
                    className={`sample-tab ${activeSampleId === s.id ? 'active' : ''}`}
                    onClick={() => void handleSelectSample(s)}
                  >
                    <span className="sample-tab-title">{s.title}</span>
                    <span className="vendor-chip">{s.vendor_type}</span>
                  </button>
                ))}
              </div>
              {activeSampleId && (
                <p className="sample-active-desc">
                  {samples.find((s) => s.id === activeSampleId)?.description}
                </p>
              )}
            </div>

            <div
              className="upload-box"
              onClick={() => (isLiveMode ? fileInputRef.current?.click() : handleStartManualEntry())}
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault()
                const f = e.dataTransfer.files[0]
                if (f) void handleFileSelected(f)
              }}
            >
              <input
                ref={fileInputRef}
                type="file"
                accept="image/png,image/jpeg,application/pdf"
                style={{ display: 'none' }}
                onChange={(e) => {
                  const f = e.target.files?.[0]
                  if (f) void handleFileSelected(f)
                  e.target.value = ''
                }}
              />
              <input
                ref={cameraInputRef}
                type="file"
                accept="image/*"
                capture="environment"
                style={{ display: 'none' }}
                onChange={(e) => {
                  const f = e.target.files?.[0]
                  if (f) void handleFileSelected(f)
                  e.target.value = ''
                }}
              />
              {isLiveMode ? (
                <>
                  <strong>Upload Your Estimate</strong>
                  <span>PNG, JPEG, or PDF (≤ 8 MB) · or drop here</span>
                  <div className="upload-actions">
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      onClick={(e) => {
                        e.stopPropagation()
                        fileInputRef.current?.click()
                      }}
                    >
                      Choose File
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      onClick={(e) => {
                        e.stopPropagation()
                        cameraInputRef.current?.click()
                      }}
                    >
                      Camera
                    </button>
                  </div>
                </>
              ) : (
                <>
                  <strong>Fixture Demo Mode</strong>
                  <span>Live OCR uploads are off in demo mode</span>
                  <div className="upload-actions">
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      onClick={(e) => {
                        e.stopPropagation()
                        handleStartManualEntry()
                      }}
                    >
                      Enter Items Manually
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      title="Attach a local image for side-by-side manual entry"
                      onClick={(e) => {
                        e.stopPropagation()
                        fileInputRef.current?.click()
                      }}
                    >
                      View Photo
                    </button>
                    <button
                      type="button"
                      className="btn btn-sm"
                      title="Snap a photo with your phone camera for side-by-side manual entry"
                      onClick={(e) => {
                        e.stopPropagation()
                        cameraInputRef.current?.click()
                      }}
                    >
                      Camera
                    </button>
                  </div>
                </>
              )}
            </div>
          </section>

          {loadingStage && (
            <div className="banner amber" role="status">
              <span>{loadingStage}</span>
              {loadingElapsedSecs > 0 && (
                <span className="badge amber" style={{ fontFamily: 'var(--mono)' }}>
                  {loadingElapsedSecs}s elapsed
                </span>
              )}
            </div>
          )}
          {error && <div className="banner red" role="alert">
              {error}
              {quote && auditStale && !Object.keys(inputErrors).length && (
                <button type="button" className="btn" onClick={() => handleQuoteEdited(quote)}>Retry checks</button>
              )}
              {!samples.length && <button className="btn" type="button" onClick={() => window.location.reload()}>Retry connection</button>}
            </div>}

          {preflight && (!preflight.proceed_recommended || preflight.warnings.length > 0) && (
            <div className="banner amber">
              <div>
                <strong>Clef Visual Pre-Flight:</strong> {preflight.warnings.join('; ') || 'Document quality warning.'}
              </div>
              {!preflight.proceed_recommended && uploadedFile && isLiveMode && (
                <button
                  type="button"
                  className="btn btn-primary btn-sm"
                  onClick={() => void handleFileSelected(uploadedFile, true)}
                >
                  Try Anyway
                </button>
              )}
            </div>
          )}

          {showEmptyOrManualFallback && (
            <div className="banner amber">
              <div>
                <strong>
                  {isLiveMode
                    ? 'No line items were extracted automatically.'
                    : 'Ready for manual entry beside your uploaded photo.'}
                </strong>{' '}
                {isLiveMode
                  ? 'You can retry extraction or enter rows manually.'
                  : 'Enter rows manually to run deterministic math and rule checks.'}
              </div>
              <div style={{ display: 'flex', gap: 8 }}>
                {isLiveMode && uploadedFile && (
                  <button
                    type="button"
                    className="btn btn-sm"
                    onClick={() => void handleFileSelected(uploadedFile, true)}
                  >
                    Retry Extract
                  </button>
                )}
                <button type="button" className="btn btn-primary btn-sm" onClick={() => handleStartManualEntry(Boolean(uploadedFile))}>
                  Enter Items Manually
                </button>
              </div>
            </div>
          )}

          {quote && audit && quote.line_items.length > 0 && (
            <>
              {verdictHeadline && (
                <div className={`verdict-strip ${auditStale ? 'suspended-panel' : ''}`}>
                  <div className="verdict-copy">
                    <strong>{verdictHeadline}</strong>
                    <span>{auditStale ? 'Check the edited line before using the reply.' : 'Check the figures against the bill before sending your WhatsApp reply.'}</span>
                  </div>
                  <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', alignItems: 'center' }}>
                    <button
                      type="button"
                      className="btn btn-sm"
                      disabled={auditStale || verdictSpeaking}
                      onClick={() => void handleSpeakVerdict('hi-IN')}
                    >
                      {verdictSpeaking ? 'Preparing…' : isLiveMode ? 'Hear in Hindi (सुनें)' : 'Read in Hindi (हिंदी)'}
                    </button>
                    <button
                      type="button"
                      className="btn btn-primary btn-sm"
                      disabled={auditStale}
                      onClick={() => {
                        setDeckTab('questions')
                        deckSectionRef.current?.focus({ preventScroll: true })
                        deckSectionRef.current?.scrollIntoView({ block: 'start' })
                      }}
                    >
                      WhatsApp Reply
                    </button>
                  </div>
                  {verdictSpeech && (
                    <div className="verdict-audio-box">
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                        <strong>{verdictSpeech.audio_base64 ? 'Spoken verdict' : 'Verdict text'} ({verdictSpeech.lang === 'hi-IN' ? 'हिंदी' : 'English'})</strong>
                        <span className="badge grey">
                          {verdictSpeech.audio_base64 ? `Bulbul (${verdictSpeech.source})` : 'Fixture script (live voice uses Bulbul v4 Flash)'}
                        </span>
                      </div>
                      <p style={{ margin: '6px 0 0', fontSize: '0.86rem' }}>{verdictSpeech.script}</p>
                      {verdictSpeech.audio_base64 && verdictSpeech.audio_mime && (
                        <audio
                          controls
                          autoPlay
                          src={`data:${verdictSpeech.audio_mime};base64,${verdictSpeech.audio_base64}`}
                          style={{ width: '100%', height: 34, marginTop: 8 }}
                        />
                      )}
                    </div>
                  )}
                </div>
              )}

              <nav className="mobile-jumps" aria-label="Audit shortcuts">
                <button type="button" className="btn" onClick={() => {
                  const heading = document.getElementById('ledger-heading')
                  heading?.focus({ preventScroll: true })
                  heading?.scrollIntoView({ block: 'start' })
                }}>Check items</button>
                <button type="button" className="btn" onClick={() => {
                    setDeckTab('findings')
                    deckSectionRef.current?.focus({ preventScroll: true })
                    deckSectionRef.current?.scrollIntoView({ block: 'start' })
                  }}>View findings</button>
              </nav>
              <section className={`summary-bar ${auditStale ? 'suspended-panel' : ''}`}>
                <div className="kpi-card">
                  <div className="kpi-label">Stated Quote Total</div>
                  <div className="kpi-value">
                    {quote.total_stated ? `₹${quote.total_stated}` : '—'}
                  </div>
                  <div className="kpi-sub">
                    {quote.line_items.length} line item(s), {quote.vendor_type}
                  </div>
                </div>
                <div className="kpi-card">
                  <div className="kpi-label">Arithmetic Check</div>
                  <div
                    className={`kpi-value ${
                      redMathCount > 0
                        ? 'red'
                        : audit.math_status === 'inconclusive' || amberMathCount > 0
                          ? 'amber'
                          : 'green'
                    }`}
                  >
                    {redMathCount > 0
                      ? mathDiscrepancyConflict
                        ? 'Conflicting checks'
                        : mathDiscrepancyDisplay
                          ? `₹${mathDiscrepancyDisplay}`
                          : `${redMathCount} checks failed`
                      : audit.math_status === 'inconclusive'
                        ? 'Inconclusive'
                        : amberMathCount > 0
                          ? `${amberMathCount} Check(s)`
                          : 'Verified OK'}
                  </div>
                  <div className="kpi-sub">
                    {redMathCount > 0
                      ? mathDiscrepancyConflict
                        ? `${redMathCount} conflicting checks (combined sum withheld)`
                        : unreadableCount > 0
                          ? `${redMathCount} confirmed error(s); ${unreadableCount} unreadable row(s) — subtotal unverified`
                          : `${redMathCount} mismatch(es)${amberMathCount ? `, ${amberMathCount} amber check(s)` : ''} (not confirmed savings)`
                      : audit.math_status === 'inconclusive'
                        ? `${unreadableCount || 1} unreadable or incomplete row(s)`
                        : amberMathCount > 0
                          ? 'No red mismatch; review amber check'
                          : 'Readable arithmetic reconciles'}
                  </div>
                </div>
                <div className="kpi-card">
                  <div className="kpi-label">Items to Clarify</div>
                  <div className={`kpi-value ${clarifyRowCount === 0 ? 'green' : ''}`}>
                    {clarifyRowCount > 0 ? `${clarifyRowCount} item${clarifyRowCount === 1 ? '' : 's'}` : 'None flagged'}
                  </div>
                  <div className="kpi-sub">
                    {hasClarifications
                      ? `Covers ₹${clarifyExposureDisplay} in quoted lines — ask for specs/breakup (not a math error or savings)`
                      : 'No vague or missing-spec rows flagged'}
                  </div>
                </div>
                <div className="kpi-card">
                  <div className="kpi-label">India Rule &amp; Term Checks</div>
                  <div className="kpi-value">
                    {audit.rule_findings.length + audit.quote_flags.length}
                  </div>
                  <div className="kpi-sub">Statutory &amp; omission notes</div>
                </div>
              </section>

              <section className="workspace-grid">
                <div className="card" ref={sourceCardRef}>
                  <div className="card-header">
                    <div>
                      <h2 className="card-title">Source Document</h2>
                      <span className="card-sub">
                        Click a row or finding to light up its bounding box on the bill
                      </span>
                    </div>
                    {imagePreviewUrl && (
                      <button
                        type="button"
                        className="btn btn-sm"
                        onClick={() => setZoomed((z) => !z)}
                      >
                        {zoomed ? 'Fit' : 'Zoom'}
                      </button>
                    )}
                  </div>
                  <div className={`image-frame ${zoomed ? 'zoomed' : ''}`}>
                    {imagePreviewUrl ? (
                      <div className="image-overlay-stage" onClick={handleStageClick}>
                        <img src={imagePreviewUrl} alt="Uploaded estimate source" />
                        {boxedItems.map(({ item }) => {
                          const [x1, y1, x2, y2] = item.bbox_norm!
                          const flag = audit.row_flags.find((f) => f.row_id === item.id)
                          const isSelected = highlightedRowIds.includes(item.id)
                          const tone = !item.readable
                            ? 'grey'
                            : flag?.severity === 'red'
                              ? 'red'
                              : flag?.severity === 'amber'
                                ? 'amber'
                                : 'neutral'
                          return (
                            <span
                              key={item.id}
                              aria-hidden="true"
                              className={`bbox-rect bbox-${tone} ${isSelected ? 'active' : ''}`}
                              style={{
                                left: `${x1 * 100}%`,
                                top: `${y1 * 100}%`,
                                width: `${Math.max(2, (x2 - x1) * 100)}%`,
                                height: `${Math.max(1, (y2 - y1) * 100)}%`,
                              }}
                            />
                          )
                        })}
                      </div>
                    ) : (
                      <p className="card-sub" style={{ padding: 32 }}>
                        No inline image preview — inspect or edit the ledger on the right.
                      </p>
                    )}
                  </div>
                  {imagePreviewUrl && boxedItems.length > 0 && (
                    <div className="bbox-chips" role="group" aria-label="Locate line items on bill">
                      {boxedItems.map(({ item, rowNum }) => {
                        const isSelected = highlightedRowIds.includes(item.id)
                        const labelText = item.description.trim() || 'Unreadable line'
                        return (
                          <button
                            key={item.id}
                            type="button"
                            aria-pressed={isSelected}
                            aria-label={`Highlight row ${rowNum}: ${labelText} on bill`}
                            className={`bbox-chip ${isSelected ? 'active' : ''}`}
                            onClick={() => setHighlightedRowIds([item.id])}
                          >
                            <span className="bbox-chip-num">{rowNum}</span>
                            <span>{labelText}</span>
                          </button>
                        )
                      })}
                    </div>
                  )}
                  {preflight && (
                    <div className="image-footer">
                      <span>
                        Style: <strong>{preflight.writing_style ?? 'unknown'}</strong>
                      </span>
                      <span>
                        Legibility:{' '}
                        <strong>
                          {preflight.is_legible !== null ? `${Math.round(preflight.is_legible * 100)}%` : '—'}
                        </strong>
                      </span>
                      <span>
                        Pre-flight: <strong>{preflight.source}</strong>
                      </span>
                    </div>
                  )}
                </div>

                <EditableLineItemTable
                  quote={quote}
                  rowFlags={audit.row_flags}
                  reauditing={reauditing}
                  inputErrors={inputErrors}
                  highlightedRowIds={highlightedRowIds}
                  onSelectRow={(rid) => setHighlightedRowIds([rid])}
                  onQuoteChange={handleQuoteEdited}
                  onRehearseRow={handleRehearseRow}
                />
              </section>

              <section ref={deckSectionRef} tabIndex={-1} aria-label="Audit details" className="card">
                <div className="deck-tabs">
                  <button
                    type="button"
                    className={`deck-tab ${deckTab === 'findings' ? 'active' : ''}`}
                    onClick={() => setDeckTab('findings')}
                  >
                    Findings &amp; India Rules ({audit.math_findings.length + audit.rule_findings.length})
                  </button>
                  <button
                    type="button"
                    className={`deck-tab ${deckTab === 'questions' ? 'active' : ''}`}
                    onClick={() => setDeckTab('questions')}
                  >
                    Questions &amp; WhatsApp
                  </button>
                  <button
                    type="button"
                    className={`deck-tab ${deckTab === 'rehearse' ? 'active' : ''}`}
                    onClick={() => setDeckTab('rehearse')}
                  >
                    Rehearse pushback
                  </button>
                </div>

                <div className="deck-body">
                  {deckTab === 'findings' && (
                    <FindingsPanel
                      audit={audit}
                      lineItems={quote.line_items}
                      stale={auditStale}
                      onHighlightRows={handleHighlightRows}
                    />
                  )}
                  {deckTab === 'questions' && (
                    <QuestionsCard
                      key={docSessionId}
                      questions={audit.questions}
                      whatsappDrafts={audit.whatsapp_drafts}
                      whatsappComposer={audit.whatsapp_composer}
                      lineItems={quote.line_items}
                      lang={lang}
                      stale={auditStale}
                      hasInputErrors={Object.keys(inputErrors).length > 0}
                      onLangChange={(next) => void handleLangSwitch(next)}
                    />
                  )}
                  {deckTab === 'rehearse' && (
                    <RehearsalPanel
                      key={`${quote.vendor_type}-${liveRehearseRow?.id ?? 'none'}-${lang}`}
                      vendorType={quote.vendor_type}
                      targetRow={liveRehearseRow}
                      targetFlag={liveRehearseFlag}
                      normalizedAmount={liveRehearseNormalizedAmount}
                      stale={auditStale}
                      lang={lang}
                      isLiveMode={isLiveMode}
                      focusSignal={rehearseFocusSignal}
                      onLangChange={(next) => void handleLangSwitch(next)}
                      onTelemetry={(evts) => setTelemetry((prev) => [...prev.slice(-8), ...evts])}
                    />
                  )}
                </div>
              </section>

              <OutcomeTracker vendorType={quote.vendor_type} />
            </>
          )}

          <TelemetryStrip events={telemetry} />
        </>
      )}

      <footer className="footer-disclaimer">
        Not legal, tax, or financial advice. BHAAV never guesses fair market prices. BHAAV does not store user uploads locally; in Live mode, Sarvam Document AI documentation notes an 8-day default job retention window.
      </footer>
    </div>
  )
}
