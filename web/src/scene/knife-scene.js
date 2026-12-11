import { createCruzeiroCup } from './cruzeiro-cup.js'
import { createCorinthiansCup } from './corinthians-cup.js'

const clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x))

export function initKnifeScene({ canvas, logoSrc, finishSrc }) {
  let renderer
  try {
    if (!window.THREE) throw new Error('Three.js unavailable')
    renderer = new window.THREE.WebGLRenderer({ canvas, alpha: true, antialias: true, powerPreference: 'high-performance' })
  } catch {
    document.body.classList.add('nogl')
    return { dispose: () => document.body.classList.remove('nogl'), selectModel: async () => false }
  }
  const T = window.THREE
  const motionPreference = matchMedia('(prefers-reduced-motion: reduce)')
  let reduce = motionPreference.matches
  const onMotionChange = event => { reduce = event.matches; readScroll() }
  motionPreference.addEventListener('change', onMotionChange)
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2))
  renderer.outputEncoding = T.sRGBEncoding
  renderer.toneMapping = T.ACESFilmicToneMapping
  renderer.toneMappingExposure = 1.1

  const scene = new T.Scene()
  scene.fog = new T.Fog(0x272525, 11, 26)
  const camera = new T.PerspectiveCamera(34, 1, .1, 60)

  /* Procedural studio environment: dark room with long softboxes -> streaky steel reflections */
  let envSource, envTarget
  ;(function buildEnvironment() {
    const c = document.createElement('canvas'); c.width = 1024; c.height = 512
    const g = c.getContext('2d')
    const gr = g.createLinearGradient(0, 0, 0, 512)
    gr.addColorStop(0, '#1b1e23'); gr.addColorStop(.5, '#0a0b0d'); gr.addColorStop(1, '#040405')
    g.fillStyle = gr; g.fillRect(0, 0, 1024, 512)
    g.shadowColor = '#fff'; g.shadowBlur = 36
    const box = (x, y, w, h, col) => { g.fillStyle = col; g.fillRect(x, y, w, h) }
    box(110, 90, 170, 150, 'rgba(255,255,255,.95)')
    box(540, 60, 320, 36, 'rgba(255,255,255,.9)')
    box(400, 290, 36, 170, 'rgba(255,225,185,.7)')
    box(900, 110, 56, 210, 'rgba(190,215,255,.7)')
    box(0, 210, 40, 200, 'rgba(255,255,255,.4)')
    box(700, 330, 200, 24, 'rgba(255,255,255,.55)')
    envSource = new T.CanvasTexture(c)
    envSource.mapping = T.EquirectangularReflectionMapping; envSource.encoding = T.sRGBEncoding
    const pm = new T.PMREMGenerator(renderer)
    envTarget = pm.fromEquirectangular(envSource)
    scene.environment = envTarget.texture
    pm.dispose()
  })()

  const key = new T.DirectionalLight(0xffffff, 1.6); key.position.set(4, 5, 6); scene.add(key)
  const rim = new T.DirectionalLight(0x9db8ff, 1.8); rim.position.set(-5, 3, -6); scene.add(rim)
  const warm = new T.PointLight(0xffd2a0, 1.2, 16); warm.position.set(0, -2, 4); scene.add(warm)

  /* Project the reference finish across the curved faces of the display mesh. */
  const rig = new T.Group(), knife = new T.Group(), fallback = new T.Group(); knife.add(fallback); rig.add(knife); scene.add(rig)
  const cup = createCruzeiroCup(T, renderer)
  scene.add(cup.group)
  const corinthiansCup = createCorinthiansCup(T, renderer)
  scene.add(corinthiansCup.group)
  const surface = new T.TextureLoader().load(finishSrc)
  surface.encoding = T.sRGBEncoding
  surface.anisotropy = renderer.capabilities.getMaxAnisotropy()
  const steel = new T.MeshStandardMaterial({ map: surface, color: 0xc1c2ba, metalness: .55, roughness: .48 })
  // Retouch the old stamp with adjacent steel and engrave the shop logo on both faces.
  const stamp = new T.TextureLoader().load(logoSrc)
  stamp.anisotropy = surface.anisotropy
  steel.onBeforeCompile = shader => {
    shader.uniforms.stamp = { value: stamp }
    shader.vertexShader = 'varying float bladeSide;\n' + shader.vertexShader.replace(
      '#include <begin_vertex>', '#include <begin_vertex>\nbladeSide=sign(position.z);')
    shader.fragmentShader = 'uniform sampler2D stamp;\nvarying float bladeSide;\n' + shader.fragmentShader.replace(
      '#include <map_fragment>', `
        vec2 size=vec2(1808.,332.);
        vec2 pixel=(vUv-vec2(0.,1.))*size*vec2(1.,-1.);
        vec2 delta=abs(pixel-vec2(844.,116.));
        vec2 fade=1.-smoothstep(vec2(36.,20.),vec2(46.,28.),delta);
        vec4 grain=mix(texture2D(map,vUv),texture2D(map,vUv-vec2(105./size.x,0.)),fade.x*fade.y);
        vec2 markUv=(pixel-vec2(845.,116.))/vec2(178.,65.);
        markUv=vec2(-sign(bladeSide)*markUv.x,-markUv.y)+.5;
        float engraving=texture2D(stamp,clamp(markUv,0.,1.)).a;
        vec3 ink=markUv.x<.375?vec3(.93,.19,.22):grain.rgb*.20;
        grain.rgb=mix(grain.rgb,ink,engraving);
        diffuseColor*=mapTexelToLinear(grain);
      `)
  }
  const grip = new T.MeshPhysicalMaterial({ map: surface, color: 0xe5d7c3, roughness: .46, clearcoat: .16, clearcoatRoughness: .36 })
  const tang = new T.MeshStandardMaterial({ color: 0x98918a, metalness: .76, roughness: .36 })

  // Pixel coordinates locate the upper and lower outlines independently.
  function surfaceMesh(sections, handle, profile, group = fallback, faceMaterial = handle ? grip : steel) {
    const positions = [], uv = [], indices = [], metalIndices = []
    const segments = 48, geometry = new T.BufferGeometry()
    const [left, uvTop, uvWidth, uvHeight] = profile?.uvBox ?? [120, 298, 1808, 332]
    for (const [topX, top, bottomX, bottom, width] of sections) {
      for (let j = 0; j <= segments; j++) {
        const angle = j / segments * Math.PI * 2, depth = Math.sin(angle)
        const v = (1 - Math.cos(angle)) / 2
        const x = topX + (bottomX - topX) * v, y = top + (bottom - top) * v
        const z = handle ? depth * width : Math.sign(depth) * width * Math.min(1, Math.abs(depth) * 3) * (1 - .78 * v)
        positions.push((profile ? x - 1024 : 1024 - x) * .003, ((profile?.originY ?? 465) - y) * .003, z * .003)
        uv.push((x - left) / uvWidth, 1 - (y - uvTop) / uvHeight)
      }
    }
    for (let i = 0; i < sections.length - 1; i++) {
      for (let j = 0; j < segments; j++) {
        const a = i * (segments + 1) + j, b = a + segments + 1
        const spine = handle && (j === 0 || j === segments - 1 || Math.abs(j + .5 - segments / 2) < 1);
        (spine ? metalIndices : indices).push(...(profile ? [a, a + 1, b, b, a + 1, b + 1] : [a, b, a + 1, b, b + 1, a + 1]))
      }
    }
    geometry.setAttribute('position', new T.Float32BufferAttribute(positions, 3))
    geometry.setAttribute('uv', new T.Float32BufferAttribute(uv, 2))
    geometry.setIndex(indices.concat(metalIndices))
    geometry.addGroup(0, indices.length, 0)
    if (metalIndices.length) geometry.addGroup(indices.length, metalIndices.length, 1)
    geometry.computeVertexNormals()
    group.add(new T.Mesh(geometry, [faceMaterial, tang]))
  }
  const blade = [[125, 444, 125, 444, 0], [200, 432, 200, 509, 4], [300, 415, 300, 558, 10], [420, 395, 420, 594, 13], [535, 376, 535, 609, 15], [680, 352, 680, 601, 16], [795, 333, 795, 594, 17], [817, 348, 817, 593, 17], [850, 358, 850, 590, 17], [880, 358, 880, 588, 17]]
  for (let x = 890; x < 1087; x += 3) {
    const t = (x - 890) / 200
    blade.push([x, 355 - 10 * t + 4 * Math.sin(t * 46), x, 583 - 6 * t + 45 * Math.pow(Math.max(0, (t - .79) / .21), 2), 17])
  }
  blade.push([1090, 344, 1099, 624, 17], [1102, 378, 1125, 607, 16], [1120, 424, 1121, 576, 16], [1140, 459, 1131, 532, 16], [1164, 496, 1164, 496, 0])
  surfaceMesh(blade, false)
  surfaceMesh([[1090, 344, 1164, 496, 0], [1096, 343, 1171, 492, 46], [1140, 337, 1208, 483, 62], [1200, 328, 1260, 486, 71], [1280, 319, 1310, 494, 65], [1370, 308, 1390, 503, 82], [1450, 303, 1454, 506, 90], [1480, 303, 1497, 505, 88], [1578, 311, 1590, 490, 78], [1660, 323, 1660, 484, 73], [1740, 334, 1740, 496, 71], [1800, 334, 1809, 551, 80], [1850, 328, 1850, 515, 84], [1890, 318, 1890, 462, 76], [1910, 314, 1910, 418, 57], [1918, 337, 1918, 389, 36], [1922, 364, 1922, 364, 0]], true)

  let teamGroup, teamTexture, currentTeam = null, selectionId = 0, disposed = false
  function clearTeam() {
    if (!teamGroup) return
    knife.remove(teamGroup)
    const materials = new Set()
    teamGroup.traverse(object => {
      object.geometry?.dispose()
      for (const material of object.material ?? []) if (material !== tang) materials.add(material)
    })
    for (const material of materials) material.dispose()
    teamTexture.dispose()
    teamGroup = null
  }
  async function selectModel(team) {
    const request = ++selectionId
    if (disposed) return false
    if (!team) {
      clearTeam()
      currentTeam = null
      fallback.visible = true
      return true
    }
    const texture = await new Promise((resolve, reject) => new T.TextureLoader().load(team.finishSrc, resolve, undefined, reject))
    if (disposed || request !== selectionId) { texture.dispose(); return false }
    texture.encoding = T.sRGBEncoding
    texture.anisotropy = surface.anisotropy
    const bladeMaterial = new T.MeshStandardMaterial({ map: texture, color: 0xffffff, metalness: .42, roughness: .48 })
    const [left, top, width, height] = team.uvBox
    const [x0, y0, x1, y1] = team.cutoutBox
    bladeMaterial.onBeforeCompile = shader => {
      shader.uniforms.cutoutBounds = { value: new T.Vector4((x0 - left) / width, 1 - (y1 - top) / height, (x1 - left) / width, 1 - (y0 - top) / height) }
      shader.fragmentShader = 'uniform vec4 cutoutBounds;\n' + shader.fragmentShader.replace(
        '#include <map_fragment>', `
          #include <map_fragment>
          bool inCutout = all(greaterThanEqual(vUv, cutoutBounds.xy)) && all(lessThanEqual(vUv, cutoutBounds.zw));
          float ink = dot(texture2D(map, vUv).rgb, vec3(.2126, .7152, .0722));
          if (inCutout && ink < .5) discard;
        `)
    }
    // shortcut: both faces share one reference texture; bake a reverse map for distinct back designs.
    const handleMaterial = new T.MeshPhysicalMaterial({ map: texture, color: 0xffffff, roughness: .36, clearcoat: .3, clearcoatRoughness: .3 })
    clearTeam()
    teamGroup = new T.Group()
    teamTexture = texture
    surfaceMesh(team.blade, false, team, teamGroup, bladeMaterial)
    surfaceMesh(team.handle, true, team, teamGroup, handleMaterial)
    knife.add(teamGroup)
    fallback.visible = false
    currentTeam = team
    return true
  }
  /* Dust: gives parallax so Z-travel reads as depth */
  const N = 380, pa = new Float32Array(N * 3)
  for (let i = 0; i < N; i++) { pa[i * 3] = (Math.random() - .5) * 22; pa[i * 3 + 1] = (Math.random() - .5) * 10; pa[i * 3 + 2] = -8 + Math.random() * 24 }
  const pg = new T.BufferGeometry(); pg.setAttribute('position', new T.BufferAttribute(pa, 3))
  const dust = new T.Points(pg, new T.PointsMaterial({ size: .035, color: 0xffffff, transparent: true, opacity: .35, sizeAttenuation: true, depthWrite: false }))
  scene.add(dust)

  /* Camera path: arrives at the edge, swings around the tip, crosses behind, wraps the pommel, pulls back */
  const V = (a) => new T.Vector3(a[0], a[1], a[2])
  const camPath = new T.CatmullRomCurve3([[0, .35, 9.2], [2.9, .45, 3.2], [4.8, .3, -.8], [.6, .3, -3.6], [-4.2, .5, -1.8], [-3.4, .7, 2.6], [0, 1, 13]].map(V), false, 'centripetal')
  const tgtPath = new T.CatmullRomCurve3([[0, 0, 0], [1.8, -.05, 0], [1.4, 0, 0], [.2, 0, 0], [-1.4, .1, 0], [-2.2, .1, 0], [0, -.4, 0]].map(V), false, 'centripetal')

  // A shared camera tours two independently moving products. Cup chapters occupy
  // the gaps between the existing blade, profile and handle chapters.
  const setCameraPath = new T.CatmullRomCurve3([[.3, .6, 11.2], [-1.6, .6, 6.8], [3.2, 1.3, 5.6], [-3.5, 1.8, 7], [3.8, 2.5, 5], [-3, .9, 6.5], [.3, 1, 13]].map(V), false, 'centripetal')
  const setTargetPath = new T.CatmullRomCurve3([[.1, 0, 0], [-.8, 0, 0], [1.35, .1, 0], [-.6, 0, 0], [1.45, .2, 0], [-1, 0, 0], [0, -.4, 0]].map(V), false, 'centripetal')

  const cupPath = new T.CatmullRomCurve3([[3.25, .2, -.4], [3.6, .65, -.8], [2.9, .35, .9], [3.5, -.15, -.6], [2.9, .65, .8], [3.6, .25, -.8], [4.2, -.5, -2]].map(V), false, 'centripetal')

  /* Physics-ish springs */
  const sp = (v = 0) => ({ x: v, v: 0 })
  function step(s, target, dt, k, c) { s.v += ((target - s.x) * k - s.v * c) * dt; s.x += s.v * dt }
  const M = reduce ? 3 : 1
  const P = sp(), cupProgress = sp(), tilt = sp(), mx = sp(), my = sp()
  let mxT = 0, myT = 0, pT = 0

  const barbecue = document.querySelector('.barbecue')
  const crest = document.getElementById('team-crest')
  const fanArt = document.getElementById('fan-art')
  const story = document.getElementById('story')
  const chaps = [...document.querySelectorAll('.chap')].map(el => ({ el, c: +el.dataset.c }))
  const zEl = document.getElementById('z')
  const scrollCue = document.querySelector('.scroll-cue')
  const catalog = document.getElementById('catalog')
  const glint = document.getElementById('cut-glint')
  const navLinks = document.querySelector('nav .links')
  const onScrollCueClick = () => {
    window.scrollTo({ top: chaps[1].c * (story.offsetHeight - innerHeight), behavior: reduce ? 'instant' : 'smooth' })
  }
  scrollCue.addEventListener('click', onScrollCueClick)
  // The final viewport of the story pins the actual catalog behind the moving blade.
  let cut = 0
  let tipX = 0, tipY = 0, alignment = 0
  function readScroll() {
    pT = clamp(scrollY / Math.max(1, story.offsetHeight - innerHeight))
    scrollCue.hidden = scrollY > 24
    const h = innerHeight, w = document.documentElement.clientWidth
    cut = clamp((scrollY - story.offsetHeight + h) / h)
    const cutting = cut > 0 && cut < 1
    document.body.classList.toggle('cutting', cutting)
    catalog.style.transform = cutting ? 'translateY(' + ((cut - 1) * h) + 'px)' : ''
    catalog.style.opacity = cutting && reduce ? cut : ''
    canvas.style.opacity = cutting ? 1 - (reduce ? cut : clamp((cut - .72) / .25)) : ''
    glint.style.opacity = '0'
    catalog.style.clipPath = ''
    if (!cutting || reduce) return
    alignment = clamp(cut / .2)
    alignment *= alignment * (3 - 2 * alignment)
    const sweep = clamp((cut - .2) / .54)
    const rise = innerWidth < 700 ? .12 : .26
    const seam = x => h * (.5 + rise * (.5 - x))
    const reach = -.02 + 1.04 * sweep
    const opening = clamp((cut - .74) / .26)
    const leftGap = h * (.09 * sweep + opening * .72)
    const rightGap = h * opening * .72
    tipX = reach * w
    tipY = seam(reach) - rightGap
    catalog.style.clipPath = 'polygon(0 ' + (seam(0) - leftGap) + 'px,' + tipX + 'px ' + tipY + 'px,' + tipX + 'px ' + (seam(reach) + rightGap) + 'px,0 ' + (seam(0) + leftGap) + 'px)'
    if (sweep > 0 && sweep < 1) {
      const length = Math.min(100, Math.max(0, tipX))
      glint.style.cssText = 'width:' + length + 'px;top:' + tipY + 'px;transform:translateX(' + (tipX - length) + 'px) rotate(' + Math.atan2(-rise * h, w) + 'rad);transform-origin:right center;opacity:' + Math.sin(sweep * Math.PI)
    }
  }
  const catalogObserver = new ResizeObserver(readScroll)
  catalogObserver.observe(catalog)
  const onNavLinksClick = () => {
    if (cut > 0 && cut < 1) catalog.style.transform = ''
  }
  navLinks.addEventListener('click', onNavLinksClick)
  window.addEventListener('scroll', readScroll, { passive: true })
  const onPointerMove = e => { mxT = e.clientX / innerWidth * 2 - 1; myT = e.clientY / innerHeight * 2 - 1 }
  window.addEventListener('pointermove', onPointerMove, { passive: true })
  let fit = 1
  function resize() {
    const w = innerWidth, h = innerHeight
    renderer.setSize(w, h, false); camera.aspect = w / h; camera.updateProjectionMatrix()
    fit = w / h < 1 ? 1 + (1 - w / h) * .9 : 1; readScroll()
  }
  window.addEventListener('resize', resize); resize()

  const clock = new T.Clock()
  const tp = new T.Vector3(), tt = new T.Vector3()
  // Same pixel-to-model mapping as surfaceMesh, at the first blade section.
  const bladeTip = new T.Vector3((1024 - 125) * .003, (465 - 444) * .003, 0)
  const projectedTip = new T.Vector3(), targetTip = new T.Vector3()
  let frameId
  function frame() {
    const dt = Math.min(clock.getDelta(), 1 / 30), t = clock.elapsedTime
    step(P, pT, dt, 22 * M, 8.5 * Math.sqrt(M))
    const p = cut > 0 ? 1 : clamp(P.x)
    const crestPresence = clamp((p - .1) / .15) * (1 - clamp((p - .84) / .16)) * (1 - cut)
    crest.style.setProperty('--crest-presence', crestPresence.toFixed(3))
    fanArt.style.setProperty('--crest-presence', crestPresence.toFixed(3))
    const withCup = currentTeam?.id === 'cruzeiro' || currentTeam?.id === 'corinthians'
    const activeCup = currentTeam?.id === 'corinthians' ? corinthiansCup : cup
    const portrait = innerWidth < 700
    const cupFocus = withCup ? Math.max(0, 1 - Math.min(Math.abs(p - 1 / 3), Math.abs(p - 2 / 3)) / .14) : 0
    cup.group.visible = currentTeam?.id === 'cruzeiro' && cut === 0
    corinthiansCup.group.visible = currentTeam?.id === 'corinthians' && cut === 0
    activeCup.group.scale.setScalar(.53)
    step(cupProgress, pT, dt, 16, 8)
    const cupP = reduce ? pT : clamp(cupProgress.x)
    cupPath.getPoint(cupP, activeCup.group.position)
    activeCup.group.rotation.set(.08 * Math.sin(cupP * Math.PI * 2), -.12 + .35 * Math.sin(cupP * Math.PI * 2), -.04 + (reduce ? 0 : Math.sin(t * .45) * .025))
    if (currentTeam?.id === 'cruzeiro') activeCup.group.rotation.y += cupP * Math.PI * 2
    if (currentTeam?.id === 'corinthians') {
      const backView = clamp((cupP - .42) / .18)
      activeCup.group.rotation.y += Math.PI * backView * backView * (3 - 2 * backView)
      if (portrait) activeCup.group.position.x -= 1.3
    }
    if (!reduce) activeCup.group.position.y += Math.sin(t * .55) * .035
    knife.scale.setScalar(withCup ? (portrait ? .6 : .82) * (1 - cupFocus * .15) : 1)
    knife.position.z = -cupFocus * 1.4
    knife.position.x = withCup ? -.65 : 0
    barbecue.style.opacity = .74 * (1 - clamp(p / .16))
    step(tilt, clamp(-P.v * .45, -.5, .5), dt, 26, 7)
    step(mx, mxT, dt, 7, 4.2); step(my, myT, dt, 7, 4.2)

    ;(withCup ? setCameraPath : camPath).getPoint(p, tp)
    ;(withCup ? setTargetPath : tgtPath).getPoint(p, tt)
    const direction = currentTeam && currentTeam.tip[0] < 1024 ? -1 : 1
    if (!withCup) { tp.x *= direction; tt.x *= direction }
    if (withCup) {
      // Pull back along the viewing ray on narrow screens, and reserve the
      // lower half for the chapter copy without moving either product.
      tp.sub(tt).multiplyScalar(portrait ? Math.max(1.35, 1.2 / camera.aspect) : fit).add(tt)
      if (portrait) { tp.y -= 1.75; tt.y -= 1.75 }
      scene.fog.near = 24; scene.fog.far = 50
    } else {
      tp.multiplyScalar(fit)
      const portraitDistance = Math.max(0, 9.6 / camera.aspect - 9.2 * fit) * (1 - clamp(p * 6))
      tp.z += portraitDistance
      scene.fog.near = 11 + portraitDistance
      scene.fog.far = 26 + portraitDistance
      const portraitLift = portrait ? 1.6 * (1 - clamp(p * 6)) : 0
      tp.y -= portraitLift; tt.y -= portraitLift
    }
    tp.x += mx.x * .35; tp.y += -my.x * .2
    camera.position.copy(tp); camera.lookAt(tt)

    /* the knife has weight: it lags scroll velocity and answers the pointer slowly */
    rig.rotation.set(my.x * .12 + (reduce ? 0 : Math.sin(t * .4) * .025), -.28 + mx.x * .3, -.1 + tilt.x)
    knife.position.y = (reduce ? 0 : Math.sin(t * .6) * .04) + cupFocus * 1.6
    if (withCup && portrait) knife.position.y += .55
    if (!reduce) dust.rotation.y += dt * .012
    rig.position.set(0, 0, 0)
    if (cut > 0 && cut < 1 && !reduce) {
      rig.rotation.z += alignment * .18
      camera.updateMatrixWorld()
      rig.updateMatrixWorld(true)
      if (currentTeam) bladeTip.set((currentTeam.tip[0] - 1024) * .003, (currentTeam.originY - currentTeam.tip[1]) * .003, 0)
      else bladeTip.set((1024 - 125) * .003, (465 - 444) * .003, 0)
      projectedTip.copy(bladeTip).applyMatrix4(knife.matrixWorld).project(camera)
      targetTip.set(2 * tipX / document.documentElement.clientWidth - 1, 1 - 2 * tipY / innerHeight, projectedTip.z)
      rig.position.copy(targetTip.unproject(camera)).sub(projectedTip.unproject(camera)).multiplyScalar(alignment)
    }

    for (const o of chaps) {
      const enabled = !o.el.hasAttribute('data-cup') || withCup
      const d = Math.abs(p - o.c) / .085
      let a = clamp(1 - d); a = a * a * (3 - 2 * a)
      a = enabled && cut === 0 ? a : 0
      o.el.style.opacity = a
      o.el.style.visibility = a > .01 ? 'visible' : 'hidden'
      o.el.setAttribute('aria-hidden', a > .01 ? 'false' : 'true')
      o.el.style.setProperty('--s', (1 + clamp((p - o.c) * 1.6, -.1, .1)).toFixed(4))
    }
    zEl.textContent = 'Z ' + camera.position.z.toFixed(2)
    renderer.render(scene, camera)
    frameId = requestAnimationFrame(frame)
  }
  frame()

  return { selectModel, dispose: () => {
    disposed = true
    cup.dispose()
    corinthiansCup.dispose()
    clearTeam()
    cancelAnimationFrame(frameId)
    window.removeEventListener('scroll', readScroll)
    window.removeEventListener('pointermove', onPointerMove)
    window.removeEventListener('resize', resize)
    motionPreference.removeEventListener('change', onMotionChange)
    scrollCue.removeEventListener('click', onScrollCueClick)
    navLinks.removeEventListener('click', onNavLinksClick)
    catalogObserver.disconnect()
    document.body.classList.remove('cutting', 'nogl')
    catalog.style.transform = ''
    catalog.style.clipPath = ''
    catalog.style.opacity = ''
    canvas.style.opacity = ''
    crest.style.removeProperty('--crest-presence')
    fanArt.style.removeProperty('--crest-presence')
    glint.style.cssText = ''

    const geometries = new Set()
    const materials = new Set()
    const textures = new Set([surface, stamp, envSource, envTarget.texture])
    scene.traverse(object => {
      if (object.geometry) geometries.add(object.geometry)
      for (const material of Array.isArray(object.material) ? object.material : object.material ? [object.material] : []) {
        materials.add(material)
        if (material.map) textures.add(material.map)
      }
    })
    for (const texture of textures) texture.dispose()
    for (const material of materials) material.dispose()
    for (const geometry of geometries) geometry.dispose()
    envTarget.dispose()
    renderer.dispose()
  } }
}
