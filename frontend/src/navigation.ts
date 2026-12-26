import { useState, useEffect } from 'react'
const pages = ['home','review','items','reply','practice','compare','outcomes'] as const
export type Page = typeof pages[number]
function current(): Page {
  return pages.find(p => location.hash === '#'+p) ?? 'home'
}
export function go(page: Page) { location.hash = page }

export function usePage() {
  const [page, set] = useState(current)
  const [shownPair, showPair] = useState(page==='compare')
  useEffect(() => {
    function update() {
      if (current()==='compare') showPair(true)
      set(current())
      window.requestAnimationFrame(() => {
        window.scrollTo(0,0)
        document.getElementById('paper')?.focus({preventScroll:true})
      })
    }
    window.addEventListener('hashchange',update)
    return () => window.removeEventListener('hashchange',update)
  },[])
  return {page,shownPair}
}

export function money(value?: string | null) {
  if (!value) return '—'
  const [whole, cents] = value.split('.')
  const formatted = whole.replace(/(\d)(?=(?:\d{2})*\d{3}$)/g,'$1,')
  return '₹'+formatted+(cents && cents!=='00'?'.'+cents:'')
}
