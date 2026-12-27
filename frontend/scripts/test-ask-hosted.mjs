// Free by default. Paid probes require an explicit cap and use synthetic audio only.
import assert from 'node:assert/strict'
import {createRequire} from 'node:module'
import {readFileSync} from 'node:fs'
const {chromium}=createRequire(import.meta.url)('playwright-core')
const site='https://bhaav-staging.vercel.app/'
const api='https://bhaav-api-m2f3.onrender.com'
const questions={
  "en-IN": "Why doesn't the sum of my charges match the printed total?",
  "hi-IN": "बिल की रकम और सामान के जोड़ में अंतर क्यों है?",
  "hinglish": "Bill ka total aur items ka sum match nahi kar rahe, kya check karun?",
  "bn-IN": "বিলের মোট টাকার সঙ্গে যোগফল মিলছে না কেন?",
  "ta-IN": "பில் மொத்தமும் கூட்டுத்தொகையும் ஏன் பொருந்தவில்லை?",
  "te-IN": "బిల్లు మొత్తం, విడిగా కలిపిన మొత్తం ఎందుకు సరిపోలడం లేదు?",
  "mr-IN": "बिलाची एकूण रक्कम आणि बेरीज का जुळत नाही?",
  "gu-IN": "બિલની કુલ રકમ અને સરવાળો કેમ મળતા નથી?",
  "kn-IN": "ಬಿಲ್ಲಿನ ಒಟ್ಟು ಮೊತ್ತ ಮತ್ತು ಕೂಡಿದ ಮೊತ್ತ ಏಕೆ ಹೊಂದಿಕೆಯಾಗುತ್ತಿಲ್ಲ?",
  "ml-IN": "ബില്ലിലെ മൊത്തവും കൂട്ടിയ തുകയും എന്തുകൊണ്ട് പൊരുത്തപ്പെടുന്നില്ല?",
  "pa-IN": "ਬਿੱਲ ਦੀ ਕੁੱਲ ਰਕਮ ਅਤੇ ਜੋੜ ਕਿਉਂ ਨਹੀਂ ਮਿਲਦੇ?",
  "od-IN": "ବିଲ୍‌ର ମୋଟ ଟଙ୍କା ଓ ଯୋଗଫଳ କାହିଁକି ମିଶୁନାହିଁ?"
}
const copy=JSON.parse(readFileSync(new URL('../src/components/askCopy.json',import.meta.url)))
const paid=process.argv.includes('--live-500p')
let reserved=0
const errors=[]
const health=await (await fetch(api+'/api/health',{redirect:'error'})).json()
assert.ok(health.mode==='live'&&health.key_configured&&health.ask_available&&health.bundled_samples)
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH})
try{
  for(const width of [320,390,1440])for(const tone of ['day','night']){
    const audio=paid && ((width===390 && tone==='day')||(width===1440 && tone==='night'))
    const mobile=width<500
    const page=await browser.newPage({viewport:{width,height:width===320?600:844},hasTouch:mobile,isMobile:mobile,serviceWorkers:'block'})
    page.setDefaultTimeout(12000)
    page.on('pageerror',e=>errors.push(e.message))
    let allow=null,played=0,checks=0
    await page.route('**/*',route=>{
      const r=route.request(),url=new URL(r.url())
      if(url.origin===site.slice(0,-1)&&r.method()==='GET')return route.continue()
      if(url.origin===api){
        if(['GET','OPTIONS'].includes(r.method()))return route.continue()
        const path=url.pathname
        if(path==='/api/analyze'&&r.postData()?.includes('sample_id')&&!r.postData()?.includes('filename='))return route.continue()
        if(path==='/api/compare')return route.continue()
        if(audio&&allow===path&&r.method()==='POST'){
          allow=null
          let price=50
          if(path==='/api/ask/speak'){
            const d=r.postDataJSON()
            if(d.phrase!==5||!/^400(\.00?)?$/.test(d.gap))return route.abort()
            price=Math.ceil((copy[d.lang][5].length+14)*0.2)
          }
          if(reserved+price<=500){reserved+=price;return route.continue()}
        }
      }
      errors.push('Blocked '+url.pathname)
      return route.abort()
    })
    await page.addInitScript(()=>{
      window.finished=0
      const NativeAudio=window.Audio
      window.Audio=class extends NativeAudio {
        constructor(src){
          super(src)
          this.muted=true
          this.addEventListener('ended',()=>{if(this.duration>0.4)window.finished++})
        }
      }
      Object.defineProperty(navigator.mediaDevices,'getUserMedia',{value:async()=>{
        const ctx=new AudioContext()
        await ctx.resume()
        const dest=ctx.createMediaStreamDestination()
        const source=ctx.createBufferSource()
        source.buffer=await ctx.decodeAudioData(Uint8Array.from(atob(window.synthetic),ch=>ch.charCodeAt(0)).buffer)
        source.connect(dest)
        source.onended=()=>{window.done=true}
        source.start(ctx.currentTime+0.15)
        return dest.stream
      }})
    })
    await page.goto(site+'?theme='+tone+'&sample=garage#review')
    await page.locator('.proof').waitFor({timeout:45000})
    await page.waitForFunction(t=>document.documentElement.dataset.tone===t,tone)
    const launch=page.locator('.ask-launch')
    if(mobile)await launch.tap()
    else await launch.press('Enter')
    const d=page.locator('.ask-sheet'), input=d.locator('form input'), opt=d.getByRole('checkbox')
    const submit=async()=>input.press('Enter')
    const response=path=>page.waitForResponse(r=>r.request().method()==='POST'&&r.url()===api+path,{timeout:32000})
    for(const [lang,q] of Object.entries(questions)){
      await d.locator('select').selectOption(lang)
      assert.equal(await opt.isChecked(),false)
      assert.ok(await d.locator('.ask-mic').isVisible())
      assert.ok(await d.evaluate(e=>e.scrollWidth<=e.clientWidth && document.documentElement.scrollWidth<=innerWidth),lang)
      assert.equal(await d.locator('p').innerText(),copy[lang][5].replace('@','₹400'))
      await input.fill(q)
      await submit()
      if(!/400/.test(await d.locator('p').innerText())){
        errors.push(width+' '+tone+' '+lang+' local routing')
        await d.locator('.ask-choices button').first().click()
      }else checks++
      if(!audio)continue
      const followup=lang===(mobile?'hi-IN':'en-IN')
      // 24 speech requests plus one intent fit a fresh 25-interaction allowance.
      if(followup && mobile){
        await opt.check()
        await input.fill(q)
        allow='/api/ask/intent'
        const intent=response(allow)
        await submit()
        const data=await (await intent).json()
        assert.deepEqual(data,{topic:'check',source:'105b'})
        await d.locator('.ask-mic').waitFor()
      }
      allow='/api/ask/speak'
      const speech=response(allow)
      await d.locator('.ask-actions .text-action').click()
      const result=await speech
      assert.equal(result.status(),200,lang+' speech (stop on quota, no automatic retry)')
      const {audio_base64}=await result.json()
      assert.ok(audio_base64?.length>1000,lang)
      await page.waitForFunction(n=>window.finished>n,played)
      played++
      console.log(width,lang,'playback OK',reserved)
      if(followup){
        await page.evaluate(clip=>{window.synthetic=clip},audio_base64)
        await d.locator('.ask-mic').click()
        await page.waitForFunction(()=>window.done)
        allow='/api/rehearse/transcribe'
        const transcription=response(allow)
        await d.getByRole('button',{name:copy[lang][18],exact:true}).click()
        const res=await transcription
        const data=await res.json()
        if(!res.ok()){
          errors.push('Transcribe '+lang+' HTTP '+res.status)
          console.log('Transcribe failed',res.status(),typeof data.detail==='string'?data.detail.slice(0,140):'')
          continue
        }
        assert.equal(data.source,'live')
        assert.match(data.transcript,/400|four hundred/i)
        await page.waitForFunction(value=>document.querySelector('.ask-sheet form input').value===value,data.transcript.trim())
        console.log(width,lang,'confirmed transcript held for review')
      }
    }
    await input.fill('line 2')
    await submit()
    await d.locator('.btn-primary').click()
    await page.locator('tr[data-row-id="r2"].ask-target:focus').waitFor()
    await launch.click()
    assert.equal(await d.locator('select').inputValue(),'od-IN')
    await page.keyboard.press('Escape')
    console.log(width,tone,'local',checks,'audio',played)
    await page.close()
  }
  assert.deepEqual(errors,[])
}finally{console.log('Reservation ceiling (paise)',reserved);await browser.close()}
