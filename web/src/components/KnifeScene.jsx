import { useEffect, useRef, useState } from 'react'
import logo from '../../../assets/logo.png'
import finish from '../../../assets/finish.webp'
import fanArt from '../../../assets/torcida-panorama.png'
import { initKnifeScene } from '../scene/knife-scene.js'
import { KNIFE_TEAMS } from '../data/knife-teams.js'

export default function KnifeScene({ onReady }) {
  const ref = useRef(null)
  const scene = useRef(null)
  const hasModel = useRef(false)
  const onReadyRef = useRef(onReady)
  onReadyRef.current = onReady
  const [selection, setSelection] = useState(KNIFE_TEAMS[0])
  const [active, setActive] = useState(null)
  const [status, setStatus] = useState('Carregando Cruzeiro…')
  const [ready, setReady] = useState(false)
  const [transition, setTransition] = useState(null)
  const [autoplay, setAutoplay] = useState(() => !window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches)

  useEffect(() => {
    scene.current = initKnifeScene({ canvas: ref.current, logoSrc: logo, finishSrc: finish })
    return () => scene.current.dispose()
  }, [])

  useEffect(() => {
    let cancelled = false
    let entryTimer
    const animate = hasModel.current && !window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches
    const timer = window.setTimeout(() => scene.current.selectModel(selection).then(applied => {
      if (cancelled) return
      if (!applied) { setTransition(null); onReadyRef.current?.(); return }
      hasModel.current = true
      setReady(true)
      onReadyRef.current?.()
      setActive(selection)
      setStatus(selection ? `Faca do ${selection.name}` : 'Modelo original')
      setTransition(animate ? 'entering' : null)
      if (animate) entryTimer = window.setTimeout(() => setTransition(null), 420)
    }).catch(() => {
      if (!cancelled) {
        setTransition(null)
        setReady(true)
        onReadyRef.current?.()
        setStatus('Não foi possível carregar a faca. Tente novamente.')
      }
    }), animate ? 320 : 0)
    return () => { cancelled = true; window.clearTimeout(timer); window.clearTimeout(entryTimer) }
  }, [selection])

  useEffect(() => {
    if (!autoplay || !active || transition || selection?.id !== active.id) return undefined
    const timer = window.setTimeout(() => {
      const next = KNIFE_TEAMS[(KNIFE_TEAMS.findIndex(team => team.id === active.id) + 1) % KNIFE_TEAMS.length]
      setTransition('leaving')
      setStatus(`Carregando ${next.name}…`)
      setSelection(next)
    }, 10000)
    return () => window.clearTimeout(timer)
  }, [active, autoplay, selection, transition])

  function selectTeam(team) {
    if (team?.id === selection?.id && team?.id === active?.id) {
      setStatus(team ? `Faca do ${team.name}` : 'Modelo original')
      return
    }
    setTransition('leaving')
    setStatus(team ? `Carregando ${team.name}…` : 'Carregando modelo original…')
    setSelection(team ? { ...team } : null)
  }

  return (
    <>
      <img id="team-crest" src={active?.badgeSrc} alt="" aria-hidden="true" hidden={!active} />
      <img id="fan-art" src={fanArt} alt="" aria-hidden="true" />
      <canvas id="gl" className={transition ? `model-${transition}` : undefined} aria-label={active?.cupSrc ? `Faca e copo do ${active.name} em 3D` : active ? `Faca do ${active.name} em 3D` : 'Faca em 3D'} style={{ visibility: ready ? undefined : 'hidden' }} ref={ref} />
      <div className="knife-selector" role="group" aria-label="Personalizar faca por time">
        <p className="knife-selection-status" role="status" aria-live={autoplay ? 'off' : 'polite'}>{status || 'Escolha seu time'}</p>
        <div className="knife-team-buttons">
          {KNIFE_TEAMS.map(team => (
            <button key={team.id} type="button" aria-label={team.name} title={team.name} aria-pressed={active?.id === team.id} onClick={() => selectTeam(team)}>
              <img src={team.badgeSrc} alt="" width="30" height="34" />
            </button>
          ))}
          <button className="original-knife" type="button" aria-label="Modelo original" title="Modelo original" aria-pressed={!active} onClick={() => selectTeam(null)}>
            <img className="original-knife-badge" src={logo} alt="" />
          </button>
        </div>
      </div>
      {active && <button className="model-clock" type="button" aria-label={autoplay ? 'Pausar troca automática dos times' : 'Retomar troca automática dos times'} title={autoplay ? 'Pausar troca automática' : 'Retomar troca automática'} onClick={() => setAutoplay(value => !value)}>
        <svg viewBox="0 0 48 48" aria-hidden="true">
          <circle className="model-clock-track" cx="24" cy="24" r="19" />
          {autoplay && !transition && selection?.id === active.id && <circle className="model-clock-progress" key={active.id} cx="24" cy="24" r="19" pathLength="100" />}
          {autoplay ? <path className="model-clock-icon" d="M19 17h3v14h-3zm7 0h3v14h-3z" /> : <path className="model-clock-icon" d="m19 16 12 8-12 8z" />}
        </svg>
      </button>}
    </>
  )
}
