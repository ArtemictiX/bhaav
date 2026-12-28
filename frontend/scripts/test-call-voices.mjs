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
const browser=await chromium.launch({args:['--mute-audio'],executablePath:process.env.CHROME_PATH})

import {readFileSync} from 'node:fs'
const clips=JSON.parse(readFileSync(new URL('../src/examples/practiceClips.json',import.meta.url)))
try{
  const p=await browser.newPage()
  await p.goto(site)
  const decoded=await p.evaluate(async names=>{
    const context=new AudioContext()
    try {
      for(const path of names){
        const response=await fetch(path)
        const buffer=await context.decodeAudioData(await response.arrayBuffer())
        if(buffer.duration<0.5 || buffer.duration>29 || !buffer.getChannelData(0).some(v=>Math.abs(v)>.05))throw Error(path)
      }
      return names.length
    }finally{await context.close()}
  },[...clips.map(c=>'/examples/practice/'+c.file),...['en-IN','hi-IN'].flatMap(l=>[0,1,2,3].map(i=>'/examples/'+l+'-'+i+'.mp3'))])
  console.log('Decoded non-silent files',decoded)
  await p.close()
  for(const [i,sector] of ['garage','hospital','import','export'].entries()){
    const width=[320,390,1440,390][i]
    const page=await browser.newPage({viewport:{width,height:800},hasTouch:width<500})
    const errors=[]
    page.on('pageerror',e=>errors.push(e.message))
    page.on('request',r=>{if(r.url().includes('/call/voice/'))errors.push('Unexpected live request')})
    page.setDefaultTimeout(12000)
    await page.addInitScript(blockFirst=>{
      if(blockFirst){
        const original=HTMLMediaElement.prototype.play
        HTMLMediaElement.prototype.play=function(){
          HTMLMediaElement.prototype.play=original
          return Promise.reject(new DOMException('Tap needed','NotAllowedError'))
        }
      }
      Object.defineProperty(window,'speechSynthesis',{get(){throw Error('No device voice allowed')}})
      window.played=[]
      document.addEventListener('play',e=>{
        if(e.target.tagName==='AUDIO'){window.played.push(e.target.src);e.target.playbackRate=8}
      },true)
    },width===320)
    await page.goto(site+'?theme='+(i%2?'night':'day')+'&sample='+sector+'#review')
    await page.getByText(/More tools: practice call/).click()
    await page.getByText('Play demo call',{exact:true}).click()
    const d=page.locator('.call-sheet[open]')
    if(width===320)await d.getByText('Tap to play voice').tap()
    for(const lang of ['en-IN','hi-IN']){
      if(lang==='hi-IN')await d.locator('select').selectOption(lang)
      await d.locator('.call-recap').waitFor()
      const spoken=await d.locator('.call-lines li span').allTextContents()
      const played=await page.evaluate(()=>window.played.splice(0))
      assert.equal(played.length,4)
      for(let j=0;j<4;j++)assert.ok(played[j].endsWith(clips.find(c=>c.index===j&&c.lang===lang&&c.line===spoken[j]).file))
      assert.ok(await d.evaluate(el=>el.scrollWidth<=el.clientWidth+1))
    }
    await d.getByText(/^Play the /).click()
    await page.waitForFunction(()=>window.played.length===1)
    await d.getByText(/^Use “/).click()
    await d.getByText('Check reply').click()
    await page.waitForFunction(()=>window.played.length===2)
    await d.getByText('Close',{exact:true}).click()
    assert.deepEqual(errors,[])
    console.log('PASS',sector,width)
    await page.close()
  }
}finally{await browser.close();await server.close()}
