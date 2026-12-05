export default function Backdrop() {
  return (
    <div className="backdrop" aria-hidden="true"><div className="barbecue">
      <svg className="grill-motion" viewBox="0 0 1672 941" xmlns="http://www.w3.org/2000/svg">
        <defs>
          <radialGradient id="coal-glow">
            <stop stopColor="#ff9a40" stopOpacity=".95" />
            <stop offset=".38" stopColor="#ff5c16" stopOpacity=".65" />
            <stop offset="1" stopColor="#f7410c" stopOpacity="0" />
          </radialGradient>
          <filter id="soft-smoke" x="-50%" y="-35%" width="200%" height="170%">
            <feGaussianBlur stdDeviation="9" />
          </filter>
        </defs>
        <g fill="url(#coal-glow)">
          <g className="embers" transform="rotate(-13 1040 831)">
            <ellipse cx="1020" cy="840" rx="63" ry="12" />
            <ellipse cx="1120" cy="824" rx="33" ry="8" />
          </g>
          <g className="embers far" transform="rotate(-16 1460 770)">
            <ellipse cx="1468" cy="767" rx="75" ry="12" />
            <ellipse cx="1345" cy="830" rx="38" ry="9" />
          </g>
        </g>
        <g fill="none" stroke="#d6c5b4" strokeLinecap="round" filter="url(#soft-smoke)">
          <path className="smoke" strokeWidth="15" d="M975 393 C932 345 1072 327 996 265 S963 197 1015 140" />
          <path className="smoke second" strokeWidth="12" d="M1112 340 C1160 285 1030 269 1094 211 S1172 137 1124 84" />
        </g>
      </svg>
    </div></div>
  )
}
