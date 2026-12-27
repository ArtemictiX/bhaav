// Local regression checks with no network or real timers. Run from frontend with Node 24+.
import assert from 'node:assert/strict'
import { spawnSync } from 'node:child_process'
import { readFileSync } from 'node:fs'
import { stripTypeScriptTypes } from 'node:module'

const hosting = JSON.parse(readFileSync('vercel.json', 'utf8'))
assert.equal(hosting.outputDirectory, 'dist')
assert.equal(hosting.buildCommand, 'node scripts/check-deploy.mjs && npm run build')
const origin = 'https://example.onrender.com'
for (const url of ['', '/', 'http://example.org', 'https://localhost', 'https://*.example.org',
  origin + '/api', origin + '?q=1', 'https://user@example.org', origin, origin + '/']) {
  const check = spawnSync(process.execPath, ['scripts/check-deploy.mjs'], {
    env: { ...process.env, VITE_API_BASE_URL: url },
  })
  assert.equal(check.status, url === origin || url === origin + '/' ? 0 : 1, url)
}

const source = stripTypeScriptTypes(readFileSync('src/api.ts', 'utf8'))
  .replace('import.meta.env.VITE_API_BASE_URL', JSON.stringify(origin + '/'))
const api = await import('data:text/javascript;base64,' + Buffer.from(source).toString('base64'))
assert.equal(api.apiUrl('/api/health'), origin + '/api/health')

let deadline
let expire
let requests = 0
globalThis.window = {
  setTimeout(fn, ms) { deadline = ms; expire = fn; return 1 },
  clearTimeout() { expire = null },
}
globalThis.fetch = async (_, { signal }) => {
  requests++
  return {
    ok: true,
    json: () => new Promise((_, reject) => {
      signal.addEventListener('abort', () => reject(signal.reason), { once: true })
    }),
  }
}
const stalled = globalThis.fetch
for (const [run, ms, safe = false] of [
  [api.fetchHealth, 90000, true],
  [api.fetchSamples, 90000, true],
  [() => api.analyzeSample('synthetic_garage', 'en-IN'), 240000],
  [() => api.translateDraftApi('Hello', 'ta-IN'), 35000],
  [() => api.compareQuotesApi({}, {}), 15000, true],
  [() => api.checkReceipt({}, {}, '1700', new AbortController().signal), 15000, true],
]) {
  const before = requests
  const pending = run()
  await Promise.resolve()
  assert.equal(deadline, ms)
  expire()
  const checkGuidance = (err) => {
    assert.equal(/try again|retry/i.test(err.message), safe)
    assert.equal(/may have gone through.*credits/.test(err.message), !safe)
    return true
  }
  await assert.rejects(pending, err => /timed out/.test(err.message) && checkGuidance(err))
  assert.equal(expire, null)
  assert.equal(requests, before + 1)
  globalThis.fetch = async () => { requests++; throw new TypeError('Failed to fetch') }
  await assert.rejects(run(), checkGuidance)
  assert.equal(requests, before + 2)
  globalThis.fetch = stalled
}
const controller = new AbortController()
const pending = api.fetchSamples(controller.signal)
await Promise.resolve()
controller.abort()
await assert.rejects(pending, { name: 'AbortError' })
globalThis.fetch = async () => new Response('<html>Loading</html>')
await assert.rejects(api.fetchHealth(), /unexpected response/)
globalThis.fetch = async () => Response.json({ detail: 'Daily limit reached.' }, { status: 429 })
await assert.rejects(api.fetchHealth(), /Daily limit reached/)
globalThis.fetch = async () => Response.json({ invoice: '2000.00', paid: '1700.00' })
await assert.rejects(api.checkReceipt({}, {}, '1700', new AbortController().signal), /Incomplete receipt/)
for (const badBody of [[], true, 'ok']) {
  globalThis.fetch = async () => Response.json(badBody)
  await assert.rejects(api.checkReceipt({}, {}, '1700', new AbortController().signal), /Incomplete receipt/)
}

// Negative-amount ambiguity & credit/discount preservation checks on money.ts
const moneySource = stripTypeScriptTypes(readFileSync('src/utils/money.ts', 'utf8'))
  .replace(/import\s+type\s+[^\n]+\n/, '')
const moneyMod = await import('data:text/javascript;base64,' + Buffer.from(moneySource).toString('base64'))
const negLabourQuote = {
  document_type: 'estimate',
  vendor_type: 'garage',
  line_items: [
    { id: 'r1', description: 'Oil', quantity: null, unit: null, rate: null, amount: '1,000', item_type: 'part', raw_text: null, readable: true },
    { id: 'r2', description: 'Labour', quantity: null, unit: null, rate: null, amount: '-२००', item_type: 'labour', raw_text: null, readable: true },
  ],
  subtotal_stated: '800',
  tax_lines: [],
  discount: null,
  total_stated: '800',
  gstin_present: null,
  terms: { warranty: null, timeline: null, payment: null, old_parts: null },
  language: 'en-IN',
}
const validatedNeg = moneyMod.validateAndNormalizeQuote(negLabourQuote)
assert.deepEqual(validatedNeg.errors, {})
assert.equal(validatedNeg.normalized.line_items[1].amount, '-200')
assert.equal(moneyMod.isAmbiguousNegativeItem(validatedNeg.normalized.line_items[1]), true)
assert.equal(moneyMod.hasAmbiguousNegativeQuote(validatedNeg.normalized), true)
const convertedDiscount = {
  ...validatedNeg.normalized,
  line_items: [
    validatedNeg.normalized.line_items[0],
    { ...validatedNeg.normalized.line_items[1], item_type: 'discount' },
  ],
}
assert.equal(moneyMod.isAmbiguousNegativeItem(convertedDiscount.line_items[1]), false)
assert.equal(moneyMod.hasAmbiguousNegativeQuote(convertedDiscount), false)
const testSignal = new AbortController().signal
let posted
let reply = {}
globalThis.fetch = async (_, init) => {
  posted = init
  return { ok: true, json: async () => reply }
}
await api.startRehearsalApi({}, testSignal)
assert.equal(JSON.parse(posted.body).generate_audio, false)
await api.startRehearsalApi({}, testSignal, true)
assert.equal(JSON.parse(posted.body).generate_audio, true)
for (const reserve of [undefined, '0.00']) {
  await api.previewBudget({}, '500', [], testSignal, reserve)
  assert.equal('reserve' in JSON.parse(posted.body), false)
}
await assert.rejects(api.previewBudget({}, '500', [], testSignal, '50'), /confirm your reserve/)
reply = { reserve: '50.00', spendable: '450.00' }
assert.equal((await api.previewBudget({}, '500', [], testSignal, '50')).spendable, '450.00')
await assert.rejects(api.previewBudget({}, '500', [], testSignal, '60'), /confirm your reserve/)
for (const send of [api.suggestMatches, api.familyVoice]) {
  await send({}, testSignal)
  assert.equal(posted.cache, 'no-store')
  assert.equal(posted.redirect, 'error')
}
console.log('PASS legacy reserve and private POST handling')
const sampleSource = stripTypeScriptTypes(readFileSync('src/components/sampleReply.ts', 'utf8'))
const { sampleReplies, source: reference, otherSamples } = await import('data:text/javascript;base64,' +
  Buffer.from(sampleSource + '\nexport { source, otherSamples }').toString('base64'))
const composer = {
  opener: { en: 'Hi, thanks for sharing the estimate. Could you clarify the following?' },
  closer: { en: 'Please send the updated breakdown for review. Thank you!' },
  points: reference.map(([id,en]) => ({id,en})),
}
const figures = text => (text.match(/₹[\d,]+(?:\.\d+)?/g) ?? []).map(s => s.replaceAll(',','').replace(/\.00$/,''))
let checks = 0
const samples = {synthetic_garage:composer}
for (const [id,s] of Object.entries(otherSamples)) {
  samples[id] = { opener:{en:s.opener}, closer:s.closer ? {en:s.closer} : null,
    points:s.points.map(([id,en])=>({id,en})) }
}
assert.equal(Object.keys(samples).length,6)
for (const [id,c] of Object.entries(samples)) {
  assert.equal(sampleReplies(c,[],id),null)
  assert.equal(sampleReplies(c,c.points,'manual'),null)
  assert.equal(sampleReplies(c,[c.points[0],c.points[0]],id),null)
  for (let mask=1;mask<2**c.points.length;mask++) {
    const selected=c.points.filter((_,i)=>mask & (1<<i)).reverse()
    const render=sampleReplies(c,selected,id)
    for (const lang of ['bn','ta','te','mr','gu','kn','ml','pa','od']) {
      const output=render(lang+'-IN')
      assert.doesNotMatch(output,/undefined|\{\d\}/)
      assert.deepEqual(figures(output),selected.flatMap(p=>figures(p.en)))
      assert.equal(output.split('\n').filter(x=>/^\d+\. /.test(x)).length,selected.length)
      checks++
    }
  }
  c.points[0].en += ' changed'
  assert.equal(sampleReplies(c,c.points.slice(1),id),null)
}
console.log('PASS',checks,'regional selections, exact rupees and invalidation')
console.log('PASS hosted origin guard, stalled response bodies, cancellation, single submission, error handling and negative-amount guard')
