// Exercise the public UI against the local fixture server only. No paid requests.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'
import { preview } from 'vite'
const { chromium } = createRequire(import.meta.url)('playwright-core')
const api = 'http://127.0.0.1:18754'
const health = await (await fetch(api+'/api/health')).json()
assert.equal(health.mode,'fixture')
assert.equal(health.key_configured,false)
const server = await preview({preview:{host:'127.0.0.1',port:5245,proxy:{'/api':api}}})
const site = server.resolvedUrls.local[0]
const browser = await chromium.launch({executablePath:process.env.CHROME_PATH})
const errors=[]
const locales=['en-IN','hi-IN','bn-IN','ta-IN','te-IN','pa-IN','kn-IN','ml-IN','gu-IN','od-IN','mr-IN','hinglish']
try{
  for(const width of [320,390,1440])for(const tone of ['day','night']){
    const page=await browser.newPage({viewport:{width,height:width===320?600:844},hasTouch:width<500})
    page.setDefaultTimeout(5000)
    page.on('pageerror',e=>errors.push(e.message))
    page.on('request',r=>{if(/\/api\/(ask|rehearse)/.test(r.url()))errors.push(r.url())})
    const blocked=width===320&&tone==='night'
    if(blocked)await page.addInitScript(()=>Object.defineProperty(window,'localStorage',{get(){throw Error('blocked')}}))
    await page.goto(site+'?theme='+tone+'&sample=garage#review')
    await page.locator('.proof').waitFor()
    await page.waitForFunction(t=>document.documentElement.dataset.tone===t,tone)
    const launch=page.getByRole('button',{name:'Ask Sahaayak'})
    await launch.focus()
    await page.keyboard.press('Enter')
    const d=page.locator('.ask-sheet')
    const answer=d.locator('p')
    for(const lang of locales){
      await d.locator('select').selectOption(lang)
      if(lang==='ml-IN'){
        for(const prompt of ['ബില്ലിലെ മൊത്തവും കൂട്ടിയ തുകയും എന്തുകൊണ്ട് പൊരുത്തപ്പെടുന്നില്ല?', 'ബില്ലിലെ വ്യത്യാസം എന്താണ്?', 'മൊത്തം ശരിയാണോ?']){
          await d.locator('form input').fill(prompt)
          await d.locator('form input').press('Enter')
          assert.match(await answer.innerText(),/₹400/)
        }
      }
      assert.match(await answer.innerText(),/400/)
      assert.ok(await d.evaluate(e=>e.scrollWidth<=e.clientWidth && document.documentElement.scrollWidth<=innerWidth),lang)
    }
    assert.equal(await d.locator('input[type=checkbox]').count(),0)
    await d.locator('form input').fill('line 2')
    await d.locator('form input').press('Enter')
    await answer.locator('strong').waitFor()
    await d.locator('.btn-primary').click()
    await page.waitForURL('**#items')
    await page.locator('tr[data-row-id="r2"].ask-target:focus').waitFor()
    await launch.click()
    assert.equal(await d.locator('select').inputValue(),blocked?'en-IN':'hinglish')
    await d.locator('select').selectOption('en-IN')
    await page.keyboard.press('Escape')
    await page.waitForFunction(()=>document.activeElement?.classList.contains('ask-launch'))
    await launch.click()
    await d.getByText('Compare bills',{exact:true}).first().click()
    await d.locator('.btn-primary').click()
    await page.locator('.visit-example').click()
    await page.locator('.pair-stats').filter({hasText:'2,000'}).waitFor()
    await launch.click()
    await answer.filter({hasText:'300'}).waitFor()
    assert.match(await answer.innerText(),/2,000.*2,000.*₹0/s)
    await d.getByText('Outcomes',{exact:true}).first().click()
    await d.locator('.btn-primary').click()
    await page.locator('.outcome-card').waitFor()
    await launch.click()
    if(blocked)assert.equal(await answer.locator('strong').count(),0)
    else await answer.filter({hasText:'Proof recorded 0'}).waitFor()
    await page.close()
    console.log(width,tone,'PASS')
  }
  const p=await browser.newPage({viewport:{width:320,height:600}})
  p.setDefaultTimeout(5000)
  p.on('pageerror',e=>errors.push(e.message))
  await p.route('**/api/health',r=>r.fulfill({json:{...health,mode:'live',key_configured:true}}))
  let intents=0,speech=0
  await p.route('**/api/ask/intent',r=>{
    intents++
    const data=r.request().postDataJSON()
    assert.deepEqual(Object.keys(data).sort(),['lang','page','previous','question','state'])
    return r.fulfill({json:{topic:intents===1?'tax':'items',source:'105b',answer:'invented ₹111'}})
  })
  await p.route('**/api/ask/speak',r=>{
    speech++
    const data=r.request().postDataJSON()
    assert.equal(data.phrase,15)
    assert.equal(data.gap,null)
    return r.fulfill({json:{audio_base64:null}})
  })
  await p.route('**/api/rehearse/transcribe',r=>{
    const bytes=r.request().postDataBuffer()
    const start=bytes.indexOf('RIFF')
    assert.ok(start>0 && bytes.includes('question.wav') && bytes.includes('audio/wav'))
    assert.equal(bytes.readUInt32LE(start+24),16000)
    assert.equal(bytes.readUInt16LE(start+22),1)
    assert.equal(bytes.readUInt16LE(start+34),16)
    return r.fulfill({json:{source:'live',transcript:'Explain the levy'}})
  })
  await p.addInitScript(()=>{
    window.released=0
    Object.defineProperty(window,'speechSynthesis',{value:{getVoices:()=>[]}})
    Object.defineProperty(navigator,'mediaDevices',{value:{getUserMedia:async()=>{
      if(window.deny)throw Error('denied')
      if(window.delay)await new Promise(r=>{window.grant=r})
      const ctx=new AudioContext()
      await ctx.resume()
      const dest=ctx.createMediaStreamDestination()
      const tone=ctx.createOscillator()
      tone.connect(dest)
      tone.start()
      const track=dest.stream.getTracks()[0]
      const stop=track.stop.bind(track)
      track.stop=()=>{stop();tone.stop();void ctx.close();window.released++}
      window.testContext=ctx
      return dest.stream
    }}})
  })
  await p.goto(site+'?sample=garage#review')
  await p.locator('.proof').waitFor()
  const launch=p.locator('.ask-launch')
  await launch.click()
  const sheet=p.locator('.ask-sheet')
  await sheet.waitFor()
  assert.ok(await sheet.evaluate(d=>['form input','.ask-mic','.btn-primary'].every(selector=>{
    const box=d.querySelector(selector).getBoundingClientRect()
    return box.top>=d.getBoundingClientRect().top && box.bottom<=d.getBoundingClientRect().bottom
  })), 'Input, microphone and guidance must be visible without scrolling')
  const click=name=>sheet.getByRole('button',{name,exact:true}).click()
  await sheet.getByRole('checkbox').check()
  await click('Record')
  await p.waitForFunction(()=>window.testContext?.currentTime>0.5)
  await click('Stop')
  await p.waitForFunction(()=>document.querySelector('.ask-sheet form input').value==='Explain the levy')
  assert.equal(intents,0)
  assert.equal(await p.evaluate(()=>window.released),1)
  await click('Ask')
  await sheet.locator('p').filter({hasText:'taxable'}).waitFor()
  assert.equal(intents,1)
  assert.doesNotMatch(await sheet.innerText(),/111/)
  await click('Listen')
  await sheet.getByText(/Audio unavailable/).waitFor()
  assert.equal(speech,1)
  await p.route('**/api/ask/speak',r=>r.fulfill({status:429,json:{detail:'Daily limit'}}))
  await click('Listen')
  await sheet.getByText(/Voice limit reached/).waitFor()
  assert.match(await sheet.locator('p').innerText(),/taxable/)
  await sheet.locator('form input').fill("Why doesn't the sum of my charges match the printed total?")
  await click('Ask')
  await sheet.locator('p').filter({hasText:'400'}).waitFor()
  assert.equal(intents,2)
  await p.evaluate(()=>window.deny=true)
  await click('Record')
  await sheet.getByText(/Check microphone access/).waitFor()
  await p.evaluate(()=>{window.deny=false;window.delay=true})
  await click('Record')
  await p.waitForFunction(()=>window.grant)
  await p.keyboard.press('Escape')
  await p.evaluate(()=>window.grant())
  await p.waitForFunction(()=>window.released===2)
  await launch.click()
  assert.equal(await sheet.getByRole('checkbox').isChecked(),false)
  let release
  const delayed=new Promise(resolve=>{release=resolve})
  await p.route('**/api/ask/intent',async r=>{
    await delayed
    await r.fulfill({json:{topic:'tax',source:'105b'}})
  })
  await sheet.getByRole('checkbox').check()
  await sheet.locator('form input').fill('Which levy?')
  const pending=p.waitForRequest('**/api/ask/intent')
  await click('Ask')
  await pending
  const aborted=p.waitForEvent('requestfailed',r=>r.url().endsWith('/ask/intent'))
  await click('Cancel')
  release()
  await aborted
  assert.equal(await sheet.locator('form input').inputValue(),'Which levy?')
  assert.match(await sheet.locator('p').innerText(),/400/)
  for(const lang of locales){
    await sheet.locator('select').selectOption(lang)
    assert.equal(await sheet.getByRole('checkbox').isChecked(),false)
    assert.ok(await sheet.evaluate(e=>e.scrollWidth<=e.clientWidth),lang)
  }
  assert.deepEqual(errors,[])
  console.log('Mocked voice, consent, cancel and strict intent PASS')
}finally{await browser.close();await server.close()}
