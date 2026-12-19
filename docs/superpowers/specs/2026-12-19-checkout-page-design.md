# Página de checkout e carrinho de anúncios reais — design

Data: 2026-12-19
Base: `develop` em `381603d`

## Intent

Dar ao comprador uma página de checkout única em `/checkout`, evoluída a
partir do pré-checkout existente, que mostra itens reais do carrinho, dados
do comprador, endereço escolhido, revisão validada pelo servidor e os
blocos de frete e pagamento como “em breve”. Nesta fase nada é gravado,
cobrado, reservado ou enviado a Melhor Envio ou Mercado Pago; “Finalizar
compra” fica desabilitado com aviso explícito.

O pré-checkout atual já resolve login, dados do comprador, endereço e
revisão, mas o carrinho só aceita itens de demonstração: anúncios
individuais (com variante) e kits não podem ser adicionados. Para o
checkout mostrar produtos reais, esta fase também torna anúncios e kits
adicionáveis ao carrinho e resolve preço, disponibilidade e limites a
partir dos endpoints públicos existentes.

As integrações de frete (Melhor Envio) e pagamento (Mercado Pago) vêm
depois, junto com pedido, snapshot comercial e validação autoritativa de
estoque no servidor.

## Goals

- Adicionar ao carrinho anúncios individuais (variante selecionada) e kits
  publicados, usando somente referências (slug, variante, quantidade).
- Exibir no diálogo do carrinho e no checkout os itens reais com nome,
  variante/detalhe, preço unitário, quantidade, subtotal e motivos de
  indisponibilidade.
- Renomear o fluxo `/pre-checkout` para `/checkout`, mantendo redirect de
  `/pre-checkout` e todo o comportamento atual de identificação, dados,
  endereço, revisão, retomada após login e invalidação.
- Mostrar na revisão do checkout os itens atuais, o subtotal ilustrativo,
  os blocos “Frete” (Melhor Envio) e “Pagamento” (Mercado Pago) marcados
  como “em breve”.
- Manter “Finalizar compra” desabilitado, com aviso de que nenhum pedido
  foi criado nem cobrado.
- Preservar o carrinho de demonstração (`VITE_USE_MOCKS=true`) e a regra
  de itens legados: slugs antigos nunca são reinterpretados como anúncios.

## Non-goals

- Integração com Melhor Envio, Mercado Pago ou qualquer API externa.
- Modelo de pedido, reserva de estoque, baixa de estoque, snapshot de preço,
  histórico de pedidos ou administração de pedidos.
- Cálculo de frete, escolha de frete, CEP de entrega, retirada ou prazo.
- Preferência/checkout/pagamento Mercado Pago, Pix, cartão ou boleto.
- Endpoint de cotação/validação de carrinho no backend ou alteração do
  contrato público de anúncios.
- Guardar no carrinho opções do anúncio (`single_choice`/`free_text`); elas
  continuam informativas na página do anúncio.
- Checkout anônimo, cupom, múltiplos endereços de entrega ou edição do
  layout em duas colunas.
- Renomear o endpoint `POST /api/clients/pre-checkout/review/`.

## Anti-goals

- Tratar disponibilidade do catálogo público como reserva de estoque.
- Criar pedido, cobrança, preferência de pagamento ou mensagem de sucesso
  de compra nesta fase.
- Migrar, apagar ou reinterpretar itens do carrinho legado
  (`amante-da-picanha.cart.v1`).
- Guardar PII, texto de opções, preços ou nomes no `localStorage`; o
  carrinho real guarda somente referências e quantidades.
- Expor estoque interno ou novos campos no backend.
- Fazer o botão “Finalizar compra” disparar rede ou parecer habilitado.
- Quebrar o retorno pós-login para `/account` quando não há intenção de
  checkout, nem o fluxo `connect` do Google.

## Constraints

- Código e comentários em inglês; interface em português.
- Somente frontend (`web/`): sem migrations, sem dependências novas, sem
  alteração de backend, `.env` ou deploy.
- Preço e disponibilidade vêm de `GET /api/listings/<slug>/` (detalhe
  público) e do endpoint de revisão existente; o checkout não envia itens
  ao backend.
- Revisão de dados continua sendo só de perfil e endereço; não autoriza
  compra.
- Sem PII em URL, storage, logs ou analytics.
- Alvos de toque mínimos de 44 px, foco visível, mensagens com
  `role="status"`/`role="alert"`, sem mudar o layout em duas colunas.

## Approaches considered

### A. Evoluir o pré-checkout existente para checkout (escolhida)

Renomear rota, página e intenção para `/checkout`, reaproveitar todos os
componentes e regras de conta/endereço/revisão e acrescentar o resumo do
pedido com itens reais, blocos de frete/pagamento “em breve” e
“Finalizar compra” desabilitado. Inclui tornar anúncios e kits adicionáveis
ao carrinho em chave própria.

Trade-off: mexe no carrinho, no detalhe do anúncio e na página existente,
mas reaproveita a lógica delicada de sessão, escrita incerta e revisão e
mantém um fluxo só.

### B. Manter o pré-checkout e criar `/checkout` depois dele

Rejeitada: a seleção de endereço vive só em memória; entre duas páginas
seria preciso revalidar ou duplicar estado, e ficariam dois lugares
parecidos para editar dados e endereço.

### C. Checkout em duas colunas com resumo fixo lateral

Rejeitada nesta fase: reescreve o layout atual e boa parte dos testes de
fluxo, aumentando o risco de regressão sem ganho funcional enquanto frete e
pagamento ainda são placeholders.

## Backend

Nenhuma alteração. O checkout usa:

- `GET /api/listings/` (catálogo já carregado por `useProducts`).
- `GET /api/listings/<slug>/` via `fetchPublicListing` para resolver cada
  anúncio presente no carrinho.
- `POST /api/clients/pre-checkout/review/` inalterado, somente com
  `{"address_id": ...}`.

Limitação conhecida desta fase: o detalhe público expõe `available`,
`sold_out`, `purchase_limit` e avisos (`paused`, `ended`, `unavailable`),
mas não a quantidade em estoque. O carrinho valida apenas o que é público;
validação autoritativa de quantidade e preço fica para a fase de pedido.

## Frontend

### Rotas, intenção e retomada

- `App.jsx`: rota `/checkout` renderiza `Checkout`; `/pre-checkout`
  redireciona (`replace`) para `/checkout`, preservando `location.state`.
- Renomear `web/src/pages/PreCheckout.jsx` para `Checkout.jsx` e o teste para
  `Checkout.test.jsx`.
- Renomear `web/src/lib/precheckoutIntent.js` para `checkoutIntent.js`:
  `CHECKOUT_PATH = '/checkout'`,
  `CHECKOUT_INTENT_KEY = 'amante-da-picanha.checkout-intent.v1'`, valor
  fixo `checkout`, fallback `location.state.checkout === true`. Atualizar
  todas as páginas de autenticação, `GoogleReturn`, `AuthContext` e testes.
  Sem intenção, login/cadastro/verificação/recuperação/Google continuam
  indo para `/account`; `connect` não muda.
- `CartDialog` navega para `/checkout`.
- Renomear as classes CSS `precheckout-*` para `checkout-*` de forma
  mecânica; blocos novos usam `checkout-*`.

### Carrinho de anúncios reais

#### Armazenamento

- Nova chave `CART_LISTINGS_KEY = 'amante-da-picanha.cart.listings.v1'`
  (exportada em `cart.js`) com array de referências:
  - `{ kind: 'single', slug, variantId, quantity }`
  - `{ kind: 'kit', slug, quantity }`
- Parser descarta entradas malformadas (kind desconhecido, slug vazio ou
  longo demais, `variantId` não inteiro positivo em single, `variantId`
  presente em kit, quantidade não inteira segura ou menor que 1) e fica
  com a última entrada válida por identidade. Nunca lê, apaga ou migra
  `amante-da-picanha.cart.v1`.
- Identidade da linha: `single:<slug>:<variantId>` ou `kit:<slug>`.
- Chave legada, modo mock e itens “de um catálogo anterior” continuam
  exatamente como hoje; itens legados seguem bloqueando o avanço.

#### Resolução e validação

A resolução vive no `CartProvider` (um único fetch por slug, sem duplicar
requisições entre diálogo e checkout):

- Para cada slug distinto presente nas linhas, chama `fetchPublicListing`
  com `AbortController`; descarta respostas obsoletas; guarda em memória o
  resultado de sucesso e `not_found`; erros transitórios (`network`,
  `unavailable`, `invalid_response`) viram estado de erro com
  `retryListingItems()` sem apagar o carrinho.
- `listingStatus`: `idle` (sem linhas), `loading`, `error` ou `ready`.
- `listingItems`: referências persistidas (usadas para contagem/limite no
  detalhe do anúncio).
- `listingLines` (quando resolvido): `{ key, kind, slug, variantId,
  quantity, status: 'ok'|'unavailable', reason, name, detail, unitPrice,
  unitTotalCents, purchaseLimit }`.
  - Single: `name` = nome do produto, `detail` = rótulo da variante,
    `unitPrice` = `variant.effective_price`, `purchaseLimit` =
    `variant.purchase_limit`.
  - Kit: `name` = título do kit, `detail` = `N itens` (componentes fixos;
    vazio se não houver itens), `unitPrice` = `listing.price_from`, sem
    limite de compra.
  - Metadados ausentes ou parciais: `name` cai para o `slug` guardado
    quando o anúncio não foi encontrado ou o tipo diverge; `detail` fica
    vazio quando a variante não existe; `unitPrice`, `unitTotalCents` e
    `purchaseLimit` são `null` quando desconhecidos. Preço/linha só são
    exibidos quando `unitPrice` existe (inclusive em linhas indisponíveis
    por aviso, esgotado ou limite excedido); `unitTotalCents` =
    `priceCents(unitPrice) * quantity` quando conhecido.
  - Motivos de indisponibilidade, verificados nesta ordem, com mensagens
    fixas na interface: `not_found` (“Anúncio não encontrado.”), `notice`
    (`paused`: “Anúncio pausado.”; `ended`: “Anúncio encerrado.”;
    `unavailable`: “Anúncio indisponível.”), `sold_out` (“Esgotado.”),
    tipo divergente ou variante ausente (`variant_missing`: “Variante
    indisponível.”), preço ausente (`price_unavailable`: “Preço
    indisponível.”), quantidade acima de `purchase_limit`
    (`limit_exceeded`: “Quantidade acima do limite de N unidade(s).”).
- `addListing({ kind, slug, variantId })` incrementa 1 na linha existente ou
  cria a linha; `changeListing(key, delta)` soma/remove (apaga em 0);
  `removeListing(key)`.
- `units` soma itens legados/mock e quantidades reais; `subtotalCents` soma
  o subtotal mock atual com `unitTotalCents` das linhas `ok`. Linha
  indisponível não entra no subtotal, mas continua visível com o motivo.

#### Adicionar ao carrinho no detalhe do anúncio

O botão “Adicionar ao carrinho” está sempre presente no detalhe (single e
kit), logo abaixo do preço/status, e fica desabilitado quando a compra não
é possível; nunca some do DOM. Trocar de variante limpa o aviso
“Adicionado ao carrinho.”.

- Single: habilitado somente quando não há `notice`, o anúncio não está
  esgotado, a variante selecionada existe, está disponível (`available` e
  `!sold_out`) e tem preço; adiciona 1 unidade da variante selecionada.
- Kit: habilitado somente quando não há `notice`, não está esgotado e há
  `price_from`.
- Desabilitado por `purchase_limit` atingido no carrinho (single): o texto
  do limite fica em parágrafo auxiliar separado ligado por
  `aria-describedby`, fora do nome acessível do botão; o rótulo continua
  “Adicionar ao carrinho”. Caso contrário, o motivo visível é o status já
  exibido (avisos/“Esgotado”/“Indisponível”).
- Após adicionar, mostrar `role="status"` “Adicionado ao carrinho.” com
  botão “Abrir carrinho” (`showModal` no diálogo existente).
- Remover os textos “Compra online ainda não disponível para este anúncio.”
  e “... para este kit.”; manter avisos de pausado/encerrado/indisponível,
  esgotado e opções informativas sem gravá-las.

#### Diálogo do carrinho

- `status` do catálogo ou `listingStatus` em `loading` mostram “Carregando
  detalhes do carrinho…”; erro de catálogo ou de resolução mostra a
  mensagem segura existente e “Tentar de novo” (repete as leituras).
- Lista linhas mock (modo demo) e linhas reais resolvidas: nome (com
  fallback para o slug), detalhe quando não vazio, preço unitário e total
  da linha quando conhecidos, controles −/+/Remover. Linha sem preço omite
  os valores.
- Linha single no limite desabilita “+”; linha indisponível mostra o motivo
  em `role="alert"`, desabilita “+” e permite apenas diminuir/remover.
- Itens legados continuam na seção própria, sem poda automática.
- “Continuar compra” só habilita com catálogo carregado, resolução `ready`
  (ou sem linhas reais), pelo menos um item válido, nenhum item legado e
  nenhuma linha indisponível; navega para `/checkout`.
- Manter o gerenciamento de foco atual ao alterar/remover linhas.

### Página de checkout

- `ClientPageLayout`: título “Checkout”, introdução “Confira os dados e os
  itens antes de finalizar. Frete e pagamento estarão disponíveis em
  breve.”; etapas `Carrinho · Identificação · Dados · Endereço · Revisão`
  com `aria-label="Etapas do checkout"`.
- Portões de estado, antes de qualquer login/formulário:
  - catálogo carregando/erro: como hoje, com “Tentar de novo”;
  - itens legados (`cart.blocked`): como hoje;
  - carrinho vazio (sem mock e sem linhas reais): mensagem atual;
  - linhas reais carregando: “Carregando itens do carrinho…”;
  - erro transitório de resolução: alerta seguro + “Tentar de novo” chamando
    `retryListingItems` (sem apagar o carrinho);
  - alguma linha indisponível: seção “Itens indisponíveis no carrinho”
    listando nome (com fallback para o slug) + motivo, sem preços, com
    “Abrir carrinho” e link ao catálogo, sem formulário nem revisão.
- Demais estados (anônimo, verificação de e-mail, perfil ausente/completo,
  edição de perfil, endereço, seleção, revisão 200/4xx/5xx, escrita incerta,
  eventos globais, troca de sessão, foco) permanecem iguais ao
  pré-checkout. A revisão (`Revisar dados`) só habilita quando o carrinho
  real está resolvido e sem itens indisponíveis.
- `cartKey` de invalidação passa a incluir identidade e quantidade das
  linhas reais, além das entradas mock.
- Na revisão (`Dados revisados`), mostrar:
  - comprador e endereço escolhido (como hoje);
  - “Itens do carrinho”: para cada item, `nome — detalhe` à esquerda e
    `quantidade × preço unitário` à direita; junto com os itens mock, se
    houver; abaixo, “Subtotal ilustrativo” de `cart.subtotalCents`;
  - seção “Frete”: “Em breve: o cálculo do frete será feito pelo Melhor
    Envio.”;
  - seção “Pagamento”: “Em breve: o pagamento será processado pelo Mercado
    Pago.”;
  - botão “Finalizar compra” `disabled`, ligado por `aria-describedby` ao
    aviso “Frete e pagamento ainda não estão disponíveis. Nenhum pedido foi
    criado nem cobrado.”.
- Manter “Editar dados”, “Editar endereço” e “Voltar ao carrinho”; nenhum
  botão novo chama rede.

### Estrutura visível da revisão

```
Dados revisados
Comprador: ...            Endereço escolhido: ...

Itens do carrinho
Faca Exemplo — 9 polegadas        1 × R$ 299,90   R$ 299,90
Kit Churrasco — 2 itens            2 × R$ 199,90   R$ 399,80
Subtotal ilustrativo                               R$ 699,70

Frete
Em breve: o cálculo do frete será feito pelo Melhor Envio.

Pagamento
Em breve: o pagamento será processado pelo Mercado Pago.

[Finalizar compra] (desabilitado)
Frete e pagamento ainda não estão disponíveis. Nenhum pedido foi criado nem cobrado.

[Editar dados] [Editar endereço] [Voltar ao carrinho]
```

## Testes frontend

- `cart.test.js`: parse/serialize da nova chave; entradas inválidas e
  duplicadas; chave legada intacta.
- `CartContext.test.jsx`: adicionar/alterar/remover linhas reais; persistência
  e `units`/`subtotalCents`; um fetch por slug; aborto/resposta obsoleta;
  cache de sucesso e `not_found`; retry de erro transitório; regras de
  indisponibilidade (aviso, esgotado, variante ausente, limite excedido,
  preço ausente); comportamento mock inalterado.
- `CartDialog.test.jsx`: linhas single/kit, preço e controles, limite,
  indisponibilidade, loading/erro/retry, “Continuar compra” bloqueado e
  habilitado, navegação `/checkout`, legado preservado, modo mock.
- `ListingDetail.test.jsx`: adicionar variante selecionada, limite
  atingido (botão presente e desabilitado, texto auxiliar fora do nome
  acessível), avisos/esgotado/indisponível com botão desabilitado,
  adicionar kit, aviso “Adicionado ao carrinho.”, textos antigos
  removidos, opções inalteradas.
- `StorefrontKit.test.jsx`: kit adicionável ao carrinho em vez de “sem
  compra”, contagem no cabeçalho e chegada ao checkout.
- `Checkout.test.jsx` (migrado de `PreCheckout.test.jsx`): todos os cenários
  atuais em `/checkout`; itens reais e subtotal na revisão; blocos de frete
  e pagamento; “Finalizar compra” desabilitado sem nenhuma nova requisição;
  estados de carrinho (carregando, erro/retry, vazio, indisponível);
  invalidação por quantidade real; redirect de `/pre-checkout`.
- `checkoutIntent.test.js` e testes de login/cadastro/verificação/reset/
  Google: destino `/checkout` somente com intenção; sem intenção `/account`;
  destino hostil ignorado; `connect` inalterado.

## Verificação operacional

- `cd web && npm test`, `npm run lint`, `npm run build`.
- Sem diff em `api/`; não há teste backend novo nesta fase.
- Conferir que nenhum fluxo grava pedido, chama Melhor Envio/Mercado Pago
  ou envia itens ao backend, e que storage/URL não contêm PII.

## Calls made

- A intenção e a rota são renomeadas para checkout; `/pre-checkout`
  redireciona preservando estado para não quebrar links antigos.
- O carrinho real fica em chave separada da legada, guardando só
  referências; a chave antiga continua intacta e bloqueando avanço.
- A resolução de preço/disponibilidade fica no `CartProvider` com um fetch
  por slug, evitando divergência entre diálogo e checkout.
- Kits não têm limite de quantidade modelado no carrinho nesta fase; a
  validação pública de `sold_out`/aviso é a única disponível sem backend.
- Opções do anúncio não são guardadas no carrinho; continuam informativas.
- Os nomes de classes CSS existentes são renomeados de `precheckout-*` para
  `checkout-*` porque a página passa a ser o checkout.
- O endpoint de revisão mantém o nome `pre-checkout/review`; a página envia
  somente `address_id` e a revisão continua conferindo perfil e endereço.
- Linhas indisponíveis bloqueiam o formulário de checkout e a revisão; o
  comprador precisa corrigir o carrinho antes de continuar.
- O subtotal ilustrativo soma apenas itens válidos (mock + linhas `ok`).
- “Finalizar compra” fica sempre desabilitado nesta fase, sem handler.
- O botão “Adicionar ao carrinho” fica sempre presente no detalhe e só
  alterna habilitado/desabilitado; o texto do limite é auxiliar e não
  entra no nome acessível.
- Linhas reais indisponíveis usam fallback de nome para o slug e exibem
  preço/linha apenas quando conhecidos; no checkout, a seção de itens
  indisponíveis mostra só nome e motivo, sem preços, e não soma esses
  itens no subtotal.
