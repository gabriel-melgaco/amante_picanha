import logo from '../../../assets/logo.png'

export default function Loader({ hiding }) {
  return (
    <div id="loader" className={hiding ? 'loader--hiding' : undefined} role="status" aria-label="Carregando">
      <img src={logo} alt="" width="744" height="272" />
      <p>Carregando…</p>
    </div>
  )
}
