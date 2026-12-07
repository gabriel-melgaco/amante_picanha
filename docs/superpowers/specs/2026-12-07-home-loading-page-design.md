# Design: Página de loading com o logo na home

Data: 2026-12-07 · Tamanho: mudança pequena

## Intenção e por quê

A home tem uma cena 3D pesada (faca em three.js). Hoje o canvas fica escondido até o modelo carregar, sem nenhuma indicação visual — o usuário vê uma home "vazia". Queremos uma tela de loading com o logo da loja (Amante da Picanha) cobrindo a home até ela estar realmente pronta.

## Metas

- Overlay full-screen com `assets/logo.png` centrado, animação sutil de pulso e texto "Carregando…", no estilo dark do site.
- some quando a cena 3D fica pronta (reuso do estado `ready` existente em `KnifeScene`), com fade de ~300ms.

## Não-metas

- Barra de progresso percentual (a cena não expõe progresso).
- Loader em outras rotas/páginas — só a home.
- Biblioteca nova.

## Abordagens

1. **Escolhida:** `App` mantém `sceneReady`; `KnifeScene` ganha callback `onReady` chamado nos mesmos lugares onde já faz `setReady(true)` (sucesso e erro). Novo `Loader.jsx` + CSS. Cobre sucesso e falha — nunca trava na tela.
2. Descartada: esconder no evento `load` da janela — esconde antes da faca 3D aparecer, buraco visual na home.
3. Descartada: tempo fixo — desconectado do carregamento real.

## Decisões do builder

- Fade via classe CSS + `setTimeout` para desmontar.
- Overlay usa `position:fixed`, `inset:0`, fundo `var(--bg)`, `z-index` acima de tudo; logo com `max-width` para mobile.
