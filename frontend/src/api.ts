import type {
  AnalyzeResponse,
  AuditResult,
  CompareResult,
  CompareSample,
  HealthResponse,
  LangCode,
  Quote,
  RehearseMessage,
  RehearseTurnResponse,
  SampleMeta,
  TelemetryEvent,
  TranscribeResponse,
  VendorType,
  VerdictSpeakResponse,
} from './types'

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

async function checkJson<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = `HTTP ${res.status}`
    try {
      const body = (await res.json()) as { detail?: unknown }
      if (body.detail !== undefined) detail = formatErrorDetail(body.detail, detail)
    } catch {
      // ignore non-json error body
    }
    throw new Error(detail)
  }
  return res.json() as Promise<T>
}

export async function fetchHealth(signal?: AbortSignal): Promise<HealthResponse> {
  return checkJson(await fetch('/api/health', { signal }))
}

export async function fetchSamples(signal?: AbortSignal): Promise<SampleMeta[]> {
  return checkJson(await fetch('/api/samples', { signal }))
}

export async function analyzeSample(
  sampleId: string,
  lang: LangCode,
  signal?: AbortSignal,
): Promise<AnalyzeResponse> {
  const form = new FormData()
  form.append('sample_id', sampleId)
  form.append('lang', lang)
  return checkJson(await fetch('/api/analyze', { method: 'POST', body: form, signal }))
}

export async function analyzeFile(
  file: File,
  lang: LangCode,
  force = false,
  signal?: AbortSignal,
): Promise<AnalyzeResponse> {
  const form = new FormData()
  form.append('file', file)
  form.append('lang', lang)
  form.append('force', force ? 'true' : 'false')
  return checkJson(await fetch('/api/analyze', { method: 'POST', body: form, signal }))
}

export async function extractFileApi(
  file: File,
  signal?: AbortSignal,
): Promise<{ quote: Quote; telemetry: TelemetryEvent[] }> {
  const form = new FormData()
  form.append('file', file)
  return checkJson(await fetch('/api/extract', { method: 'POST', body: form, signal }))
}

export async function reauditQuote(
  quote: Quote,
  lang: LangCode,
  sampleId: string | null,
  signal?: AbortSignal,
): Promise<AuditResult> {
  const qs = new URLSearchParams({ lang })
  if (sampleId) qs.set('sample_id', sampleId)
  return checkJson(
    await fetch(`/api/audit?${qs.toString()}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(quote),
      signal,
    }),
  )
}

export async function fetchCompareSamples(signal?: AbortSignal): Promise<CompareSample[]> {
  return checkJson(await fetch('/api/compare-samples', { signal }))
}

export async function compareQuotesApi(
  estimate: Quote,
  finalBill: Quote,
  signal?: AbortSignal,
): Promise<CompareResult> {
  return checkJson(
    await fetch('/api/compare', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ estimate, final_bill: finalBill }),
      signal,
    }),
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
): Promise<RehearseTurnResponse> {
  return checkJson(
    await fetch('/api/rehearse/start', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...params, generate_audio: true }),
      signal,
    }),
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
  return checkJson(
    await fetch('/api/rehearse/turn', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ ...params, generate_audio: true }),
      signal,
    }),
  )
}

export async function transcribeAudioApi(blob: Blob, signal?: AbortSignal): Promise<TranscribeResponse> {
  const form = new FormData()
  form.append('file', blob, 'rehearsal.webm')
  return checkJson(await fetch('/api/rehearse/transcribe', { method: 'POST', body: form, signal }))
}

export async function speakVerdictApi(
  quote: Quote,
  lang: LangCode,
  signal?: AbortSignal,
): Promise<VerdictSpeakResponse> {
  return checkJson(
    await fetch('/api/verdict/speak', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ quote, lang }),
      signal,
    }),
  )
}
