import type { LineItem, Quote, TaxLine } from '../types'

// Matches plain decimals, valid Indian grouping (1,45,000), or valid Western grouping (145,000)
const PLAIN_DEC = /^-?\d+(?:\.\d+)?$/
const INDIAN_GROUPED = /^-?\d{1,2}(?:,\d{2})+,\d{3}(?:\.\d+)?$/
const WESTERN_GROUPED = /^-?\d{1,3}(?:,\d{3})+(?:\.\d+)?$/

// Unicode zero codepoints for 10 major Indic numeral blocks + fullwidth digits
const INDIC_ZERO_RANGES = [
  0x0966, // Devanagari (०-९)
  0x09e6, // Bengali (০-৯)
  0x0a66, // Gurmukhi (੦-੯)
  0x0ae6, // Gujarati (૦-૯)
  0x0b66, // Odia (୦-୯)
  0x0be6, // Tamil (௦-௯)
  0x0c66, // Telugu (౦-౯)
  0x0ce6, // Kannada (೦-೯)
  0x0d66, // Malayalam (൦-൯)
  0xff10, // Fullwidth (０-９)
]

export function normalizeIndicDigits(raw: string): string {
  let out = ''
  for (let i = 0; i < raw.length; i++) {
    const code = raw.charCodeAt(i)
    let mapped: string | null = null
    for (const zero of INDIC_ZERO_RANGES) {
      if (code >= zero && code <= zero + 9) {
        mapped = String(code - zero)
        break
      }
    }
    out += mapped ?? raw[i]
  }
  return out
}

export interface NumericValidation {
  value: string | null
  error: string | null
}

/** Validate and normalize a numeric/INR string before sending to FastAPI.
 * Accepts plain numbers (2400), Indian grouping (1,45,000), and Western grouping (2,400),
 * while rejecting malformed comma grouping like "2,4,0" or non-numeric garbage.
 */
export function normalizeNumericInput(raw: string | null | undefined): NumericValidation {
  if (raw === null || raw === undefined) return { value: null, error: null }
  let text = normalizeIndicDigits(raw.trim())
  if (!text) return { value: null, error: null }

  text = text.replace(/^(?:₹|rs\.?|inr)\s*/i, '').replace(/\s*\/-\s*$/, '').trim()
  if (!text) return { value: null, error: 'Enter a valid number (e.g. 2400 or 2,400).' }

  const valid =
    PLAIN_DEC.test(text) || INDIAN_GROUPED.test(text) || WESTERN_GROUPED.test(text)
  if (!valid) {
    return {
      value: null,
      error: `Invalid number "${raw.trim()}" — use digits with standard commas (e.g. 2400 or 2,400).`,
    }
  }
  return { value: text.replace(/,/g, ''), error: null }
}

export function validateAndNormalizeQuote(quote: Quote): {
  normalized: Quote
  errors: Record<string, string>
} {
  const errors: Record<string, string> = {}

  const line_items = quote.line_items.map((item, index) => {
    const rowName = item.description.trim() || `Line ${index + 1}`
    const q = normalizeNumericInput(item.quantity)
    const r = normalizeNumericInput(item.rate)
    const a = normalizeNumericInput(item.amount)
    if (q.error) errors[`${item.id}.quantity`] = `${rowName} Qty: ${q.error}`
    if (r.error) errors[`${item.id}.rate`] = `${rowName} Rate: ${r.error}`
    if (a.error) errors[`${item.id}.amount`] = `${rowName} Amount: ${a.error}`
    return {
      ...item,
      quantity: q.value,
      rate: r.value,
      amount: a.value,
    }
  })

  const tax_lines = quote.tax_lines.map((tax, idx) => {
    const rp = normalizeNumericInput(tax.rate_percent)
    const amt = normalizeNumericInput(tax.amount)
    const tb = normalizeNumericInput(tax.taxable_base)
    if (rp.error) errors[`tax.${idx}.rate_percent`] = `Tax ${idx + 1} %: ${rp.error}`
    if (amt.error) errors[`tax.${idx}.amount`] = `Tax ${idx + 1} Amount: ${amt.error}`
    if (tb.error) errors[`tax.${idx}.taxable_base`] = `Tax ${idx + 1} Base: ${tb.error}`
    return {
      ...tax,
      rate_percent: rp.value,
      amount: amt.value,
      taxable_base: tb.value,
    }
  })

  const sub = normalizeNumericInput(quote.subtotal_stated)
  const disc = normalizeNumericInput(quote.discount)
  const tot = normalizeNumericInput(quote.total_stated)
  if (sub.error) errors['subtotal_stated'] = `Subtotal: ${sub.error}`
  if (disc.error) errors['discount'] = `Discount: ${disc.error}`
  if (tot.error) errors['total_stated'] = `Total: ${tot.error}`

  return {
    normalized: {
      ...quote,
      line_items,
      tax_lines,
      subtotal_stated: sub.value,
      discount: disc.value,
      total_stated: tot.value,
    },
    errors,
  }
}

export function isNegativeNumeric(raw: string | null | undefined): boolean {
  const checked = normalizeNumericInput(raw)
  return checked.error === null && checked.value !== null && checked.value.startsWith('-') && /[1-9]/.test(checked.value)
}

export function isAmbiguousNegativeItem(item: LineItem): boolean {
  if (item.item_type === 'discount') {
    return isNegativeNumeric(item.quantity)
  }
  return (
    isNegativeNumeric(item.amount) ||
    isNegativeNumeric(item.rate) ||
    isNegativeNumeric(item.quantity)
  )
}

export function isAmbiguousNegativeTax(tax: TaxLine): boolean {
  return (
    isNegativeNumeric(tax.amount) ||
    isNegativeNumeric(tax.rate_percent) ||
    isNegativeNumeric(tax.taxable_base)
  )
}

export function hasAmbiguousNegativeQuote(quote: Quote): boolean {
  return (
    quote.line_items.some(isAmbiguousNegativeItem) ||
    quote.tax_lines.some(isAmbiguousNegativeTax) ||
    isNegativeNumeric(quote.subtotal_stated) ||
    isNegativeNumeric(quote.total_stated)
  )
}

/** Exact integer-paise parser & formatter (zero floating-point drift). */
export function toPaise(val: string | null | undefined): bigint {
  if (!val) return 0n
  const cleaned = normalizeIndicDigits(val.trim()).replace(/,/g, '')
  const m = /^(-?)(\d+)(?:\.(\d{1,2})\d*)?$/.exec(cleaned)
  if (!m) return 0n
  const sign = m[1] === '-' ? -1n : 1n
  const whole = BigInt(m[2])
  const frac = BigInt((m[3] ?? '').padEnd(2, '0'))
  return sign * (whole * 100n + frac)
}

export function formatPaise(paise: bigint): string {
  const neg = paise < 0n
  const abs = neg ? -paise : paise
  const whole = abs / 100n
  const frac = (abs % 100n).toString().padStart(2, '0')
  const wholeFormatted = Number(whole).toLocaleString('en-IN')
  return `${neg ? '-' : ''}${wholeFormatted}${frac === '00' ? '' : `.${frac}`}`
}
