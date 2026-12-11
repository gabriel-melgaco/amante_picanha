export default function Chapters() {
  return (
    <>
      <section className="chap B" data-c="0">
        <div className="eyebrow">Amante da Picanha</div>
        <h1>Acessórios personalizados<br />para churrasco</h1>
      </section>
      <section className="chap mid L" data-c="0.1667">
        <div className="eyebrow">O corte</div>
        <h2>O fio da lâmina.</h2>
        <p className="d">Do calcanhar, junto ao cabo, até a ponta, o fio desenha uma curva suave. Na aproximação, a faixa polida junto ao gume reflete a luz e destaca a linha de corte sobre a face texturizada da lâmina.</p>
      </section>
      <section className="chap mid L cup-chapter" data-c="0.3333" data-cup="true" aria-hidden="true">
        <div className="eyebrow">O copo · Personalização</div>
        <h2>Sua paixão em cada brinde.</h2>
        <p className="d">A personalização leva para o copo aquilo que representa você. O escudo do seu time dá identidade à peça e torna cada encontro ao redor da churrasqueira ainda mais seu.</p>
      </section>
      <section className="chap mid R" data-c="0.5">
        <div className="eyebrow">O perfil</div>
        <h2>O dorso da faca.</h2>
        <p className="d">Vista de lado, a lâmina é larga junto ao cabo e se estreita em direção à ponta. A câmera revela o perfil, a espessura e os detalhes da versão escolhida.</p>
      </section>
      <section className="chap mid L cup-chapter" data-c="0.6667" data-cup="true" aria-hidden="true">
        <div className="eyebrow">O copo · Seu conjunto</div>
        <h2>Uma identidade, cada detalhe.</h2>
        <p className="d">Faca e copo compartilham a mesma inspiração. A personalização conecta as peças em um conjunto com a sua cara, para acompanhar seus churrascos ou presentear quem divide essa paixão.</p>
      </section>
      <section className="chap mid L" data-c="0.8333">
        <div className="eyebrow">A empunhadura</div>
        <h2>Os detalhes do cabo.</h2>
        <p className="d">As cores, os materiais e os desenhos acompanham o contorno arredondado da empunhadura. Escolha um time para explorar sua personalização na lâmina e no cabo.</p>
      </section>
      <div id="cut-glint" aria-hidden="true"></div>

      <div id="z">Z 0.00</div>
      <button className="scroll-cue" type="button" hidden>
        Role para explorar
        <svg aria-hidden="true" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round"><path d="M12 3v16m-6-6 6 6 6-6" /></svg>
      </button>
    </>
  )
}
