// Optional browser regression. Run from frontend with playwright-core available
// locally or via NODE_PATH. CHROME_PATH selects a local Chromium executable.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { build } from 'vite'

const { chromium } = createRequire(import.meta.url)('playwright-core')
const entry = 'src/main.tsx'
const result = await build({
  configFile: false,
  define: { 'process.env.NODE_ENV': '"production"' },
  logLevel: 'error',
  build: { write: false, lib: { entry, name: 'PlanTest', formats: ['iife'] } },
  plugins: [{
    name: 'plan-harness',
    enforce: 'pre',
    load(id) {
      if (!id.endsWith('/' + entry)) return
      return `
        import { flushSync } from 'react-dom'
        import { createRoot } from 'react-dom/client'
        import { createElement } from 'react'
        import { ServicePlan } from '/src/components/ServicePlan.tsx'
        const root = createRoot(document.body)
        export function show(amount, ocr_review) {
          const quote = { ocr_review, line_items: [{ amount, readable: true, description: 'Oil' }], tax_lines: [] }
          flushSync(() => root.render(createElement(ServicePlan, { quote, budgetEnabled: false, synthetic: true })))
        }
      `
    },
  }],
})
const code = [result].flat().flatMap(r => r.output).find(o => o.isEntry).code
const browser = await chromium.launch({ executablePath: process.env.CHROME_PATH })
try {
  const page = await browser.newPage()
  page.setDefaultTimeout(4000)
  const errors = []
  page.on('pageerror', error => errors.push(error.message))
  await page.route('**/*', route => route.abort())
  await page.evaluate(() => {
    window.fetch = (_, init) => new Promise((resolve, reject) => {
      window.pending = {
        signal: init.signal,
        fail: () => reject(new Error('Failed')),
        finish: () => resolve(new Response(JSON.stringify({ baseline: '10', ceiling: '10', message: 'Test' }),
          { headers: { 'Content-Type': 'application/json' } })),
      }
    })
  })
  await page.addScriptTag({ content: code })
  const show = (amount, state) => page.evaluate(([value, review]) => {
    window.PlanTest.show(value, review)
  }, [amount, state])
  const submit = page.getByRole('button', { name: 'Prepare request' })
  const saved = page.getByText('Keep for comparison')
  const alert = page.getByRole('alert')
  await show('10', 'pending')
  await page.locator('.service-plan summary').click()
  await page.getByText(/Confirm all pages/).waitFor()
  assert.equal(await page.locator('form').count(), 0)
  await show('10')
  for (const mode of ['cancel', 'preview', 'error']) {
    await submit.click()
    await page.waitForFunction(() => window.pending)
    if (mode === 'preview') {
      await page.evaluate(() => window.pending.finish())
      await saved.waitFor()
    } else if (mode === 'error') {
      await page.evaluate(() => window.pending.fail())
      await alert.waitFor()
    }
    await show('20')
    if (mode === 'cancel') await page.waitForFunction(() => window.pending.signal.aborted)
    await show('10')
    await page.evaluate(async () => {
      window.pending.finish()
      delete window.pending
      await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))
    })
    assert.ok(await submit.isEnabled())
    assert.ok(await submit.isVisible())
    assert.equal(await saved.count(), 0)
    assert.equal(await alert.count(), 0)
  }
  assert.deepEqual(errors, [])
  console.log('PASS pending gate, cancellation, late result, preview and error reset after reversion')
} finally {
  await browser.close()
}
