// Exercise the public UI against the local fixture server only. No paid requests.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { preview } from 'vite'
const { chromium } = createRequire(import.meta.url)('playwright-core')
const api = 'http://127.0.0.1:18754'
const health = await (await fetch(api+'/api/health')).json()
assert.equal(health.mode,'fixture')
assert.equal(health.key_configured,false)
const server = await preview({preview:{host:'127.0.0.1',port:5262,proxy:{'/api':api}}})
const site = server.resolvedUrls.local[0]
const browser = await chromium.launch({executablePath:process.env.CHROME_PATH})
try {
  for (const width of [320,390,1440]) for (const tone of ['day','night']) {
    const p=await browser.newPage({viewport:{width,height:width===320?600:844},hasTouch:width<500,reducedMotion:tone==='night'?'reduce':'no-preference'})
    p.setDefaultTimeout(6000)
    const errors=[]
    p.on('pageerror',e=>errors.push(e.message))
    await p.addInitScript(()=>Object.defineProperty(navigator,'clipboard',{value:{writeText:async t=>{window.copied=t}}}))
    await p.goto(site+'?sample=garage&theme='+tone+'#review')
    const open=p.getByRole('button',{name:'Show at counter'})
    await open.waitFor()
    const calls=[]
    p.on('request',r=>{if(r.method()==='POST')calls.push(r.url())})
    if(width<500)await open.tap()
    else await open.press('Enter')
    const card=p.locator('.counter-slip')
    const select=card.locator('select')
    const langs=await select.locator('option').evaluateAll(opts=>opts.map(o=>o.value))
    assert.equal(langs.length,12)
    const texts=new Set()
    for(const lang of langs) {
      await select.selectOption(lang)
      const question=await card.locator('blockquote').textContent()
      texts.add(question)
      assert.deepEqual(question.match(/₹\d+(?:,\d+)*(?:\.\d+)?/g),['₹15,600','₹16,000','₹400'])
      assert.ok(await card.evaluate(d=>d.scrollWidth<=d.clientWidth && d.getBoundingClientRect().right<=innerWidth))
    }
    assert.equal(texts.size,12)
    await card.getByText('Copy question').click()
    await card.getByText('Question copied').waitFor()
    assert.equal(await p.evaluate(()=>window.copied),await card.locator('blockquote').textContent())
    await p.keyboard.press('Escape')
    await card.waitFor({state:'hidden'})
    assert.deepEqual(calls,[])
    await open.click()
    await card.locator('summary').click()
    await card.getByText('Clutch overhaul',{exact:true}).click()
    await p.getByText('Row 1 excerpt',{exact:true}).waitFor()
    // The consumables line has no unit rate. Leave the priced labour and parts untouched.
    await p.locator('[aria-label^="Row 3 amount"]').fill('2800')
    await p.evaluate(()=>location.hash='review')
    await p.waitForFunction(()=>document.querySelector('.review-layout h1')?.textContent==='Figures match')
    assert.equal(await open.count(),0)
    assert.deepEqual(errors,[])
    await p.close()
    console.log(width,tone,'12 languages, copy, source and correction PASS')
  }
} finally {await browser.close();await server.close()}
