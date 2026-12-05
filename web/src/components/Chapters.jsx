export default function Chapters() {
  return (
    <>
      <section className="chap B" data-c="0">
        <div className="eyebrow">Amante da Picanha</div>
        <h1>Facas para<br />churrasco e acessórios</h1>
      </section>
      <section className="chap mid L" data-c="0.1667">
        <div className="eyebrow">O corte</div>
        <h2>O fio da lâmina.</h2>
        <p className="d">Do calcanhar, junto ao cabo, até a ponta, o fio desenha uma curva suave. Na aproximação, a faixa polida junto ao gume reflete a luz e destaca a linha de corte sobre a face texturizada da lâmina.</p>
      </section>
      <section className="chap mid R" data-c="0.5">
        <div className="eyebrow">O perfil</div>
        <h2>O dorso da faca.</h2>
        <p className="d">Vista de lado, a lâmina é larga junto ao cabo e se estreita em direção à ponta. Pequenos recortes marcam o dorso perto da empunhadura. Logo abaixo deles aparece a gravação da Amante da Picanha.</p>
      </section>
      <section className="chap mid L" data-c="0.8333">
        <div className="eyebrow">A empunhadura</div>
        <h2>Os detalhes do cabo.</h2>
        <p className="d">Os veios castanhos da primeira parte do cabo contrastam com a peça clara na extremidade. Entre as duas, uma faixa escura com detalhes em tom de cobre acompanha o contorno arredondado da empunhadura.</p>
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
