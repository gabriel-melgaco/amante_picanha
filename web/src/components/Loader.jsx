import logo from '../../../assets/logo.png'

export default function Loader({ hiding }) {
  return (
    <div id="loader" className={hiding ? 'loader--hiding' : undefined} role="status" aria-label="Carregando">
      <span className="loader-logo">
        <img src={logo} alt="" width="744" height="272" />
        <span aria-hidden="true" className="loader-shine" style={{ WebkitMaskImage: `url(${logo})`, maskImage: `url(${logo})` }} />
      </span>
      <p>Carregando<span className="loader-dots" aria-hidden="true"><span>.</span><span>.</span><span>.</span></span></p>
    </div>
  )
}
