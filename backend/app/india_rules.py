from __future__ import annotations

import re
from decimal import Decimal

from app.schemas import Quote, RowFlag, RuleFinding
from app.sectors import PROMPTS, sector_checks

_GST_KEYWORDS = ("gst", "cgst", "sgst", "igst")

_GSTIN_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_GSTIN_FORMAT_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")
_VALID_STATE_CODES = {f"{n:02d}" for n in range(1, 39)} | {"97", "99"}

_COMPOSITION_PATTERNS = (
    "composition scheme",
    "composition dealer",
    "composition taxable person",
    "under composition",
    "bill of supply",
    "not eligible to collect tax",
)

_ASC_OPTIONAL_ADDONS = (
    "engine flush",
    "silencer coating",
    "underbody coating",
    "anti-rust",
    "anti rust",
    "anti-rodent",
    "anti rodent",
    "ac disinfectant",
    "evaporator spray",
    "evaporator cleaning",
    "engine dressing",
    "throttle body flush",
    "nitrogen",
    "injector cleaner",
)

_DEPOSIT_BLANKET_PATTERNS = (
    "one month",
    "1 month",
    "painting deduction",
    "painting charges",
    "flat painting",
    "repainting",
    "deep cleaning lump",
    "move-out painting",
    "move out painting",
)

_CONTRACTOR_LUMP_PATTERNS = (
    "painting work",
    "carpentry work",
    "woodwork",
    "plumbing work",
    "electrical work",
    "flooring work",
    "false ceiling",
    "lump sum",
    "lumpsum",
)

_SPEC_INDICATORS = re.compile(
    r"(?i)\b(?:sq\.?\s*ft|sqft|sft|coat|coats|litre|liter|ltr|kg|mm|ply|bwr|bwp|asian|berger|dulux|nerolac|royale|apex|tractor|jaquar|finolex|havells|oem|bosch|valeo|luk|exedy)\b"
)


def validate_gstin(raw: str) -> tuple[bool, str | None]:
    """Validate 15-char Indian GSTIN format, state/UT code, and Mod-36 check digit."""
    code = re.sub(r"\s+", "", raw).upper()
    if len(code) != 15 or not _GSTIN_FORMAT_RE.fullmatch(code):
        return False, "GSTIN does not match the 15-character Indian GSTIN structure (2-digit state + 10-char PAN + entity + Z + check digit)."
    state_code = code[:2]
    if state_code not in _VALID_STATE_CODES:
        return False, f"State code '{state_code}' is not a valid Indian GST state/UT code (01–38, 97, or 99)."

    total = 0
    for idx, ch in enumerate(code[:14]):
        val = _GSTIN_CHARS.index(ch)
        factor = 2 if (idx % 2 == 1) else 1
        prod = val * factor
        total += (prod // 36) + (prod % 36)
    expected_char = _GSTIN_CHARS[(36 - (total % 36)) % 36]
    if code[14] != expected_char:
        return False, f"GSTIN check digit '{code[14]}' fails Mod-36 verification (expected '{expected_char}') — possible typo or invalid GSTIN."
    return True, None


def _row_labels(quote: Quote, row_ids: list[str]) -> str:
    names = {i.id: (i.description.strip() or "an unnamed line") for i in quote.line_items}
    seen: list[str] = []
    for rid in row_ids:
        label = f"‘{names.get(rid, rid)}’"
        if label not in seen:
            seen.append(label)
    return ", ".join(seen)


def audit_india_rules(quote: Quote, row_flags: list[RowFlag] | None = None) -> list[RuleFinding]:
    """Deterministic Indian billing, consumer-rights & domain trap checks.

    Informational only (never legal/tax advice). Zero LLM calls.
    """
    findings: list[RuleFinding] = []
    row_flags = row_flags or []
    if checks := sector_checks(quote):
        for item in quote.line_items:
            key = checks.get(item.id)
            if key:
                findings.append(RuleFinding(
                    code=key.upper(), severity="amber", row_ids=[item.id],
                    title=item.description, message=PROMPTS[key].en,
                    action="Check the package terms or an itemised bill." if quote.vendor_type == "hospital"
                           else "Compare with the freight quote and supporting receipts." if quote.vendor_type in {"import", "export"}
                           else "Request a written breakdown and check it against the agreed scope.",
                ))

    gst_lines = [
        t for t in quote.tax_lines
        if any(k in (t.label or "").lower() for k in _GST_KEYWORDS)
    ]
    has_gst_tax = bool(gst_lines)
    has_positive_gst = any(
        (t.amount is not None and t.amount > Decimal("0"))
        or (t.rate_percent is not None and t.rate_percent > Decimal("0"))
        for t in gst_lines
    )

    # 1a. Composition Scheme dealer charging GST (CGST Act Sec. 10(4))
    terms_blob = " ".join(
        filter(
            None,
            [
                quote.document_type,
                quote.terms.warranty,
                quote.terms.timeline,
                quote.terms.payment,
                quote.terms.old_parts,
            ],
        )
    ).lower()
    is_composition = quote.composition_declared is True or any(
        pat in terms_blob for pat in _COMPOSITION_PATTERNS
    )
    if is_composition and has_positive_gst:
        findings.append(
            RuleFinding(
                code="COMPOSITION_DEALER_GST",
                severity="red",
                row_ids=[],
                title="Composition Scheme dealer cannot charge GST",
                message=(
                    "This document indicates a Composition Scheme taxpayer (or Bill of Supply), yet GST is charged. "
                    "Under Section 10(4) of the CGST Act, composition dealers are prohibited from collecting GST from customers."
                ),
                citation="CGST Act, 2017 — Section 10(4) (Composition Levy: No Tax Collection)",
                action="Ask the vendor to remove GST or clarify their regular GST registration with a valid Tax Invoice.",
            )
        )

    # 1b. Boolean-only GSTIN validation flag (raw GSTIN strings are never stored on Quote)
    if quote.gstin_present is True and quote.gstin_valid is False:
        findings.append(
            RuleFinding(
                code="INVALID_GSTIN",
                severity="red",
                row_ids=[],
                title="Printed GSTIN failed checksum or format check",
                message="The printed GSTIN did not pass Indian 15-character structure, state-code, or Mod-36 checksum validation.",
                citation="GSTN 15-Character GSTIN Format & Mod-36 Check Digit Specification",
                action="Verify the vendor's GSTIN on the official GST portal (services.gst.gov.in) before paying GST.",
            )
        )
    elif has_gst_tax and quote.gstin_present is False and not is_composition:
        # 1c. GST charged without a visible GSTIN
        findings.append(
            RuleFinding(
                code="GST_WITHOUT_GSTIN",
                severity="amber",
                row_ids=[],
                title="GST charged without a visible GSTIN",
                message=(
                    "This estimate includes GST, but no GSTIN was detected on the document. "
                    "Registered businesses charging GST must issue a proper tax invoice showing GSTIN and tax breakup."
                ),
                citation="CGST Rules, Rule 46 (Tax Invoice) & Consumer Protection Act, 2019 (Sec. 2(47))",
                action="Ask for a valid GST tax invoice with GSTIN before paying GST, or confirm if this is a rough estimate only.",
            )
        )

    # 1d. Auto components billed at 28% GST after 22 September 2025 rate rationalization
    if quote.vendor_type == "garage" and gst_lines:
        single_28 = any(
            t.rate_percent is not None and t.rate_percent >= Decimal("28")
            for t in gst_lines
        )
        cgst_sgst_sum = sum(
            (
                t.rate_percent
                for t in gst_lines
                if t.rate_percent is not None
                and any(k in (t.label or "").lower() for k in ("cgst", "sgst"))
            ),
            Decimal("0"),
        )
        if single_28 or cgst_sgst_sum >= Decimal("28"):
            findings.append(
                RuleFinding(
                    code="AUTO_PARTS_GST_28_POST_SEPT2025",
                    severity="amber",
                    row_ids=[],
                    title="28% GST billed on vehicle estimate — check post-Sept 2025 18% slab",
                    message=(
                        "This garage bill charges 28% GST. Effective 22 September 2025, standard car and two-wheeler "
                        "auto components moved to a uniform 18% GST slab (verify specific HSN codes and exceptions such as tractor parts)."
                    ),
                    citation="GST Council Rate Rationalization (Effective 22 September 2025, PIB Release)",
                    action="Ask the workshop for the HSN code and confirm whether 18% GST applies instead of 28%.",
                )
            )

    # 2. Garage / ASC optional high-margin add-ons (Team-BHP / r/CarsIndia pattern)
    if quote.vendor_type == "garage":
        addon_rows = [
            item.id
            for item in quote.line_items
            if item.readable
            and any(k in item.description.lower() for k in _ASC_OPTIONAL_ADDONS)
        ]
        if addon_rows:
            findings.append(
                RuleFinding(
                    code="ASC_OPTIONAL_ADDON",
                    severity="amber",
                    row_ids=addon_rows,
                    title="Possible optional garage / service-center add-on",
                    message=(
                        f"{_row_labels(quote, addon_rows)} match common optional add-ons (e.g. engine flush, "
                        "coatings, or sprays) that are frequently outside the manufacturer's periodic maintenance schedule."
                    ),
                    citation="Manufacturer Periodic Maintenance Schedule (Owner's Manual)",
                    action="Ask whether this item is required by the manufacturer's service manual; politely decline if optional.",
                )
            )

    # 3. Landlord blanket security deposit deduction (accurate Sec. 108(m) TPA wording)
    if quote.vendor_type == "landlord":
        blanket_rows = [
            item.id
            for item in quote.line_items
            if item.readable
            and any(k in item.description.lower() for k in _DEPOSIT_BLANKET_PATTERNS)
        ]
        if blanket_rows:
            findings.append(
                RuleFinding(
                    code="UNITEMIZED_DEPOSIT_DEDUCTION",
                    severity="amber",
                    row_ids=blanket_rows,
                    title="Blanket move-out deduction without itemized bills",
                    message=(
                        f"{_row_labels(quote, blanket_rows)} charge a blanket painting/cleaning deduction. "
                        "Section 108(m) of the Transfer of Property Act covers reasonable wear and tear on leased property; "
                        "security-deposit deductions are governed by your signed rental agreement, so verify the exit clause and ask for actual contractor receipts."
                    ),
                    citation="Transfer of Property Act, 1882 — Sec. 108(m) (reasonable wear & tear); deposit deductions depend on your signed agreement",
                    action="Check your signed agreement's exit clause and politely request itemized painter/contractor receipts for actual costs.",
                )
            )

    # 4. Contractor lump-sum missing area/material/brand specs
    if quote.vendor_type == "contractor":
        vague_contractor_rows = [
            item.id
            for item in quote.line_items
            if item.readable
            and any(k in item.description.lower() for k in _CONTRACTOR_LUMP_PATTERNS)
            and not _SPEC_INDICATORS.search(item.description)
            and (item.unit is None or item.quantity is None)
        ]
        if vague_contractor_rows:
            findings.append(
                RuleFinding(
                    code="CONTRACTOR_MISSING_SPEC",
                    severity="amber",
                    row_ids=vague_contractor_rows,
                    title="Contractor lump sum missing area, coats, or material brand",
                    message=(
                        f"{_row_labels(quote, vague_contractor_rows)} quote a lump sum without sq.ft, number of coats, "
                        "or exact paint/material brand (e.g., emulsion grade or plywood type)."
                    ),
                    citation="Written Scope Best Practice (Prevents mid-job material downgrade or extra charges)",
                    action="Request sq.ft measurement, exact brand/grade, and number of coats in writing before paying an advance.",
                )
            )

    # 5. Right to an itemized bill under Consumer Protection Act, 2019
    lump_flag_rows = [
        rf.row_id for rf in row_flags if rf.label == "vague_lump_sum"
    ]
    misc_fee_rows = [
        item.id
        for item in quote.line_items
        if item.readable
        and any(k in item.description.lower() for k in ("misc", "consumables", "sundries", "lump sum", "lumpsum"))
    ]
    itemized_rows = sorted(set(lump_flag_rows + misc_fee_rows))
    if itemized_rows and quote.vendor_type not in {"import", "export", "hospital"}:
        findings.append(
            RuleFinding(
                code="CONSUMER_ITEMIZED_RIGHT",
                severity="grey",
                row_ids=itemized_rows,
                title="Right to an itemized breakdown",
                message=(
                    f"{_row_labels(quote, itemized_rows)} bundle charges without an itemized split. "
                    "Consumers have the right to know exact pricing, quantities, and individual charges before paying."
                ),
                citation="Consumer Protection Act, 2019 — Sec. 2(9) (Right to be Informed) & Sec. 2(47) (Unfair Trade Practice)",
                action="Politely ask for an itemized breakup of every lump-sum or 'misc consumables' entry.",
            )
        )

    return findings
