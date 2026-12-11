import { useEffect, useRef, useState } from 'react'
import logo from '../../../assets/logo.png'
import finish from '../../../assets/finish.webp'
import fanArt from '../../../assets/torcida-panorama.png'
import { initKnifeScene } from '../scene/knife-scene.js'
import { KNIFE_TEAMS } from '../data/knife-teams.js'

export default function KnifeScene({ onReady }) {
  const ref = useRef(null)
  const scene = useRef(null)
  const onReadyRef = useRef(onReady)
  onReadyRef.current = onReady
  const [selection, setSelection] = useState(KNIFE_TEAMS[0])
  const [active, setActive] = useState(null)
  const [status, setStatus] = useState('Carregando Cruzeiro…')
  const [ready, setReady] = useState(false)

  useEffect(() => {
    scene.current = initKnifeScene({ canvas: ref.current, logoSrc: logo, finishSrc: finish })
    return () => scene.current.dispose()
  }, [])

  useEffect(() => {
    let cancelled = false
    scene.current.selectModel(selection).then(applied => {
      if (cancelled) return
      if (!applied) { onReadyRef.current?.(); return }
      setReady(true)
      onReadyRef.current?.()
      setActive(selection)
      setStatus(selection ? `Faca do ${selection.name}` : 'Modelo original')
    }).catch(() => {
      if (!cancelled) {
        setReady(true)
        onReadyRef.current?.()
        setStatus('Não foi possível carregar a faca. Tente novamente.')
      }
    })
    return () => { cancelled = true }
  }, [selection])

  function selectTeam(team) {
    if (team?.id === selection?.id && team?.id === active?.id) {
      setStatus(team ? `Faca do ${team.name}` : 'Modelo original')
      return
    }
    setStatus(team ? `Carregando ${team.name}…` : 'Carregando modelo original…')
    setSelection(team ? { ...team } : null)
  }

  return (
    <>
      <img id="team-crest" src={active?.badgeSrc} alt="" aria-hidden="true" hidden={!active} />
      <img id="fan-art" src={fanArt} alt="" aria-hidden="true" />
      <canvas id="gl" aria-label={['cruzeiro', 'corinthians'].includes(active?.id) ? `Faca e copo do ${active.name} em 3D` : active ? `Faca do ${active.name} em 3D` : 'Faca em 3D'} style={{ visibility: ready ? undefined : 'hidden' }} ref={ref} />
      <div className="knife-selector" role="group" aria-label="Personalizar faca por time">
        <p className="knife-selection-status" role="status">{status || 'Escolha seu time'}</p>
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
    </>
  )
}
