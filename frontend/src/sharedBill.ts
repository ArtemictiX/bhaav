import { useEffect, useState } from 'react'

// Opt in only on a host approved to receive a POST if a device loses its worker.
const enabled = import.meta.env.VITE_SHARE_TARGET === 'true'
const token = location.hash.startsWith('#incoming=') ? location.hash.slice(10) : ''
if (token) {
  history.replaceState(null, '', '/')
  // The handoff precedes Notebook's navigation header.
  try {
    document.documentElement.dataset.tone = localStorage.getItem('notebook-mode') === 'night' ? 'night' : 'day'
  } catch { document.documentElement.dataset.tone = 'day' }
}
if (enabled && 'serviceWorker' in navigator && window.isSecureContext) {
  void navigator.serviceWorker.register('/share-worker.js').then(() => navigator.serviceWorker.ready).then(() => {
    const link = document.createElement('link')
    link.rel = 'manifest'
    link.href = '/manifest.webmanifest'
    document.head.append(link)
  }).catch(() => { /* Normal file selection remains available. */ })
}

type Intake = 'waiting' | 'invalid' | Blob | null
const receiver = token && enabled && /^[0-9a-f-]{36}$/.test(token) && navigator.serviceWorker?.controller
export function useSharedBill() {
  const [shared, setShared] = useState<Intake>(receiver ? 'waiting' : token ? 'invalid' : null)
  useEffect(() => {
    if (!receiver) return
    const channel = new MessageChannel()
    const finish = (value: unknown) => {
      clearTimeout(timer)
      channel.port1.close()
      setShared(value instanceof Blob ? value : 'invalid')
    }
    const timer = window.setTimeout(() => finish(null), 4000)
    channel.port1.onmessage = e => finish(e.data)
    let active = true
    // StrictMode may immediately dispose the first effect. Take only once.
    queueMicrotask(() => {
      if (!active) return
      try { receiver.postMessage({type: 'take-bill', token}, [channel.port2]) }
      catch { finish(null) }
    })
    return () => {
      active = false
      clearTimeout(timer)
      channel.port1.close()
    }
  }, [])
  return [shared, () => setShared(null)] as const
}
