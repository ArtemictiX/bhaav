import { useEffect, useRef, useState } from 'react'
import type { Page } from '../navigation'
import { BillReveal } from './BillReveal'
import { CopyNote } from './ServicePlan'
import { VoiceAgentPanel } from './VoiceAgentPanel'
import { ShiftBars } from './VisualEvidence'
import './NotebookTour.css'

const seenKey = 'bhaav-tour-opened'
const steps = [
  ['Compare the totals', 'Both bills say ₹2,000. Look at the yellow strip.'],
  ['Find the new charge', 'Materials fell by ₹300, exactly offsetting a new visit fee.'],
  ['Ask before paying', 'Copy a question for the billing desk. You choose when to send it.'],
  ['Practise with Sahaayak', 'Play the negotiation in English or Hindi without calling anyone.'],
  ['Check the receipt', 'The example shows the same work after the vendor waives the fee.'],
]
const question = 'I noticed a ₹300 visit fee on the final bill. Could you tell me when it was agreed or send a corrected bill?'

function Envelope() {
  return <svg viewBox="0 0 94 84" width="94" height="84" aria-hidden="true" fill="none"
    stroke="var(--print)" strokeWidth="2" strokeLinejoin="round" strokeLinecap="round">
    <rect x="4" y="28" width="84" height="52" rx="3" fill="#e3bd00"/>
    <path className="letter-flap" d="M5 29 46 3 87 29Z" fill="var(--yellow)"/>
    <g className="letter-note">
      <rect x="12" y="22" width="67" height="53" rx="2" fill="#fff"/>
      <path d="M21 33h28m-28 7h46m-46 7h36" stroke="#668cab"/>
      <path d="m57 31 4 4 9-10" stroke="#207351" strokeWidth="3"/>
    </g>
    <path d="M5 29 46 56 87 29v50H5Z" fill="var(--yellow)"/>
    <path d="m6 78 30-26m50 26L56 52"/>
    <path className="letter-seal" d="M5 29 46 58 87 29Z" fill="#ffe955"/>
  </svg>
}

export function NotebookTour({ page, resume, onExample }: {
  page: Page; resume: boolean; onExample: () => void
}) {
  const [seen, setSeen] = useState(() => {
    try { return localStorage.getItem(seenKey) === '1' } catch { return false }
  })
  const [opening, setOpening] = useState(false)
  const [active, setActive] = useState(false)
  const [step, setStep] = useState(0)
  const [atTop, setAtTop] = useState(() => window.scrollY < 48)
  const button = useRef<HTMLButtonElement>(null)
  const dialog = useRef<HTMLDialogElement>(null)
  const next = useRef<HTMLButtonElement>(null)
  const timer = useRef<number | undefined>(undefined)
  const launch = useRef(false)
  const last = step === steps.length - 1

  useEffect(() => {
    const update = () => setAtTop(window.scrollY < 48)
    const cancel = () => {
      clearTimeout(timer.current)
      setOpening(false)
      dialog.current?.close()
    }
    const stop = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !dialog.current?.open) cancel()
    }
    window.addEventListener('scroll', update, { passive: true })
    window.addEventListener('hashchange', cancel)
    window.addEventListener('keydown', stop)
    return () => {
      clearTimeout(timer.current)
      window.removeEventListener('scroll', update)
      window.removeEventListener('hashchange', cancel)
      window.removeEventListener('keydown', stop)
    }
  }, [])

  function start() {
    if (opening || dialog.current?.open) return
    setStep(0)
    setOpening(true)
    timer.current = window.setTimeout(() => {
      setOpening(false)
      dialog.current?.showModal()
      setActive(true)
      setSeen(true)
      try { localStorage.setItem(seenKey, '1') } catch { /* Only remember this session. */ }
      next.current?.focus({ preventScroll: true })
    }, window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 540)
  }

  function move(index: number) {
    if (index >= steps.length) return dialog.current?.close()
    setStep(Math.max(0, index))
    next.current?.focus({ preventScroll: true })
  }

  return <>
    <div className="tour-slot" data-intro={!seen && page === 'home'}>
    <div className="tour-dock" data-page={page} data-top={atTop}>
      {!seen && page === 'home' && atTop && !opening && <div className="tour-hint" aria-hidden="true">
        Confused? Start here
        <svg width="48" height="38" viewBox="0 0 48 38" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
          <path d="M2 4Q4 34 42 29" strokeDasharray="1 5"/>
          <path d="m34 22 10 7-8 7"/>
        </svg>
      </div>}
      <div className="tour-pocket">
        <button type="button" ref={button} className="tour-tab" aria-haspopup="dialog"
          aria-label="Start BHAAV tour" title="Start BHAAV tour" data-opening={opening} onClick={start}>
          <Envelope/>
        </button>
      </div>
    </div>
    </div>
    <dialog ref={dialog} className="notebook-tour" aria-labelledby="tour-title" aria-describedby="tour-caption"
      onClose={e => {
        // A nested practice dialog can close without ending the walkthrough.
        if (e.target !== e.currentTarget) {
          if (e.currentTarget.open) next.current?.focus({preventScroll:true})
          return
        }
        setActive(false)
        setStep(0)
        if (launch.current) {
          launch.current = false
          onExample()
        } else button.current?.focus({ preventScroll:true })
      }}
      onKeyDown={e => {
        if ((e.target as Element).closest('dialog') !== dialog.current || e.altKey || e.metaKey || e.ctrlKey ||
          (e.target as Element).matches('input,textarea,select')) return
        if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
          e.preventDefault()
          move(step + (e.key === 'ArrowRight' ? 1 : -1))
        }
      }}>
      <div className="tour-instructions" aria-live="polite" aria-atomic="true">
        <small>Electrician example (synthetic) <b>{step + 1} / {steps.length}</b></small>
        <h2 id="tour-title">{steps[step][0]}</h2>
        <p id="tour-caption">{steps[step][1]}</p>
      </div>
      {active && <section className="tour-spot" key={step} aria-label={steps[step][0]}>
        {step < 2 && <BillReveal ready={false} focus={step === 0 ? 'totals' : 'lines'}/>}
        {step === 2 && <CopyNote text={question}/>}
        {step === 3 && <VoiceAgentPanel live={false} visitDemo onReceipt={() => move(4)}/>}
        {step === 4 && <>
          <div className="shift-labels"><span>Final bill</span><span>Paid</span></div>
          <ShiftBars labels={['Final bill','Paid']} rows={[{ name:'Same work', before:'2000', after:'1700' }]}/>
          <strong><mark>₹300 lower</mark></strong>
          {page !== 'compare' && <button className="text-action tour-try" onClick={() => {
            launch.current = true
            dialog.current?.close()
          }}>{resume ? 'Resume your comparison' : 'Try the electrician example'}</button>}
        </>}
      </section>}
      <div className="tour-nav">
        <button className="text-action" onClick={() => dialog.current?.close()}>Skip</button>
        <button className="btn" disabled={!step} onClick={() => move(step - 1)}>Previous</button>
        <button className="btn btn-primary" ref={next} onClick={() => move(step + 1)}>{last ? 'Finish' : 'Next'}</button>
      </div>
    </dialog>
  </>
}
