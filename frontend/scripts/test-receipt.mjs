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
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH, args:['--mute-audio'] })
try {
  for (const width of [1440, 320, 390]) for (const tone of ['day', 'night']) {
    const page = await browser.newPage({ viewport: { width, height: 860 }, hasTouch: width < 600,
      reducedMotion: tone === 'night' ? 'reduce' : 'no-preference' })
    page.setDefaultTimeout(hosted ? 30000 : 4500)
    const errors = []
    const press = locator => width < 600 ? locator.tap() : locator.click()
    if (width === 320) await page.route('**/examples/*.mp3',r=>r.abort())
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
    const example = page.locator('.bill-reveal')
    assert.deepEqual(await example.locator('tfoot td').allTextContents(),['₹2,000','₹2,000'])
    if (tone === 'night') assert.equal(await example.evaluate(el => el.getAnimations({subtree:true}).length),0)
    await press(example.getByText('Ask about ₹300'))
    const draft = example.getByLabel('Message for billing')
    for (const [language,phrase] of [['English',/visit fee/],['Hinglish',/Samaan/],['हिन्दी',/सामान/]]) {
      await example.getByLabel('Ask in').selectOption(language)
      const text = await draft.inputValue()
      assert.match(text,phrase)
      assert.ok(await draft.evaluate(el => el.scrollHeight <= el.clientHeight + 1))
      assert.deepEqual(text.match(/₹[\d,]+/g),['₹300','₹300'])
    }
    await press(example.getByText('Play demo call'))
    const practice = example.locator('dialog[open]')
    assert.equal(await practice.getByLabel('Call language').inputValue(),'hi-IN')
    await practice.getByText('Full transcript').click()
    await practice.getByText('Check the sample receipt').click()
    assert.match(await example.innerText(), /₹300 lower/)
    assert.match(await example.innerText(), /No savings were logged/)
    await press(example.getByText('Back to bill'))
    assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
    await press(example.getByText('Explore bill', {exact:true}))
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
    if (width !== 320) {
      await dialog.getByText('Recorded with Bulbul v4 Flash').waitFor()
      assert.match(await dialog.locator('audio').getAttribute('src'),/en-IN-1\.mp3$/)
    }
    if (width === 1440) assert.deepEqual(await page.evaluate(() => window.spoken), [])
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
    const endpoint = '**/api/compare/receipt'
    const outcome = form.locator('.resolution')
    const alert = form.locator('p[role="alert"]')
    // Distinguish a missed tap, a server failure and a stalled render without logging bill data.
    let posts = 0
    let status
    const isReceipt = r => r.method() === 'POST' && new URL(r.url()).pathname === '/api/compare/receipt'
    page.on('request', r => { if (isReceipt(r)) posts++ })
    page.on('response', r => { if (isReceipt(r.request())) status = r.status() })
    page.on('requestfailed', r => { if (isReceipt(r)) status = r.failure()?.errorText })
    async function submitReceipt(label) {
      const start = Date.now()
      const before = posts
      status = 'pending'
      try {
        await press(button)
        await outcome.or(alert).first().waitFor({timeout:hosted ? 40000 : 18000})
        if (await alert.isVisible()) throw Error(await alert.innerText())
        assert.match(await outcome.innerText(), /Example — ₹300 lower/)
        assert.equal(posts - before, 1)
        assert.equal(status, 200)
      } finally {
        console.log(width, tone, label, 'posts', posts - before, 'status', status, 'ms', Date.now() - start)
      }
    }
    assert.ok(await button.isDisabled())
    await form.locator('.receipt-confirm input').check()
    await submitReceipt('manual')
    assert.equal(await form.locator('.receipt-link').count(),0)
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
    await submitReceipt('sample')
    if (!hosted && tone === 'day' && width !== 320) {
      for (const [code, json, message] of [
        [503, {detail:'Test unavailable'}, /Test unavailable/],
        [200, {}, /Incomplete receipt/],
        [200, { invoice:'2000.00',paid:'1700.00',reduction:'999.00' }, /does not match/],
      ]) {
        await page.route(endpoint, route=>route.fulfill({status:code,json}), {times:1})
        await press(button)
        await alert.waitFor()
        assert.match(await alert.innerText(), message)
        assert.equal(await outcome.count(), 0)
        assert.equal(await payment.inputValue(),'1700')
      }
      for (const action of ['cancel', 'edit', ...(width === 390 ? ['timeout'] : [])]) {
        const before = posts
        const gate = Promise.withResolvers()
        await page.route(endpoint, async route => {
          await gate.promise
          await route.fulfill({json:{invoice:'2000.00',paid:'1700.00',reduction:'300.00'}})
        }, {times:1})
        try {
          const started = page.waitForRequest(isReceipt)
          await press(button)
          await started
          assert.ok(await form.getByRole('button',{name:'Checking…', exact:true}).isDisabled())
          if (action === 'cancel') {
            await press(form.getByText('Cancel check'))
            await form.getByText(/Check cancelled/).waitFor()
            if (width >= 600) await button.and(page.locator(':focus')).waitFor()
          }
          if (action === 'edit') {
            await payment.fill('1700.00')
            assert.ok(await button.isDisabled())
            await form.locator('.receipt-confirm input').check()
          }
          if (action === 'timeout') {
            await alert.waitFor({timeout:18000})
            assert.match(await alert.innerText(), /timed out after 15s.*waking up.*try again/)
          }
          assert.equal(posts - before, 1)
          assert.ok(await button.isEnabled())
        } finally { gate.resolve() }
        await page.waitForTimeout(100)
        assert.equal(await outcome.count(),0)
      }
      await submitReceipt('retry')
    }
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
