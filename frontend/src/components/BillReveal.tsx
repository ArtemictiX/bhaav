import { useRef, useState } from 'react'
import { CopyNote } from './ServicePlan'
import { VoiceAgentPanel } from './VoiceAgentPanel'
import { ShiftBars } from './VisualEvidence'
import './BillReveal.css'

const visitQuestions = {
  English: 'Materials cost ₹300 less. Could you check when we agreed to the new ₹300 visit fee?',
  हिन्दी: 'सामान के ₹300 कम हुए हैं। ज़रा बताएँगे कि ₹300 विज़िट फ़ीस कब तय हुई थी?',
  Hinglish: 'Samaan ke ₹300 kam hue. Please check karenge, ₹300 visit fee kab decide hui thi?',
}

export function VisitQuestion({ language = 'English' }: { language?: keyof typeof visitQuestions }) {
  return <CopyNote key={language} text={visitQuestions[language]}/>
}

export function VisitReceipt() {
  return <>
    <div className="shift-labels"><span>Final bill</span><span>Paid</span></div>
    <ShiftBars labels={['Final bill','Paid']} rows={[{ name:'Same work', before:'2000', after:'1700' }]}/>
    <strong><mark>₹300 lower</mark></strong>
  </>
}

function VisitLines({ home = false }: { home?: boolean }) {
  return <table aria-label="Electrician line comparison">
    <thead><tr><th scope="col">Work</th><th scope="col">Estimate</th><th scope="col">Final</th></tr></thead>
    <tbody>
      <tr><th scope="row">Installation</th><td>₹1,000</td><td>₹1,000</td></tr>
      <tr><th scope="row">Materials</th><td>₹1,000</td><td><span className="material-cost">₹700</span></td></tr>
      <tr><th scope="row">Visit fee</th><td><span aria-hidden="true">—</span><span className="sr-only">Not listed</span></td>
        <td><mark>₹300{home && <svg aria-hidden="true" viewBox="0 0 84 44" fill="none">
          <path pathLength="1" d="M68 6C43 -1 3 8 3 24S50 47 74 32C93 18 70 1 36 7"/>
          <g className="ink-pencil" stroke="#34363a" strokeWidth="1.6" strokeLinejoin="round">
            <g transform="rotate(-114)">
              <path fill="#ffda5d" d="M0 0 12 -5H66Q70 -5 70 0T66 5H12Z"/>
              <path fill="#ffd3ae" d="M0 0 12 -5V5Z"/>
              <path fill="#34363a" d="M0 0 4 -1.7V1.7Z"/>
              <path fill="#f6a19c" d="M59 -5H66Q70 -5 70 0T66 5H59Z"/>
              <path d="M12 1H54M54 -5V5"/>
            </g>
          </g>
        </svg>}</mark></td></tr>
    </tbody>
    {home && <tfoot><tr><th scope="row">Total</th><td>₹2,000</td><td>₹2,000</td></tr></tfoot>}
  </table>
}

// Local synthetic example stays interactive during server startup.
export function BillReveal({ onCompare, ready, focus }: {
  onCompare?: () => void; ready: boolean; focus?: 'totals' | 'lines'
}) {
  const [view, setView] = useState<'bill'|'ask'|'receipt'>('bill')
  const sheet = useRef<HTMLDivElement>(null)
  const [language, setLanguage] = useState<keyof typeof visitQuestions>('English')
  function show(next: typeof view) {
    setView(next)
    sheet.current?.focus()
  }
  return <section className="bill-reveal" aria-label="Synthetic electrician example">
    {focus === 'totals' ? <>
      <div className="bill-track">
        <span>Estimate</span><i aria-hidden="true"><b/><b/></i><strong>₹2,000</strong>
        <span>Final bill</span><i aria-hidden="true"><b/><b/><b/></i><strong>₹2,000</strong>
      </div>
      <div className="bill-key">
        <span>Materials −₹300</span><mark>Visit fee +₹300</mark>
      </div>
    </> : focus === 'lines' ? <VisitLines/> : <>
      <header><strong>Electrician</strong><span>Synthetic example</span></header>
      <div className="visit-sheet" id="visit-sheet" ref={sheet} tabIndex={-1}>
        {view === 'receipt' ? <div className="visit-proof">
          <h2>Sample receipt</h2>
          <VisitReceipt/>
          <p>In this simulation, the electrician waived the visit fee. No savings were logged.</p>
        </div> : view === 'ask' ? <div className="visit-message">
          <label>Ask in
            <select value={language} onChange={e => setLanguage(e.target.value as keyof typeof visitQuestions)}>
              {Object.keys(visitQuestions).map(name => <option key={name}>{name}</option>)}
            </select>
          </label>
          <VisitQuestion language={language}/>
        </div> : <>
          <VisitLines home/>
          <p>Materials cost <strong>₹300 less</strong>. The new <strong>₹300 visit fee</strong> made up the difference.</p>
        </>}
      </div>
      <footer>
        {view === 'bill' && <button className="btn btn-primary" aria-controls="visit-sheet"
          onClick={() => show('ask')}>Ask about ₹300</button>}
        {view === 'ask' && <VoiceAgentPanel live={false} visitDemo introLanguage={language === 'हिन्दी' ? 'hi-IN' : 'en-IN'}
          onReceipt={() => show('receipt')}/>}
        {view !== 'ask' && (onCompare
          ? <button className="text-action" disabled={!ready} onClick={onCompare}>Explore bill</button>
          : <a href="#compare" className="text-action">Resume</a>)}
        {view !== 'bill' && <button className="text-action" aria-controls="visit-sheet"
          onClick={() => show('bill')}>Back to bill</button>}
      </footer>
    </>}
  </section>
}
