// Exercise the public UI against the local fixture server only. No paid requests.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { preview } from 'vite'
const { chromium } = createRequire(import.meta.url)('playwright-core')
const api = 'http://127.0.0.1:18754'
const health = await (await fetch(api+'/api/health')).json()
assert.equal(health.mode,'fixture')
assert.equal(health.key_configured,false)
const server = await preview({preview:{host:'127.0.0.1',port:5226,proxy:{'/api':api}}})
const site = server.resolvedUrls.local[0]
const browser = await chromium.launch({executablePath:process.env.CHROME_PATH})
try {
  const page = await browser.newPage({viewport:{width:390,height:844},hasTouch:true})
  page.setDefaultTimeout(5000)
  const errors = []
  const files = []
  const practiceAudio = []
  let accept = false
  let prompts = 0
  const wake = Promise.withResolvers()
  page.on('pageerror', e=>errors.push(e.message))
  page.on('dialog', async d=>{
    if (!d.message().includes('redacted document')) errors.push('Missing redaction notice')
    prompts++
    if (accept) await d.accept()
    else await d.dismiss()
  })
  await page.route('**/*',async route=>{
    const req = route.request()
    const url = new URL(req.url())
    if (url.origin!==new URL(site).origin) {
      errors.push('Unexpected origin')
      return route.abort()
    }
    if (url.pathname==='/api/health') {
      await wake.promise
      return route.fulfill({json:{...health,mode:'live',key_configured:true,bundled_samples:true}})
    }
    if (req.method()==='POST') {
      const body = req.postDataBuffer()?.toString() ?? ''
      if (['/api/extract','/api/analyze'].includes(url.pathname) && body.includes('filename=')) {
        files.push([url.pathname,body.includes('redacted-v1'),body.includes('private-name')])
        return route.fulfill({status:422,json:{detail:'Controlled rejection'}})
      }
      if (url.pathname==='/api/verdict/speak' && url.searchParams.get('sample_only')==='true')
        return route.continue()
      if (url.pathname==='/api/rehearse/start') {
        const audio = req.postDataJSON().generate_audio
        practiceAudio.push(audio)
        return audio === false ? route.continue() : route.fulfill({status:503,json:{detail:'Test audio blocked'}})
      }
      if (!['/api/analyze','/api/compare','/api/audit'].includes(url.pathname)) {
        errors.push(url.pathname)
        return route.abort()
      }
    }
    return route.continue()
  })
  const doc = {name:'private-name.png',mimeType:'image/png',buffer:Buffer.from('mock')}
  const start = Date.now()
  await page.goto(site,{waitUntil:'domcontentloaded'})
  const garage = page.locator('.paper-slip button').first()
  await garage.waitFor()
  assert.ok(await garage.isEnabled())
  assert.ok(await page.getByText('Add a quote',{exact:true}).isDisabled())
  await page.getByText('Ask about ₹300').tap()
  await page.locator('.visit-message textarea').waitFor()
  await page.getByText('Back to bill').tap()
  const ready = Date.now()
  await garage.tap()
  await page.locator('.proof').waitFor()
  assert.match(await page.locator('.proof').innerText(),/15,600[\s\S]*16,000/)
  assert.match(await page.locator('.review-layout h1').innerText(),/400/)
  await page.getByRole('button',{name:'Listen',exact:true}).tap()
  await page.waitForFunction(()=>document.querySelector('.verdict-audio-box audio')?.readyState >= 2)
  await page.getByText('Prepare reply',{exact:true}).tap()
  await page.locator('.wa-pre').waitFor()
  assert.match(await page.locator('.wa-pre').inputValue(),/400/)
  console.log('Server still asleep. Example ready',ready-start,'ms, draft with audio decoded',Date.now()-ready,'ms')
  wake.resolve()
  await page.getByText('Practice first',{exact:true}).tap()
  const listen = page.getByRole('button',{name:'Hear opening line'})
  await listen.waitFor()
  assert.deepEqual(practiceAudio,[false])
  await listen.tap()
  await page.getByText('Test audio blocked',{exact:false}).first().waitFor()
  assert.deepEqual(practiceAudio,[false,true])
  console.log('Practice text first, audio opt-in PASS')
  await page.goto(site+'#home')
  const input = page.locator('.bill-entry input[type=file]')
  await page.locator('.paper-slip button:enabled').first().waitFor()
  await input.last().setInputFiles([])
  assert.ok(await page.getByText('Enter items manually',{exact:true}).isEnabled())
  await input.first().setInputFiles(doc)
  await input.last().setInputFiles(doc)
  assert.equal(prompts,2)
  assert.equal(files.length,0)
  accept = true
  await input.first().setInputFiles(doc)
  await page.getByText('Controlled rejection').first().waitFor()
  await page.goto(site+'#compare')
  await page.locator('.pair-stats').waitFor()
  const uploads = page.locator('#paper input[type=file]').filter({visible:false})
  accept = false
  await uploads.first().setInputFiles(doc)
  assert.equal(files.length,1)
  accept = true
  const extracted = page.waitForResponse(r=>r.url().endsWith('/api/extract'))
  await uploads.nth(1).setInputFiles(doc)
  await extracted
  assert.equal(prompts,5)
  assert.deepEqual(files,[['/api/analyze',true,false],['/api/extract',true,false]])
  const figures = text => (text.match(/₹[\d,]+(?:\.\d+)?/g) ?? []).map(s=>s.replaceAll(',','').replace(/\.00$/,'')).sort()
  for (const sample of ['garage','landlord','hospital','contractor','import','export']) {
    await page.goto(site+'?sample='+sample+'#reply')
    const selector = page.locator('#wa-regional-select')
    await selector.waitFor()
    assert.ok(await selector.isEnabled(),sample)
    await page.locator('.wa-box').getByText('English',{exact:true}).click()
    const draft = page.locator('.wa-pre')
    const amounts = figures(await draft.inputValue())
    for (const lang of ['bn','ta','te','mr','gu','kn','ml','pa','od']) {
      await selector.selectOption(lang+'-IN')
      assert.deepEqual(figures(await draft.inputValue()),amounts,sample+lang)
    }
    await page.locator('.quote-path a[href="#items"]').click()
    const edit = page.getByLabel(/^Row 1 description/).first()
    await Promise.all([page.waitForResponse(r=>r.url().includes('/api/audit?')),edit.fill('Changed line')])
    await page.locator('.quote-path a[href="#reply"]').click()
    await selector.waitFor()
    assert.equal(await selector.inputValue(),'')
    assert.ok(await selector.isDisabled())
    console.log(sample,'9 drafts and edit reset PASS')
  }
  assert.deepEqual(errors,[])
} finally {await browser.close();await server.close()}
