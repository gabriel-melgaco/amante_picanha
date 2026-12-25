# E-mails automáticos de pedido — design

## Intenção

Avisar o cliente por e-mail em dois momentos do checkout: quando o pedido é
criado e quando o pagamento é confirmado. Os e-mails informam o que aconteceu,
resumem o pedido e levam para a página do pedido na conta
(`/account/orders/<order_id>`), onde o cliente pode pagar ou acompanhar o
status.

## Abordagem escolhida

Registro persistente por pedido + tipo de e-mail, criado na mesma transação do
evento, e entrega assíncrona pelo Celery com reenvio.

Alternativas descartadas:

- Envio síncrono no checkout/webhook: bloquearia a resposta ao cliente e
  perderia o e-mail em falhas ou timeout do provedor.
- Envio apenas com `task.delay()` sem registro persistente: uma falha do broker
  após o commit perderia o aviso sem chance de recuperação.

## Gatilhos

- **Pedido criado** (`order_created`): dentro da transação que persiste o novo
  pedido e os itens (`_commit_order`). Replays do mesmo `operation_id` não
  criam novo pedido nem novo e-mail.
- **Pagamento confirmado** (`order_paid`): dentro da transação que muda o
  pedido para `paid` (`_apply_classification_locked`), depois de consumir as
  reservas de estoque. Pagamento recusado, em revisão, aprovado após expiração
  ou cancelado não muda para `paid` e não gera este e-mail.

Cada pedido pode ter no máximo uma notificação de cada tipo
(`UniqueConstraint(order, kind)`).

## Entrega e resiliência

- `OrderEmailNotification` guarda tipo, status (`pending`/`sent`/`failed`),
  tentativas, código sanitizado do último erro e `sent_at`.
- A notificação é criada na transação do evento; o envio só é enfileirado após
  o commit (`transaction.on_commit`).
- A tarefa Celery `orders.tasks.send_order_email` trava a linha da notificação
  com `select_for_update(skip_locked=True)`, reenvia apenas se ainda estiver
  pendente e marca como enviada. Uma segunda execução para a mesma notificação
  não duplica o e-mail.
- Falha de envio incrementa tentativas, mantém pendente até 5 tentativas e
  depois marca `failed`. A tarefa faz retry com backoff; o erro é registrado e
  nunca propaga para o checkout ou para a confirmação do pagamento.
- A tarefa periódica `orders.tasks.dispatch_pending_order_emails` (beat a cada
  60 s) reenfileira notificações pendentes para recuperar perdas do broker ou
  do worker.
- Falha ao enfileirar é capturada e registrada; a notificação fica pendente
  para a próxima varredura.
- O envio usa o backend de e-mail já configurado (`EMAIL_BACKEND`, Resend via
  Anymail em produção; dummy em desenvolvimento). O remetente é
  `DEFAULT_FROM_EMAIL`; o destinatário é o e-mail da conta do pedido.

## Conteúdo

Templates HTML e texto em `api/orders/templates/orders/email/`, em português,
com o mesmo estilo visual simples dos e-mails de conta atuais.

- Assunto do pedido criado: `Seu pedido {{ order_id }} foi criado — Amante Picanha`.
- Assunto do pagamento confirmado: `Pagamento confirmado — pedido {{ order_id }} — Amante Picanha`.
- Ambos trazem saudação com o nome do comprador quando disponível, itens
  (quantidade, nome, variação, total da linha), subtotal, frete, total, link
  para o detalhe do pedido e rodapé "Amante Picanha".
- Pedido criado avisa que está aguardando pagamento e mostra o prazo da
  reserva.
- Pagamento confirmado mostra a data/hora da confirmação e o status pago.
- Valores em `R$ 1.234,56`; datas em `dd/mm/aaaa às HH:MM` no fuso
  `America/Sao_Paulo`.
- Nenhum dado de cartão, token ou payload do provedor aparece nos e-mails. Os
  dados interpolados usam autoescape do Django.

## Fora de escopo

- E-mails para pagamento recusado, expirado, cancelado ou em revisão.
- Reenvio manual, painel administrativo de notificações, anexos ou recibos.
- Alterações no frontend.

## Testes

Testes no backend cobrem templates (conteúdo, texto/HTML e escape), entrega
única e idempotente, falha de envio sem afetar pedido/pagamento, limite de
tentativas, recuperação de pendentes, gatilhos de criação/pagamento, replay
sem duplicidade e ausência de e-mail pago em revisão/expiração.
