// With Vite on :5173 and Chrome's remote debugging on :9333:
// node tools/check_cruzeiro_cup.mjs (screenshots go to /tmp/knife-cup-*.png).
import { writeFile } from 'node:fs/promises'
import assert from 'node:assert/strict'

const tabs = await (await fetch('http://localhost:9333/json')).json()
const ws = new WebSocket(tabs.find(tab => tab.type === 'page').webSocketDebuggerUrl)
await new Promise(resolve => ws.addEventListener('open', resolve, { once: true }))
let nextId = 0
const pending = new Map(), errors = []
ws.addEventListener('message', event => {
  const message = JSON.parse(event.data)
  if (message.id) {
    const { resolve, reject } = pending.get(message.id)
    pending.delete(message.id)
    message.error ? reject(message.error) : resolve(message.result)
  }
  if (message.method === 'Runtime.exceptionThrown') errors.push(message.params.exceptionDetails)
})
function send(method, params = {}) {
  return new Promise((resolve, reject) => {
    const id = ++nextId
    pending.set(id, { resolve, reject })
    ws.send(JSON.stringify({ id, method, params }))
  })
}
async function evaluate(expression) {
  const result = await send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true })
  if (result.exceptionDetails) throw new Error(JSON.stringify(result.exceptionDetails))
  return result.result.value
}
async function until(expression) {
  for (let i = 0; i < 400; i++) {
    if (await evaluate(expression)) return
    await new Promise(resolve => setTimeout(resolve, 100))
  }
  await screenshot('cup-failure')
  throw new Error(`Timed out: ${expression}; runtime errors: ${JSON.stringify(errors)}`)
}
async function screenshot(name) {
  const result = await send('Page.captureScreenshot', { format: 'png' })
  await writeFile(`/tmp/knife-${name}.png`, Buffer.from(result.data, 'base64'))
}
await send('Page.enable')
await send('Runtime.enable')
await send('Page.navigate', { url: 'about:blank' })
errors.length = 0
await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
const instrument = await send('Page.addScriptToEvaluateOnNewDocument', { source: `
  let library, objectClass
  Object.defineProperty(window, 'THREE', { configurable: true, get: () => library, set(value) {
    library = value
    Object.defineProperty(value, 'Object3D', { configurable: true, get: () => objectClass, set(Class) {
      objectClass = Class
      const add = Class.prototype.add
      Class.prototype.add = function(...objects) {
        for (const object of objects) {
          if (object.name === 'cruzeiro-cup') window.pilotCup = object
          if (object.name === 'corinthians-cup') window.pilotCorinthiansCup = object
        }
        return add.apply(this, objects)
      }
    } })
  } })
` })
await send('Page.navigate', { url: 'http://localhost:5173/' })
await until(`window.pilotCup?.visible && window.pilotCup.children.at(-1).visible && !document.querySelector('#loader')`)
await send('Page.removeScriptToEvaluateOnNewDocument', { identifier: instrument.identifier })
await evaluate(`document.querySelector('button[aria-label="Corinthians"]').click()`)
await until(`document.querySelector('#gl').getAttribute('aria-label') === 'Faca e copo do Corinthians em 3D' && window.pilotCorinthiansCup?.visible && window.pilotCorinthiansCup.children.filter(child => child.material?.map).length === 1`)
assert.equal(await evaluate(`window.pilotCup.visible`), false)
await new Promise(resolve => setTimeout(resolve, 1000))
await screenshot('corinthians-opening')
for (const progress of [.3333, .6667]) {
  await evaluate(`window.scrollTo({top: (document.querySelector('#story').offsetHeight - innerHeight) * ${progress}, behavior: 'instant'})`)
  await until(`Number(document.querySelector('.chap[data-c="${progress}"]').style.opacity) > .98`)
  await screenshot('corinthians-' + progress)
  assert.equal(await evaluate(`window.pilotCorinthiansCup.visible`), true)
}
await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
await evaluate(`window.scrollTo({top:0,behavior:'instant'})`)
await new Promise(resolve => setTimeout(resolve, 1000))
await screenshot('corinthians-mobile')
assert.equal(await evaluate(`document.documentElement.scrollWidth <= innerWidth`), true)
assert.deepEqual(errors, [])
console.log('Corinthians cup selection, 360-degree artwork, scroll chapters and mobile layout passed.')
ws.close()
