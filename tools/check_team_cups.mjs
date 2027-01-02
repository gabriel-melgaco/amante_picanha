// With Vite on :5173 and Chrome remote debugging on :9333:
// node tools/check_team_cups.mjs (screenshots go to /tmp/knife-cup-*.png).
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
  throw new Error(`Timed out: ${expression}; runtime errors: ${JSON.stringify(errors)}`)
}
async function screenshot(name) {
  const result = await send('Page.captureScreenshot', { format: 'png' })
  await writeFile(`/tmp/knife-cup-${name}.png`, Buffer.from(result.data, 'base64'))
}

await send('Page.enable')
await send('Runtime.enable')
await send('Page.navigate', { url: 'about:blank' })
errors.length = 0
await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 900, deviceScaleFactor: 1, mobile: false })
const instrument = await send('Page.addScriptToEvaluateOnNewDocument', { source: `
  window.teamCups = {}
  let library, objectClass
  Object.defineProperty(window, 'THREE', { configurable: true, get: () => library, set(value) {
    library = value
    Object.defineProperty(value, 'Object3D', { configurable: true, get: () => objectClass, set(Class) {
      objectClass = Class
      const add = Class.prototype.add
      Class.prototype.add = function(...objects) {
        for (const object of objects) if (object.name?.endsWith('-cup')) window.teamCups[object.name] = object
        return add.apply(this, objects)
      }
    } })
  } })
` })
await send('Page.navigate', { url: 'http://localhost:5173/' })
await until(`document.querySelector('.knife-selection-status')?.textContent === 'Faca do Cruzeiro'`)
await send('Page.removeScriptToEvaluateOnNewDocument', { identifier: instrument.identifier })

const teams = [
  ['Cruzeiro', 'cruzeiro'], ['Corinthians', 'corinthians'],
  ['Palmeiras', 'palmeiras'], ['São Paulo', 'sao-paulo'],
  ['Botafogo', 'botafogo'], ['Flamengo', 'flamengo'], ['Vitória', 'vitoria'],
]
await evaluate(`window.scrollTo({top:(document.querySelector('#story').offsetHeight-innerHeight)/3,behavior:'instant'})`)
await until(`Number(document.querySelector('.cup-chapter[data-c="0.3333"]').style.opacity) > .98`)
let previousCup
for (const [name, id] of teams) {
  if (id !== 'cruzeiro') await evaluate(`document.querySelector('button[aria-label=${JSON.stringify(name)}]').click()`)
  await until(`document.querySelector('.knife-selection-status').textContent === ${JSON.stringify(`Faca do ${name}`)} && window.teamCups[${JSON.stringify(`${id}-cup`)}]?.visible && window.teamCups[${JSON.stringify(`${id}-cup`)}]?.children.at(-1).visible`)
  const state = await evaluate(`(() => {
    const cup = window.teamCups[${JSON.stringify(`${id}-cup`)}]
    return { visible: cup.visible, inScene: cup.parent?.isScene, art: cup.children.at(-1).material.map?.image?.width, label: document.querySelector('#gl').getAttribute('aria-label') }
  })()`)
  assert.deepEqual(state, { visible: true, inScene: true, art: 2048, label: `Faca e copo do ${name} em 3D` })
  if (previousCup) assert.equal(await evaluate(`window.teamCups[${JSON.stringify(previousCup)}].parent === null`), true)
  assert.equal(await evaluate(`document.querySelector('.cup-chapter[data-c="0.3333"]').getAttribute('aria-hidden')`), 'false')
  await screenshot(id)
  previousCup = `${id}-cup`
}

await evaluate(`window.scrollTo({top:(document.querySelector('#story').offsetHeight-innerHeight)*.6667,behavior:'instant'})`)
await until(`Number(document.querySelector('.cup-chapter[data-c="0.6667"]').style.opacity) > .98`)
assert.equal(await evaluate(`window.teamCups['vitoria-cup'].visible`), true)
await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
await screenshot('vitoria-mobile')
assert.equal(await evaluate(`document.documentElement.scrollWidth <= innerWidth`), true)
await evaluate(`document.querySelector('button[aria-label="Modelo original"]').click()`)
await until(`document.querySelector('.knife-selection-status').textContent === 'Modelo original'`)
assert.equal(await evaluate(`window.teamCups['vitoria-cup'].parent === null`), true)
await until(`document.querySelector('.cup-chapter[data-c="0.6667"]').getAttribute('aria-hidden') === 'true'`)
assert.deepEqual(errors, [])
console.log('Passed: seven cup wraps, independent 3D motion, scroll chapters, mobile layout and original reset.')
ws.close()
