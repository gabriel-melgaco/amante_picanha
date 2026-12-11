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
        for (const object of objects) if (object.name === 'cruzeiro-cup') window.pilotCup = object
        return add.apply(this, objects)
      }
    } })
  } })
` })
await send('Page.navigate', { url: 'http://localhost:5173/' })
await until(`window.pilotCup?.visible && window.pilotCup.children.at(-1).visible && !document.querySelector('#loader')`)
await send('Page.removeScriptToEvaluateOnNewDocument', { identifier: instrument.identifier })
await screenshot('cup-desktop')
assert.equal(await evaluate(`document.querySelector('#gl').getAttribute('aria-label')`), 'Faca e copo do Cruzeiro em 3D')
assert.equal(await evaluate(`window.pilotCup.parent.isScene`), true, 'cup must move independently of the knife rig')
const initial = await evaluate(`window.pilotCup.matrixWorld.elements.slice()`)
for (const progress of [.1667, .3333, .5, .6667, .8333]) {
  await evaluate(`window.scrollTo({top: (document.querySelector('#story').offsetHeight - innerHeight) * ${progress}, behavior: 'instant'})`)
  await until(`Number(document.querySelector('.chap[data-c="${progress}"]').style.opacity) > .98`)
  await screenshot('cup-scroll-' + progress)
  assert.equal(await evaluate(`window.pilotCup.visible`), true)
  if (progress === .3333 || progress === .6667) assert.equal(await evaluate(`document.querySelector('.cup-chapter[data-c="${progress}"]').getAttribute('aria-hidden')`), 'false')
}
assert.notDeepEqual(await evaluate(`window.pilotCup.matrixWorld.elements.slice()`), initial)
await evaluate(`document.querySelector('button[aria-label="Flamengo"]').click()`)
await until(`document.querySelector('#gl').getAttribute('aria-label') === 'Faca do Flamengo em 3D' && !window.pilotCup.visible`)
assert.equal(await evaluate(`[...document.querySelectorAll('.cup-chapter')].every(el => el.getAttribute('aria-hidden') === 'true')`), true)
await evaluate(`document.querySelector('button[aria-label="Cruzeiro"]').click()`)
await until(`window.pilotCup.visible`)
for (const width of [390, 320]) {
  await send('Emulation.setDeviceMetricsOverride', { width, height: 844, deviceScaleFactor: 1, mobile: true })
  await evaluate(`window.scrollTo({top: 0, behavior: 'instant'})`)
  await new Promise(resolve => setTimeout(resolve, 2500))
  await screenshot('cup-mobile-' + width)
  assert.equal(await evaluate(`document.documentElement.scrollWidth <= innerWidth`), true)
}
await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value: 'reduce' }] })
await evaluate(`window.scrollTo(0, document.querySelector('#story').offsetHeight - innerHeight / 2)`)
await until(`!window.pilotCup.visible`)
assert.deepEqual(errors, [])
console.log('Passed: reference engraving, Cruzeiro-only cup, scrolling, mobile layouts, catalog transition, reduced motion, no runtime exceptions.')
ws.close()
