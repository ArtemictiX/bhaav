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
console.log('PASS hosted origin guard, stalled response bodies, cancellation, single submission and error handling')
