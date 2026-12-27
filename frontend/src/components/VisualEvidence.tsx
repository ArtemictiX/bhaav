import { useState } from 'react'
import { money } from '../navigation'
import { toPaise } from '../utils/money'
import type { CompareResult } from '../types'

export function BillWalkthrough({ stops, selected, onSelect }: {
  stops: { id: string; rowNum: number; message: string }[]; selected?: string; onSelect: (id: string) => void
}) {
  const index = stops.findIndex(s => s.id === selected)
  if (!stops.length) return null
  const current = stops[index]
  return <section className="bill-tour" aria-label="Photo checks">
    <div className="tools">
      <strong>{current ? 'Check ' + (index + 1) + ' of ' + stops.length : 'Lines to check (' + stops.length + ')'}</strong>
      {(!current || stops.length > 1) && <button className="btn btn-sm" onClick={() =>
        onSelect(stops[(index + 1) % stops.length].id)}>
        {!current ? 'Show first line' : index === stops.length - 1 ? 'Back to first' : 'Next line'}
      </button>}
    </div>
    {current && <p role="status">Row {current.rowNum}. {current.message}</p>}
  </section>
}

// Draw only amounts already reconciled by the server. Widths are presentation only.
export function ShiftBars({ rows, labels = ['Before', 'After'] }: {
  rows: { name: string; before: string | null; after: string }[]; labels?: [string, string]
}) {
  const max = rows.reduce((peak, row) => Math.max(peak, Number(toPaise(row.before)), Number(toPaise(row.after))), 0)
  if (!max) return null
  return <div className="shift-bars">
    {rows.map((row, i) => <div key={i}>
      <strong>{row.name}</strong>
      <div className="shift-track" aria-hidden="true">
        <i style={{ width: Number(toPaise(row.before)) / max * 100 + '%' }}/>
        <i style={{ width: Number(toPaise(row.after)) / max * 100 + '%' }}/>
      </div>
      <span><span className="sr-only">{labels[0]}: </span>{row.before === null ? 'No match' : money(row.before)}</span>
      <span><span className="sr-only">{labels[1]}: </span>{money(row.after)}</span>
    </div>)}
  </div>
}

export function ChangeMap({ result }: { result: CompareResult }) {
  const [all, setAll] = useState(false)
  const rows = result.findings.flatMap(f => {
    if (!['PRICE_CREEP','AMOUNT_DECREASE','UNAPPROVED_NEW_ITEM'].includes(f.code) ||
        !f.estimate_amount || !f.final_amount || f.estimate_amount.startsWith('-') || f.final_amount.startsWith('-')) return []
    return [{ name: f.description, before: f.estimate_row_id == null ? null : f.estimate_amount, after: f.final_amount }]
  })
  if (!rows.length || result.has_conflict || result.total_delta === null) return null
  return <section className="change-map" aria-label="Line changes">
    <h2>{toPaise(result.total_delta) === 0n ? 'The same total hides changes' : 'Where charges changed'}</h2>
    <div className="shift-labels"><span>Estimate</span><span>Final bill</span></div>
    <ShiftBars labels={['Estimate', 'Final bill']} rows={all ? rows : rows.slice(0, 3)} />
    {rows.length > 3 && <button className="text-action" aria-expanded={all} onClick={() => setAll(!all)}>
      {all ? 'Show fewer' : 'Show all ' + rows.length + ' changes'}</button>}
    {result.findings.some(f => f.code === 'UNAPPROVED_NEW_ITEM') &&
      <small>Check whether an unmatched charge was renamed.</small>}
  </section>
}
