export const BILL_TYPES = {
  garage: 'Garage estimate',
  landlord: 'Deposit settlement',
  contractor: 'Painting estimate',
  hospital: 'Hospital bill',
  import: 'Import bill',
  export: 'Export bill',
  caterer: 'Catering',
  lab: 'Diagnostic lab',
  general: 'General bill',
  electrician: 'Electrical work',
  electronics: 'Electronics repair',
  home_service: 'Home service',
  pharmacy: 'Pharmacy bill',
  retail: 'Retail purchase',
  other: 'Other',
} as const
export type VendorType = keyof typeof BILL_TYPES
export type ItemType = 'part' | 'labour' | 'tax' | 'discount' | 'fee' | 'other' | 'unknown'
export type Severity = 'red' | 'amber' | 'grey'
export type MathStatus = 'ok' | 'issues' | 'inconclusive'
export type LangCode = 'hi-IN' | 'en-IN'
export type SpeechLangCode =
  | 'hi-IN'
  | 'bn-IN'
  | 'ta-IN'
  | 'te-IN'
  | 'mr-IN'
  | 'gu-IN'
  | 'kn-IN'
  | 'ml-IN'
  | 'pa-IN'
  | 'od-IN'
  | 'en-IN'

export interface LanguageOption {
  code: SpeechLangCode
  name: string
  native: string
}

export const SUPPORTED_LANGUAGES: LanguageOption[] = [
  { code: 'hi-IN', name: 'Hindi', native: 'हिंदी' },
  { code: 'bn-IN', name: 'Bengali', native: 'বাংলা' },
  { code: 'ta-IN', name: 'Tamil', native: 'தமிழ்' },
  { code: 'te-IN', name: 'Telugu', native: 'తెలుగు' },
  { code: 'mr-IN', name: 'Marathi', native: 'मराठी' },
  { code: 'gu-IN', name: 'Gujarati', native: 'ગુજરાતી' },
  { code: 'kn-IN', name: 'Kannada', native: 'ಕನ್ನಡ' },
  { code: 'ml-IN', name: 'Malayalam', native: 'മലയാളം' },
  { code: 'pa-IN', name: 'Punjabi', native: 'ਪੰਜਾਬੀ' },
  { code: 'od-IN', name: 'Odia', native: 'ଓଡ଼ିଆ' },
  { code: 'en-IN', name: 'English', native: 'English' },
]

export interface HealthResponse {
  ask_available?: boolean
  status: string
  bundled_samples?: boolean
  call_practice?: boolean
  call_audio?: boolean
  sahaayak?: boolean
  universal_bills?: boolean
  budget_preview?: boolean
  dictate_available?: boolean
  token_factory_available?: boolean
  content_studio_available?: boolean
  content_studio_live?: boolean
  samvaad_available?: boolean
  mode: 'fixture' | 'live'
  key_configured: boolean
}

export interface SampleMeta {
  id: string
  title: string
  vendor_type: VendorType
  description: string
  synthetic: boolean
  image_url: string
}

export interface LineItem {
  id: string
  description: string
  quantity: string | null
  unit: string | null
  rate: string | null
  amount: string | null
  item_type: ItemType
  raw_text: string | null
  readable: boolean
  confidence?: number | null
  bbox_norm?: number[] | null
}

export type MatchRow = Pick<LineItem, 'id' | 'description' | 'quantity' | 'unit'>
export interface MatchResponse {
  revision: string
  source: 'fixture' | 'live' | 'abstain'
  matches: { estimate_row_id: string; final_row_id: string; ambiguous: boolean }[]
  skipped_row_ids: string[]
}
export interface VoicePreview {
  lang: SpeechLangCode
  requested_lang: SpeechLangCode
  script: string
  script_sha256: string
  challenge_id?: string | null
  live_enabled: boolean
  privacy_notice: string
}
export interface FamilyAudio {
  lang: LangCode
  script: string
  audio_base64: string
  audio_mime: 'audio/mpeg'
  source: 'live'
}

export interface TaxLine {
  taxable_base?: string | null
  label: string
  rate_percent: string | null
  amount: string | null
}

export interface QuoteTerms {
  warranty: string | null
  timeline: string | null
  payment: string | null
  old_parts: string | null
}

export interface Quote {
  ocr_review?: 'pending' | 'amounts' | 'verified' | null
  document_type: string
  vendor_type: VendorType
  line_items: LineItem[]
  subtotal_stated: string | null
  tax_lines: TaxLine[]
  discount: string | null
  total_stated: string | null
  gstin_present: boolean | null
  gstin_valid?: boolean | null
  composition_declared?: boolean | null
  terms: QuoteTerms
  language: string | null
}

export interface MathFinding {
  code: string
  severity: 'red' | 'amber'
  row_ids: string[]
  expected: string | null
  actual: string | null
  delta: string | null
  message: string
}

export interface RuleFinding {
  code: string
  severity: Severity
  row_ids: string[]
  title: string
  message: string
  citation: string | null
  action: string
}

export interface RowFlag {
  row_id: string
  label: string
  severity: Severity
  confidence: number | null
  evaluable_confidence: number | null
  probs: Record<string, number>
  message: string
  source: string
}

export interface QuoteFlag {
  code: string
  label: string
  severity: Severity
  probability: number | null
  message: string
  source: string
}

export interface PreflightResult {
  is_quote_document: number | null
  is_legible: number | null
  is_cropped: number | null
  totals_visible: number | null
  writing_style: string | null
  writing_style_confidence: number | null
  proceed_recommended: boolean
  warnings: string[]
  source: string
}

export interface Question {
  row_id: string | null
  text_en: string
  text_local: string
  lang: string
  source: string
}

export interface TelemetryEvent {
  product: string
  model: string
  ms: number
  est_cost_inr: number | null
  source: string
  input_tokens: number | null
  output_tokens: number | null
  pages: number | null
  note: string | null
}

export type WhatsAppText = Record<'en' | 'hi' | 'hinglish', string>
export interface WhatsAppComposer {
  opener: WhatsAppText
  points: (WhatsAppText & { id: string })[]
  closer: WhatsAppText | null
}

export interface AuditResult {
  resolved_sector?: VendorType
  sector_reason?: string | null
  item_sum?: string | null
  credit_total?: string | null
  whatsapp_composer?: WhatsAppComposer | null
  math_findings: MathFinding[]
  math_status: MathStatus
  math_discrepancy_total?: string | null
  math_discrepancy_conflict?: boolean
  clarify_exposure_total?: string | null
  verdict_en?: string
  verdict_hi?: string
  rule_findings: RuleFinding[]
  row_flags: RowFlag[]
  quote_flags: QuoteFlag[]
  questions: Question[]
  whatsapp_drafts: Record<string, string>
  telemetry: TelemetryEvent[]
}

export interface AnalyzeResponse {
  sample_id: string | null
  preflight: PreflightResult
  quote: Quote
  audit: AuditResult
  telemetry: TelemetryEvent[]
}

export interface DiffFinding {
  code: string
  severity: 'red' | 'amber'
  estimate_row_id: string | null
  final_row_id: string | null
  description: string
  estimate_amount: string | null
  final_amount: string | null
  delta: string | null
  pct_change: number | null
  message: string
}

export interface CompareResult {
  review_limit?: string | null
  above_limit?: string | null
  scope_rows?: number[]
  billing_question?: string | null
  estimate_total: string
  final_total: string
  estimate_computed: string
  final_computed: string
  has_conflict: boolean
  total_delta: string | null
  total_pct_change: number | null
  findings: DiffFinding[]
  summary: string
}

export interface CompareSample {
  id: string
  title: string
  description: string
  estimate: Quote
  final_bill: Quote
}

export interface RehearseMessage {
  role: 'vendor' | 'user'
  text: string
}

export interface RehearseMeters {
  anchor_held: number
  politeness_kept: number
  spec_requested: number
  amount_grounding?: number | null
  escalation_risk?: number | null
  prior_vendor_commitment?: number | null
  outcome: 'conceding' | 'firm_pushback' | 'defensive' | 'neutral'
  source: string
}

export interface RehearseTurnResponse {
  vendor_reply: string
  audio_base64: string | null
  audio_mime: string | null
  meters: RehearseMeters | null
  coach_tip: string
  suggested_replies: string[]
  telemetry: TelemetryEvent[]
}

export interface TranscribeResponse {
  transcript: string
  language_code: string | null
  source: string
  telemetry: TelemetryEvent[]
}

export interface VerdictSpeakResponse {
  script: string
  lang: SpeechLangCode
  audio_base64: string | null
  audio_mime: string | null
  source: string
  telemetry: TelemetryEvent[]
}

export interface TranslateDraftResponse {
  translated_text: string
  target_lang: SpeechLangCode
  source: string
  telemetry: TelemetryEvent[]
}
