// Build first for local QA on port 18754. --hosted checks the keyless staging pair.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { preview } from 'vite'
const { chromium } = createRequire(import.meta.url)('playwright-core')
const hosted = process.argv.includes('--hosted')
const target = hosted ? 'https://bhaav-api-m2f3.onrender.com' : 'http://127.0.0.1:18754'
const health = await (await fetch(target + '/api/health')).json()
assert.equal(health.mode,'fixture')
if (hosted) assert.equal(health.key_configured,false)
const server = hosted ? null : await preview({preview:{host:'127.0.0.1',port:5218,proxy:{'/api':target}}})
const site = hosted ? 'https://bhaav-staging.vercel.app/' : server.resolvedUrls.local[0]
const browser = await chromium.launch({executablePath:process.env.CHROME_PATH})
try {
  for (const width of [667,320,390,1440]) for (const tone of ['day','night']) {
    const mobile = width < 900
    const height = width === 667 ? 320 : width === 320 ? 568 : 844
    const page = await browser.newPage({viewport:{width,height},hasTouch:mobile,reducedMotion:tone === 'night'?'reduce':'no-preference'})
    page.setDefaultTimeout(hosted ? 20000 : 4500)
    const errors = []
    page.on('pageerror',e=>errors.push(e.message))
    await page.route('**/*',route=>{
      const req=route.request()
      const url = new URL(req.url())
      if (![new URL(site).origin,target].includes(url.origin) ||
          (req.method() === 'POST' && !['/api/audit','/api/compare'].includes(url.pathname))) {
        errors.push(req.url())
        return route.abort()
      }
      return route.continue()
    })
    const shoot = async name=>{
      if(process.env.QA_IMAGES) await page.screenshot({path:process.env.QA_IMAGES+'/tour-'+width+tone+name+'.png',animations:'disabled'})
    }
    await page.goto(site+'?theme='+tone)
    await page.locator('.paper-slip button').first().waitFor()
    await page.evaluate(()=>document.fonts.ready)
    const tab=page.getByRole('button',{name:'Start BHAAV tour'})
    const tour=page.locator('.notebook-tour')
    const press=locator=>mobile?locator.tap():locator.click()
    await page.locator('.tour-hint').waitFor()
    assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth <= innerWidth))
    await shoot('home')
    if (mobile) await tab.tap()
    else {await tab.focus();await page.keyboard.press('Enter')}
    await tour.waitFor()
    for(let i=1;i<=5;i++){
      await tour.getByText(i+' / 5',{exact:true}).waitFor()
      await shoot(i)
      assert.ok(await tour.evaluate(el=>el.scrollWidth<=el.clientWidth && el.scrollHeight<=el.clientHeight &&
        el.querySelector('.tour-nav').getBoundingClientRect().bottom<=innerHeight), width+' step '+i)
      if(i===2){
        await page.keyboard.press('ArrowLeft')
        await tour.getByText('1 / 5').waitFor()
        await page.keyboard.press('ArrowRight')
        await press(tour.getByText('Previous',{exact:true}))
        await tour.getByText('1 / 5').waitFor()
        await page.keyboard.press('ArrowRight')
      }
      if(i===4) {
        await press(tour.getByText('Play Sahaayak’s ₹300 example'))
        const call=page.locator('.call-sheet[open]')
        await call.waitFor()
        await page.keyboard.press('Escape')
        await call.waitFor({state:'hidden'})
        await page.waitForFunction(()=>document.querySelector('.notebook-tour[open]')?.contains(document.activeElement))
        await page.keyboard.press('ArrowLeft')
        await tour.getByText('3 / 5').waitFor()
        await page.keyboard.press('ArrowRight')
        await press(tour.getByText('Play Sahaayak’s ₹300 example'))
        await call.getByText('Full transcript').click()
        await call.getByText('Check the sample receipt').click()
      } else if(mobile) await press(tour.getByText(i===5?'Finish':'Next',{exact:true}))
      else await page.keyboard.press('Enter')
    }
    await tour.waitFor({state:'hidden'})
    assert.equal(await page.locator('.tour-hint').count(),0)
    assert.equal(await tab.evaluate(el=>document.activeElement===el),true)
    await press(tab)
    await tour.waitFor()
    for(let n=0;n<4;n++) await page.keyboard.press('ArrowRight')
    await press(tour.getByText('Try the electrician example',{exact:true}))
    await page.locator('.change-map').getByText('Visit fee').waitFor()
    await page.locator('.wordmark').click()
    await page.reload()
    await tab.waitFor()
    assert.equal(await page.locator('.tour-hint').count(),0)
    await page.getByText('Enter items manually',{exact:true}).click()
    const entry=page.locator('input[aria-label*="Row 1 amount"]:visible').first()
    await entry.fill('246')
    await entry.blur()
    await press(tab)
    await tour.waitFor()
    await page.keyboard.press('Escape')
    await tour.waitFor({state:'hidden'})
    assert.equal(await entry.inputValue(),'246')
    await press(tab)
    await press(tour.getByText('Skip',{exact:true}))
    assert.deepEqual(errors,[])
    await page.close()
    console.log(width,tone,'PASS')
  }
} finally {await browser.close();server?.httpServer.close()}
