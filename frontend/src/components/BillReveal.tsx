import { useState } from 'react'

// Static synthetic illustration. Keep it usable while the fixture server wakes.
export function BillReveal({ onCompare, ready, focus }: {
  onCompare?: () => void; ready: boolean; focus?: 'totals' | 'lines'
}) {
  const [expanded, setExpanded] = useState(false)
  return <section className="bill-reveal" aria-label="Synthetic electrician example">
    {!focus && <div className="bill-caption">Electrician visit (synthetic)</div>}
    {focus !== 'lines' && <>
    <div className="bill-track">
      <span>Estimate</span><i aria-hidden="true"><b/><b/></i><strong>₹2,000</strong>
      <span>Final bill</span><i aria-hidden="true"><b/><b/><b/></i><strong>₹2,000</strong>
    </div>
    <div className="bill-key">
      <span>Materials −₹300</span><mark>Visit fee +₹300</mark>
    </div>
    </>}
    {!focus && <button className="text-action" aria-expanded={expanded} aria-controls="fee-explainer"
      onClick={() => setExpanded(!expanded)}>{expanded ? 'Hide breakdown' : 'How did the total stay the same?'}</button>}
    <div hidden={focus !== 'lines' && !expanded} id={focus ? undefined : 'fee-explainer'}>
      <table aria-label="Electrician line comparison">
        <thead><tr><th>Work</th><th>Estimate</th><th>Final</th></tr></thead>
        <tbody>
          <tr><th>Installation</th><td>₹1,000</td><td>₹1,000</td></tr>
          <tr><th>Materials</th><td>₹1,000</td><td>₹700</td></tr>
          <tr><th>Visit fee</th><td>—</td><td><mark>₹300</mark></td></tr>
        </tbody>
      </table>
      {!focus && <p>“Materials cost less. Was the visit fee agreed before the work began?”</p>}
      {onCompare && <button className="btn" disabled={!ready} onClick={onCompare}>Review this bill</button>}
    </div>
  </section>
}
