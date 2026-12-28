// Simulate an unavailable API, including the sample catalogue. No backend required.
import assert from 'node:assert/strict'
import {createRequire} from 'node:module'
import {preview} from 'vite'
const {chromium}=createRequire(import.meta.url)('playwright-core')
const server=await preview({preview:{host:'127.0.0.1',port:5267}})
const site=server.resolvedUrls.local[0]
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH})
try {
  for(const width of [320,390,1440]) for (const tone of ['day','night']) {
    const p=await browser.newPage({viewport:{width,height:width===320?600:844},hasTouch:width<500,serviceWorkers:'block'})
    const failures=[], requests=[]
    p.setDefaultTimeout(5000)
    p.on('pageerror',e=>failures.push(e.message))
    await p.route('**/*',route=>{
      const u=new URL(route.request().url())
      if(u.origin===new URL(site).origin && !u.pathname.startsWith('/api/'))return route.continue()
      requests.push(u.pathname)
      return route.abort()
    })
    const text=str=>p.getByText(str,{exact:true})
    await p.goto(site+'?theme='+tone)
    await text('Retry connection').waitFor()
    assert.ok(await text('Add a quote').isDisabled())
    await text('Explore bill').click()
    await p.locator('.change-map').getByText('Visit fee').waitFor()
    assert.match(await p.locator('.change-map').innerText(),/₹700/)
    await text('Reset sample').click()
    await text('Try the electrician example').click()
    await p.locator('.change-map').getByText('Visit fee').waitFor()
    await p.goto(site+'?theme='+tone+'&sample=garage#review')
    await p.locator('.proof').waitFor()
    await text('Show at counter').click()
    assert.match(await p.locator('.counter-slip blockquote').innerText(),/₹400/)
    await p.keyboard.press('Escape')
    for(const lang of width===390 && tone==='day'?['hi','en','bn','ta','te','mr','gu','kn','ml','pa','od']:['ta']){
      await p.getByLabel('Verdict language').selectOption(lang+'-IN')
      await text('Listen').click()
      await p.waitForFunction(()=>document.querySelector('.verdict-audio-box audio')?.readyState>=2)
    }
    await text('Prepare reply').click()
    assert.match(await p.locator('.wa-pre').inputValue(),/400/)
    assert.deepEqual(requests.filter(path=>!['/api/health','/api/samples'].includes(path)),[])
    await p.locator('.quote-path a[href="#items"]').click()
    await p.locator('[aria-label^="Row 3 amount"]').fill('2800')
    await text('Retry checks').waitFor()
    await p.locator('.quote-path a[href="#review"]').click()
    await p.locator('.review-layout h1').waitFor()
    assert.equal(await text('Show at counter').count(),0)
    assert.equal(await p.locator('.proof,.verdict-audio-box').count(),0)
    assert.ok(requests.includes('/api/audit'))
    assert.deepEqual(failures,[])
    assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    await p.close()
    console.log(width,tone,'API unavailable PASS')
  }
} finally { await browser.close(); await server.close() }
