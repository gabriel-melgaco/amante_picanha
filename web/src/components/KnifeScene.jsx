import { useEffect, useRef } from 'react'
import logo from '../../../assets/logo.png'
import finish from '../../../assets/finish.webp'
import { initKnifeScene } from '../scene/knife-scene.js'

export default function KnifeScene() {
  const ref = useRef(null)

  useEffect(() => initKnifeScene({ canvas: ref.current, logoSrc: logo, finishSrc: finish }), [])

  return <canvas id="gl" aria-label="Faca em 3D" ref={ref} />
}
