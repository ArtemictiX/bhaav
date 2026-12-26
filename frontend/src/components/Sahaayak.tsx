import { useEffect, useRef, useState } from 'react'
import { questionsFor, type PracticeLanguage, type QuestionBook } from '../api'
import { startConversation } from '../samvaad'
import type { VendorType } from '../types'
import './Sahaayak.css'

const topics: Partial<Record<VendorType, string>> = {
  general: 'What the fee covers', electrician: 'Visit and fitting charges', pharmacy: 'Pack size and quantity',
  retail: 'Receipt quantities', electronics: 'Replacement parts', home_service: 'Inspection fee',
  lab: 'Sample collection', caterer: 'Plate count',
  garage: 'Fitting and labour', hospital: 'Package exclusions', landlord: 'Receipts for deductions',
  contractor: 'Area and rate', import: 'Free storage days', export: 'Terminal handling',
}
type Props = { sector: VendorType; enabled: boolean }

export function Sahaayak({ sector, enabled }: Props) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [open, setOpen] = useState(false)
  const [language, selectLanguage] = useState<PracticeLanguage>('English')
  useEffect(() => {
    if (open) dialog.current?.showModal()
  }, [open])
  return <>
    <button className="text-action" onClick={() => setOpen(true)}>Practise with Sahaayak</button>
    {open && <dialog ref={dialog} className="call-sheet sahaayak" aria-labelledby="sahaayak-heading"
      onClose={() => setOpen(false)}>
      <header>
        <h2 id="sahaayak-heading">BHAAV Sahaayak</h2>
        <button className="btn" onClick={() => dialog.current?.close()}>Close</button>
      </header>
      <Session key={sector + language} language={language} selectLanguage={selectLanguage}
        sector={sector} enabled={enabled}/>
    </dialog>}
  </>
}

function Session({ sector, enabled, language, selectLanguage }: Props & {
  language: PracticeLanguage
  selectLanguage: (value: PracticeLanguage) => void
}) {
  const [book, setBook] = useState<QuestionBook>()
  const [play, setPlay] = useState<'desk' | 'customer'>('customer')
  const [topic, setTopic] = useState('sector')
  const [status, setStatus] = useState('Loading questions…')
  const [loadFailed, setLoadFailed] = useState(false)
  const [active, setActive] = useState(false)
  const [history, setHistory] = useState<string[]>([])
  const [preview, setPreview] = useState(false)
  const [retry, setRetry] = useState(0)
  const stop = useRef<(() => void) | null>(null)
  const desk = ['hospital','lab','pharmacy','retail'].includes(sector) ? 'Billing desk' : sector === 'landlord' ? 'Landlord' : 'Vendor'
  const line = book?.lines.find(item => item.topic === topic)

  useEffect(() => {
    const request = new AbortController()
    questionsFor(sector, language, request.signal).then(data => {
      if (!request.signal.aborted) { setBook(data); setStatus('') }
    }).catch(() => {
      if (!request.signal.aborted) {
        setStatus('Couldn’t load questions. Check the connection.')
        setLoadFailed(true)
      }
    })
    return () => { request.abort(); stop.current?.() }
  }, [sector, language, retry])

  function start() {
    if (!enabled || active || !line) return
    setActive(true)
    setPreview(false)
    setHistory([])
    stop.current = startConversation({ sector, language, play, topic }, setStatus,
      text => setHistory(prev => [...prev.slice(-1), text]),
      message => { setActive(false); setStatus(message); stop.current = null })
  }

  function reset() {
    stop.current?.()
    stop.current = null
    setHistory([])
    setActive(false)
    setStatus('')
    setPreview(false)
  }

  return <>
    <p>AI role-play only. Nothing is sent to the {desk.toLowerCase()} or added to savings.</p>
    <div className="practice-settings">
      <label>Language
        <select value={language} disabled={active} onChange={e => selectLanguage(e.target.value as PracticeLanguage)}>
          <option>English</option><option>Hindi</option><option>Hinglish</option>
        </select>
      </label>
      <label>Your role
        <select value={play} disabled={active || !book} onChange={e => { reset(); setPlay(e.target.value as typeof play) }}>
          <option value="customer">Customer</option><option value="desk">{desk}</option>
        </select>
      </label>
    </div>
    {book && line && <>
      <label htmlFor="sahaayak-topic">Saved questions</label>
      <select id="sahaayak-topic" value={topic} disabled={active}
        onChange={e => { reset(); setTopic(e.target.value) }}>
        {book.lines.map((item, index) => <option key={item.topic} value={item.topic}>
          {[topics[sector],
          'Break down a charge','Check the calculation','Get it in writing','Check an extra charge', 'When will it be ready?',
          sector === 'landlord' ? 'Check inspection notes' : 'Ask billing to check with the team'][index]}
        </option>)}
      </select>
      <ol className="call-lines" lang={language === 'English' ? 'en' : 'hi'}>
        <li><strong>{play === 'customer' ? 'You' : 'Customer'}</strong>{line.customer}</li>
        {preview && <li><strong>{play === 'desk' ? 'You' : desk}</strong>{line.desk}</li>}
      </ol>
      {!active && <button className="text-action" onClick={() => setPreview(!preview)}>
        {preview ? 'Hide sample reply' : 'Show sample reply'}
      </button>}
      {!active && preview && <button className="text-action" onClick={() => {
        const next = topic === 'written' ? 'sector' : topic === 'sector' ? 'check' : topic === 'check' ? 'change' : 'written'
        reset()
        setTopic(book.lines.some(item => item.topic === next) ? next : 'written')
      }}>Next question</button>}
      {!active && preview && topic !== 'handover' && sector !== 'landlord' && play === 'customer' &&
        book.lines.some(item => item.topic === 'handover') &&
        <button className="text-action" onClick={() => { reset(); setTopic('handover') }}>
          They sent me to another desk
        </button>}
      {enabled && !active && <>
        <p>Live practice sends microphone audio to Sarvam and uses a paid session of up to 45 seconds. Leave out personal details.</p>
        <button className="btn btn-primary" onClick={start}>Start live practice</button>
      </>}
      {active && <button className="btn btn-primary" onClick={reset}>End session</button>}
      <div aria-live="polite">{history.map((msg, i) => <p key={i}>{msg}</p>)}</div>
    </>}
    {status && <p role="status">{status}</p>}
    {loadFailed && <button className="btn" onClick={() => {
      setLoadFailed(false); setStatus('Loading questions…'); setRetry(n => n + 1)
    }}>Retry</button>}
  </>
}
