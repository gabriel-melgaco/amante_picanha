// With Vite on :5173 and Chrome's remote debugging on :9333:
// node tools/check_team_knives.mjs (screenshots go to /tmp/knife-*.png).
import { writeFile } from 'node:fs/promises'
import assert from 'node:assert/strict'

const tabs = await (await fetch('http://localhost:9333/json')).json()
const ws = new WebSocket(tabs.find(tab => tab.type === 'page').webSocketDebuggerUrl)
await new Promise(resolve => ws.addEventListener('open', resolve, { once: true }))
let nextId = 0
const pending = new Map(), errors = [], requests = [], paused = []
ws.addEventListener('message', event => {
  const message = JSON.parse(event.data)
  if (message.id) {
    const { resolve, reject } = pending.get(message.id)
    pending.delete(message.id)
    message.error ? reject(message.error) : resolve(message.result)
  }
  if (message.method === 'Runtime.exceptionThrown') errors.push(message.params.exceptionDetails)
  if (message.method === 'Network.requestWillBeSent') requests.push(message.params.request.url)
  if (message.method === 'Fetch.requestPaused') paused.push(message.params.requestId)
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
  for (let i = 0; i < 120; i++) {
    if (await evaluate(expression)) return
    await new Promise(resolve => setTimeout(resolve, 100))
  }
  throw new Error(`Timed out: ${expression}`)
}
async function screenshot(name) {
  const result = await send('Page.captureScreenshot', { format: 'png' })
  await writeFile(`/tmp/knife-${name}.png`, Buffer.from(result.data, 'base64'))
}
await send('Page.enable')
await send('Runtime.enable')
await send('Network.enable')
await send('Emulation.setDeviceMetricsOverride', { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false })
await send('Page.navigate', { url: 'http://localhost:5173/' })
await until(`document.querySelectorAll('.knife-team-buttons button').length === 8`)
await until(`document.querySelector('.knife-selection-status').textContent === 'Faca do Cruzeiro'`)
assert.equal(await evaluate(`document.querySelector('button[aria-label="Cruzeiro"]').getAttribute('aria-pressed')`), 'true', 'Cruzeiro must be the opening model')
assert.equal(await evaluate(`document.querySelector('#gl').getAttribute('aria-label')`), 'Faca e copo do Cruzeiro em 3D')
const initialTextures = requests.filter(url => /models\/(cruzeiro|corinthians|palmeiras|sao-paulo|botafogo|flamengo|vitoria)\.webp$/.test(url))
assert.equal(initialTextures.length, 1, 'only the default team texture should load on opening')
assert.equal(initialTextures[0].endsWith('/cruzeiro.webp'), true)
const contact = await evaluate(`(() => {
  const link = document.querySelector('.custom-order a')
  if (!link) return null
  const url = new URL(link.href)
  return { host: url.hostname, phone: url.searchParams.get('phone'), text: url.searchParams.get('text') }
})()`)
assert.deepEqual(contact, { host: 'api.whatsapp.com', phone: '5522981866809', text: 'Olá! Gostaria de encomendar uma faca personalizada. Podem me ajudar?' })
await screenshot('default-cruzeiro')
await evaluate(`document.querySelector('button[aria-label="Modelo original"]').click()`)
await until(`document.querySelector('.knife-selection-status').textContent === 'Modelo original'`)
await evaluate(`document.querySelector('button[aria-label="Modelo original"]').click()`)
assert.equal(await evaluate(`document.querySelector('.knife-selection-status').textContent`), 'Modelo original')
assert.equal(await evaluate(`document.body.classList.contains('nogl')`), false)
await screenshot('original')
await evaluate(`(() => {
  const add = THREE.Object3D.prototype.add
  THREE.Object3D.prototype.add = function(...objects) {
    if (objects.some(object => object.isGroup && object.children.some(child => child.material?.[0]?.map?.image?.src?.includes('/models/')))) window.checkedKnifeScene = this
    return add.apply(this, objects)
  }
})()`)
// Source pixels checked against the references: one letter, one badge and uncut steel.
const cutoutSamples = {
  Cruzeiro: [[1376, 455], [1051, 481], [1350, 400]],
  Corinthians: [[1415, 432], [1080, 431], [1400, 360]],
  Palmeiras: [[744, 433], [1034, 448], [800, 375]],
  'São Paulo': [[1461, 442], [1108, 448], [1450, 380]],
  Botafogo: [[694, 459], [1028, 451], [800, 390]],
  Flamengo: [[945, 441], [676, 446], [1000, 380]],
  Vitória: [[664, 589], [955, 598], [750, 530]],
}
for (const [name, samples] of Object.entries(cutoutSamples)) {
  await evaluate(`document.querySelector('button[aria-label="${name}"]').click()`)
  await until(`document.querySelector('#gl').getAttribute('aria-label') === '${name === 'Cruzeiro' ? 'Faca e copo do Cruzeiro' : `Faca do ${name}`} em 3D'`)
  assert.equal(await evaluate(`document.querySelectorAll('.knife-team-buttons button[aria-pressed="true"]').length`), 1)
  const faces = await evaluate(`(async () => {
    const { KNIFE_TEAMS } = await import('/src/data/knife-teams.js')
    const profile = KNIFE_TEAMS.find(team => team.name === ${JSON.stringify(name)})
    const blade = window.checkedKnifeScene.children.find(group => group.visible && group.children.some(child => child.material?.[0]?.map?.image?.src?.includes('/models/'))).children[0]
    const testScene = new THREE.Scene()
    testScene.add(blade.clone(), new THREE.AmbientLight(0xffffff))
    const renderer = new THREE.WebGLRenderer({ alpha: true })
    const target = new THREE.WebGLRenderTarget(1800, 600)
    const camera = new THREE.OrthographicCamera(-3, 3, 1, -1, .1, 20)
    renderer.setRenderTarget(target)
    const results = [5, -5].map(z => {
      camera.position.set(0, 0, z); camera.lookAt(0, 0, 0)
      renderer.render(testScene, camera)
      return ${JSON.stringify(samples)}.map(([x, y]) => {
        const point = new THREE.Vector3((x - 1024) * .003, (profile.originY - y) * .003, 0).project(camera)
        const pixel = new Uint8Array(4)
        renderer.readRenderTargetPixels(target, Math.floor((point.x + 1) * 900), Math.floor((point.y + 1) * 300), 1, 1, pixel)
        return pixel[3]
      })
    })
    target.dispose(); renderer.dispose()
    return results
  })()`)
  assert.deepEqual(faces, [[0, 0, 255], [0, 0, 255]], `${name}: names and badges must be holes on both faces while steel stays solid`)
  await new Promise(resolve => setTimeout(resolve, 200))
  await screenshot(name.toLowerCase().replaceAll(' ', '-'))
}
await evaluate(`for (const button of document.querySelectorAll('.knife-team-buttons button:not(.original-knife)')) button.click()`)
await until(`document.querySelector('.knife-selection-status').textContent === 'Faca do Vitória'`)
await send('Network.setCacheDisabled', { cacheDisabled: true })
await send('Fetch.enable', { patterns: [{ urlPattern: '*models/cruzeiro.webp' }] })
await evaluate(`document.querySelector('button[aria-label="Cruzeiro"]').click()`)
for (let i = 0; !paused.length && i < 100; i++) await new Promise(resolve => setTimeout(resolve, 50))
assert.equal(paused.length, 1, 'hold the earlier texture request until a later selection finishes')
await evaluate(`document.querySelector('button[aria-label="Flamengo"]').click()`)
await until(`document.querySelector('.knife-selection-status').textContent === 'Faca do Flamengo'`)
await send('Fetch.continueRequest', { requestId: paused[0] })
await new Promise(resolve => setTimeout(resolve, 500))
assert.equal(await evaluate(`document.querySelector('#gl').getAttribute('aria-label')`), 'Faca do Flamengo em 3D', 'late responses must not replace the latest selection')
assert.equal(await evaluate(`(() => {
  const textures = new Set()
  window.checkedKnifeScene.traverseVisible(object => {
    for (const material of Array.isArray(object.material) ? object.material : []) {
      if (material.map?.image?.src?.includes('/models/')) textures.add(material.map.image.src)
    }
  })
  return textures.size === 1 && [...textures][0].endsWith('/flamengo.webp')
})()`), true, 'the rendered mesh must use the latest texture')
await send('Fetch.disable')
await evaluate(`document.querySelector('button[aria-label="Modelo original"]').click()`)
await until(`document.querySelector('.knife-selection-status').textContent === 'Modelo original'`)
await send('Network.setBlockedURLs', { urls: ['*models/botafogo.webp*'] })
await evaluate(`document.querySelector('button[aria-label="Botafogo"]').click()`)
await until(`document.querySelector('.knife-selection-status').textContent.includes('Não foi possível')`)
assert.equal(await evaluate(`document.querySelector('#gl').getAttribute('aria-label')`), 'Faca em 3D', 'failed load keeps the previous knife')
await send('Network.setBlockedURLs', { urls: [] })
await evaluate(`document.querySelector('button[aria-label="Botafogo"]').click()`)
await until(`document.querySelector('.knife-selection-status').textContent === 'Faca do Botafogo'`)
await send('Emulation.setDeviceMetricsOverride', { width: 390, height: 844, deviceScaleFactor: 1, mobile: true })
await evaluate(`window.scrollTo(0,0)`)
await new Promise(resolve => setTimeout(resolve, 300))
await screenshot('mobile')
assert.equal(await evaluate(`document.documentElement.scrollWidth <= innerWidth`), true)
assert.equal(await evaluate(`document.querySelector('.chap.B').getBoundingClientRect().bottom < document.querySelector('.knife-selector').getBoundingClientRect().top`), true, 'mobile heading must not cover team controls')
assert.equal(await evaluate(`[...document.querySelectorAll('.knife-team-buttons button')].every(button => {const rect = button.getBoundingClientRect(); return rect.left >= 0 && rect.right <= innerWidth})`), true, 'all badges must be visible on mobile')
await send('Emulation.setDeviceMetricsOverride', { width: 320, height: 740, deviceScaleFactor: 1, mobile: true })
await new Promise(resolve => setTimeout(resolve, 300))
await screenshot('mobile-small')
assert.equal(await evaluate(`document.documentElement.scrollWidth <= innerWidth`), true)
await send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value: 'reduce' }] })
await evaluate(`window.scrollTo(0,document.querySelector('#catalog').offsetTop)`)
await until(`getComputedStyle(document.querySelector('.knife-selector')).visibility === 'hidden'`)
await send('Network.setBlockedURLs', { urls: ['*three.min.js'] })
await send('Page.reload')
await until(`document.body.classList.contains('nogl')`)
assert.equal(await evaluate(`getComputedStyle(document.querySelector('.knife-selector')).visibility`), 'hidden')
assert.deepEqual(errors, [])
console.log('Passed: seven models, lazy loading, rapid selection, late response protection, original reset, failed load/retry, mobile layouts, reduced motion, catalog visibility and no-WebGL fallback. No runtime exceptions.')
ws.close()
