import type {
  AnalyzeResponse,
  AuditResult,
  CompareResult,
  HealthResponse,
  MatchRow, MatchResponse, VoicePreview, FamilyAudio,
  LangCode,
  Quote,
  RehearseMessage,
  RehearseTurnResponse,
  SampleMeta,
  SpeechLangCode,
  TelemetryEvent,
  TranscribeResponse,
  TranslateDraftResponse,
  VendorType,
  VerdictSpeakResponse,
} from './types'

const API_BASE = ((import.meta.env.VITE_API_BASE_URL as string | undefined) || '').trim().replace(/\/+$/, '')

// A sleeping free instance may need a minute to serve the first read.
const TIMEOUT_STARTUP_MS = 90_000
const TIMEOUT_FAST_MS = 15_000
const TIMEOUT_AUDIO_MS = 35_000
// Document AI can poll for 180s. Allow time for upload, preflight and audit as well.
const TIMEOUT_EXTRACT_MS = 240_000

export function apiUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) return path
  const normalized = path.startsWith('/') ? path : `/${path}`
  return `${API_BASE}${normalized}`
}

export function resolveSampleImageUrl(imageUrl: string): string {
  return apiUrl(imageUrl)
}

function formatErrorDetail(detail: unknown, fallback: string): string {
  if (typeof detail === 'string' && detail.trim()) return detail
  if (Array.isArray(detail)) {
    const parts = detail
      .map((entry) => {
        if (typeof entry === 'string') return entry
        if (entry && typeof entry === 'object') {
          const rec = entry as { loc?: unknown[]; msg?: unknown }
          const path = Array.isArray(rec.loc)
            ? rec.loc
                .filter((p) => p !== 'body')
                .map(String)
                .join('.')
            : ''
          const msg = typeof rec.msg === 'string' ? rec.msg : JSON.stringify(entry)
          return path ? `${path}: ${msg}` : msg
        }
        return String(entry)
      })
      .filter(Boolean)
    if (parts.length > 0) return parts.join('; ')
  }
  if (detail && typeof detail === 'object') {
    const rec = detail as { message?: unknown }
    if (typeof rec.message === 'string') return rec.message
    return JSON.stringify(detail)
  }
  return fallback
}

// Only reads and these deterministic checks are safe to repeat after losing a reply.
const repeatableChecks = new Set(['/api/compare', '/api/compare/receipt', '/api/budget-preview'])

async function requestJson<T>(
  path: string,
  init: RequestInit = {},
  timeoutMs: number = TIMEOUT_FAST_MS,
): Promise<T> {
  const controller = new AbortController()
  const externalSignal = init.signal
  let timedOut = false

  const onExternalAbort = () => controller.abort()
  if (externalSignal) {
    if (externalSignal.aborted) {
      controller.abort()
    } else {
      externalSignal.addEventListener('abort', onExternalAbort, { once: true })
    }
  }

  const timer = window.setTimeout(() => {
    timedOut = true
    controller.abort()
  }, timeoutMs)

  let res: Response
  let body: unknown
  try {
    res = await fetch(apiUrl(path), { ...init, signal: controller.signal })
    // Keep cancellation and the deadline active while reading the response stream.
    try {
      body = await res.json()
    } catch (err) {
      if (controller.signal.aborted || !(err instanceof SyntaxError)) throw err
    }
  } catch (err: unknown) {
    if (externalSignal?.aborted) throw err
    const reason = timedOut
      ? `Request timed out after ${Math.round(timeoutMs / 1000)}s.`
      : 'Connection to BHAAV lost.'
    const safe = (init.method ?? 'GET') === 'GET' || repeatableChecks.has(path)
    const guidance = safe
      ? 'The server may still be waking up. Check your connection and try again in a moment.'
      : 'The request may have gone through. Repeating it in live mode could cost more credits.'
    throw new Error(`${reason} ${guidance}`)
  } finally {
    window.clearTimeout(timer)
    externalSignal?.removeEventListener('abort', onExternalAbort)
  }
  if (!res.ok) {
    const detail = (body as { detail?: unknown } | null)?.detail
    throw Object.assign(new Error(formatErrorDetail(detail, `HTTP ${res.status}`)),{status:res.status})
  }
  if (body == null) throw new Error('The server returned an unexpected response. Check the API address.')
  return body as T
}

export async function fetchHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return requestJson('/api/health', { signal }, TIMEOUT_STARTUP_MS)
}

function privatePost<T>(path: string, data: unknown, signal: AbortSignal, timeoutMs = TIMEOUT_AUDIO_MS) {
  return requestJson<T>(path, {
    method: 'POST', signal, cache: 'no-store', redirect: 'error',
    headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data),
  }, timeoutMs)
}

export function askIntent(data: {question:string; lang:string; page:string; state:string; previous:string}, signal:AbortSignal) {
  return privatePost<{topic:string;source:string}>('/api/ask/intent',data,signal)
}

export function speakGuidance(lang:string,phrase:number,gap:string|null,signal:AbortSignal) {
  return privatePost<{audio_base64:string|null}>('/api/ask/speak',{lang,phrase,gap},signal)
}

export async function checkReceipt(invoice: Quote, receipt: Quote, paid: string, signal: AbortSignal) {
  // A deterministic comparison uses the same deadline as /compare, including body reads.
  const data = await privatePost<{ invoice: string; paid: string; reduction: string }>(
    '/api/compare/receipt', { invoice, receipt, paid, same_work: true }, signal, TIMEOUT_FAST_MS)
  if (
    !data ||
    typeof data !== 'object' ||
    Array.isArray(data) ||
    ![data.invoice, data.paid, data.reduction].every(v => typeof v === 'string' && /^\d+\.\d{2}$/.test(v))
  ) {
    throw new Error('Incomplete receipt response. Please check again.')
  }
  return data
}

export function suggestMatches(data: { revision: string; estimate_rows: MatchRow[]; final_rows: MatchRow[] }, signal: AbortSignal) {
  return privatePost<MatchResponse>('/api/compare/suggest-matches', data, signal)
}

export function previewScript(quote: Quote, lang: SpeechLangCode, signal: AbortSignal) {
  return privatePost<VoicePreview>('/api/content-studio/preview-script', { quote, lang }, signal)
}

export function familyVoice(data: {
  quote: Quote; lang: LangCode; consent_own_voice: true; consent_statement_sha256: string
  challenge_id: string; audio_mime: 'audio/wav'; audio_base64: string
}, signal: AbortSignal) {
  return privatePost<FamilyAudio>('/api/content-studio/family-voice', data, signal)
}

export type PracticeLanguage = 'English' | 'Hindi' | 'Hinglish'
export interface QuestionBook {
  intro: string
  lines: { topic: string; customer: string; desk: string }[]
}

export function questionsFor(sector: VendorType, language: PracticeLanguage, signal: AbortSignal) {
  return requestJson<QuestionBook>('/api/sahaayak/questions?' + new URLSearchParams({ sector, language }), { signal })
}

export async function fetchSamples(signal?: AbortSignal): Promise<SampleMeta[]> {
  return requestJson('/api/samples', { signal }, TIMEOUT_STARTUP_MS)
}

export async function analyzeSample(
  sampleId: string,
  lang: LangCode,
  signal?: AbortSignal,
): Promise<AnalyzeResponse> {
  const form = new FormData()
  form.append('sample_id', sampleId)
  form.append('lang', lang)
  return requestJson('/api/analyze', { method: 'POST', body: form, signal, redirect: 'error', cache: 'no-store' }, TIMEOUT_EXTRACT_MS)
}

// Bind the one-use decision to this form, not a persistent preference or filename.
export function confirmDocument(file: File, repeat = false): FormData | null {
  if (!window.confirm([
    repeat ? 'Resend this document? The previous scan may already have used credits.' : 'Send this document to Sarvam for checking?',
    'Remove names, contact details, IDs, QR codes and medical details from every page first.',
    'Select OK only if you have permission to send this redacted document. Live checks use credits.',
  ].join('\n\n'))) return null
  const form = new FormData()
  form.append('file', file, 'document.' + (file.type === 'application/pdf' ? 'pdf' : file.type === 'image/png' ? 'png' : 'jpg'))
  form.append('confirmation', 'redacted-v1')
  return form
}

export async function analyzeFile(
  form: FormData,
  lang: LangCode,
  force = false,
  signal?: AbortSignal,
): Promise<AnalyzeResponse> {
  form.append('lang', lang)
  form.append('force', force ? 'true' : 'false')
  return requestJson('/api/analyze', { method: 'POST', body: form, signal, redirect: 'error', cache: 'no-store' }, TIMEOUT_EXTRACT_MS)
}

export async function extractFileApi(
  form: FormData,
  signal?: AbortSignal,
): Promise<{ quote: Quote; telemetry: TelemetryEvent[] }> {
  return requestJson('/api/extract', { method: 'POST', body: form, signal, redirect: 'error', cache: 'no-store' }, TIMEOUT_EXTRACT_MS)
}

export async function reauditQuote(
  quote: Quote,
  lang: LangCode,
  sampleId: string | null,
  signal?: AbortSignal,
): Promise<AuditResult> {
  const qs = new URLSearchParams({ lang })
  if (sampleId) qs.set('sample_id', sampleId)
  return requestJson(
    `/api/audit?${qs.toString()}`,
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(quote),
      signal,
    },
    TIMEOUT_AUDIO_MS,
  )
}

export interface ServiceNote {
  baseline: string
  ceiling: string
  message: string
}

export type BudgetPreview = Record<'baseline'|'selected'|'projected'|'shortfall'|'headroom'|'message', string> & {
  reserve?: string
  spendable?: string
  funding_gap?: string
  monthly_3?: string
  monthly_6?: string
  monthly_12?: string
}

export function previewBudget(
  quote: Quote,
  target: string,
  reconsider: string[],
  signal: AbortSignal,
  reserve?: string,
) {
  const body: Record<string, unknown> = { quote, target, reconsider }
  if (reserve && /[1-9]/.test(reserve)) body.reserve = reserve
  return requestJson<BudgetPreview>('/api/budget-preview', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body), signal,
  }).then(plan => {
    // A legacy host may silently discard an unknown reserve field.
    const canonical = (v: string) => v.replace(/^0+(?=\d)/, '').replace(/(\.\d*?)0+$/, '$1').replace(/\.$/, '')
    if (body.reserve && (!plan.reserve || !plan.spendable || canonical(plan.reserve) !== canonical(reserve!))) {
      throw new Error('This server could not confirm your reserve. Budget results are hidden.')
    }
    return plan
  })
}

export interface DictatedItem {
  description: string
  amount: string | null
  needs_review: boolean
  raw_clause: string
}

export interface DictateItemsResponse {
  transcript: string
  cleaned_text: string
  language_code: string | null
  items: DictatedItem[]
  degraded: string | null
  source: string
  telemetry: TelemetryEvent[]
}

export function dictateItemsApi(
  opts: { file?: Blob; sampleText?: string; lang?: string },
  signal?: AbortSignal,
) {
  const form = new FormData()
  if (opts.file) form.append('file', opts.file, 'dictate.webm')
  if (opts.sampleText !== undefined) form.append('sample_text', opts.sampleText)
  if (opts.lang) form.append('lang', opts.lang)
  return requestJson<DictateItemsResponse>('/api/dictate-items', {
    method: 'POST',
    body: form,
    signal,
  }, TIMEOUT_AUDIO_MS)
}

export function serviceNoteApi(quote: Quote, extra_limit: string, ready_by: string, signal: AbortSignal) {
  return requestJson<ServiceNote>('/api/service-note', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({quote, extra_limit, ready_by}), signal,
  })
}

export async function compareQuotesApi(
  estimate: Quote,
  finalBill: Quote,
  signal?: AbortSignal,
  extraLimit?: string,
): Promise<CompareResult> {
  return requestJson(
    '/api/compare',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ estimate, final_bill: finalBill, extra_limit: extraLimit }),
      signal,
    },
    TIMEOUT_FAST_MS,
  )
}

export async function startRehearsalApi(
  params: {
    vendor_type: VendorType
    row_id: string
    row_description: string
    row_amount: string | null
    flag_label: string
    lang: LangCode
  },
  signal?: AbortSignal,
  audio = false,
): Promise<RehearseTurnResponse> {
  return requestJson(
    '/api/rehearse/start',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...params, generate_audio: audio }),
      signal,
    },
    TIMEOUT_AUDIO_MS,
  )
}

export async function sendRehearsalTurnApi(
  params: {
    vendor_type: VendorType
    row_id: string
    row_description: string
    row_amount: string | null
    flag_label: string
    lang: LangCode
    history: RehearseMessage[]
    user_text: string
  },
  signal?: AbortSignal,
): Promise<RehearseTurnResponse> {
  return requestJson(
    '/api/rehearse/turn',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...params, generate_audio: true }),
      signal,
    },
    TIMEOUT_AUDIO_MS,
  )
}

export interface CallScript {
  kind: 'subtotal' | 'row' | 'package'
  turns: string[]
  voice_lines?: string[]
  steps: string[]
  suggestion: string | null
  recap: string | null
}

export function speakCallLine(quote:Quote, lang:LangCode, replies:string[]|null, index:number, signal:AbortSignal) {
  return privatePost<{line:string;audio_base64:string}>('/api/rehearse/call/voice/'+index,{quote,lang,replies},signal)
}

export function practiceCall(quote: Quote, lang: LangCode, replies: string[] | null, signal: AbortSignal) {
  return requestJson<CallScript>('/api/rehearse/call', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ quote, lang, replies }),
    signal,
  })
}

export async function transcribeAudioApi(blob: Blob, signal?: AbortSignal): Promise<TranscribeResponse> {
  const form = new FormData()
  form.append('file', blob, blob.type==='audio/wav'?'question.wav':'rehearsal.webm')
  return requestJson('/api/rehearse/transcribe', { method: 'POST', body: form, signal, cache:'no-store', redirect:'error' }, TIMEOUT_AUDIO_MS)
}

export async function speakVerdictApi(
  quote: Quote,
  lang: SpeechLangCode,
  signal?: AbortSignal,
  sampleOnly = false,
): Promise<VerdictSpeakResponse> {
  return requestJson(
    sampleOnly ? '/api/verdict/speak?sample_only=true' : '/api/verdict/speak',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ quote, lang }),
      signal,
    },
    TIMEOUT_AUDIO_MS,
  )
}

export async function translateDraftApi(
  text: string,
  targetLang: SpeechLangCode,
  signal?: AbortSignal,
): Promise<TranslateDraftResponse> {
  return requestJson(
    '/api/translate-draft',
    {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text, target_lang: targetLang }),
      signal,
    },
    TIMEOUT_AUDIO_MS,
  )
}
