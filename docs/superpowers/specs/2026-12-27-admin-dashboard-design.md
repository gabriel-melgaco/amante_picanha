# Visão geral administrativa: dashboard operacional e audiência

**Data:** 2026-12-27
**Escopo:** `/management` (Visão geral), leitura administrativa e coleta de
audiência do site público. Não altera preço, checkout, pagamentos, histórico
de pedidos, cálculo de frete, cookies/consentimento ou relatórios contábeis.

## Ambiente e origem

- `SITE_ENVIRONMENT` explícito (`sandbox` por padrão, ou `production`), nunca
  derivado de `DEBUG`.
- Em `sandbox`, o painel exibe o selo **Dados de teste (sandbox)** e considera
  elegíveis os pedidos pagos com tentativa `approved` em `sandbox`.
- Em `production`, só entra no faturamento pedido `status=paid` com tentativa
  `approved` em `production`, `payment_review_required=false` e sem
  `PaymentIncident` aberto. Pedidos sem origem comprovada aparecem em
  **pendentes de classificação**; pedidos em revisão/inconsistência aparecem em
  **revisão financeira**. Nenhum dos dois entra na receita.
- Um pedido é contado uma única vez, mesmo com várias tentativas de pagamento.
  `PaymentAttempt.total_amount` nunca é somado a `Order.total`.

## Indicadores

Período: `today`, `7d` (7 dias incluindo hoje), `30d` (30 dias incluindo hoje)
ou `custom` (datas inclusivas, máximo 180 dias), sempre no dia civil de
`America/Sao_Paulo`. A resposta informa período, fuso, `generated_at`,
ambiente e `financial_scope="commercial_revenue"`.

- **Visitas:** número de sessões de navegação públicas iniciadas no período.
  Uma nova visita só é contada após 30 minutos (configurável) sem atividade do
  mesmo visitante.
- **Visitantes únicos diários estimados (soma dos dias):** soma de uma
  estimativa diária por dia civil. Não representa pessoas únicas no período;
  cada dia usa HMAC rotativo sem cookie/persistência de identidade.
- **Pedidos pagos:** pedidos elegíveis confirmados por `paid_at` no período
  (uma vez por pedido).
- **Valor vendido:** soma de `Order.total` desses pedidos.
- **Ticket médio:** valor vendido ÷ pedidos pagos (0,00 sem pedidos).
- **Subtotal dos produtos / Frete contratado:** somas informativas de
  `Order.subtotal` e `Order.shipping_amount` dos mesmos pedidos; não são
  somadas novamente ao total.
- **Pedidos aguardando ação/envio:** pedidos pagos elegíveis cujo progresso de
  envio persistido ainda não está em `posted` nem `delivered`.
- **Pedidos por situação:** contagem por `created_at` no período, com status
  efetivo (`awaiting_payment`, `paid`, `cancelled`, `expired`), separada da
  receita.
- **Pendentes de classificação / revisão financeira:** contagem e total de
  pedidos pagos excluídos da receita pelos critérios de origem/revisão acima.
- **Financeiro:** apenas indicadores comerciais/receita contratada. Não há
  lucro, caixa líquido, taxas do gateway, despesas, repasses ou conciliação.

## Audiência: coleta e privacidade

- O frontend envia um POST sem corpo para `/api/audience/visit/` ao abrir
  páginas públicas (`/` e `/produto/...`); mudanças de rota da SPA usam a mesma
  sessão e não inflam visitas. O backend ignora qualquer contagem enviada pelo
  navegador.
- O backend só aceita `Referer` do mesmo host apontando para rota pública;
  rejeita Admin, API, assets, healthcheck e rotas privadas. Ignora bots/UA
  ausente, administradores autenticados e IPs internos configurados.
- Identificador efêmero: HMAC-SHA256 do IP normalizado com chave derivada do
  segredo do servidor + dia civil (`America/Sao_Paulo`), com rotação diária.
  Não grava IP bruto, User-Agent completo, cookie ou identificador persistente.
- IP de origem usa `REMOTE_ADDR`; `X-Forwarded-For` só é lido se
  `AUDIENCE_TRUSTED_PROXY_COUNT > 0`, usando as entradas à direita
  configuradas como proxies confiáveis.
- Retenção: identificadores diários expiram em 48 h; agregados diários em 180
  dias (compatível com o intervalo máximo de 180 dias). Padrões configuráveis.
- Spam/rate limit: limite por visitante/digest por minuto (30/min padrão).
- Coleta desativada por padrão (`AUDIENCE_TRACKING_ENABLED=false`) até revisão
  de privacidade; ativar exige `AUDIENCE_HMAC_SECRET` dedicado (ou derivação
  explícita de `DJANGO_SECRET_KEY`), proxy confiável configurado e revisão de
  aviso/base legal. Sem backfill: dias anteriores à ativação ficam zerados.

### Checklist de revisão de privacidade antes de ativar

1. Confirmar base legal/aviso de privacidade para métricas agregadas sem
   cookies e sem identificação persistente.
2. Definir `AUDIENCE_HMAC_SECRET` exclusivo e rotina de rotação; não registrar
   o segredo em logs/banco.
3. Configurar `AUDIENCE_TRUSTED_PROXY_COUNT`/`AUDIENCE_INTERNAL_IPS` conforme o
   ingresso (nginx/tunnel) e validar que IPs dos clientes são extraídos só de
   proxies confiáveis.
4. Definir e documentar retenção (identificadores ≤48 h, agregados ≤180 dias)
   e agendar/verificar a limpeza oportunista.
5. Revisar rate limit e limites de abuso; confirmar exclusão de bots/Admin.

### Limitações de medição

- Únicos diários são estimativa por IP+dia: NAT compartilhado subestima;
  troca de IP/dispositivo superestima; VPNs e bloqueadores podem afetar.
- A soma dos únicos diários de 7/30 dias não é pessoas únicas do período.
- Sem histórico anterior à ativação e sem cobertura de páginas fora de `/` e
  `/produto/...`.
- Beacon é best-effort; requisições bloqueadas não contam.

## Testes

- Backend: `api/analytics/tests/test_audience.py` (privacidade, HMAC/rotação,
  sessão/inatividade, SPA, admin/assets/bots, rate limit, retenção, proxy,
  contagem arbitrária) e `api/analytics/tests/test_dashboard.py` (auth admin,
  contrato, datas/fuso, período, múltiplas tentativas, incerto, revisão,
  sandbox/produção/cópia de banco, status, envio persistido, audiência,
  ausência de PII/custos, contagem estável de queries).
- Web: `ManagementDashboard.test.jsx`, `dashboard.test.js`,
  `audience.test.js`, `AudienceTracker.test.jsx` e regressão em
  `Management.test.jsx`.
