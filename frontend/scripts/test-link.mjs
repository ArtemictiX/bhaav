// Start a local fixture API on 18754. Requires playwright-core and CHROME_PATH.
import assert from 'node:assert/strict'
import { createRequire } from 'node:module'

import { createServer } from 'vite'
const { chromium } = createRequire(import.meta.url)('playwright-core')
const target='http://127.0.0.1:18754'
assert.equal((await (await fetch(target+'/api/health')).json()).mode,'fixture')
process.env.VITE_API_BASE_URL=''
const server=await createServer({server:{host:'127.0.0.1',port:5291,proxy:{'/api':target}}})
await server.listen()
const browser=await chromium.launch({executablePath:process.env.CHROME_PATH})
try{
 for(const width of [320,390,1440])for(const tone of ['day','night']){
  const p=await browser.newPage({viewport:{width,height:844},hasTouch:width<600})
  p.setDefaultTimeout(4500)
  const errors=[]
  p.on('pageerror',e=>errors.push(e.message))
  const click=name=>p.getByRole('button',{name,exact:true}).click()
  await p.goto(server.resolvedUrls.local[0]+'?theme='+tone+'#outcomes')
  for(const label of ['Visit fee','  VISIT   FEE ']){
    await click('Log adjustment')
    await p.locator('#outcome-desc').fill(label)
    await p.locator('#outcome-amt').fill('300.00')
    await click('Save adjustment')
  }
  await p.getByText(/Already logged/).waitFor()
  assert.equal(await p.locator('.chai-sum').innerText(),'₹0')
  await p.evaluate(()=>location.hash='compare')
  await click('Enter both bills')
  const pair=p.locator('.pair-editor')
  for(const amt of ['1700','2000']){
    if(amt==='2000')await pair.getByText('Final bill',{exact:true}).click()
    await pair.getByLabel('Row 1 description').fill('Electrical repair')
    await pair.getByLabel('Row 1 qty').fill('1')
    await pair.getByLabel('Row 1 rate').fill(amt)
    await pair.getByLabel('Row 1 amount').fill(amt)
    await pair.locator('#compare-tot-input').fill(amt)
  }
  const form=p.locator('.receipt-check')
  await form.locator('summary').click()
  await form.getByLabel('Row 1 qty').fill('1')
  await form.getByLabel('Row 1 amount').fill('1700')
  await form.locator('#receipt-tot-input').fill('1700')
  await form.getByLabel('Full amount paid').fill('1700')
  await form.locator('.receipt-confirm input').check()
  await click('Check receipt')
  await form.locator('.receipt-link select').selectOption({index:1})
  assert.ok(await p.evaluate(()=>document.documentElement.scrollWidth<=innerWidth))
  p.once('dialog',d=>d.dismiss())
  await click('Link paid receipt')
  if(width===390){
    const original=await p.evaluate(()=>localStorage.getItem('bhaav_confirmed_outcomes_v1'))
    await p.evaluate(()=>localStorage.setItem('bhaav_confirmed_outcomes_v1','[]'))
    p.once('dialog',d=>d.accept())
    await click('Link paid receipt')
    await form.getByText(/Could not update local records/).waitFor()
    assert.equal(await p.evaluate(()=>localStorage.getItem('bhaav_confirmed_outcomes_v1')),'[]')
    await p.evaluate(raw=>localStorage.setItem('bhaav_confirmed_outcomes_v1',raw),original)
  }
  p.once('dialog',d=>d.accept())
  await click('Link paid receipt')
  await form.getByText(/Pending adjustment confirmed/).waitFor()
  await click('Check receipt')
  await form.getByText(/already linked/).waitFor()
  await form.getByText('Review Outcomes').click()
  assert.equal(await p.locator('.chai-sum').innerText(),'₹300')
  assert.equal(await p.locator('.outcome-row').count(),1)
  await p.getByText('Receipt linked').waitFor()
  const [entry]=await p.evaluate(()=>JSON.parse(localStorage.getItem('bhaav_confirmed_outcomes_v1')))
  assert.match(entry.receiptKey,/^[a-f0-9]{64}$/)
  assert.equal(entry.label,'Visit fee')
  assert.equal(entry.proof,'revised_bill')
  assert.deepEqual(errors,[])
  console.log('PASS',width,tone)
  await p.close()
 }
}finally{await browser.close();await server.close()}
