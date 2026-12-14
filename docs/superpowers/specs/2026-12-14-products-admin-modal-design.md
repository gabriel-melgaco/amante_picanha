# Produtos: modal com abas e foto na listagem — desenho

**Data:** 2026-12-14
**Base:** `2e95ff4` (`develop`)

## Objetivo

Reduzir a confusão da página administrativa de produtos: a listagem fica
limpa e toda edição/criação e o trabalho com variantes acontecem em um modal.
Cada produto na listagem passa a mostrar a foto principal à esquerda.

## Abordagens consideradas

1. **Modal único com abas “Produto” e “Variantes” (escolhida).**
   “Editar” abre o modal na aba Produto; “Variantes” abre o mesmo modal na
   aba Variantes. Mantém a página curta e separa bem as tarefas.
2. Modal único empilhado, com produto, foto e variantes na mesma rolagem.
   Mais simples, mas fica longo com muitas variantes.
3. Dois modais separados (produto e variantes). Cada um fica curto, mas exige
   alternar entre dois modais e duplica o cabeçalho/estado.

## Escopo

- Listagem: foto principal do produto (`product.image.url`) em miniatura à
  esquerda de nome/descrição; fallback “Sem imagem” quando `image` é `null`.
  A imagem é decorativa na linha (`alt=""`), pois o nome vem ao lado.
- Modal:
  - “Novo produto” abre na aba Produto com o formulário atual; sem abas de
    variantes para produto ainda não salvo.
  - “Editar” abre na aba Produto com o formulário atual e, para produto
    existente, o upload/consulta da imagem principal.
  - “Variantes” abre o mesmo modal na aba Variantes, carregando o detalhe do
    produto e renderizando o `ProductVariants` existente.
  - Trocar de aba preserva o rascunho do formulário de produto enquanto o
    modal estiver aberto.
  - Fechar por botão, Escape ou clique fora; bloqueado enquanto o formulário
    de produto estiver salvando. Modais aninhados (estoque) continuam tendo
    prioridade no Escape e no foco.
  - Alertas de operações feitas no modal aparecem dentro do modal; ao fechar
    após salvar produto, a mensagem de sucesso fica visível na página.
- A página deixa de renderizar formulário de produto e detalhe/variantes
  inline; permanecem apenas toolbar, busca, alerta, tabela e paginação.

## Fora de escopo

API, migrations, regras de preço/estoque/imagem, recuperação de operações
incertas, catálogo público, checkout e backend.

## Restrições

- Reutilizar `ProductImageField`, `ProductVariants`, `StockMovementDialog`,
  `FormField`, `AuthAlert` e os fluxos existentes de token/epoch/recuperação.
- Não perder rascunhos, respostas atrasadas, erros por variante nem a
  recuperação de imagem/estoque já cobertas por testes.
- Manter acessibilidade: `role="dialog"`, `aria-modal`, `aria-labelledby`,
  abas com `role="tablist"/"tab"/"tabpanel"`, foco inicial e retorno de foco.

## Testes

Atualizar `ManagementProducts.test.jsx` para o novo fluxo (abrir modal,
trocar abas, fechar por botão/Escape/backdrop, imagem na listagem e fallback,
criação/edição preservando variantes/imagem/estoque e respostas atrasadas).
Rodar suíte frontend, lint e build. Backend não muda.
