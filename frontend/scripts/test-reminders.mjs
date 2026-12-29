// Simulate an unavailable API, including the sample catalogue. No backend required.
import assert from 'node:assert/strict'
import {createRequire} from 'node:module'
import {preview} from 'vite'
const {chromium}=createRequire(import.meta.url)('playwright-core')
const server=await preview({preview:{host:'127.0.0.1',port:5271}})
const site=server.resolvedUrls.local[0]
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH})
import {readFileSync} from 'node:fs'
try {
  for(const width of [320,390,1440]) for(const tone of ['day','night']){
    const p=await browser.newPage({viewport:{width,height:width===320?600:844},hasTouch:width<500,
      timezoneId:'Asia/Kolkata',reducedMotion:tone==='night'?'reduce':'no-preference',serviceWorkers:'block'})
    p.setDefaultTimeout(4000)
    const errors=[]
    p.on('pageerror',e=>errors.push(e.message))
    await p.route('**/*',r=>{
      const u=new URL(r.request().url())
      return u.origin===new URL(site).origin&&!u.pathname.startsWith('/api/')?r.continue():r.abort()
    })
    await p.clock.setFixedTime(new Date('2026-12-29T05:00:00Z'))
    await p.addInitScript(()=>{
      window.opened=[]
      Object.defineProperty(navigator,'clipboard',{value:{writeText:async text=>{
        if(window.denyCopy)throw Error('Blocked')
        window.copied=text
      }}})
      window.open=url=>{window.opened.push(url);return null}
      const key='bhaav_confirmed_outcomes_v1'
      if(!localStorage.getItem(key))localStorage.setItem(key,JSON.stringify([
        ['12-28','300.50'],['12-27','10'],['11-30','20'],['11-29','100','verbal']
      ].map(([date,savedAmount,proof='written_reply'])=>({id:String(Date.parse('2026-'+date+'T00:00:00+05:30')),
        dateLabel:date,label:'Private reference',vendorType:'garage',savedAmount,proof}))))
    })
    const click=t=>p.getByRole('button',{name:t,exact:true}).click()
    const dialog=p.locator('dialog.reminder[open]')
    const fits=async()=>assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
    await p.goto(site+'?theme='+tone+'&sample=garage#review')
    await p.locator('.proof').waitFor()
    await click('Remind me')
    await dialog.waitFor()
    assert.ok(await dialog.evaluate(el=>el.scrollWidth<=el.clientWidth))
    await click('Google Calendar')
    const link=new URL(await p.evaluate(()=>window.opened[0]))
    assert.equal(link.host,'calendar.google.com')
    assert.equal(link.searchParams.get('dates'),'20261230T043000Z/20261230T044500Z')
    assert.doesNotMatch(decodeURIComponent(link.href),/400|Private reference/)
    await dialog.getByText('Copy draft',{exact:true}).click()
    assert.equal(await p.evaluate(()=>window.copied),await dialog.locator('.reminder-preview p').innerText())
    assert.doesNotMatch(await p.evaluate(()=>window.copied),/400|Private reference/)
    await p.evaluate(()=>window.denyCopy=true)
    await dialog.getByRole('checkbox').check()
    await click('WhatsApp draft')
    const draft=new URL(await p.evaluate(()=>window.opened[1]))
    assert.equal(draft.host,'wa.me')
    assert.match(draft.searchParams.get('text'),/Synthetic example.*₹400 difference/)
    await dialog.getByText('Copy draft',{exact:true}).click()
    await dialog.getByText(/Copy the highlighted draft/).waitFor()
    assert.equal(await p.evaluate(()=>window.getSelection().toString()),draft.searchParams.get('text'))
    const [dl]=await Promise.all([p.waitForEvent('download'),click('Download .ics')])
    const ics=readFileSync(await dl.path(),'utf8')
    assert.ok(ics.split('\r\n').every(s=>Buffer.byteLength(s)<=75))
    assert.match(ics,/\r\nDTSTART:20261230T043000Z\r\n/)
    assert.match(ics.replaceAll('\r\n ',''),/₹400 difference/)
    assert.match(ics,/TRIGGER:-PT10M/)
    await dialog.locator('input[type=date]').fill('2026-12-28')
    assert.ok(await dialog.getByText('Google Calendar').isDisabled())
    await p.keyboard.press('Escape')
    await p.evaluate(()=>location.hash='outcomes')
    const sum=()=>p.locator('.chai-sum').innerText()
    assert.equal(await sum(),'₹310.50')
    await click('All time')
    assert.equal(await sum(),'₹330.50')
    await click('This week')
    assert.equal(await sum(),'₹300.50')
    assert.match(await p.locator('.chai-result').innerText(),/₹300\.50\s+saved/)
    const caption=p.locator('.chai-equivalent small').first()
    assert.equal(await caption.innerText(),width<=740?'Worth':'Your savings could buy')
    if(width<=740){
      const box=await caption.boundingBox()
      const cups=await p.locator('.chai-equivalent strong').boundingBox()
      assert.ok(box.height<24 && Math.abs(box.x-cups.x)<1)
    }
    assert.match(await p.locator('.chai-equivalent').innerText(),/30 cups of chai\s*\+ ₹0\.50 left/)
    await fits()
    await click('Preview chai postcard')
    const card=p.locator('.chai-card img')
    await card.waitFor()
    assert.equal(await card.evaluate(async el=>{await el.decode();return el.naturalWidth}),1080)
    const [png]=await Promise.all([p.waitForEvent('download'),p.getByText('Download PNG').click()])
    assert.equal(png.suggestedFilename(),'bhaav-chai.png')
    await fits()
    await click('This month')
    assert.equal(await card.count(),0)
    await click('This week')
    if(tone==='night')assert.equal(await p.locator('.chai-pour').evaluate(el=>getComputedStyle(el).animationName),'none')
    await click('Remind me about ₹100')
    await dialog.getByRole('checkbox').check()
    await click('WhatsApp draft')
    const proof=decodeURIComponent(await p.evaluate(()=>window.opened.at(-1)))
    assert.match(proof,/₹100\+adjustment/)
    assert.doesNotMatch(proof,/Private/)
    await click('Close')
    p.once('dialog',d=>d.accept())
    await click('I have written proof')
    assert.equal(await sum(),'₹400.50')
    await p.reload()
    assert.equal(await sum(),'₹410.50')
    await p.evaluate(()=>localStorage.setItem('bhaav_confirmed_outcomes_v1','[]'))
    await p.reload()
    assert.equal(await sum(),'₹0')
    await p.getByText('Every ₹10 saved equals one cup of chai').waitFor()
    await fits()
    assert.deepEqual(errors,[])
    console.log('PASS',width,tone)
    await p.close()
  }
}finally{await browser.close();await server.close()}
