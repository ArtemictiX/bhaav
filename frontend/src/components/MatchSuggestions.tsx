import { useEffect, useRef, useState } from 'react'
import { suggestMatches } from '../api'
import type { MatchResponse, Quote } from '../types'

function rows(quote: Quote, prefix: string) {
  return quote.line_items.flatMap(({ description, quantity, unit, readable }, i) =>
    readable && description.trim() && description.length <= 160 && (unit?.length ?? 0) <= 24
      ? [{ id: prefix + (i + 1), description: description.trim(), quantity, unit }] : [])
}

export function MatchSuggestions({ estimate, finalBill, live }: { estimate: Quote; finalBill: Quote; live: boolean }) {
  const left = rows(estimate, 'e')
  const right = rows(finalBill, 'f')
  const [selected, select] = useState<string[]>([])
  const [result, show] = useState<MatchResponse>()
  const [busy, setBusy] = useState(false)
  const [failed, setFailed] = useState(false)
  const request = useRef<AbortController | null>(null)
  useEffect(() => () => request.current?.abort(), [])
  const included = (row: { id: string }) => !live || selected.includes(row.id)
  const estimate_rows = left.filter(included)
  const final_rows = right.filter(included)
  const valid = [estimate_rows, final_rows].every(side => side.length && side.length <= 25)
  function reset() {
    request.current?.abort()
    setBusy(false)
    show(undefined)
    setFailed(false)
  }
  async function run() {
    reset()
    const controller = new AbortController()
    request.current = controller
    const revision = 'cmp-' + Date.now()
    setBusy(true)
    try {
      const data = await suggestMatches({ revision, estimate_rows, final_rows }, controller.signal)
      if (controller.signal.aborted) return
      if (data.revision !== revision || data.source === 'abstain') throw Error()
      show(data)
    } catch {
      if (!controller.signal.aborted) setFailed(true)
    } finally {
      if (!controller.signal.aborted) setBusy(false)
    }
  }
  const pairs = result?.matches.flatMap(m => {
    const a = estimate_rows.find(r => r.id === m.estimate_row_id)
    const b = final_rows.find(r => r.id === m.final_row_id)
    if (!a || !b || m.ambiguous || result.matches.some(other => other !== m &&
      (other.estimate_row_id === a.id || other.final_row_id === b.id))) return []
    return [{ a, b }]
  })
  return <details className="notebook-extra" onToggle={e => {
    if (!e.currentTarget.open) { reset(); select([]) }
  }}>
    <summary>Suggest cross-language matches</summary>
    <p>Compare descriptions only. Suggestions leave totals, work orders and savings unchanged.</p>
    {live ? <>
      <p>Choose up to 25 rows per bill. Sarvam receives the selected descriptions. Exclude personal or medical details.</p>
      {[left, right].map((side, index) => <fieldset key={index}>
        <legend>{index ? 'Final bill' : 'Estimate'}</legend>
        {side.map(row => <label key={row.id}>
          <input type="checkbox" checked={included(row)} onChange={() => {
            reset()
            select(included(row) ? selected.filter(id => id !== row.id) : [...selected, row.id])
          }} />{row.id.slice(1)}. {row.description}
        </label>)}
      </fieldset>)}
    </> : <p>Demo uses shared words only. It cannot match across writing systems.</p>}
    {!valid && <p>Select or provide 1 to 25 readable descriptions per bill.</p>}
    <button className="btn" disabled={!valid || busy} onClick={run}>{busy ? 'Checking…' : live ? 'Send selected rows' : 'Try demo matches'}</button>
    {busy && <button className="btn" onClick={reset}>Cancel</button>}
    <div role="status">
      {failed && <p>Suggestions unavailable. You can still compare the bills manually.</p>}
      {live && result?.source === 'fixture' && <p>Demo results use shared words only.</p>}
      {pairs && !pairs.length && <p>No clear pairs. Check the descriptions manually.</p>}
      {pairs?.map(({a,b}) => <p key={a.id}><strong>Possible match</strong><br/>Estimate {a.id.slice(1)}. {a.description}<br/>Final {b.id.slice(1)}. {b.description}</p>)}
      {!!result && (!!result.skipped_row_ids.length || result.matches.length !== pairs?.length) && <p>Some rows were skipped or ambiguous.</p>}
    </div>
  </details>
}
