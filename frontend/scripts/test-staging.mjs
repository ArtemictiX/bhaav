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
for (const [run, ms] of [
  [api.fetchHealth, 90000],
  [api.fetchSamples, 90000],
  [() => api.analyzeSample('synthetic_garage', 'en-IN'), 240000],
  [() => api.translateDraftApi('Hello', 'ta-IN'), 35000],
  [() => api.compareQuotesApi({}, {}), 15000],
]) {
  const before = requests
  const pending = run()
  await Promise.resolve()
  assert.equal(deadline, ms)
  expire()
  await assert.rejects(pending, /timed out/)
  assert.equal(expire, null)
  assert.equal(requests, before + 1)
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
const { sampleReplies, source: reference } = await import('data:text/javascript;base64,' +
  Buffer.from(sampleSource + '\nexport { source }').toString('base64'))
const composer = {
  opener: { en: 'Hi, thanks for sharing the estimate. Could you clarify the following?' },
  closer: { en: 'Please send the updated breakdown for review. Thank you!' },
  points: reference.map(([id,en]) => ({id,en})),
}
const figures = text => (text.match(/₹[\d,]+(?:\.\d+)?/g) ?? []).map(s => s.replaceAll(',','').replace(/\.00$/,''))
for (const row of composer.points) {
  const render = sampleReplies(composer,[row])
  for (const lang of ['bn','ta','te','mr','gu','kn','ml','pa','od']) {
    assert.deepEqual(figures(render(lang+'-IN')), figures(row.en))
  }
}
assert.equal(sampleReplies(composer, []), null)
composer.points[0].en += ' changed'
assert.equal(sampleReplies(composer, composer.points), null)
console.log('PASS 54 regional sample points, exact rupees and invalidation')
console.log('PASS hosted origin guard, stalled response bodies, cancellation, single submission, error handling and negative-amount guard')
