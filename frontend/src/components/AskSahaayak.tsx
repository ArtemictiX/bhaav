import { useEffect, useRef, useState } from 'react'
import { SUPPORTED_LANGUAGES, type LineItem, type CompareResult } from '../types'
import { go, money, type Page } from '../navigation'
import { askIntent } from '../api'
import { playAnswer, recordQuestion } from './askVoice'
import copy from './askCopy.json'
import labels from './askLabels.json'
import './ask.css'

const topics=['check','items','reply','compare','outcomes','tax','unknown'] as const
type Topic=typeof topics[number]
type Language=keyof typeof copy
type Props={page:Page;hasBill:boolean;held:boolean;gap?:string|null;live:boolean
  rows?:LineItem[];pair:CompareResult|null;proofCount:number|null;showItems:(id?:string)=>string|undefined}

function savedLanguage():Language{
  try{
    const value=localStorage.getItem('bhaav.ask.lang')
    if(value && Object.hasOwn(copy,value))return value as Language
  }catch{/* Storage is optional. */}
  return 'en-IN'
}

function localTopic(q:string):Topic{
  if(/outcome|saving|proof|refund|bachat|बचत|सबूत|पुरावा|সঞ্চয়|সাশ্রয়|சேமி|சேமிப்பு|ఆదా|બચત|ಉಳಿತಾಯ|ലാഭം|ਬਚਤ|ସଞ୍ଚୟ/.test(q))return 'outcomes'
  if(/gst|tax|टैक्स|कर दर|কর |வரி|పన్ను|કર |ತೆರಿಗೆ|നികുതി|ਟੈਕਸ|କର |जीएसटी/.test(q))return 'tax'
  const i=/compar|same total|same bill|milao|मिला|तुलना|মেলা|তুলনা|ஒப்பிட|పోల్చ|સરખા|ಹೋಲಿ|താരതമ്യ|ਮਿਲਾ|ਮିଳା/.test(q)?3:
            /reply|draft|whatsapp|vendor|jawab|bolu|जवाब|बोल|उत्तर|উত্তর|পাঠা|பதில்|జవాబ|જવાબ|ಉತ್ತರ|മറുപടി|ਜਵਾਬ|ଉତ୍ତର/.test(q)?2:
            /check|discrep|differ|amount|charge|bill|total|fee|farq|fark|kya|बिल|अंतर|जाँच|तपास|बघ|বিল|দেখ|பில்|சரி|చూడ|బిల|તપાસ|બિલ|ಪರಿಶೀಲ|ಬಿಲ|പരിശോധി|ബിൽ|ബില്ല|മൊത്തം|മൊത്തവു|തുക|ਜਾਂਚ|ਬਿੱਲ|ଯାଞ୍ଚ|ବିଲ/.test(q)?0:6
  return topics[i]
}

function findLine(q:string,rows:LineItem[]){
  const n=q.match(/(?:row|line|item|#|मद|लाइन|ओळ|সারি|வரி எண்|వరుస|પંક્તિ|ಸಾಲು|വരി|ਕਤਾਰ|ଧାଡ଼ି)\s*#?\s*(\d{1,3})\b/)
  if(n)return rows[Number(n[1])-1]
  const tokens=q.split(/[^\p{L}\p{M}\d]+/u)
  const matches=rows.filter(row=>row.description.toLowerCase().split(/[^\p{L}\p{M}\d]+/u)
    .some(word=>word.length>=3 && !/^(charge[s]?|fee[s]?|bill|the|and|for|item|cost)$/.test(word) && tokens.includes(word)))
  return matches.length===1?matches[0]:undefined
}

function spotlight(page:Page,selector:string,changing:boolean){
  let tries=0
  function focus(){
    if(location.hash!=='#'+page || document.querySelector('dialog[open]'))return
    const el=document.querySelector<HTMLElement>(selector)
    if(!el && tries++<15){setTimeout(focus,80);return}
    const target=el??document.getElementById('paper')
    if(!target||target.closest('[hidden]'))return
    const hadIndex=target.hasAttribute('tabindex')
    if(!hadIndex)target.tabIndex=-1
    target.focus({preventScroll:true})
    target.scrollIntoView({block:'center'})
    target.classList.add('ask-target')
    setTimeout(()=>{target.classList.remove('ask-target');if(!hadIndex)target.removeAttribute('tabindex')},2200)
  }
  const afterNavigation=()=>requestAnimationFrame(()=>requestAnimationFrame(focus))
  if(changing)window.addEventListener('hashchange',afterNavigation,{once:true})
  else afterNavigation()
}

export function AskSahaayak({page,hasBill,held,gap,live,rows,pair,proofCount,showItems}:Props){
  const dialog=useRef<HTMLDialogElement>(null)
  const [open,setOpen]=useState(false)
  useEffect(()=>{if(open)dialog.current?.showModal()},[open])
  const input=useRef<HTMLInputElement>(null)
  const [lang,setLang]=useState<Language>(savedLanguage)
  const initial=page==='compare'?'compare':page==='outcomes'?'outcomes':page==='reply'?'reply':'check'
  const [topic,setTopic]=useState<Topic>(initial)
  const [line,setLine]=useState<string>()
  const [question,setQuestion]=useState('')
  const [notice,setNotice]=useState('')
  const [online,setOnline]=useState(false)
  const [busy,setBusy]=useState('')
  const task=useRef<AbortController|null>(null)
  const finishRecording=useRef<(()=>void)|null>(null)
  const t=copy[lang]
  const [optIn,privacy,offline,cancel,estimate,finalBill,newFee,checking,mic,recording,
    transcribing,playing,localOnly,noAudio,noMic,tooLong,voiceLimit]=labels[lang]
  const row=held?undefined:rows?.find(r=>r.id===line && r.readable)
  const difference=!held && gap && /[1-9]/.test(gap)?gap:null
  const comparing=page==='compare' && topic!=='unknown' && topic!=='outcomes'
  const validPair=pair && !pair.has_conflict && pair.total_delta!==null?pair:null
  const addition=validPair?.findings.find(f=>f.code==='UNAPPROVED_NEW_ITEM' && f.final_amount)
  const phrase=topic==='unknown'?16:topic==='outcomes'?13:comparing?!validPair?6:topic==='reply'?8:topic==='tax'?15:9:topic==='compare'?9:
    !hasBill?7:held?6:topic==='reply'?8:topic==='tax'?15:topic==='items'?14:difference?5:4
  const answer=t[phrase].replace('@',money(difference))
  const destination:Page=topic==='outcomes'?'outcomes':comparing||topic==='compare'?'compare':!hasBill?'home':
    topic==='reply'&&!held?'reply':'items'
  const context=page==='compare'?!validPair?'pending':validPair.findings.length?'changed':'matched':
    page==='outcomes'?'private':!hasBill?'empty':held?'pending':difference?'difference':'checked'
  const fingerprint=JSON.stringify([context,rows,pair,proofCount,live,gap])
  useEffect(()=>()=>{
    task.current?.abort()
    task.current=null
    finishRecording.current=null
    setBusy('');setNotice('');setQuestion('');setLine(undefined)
  },[fingerprint])
  function stop(){
    task.current?.abort();task.current=null;finishRecording.current=null;setBusy('');setNotice('')
  }
  function select(next:Topic){
    stop();setLine(undefined);setTopic(next);setQuestion('');dialog.current?.scrollTo(0,0)
  }
  async function run(label:string,work:(signal:AbortSignal)=>Promise<void>,error:string){
    stop()
    const controller=new AbortController()
    task.current=controller;setBusy(label)
    try{await work(controller.signal)}
    catch(err){
      if(!controller.signal.aborted)setNotice(err instanceof Error && 'status' in err && err.status===429?voiceLimit:error)
    }
    finally{if(task.current===controller){task.current=null;finishRecording.current=null;setBusy('')}}
  }
  function record(){
    void run(mic,async signal=>{
      const text=await recordQuestion(signal,finish=>{
        finishRecording.current=finish;setBusy(recording)
      },()=>{finishRecording.current=null;setBusy(transcribing)})
      signal.throwIfAborted()
      setQuestion(text);setNotice(t[19])
      requestAnimationFrame(()=>input.current?.focus())
    },noMic)
  }
  function ask(){
    const q=question.trim().toLowerCase()
    if(!q || q.length>200 || busy)return
    const charge=hasBill&&!held?findLine(q,rows??[]):undefined
    const guess=localTopic(q)
    const fallback=charge && (guess==='unknown'||guess==='check')?'items':guess
    function apply(next:Topic){
      dialog.current?.scrollTo(0,0)
      // A topic alone cannot identify a row. Keep the verified gap in view.
      if(next==='items' && !charge && difference)next='check'
      setTopic(next);setLine(next==='items'?charge?.id:undefined);setQuestion('')
    }
    if(!live || !online || charge){stop();apply(fallback);return}
    void run(checking,async signal=>{
      try{
        const result=await askIntent({question:q,lang,previous:topic,state:context,page},signal)
        signal.throwIfAborted()
        if(result.source==='105b' && result.topic!=='unknown' && topics.includes(result.topic as Topic)){
          apply(result.topic as Topic);return
        }
      }catch{signal.throwIfAborted()}
      apply(fallback);setNotice(localOnly)
    },t[16])
  }
  function navigate(){
    stop();dialog.current?.close()
    const changing=location.hash!=='#'+destination
    if(destination==='items'){
      const id=showItems(row?.id)
      spotlight('items',id?'tr[data-row-id="'+CSS.escape(id)+'"]':'.quote-path',changing)
    }else{
      go(destination)
      const target=topic==='reply' && validPair?.billing_question?'.billing-check':
        validPair?.findings.length?'.change-map':'.pair-stats'
      spotlight(destination,destination==='compare'?target:destination==='outcomes'?'.outcome-card':destination==='reply'?'.wa-box':'.bill-entry',changing)
    }
  }
  return <>
    <button className="ask-launch" type="button" aria-label="Ask Sahaayak" aria-haspopup="dialog"
      onClick={()=>{select(initial);setOnline(false);setOpen(true)}}>
      <svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><path d="M3 3h18v14H10l-6 4v-4H3zM7 8h10M7 12h6"/></svg>
      Ask<span>Sahaayak</span>
    </button>
    {open && <dialog ref={dialog} className="ask-sheet" lang={lang==='hinglish'?'hi-Latn':lang} aria-labelledby="ask-title" onClose={()=>{select(initial);setOpen(false)}} onCancel={stop}>
      <div className="ask-top"><strong id="ask-title">Ask Sahaayak</strong>
        <button type="button" className="text-action" onClick={()=>{stop();dialog.current?.close()}}>{t[20]}</button></div>
      <select aria-label="Assistant language" className="lang-select" value={lang} onChange={e=>{
        select(initial);setOnline(false);const code=e.target.value as Language;setLang(code)
        try{localStorage.setItem('bhaav.ask.lang',code)}catch{/* Session only. */}
      }}>
        {SUPPORTED_LANGUAGES.map(l=><option key={l.code} value={l.code}>{l.native}</option>)}<option value="hinglish">Hinglish</option>
      </select>
      <div lang={lang==='hinglish'?'hi-Latn':lang}>
        <p role="status">
          {row && <strong>{row.description} {money(row.amount)}</strong>}
          {comparing && validPair && <strong>{addition && <>{newFee} — {addition.description} {money(addition.final_amount)}<br/></>}
            {estimate} {money(validPair.estimate_total)}<br/>{finalBill} {money(validPair.final_total)} (Δ {money(validPair.total_delta)})</strong>}
          {topic==='outcomes' && proofCount!==null && <strong>{t[22]} {proofCount}</strong>}
          {phrase===5?<>{t[5].split('@')[0]}<b>{money(difference)}</b>{t[5].split('@')[1]}</>:answer}
        </p>
        <div className="ask-actions">
          {topic!=='unknown' && <button type="button" className="btn btn-primary" onClick={navigate}>
            {t[destination==='compare'?3:destination==='outcomes'?12:destination==='reply'?2:destination==='items'?1:21]}</button>}
          {!busy && <button type="button" className="text-action" aria-describedby={live?'ask-privacy':undefined} onClick={()=>void run(playing,
            signal=>playAnswer(signal,lang,phrase,phrase===5?difference:null,answer,live),
            noAudio)}>{t[11]}</button>}
        </div>
        <form onSubmit={e=>{e.preventDefault();ask()}}>
          <input ref={input} aria-label={t[0]} placeholder={t[10]+'…'} autoComplete="off" spellCheck={false} value={question} maxLength={200}
            readOnly={!!busy} onChange={e=>setQuestion(e.target.value)}/>
          <button type="submit" className="btn" disabled={!!busy||!question.trim()||question.length>200}>{t[10]}</button>
          {live && !busy && <button type="button" className="ask-mic btn" aria-label={t[17]} title={t[17]} aria-describedby="ask-privacy" onClick={record}><svg aria-hidden="true" viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round"><rect x="9" y="2" width="6" height="13" rx="3"/><path d="M5 11a7 7 0 0 0 14 0M12 18v4M9 22h6"/></svg><span>{t[17]}</span></button>}
          {busy===recording && <button type="button" className="btn" onClick={()=>finishRecording.current?.()}>{t[18]}</button>}
          {busy && <button type="button" className="text-action" onClick={stop}>{cancel}</button>}
        </form>
      <small role="status">{busy || (question.length>200?tooLong:notice)}</small>
      {!live && <small>{offline}</small>}
        {live && <>
          <label className="ask-opt"><input type="checkbox" disabled={!!busy} checked={online} onChange={e=>setOnline(e.target.checked)}/>{optIn}</label>
          <small id="ask-privacy">{privacy}</small>
        </>}
        <div className="ask-choices">{([['check',0],['reply',2],['compare',3],['outcomes',12]] as const)
          .filter(([key])=>key==='reply'?hasBill||!!validPair:key!=='check'||page!=='outcomes')
          .map(([key,i])=><button type="button" key={key} aria-pressed={topic===key} onClick={()=>select(key)}>{t[i]}</button>)}</div>
      </div>
    </dialog>}
  </>
}
