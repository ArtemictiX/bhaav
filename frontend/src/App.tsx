import { BILL_TYPES, SUPPORTED_LANGUAGES, type SpeechLangCode, type CompareResult } from './types'
import { lazy, Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { resolveSampleImageUrl, analyzeFile, analyzeSample, confirmDocument, fetchHealth, fetchSamples, reauditQuote, speakVerdictApi } from './api'
import { Header } from './Notebook'
import { AskSahaayak } from './components/AskSahaayak'
import { useSharedBill } from './sharedBill'
import { go, money, usePage } from './navigation'
import './notebook.css'
import { CompareView } from './components/CompareView'
import { BillReveal } from './components/BillReveal'
import garageAudit from './examples/garage.json'
import { NotebookTour } from './components/NotebookTour'
import { BillWalkthrough } from './components/VisualEvidence'
import { FamilyVoicePanel } from './components/FamilyVoicePanel'
import { EditableLineItemTable } from './components/EditableLineItemTable'
import { FindingsPanel } from './components/FindingsPanel'
const OutcomeTracker = lazy(() => import('./components/OutcomeTracker').then(m=>({default:m.OutcomeTracker})))
import { QuestionsCard } from './components/QuestionsCard'
import { CounterProof } from './components/CounterProof'
import { Reminder } from './components/Reminder'
import { PushbackGuide } from './components/PushbackGuide'
import { RehearsalPanel } from './components/RehearsalPanel'
import { VoiceAgentPanel } from './components/VoiceAgentPanel'
import { Sahaayak } from './components/Sahaayak'
import { ServicePlan, type SavedEstimate } from './components/ServicePlan'
import { TelemetryStrip } from './components/TelemetryStrip'
import type {
  AuditResult,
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
import { isAmbiguousNegativeItem, validateAndNormalizeQuote } from './utils/money'

const garage: SampleMeta = {
  id: garageAudit.sample_id, synthetic:true, vendor_type:'garage', title:'Garage estimate',
  description:'Synthetic garage estimate', image_url:'/examples/garage.png',
}

async function recordedVerdict(lang: SpeechLangCode, signal: AbortSignal): Promise<VerdictSpeakResponse> {
  const response = await fetch('/examples/'+lang+'.json', { signal })
  if (!response.ok) throw new Error('Recording unavailable. Please retry.')
  const clip: VerdictSpeakResponse = await response.json()
  if (clip.source !== 'recorded_sample' || clip.lang !== lang || !clip.audio_base64)
    throw new Error('Recording unavailable in this language.')
  return clip
}

const SAMPLE_PRIORITY: Record<string, number> = {
  synthetic_garage: 0,
  synthetic_landlord: 1,
  synthetic_contractor: 2,
  synthetic_hospital: 3,
  synthetic_import: 4,
  synthetic_export: 5,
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

type Box = { item: LineItem; rowNum: number }

function reviewStops(boxes: Box[], audit: AuditResult) {
  return boxes.flatMap(({ item, rowNum }) => {
    // A subtotal discrepancy doesn't establish which individual line is wrong.
    const math = audit.math_findings.find(f => f.row_ids.length === 1 && f.row_ids[0] === item.id &&
      !/TOTAL|ROUNDING|SOURCE/.test(f.code))
    const rule = audit.rule_findings.find(f => f.row_ids.includes(item.id))
    const flag = audit.row_flags.find(f => f.row_id === item.id && !['clear', 'abstain'].includes(f.label))
    const message = !item.readable ? 'Check this unreadable line against the original.' :
      math?.message || rule?.message || flag?.message
    return message ? [{ id: item.id, rowNum, message }] : []
  })
}

function hasBox(item: LineItem) {
  const box = item.bbox_norm
  return Array.isArray(box) && box.length === 4 &&
    box.every(n => Number.isFinite(n) && n >= 0 && n <= 1) &&
    box[0] < box[2] && box[1] < box[3]
}

function RowExcerpt({ src, item, rowNum }: { src: string; item: LineItem; rowNum: number }) {
  const [pageRatio, setPageRatio] = useState<number>()
  const [, top, , bottom] = item.bbox_norm!
  // Keep the full width. OCR can locate just the description and omit the price.
  const heightRatio = pageRatio && pageRatio * (bottom - top) * 1.16
  return (
    <div className="proof-crop-window" style={heightRatio ? {
      aspectRatio: 1 / heightRatio,
      maxWidth: 204 / heightRatio,
    } : undefined}>
      <img
        src={src}
        alt={`Cropped bill excerpt for ${item.description || `row ${rowNum}`}`}
        onLoad={({ currentTarget }) => setPageRatio(currentTarget.naturalHeight / currentTarget.naturalWidth)}
        style={{ transform: `translateY(-${(top + bottom) * 50}%)` }}
      />
    </div>
  )
}

export default function App() {
  const [shared, dismissShare] = useSharedBill()
  const {page,shownPair} = usePage()
  const [verdictLang,setVerdictLang]=useState<SpeechLangCode>("hi-IN")
  const [health, setHealth] = useState<HealthResponse | null>(null)
  const [samples, setSamples] = useState<SampleMeta[]>([garage])
  const [connectionAttempt, setConnectionAttempt] = useState(0)
  const [connectionError, setConnectionError] = useState<string | null>(null)
  const [activeSampleId, setActiveSampleId] = useState<string | null>(null)
  const [sampleUnmodified, setSampleUnmodified] = useState(false)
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

  const [rehearseRowId, setRehearseRowId] = useState<string | null>(null)
  const [rehearseFocusSignal, setRehearseFocusSignal] = useState(0)
  const [highlightedRowIds, setHighlightedRowIds] = useState<string[]>([])
  const [verdictSpeech, setVerdictSpeech] = useState<VerdictSpeakResponse | null>(null)
  const [verdictSpeaking, setVerdictSpeaking] = useState(false)
  const [loadingElapsedSecs, setLoadingElapsedSecs] = useState(0)
  const [docSessionId, setDocSessionId] = useState(0)
  const [practiceNote, setPracticeNote] = useState<string>()
  const [savedEstimate, saveEstimate] = useState<SavedEstimate>()
  const [comparisonVersion, resetComparison] = useState(0)
  const [startWithVisit, setStartWithVisit] = useState(false)
  const [usingSnapshot, setUsingSnapshot] = useState(false)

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
  const [pair,setPair] = useState<CompareResult|null>(null)
  const [proofCount,setProofCount] = useState<number|null>(null)
  const bundledSample = activeSampleId === garage.id || Boolean(activeSampleId && health?.bundled_samples)
  const liveQuote = isLiveMode && !bundledSample
  const hasRecordedSampleAudio = !liveQuote && activeSampleId === 'synthetic_garage' && sampleUnmodified
  const effectiveVerdictLang: SpeechLangCode =
    !liveQuote && !hasRecordedSampleAudio && !['hi-IN', 'en-IN'].includes(verdictLang)
      ? 'hi-IN'
      : verdictLang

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
      setZoomed(false)
      setError(null)
      setInputErrors({})
      setAuditStale(false)
      setActiveSampleId(sample.id)
      setSampleUnmodified(true)
      setDocSessionId((n) => n + 1)
      setUploadedFile(null)
      const instant = sample.id === garage.id
      setPreviewSafely(instant ? garage.image_url : resolveSampleImageUrl(sample.image_url), false)
      setAnalysis(null)
      invalidateVerdict()
      ++auditSeqRef.current
      setReauditing(false)
      setQuote(null)
      setTelemetry([])
      setRehearseRowId(null)
      setHighlightedRowIds([])

      try {
        const res = instant ? structuredClone(garageAudit) as AnalyzeResponse
          : await analyzeSample(sample.id, langRef.current, controller.signal)
        if (seq !== analyzeSeqRef.current) return
        setAnalysis(res)
        setQuote(res.quote)
        setTelemetry(instant ? res.audit.telemetry : res.telemetry)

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
    // Keep connection failures separate from edit errors. Retry only the two reads.
    const { signal } = controller
    const preset = new URLSearchParams(location.search).get('sample')
    if (preset === 'garage' && !analyzeSeqRef.current) void handleSelectSample(garage)
    const healthCheck = fetchHealth(signal).then(status => {
      if (!signal.aborted) setHealth(status)
      return status
    }).catch(() => {
      if (!signal.aborted) setConnectionError('Could not verify the connection.')
      return null
    })
    const sampleCheck = fetchSamples(signal).then(list => {
      const ordered = sortSamples(list)
      if (!ordered.length) throw new Error('Empty sample list')
      if (!signal.aborted) setSamples([garage, ...ordered.filter(s=>s.id!==garage.id)])
      return ordered
    }).catch(() => {
      if (!signal.aborted) setConnectionError(previous => previous ?? 'Could not load the samples.')
      return []
    })
    void Promise.all([healthCheck, sampleCheck]).then(([status, list]) => {
      if (signal.aborted || (status?.mode !== 'fixture' && !status?.bundled_samples) || analyzeSeqRef.current) return
      const chosen = list.find(s => s.id === 'synthetic_' + preset)
      if (chosen) void handleSelectSample(chosen)
    })
    return () => controller.abort()
  }, [handleSelectSample, connectionAttempt])

  async function handleFileSelected(file: File, force = false) {
    if (!health) { setError('Cannot verify the upload mode. Retry the connection first.'); return }
    if (loadingStage) return
    if ((!['image/jpeg','image/png'].includes(file.type) && !(isLiveMode && file.type === 'application/pdf')) ||
        !file.size || file.size > 8388608) {
      setError(isLiveMode ? 'Choose a JPEG, PNG or PDF up to 8 MB.' : 'Choose a PNG or JPEG up to 8 MB for local entry.')
      return
    }
    const submission = isLiveMode ? confirmDocument(file, force) : null
    if (isLiveMode && !submission) return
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
    setSampleUnmodified(false)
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

    if (!submission) {
      handleStartManualEntry(true)
      return
    }

    setLoadingStage('Checking legibility (Clef), reading charges (Vision), and running arithmetic checks…')
    try {
      const res = await analyzeFile(submission, langRef.current, force, controller.signal)
      if (seq !== analyzeSeqRef.current) return
      setAnalysis(res)
      setQuote(res.quote)
      setTelemetry(res.telemetry)
      if(['','#home','#review'].includes(location.hash))go('review')
    } catch (err: unknown) {
      if (seq !== analyzeSeqRef.current || (err instanceof DOMException && err.name === 'AbortError')) return
      const msg = err instanceof Error ? err.message : 'Upload failed'
      setError(msg.includes('BHAAV_MODE=fixture') ? 'Live OCR extraction is disabled in Fixture Demo Mode. Enter items manually beside your photo.' : msg)
    } finally {
      if (seq === analyzeSeqRef.current) setLoadingStage(null)
    }
  }

  function handleQuoteEdited(nextQuote: Quote, source = activeSampleId) {
    invalidateVerdict()
    setSampleUnmodified(false)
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
        const nextAudit = await reauditQuote(normalized, langRef.current, source, controller.signal)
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
    if (hasRecordedSampleAudio) return // Both question languages are in the unchanged snapshot.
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
    setSampleUnmodified(false)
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

    setError(null)
    setInputErrors({})
    setAuditStale(false)
    go('items')
    setLoadingStage(null)
    handleQuoteEdited(blank, null)
  }

  const sourceCardRef = useRef<HTMLDivElement | null>(null)

  async function handleSpeakVerdict(targetLang: SpeechLangCode) {
    if (!quote || auditStale || verdictSpeaking) return
    const { normalized, errors } = validateAndNormalizeQuote(quote)
    if (Object.keys(errors).length > 0) return
    voiceAbortRef.current?.abort()
    const controller = new AbortController()
    voiceAbortRef.current = controller
    const seq = ++voiceSeqRef.current
    setVerdictSpeaking(true)
    try {
      const res = hasRecordedSampleAudio
        ? await recordedVerdict(targetLang, controller.signal)
        : await speakVerdictApi(normalized, targetLang, controller.signal, bundledSample)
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

  function scrollRowIntoView(rowId: string) {
    window.requestAnimationFrame(() => {
      const tr = document.querySelector(`tr[data-row-id="${CSS.escape(rowId)}"]`)
      if (tr) tr.scrollIntoView({ block: 'nearest', behavior: 'smooth' })
    })
  }

  function selectRowFromBill(rowId: string) {
    setHighlightedRowIds([rowId])
    scrollRowIntoView(rowId)
  }

  function handleHighlightRows(rowIds: string[]) {
    go('items')
    setHighlightedRowIds(rowIds)
    window.requestAnimationFrame(() => {
      if (!rowIds.length || boxedItems.some(({ item }) => item.id === rowIds[0])) {
        sourceCardRef.current?.scrollIntoView({ block: 'start' })
      } else if (rowIds.length > 0) {
        scrollRowIntoView(rowIds[0])
      }
    })
  }

  function handleRehearseRow(item: LineItem, _flag?: RowFlag) {
    setHighlightedRowIds([item.id])
    setRehearseRowId(item.id)
    go('practice')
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
      if (!item.readable || isAmbiguousNegativeItem(item)) return false
      const flag = flagMap.get(item.id)
      return Boolean(flag && !['clear', 'unreadable', 'abstain', 'check_negative'].includes(flag.label))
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
            (i) =>
              isAmbiguousNegativeItem(i) ||
              (i.item_type !== 'tax' && (!i.readable || i.amount === null)),
          ).length
        : 0,
    [quote],
  )
  const hasNegativeReview = useMemo(
    () => Boolean(quote?.line_items.some(isAmbiguousNegativeItem)),
    [quote],
  )
  const clarifyRowCount = useMemo(
    () =>
      audit
        ? audit.row_flags.filter(
            (f) => !['clear', 'abstain', 'unreadable', 'math_mismatch', 'check_negative'].includes(f.label),
          ).length
        : 0,
    [audit],
  )
  const boxedItems = useMemo(
    () =>
      quote
        ? quote.line_items
            .map((item, idx) => ({ item, rowNum: idx + 1 }))
            .filter(({ item }) => hasBox(item))
        : [],
    [quote],
  )
  const selectedProofRow = useMemo(() => {
    if (!boxedItems.length) return null
    return boxedItems.find(({ item }) => highlightedRowIds.includes(item.id)) ?? null
  }, [boxedItems, highlightedRowIds])

  const selectedUnboxedRow = useMemo(() => {
    if (!quote || !highlightedRowIds.length || selectedProofRow) return null
    const idx = quote.line_items.findIndex((i) => highlightedRowIds.includes(i.id))
    return idx >= 0 ? { item: quote.line_items[idx], rowNum: idx + 1 } : null
  }, [quote, highlightedRowIds, selectedProofRow])
  const breakdownCounts = useMemo(() => {
    if (!quote || !audit) return { math: 0, clarify: 0, unreadable: 0, manual: 0, clear: 0, total: 0 }
    const flagMap = new Map(audit.row_flags.map((f) => [f.row_id, f]))
    let math = 0
    let clarify = 0
    let unreadable = 0
    let manual = 0
    let clear = 0
    for (const item of quote.line_items) {
      if (item.item_type === 'tax' || item.item_type === 'discount') continue
      const f = flagMap.get(item.id)
      if (!item.readable || isAmbiguousNegativeItem(item) || f?.label === 'unreadable' || f?.label === 'check_negative') unreadable++
      else if (f?.label === 'math_mismatch') math++
      else if (f?.label === 'clear') clear++
      else if (!f || f.label === 'abstain') manual++
      else clarify++
    }
    return { math, clarify, unreadable, manual, clear, total: math + clarify + unreadable + manual + clear }
  }, [quote, audit])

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
      selectRowFromBill(match.item.id)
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

  const needsQuote = !quote && !loadingStage && !uploadedFile
  const inQuote = page !== 'compare' && page !== 'outcomes'
  const pendingSource = quote?.ocr_review === 'pending'
  const stops = audit && !auditStale && !pendingSource && !reauditing && imagePreviewUrl
    ? reviewStops(boxedItems, audit) : []
  const title = auditStale ? 'Check the entries' : pendingSource ? 'Check the original bill' : mathDiscrepancyConflict ? 'Conflicting checks'
    : redMathCount ? (mathDiscrepancyDisplay ? money(mathDiscrepancyDisplay)+' difference' : redMathCount+' checks failed')
    : unreadableCount || audit?.math_status === 'inconclusive' ? 'Incomplete figures'
    : amberMathCount ? 'Check these charges' : 'Figures match'
  const focusFinding = audit?.math_findings.find(f => f.severity==='red') ?? audit?.math_findings[0]
  const evidence = !auditStale && !mathDiscrepancyConflict && redMathCount===1 && focusFinding?.code==='SUBTOTAL_MISMATCH' ? focusFinding : null
  const counter = evidence?.expected && evidence.actual && evidence.delta && evidence.severity==='red'
    && !pendingSource && !unreadableCount && !reauditing && !amberMathCount && !audit?.credit_total
    && quote?.line_items.every(i=>i.item_type!=='discount' && i.readable && i.amount!=null && !isAmbiguousNegativeItem(i))
    ? {sum:evidence.expected,printed:evidence.actual,difference:evidence.delta} : null
  const sourceRow = !auditStale && redMathCount === 1 && focusFinding?.row_ids.length === 1
    ? boxedItems.find(({ item }) => item.id === focusFinding.row_ids[0]) : undefined
  const eligible = quote?.line_items.filter(i=>i.readable && !isAmbiguousNegativeItem(i) && audit?.row_flags.some(f=>f.row_id===i.id && !['clear','unreadable','abstain','check_negative'].includes(f.label))) ?? []
  const sector = (!auditStale && audit?.resolved_sector) || quote?.vendor_type || 'other'
  const billName = sector !== 'other' ? BILL_TYPES[sector]?.toLowerCase() : 'quote'
  const context = (activeSampleId ? 'Synthetic ' : 'Your ') + (billName || 'quote')
  const callAvailable = health?.call_practice === true && !auditStale && !unreadableCount && !mathDiscrepancyConflict && (
    (audit?.math_findings.length === 1 && focusFinding?.severity === 'red'
      && ['ROW_ARITHMETIC_MISMATCH', 'SUBTOTAL_MISMATCH'].includes(focusFinding.code)
      && !quote?.line_items.some(i => focusFinding.row_ids.includes(i.id) && ['discount','tax'].includes(i.item_type))) ||
      (sector === 'hospital' && !audit?.math_findings.length && audit?.rule_findings.some(f => f.code === 'SEPARATE_CHARGE'))
  )
  const extraSamples = samples.filter(s => ['hospital', 'import', 'export'].includes(s.vendor_type))
  const openSample = (sample: SampleMeta) => {
    if (page !== 'practice') go('review')
    void handleSelectSample(sample)
  }
  if (shared) return <div className="app-shell"><main id="paper">
    <section className="welcome">
      <h1>{shared === 'invalid' ? 'Could not open this photo' : 'Shared bill'}</h1>
      {shared === 'waiting' ? <p role="status">Checking the photo…</p>
        : shared === 'invalid' ? <p role="alert">Share one redacted JPEG or PNG up to 8 MB, or select it from Add a quote.</p>
        : <p>Enter amounts beside your photo. No automatic reading. Only continue if you removed personal details. Entered amounts and descriptions are sent for checking.</p>}
      <div className="tools">
        {shared instanceof Blob && <button className="btn btn-primary" onClick={() => {
          setPreviewSafely(URL.createObjectURL(shared), true)
          handleStartManualEntry(true)
          dismissShare()
        }}>Enter items manually</button>}
        {shared !== 'waiting' && <button className="btn" onClick={dismissShare}>{shared === 'invalid' ? 'Back to BHAAV' : 'Discard photo'}</button>}
      </div>
    </section>
  </main></div>
  return (
    <div className="app-shell">
      <Header page={page} resume={!!quote}>
        <AskSahaayak key={page+'-'+docSessionId} page={page} hasBill={!!quote && !!audit && inQuote}
          held={!!(auditStale || pendingSource || reauditing || loadingStage || mathDiscrepancyConflict || unreadableCount || audit?.math_status==='inconclusive')}
          gap={redMathCount===1 ? audit?.math_discrepancy_total : null}
          live={isLiveMode && health?.ask_available===true}
          pair={page==='compare'?pair:null} proofCount={page==='outcomes'?proofCount:null}
          rows={inQuote?normalizedQuoteState?.normalized.line_items:undefined}
          showItems={id=>{
            const ids=id?[id]:focusFinding?.row_ids ?? []
            handleHighlightRows(ids)
            return ids[0]
          }}/>
      </Header>
      <NotebookTour page={page} resume={shownPair} onExample={() => {
        if (!shownPair) setStartWithVisit(true)
        go('compare')
      }}/>
      <main id="paper" tabIndex={-1}>
        {shownPair && <div hidden={page!=='compare'}><CompareView key={comparisonVersion} onComparison={setPair} isLiveMode={isLiveMode} universal={health?.universal_bills}
          startWithVisit={startWithVisit && comparisonVersion === 0}
          suggestEnabled={page==='compare' && health?.token_factory_available === true}
            saved={savedEstimate} onUseSnapshot={setUsingSnapshot}
            current={!auditStale && !activeSampleId && quote?.line_items.length ? quote : undefined}/></div>}
        {page==='outcomes' && <Suspense fallback={<p role="status">Opening Outcomes…</p>}>
          <OutcomeTracker onProof={setProofCount} vendorType={sector} practiceNote={practiceNote}/>
        </Suspense>}
        <div hidden={!inQuote}>
          {(page==='home' || needsQuote) && <section className={page === 'home' ? 'landing front-page' : 'landing'}>
            <div className="welcome" onDragOver={e=>e.preventDefault()} onDrop={e=>{e.preventDefault();const f=e.dataTransfer.files[0];if(f)void handleFileSelected(f)}}>
              <div className="bill-intro">
                <h1>{page==='practice'?'Choose a quote to practice with.':<>The total didn’t change. <span className="ink-line">The bill did.</span></>}</h1>
                {page === 'home' && <p>Compare your estimate with the final bill. Spot a new fee and ask who approved it.</p>}
              </div>
              {page==='home' ? <BillReveal ready={!loadingStage}
                onCompare={shownPair ? undefined : () => { setStartWithVisit(true); go('compare') }}/>
                : <p>Check an INR bill, ask about unclear fees and compare the final charge with your estimate.</p>}
              <div className="bill-entry">
                <input
                  ref={fileInputRef}
                  type="file"
                  accept={isLiveMode ? "image/png,image/jpeg,application/pdf" : "image/png,image/jpeg"}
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

                <div className="tools">
                  <button disabled={!health || !!loadingStage} className="btn btn-primary" onClick={()=>fileInputRef.current?.click()}><svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="2"><path d="M12 4v16M4 12h16"/></svg>Add a quote</button>
                  <button disabled={!health || !!loadingStage} className="btn" onClick={()=>cameraInputRef.current?.click()}><svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="2"><path d="M2 7h5l2-3h6l2 3h5v13H2Z"/><circle cx="12" cy="13" r="4"/></svg>Camera</button>
                </div>
                <button disabled={!health || !!loadingStage} className="text-action" onClick={()=>handleStartManualEntry()}>Enter items manually</button>
                {quote && <a className="text-action" href="#review">Resume quote</a>}
                {!health ? !connectionError && <small role="status">The electrician and garage examples are ready. Connecting for uploads and edits…</small>
                  : <small>{isLiveMode?'Remove names, QR codes, medical details and shipment IDs before uploading to Sarvam. INR only, up to 8 MB.':'Demo mode. Enter amounts by hand beside a redacted photo. Scanning is off.'}</small>}
                {connectionError && <div className="banner red" role="alert">
                  {connectionError} You can still try the electrician and garage examples.
                  <button className="btn" type="button" onClick={() => {
                    setConnectionError(null)
                    setHealth(null)
                    setConnectionAttempt(n => n + 1)
                  }}>Retry connection</button>
                </div>}
              </div>
            </div>
            <div className="paper-slip">
              <h2>{page === 'home' ? 'Synthetic samples' : 'Try a sample'}</h2>
              {samples.filter(s => !extraSamples.includes(s)).map(s=><button key={s.id} type="button" disabled={(!health && s.id!==garage.id) || !!loadingStage}
                onClick={()=>openSample(s)}>
                <svg viewBox="0 0 24 24" width="23" height="23" fill="none" stroke="currentColor" strokeWidth="1.8" aria-hidden="true">
                  <path d={s.vendor_type==='garage'?'M3 17v-5l3-7h12l3 7v5H3Zm0-6h18M5 17v3m14-3v3M6 14h3m6 0h3':s.vendor_type==='landlord'?'M2 11 12 3l10 8M5 9v12h14V9M10 21v-8h4v8':'M3 4h15v6H3zM18 7h3v6h-9v3M10 16h4v6h-4z'}/>
                </svg>
                {BILL_TYPES[s.vendor_type] ?? s.title}
              </button>)}
              {extraSamples.length > 0 && <details className="more-bills">
                <summary>Hospital and trade bills</summary>
                {extraSamples.map(s => <button key={s.id} type="button" disabled={!health || !!loadingStage}
                  onClick={() => openSample(s)}>
                  <svg viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" strokeWidth="1.8">
                    <path d={s.vendor_type === 'hospital' ? 'M4 22V3h16v19M1 22h22M9 22v-6h6v6M8 9h8m-4-4v8'
                      : s.vendor_type === 'import' ? 'M3 13v8h18v-8M12 2v14M6 10l6 6 6-6'
                      : 'M3 13v8h18v-8M12 16V2M6 8l6-6 6 6'} />
                  </svg>
                  {BILL_TYPES[s.vendor_type]}
                </button>)}
              </details>}
              <small>All samples are synthetic</small>
            </div>
          </section>}
          {page!=='home' && !needsQuote && <nav className="quote-path" aria-label="Quote tasks">
            <a href="#home">New quote</a>
            {(['review','items','reply'] as const).map((p,i)=><a key={p} href={'#'+p} aria-current={page===p?'page':undefined}>{['Review','Items','Reply'][i]}</a>)}
          </nav>}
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
            </div>}

          {page!=='home' && preflight && (!preflight.proceed_recommended || preflight.warnings.length > 0) && (
            <div className="banner amber">
              <div>
                <strong>Document check</strong> {preflight.warnings.join('; ') || 'Document quality warning.'}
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


          {page!=='home' && !!quote && !audit && !loadingStage && !error && <p role="status">Checking the figures…</p>}
          {quote && audit && quote.line_items.length>0 && <>
            {page==='review' && <>
              <div className="review-layout">
                <div className="paper-slip">
                  <h2>{context}</h2>
                  {!auditStale && audit.sector_reason && <small>{audit.sector_reason} <a href="#items">Change bill type</a></small>}
                  <dl>
                    <div><dt>{pendingSource ? 'Unverified total' : 'Stated total'}</dt><dd>{money(quote.total_stated)}</dd></div>
                    {!auditStale && (quote.total_stated == null || audit.credit_total != null) && audit.item_sum != null &&
                      <div><dt>Sum of items before tax and discount</dt><dd>{money(audit.item_sum)}</dd></div>}
                    {!auditStale && audit.credit_total != null &&
                      <div><dt>Credits and discounts</dt><dd>{money(audit.credit_total)}</dd></div>}
                    <div><dt>Line items</dt><dd>{quote.line_items.length}</dd></div>
                    {!auditStale && <><div><dt>Items to clarify</dt><dd>{clarifyRowCount}</dd></div>
                    <div><dt>Rule and term checks</dt><dd>{audit.rule_findings.length+audit.quote_flags.length}</dd></div></>}
                  </dl>
                  {!auditStale && breakdownCounts.total > 0 && (
                    <div className="breakdown-wrap" aria-label="Line item audit breakdown">
                      <div className="breakdown-bar" role="presentation">
                        {breakdownCounts.math > 0 && (
                          <span className="seg seg-red" style={{ flexGrow: breakdownCounts.math }} />
                        )}
                        {breakdownCounts.clarify > 0 && (
                          <span className="seg seg-amber" style={{ flexGrow: breakdownCounts.clarify }} />
                        )}
                        {breakdownCounts.unreadable + breakdownCounts.manual > 0 && (
                          <span className="seg seg-grey" style={{ flexGrow: breakdownCounts.unreadable + breakdownCounts.manual }} />
                        )}
                        {breakdownCounts.clear > 0 && (
                          <span className="seg seg-green" style={{ flexGrow: breakdownCounts.clear }} />
                        )}
                      </div>
                      <div className="breakdown-legend">
                        {breakdownCounts.math > 0 && <span><i className="dot seg-red" />{breakdownCounts.math} math error</span>}
                        {breakdownCounts.clarify > 0 && <span><i className="dot seg-amber" />{breakdownCounts.clarify} to clarify</span>}
                        {breakdownCounts.unreadable > 0 && <span><i className="dot seg-grey" />{breakdownCounts.unreadable} unreadable</span>}
                        {breakdownCounts.manual > 0 && <span><i className="dot seg-grey" />{breakdownCounts.manual} to review manually</span>}
                        {breakdownCounts.clear > 0 && <span><i className="dot seg-green" />{breakdownCounts.clear} clear</span>}
                      </div>
                    </div>
                  )}
                  {hasClarifications && !auditStale && <small>{money(clarifyExposureDisplay)} in items need detail. This amount is not a saving.</small>}
                  <a href="#items" className="text-action">{imagePreviewUrl?'See original and edit items':'Edit items'}</a>
                  {!!stops.length && <button className="text-action" onClick={() => {
                    setZoomed(false)
                    handleHighlightRows([stops[0].id])
                  }}>Inspect flagged lines ({stops.length})</button>}
                </div>
                <section>
                  <h1 aria-live="polite">{title}</h1>
                  {evidence && !pendingSource ? <div className="proof">
                    <p>{activeSampleId && <strong>{context}. </strong>}Ask what explains the gap before paying.</p>
                    <dl><div><dt>Sum of items</dt><dd>{money(evidence.expected)}</dd></div><div><dt>Printed subtotal</dt><dd>{money(evidence.actual)}</dd></div></dl>
                  </div> : <p>{auditStale || mathDiscrepancyConflict || redMathCount>1 ? verdictHeadline : focusFinding?.message || verdictHeadline}</p>}
                  {unreadableCount>0 && <p className="banner amber">{hasNegativeReview ? `Lines need review (${unreadableCount}). Confirm negative figures or unreadable rows against the original before relying on totals.` : `Unreadable lines (${unreadableCount}). Check the original before relying on totals.`}</p>}
                  <div className="tools">
                    {counter && <CounterProof key={JSON.stringify([docSessionId,quote.line_items,counter,effectiveVerdictLang])}
                      {...counter} items={quote.line_items.filter(i=>i.item_type!=='tax')}
                      initial={effectiveVerdictLang} sample={!!activeSampleId} inspect={id=>{
                        setZoomed(false)
                        handleHighlightRows(id ? [id] : [])
                      }} hasImage={!!imagePreviewUrl}/>}
                    <button className={counter?'btn':'btn btn-primary'} disabled={auditStale} onClick={()=>go(pendingSource||unreadableCount||mathDiscrepancyConflict?'items':'reply')}>{pendingSource || unreadableCount || mathDiscrepancyConflict?'Review items':'Prepare reply'}</button>
                    {imagePreviewUrl && !counter && (
                      <button
                        type="button"
                        className="btn"
                        onClick={() => {
                          setZoomed(false)
                          handleHighlightRows(sourceRow ? [sourceRow.item.id] : [])
                        }}
                      >
                        {sourceRow ? `Show row ${sourceRow.rowNum}` : 'Show full bill'}
                      </button>
                    )}
                  </div>
                  <div className="tools">
                    <select className="lang-select" aria-label="Verdict language" value={effectiveVerdictLang} onChange={e=>{invalidateVerdict();setVerdictLang(e.target.value as SpeechLangCode)}}>
                      {SUPPORTED_LANGUAGES.map(l=>{
                        const disabled = !liveQuote && !hasRecordedSampleAudio && !['hi-IN','en-IN'].includes(l.code)
                        return <option key={l.code} disabled={disabled} value={l.code}>{l.name}{disabled?' (live only)':''}</option>
                      })}
                    </select>
                    <button className="btn" disabled={auditStale||verdictSpeaking} onClick={()=>void handleSpeakVerdict(effectiveVerdictLang)}>{verdictSpeaking?'Preparing…':(liveQuote || hasRecordedSampleAudio)?'Listen':'Read verdict'}</button>
                  </div>
                  {verdictSpeech && (
                    <div className="verdict-audio-box">
                      <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
                        <strong>{verdictSpeech.audio_base64 ? 'Spoken verdict' : 'Verdict text'} ({SUPPORTED_LANGUAGES.find(l=>l.code===verdictSpeech.lang)?.native ?? verdictSpeech.lang})</strong>
                        <span className="badge grey">
                          {verdictSpeech.source === 'recorded_sample' ? 'Recorded Bulbul v4 Flash sample'
                            : verdictSpeech.audio_base64 ? `Bulbul (${verdictSpeech.source})`
                            : verdictSpeech.source === 'fixture' ? 'Demo mode'
                            : verdictSpeech.lang !== verdictLang ? 'Translation unavailable. Showing English.'
                            : 'Audio unavailable. Read the verdict below.'}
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
                  {!auditStale && !reauditing && <Reminder key={docSessionId} sample={!!activeSampleId}
                    reason={redMathCount || pendingSource || unreadableCount ? 'clarification' : /invoice/i.test(quote.document_type)?'payment':'estimate'}
                    amount={counter ? money(counter.difference.replace(/^-/,'')) : undefined}/>}
                  {((callAvailable && normalizedQuoteState)
                    || (health?.sahaayak && !auditStale && (health.universal_bills || ['garage','landlord','contractor','hospital','import','export'].includes(sector)))
                    || (!auditStale && normalizedQuoteState && health?.content_studio_available)) && (
                    <details className="notebook-extra">
                      <summary>More tools: practice call, Sahaayak &amp; voice summary</summary>
                      <div className="tools">
                        {callAvailable && normalizedQuoteState && (
                          <VoiceAgentPanel key={`call-${docSessionId}`} quote={normalizedQuoteState.normalized} live={isLiveMode}
                            liveAudio={health?.call_audio===true && !activeSampleId}
                            onNote={setPracticeNote} />
                        )}
                        {health?.sahaayak && !auditStale &&
                          (health.universal_bills || ['garage','landlord','contractor','hospital','import','export'].includes(sector)) &&
                          <Sahaayak key={`sahaayak-${docSessionId}`} sector={sector === 'other' ? 'general' : sector}
                            enabled={isLiveMode && health.samvaad_available === true} />}
                      </div>
                      {!auditStale && normalizedQuoteState && health?.content_studio_available &&
                        <FamilyVoicePanel key={JSON.stringify([docSessionId, normalizedQuoteState.normalized, effectiveVerdictLang, health.content_studio_live])}
                          quote={normalizedQuoteState.normalized} lang={effectiveVerdictLang}
                          live={isLiveMode && health.content_studio_live === true} />}
                    </details>
                  )}

                </section>
              </div>
            </>}
            {page==='review' && health?.universal_bills && !auditStale && normalizedQuoteState &&
              !['landlord','retail','pharmacy'].includes(sector) && !/invoice|final bill/i.test(quote.document_type) &&
              <ServicePlan key={docSessionId} quote={normalizedQuoteState.normalized} synthetic={!!activeSampleId}
                budgetEnabled={!!health.budget_preview} sector={sector}
                previous={savedEstimate} save={next => {
                  if (usingSnapshot) {
                    resetComparison(v => v + 1)
                    setUsingSnapshot(false)
                  }
                  saveEstimate(next)
                }}/>}
            {page==='items' && <>
              <div className="page-title"><h1>Check the items</h1><button disabled={auditStale} className="btn btn-primary" onClick={()=>go('review')}>{auditStale?'Check entries':'Review quote'}</button></div>
              <p className="context">{context}. {imagePreviewUrl?'Select a row to find it on the original.':'Enter the figures exactly as printed.'}</p>
              <section className={imagePreviewUrl?"workspace-grid":"workspace-grid no-photo"}>
                <div className="card" hidden={!imagePreviewUrl} ref={sourceCardRef}>
                  <div className="card-header">
                    <div>
                      <h2 className="card-title">Source Document</h2>
                      <span className="card-sub">
                        {evidence && !highlightedRowIds.length
                          ? `Items add up to ${money(evidence.expected)}. Check the printed subtotal of ${money(evidence.actual)} below.`
                          : 'Select a line to locate it on the document.'}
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
                  <BillWalkthrough stops={stops} selected={selectedProofRow?.item.id}
                    onSelect={id => {
                      setZoomed(false)
                      if (window.innerWidth > 900) selectRowFromBill(id)
                      else setHighlightedRowIds([id])
                    }}/>
                  {imagePreviewUrl && selectedProofRow && (
                    <div className="proof-crop-card" aria-label={`Zoomed excerpt for row ${selectedProofRow.rowNum}`}>
                      <div className="proof-crop-head">
                        <strong>Row {selectedProofRow.rowNum} excerpt</strong>
                        <span>
                          {selectedProofRow.item.description || 'Line item'}
                          {selectedProofRow.item.amount ? ` (${money(selectedProofRow.item.amount)})` : ''}
                        </span>
                      </div>
                      <RowExcerpt key={imagePreviewUrl} src={imagePreviewUrl} {...selectedProofRow} />
                    </div>
                  )}
                  {imagePreviewUrl && selectedUnboxedRow && (
                    <p className="proof-unboxed-note" role="status">
                      No exact line box on the photo for row {selectedUnboxedRow.rowNum} ({selectedUnboxedRow.item.description || 'unnamed'}). Inspect the full document below.
                    </p>
                  )}
                  <div className={`image-frame ${zoomed ? 'zoomed' : ''}`}>
                    {imagePreviewUrl ? (
                      <div className="image-overlay-stage" onClick={handleStageClick}>
                        <img src={imagePreviewUrl} alt="Uploaded estimate source" />
                        {boxedItems.map(({ item, rowNum }) => {
                          const [x1, y1, x2, y2] = item.bbox_norm!
                          const flag = !auditStale && !pendingSource && !reauditing
                            ? audit.row_flags.find((f) => f.row_id === item.id) : undefined
                          const flagged = stops.some(s => s.id === item.id)
                          const isSelected = highlightedRowIds.includes(item.id)
                          const tone = !item.readable
                            ? 'grey'
                            : flag?.severity === 'red'
                              ? 'red'
                              : flag?.severity === 'amber'
                                ? 'amber'
                                : 'neutral'
                          return (
                            <button
                              key={item.id}
                              type="button"
                              aria-pressed={isSelected}
                              aria-label={`Select row ${rowNum}: ${item.description.trim() || 'unreadable line'} on bill`}
                              className={`bbox-rect bbox-${tone} ${flagged ? 'needs-check' : ''} ${isSelected ? 'active' : ''}`}
                              style={{
                                left: `${x1 * 100}%`,
                                top: `${y1 * 100}%`,
                                width: `${Math.max(2, (x2 - x1) * 100)}%`,
                                height: `${Math.max(1, (y2 - y1) * 100)}%`,
                              }}
                              onClick={(ev) => {
                                ev.stopPropagation()
                                selectRowFromBill(item.id)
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
                            onClick={() => selectRowFromBill(item.id)}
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

                {liveQuote && <p className="card-sub">Edits automatically send descriptions and amounts to Sarvam for checks. Leave out personal details. Live checks use credits.</p>}
                <EditableLineItemTable
                  universal={health?.universal_bills}
                  detected={auditStale ? undefined : audit.resolved_sector ?? undefined}
                  dictateAvailable={Boolean(health?.dictate_available)}
                  isLiveMode={isLiveMode}
                  quote={quote}
                  rowFlags={audit.row_flags}
                  reauditing={reauditing}
                  inputErrors={inputErrors}
                  highlightedRowIds={highlightedRowIds}
                  onSelectRow={(rid) => setHighlightedRowIds([rid])}
                  onQuoteChange={(q)=>handleQuoteEdited(q)}
                  onRehearseRow={handleRehearseRow}
                  onTelemetry={(evts) => setTelemetry((prev) => [...prev.slice(-8), ...evts])}
                />
              </section>


            </>}
            {page==='reply' && <div className="page-title"><h1>Prepare a reply</h1><a className="btn" href="#practice">Practice first</a></div>}
            {page==='practice' && <>
              <h1>Practice a reply</h1>
              <label className="topic">{context}
                {eligible.length>0 && <select aria-label="Charge to discuss" value={liveRehearseRow?.id??''} onChange={e=>setRehearseRowId(e.target.value)}>
                  {!liveRehearseRow && <option disabled value="">Choose an item</option>}
                  {eligible.map(i=><option key={i.id} value={i.id}>{i.description} ({money(i.amount)})</option>)}
                </select>}
              </label>
            </>}
            <section className="task-body" hidden={page==='items'||page==='home'} ref={deckSectionRef} tabIndex={-1} aria-label="Quote details">
                <div className="deck-body">
                  {page === 'review' && <details className="notes"><summary>All findings and terms ({audit.math_findings.length + audit.rule_findings.length + audit.quote_flags.length})</summary>
                    <FindingsPanel
                      audit={audit}
                      lineItems={quote.line_items}
                      stale={auditStale}
                      onHighlightRows={handleHighlightRows}
                    />
                  </details>}
                  <div hidden={page!=='reply'}>
                    <QuestionsCard
                      key={docSessionId}
                      replySampleId={sampleUnmodified ? activeSampleId : null}
                      isLiveMode={liveQuote}
                      onTelemetry={evts=>setTelemetry(prev=>[...prev.slice(-8),...evts])}
                      questions={audit.questions}
                      whatsappDrafts={audit.whatsapp_drafts}
                      whatsappComposer={audit.whatsapp_composer}
                      lineItems={quote.line_items}
                      lang={lang}
                      stale={auditStale}
                      hasInputErrors={Object.keys(inputErrors).length > 0}
                      onLangChange={(next) => void handleLangSwitch(next)}
                    />
                    <PushbackGuide sector={sector} lang={lang} />
                  </div>
                  {page==='practice' && (
                    <RehearsalPanel
                      key={`${docSessionId}-${quote.vendor_type}-${liveRehearseRow?.id ?? 'none'}-${lang}`}
                      vendorType={sector}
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


            {page==='review' && <details className="notes"><summary>How the checks ran</summary>
              {hasRecordedSampleAudio && <p>This example uses a precomputed audit and recorded verdicts. Edits need a new server check.</p>}
              <TelemetryStrip events={telemetry}/></details>}
            {(['review','items','reply'] as const).includes(page as 'review' | 'items' | 'reply') && (
              <nav className="mobile-dock" aria-label="Quick bill actions">
                <button type="button" className={page==='review'?'btn btn-primary':'btn'} onClick={()=>go('review')}>Verdict</button>
                <button type="button" className={page==='items'?'btn btn-primary':'btn'} onClick={()=>go('items')}>Bill &amp; items</button>
                <button type="button" className={page==='reply'?'btn btn-primary':'btn'} disabled={auditStale} onClick={()=>go('reply')}>Reply</button>
              </nav>
            )}
          </>}
        </div>
      </main>
      <footer className="footnote"><details><summary>Privacy and limitations</summary>
        <p>BHAAV checks INR amounts and missing billing details. It cannot determine treatment needs, insurance coverage, customs liability or fair prices. {isLiveMode?'Redact personal and medical details before uploading. Documents go to Sarvam for processing.':'Demo photos stay in the browser. Entered descriptions and figures go to the audit server.'}</p>
      </details></footer>
    </div>
  )
}
