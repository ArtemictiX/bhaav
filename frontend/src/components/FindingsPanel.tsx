import type { AuditResult, LineItem } from '../types'

interface Props {
  audit: AuditResult
  lineItems?: LineItem[]
  stale?: boolean
  onHighlightRows?: (rowIds: string[]) => void
}

const MATH_TITLES: Record<string, string> = {
  DOCUMENT_INCONCLUSIVE: 'Check all pages',
  SOURCE_INCONCLUSIVE: 'Check the printed figures',
  RATE_BASIS_INCONCLUSIVE: 'Check units and discounts',
  ROUNDING_INCONCLUSIVE: 'Check line rounding',
  ROW_ARITHMETIC_MISMATCH: 'Row arithmetic mismatch',
  SUBTOTAL_MISMATCH: 'Subtotal mismatch',
  TAX_RATE_MISMATCH: 'Tax calculation mismatch',
  TOTAL_MISMATCH: 'Final total mismatch',
  DUPLICATE_ROW: 'Possible duplicate line item',
  POSSIBLE_DOUBLE_GST: 'Possible double GST',
  ITEMS_INCONCLUSIVE: 'Missing item amount',
  SUBTOTAL_INCONCLUSIVE: 'Subtotal unverified (incomplete rows)',
  TAX_INCONCLUSIVE: 'Tax check incomplete',
  TOTAL_INCONCLUSIVE: 'Final total unverified (incomplete rows)',
  GROSS_ROWS_INCONCLUSIVE: 'Row amounts may include GST',
  NEGATIVE_AMOUNT_REVIEW: 'Negative figure needs review',
  DISCOUNT_CONFLICT: 'Conflicting discount amounts',
  DISCOUNT_INCONCLUSIVE: 'Discount amount incomplete',
}

function formatShowOnBillLabel(rowIds: string[], rowNumMap: Map<string, number>): string {
  const nums = rowIds.map((id) => rowNumMap.get(id)).filter((n): n is number => n !== undefined)
  if (nums.length === 1) return `Show row ${nums[0]} on bill`
  if (nums.length > 1) return `Show rows ${nums.join(', ')} on bill`
  return 'Show highlighted line on bill'
}

export function FindingsPanel({ audit, lineItems = [], stale = false, onHighlightRows }: Props) {
  const { math_findings, rule_findings, quote_flags } = audit
  const rowNumMap = new Map(lineItems.map((item, idx) => [item.id, idx + 1]))
  const redFindings = math_findings.filter((f) => f.severity === 'red')
  const incompleteFindings = math_findings.filter((f) => f.severity === 'amber' && f.code.endsWith('_INCONCLUSIVE'))
  const duplicateAndTaxAmber = math_findings.filter((f) => f.severity === 'amber' && !f.code.endsWith('_INCONCLUSIVE'))
  const hasGrossOnlyInconclusive =
    incompleteFindings.some((f) => f.code === 'GROSS_ROWS_INCONCLUSIVE') &&
    !incompleteFindings.some((f) => ['ITEMS_INCONCLUSIVE', 'SUBTOTAL_INCONCLUSIVE', 'TOTAL_INCONCLUSIVE'].includes(f.code))

  return (
    <div className={stale ? 'suspended-panel' : ''}>
      {stale && (
        <div className="banner amber" style={{ marginBottom: 12 }}>
          Findings are paused until the latest line items have been checked.
        </div>
      )}

      <div className="section-label">Confirmed arithmetic checks</div>
      {redFindings.length === 0 ? (
        audit.math_status === 'inconclusive' ? (
          <div className="finding-item amber">
            <div className="finding-title" style={{ color: 'var(--amber)' }}>
              Arithmetic check inconclusive
            </div>
            <p className="finding-msg">
              {hasGrossOnlyInconclusive
                ? 'Line-item amounts match the total including tax while a separate GST summary is also shown. Confirm whether the printed row amounts already include GST.'
                : 'One or more rows, tax lines, or figures need review before totals can be verified. Check the flagged details below against the original bill.'}
            </p>
          </div>
        ) : (
          <div className="finding-item" style={{ background: 'var(--green-bg)', borderColor: 'var(--green-border)' }}>
            <div className="finding-title" style={{ color: 'var(--green)' }}>
              {duplicateAndTaxAmber.length ? 'Review the highlighted items' : 'No arithmetic mismatches found'}
            </div>
            <p className="finding-msg">
              {duplicateAndTaxAmber.length > 0
                ? 'Stated totals reconcile with readable rows, but review the verification check(s) below.'
                : 'Check the amounts against the original document before paying.'}
            </p>
          </div>
        )
      ) : (
        <div className="finding-list">
          {redFindings.map((f, idx) => (
            <div key={`${f.code}-${idx}`} className="finding-item red">
              <div className="finding-top">
                <span className="finding-title">{MATH_TITLES[f.code] ?? f.code.replace(/_/g, ' ')}</span>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, alignItems: 'center' }}>
                  {f.row_ids.length > 0 && onHighlightRows && (
                    <button
                      type="button"
                      className="btn btn-sm"
                      aria-label={formatShowOnBillLabel(f.row_ids, rowNumMap)}
                      onClick={() => onHighlightRows(f.row_ids)}
                    >
                      Show on bill
                    </button>
                  )}
                  {f.delta && (
                    <span className="badge red" style={{ fontFamily: 'var(--mono)' }}>
                      Δ ₹{f.delta}
                    </span>
                  )}
                </div>
              </div>
              <p className="finding-msg">{f.message}</p>
            </div>
          ))}
        </div>
      )}

      {incompleteFindings.length > 0 && (
        <>
          <div className="section-label">Check these details against the original</div>
          <div className="finding-list">
            {incompleteFindings.map((f, idx) => (
              <div key={`${f.code}-${idx}`} className="finding-item amber">
                <div className="finding-top">
                  <span className="finding-title">{MATH_TITLES[f.code] ?? f.code.replace(/_/g, ' ')}</span>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, alignItems: 'center' }}>
                    {f.row_ids.length > 0 && onHighlightRows && (
                      <button
                        type="button"
                        className="btn btn-sm"
                        aria-label={formatShowOnBillLabel(f.row_ids, rowNumMap)}
                        onClick={() => onHighlightRows(f.row_ids)}
                      >
                        Show on bill
                      </button>
                    )}
                    <span className="badge amber">Unverified</span>
                  </div>
                </div>
                <p className="finding-msg">{f.message}</p>
              </div>
            ))}
          </div>
        </>
      )}

      {duplicateAndTaxAmber.length > 0 && (
        <>
          <div className="section-label">Duplicate and double-tax checks</div>
          <div className="finding-list">
            {duplicateAndTaxAmber.map((f, idx) => (
              <div key={`${f.code}-${idx}`} className="finding-item amber">
                <div className="finding-top">
                  <span className="finding-title">{MATH_TITLES[f.code] ?? f.code.replace(/_/g, ' ')}</span>
                  <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, alignItems: 'center' }}>
                    {f.row_ids.length > 0 && onHighlightRows && (
                      <button
                        type="button"
                        className="btn btn-sm"
                        aria-label={formatShowOnBillLabel(f.row_ids, rowNumMap)}
                        onClick={() => onHighlightRows(f.row_ids)}
                      >
                        Show on bill
                      </button>
                    )}
                    {f.delta && (
                      <span className="badge amber" style={{ fontFamily: 'var(--mono)' }}>
                        Review ₹{f.delta}
                      </span>
                    )}
                  </div>
                </div>
                <p className="finding-msg">{f.message}</p>
              </div>
            ))}
          </div>
        </>
      )}

      <div className="section-label">India Consumer &amp; Billing Rule Pack (Informational)</div>
      {rule_findings.length === 0 ? (
        <p className="card-sub">No domain or billing-rule alerts triggered on this quote.</p>
      ) : (
        <div className="finding-list">
          {rule_findings.map((r, idx) => (
            <div key={`${r.code}-${idx}`} className={`finding-item ${r.severity}`}>
              <div className="finding-top">
                <span className="finding-title">{r.title}</span>
                <div style={{ display: 'flex', flexWrap: 'wrap', gap: 6, alignItems: 'center' }}>
                  {r.row_ids.length > 0 && onHighlightRows && (
                    <button
                      type="button"
                      className="btn btn-sm"
                      aria-label={formatShowOnBillLabel(r.row_ids, rowNumMap)}
                      onClick={() => onHighlightRows(r.row_ids)}
                    >
                      Show on bill
                    </button>
                  )}
                  <span className={`badge ${r.severity}`}>{r.code.replace(/_/g, ' ')}</span>
                </div>
              </div>
              <p className="finding-msg">{r.message}</p>
              <div className="finding-meta">
                <strong>Next step:</strong> {r.action}
                {r.citation && (
                  <>
                    <br />
                    <strong>Reference:</strong> {r.citation}
                  </>
                )}
              </div>
            </div>
          ))}
        </div>
      )}

      {quote_flags.length > 0 && (
        <>
          <div className="section-label">Missing Terms &amp; Omissions (Sarvam Prism)</div>
          <div className="finding-list">
            {quote_flags.map((qf) => (
              <div key={qf.code} className={`finding-item ${qf.severity}`}>
                <div className="finding-top">
                  <span className="finding-title">{qf.label}</span>
                  <span className={`badge ${qf.severity}`}>
                    {qf.probability !== null ? `${Math.round(qf.probability * 100)}%` : qf.source}
                  </span>
                </div>
                <p className="finding-msg">{qf.message}</p>
              </div>
            ))}
          </div>
        </>
      )}
    </div>
  )
}
