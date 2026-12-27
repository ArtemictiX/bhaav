// Start a local fixture API on 18754. Requires playwright-core and CHROME_PATH.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { readFileSync } from 'node:fs'
import { createServer } from 'vite'
const { chromium } = createRequire(import.meta.url)('playwright-core')
const hosted = process.argv.includes('--hosted')
const target = hosted ? 'https://bhaav-api-m2f3.onrender.com' : 'http://127.0.0.1:18754'
const health = await (await fetch(target + '/api/health')).json()
assert.equal(health.mode, 'fixture')
if (hosted) assert.equal(health.key_configured, false)
const sample = JSON.parse(readFileSync(new URL('../../backend/fixtures/compare/service_visit.json', import.meta.url)))
assert.deepEqual([sample.estimate, sample.final_bill].map(q =>
  [q.total_stated, ...q.line_items.map(r => r.amount)]), [['2000','1000','1000'], ['2000','1000','700','300']])
process.env.VITE_API_BASE_URL = ''
const server = hosted ? null : await createServer({ server: { host: '127.0.0.1', port: 5199, proxy: { '/api': target } } })
await server?.listen()
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH })
try {
  for (const width of [1440, 320, 390]) for (const tone of ['day', 'night']) {
    const page = await browser.newPage({ viewport: { width, height: 860 }, hasTouch: width < 600,
      reducedMotion: tone === 'night' ? 'reduce' : 'no-preference' })
    page.setDefaultTimeout(hosted ? 30000 : 4500)
    const errors = []
    const press = locator => width < 600 ? locator.tap() : locator.click()
    if (width === 320) await page.addInitScript(() => {
      // A listed voice may disappear before the OS can initialise it.
      window.SpeechSynthesisUtterance = class {
        constructor() { throw new Error('No local voice') }
      }
      Object.defineProperty(window, 'speechSynthesis', {value: {
        getVoices: () => [{ localService: true, lang: 'en-IN' }],
      }})
    })
    page.on('pageerror', e => errors.push(e.message))
    page.on('request', r => { if (/\/api\/(rehearse|samvaad)/.test(r.url())) errors.push(r.url()) })
    if (width === 1440) await page.addInitScript(() => {
      // Deterministic on-device speech events. No speech leaves this test.
      let timer
      window.spoken = []
      window.SpeechSynthesisUtterance = class {
        constructor(text) { this.text = text }
      }
      Object.defineProperty(window, 'speechSynthesis', {value: {
        getVoices: () => [{ localService: true, lang: 'en-IN' }],
        speak: line => {
          window.spoken.push(line.text)
          line.onstart?.()
          timer = setTimeout(() => line.onend?.(), 750)
        },
        cancel: () => clearTimeout(timer),
      }})
    })
    const shot = async (name, locator) => {
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), name)
      if (process.env.QA_IMAGES) await locator.screenshot({
        path: process.env.QA_IMAGES + '/' + name + '-' + width + tone + '.png', animations: 'disabled' })
    }
    if (hosted) await page.route('**/api/**', route => {
      const request = route.request()
      const url = new URL(request.url())
      if (url.origin !== target || (request.method() === 'POST' &&
        !['/api/compare','/api/compare/receipt','/api/analyze'].includes(url.pathname))) {
        errors.push(url.pathname)
        return route.abort()
      }
      return route.continue()
    })
    await page.goto((hosted ? 'https://bhaav-staging.vercel.app/' : server.resolvedUrls.local[0]) + '?theme=' + tone)
    await page.locator('.bill-reveal').waitFor()
    await page.waitForFunction(t => document.documentElement.dataset.tone === t, tone)
    await page.locator('.paper-slip button').first().waitFor()
    await page.evaluate(() => document.fonts.ready)
    if (process.env.QA_IMAGES) {
      await page.waitForTimeout(500)
      await page.screenshot({ path: process.env.QA_IMAGES + '/landing-' + width + tone + '.png' })
    }
    await page.getByText('How did the total stay the same?').click()
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    await page.getByText('Review this bill', {exact:true}).click()
    const map = page.locator('.change-map')
    await map.getByText('Visit fee').waitFor()
    assert.match(await map.innerText(), /₹700/)
    await shot('map', map)
    await press(page.getByText('Play Sahaayak’s ₹300 example'))
    const dialog = page.locator('dialog[open]')
    if (width === 320) await dialog.getByText('Text playback').waitFor()
    await dialog.getByText('Pause').click()
    assert.equal(await dialog.locator('[aria-current=step] mark').last().innerText(), '₹300')
    await dialog.getByText('Resume').click()
    await dialog.locator('.call-lines li').nth(1).waitFor({ timeout: 16000 })
    assert.match(await dialog.locator('[aria-current=step]').innerText(), /₹1,700/)
    if (width === 1440) assert.match(await page.evaluate(() => window.spoken.at(-1)), /1700 rupees/)
    await shot('demo', dialog)
    await dialog.getByLabel('Call language').selectOption('hi-IN')
    await dialog.getByText('Full transcript').click()
    assert.equal(await dialog.locator('.call-lines li').count(), 4)
    assert.match(await dialog.locator('textarea').inputValue(), /₹1,700/)
    await dialog.getByText('Check the sample receipt').click()
    await page.locator('.receipt-check[open] summary').click()
    await page.locator('.finding-top').filter({ hasText: 'Visit fee' }).click()
    const proof = page.locator('.line-evidence').filter({ hasText: 'Visit fee' })
    await proof.locator('select').selectOption('2')
    assert.match(await proof.locator('textarea').inputValue(), /line 3.*₹300.*no record/)
    await proof.locator('select').selectOption('3')
    assert.match(await proof.locator('textarea').inputValue(), /who approved/)
    const form = page.locator('.receipt-check')
    await form.locator('summary').click()
    for (const [i, amount] of ['1000', '700', '0'].entries()) {
      await form.getByLabel('Row ' + (i + 1) + ' qty').fill('1')
      await form.getByLabel('Row ' + (i + 1) + ' amount').fill(amount)
    }
    await form.locator('#receipt-tot-input').fill('1700')
    const payment = form.getByLabel('Full amount paid')
    await payment.fill('1700')
    const button = form.getByRole('button', { name: 'Check receipt' })
    assert.ok(await button.isDisabled())
    await form.locator('.receipt-confirm input').check()
    await button.click()
    await form.getByText('Example — ₹300 lower').waitFor()
    await shot('resolution', form.locator('.resolution'))
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    await payment.fill('1699')
    assert.ok(await button.isDisabled())
    assert.equal(await form.getByText('Example — ₹300 lower').count(), 0)
    await form.locator('summary').click()
    await payment.waitFor({ state: 'detached' })
    await form.locator('summary').click()
    assert.equal(await payment.inputValue(), '')
    await press(form.getByText('Try a sample receipt', { exact: false }))
    assert.equal(await payment.inputValue(), '1700')
    assert.ok(await button.isDisabled())
    await form.locator('.receipt-confirm input').check()
    await button.click()
    await form.getByText('Example — ₹300 lower').waitFor()
    await page.getByText('Reset sample', {exact:true}).click()
    await form.getByText('Example — ₹300 lower').waitFor({state:'detached'})
    assert.equal(await page.getByText('Play Sahaayak’s ₹300 example').count(), 0)
    await page.locator('.wordmark').click()
    await page.getByRole('button', { name: 'Garage estimate', exact:true }).click()
    await press(page.getByText('Inspect flagged lines', {exact:false}))
    await page.locator('.bill-tour [role=status]').waitFor()
    const active = page.locator('.bbox-rect.needs-check.active')
    await active.waitFor()
    const label = await active.getAttribute('aria-label')
    const next = page.getByText('Next line', { exact:true })
    if (await next.isVisible()) {
      await press(next)
      assert.notEqual(await active.getAttribute('aria-label'), label)
    }
    await shot('scan', page.locator('.workspace-grid .card').first())
    assert.deepEqual(errors, [])
    await page.close()
    console.log(width, tone, 'PASS')
  }
} finally {
  await browser.close()
  await server?.close()
}
