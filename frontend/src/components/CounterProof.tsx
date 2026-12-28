import { useRef, useState } from 'react'
import { money } from '../navigation'
import { SUPPORTED_LANGUAGES, type LineItem, type SpeechLangCode } from '../types'

// Only display the server's three reconciled figures. No bill text goes to the clipboard.
const prompts: Record<SpeechLangCode | 'hinglish', (sum:string, printed:string, gap:string)=>string> = {
  'en-IN': (s,p,d) => `The items add up to ${s}, but the subtotal says ${p}. Could you explain the ${d} difference?`,
  'hi-IN': (s,p,d) => `सभी मदों का जोड़ ${s} है, पर बिल में उप-योग ${p} है। ${d} का फ़र्क समझा देंगे?`,
  hinglish: (s,p,d) => `Items ka total ${s} hai, par subtotal ${p} likha hai. ${d} ka farq samjha denge?`,
  'bn-IN': (s,p,d) => `সবগুলো খরচ যোগ করলে ${s} হয়, কিন্তু উপমোট লেখা আছে ${p}। ${d} পার্থক্য কেন, একটু বলবেন?`,
  'ta-IN': (s,p,d) => `எல்லாவற்றையும் கூட்டினால் ${s} வருகிறது. ஆனால் கூட்டுத்தொகை ${p} என்று உள்ளது. ${d} வித்தியாசம் ஏன் என்று சொல்ல முடியுமா?`,
  'te-IN': (s,p,d) => `అన్నీ కలిపితే ${s} వస్తోంది. కానీ ఉపమొత్తం ${p} అని ఉంది. ${d} తేడా ఎందుకో చెబుతారా?`,
  'mr-IN': (s,p,d) => `सगळ्या रकमा मिळून ${s} होतात, पण उपबेरीज ${p} लिहिली आहे. ${d} चा फरक का आहे ते सांगाल का?`,
  'gu-IN': (s,p,d) => `બધી રકમનો સરવાળો ${s} થાય છે, પણ પેટાસરવાળો ${p} લખ્યો છે. ${d} નો તફાવત કેમ છે તે સમજાવશો?`,
  'kn-IN': (s,p,d) => `ಎಲ್ಲವನ್ನೂ ಸೇರಿಸಿದರೆ ${s} ಆಗುತ್ತದೆ. ಆದರೆ ಉಪಮೊತ್ತ ${p} ಎಂದು ಬರೆದಿದೆ. ${d} ವ್ಯತ್ಯಾಸ ಏಕೆ ಎಂದು ತಿಳಿಸುತ್ತೀರಾ?`,
  'ml-IN': (s,p,d) => `എല്ലാം കൂട്ടിയാൽ ${s} വരും. പക്ഷേ ഉപതുക ${p} എന്നാണ് എഴുതിയിരിക്കുന്നത്. ${d} വ്യത്യാസം എന്തുകൊണ്ടാണെന്ന് പറയാമോ?`,
  'pa-IN': (s,p,d) => `ਸਾਰੀਆਂ ਰਕਮਾਂ ਜੋੜ ਕੇ ${s} ਬਣਦੇ ਹਨ, ਪਰ ਉਪ-ਜੋੜ ${p} ਲਿਖਿਆ ਹੈ। ${d} ਦਾ ਫ਼ਰਕ ਕਿਉਂ ਹੈ, ਦੱਸੋਗੇ?`,
  'od-IN': (s,p,d) => `ସବୁ ମିଶାଇଲେ ${s} ହେଉଛି, କିନ୍ତୁ ଉପମୋଟ ${p} ଲେଖା ଅଛି। ${d} ଫରକ କାହିଁକି ହେଉଛି କହିବେ କି?`,
}

export function CounterProof({ sum, printed, difference, items, sample, initial, inspect, hasImage }: {
  sum:string; printed:string; difference:string; items:LineItem[]; sample:boolean
  initial:SpeechLangCode; inspect:(id?:string)=>void; hasImage:boolean
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [language, setLanguage] = useState<keyof typeof prompts>(initial)
  const [status, setStatus] = useState('')
  const attempt = useRef(0)
  const gap = money(difference.replace(/^-/, ''))
  const question = prompts[language](money(sum),money(printed),gap)
  function reset() { attempt.current++; setStatus('') }
  async function copy() {
    const id = ++attempt.current
    try {
      await navigator.clipboard.writeText(question)
      if (id === attempt.current) setStatus('Question copied')
    } catch {
      if (id === attempt.current) setStatus('Select the question above to copy it manually.')
    }
  }
  return <>
    <button type="button" className="btn btn-primary" aria-haspopup="dialog"
      onClick={() => dialog.current?.showModal()}>Show at counter</button>
    <dialog className="counter-slip" aria-labelledby="counter-title" ref={dialog} onClose={e=>{
      reset()
      e.currentTarget.querySelector('details')?.removeAttribute('open')
    }}>
      <header><strong id="counter-title">{sample ? 'Synthetic example' : 'Subtotal check'}</strong>
        <button type="button" className="text-action" onClick={()=>dialog.current?.close()}>Close</button>
      </header>
      <select className="lang-select" aria-label="Counter language" value={language}
        onChange={e=>{reset();setLanguage(e.target.value as keyof typeof prompts)}}>
        {SUPPORTED_LANGUAGES.map(l=><option key={l.code} value={l.code}>{l.native} {l.code==='en-IN'?'':l.name}</option>)}
        <option value="hinglish">Hinglish</option>
      </select>
      <blockquote aria-live="polite" lang={language==='hinglish'?'hi-Latn':language}>{question.split(/(₹[\d,.]*\d)/).map((part,i)=>
        part===gap ? <mark key={i}>{part}</mark> : part)}</blockquote>
      <button type="button" className="btn btn-primary" onClick={copy}>Copy question</button>
      <div role="status">{status}</div>
      <details>
        <summary>Check {items.length} {items.length===1?'line':'lines'}</summary>
        {hasImage && <button type="button" onClick={()=>{dialog.current?.close();inspect()}}>Show full bill</button>}
        {items.map((item,i)=><button key={item.id} type="button" onClick={()=>{
          dialog.current?.close()
          inspect(item.id)
        }}><span>{item.description || 'Line '+(i+1)}</span><strong>{money(item.amount)}</strong></button>)}
      </details>
    </dialog>
  </>
}
