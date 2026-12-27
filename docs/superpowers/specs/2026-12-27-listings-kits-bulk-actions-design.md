# Anúncios e kits admin: ações em massa e ícones nas abas — desenho

**Data:** 2026-12-27
**Base:** `44a930f` (`develop`)

## Objetivo

Permitir selecionar vários anúncios na página administrativa de Anúncios,
tanto na aba de anúncios individuais quanto na de kits, e aplicar ações em
lote. Também deixar as abas de tipo mais atrativas com ícones.

## Decisões aprovadas

- Ações em massa: **Publicar, Pausar, Retomar, Publicar novamente e
  Encerrar**. Sem exclusão em massa.
- Ícones nas abas de tipo: etiqueta para **Anúncios individuais** e caixa
  para **Kits**, em SVG inline no mesmo traço dos ícones do admin.
- Nenhum endpoint novo e nenhuma mudança no backend: as ações em lote
  reutilizam os endpoints de ação já existentes por item, com um
  `operation_id` novo para cada item.

## Proposta

### Seleção e ações em massa

- Checkbox por linha e "Selecionar todos desta página" no topo de cada
  tabela; seleção vale somente para os itens da página atual.
- Barra de ações quando há seleção: contagem de selecionados, botões das
  cinco ações e "Limpar seleção", reaproveitando o padrão visual da página
  de Produtos.
- Elegibilidade por situação (igual às ações do editor):
  - Publicar: rascunho.
  - Pausar: agendado ou publicado.
  - Retomar: pausado.
  - Publicar novamente: encerrado.
  - Encerrar: agendado, publicado ou pausado.
- Uma ação só é habilitada quando há ao menos um item selecionado
  elegível. Itens selecionados fora da situação exigida são ignorados e
  contados no resumo.
- Cada ação elegível chama o endpoint individual em sequência, com um único
  estado pendente. Ao terminar, recarrega a lista, limpa a seleção e mostra
  um resumo de sucesso/falha/ignorados. Se algum item falhar, o resumo
  informa quantos foram alterados e quantos falharam, sem afirmar sucesso
  total e pedindo para conferir a lista antes de tentar de novo.
- Resposta incerta não é reenviada automaticamente e conta como falha.
- Seleção é descartada ao mudar página, busca, aba de situação, tipo de
  anúncio ou após qualquer ação em lote.
- Ações em massa ficam desabilitadas enquanto houver editor aberto ou
  operação pendente de verificação para o administrador, como já ocorre
  com a edição.

### Ícones das abas

- As abas de tipo passam a exibir um ícone SVG inline `aria-hidden`
  à esquerda do texto, mantendo o nome acessível atual dos botões.
- O botão fica em linha com o ícone e o ícone selecionado usa a cor de
  destaque, sem mudar o comportamento de troca de aba.

## Fora de escopo

- Excluir anúncios ou kits em massa.
- Selecionar itens de outras páginas ou de todo o filtro.
- Ações em massa no catálogo público, no checkout ou em outras abas do
  admin.
- Mudanças no backend, em endpoints ou em regras de transição.

## Testes

- Frontend em `web/src/pages/ManagementListings.test.jsx`: seleção por
  linha e página, ação em massa apenas nos elegíveis, resumo de sucesso e
  de falha parcial, chamada com `operation_id` novo por item, seleção
  limpa após ação/troca de página/filtro, bloqueio com operação pendente
  ou editor aberto e nenhuma chamada quando não há elegível.
- Frontend em `web/src/pages/KitManagement.test.jsx`: mesmos fluxos para
  kits.
- Frontend em `web/src/pages/ManagementListings.test.jsx` ou
  `ManagementListingsKits.test.jsx`: ícones `aria-hidden` nas duas abas
  de tipo, nomes acessíveis preservados e troca entre anúncios e kits.
- Testes unitários da regra de elegibilidade e do resumo em
  `web/src/lib/listingBulkActions.test.js`.
- Rodar suíte web completa, lint e build em ambiente isolado; backend não
  é alterado, então basta conferir que nenhum arquivo Python mudou.
