import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { runInNewContext } from 'node:vm'

const read = name => readFileSync(new URL('../public/' + name, import.meta.url))
const manifest = JSON.parse(read('manifest.webmanifest'))
const target = manifest.share_target
assert.equal(target.method, 'POST')
assert.equal(target.enctype, 'multipart/form-data')
assert.deepEqual(target.params.files, [{name:'bill', accept:['image/jpeg','image/png']}])
const origin = 'https://example.invalid'
const handlers = {}
const timers = []
const self = { location: {origin}, addEventListener: (name, callback) => { handlers[name] = callback } }
runInNewContext(read('share-worker.js').toString(), {
  self, URL, Response, Blob, File, crypto,
  createImageBitmap: async () => ({close(){}}),
  setTimeout(fn, ms) { assert.equal(ms, 30000); timers.push(fn) },
})
async function submit(files) {
  const body = new FormData()
  for (const file of files) body.append('bill', file, 'private.png')
  const request = new Request(origin + target.action, {body,method:'POST'})
  Object.defineProperties(request, {mode:{value:'navigate'},destination:{value:'document'}})
  let result
  handlers.fetch({request, respondWith(p){ result = p }})
  const response = await result
  assert.equal(response.status,303)
  const location = response.headers.get('Location')
  assert.ok(location.startsWith(origin + '/#incoming='))
  return location.split('=')[1]
}
function take(token, source=origin) {
  let result
  handlers.message({origin:source, data:{type:'take-bill',token}, ports:[{postMessage(v){result=v}}]})
  return result
}
const png = new Blob([read('bhaav-192.png')], {type:'image/png'})
for (const files of [[], [png,png], [new Blob(['wrong'],{type:'image/png'})],
  [new Blob([new Uint8Array(8388609)],{type:'image/png'})]]) {
  assert.equal(await submit(files),'invalid')
}
const token = await submit([png])
assert.match(token,/^[0-9a-f-]{36}$/)
assert.equal(take(token,'https://other.invalid'),undefined)
const photo = take(token)
assert.equal(photo.size,png.size)
assert.equal(photo.name,undefined)
assert.equal(take(token),null)
const expired = await submit([png])
timers.forEach(fn => fn())
assert.equal(take(expired),null)
console.log('PASS share manifest, rejection, private filename, origin, single use and expiry')
