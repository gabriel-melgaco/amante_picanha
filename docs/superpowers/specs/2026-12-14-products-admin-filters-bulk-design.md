# Produtos admin: ordenação, filtros e ações em massa — desenho

**Data:** 2026-12-14
**Base:** `c873dbf` (`develop`)

## Objetivo

Melhorar a página administrativa de Produtos com ordenação por nome, mais
filtros de busca e seleção múltipla para ativar/desativar vários produtos.

## Decisões aprovadas

- Ações em massa: **ativar, desativar e duplicar**. Sem exclusão.
- Duplicação copia apenas o produto pai: nome com “ (cópia)” ao final,
  descrição, categoria e situação. Sem variantes, imagem ou estoque.
- Sem alteração de dados destrutiva: ativar/desativar usam o `PATCH` de
  produto que já existe; duplicar usa o `POST` existente.
- Imagem, variantes, preço, estoque e histórico não são tocados pelas
  ações em massa.

## Proposta

### Ordenação por nome

- Backend: parâmetro `ordering` na listagem de produtos, aceitando apenas
  `name` (padrão, A-Z) e `-name` (Z-A); valor inválido vira erro de campo
  `400`. Ordenar no servidor vale para todas as páginas.
- Frontend: seletor “Nome A-Z / Nome Z-A” na barra de busca.

### Mais filtros

Aproveitar o que a API de listagem já aceita:

- texto (`q`: nome, descrição, SKU ou rótulo da variante);
- categoria (`category`);
- situação (`is_active`: todos/ativos/inativos);
- ordenação (`ordering`).

Botões “Buscar” e “Limpar”. Filtros só são aplicados ao enviar, como a
busca atual; trocar página preserva os filtros aplicados.

### Seleção múltipla e ações em massa

- Checkbox por linha e “selecionar todos desta página” no cabeçalho.
- Barra de ações quando há seleção: `N selecionado(s)`, `Ativar`,
  `Desativar`, `Duplicar selecionados`, `Limpar seleção`.
- Cada ação chama `updateProduct(id, { is_active })` em sequência, com um
  único estado pendente.
- Ao terminar: recarrega a lista, limpa a seleção e mostra um resumo. Se
  algum item falhar, informa quantos foram atualizados e quantos falharam,
  sem afirmar sucesso total.
- Seleção é descartada ao mudar página ou filtros aplicados.
- Linhas continuam editáveis pelo modal existente.

### Duplicar

- Botão `Duplicar` por linha e `Duplicar selecionados` na barra.
- A cópia usa `createProduct` com o nome original acrescido de “ (cópia)”,
  truncando a base para o nome caber em 120 caracteres.
- Se a categoria não estiver disponível, nada é criado e o erro é informado.
- Resposta incerta não é reenviada automaticamente: avisa que a cópia pode
  existir e pede conferência da lista.
- Falha parcial no lote é resumida como cópias criadas × falhas.

## Fora de escopo

Excluir produto, copiar variantes/imagem/estoque, ações em variantes,
edição em massa de nome/categoria, filtros por preço/foto/estoque,
mudanças no catálogo público e no checkout.

## Testes

- Backend em `api/products/tests/`: ordenação A-Z/Z-A em todas as páginas,
  ordenação inválida, filtros combinados e autorização/CSRF preservadas.
- Frontend em `web/src/pages/ManagementProducts.test.jsx` e
  `web/src/api/managementProducts.test.js`: envio de filtros/ordenação,
  limpar, seleção por linha e página, ativar/desativar em massa, duplicar
  por linha e em lote com limite de 120 caracteres, falha parcial, seleção
  limpa após sucesso e após troca de página, e nenhuma alteração de
  variante/imagem/estoque.
- Rodar testes focados, suíte backend de produtos, suíte frontend, lint,
  build, `check` e `makemigrations --check --dry-run` em ambiente isolado.
