import { useEffect, useRef, useState } from 'react'
import { formatPaise, toPaise } from '../utils/money'

type Entry = { id:string; savedAmount:string; proof?:string; confirmedAt?:number }
const cup = 1000n // ₹10 in paise
const shortDate = (d:Date)=>d.toLocaleDateString('en-IN',{day:'numeric',month:'short'})

function Chai({filled}:{filled:boolean}){
  return <svg className="chai-sketch" aria-hidden="true" viewBox="0 0 166 154" fill="none"
    stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" strokeLinejoin="round">
    <path d="M15 131q66 8 134-3m-118 9q58 5 95-1" opacity=".45"/>
    <g transform="rotate(-5 80 95)">
      <path d="M43 51q35-10 81-1l-11 72q-22 11-58 1Z" fill="var(--surface)"/>
      {filled && <g className="chai-pour" stroke="none">
        <path d="M48 70q40 7 70-1l-8 50q-20 8-52 1Z" fill="#cf752b"/>
        <ellipse cx="83" cy="69" rx="35" ry="5.5" fill="#ffc777"/>
        <path d="M56 78l6 35m3-32 3 14" stroke="#fff2ce" strokeWidth="3.4"/>
      </g>}
      <path d="M42 50q25 7 83 0M55 119q29 7 57-1M59 62l6 51m8-48 3 49m14-49-1 49m18-52-6 50" opacity=".75"/>
      <path d="M40 49q14-8 78-3l8 3-1 6q-38 6-84 1Z"/>
      {filled && <g className="chai-steam"><path d="M68 37c7-7-9-10 0-20"/><path d="M83 34c13-12-12-15 1-29"/><path d="M97 37c9-7-7-10 2-19"/></g>}
    </g>
    <path d="M132 38l8-8m-5 17 14-3M30 78l-9-3m9 12-7 2" stroke="#cf802e"/>
  </svg>
}

// Draw just the tally, without capturing the surrounding ledger, labels or browser.
function ChaiCard({total,range,glass}:{total:bigint;range:string;glass:React.RefObject<HTMLDivElement|null>}) {
  const [preview,setPreview]=useState('')
  const [error,setError]=useState(false)
  async function draw(){
    try{
      setError(false)
      const canvas=document.createElement('canvas')
      canvas.width=canvas.height=1080
      const ctx=canvas.getContext('2d')
      const svg=glass.current?.querySelector('svg')?.cloneNode(true) as SVGSVGElement|undefined
      if(!ctx || !svg)throw new Error()
      const ink='#172233'
      svg.setAttribute('width','480')
      svg.setAttribute('height','446')
      svg.style.color=ink
      svg.style.setProperty('--surface','#fff')
      const image=new Image()
      image.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(new XMLSerializer().serializeToString(svg))
      await image.decode()
      ctx.fillStyle='#fff'
      ctx.fillRect(0,0,1080,1080)
      ctx.fillStyle='#dde4ed'
      for(let y=56;y<1080;y+=60)ctx.fillRect(0,y,1080,2)
      ctx.fillStyle='#ffdf29'
      ctx.fillRect(75,70,212,64)
      ctx.fillStyle=ink
      ctx.font='bold 47px "IBM Plex Sans",sans-serif'
      ctx.fillText('BHAAV',96,119)
      ctx.textAlign='right'
      ctx.font='36px "IBM Plex Sans",sans-serif'
      ctx.fillText(range,1000,115,680)
      ctx.textAlign='center'
      ctx.drawImage(image,300,150,480,446)
      ctx.font='bold 106px "IBM Plex Sans",sans-serif'
      ctx.fillText('₹'+formatPaise(total)+' saved',540,688,950)
      const cups=total/cup
      const extra=total%cup
      ctx.font='bold 55px "IBM Plex Sans",sans-serif'
      ctx.fillText(cups.toLocaleString('en-IN')+(cups===1n?' cup':' cups')+' of chai'+
        (extra?' + ₹'+formatPaise(extra)+' left':''),540,802,960)
      ctx.font='38px "IBM Plex Sans",sans-serif'
      ctx.fillText('At ₹10 a cup',540,860)
      ctx.font='30px "IBM Plex Sans",sans-serif'
      ctx.fillText('My recorded adjustments with bills or written replies',540,988,950)
      setPreview(canvas.toDataURL('image/png'))
    }catch{setError(true)}
  }
  return <div className="chai-card">
    {!preview ? <button className="text-action" type="button" onClick={draw}>Preview chai postcard</button> :
      <><img src={preview} alt={'Savings postcard for '+range+', ₹'+formatPaise(total)+' saved'}/>
        <a className="btn" href={preview} download="bhaav-chai.png">Download PNG</a>
        <button type="button" className="text-action" onClick={()=>setPreview('')}>Hide postcard</button></>}
    {error && <p role="alert">This browser could not draw the postcard.</p>}
  </div>
}

export function ChaiTally({entries}:{entries: Entry[]}) {
  const glass=useRef<HTMLDivElement>(null)
  const [period,setPeriod]=useState<'week'|'month'|'all'>('month')
  const [now,refresh]=useState(Date.now)
  useEffect(()=>{
    const tick=()=>refresh(Date.now())
    const interval=setInterval(tick,60000)
    window.addEventListener('focus',tick)
    return ()=>{clearInterval(interval);window.removeEventListener('focus',tick)}
  },[])
  const today=new Date(now)
  const tomorrow=new Date(today.getFullYear(),today.getMonth(),today.getDate()+1)
  const from=new Date(today.getFullYear(),today.getMonth(),period==='week'?today.getDate()-(today.getDay()+6)%7:1)
  const confirmed=entries.filter(e=>e.proof==='written_reply'||e.proof==='revised_bill')
  const scoped=period==='all'?confirmed:confirmed.filter(e=>{
    // Earlier entries used Date.now() as the ID and omitted the year from dateLabel.
    const when=e.confirmedAt ?? (/^\d{13}$/.test(e.id)?Number(e.id):NaN)
    return when>=from.getTime() && when<tomorrow.getTime()
  })
  const total=scoped.reduce((sum,e)=>sum+toPaise(e.savedAmount),0n)
  const cups=total/cup
  const rest=total%cup
  const startLabel=shortDate(from)+(from.getFullYear()!==today.getFullYear()?' '+from.getFullYear():'')
  const range=period==='all'?'All time':startLabel+' – '+shortDate(today)+' '+today.getFullYear()
  return <section className="chai-tally" aria-label="Savings backed by proof">
    <div className="chai-period" role="group" aria-label="Savings period">
      {(['week','month','all'] as const).map((key,i)=><button key={key} type="button" aria-pressed={period===key}
        onClick={()=>setPeriod(key)}>{['This week','This month','All time'][i]}</button>)}
    </div>
    <div className="chai-summary" aria-live="polite" aria-atomic="true">
      <div>
        <small>{range}</small>
        <div className="chai-result"><span className="chai-sum">₹{formatPaise(total)}</span> saved</div>
        {scoped.length>0
          ? <span>From {scoped.length} {scoped.length===1?'adjustment':'adjustments'} backed by a bill or written reply</span>
          : <span>Log a reduction confirmed by a revised bill or written reply to see savings here.</span>}
      </div>
      <div className="chai-equivalent" ref={glass}>
        <Chai key={period+total} filled={cups>0n}/>
        <div>{cups===0n ? <strong>Every ₹10 saved equals one cup of chai</strong> :
          <>
            <small><span className="chai-full">Your savings could buy</span><span className="chai-short">Worth</span></small>
            <strong>{cups.toLocaleString('en-IN')} {cups===1n?'cup':'cups'} of chai{rest>0n && <> <span>+ ₹{formatPaise(rest)} left</span></>}</strong>
            <small>At ₹10 a cup</small>
          </>}
        </div>
      </div>
    </div>
    {cups>0n && <ChaiCard key={period+range+total} total={total} range={range} glass={glass}/>}
  </section>
}
