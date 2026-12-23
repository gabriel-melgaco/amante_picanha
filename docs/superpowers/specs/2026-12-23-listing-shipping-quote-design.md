# Cotação de frete na página do anúncio — design

## Intenção

Permitir ver uma estimativa de frete na página do anúncio (`/produto/:slug`),
sem criar pedido, reserva de estoque ou pagamento. O checkout continua sendo a
fonte autoritativa: recalcula o frete e confirma o pedido.

## Abordagem escolhida

Opção 1 com fallback por CEP:

- Quem está logado com endereço salvo escolhe um endereço e calcula o frete.
- Quem não está logado ou não tem endereço salvo informa um CEP e calcula o
  frete.
- Toda cotação da página do anúncio é uma **estimativa pública por CEP**;
  nenhum registro de `ShippingQuote` é criado e nenhum dado de endereço é
  enviado ao Melhor Envio além do CEP.

Alternativas descartadas: CEP público sem seletor de endereço (ignorava o
endereço salvo do cliente) e atalho para o checkout (não cotava na página).

## Backend

Novo endpoint público:

```http
POST /api/shipping/quotes/estimate/
Content-Type: application/json
```

Corpo estrito:

```json
{
  "postal_code": "01310100",
  "items": [
    {
      "listing_id": 2,
      "kind": "single",
      "variant_id": 1,
      "quantity": 1,
      "options": [{"option_id": 2, "choice_id": 3}]
    }
  ]
}
```

Resposta `200`:

```json
{
  "estimate": {
    "postal_code": "01310100",
    "subtotal": "189.90",
    "options": [
      {
        "service_id": 1,
        "company_name": "Correios",
        "service_name": "PAC",
        "custom_price": "20.03",
        "custom_delivery_time": 6,
        "total_estimated": "209.93"
      }
    ]
  }
}
```

Regras:

- Não exige autenticação, sessão de cliente, perfil ou endereço salvo.
- Exige CSRF, `application/json`, limite de corpo existente da cotação
  (`SHIPPING_QUOTE_API_MAX_BODY_BYTES`) e rate limit por IP (reutiliza o limite
  de IP da cotação, com prefixo próprio de contador).
- Valida CEP com 8 dígitos, itens/opções/quantidades e limites usando as mesmas
  regras da cotação atual.
- Reutiliza o núcleo de preço, empacotamento, disponibilidade de estoque e
  limite comercial, origem, caixas, serviços habilitados, chamada ao Melhor
  Envio e parser de resposta da cotação atual. O cálculo de contrato da
  cotação autenticada permanece inalterado.
- Não persiste `ShippingQuote`, `ShippingQuoteOption` nem endereço; não expõe
  token, segredo ou dado pessoal. Erros usam os códigos e mensagens
  sanitizados já existentes (`shipping_quote_no_options`,
  `shipping_quote_packing_unavailable`, `melhor_envio_*`, validação etc.).
- Se o CEP for inválido, retorna `400 validation_error` no campo
  `postal_code`. O CEP é normalizado no frontend para 8 dígitos.
- A rota nova fica em `/api/shipping/quotes/estimate/`; a cotação autenticada
  `POST/GET /api/shipping/quotes/` continua com o mesmo contrato.

## Frontend

Na página do anúncio, abaixo dos dados de compra (e somente quando o anúncio
não está bloqueado nem sem perfil físico), adicionar a seção **Calcular
frete**:

- Se o usuário está autenticado e possui endereços salvos: select de endereço
  (primeiro endereço selecionado por padrão) + botão **Calcular frete**.
- Caso contrário (anônimo, sem endereço salvo ou falha ao carregar endereços):
  campo de CEP + botão **Calcular frete**.
- Ao calcular, valida as opções obrigatórias do anúncio com a mesma regra do
  botão de carrinho e envia o item selecionado (variante/opções/quantidade)
  para `estimate`.
- Resultado exibe as opções retornadas (transportadora — serviço, valor e
  prazo estimado) e o aviso de que o frete será recalculado no checkout.
  Nenhuma opção é vinculada ao pedido nesta tela.
- Trocar variante, quantidade, opções do anúncio, endereço ou CEP invalida a
  estimativa exibida e ignora respostas antigas em voo.
- Estados de carregando, erro, vazio e sucesso são acessíveis (`role=status`,
  `role=alert`, `aria-live`). Mensagens de erro de frete são as mesmas do
  checkout.
- Se o anúncio estiver pausado/encerrado/sem medidas, a seção não é exibida
  (permanece o status atual de indisponibilidade).
- Novo cliente estrito em `web/src/api/shippingQuotes.js` para validar a
  resposta de `estimate`; nenhum dado de cartão/pedido é alterado.

## Fora de escopo

- Criar pedido, reserva de estoque, pagamento ou alterar o carrinho a partir
  da página do anúncio.
- Buscar endereço completo a partir do CEP (o cálculo usa apenas o CEP).
- Alterar o contrato de `POST/GET /api/shipping/quotes/` ou o checkout.
- Preencher automaticamente perfis físicos ausentes de anúncios/kits.

## Verificação

- Testes backend: endpoint público sem autenticação, CSRF, corpo/limite,
  validação de CEP/itens, disponibilidade e reservas, origem/caixas/serviços,
  erros sanitizados, rate limit, ausência de persistência de quote/endereço e
  contrato da resposta.
- Testes frontend: modo endereço salvo, modo CEP anônimo/sem endereço, botão
  desabilitado durante cálculo, erro/retry, invalidação por mudança de
  variante/quantidade/opções/endereço/CEP, respostas obsoletas e telas
  bloqueadas/sem perfil físico.
- Rodar suítes completas de backend e frontend, `build`, `lint`, `check`,
  `makemigrations --check --dry-run`, `docker compose config`, `git diff
  --check` e validar no servidor após deploy.
