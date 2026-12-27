from __future__ import annotations

from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, Field, StrictBool, field_serializer, model_validator

from app.numbers import parse_inr

VendorType = Literal["garage", "contractor", "landlord", "hospital", "import", "export", "caterer",
                     "lab", "electrician", "pharmacy", "electronics", "home_service", "retail",
                     "general", "other"]
ItemType = Literal["part", "labour", "tax", "discount", "fee", "other", "unknown"]
Severity = Literal["red", "amber", "grey"]
MathStatus = Literal["ok", "issues", "inconclusive"]
DecisionSource = Literal["clef", "sarvam-prism", "fallback-105b", "abstain", "fixture", "template", "deterministic"]


def _fmt_decimal(value: Decimal | None) -> str | None:
    if value is None:
        return None
    return f"{value.quantize(Decimal('0.01'))}"


def _validated_number(value: Any) -> Decimal | None:
    if value is None:
        return None
    amount = parse_inr(value)
    if amount is None:
        raise ValueError("Enter a number with valid grouping, e.g. 1,25,000 or 125,000.")
    return amount


LedgerNumber = Annotated[Decimal, BeforeValidator(_validated_number)]


class LineItem(BaseModel, extra="forbid"):
    id: str
    description: str = ""
    quantity: LedgerNumber | None = None
    unit: str | None = None
    rate: LedgerNumber | None = None
    amount: LedgerNumber | None = None
    item_type: ItemType = "unknown"
    raw_text: str | None = None
    readable: bool = True
    confidence: float | None = None
    bbox_norm: list[float] | None = None

    @field_serializer("quantity", "rate", "amount")
    def _ser_decimal(self, value: Decimal | None) -> str | None:
        return _fmt_decimal(value)


class TaxLine(BaseModel, extra="forbid"):
    taxable_base: LedgerNumber | None = None
    label: str
    rate_percent: LedgerNumber | None = None
    amount: LedgerNumber | None = None

    @field_serializer("taxable_base", "rate_percent", "amount")
    def _ser_decimal(self, value: Decimal | None) -> str | None:
        return _fmt_decimal(value)


class QuoteTerms(BaseModel):
    model_config = {"extra": "forbid"}

    warranty: str | None = None
    timeline: str | None = None
    payment: str | None = None
    old_parts: str | None = None


class Quote(BaseModel, extra="forbid"):
    # Set by the upload adapter, never inferred by OCR. None preserves manual and sample ledgers.
    ocr_review: Literal["pending", "amounts", "verified"] | None = None
    @model_validator(mode="before")
    @classmethod
    def discard_legacy_identifier(cls, data: Any) -> Any:
        # Older clients sent a raw identifier. Only the boolean belongs in a quote.
        if isinstance(data, dict) and "gstin" in data:
            return {k: v for k, v in data.items() if k != "gstin"}
        return data

    document_type: str = "estimate"
    vendor_type: VendorType = "other"
    line_items: list[LineItem] = Field(default_factory=list)
    subtotal_stated: LedgerNumber | None = None
    tax_lines: list[TaxLine] = Field(default_factory=list)
    discount: LedgerNumber | None = None
    total_stated: LedgerNumber | None = None
    gstin_present: bool | None = None
    gstin_valid: bool | None = None
    composition_declared: bool | None = None
    terms: QuoteTerms = Field(default_factory=QuoteTerms)
    language: str | None = None

    @field_serializer("subtotal_stated", "discount", "total_stated")
    def _ser_decimal(self, value: Decimal | None) -> str | None:
        return _fmt_decimal(value)


class MathFinding(BaseModel):
    tax_index: int | None = None
    code: str
    severity: Literal["red", "amber"]
    row_ids: list[str] = Field(default_factory=list)
    expected: Decimal | None = None
    actual: Decimal | None = None
    delta: Decimal | None = None
    message: str

    @field_serializer("expected", "actual", "delta")
    def _ser_decimal(self, value: Decimal | None) -> str | None:
        return _fmt_decimal(value)


class RuleFinding(BaseModel):
    code: str
    severity: Severity
    row_ids: list[str] = Field(default_factory=list)
    title: str
    message: str
    citation: str | None = None
    action: str


class RowFlag(BaseModel):
    row_id: str
    label: str
    severity: Severity
    confidence: float | None = None
    evaluable_confidence: float | None = None
    probs: dict[str, float] = Field(default_factory=dict)
    message: str
    source: DecisionSource = "abstain"


class QuoteFlag(BaseModel):
    code: str
    label: str
    severity: Severity
    probability: float | None = None
    message: str
    source: DecisionSource = "abstain"


class PreflightResult(BaseModel):
    is_quote_document: float | None = None
    is_legible: float | None = None
    is_cropped: float | None = None
    totals_visible: float | None = None
    writing_style: str | None = None
    writing_style_confidence: float | None = None
    proceed_recommended: bool = True
    warnings: list[str] = Field(default_factory=list)
    source: DecisionSource = "abstain"
    raw: dict[str, Any] = Field(default_factory=dict)


class Question(BaseModel):
    row_id: str | None = None
    text_en: str
    text_local: str
    lang: str = "hi-IN"
    source: Literal["sarvam-105b", "template", "fixture"] = "template"


class TelemetryEvent(BaseModel):
    product: str
    model: str
    ms: int
    est_cost_inr: float | None = None
    source: str = "live"
    input_tokens: int | None = None
    output_tokens: int | None = None
    pages: int | None = None
    note: str | None = None


class WhatsAppText(BaseModel):
    en: str
    hi: str
    hinglish: str


class WhatsAppConcern(WhatsAppText):
    id: str


class WhatsAppComposer(BaseModel):
    opener: WhatsAppText
    points: list[WhatsAppConcern] = Field(default_factory=list)
    closer: WhatsAppText | None = None

    def drafts(self) -> dict[str, str]:
        result = {}
        for lang, opening in self.opener.model_dump().items():
            body = "\n".join(
                f"{n}. {getattr(point, lang)}" for n, point in enumerate(self.points, 1)
            )
            ending = getattr(self.closer, lang) if self.closer else ""
            result[lang] = "\n\n".join(filter(None, (opening, body, ending)))
        return result


class AuditResult(BaseModel):
    resolved_sector: VendorType | None = None
    sector_reason: str | None = None
    item_sum: Decimal | None = None
    credit_total: Decimal | None = None
    whatsapp_composer: WhatsAppComposer | None = None
    math_findings: list[MathFinding] = Field(default_factory=list)
    math_status: MathStatus = "inconclusive"
    math_discrepancy_total: Decimal | None = Decimal("0.00")
    math_discrepancy_conflict: bool = False
    clarify_exposure_total: Decimal = Decimal("0.00")
    verdict_en: str = ""
    verdict_hi: str = ""
    rule_findings: list[RuleFinding] = Field(default_factory=list)
    row_flags: list[RowFlag] = Field(default_factory=list)
    quote_flags: list[QuoteFlag] = Field(default_factory=list)
    questions: list[Question] = Field(default_factory=list)
    whatsapp_drafts: dict[str, str] = Field(default_factory=dict)
    telemetry: list[TelemetryEvent] = Field(default_factory=list)

    @field_serializer("item_sum", "credit_total", "math_discrepancy_total", "clarify_exposure_total")
    def _ser_decimal(self, value: Decimal | None) -> str | None:
        return _fmt_decimal(value)


class SampleMeta(BaseModel):
    id: str
    title: str
    vendor_type: VendorType
    description: str
    synthetic: bool = True
    image_url: str


class AnalyzeResponse(BaseModel):
    sample_id: str | None = None
    preflight: PreflightResult
    quote: Quote
    audit: AuditResult
    telemetry: list[TelemetryEvent] = Field(default_factory=list)


# --- Upgrade B: Estimate vs Final Bill Compare ---

ExtraLimit = Annotated[LedgerNumber, Field(ge=0, le=999999999, decimal_places=2)]


class BudgetPreviewRequest(BaseModel, extra="forbid"):
    quote: Quote
    target: ExtraLimit
    reserve: ExtraLimit = Decimal("0.00")
    reconsider: list[str] = Field(default_factory=list, max_length=100)


class ServiceRequest(BaseModel, extra="forbid"):
    quote: Quote
    extra_limit: ExtraLimit
    ready_by: str = Field(default="", pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$|^$")


class CompareRequest(BaseModel):
    estimate: Quote
    final_bill: Quote
    extra_limit: ExtraLimit | None = None


class DiffFinding(BaseModel):
    code: str
    severity: Literal["red", "amber"]
    estimate_row_id: str | None = None
    final_row_id: str | None = None
    description: str
    estimate_amount: Decimal | None = None
    final_amount: Decimal | None = None
    delta: Decimal | None = None
    pct_change: float | None = None
    message: str

    @field_serializer("estimate_amount", "final_amount", "delta")
    def _ser_decimal(self, value: Decimal | None) -> str | None:
        return _fmt_decimal(value)


class CompareResult(BaseModel):
    review_limit: str | None = None
    above_limit: str | None = None
    scope_rows: list[int] = Field(default_factory=list)
    billing_question: str | None = None
    estimate_total: Decimal
    final_total: Decimal
    estimate_computed: Decimal
    final_computed: Decimal
    has_conflict: bool
    total_delta: Decimal | None
    total_pct_change: float | None = None
    findings: list[DiffFinding] = Field(default_factory=list)
    summary: str

    @field_serializer("estimate_total", "final_total", "estimate_computed", "final_computed", "total_delta")
    def _ser_decimal(self, value: Decimal | None) -> str | None:
        return _fmt_decimal(value)


# --- Upgrade E: Stage 2 Spoken Pushback Rehearsal ---

class RehearseMessage(BaseModel):
    role: Literal["vendor", "user"]
    text: str


class RehearseStartRequest(BaseModel):
    vendor_type: VendorType = "garage"
    row_id: str
    row_description: str
    row_amount: str | None = None
    flag_label: str = "vague_lump_sum"
    lang: Literal["hi-IN", "en-IN"] = "hi-IN"
    generate_audio: bool = True


class RehearseTurnRequest(BaseModel):
    vendor_type: VendorType = "garage"
    row_id: str
    row_description: str
    row_amount: str | None = None
    flag_label: str = "vague_lump_sum"
    lang: Literal["hi-IN", "en-IN"] = "hi-IN"
    history: list[RehearseMessage] = Field(default_factory=list)
    user_text: str
    generate_audio: bool = True


class RehearseMeters(BaseModel):
    anchor_held: float
    politeness_kept: float
    spec_requested: float
    amount_grounding: float | None = Field(default=None, ge=0, le=1)
    escalation_risk: float | None = Field(default=None, ge=0, le=1)
    prior_vendor_commitment: float | None = Field(default=None, ge=0, le=1)
    outcome: Literal["conceding", "firm_pushback", "defensive", "neutral"] = "neutral"
    source: DecisionSource = "fixture"


class RehearseTurnResponse(BaseModel):
    vendor_reply: str
    audio_base64: str | None = None
    audio_mime: str | None = None
    meters: RehearseMeters | None = None
    coach_tip: str
    suggested_replies: list[str] = Field(default_factory=list)
    telemetry: list[TelemetryEvent] = Field(default_factory=list)


class TranscribeResponse(BaseModel):
    transcript: str
    language_code: str | None = None
    source: str = "live"
    telemetry: list[TelemetryEvent] = Field(default_factory=list)


class DictatedItem(BaseModel):
    description: str
    amount: Decimal | None = None
    needs_review: bool = False
    raw_clause: str = ""

    @field_serializer("amount")
    def _ser_amount(self, value: Decimal | None) -> str | None:
        return _fmt_decimal(value)


class DictateItemsResponse(BaseModel):
    transcript: str
    cleaned_text: str
    language_code: str | None = None
    items: list[DictatedItem] = Field(default_factory=list)
    degraded: str | None = None
    source: Literal["live", "fixture", "abstain"] = "fixture"
    telemetry: list[TelemetryEvent] = Field(default_factory=list)


SpeechLangCode = Literal[
    "en-IN",
    "hi-IN",
    "bn-IN",
    "ta-IN",
    "te-IN",
    "mr-IN",
    "gu-IN",
    "kn-IN",
    "ml-IN",
    "pa-IN",
    "od-IN",
]


class VerdictSpeakRequest(BaseModel):
    quote: Quote
    lang: SpeechLangCode = "hi-IN"


class VerdictSpeakResponse(BaseModel):
    script: str
    lang: SpeechLangCode = "hi-IN"
    audio_base64: str | None = None
    audio_mime: str | None = None
    source: str = "fixture"
    telemetry: list[TelemetryEvent] = Field(default_factory=list)


class TranslateDraftRequest(BaseModel):
    text: str
    target_lang: SpeechLangCode


class TranslateDraftResponse(BaseModel):
    translated_text: str
    target_lang: SpeechLangCode
    source: str = "fixture"
    telemetry: list[TelemetryEvent] = Field(default_factory=list)


# --- Token Factory: Advisory Cross-Language Compare Row Matcher ---

class MatchRowInput(BaseModel, extra="forbid"):
    id: str = Field(min_length=1, max_length=40)
    description: str = Field(min_length=1, max_length=160)
    unit: str | None = Field(default=None, max_length=24)
    quantity: LedgerNumber | None = None


class CompareMatchRequest(BaseModel, extra="forbid"):
    revision: str = Field(min_length=1, max_length=64)
    estimate_rows: list[MatchRowInput] = Field(default_factory=list, max_length=25)
    final_rows: list[MatchRowInput] = Field(default_factory=list, max_length=25)


class MatchAlternative(BaseModel):
    final_row_id: str
    similarity: float


class SuggestedRowMatch(BaseModel):
    estimate_row_id: str
    final_row_id: str
    similarity: float
    ambiguous: bool = False
    alternatives: list[MatchAlternative] = Field(default_factory=list)


class CompareMatchResponse(BaseModel):
    revision: str
    source: Literal["live", "fixture", "abstain"] = "fixture"
    model: str
    note: str
    matches: list[SuggestedRowMatch] = Field(default_factory=list)
    skipped_row_ids: list[str] = Field(default_factory=list)
    telemetry: list[TelemetryEvent] = Field(default_factory=list)


# --- Content Studio: Controlled Zero-Shot Self-Voice Verdict Pilot ---

class FamilyVoicePreviewRequest(BaseModel, extra="forbid"):
    quote: Quote
    lang: SpeechLangCode = "hi-IN"


class FamilyVoicePreviewResponse(BaseModel):
    script: str
    script_sha256: str
    challenge_id: str | None = None
    lang: SpeechLangCode
    requested_lang: SpeechLangCode
    live_enabled: bool = False
    privacy_notice: str
    telemetry: list[TelemetryEvent] = Field(default_factory=list)


class FamilyVoiceRequest(BaseModel, extra="forbid"):
    quote: Quote
    lang: Literal["en-IN", "hi-IN"] = "hi-IN"
    consent_own_voice: StrictBool
    consent_statement_sha256: str = Field(min_length=64, max_length=64, pattern=r"^[0-9a-fA-F]{64}$")
    challenge_id: str = Field(min_length=16, max_length=64)
    audio_mime: Literal["audio/wav", "audio/x-wav"]
    audio_base64: str = Field(min_length=16, max_length=960_000)


class FamilyVoiceResponse(BaseModel):
    script: str
    lang: Literal["en-IN", "hi-IN"]
    audio_base64: str
    audio_mime: str = "audio/mpeg"
    source: Literal["live"] = "live"
    privacy_notice: str
    telemetry: list[TelemetryEvent] = Field(default_factory=list)
