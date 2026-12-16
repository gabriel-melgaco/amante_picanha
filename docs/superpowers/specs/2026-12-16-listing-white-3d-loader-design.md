# Anúncios brancos com 3D e carregamento de imagens — desenho

**Data:** 2026-12-16
**Base:** `868ab7e` (`develop`)

## Objetivo

Dar destaque visual aos anúncios da vitrine sem alterar o catálogo legado:
o card do anúncio fica branco, com profundidade 3D e imagem elevada; a página
de detalhe usa a mesma linguagem em painéis brancos flutuantes. As imagens da
página principal ganham um placeholder shimmer durante o carregamento e caem
para “Sem foto” em erro.

## Abordagem escolhida

1. **Cartões/painéis “papel” brancos no fundo escuro compartilhado
   (escolhida).** Aplicado apenas a anúncios (`card--listing`) e aos painéis
   `.listing-media` / `.listing-info`. O shell, o header, o catálogo legado e
   o carrinho continuam escuros.
   - Card: superfície branca em gradiente suave, texto escuro, bordas
     arredondadas, sombra em camadas (espessura + projeção), imagem com
     perspectiva leve, `translateY` negativo e `drop-shadow`; no hover em
     ponteiro fino há elevação/inclinação sutil, desativada com
     `prefers-reduced-motion`.
   - Detalhe: `.listing-media` e `.listing-info` viram painéis brancos com
     sombra em camadas e imagem com profundidade; textos, botões, preço,
     status e campos são reestilizados para contraste em fundo claro.
   - Carregamento: `ProductCard` ganha estado por URL (`loadedSrc`/`failedSrc`,
     sem efeito síncrono). Enquanto carrega, mostra um shimmer no quadrado da
     imagem (`card-media__loading`); ao carregar, some; ao falhar, mostra o
     fallback `Sem foto`.
2. Descartada: modo claro completo — alteraria o shell e o contraste global.
3. Descartada: 3D estático empilhado — menos alinhado ao destaque pedido.

## Escopo

- `ProductCard.jsx`: classe `card--listing` para anúncios, wrapper
  `.card-media`, estado `loadedSrc`/`failedSrc`, shimmer e fallback.
- `styles.css`: estilos do card/listagem brancos com 3D, contraste e
  responsividade; loader shimmer reutilizando `product-thumb-shimmer`; ajuste
  de padding do carrossel se necessário para não cortar o destaque.
- Testes frontend: cobrir classe de anúncio, shimmer → loaded, erro → `Sem
  foto`, e regras CSS/contraste/detalhe.
- Validação de navegador: desktop e mobile 360/390/412, sem overflow
  horizontal, loader visível e removido ao carregar, troca de variante e sem
  erros de console.

## Fora de escopo

API, modelos, dados, preços, regras de publicação, carrinho, checkout,
catálogo legado (mantém visual escuro), header/nav e backend.

## Restrições

- Preservar os contratos e testes existentes de catálogo e detalhe.
- Não usar overflow global escondendo defeito; imagens continuam contidas.
- Fallback de imagem ausente/erro não quebra a grade.
- Acessibilidade: contraste legível nos painéis claros, foco visível,
  `prefers-reduced-motion` respeitado, loader decorativo (`aria-hidden`).

## Testes / aceite

- `npm test -- --run src/components/ListingCatalog.test.jsx`
- `npm test -- --run src/pages/ListingDetail.test.jsx`
- `npm test`, `npm run lint`, `npm run build`, `git diff --check`
- Navegador: card branco 3D, página de detalhe branca 3D, shimmer some ao
  carregar, fallback em erro, sem scroll horizontal em desktop/360/390/412 e
  console limpo no fluxo catálogo → detalhe → variante → catálogo.
