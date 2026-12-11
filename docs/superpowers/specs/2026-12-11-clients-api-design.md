# Clients API — Fase 2 (contrato)

Base: `/api/clients/`. Sessão existente, sem DRF. Todas as rotas exigem
`ACCOUNTS_API_ENABLED=True`, usuário autenticado, conta ativa consultada no
banco e e-mail primário verificado. Respostas (inclusive erros) são privadas:
`Cache-Control: private, no-store` e `Vary: Cookie`. Escritas exigem CSRF.

## Limites

- Corpo JSON de escrita: `CLIENTS_API_MAX_BODY_BYTES` (padrão 16384 bytes).
  Acima disso: `413 payload_too_large`, sem parse do JSON. Quando a requisição
  não traz `Content-Length` (por exemplo, chunked), o Django lê até
  `DATA_UPLOAD_MAX_MEMORY_SIZE` (2,5 MB por padrão) antes de aplicar o 413; o
  limite configurado continua sendo o critério de aceite.
- `Content-Type` deve ser `application/json` (parâmetros como `charset` são
  aceitos). Outro tipo: `415 unsupported_media_type`.
- Corpo deve ser um objeto JSON. Malformado: `400 invalid_json`; array/scalar:
  `400 invalid_payload`.
- Paginação: `page` >= 1 (padrão 1), `page_size` de 1 a 100 (padrão 20).

## GET me/

Sem perfil:

```json
{"profile": null}
```

Com perfil PF:

```json
{
  "profile": {
    "id": 10,
    "person_type": "PF",
    "document_masked": "***.***.***-09",
    "identity_locked": true,
    "full_name": "Ana Exemplo",
    "phone": "11912345678",
    "created_at": "2026-12-11T12:00:00+00:00",
    "updated_at": "2026-12-11T12:00:00+00:00"
  }
}
```

Com perfil PJ, os campos nominais são `legal_name`, `trade_name` e
`responsible_name`; `full_name` não aparece. O documento completo nunca é
devolvido.

## POST me/confirm/

Confirmação inicial. Corpo:

```json
{
  "person_type": "PF",
  "document": "123.456.789-09",
  "full_name": "Ana Exemplo",
  "phone": "(11) 91234-5678"
}
```

PJ usa `legal_name`, `responsible_name`, `trade_name` opcional e CNPJ
numérico ou alfanumérico. Resposta `200 {"profile": {...}}`. Repetir os mesmos
dados canônicos é idempotente. Divergência em perfil já confirmado:
`409 identity_locked`. Documento de outra conta: `409 document_unavailable`,
sem revelar o proprietário. Dados inválidos não persistem nada.

## PATCH me/

Atualiza somente `phone` e os nomes permitidos pelo tipo (`full_name` para PF;
`legal_name`, `trade_name`, `responsible_name` para PJ). Campos de identidade
ou proprietário (`person_type`, `document`, `user`, `user_id`, `profile`,
`profile_id`, `client_profile`, `client_profile_id`) são recusados com
`409 identity_locked`, mesmo com o valor atual. Campos desconhecidos:
`400 validation_error`. Sem perfil: `404 not_found`.

O serviço `update_client_profile` trava a conta e o perfil, valida a versão
atual e grava apenas as colunas enviadas + `updated_at`, sem auditoria.

Precedência: o corpo é validado antes de consultar a existência do perfil ou
do endereço. Por isso, corpo inválido retorna 400 mesmo quando o recurso
estaria ausente/alheio; o 404 uniforme vale para corpos válidos.

## GET addresses/

```json
{
  "results": [
    {
      "id": 3,
      "label": "Casa",
      "postal_code": "01310100",
      "street": "Avenida Exemplo",
      "number": "1000",
      "no_number": false,
      "complement": "",
      "district": "Centro",
      "city": "São Paulo",
      "state": "SP",
      "created_at": "2026-12-11T12:00:00+00:00",
      "updated_at": "2026-12-11T12:00:00+00:00"
    }
  ],
  "page": 1,
  "page_size": 20,
  "has_more": false
}
```

Somente endereços do próprio perfil, ordenados por `id`. Sem perfil: lista
vazia.

## POST addresses/

Corpo:

```json
{
  "label": "Casa",
  "postal_code": "01310-100",
  "street": "Avenida Exemplo",
  "number": "1000",
  "no_number": false,
  "complement": "",
  "district": "Centro",
  "city": "São Paulo",
  "state": "sp"
}
```

Resposta `201 {"address": {...}}`. CEP e UF normalizados; `no_number` deve ser
booleano; com `no_number=true`, `number` deve ser vazio. Sem perfil:
`409 profile_required`. Não há consulta a ViaCEP.

## GET/PATCH addresses/<id>/

`GET` devolve `200 {"address": {...}}` somente do próprio perfil. `PATCH`
aceita os campos editáveis do endereço, exceto proprietário. Endereço alheio,
inexistente ou usuário sem perfil: o mesmo `404 not_found`. Validação falha
não altera nada.

## GET readiness/

```json
{"ready": false, "missing": ["address"]}
```

`missing` pode conter `account`, `profile`, `phone`, `address`. A resposta não
contém documento, telefone, endereço nem efeitos colaterais.

## Códigos de erro

| HTTP | code | Uso |
|------|------|-----|
| 400 | `validation_error` | campos/tipos inválidos |
| 400 | `invalid_json` | JSON malformado/ausente |
| 400 | `invalid_payload` | corpo não é objeto |
| 401 | `authentication_required` | sessão ausente |
| 403 | `account_inactive` | conta inativa identificável |
| 403 | `email_verification_required` | e-mail primário não verificado |
| 403 | `csrf_failed` | CSRF ausente/inválido |
| 404 | `not_found` | perfil/endereço inexistente ou alheio |
| 405 | `method_not_allowed` | método não suportado |
| 409 | `identity_locked` | tentativa de mudar identidade |
| 409 | `document_unavailable` | documento já vinculado a outra conta |
| 409 | `profile_required` | escrita de endereço sem perfil |
| 409 | `profile_conflict` | falha genérica ao salvar o cadastro |
| 409 | `request_conflict` | falha de banco/operação sem detalhe interno |
| 413 | `payload_too_large` | corpo acima do limite |
| 415 | `unsupported_media_type` | Content-Type diferente de JSON |
| 503 | `authentication_api_disabled` | flag `ACCOUNTS_API_ENABLED` desligada |

Erros usam `{code, detail, fields?}`; `fields` mapeia campo para lista de
mensagens em português, sem repetir valores sensíveis. Somente campos de uma
whitelist do servidor aparecem individualmente; chaves desconhecidas são
agrupadas em `non_field_errors` com mensagem genérica e nunca são ecoadas.

## Fora de escopo

Sem telas, checkout, criação de pedido/reserva, DELETE, correção
administrativa, leitura de auditoria ou integração ViaCEP. A correção de
documento continua exclusiva do serviço administrativo existente.
