import { useEffect, useState } from 'react'
import { flushSync } from 'react-dom'

import type { Page } from './navigation'

export function Header({page,resume,children}:{page:Page;resume:boolean;children?:React.ReactNode}) {
  const [dark, setDark] = useState(()=>{
    if(new URLSearchParams(location.search).get('theme')==='night')return true
    try { return localStorage.getItem('notebook-mode')==='night' } catch { return false }
  })
  useEffect(()=>{document.documentElement.dataset.tone=dark?'night':'day'},[dark])
  function toggle(event:React.MouseEvent<HTMLButtonElement>) {
    const root=document.documentElement
    const change=()=>{
      root.dataset.tone=dark?'day':'night'
      flushSync(()=>setDark(!dark))
      try {localStorage.setItem('notebook-mode',root.dataset.tone)} catch { /* Session only */ }
    }
    if (!document.startViewTransition || matchMedia('(prefers-reduced-motion: reduce)').matches) return change()
    const b=event.currentTarget.getBoundingClientRect()
    const x=event.detail?event.clientX:b.left+b.width/2
    const y=event.detail?event.clientY:b.top+b.height/2
    const transition=document.startViewTransition(change)
    transition.ready.then(()=>{
      // Ease to a stop beyond the farthest corner, after the entire frame is covered.
      const diagonal=Math.hypot(Math.max(x,innerWidth-x),Math.max(y,innerHeight-y))
      const radius=Math.ceil(diagonal*1.08)+2
      const origin=`${x}px ${y}px`
      root.animate({
        clipPath:[`circle(0px at ${origin})`,`circle(${radius}px at ${origin})`]
      },{duration:460,easing:'cubic-bezier(.32,.65,.52,1)',fill:'both',pseudoElement:'::view-transition-new(root)'})
    }).catch(()=>{})
  }
  const nav: [Page,string][]=[['home','Quote'],['compare','Compare'],['practice','Practice'],['outcomes','Outcomes']]
  const active=['review','items','reply'].includes(page)?'home':page
  return <header className="notebook-head">
    <a className="wordmark" href="#home">
      <svg width="28" height="32" viewBox="0 0 30 32" aria-hidden="true"><path fill="currentColor" d="M1 1h15a8 8 0 0 1 6 13 9 9 0 0 1-4 17H1V18h8v6h9a2 2 0 0 0 0-4h-6v-8h4a2 2 0 0 0 0-4H9v5H1Z"/><path d="m19 12 3 3 7-8" stroke="var(--red)" strokeWidth="3" fill="none"/></svg>
      BHAAV <span lang="hi">भाव</span>
    </a>
    <nav aria-label="Workspace">{nav.map(([id,label])=><a key={id} href={'#'+(id==='home'&&resume&&active!=='home'?'review':id)} aria-current={active===id?'page':undefined}>{label}</a>)}</nav>
    {children}
    <button type="button" className="tone" aria-pressed={dark} aria-label="Dark mode" onClick={toggle}>
      <svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true">
        {dark?<><circle cx="12" cy="12" r="4"/><path d="M12 1v4m0 14v4M1 12h4m14 0h4M4 4l3 3m10 10 3 3M4 20l3-3M17 7l3-3"/></>:<path d="M20 15A9 9 0 0 1 9 3a9 9 0 1 0 11 12Z"/>}
      </svg>{dark?'Day':'Night'}
    </button>
  </header>
}

export function Success(){
  return <svg className="success" viewBox="0 0 24 24" width="21" height="21" fill="none" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" aria-hidden="true">
    <circle cx="12" cy="12" r="10" pathLength="1"/><path d="m7 12 3 3 7-7" pathLength="1"/>
  </svg>
}
