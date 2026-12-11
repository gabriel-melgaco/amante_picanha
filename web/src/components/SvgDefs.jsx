export default function SvgDefs() {
  return (
    <svg aria-hidden="true" width="0" height="0" style={{ position: 'absolute' }}>
      <defs>
        <filter id="crest-engraving" x="-2%" y="-2%" width="104%" height="104%">
          <feTurbulence type="fractalNoise" baseFrequency=".035 .28" numOctaves="3" seed="7" result="paper" />
          <feColorMatrix in="paper" type="matrix" values="0 0 0 0 0  0 0 0 0 0  0 0 0 0 0  1.6 0 0 0 -.25" result="grain" />
          <feComposite in="SourceGraphic" in2="grain" operator="in" result="ink" />
          <feDisplacementMap in="ink" in2="paper" scale="3" xChannelSelector="R" yChannelSelector="G" />
        </filter>
        <filter id="recorte-catalogo" colorInterpolationFilters="sRGB">
          {/* O branco do estúdio perde opacidade apenas nos últimos tons de luminosidade. */}
          <feColorMatrix type="matrix" values="1 0 0 0 0  0 1 0 0 0  0 0 1 0 0  -16 -16 -16 0 48" result="recorte" />
          <feComposite in="recorte" in2="SourceGraphic" operator="in" />
        </filter>
        <filter id="touro-vermelho" primitiveUnits="objectBoundingBox" colorInterpolationFilters="sRGB">
          <feFlood x="0" y="0" width=".375" height="1" floodColor="#ed3038" />
          <feComposite in2="SourceGraphic" operator="in" result="touro" />
          <feComposite in="SourceGraphic" x=".375" y="0" width=".625" height="1" in2="SourceGraphic" operator="atop" result="nome" />
          <feMerge><feMergeNode in="touro" /><feMergeNode in="nome" /></feMerge>
        </filter>
      </defs>
    </svg>
  )
}
