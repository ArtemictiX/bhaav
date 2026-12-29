import { useEffect, useId, useRef, useState } from 'react'

const reasons = {
  clarification: ['Clarify a bill', 'Could you explain the difference and send an itemised bill?'],
  proof: ['Request written confirmation', 'Could you send the revised bill or confirm the adjustment in writing?'],
  payment: ['Check a payment deadline', 'Could you confirm the amount due and the last date to pay?'],
  estimate: ['Check estimate validity', 'Is the estimate still valid? Please confirm the scope and price before we proceed.'],
  warranty: ['Check warranty cover', 'Could you confirm what the warranty covers and when it ends?'],
} as const
type Reason = keyof typeof reasons
type Props = { reason?: Reason; amount?: string; sample?: boolean }

const pad = (v:number)=>String(v).padStart(2,'0')
function day(offset:number) {
  const d = new Date()
  d.setDate(d.getDate()+offset)
  return [d.getFullYear(),pad(d.getMonth()+1),pad(d.getDate())].join('-')
}
const stamp = (d:Date)=>d.toISOString().replace(/[-:]/g,'').slice(0,15)+'Z'

// RFC 5545 continuation lines include the leading space in their 75-byte limit.
function calendarLine(key:string,value:string) {
  const encoder = new TextEncoder()
  let line=key+':', out=''
  for(const char of value.replace(/[\\;,]/g,'\\$&').replace(/\r?\n/g,'\\n')) {
    if(encoder.encode(line+char).length>75){out+=line+'\r\n';line=' '}
    line+=char
  }
  return out+line
}

export function Reminder(props:Props) {
  const ref=useRef<HTMLDialogElement>(null)
  const title=useId()
  const [open,setOpen]=useState(false)
  useEffect(()=>{
    if(!open)return
    const close=()=>ref.current?.close()
    window.addEventListener('hashchange',close)
    return ()=>window.removeEventListener('hashchange',close)
  },[open])
  return <>
    <button className="text-action reminder-trigger" type="button" aria-haspopup="dialog"
      aria-label={props.amount && props.reason==='proof' ? 'Remind me about '+props.amount : undefined}
      onClick={()=>{setOpen(true);ref.current?.showModal()}}>
      <svg width="21" height="21" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
        <path d="M4 5h16v16H4zM4 10h16M8 3v4m8-4v4m-7 8 2 2 4-4"/>
      </svg>Remind me
    </button>
    <dialog ref={ref} className="reminder" aria-labelledby={title} onClose={()=>setOpen(false)}>
      <header><strong id={title}>Plan a follow-up</strong>
        <button type="button" className="text-action" onClick={()=>ref.current?.close()}>Close</button>
      </header>
      {open && <ReminderForm {...props}/>}
    </dialog>
  </>
}

function ReminderForm({reason='clarification',amount,sample}:Props) {
  const [kind,setKind]=useState<Reason>(reason)
  const [date,setDate]=useState(()=>day(1))
  const [time,setTime]=useState('10:00')
  const [include,setInclude]=useState(false)
  const [status,setStatus]=useState('')
  const [now,setNow]=useState(Date.now)
  const [uid]=useState(()=>crypto.getRandomValues(new Uint32Array(4)).join('-'))
  useEffect(()=>{
    const timer=setInterval(()=>setNow(Date.now()),15000)
    return ()=>clearInterval(timer)
  },[])
  const start=new Date(date+'T'+time)
  const valid=!!date && !!time && date.length===10 && start.getTime()>now &&
    pad(start.getHours())+':'+pad(start.getMinutes())===time
  const [subject,question]=reasons[kind]
  const prefix=sample?'Synthetic example: ':''
  const figure=include && amount ? ' ('+amount+')' : ''
  const title=prefix+subject+figure
  const draft=prefix+(figure ? question.replace(/difference|adjustment/,word=>amount+' '+word) : question)
  const dates=valid ? stamp(start)+'/'+stamp(new Date(start.getTime()+15*60000)) : ''
  const google='https://calendar.google.com/calendar/render?'+new URLSearchParams({action:'TEMPLATE',text:title,dates,details:draft})
  const whatsapp='https://wa.me/?'+new URLSearchParams({text:draft})
  const preview=useRef<HTMLParagraphElement>(null)
  async function copyDraft(){
    const source=preview.current
    try{
      await navigator.clipboard.writeText(draft)
      if(source?.textContent===draft)setStatus('Draft copied. Paste it into any messaging app.')
    }catch{
      if(!source?.isConnected || source.textContent!==draft)return
      window.getSelection()?.selectAllChildren(source)
      setStatus('Copy the highlighted draft manually.')
    }
  }
  function future(){
    const current=Date.now()
    setNow(current)
    return valid && start.getTime()>current
  }
  function download() {
    if(!future())return
    const data=['BEGIN:VCALENDAR','VERSION:2.0','PRODID:-//BHAAV//Follow-up//EN','BEGIN:VEVENT',
      'UID:'+uid+'@bhaav.local','DTSTAMP:'+stamp(new Date()),'DTSTART:'+dates.split('/')[0],'DTEND:'+dates.split('/')[1],
      calendarLine('SUMMARY',title),calendarLine('DESCRIPTION',draft),
      'BEGIN:VALARM','ACTION:DISPLAY','TRIGGER:-PT10M',calendarLine('DESCRIPTION',title),'END:VALARM',
      'END:VEVENT','END:VCALENDAR',''].join('\r\n')
    const url=URL.createObjectURL(new Blob([data],{type:'text/calendar;charset=utf-8'}))
    const a=document.createElement('a')
    a.href=url
    a.download='bhaav-follow-up.ics'
    a.click()
    setTimeout(()=>URL.revokeObjectURL(url),1500)
    setStatus('Open the .ics file in your calendar to save the event.')
  }
  return <div className="reminder-fields" onChange={()=>setStatus('')}>
    <label>Follow up on<select value={kind} onChange={e=>{setKind(e.target.value as Reason);setInclude(false)}}>
      {Object.entries(reasons).map(([key,[name]])=><option key={key} value={key}>{name}</option>)}
    </select></label>
    <div className="reminder-date">
      <label>Date<input type="date" min={day(0)} value={date} onChange={e=>setDate(e.target.value)}/></label>
      <label>Local time<input type="time" value={time} onChange={e=>setTime(e.target.value)}/></label>
    </div>
    {amount && kind===reason && <label className="include-amount"><input type="checkbox" checked={include} onChange={e=>setInclude(e.target.checked)}/>Include {amount} in the reminder and draft</label>}
    <div className="reminder-preview"><strong>{subject}{figure}</strong><p ref={preview}>{draft}</p>
      <button type="button" className="text-action" onClick={copyDraft}>Copy draft</button>
    </div>
    <small>Save in your calendar for alerts. WhatsApp opens a draft only. BHAAV stores no reminder and sends nothing automatically.</small>
    {!valid && <small role="alert">Choose a future date and time for your calendar.</small>}
    <div className="reminder-actions">
      <button className="btn btn-primary" disabled={!valid} onClick={()=>{if(future())window.open(google,'_blank','noopener,noreferrer')}}>Google Calendar</button>
      <button className="btn" disabled={!valid} onClick={download}>Download .ics</button>
      <button className="btn" onClick={()=>window.open(whatsapp,'_blank','noopener,noreferrer')}>WhatsApp draft</button>
    </div>
    <div role="status">{status}</div>
  </div>
}
