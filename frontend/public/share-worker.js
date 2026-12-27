// A single-use handoff. No storage, request forwarding or general fetch cache.
const pending = new Map()
const limit = 8 * 1024 * 1024
const redirect = token => Response.redirect(self.location.origin + '/#incoming=' + token, 303)

async function receive(request) {
  try {
    const type = request.headers.get('content-type') || ''
    if (!/^multipart\/form-data;/i.test(type) || !request.body || pending.size >= 3) return redirect('invalid')
    const reader = request.body.getReader()
    const chunks = []
    let size = 0
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      size += value.byteLength
      if (size > limit + 16384) {
        await reader.cancel()
        return redirect('invalid')
      }
      chunks.push(value)
    }
    const form = await new Response(new Blob(chunks, { type }), { headers: { 'Content-Type': type } }).formData()
    const bill = form.get('bill')
    if ([...form].length !== 1 || !(bill instanceof File) || !bill.size || bill.size > limit) return redirect('invalid')
    const head = new Uint8Array(await bill.slice(0, 8).arrayBuffer())
    const signature = bill.type === 'image/jpeg' ? [255,216,255] :
      bill.type === 'image/png' ? [137,80,78,71,13,10,26,10] : null
    if (!signature || !signature.every((v,i) => v === head[i])) return redirect('invalid')
    const bitmap = await createImageBitmap(bill, {resizeWidth: 32, resizeHeight: 32})
    bitmap.close()
    const token = crypto.randomUUID()
    pending.set(token, { photo: bill.slice(0, bill.size, bill.type), expires: Date.now() + 30000 })
    setTimeout(() => pending.delete(token), 30000)
    return redirect(token)
  } catch {
    return redirect('invalid')
  }
}

self.addEventListener('fetch', event => {
  const req = event.request
  const url = new URL(req.url)
  if (url.origin !== self.location.origin || url.pathname !== '/share-bill' || req.method !== 'POST') return
  event.respondWith(req.mode === 'navigate' && req.destination === 'document'
    ? receive(req) : Promise.resolve(new Response(null, {status: 405})))
})

self.addEventListener('message', event => {
  if (event.origin !== self.location.origin || event.data?.type !== 'take-bill' || !event.ports[0]) return
  const entry = pending.get(event.data.token)
  pending.delete(event.data.token)
  event.ports[0].postMessage(entry && Date.now() < entry.expires ? entry.photo : null)
})
