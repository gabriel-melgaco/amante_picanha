# Pré-checkout e revisão dos dados — design

Data: 2026-12-12
Base: `develop` em `58da68bfd517f3a1b75335c8fde46ca3721f20a9`

## Intent

Dar ao comprador um caminho explícito do carrinho até a conferência dos
dados de compra, sem criar pedido, reserva, frete ou pagamento. A entrega
termina em uma revisão de dados validada pelo servidor. O catálogo, o
carrinho, o cadastro e o login continuam funcionando sem esse fluxo.

O problema atual é que o carrinho não tem avanço comercial e o painel
lateral não deve virar checkout. A página dedicada `/pre-checkout` permite
que uma pessoa já completa escolha um endereço e confira os dados sem
repreencher formulários, enquanto uma pessoa nova é conduzida aos mesmos
formulários já usados em Minha conta.

## Goals

- Adicionar “Continuar compra” ao carrinho somente com catálogo carregado
  e itens válidos.
- Criar uma página dedicada, acessível diretamente, com etapas
  identificáveis e estados seguros.
- Preservar o carrinho durante autenticação e retomada.
- Reutilizar os formulários existentes de perfil e endereço.
- Exigir seleção explícita de um endereço da própria conta.
- Validar perfil e endereço escolhido no backend, sem persistir a escolha.
- Exibir “Dados revisados” somente após resposta 200 do endpoint dedicado.
- Invalidar a revisão quando dados, endereço, itens, quantidades ou sessão
  mudarem.
- Manter a compra, o pedido e o pagamento fora desta fase.

## Non-goals

- Criar pedido, reserva, snapshot comercial, frete, pagamento ou estoque.
- Criar botão “Pagar” ou “Finalizar compra”.
- Alterar a semântica de `GET /api/clients/readiness/`.
- Ampliar o painel lateral para conduzir a compra.
- Criar endereço principal, DELETE, administração de clientes ou nova
  revisão geral do painel.
- Instalar Redis, trocar o cache LocMem ou alterar o limite por processo.
- Alterar a verificação de e-mail, o Google OAuth ou a autenticação.

## Anti-goals

- Tratar `ready=true` como autorização de compra.
- Escolher automaticamente o primeiro endereço.
- Considerar que “existe outro endereço válido” valida a escolha.
- Aceitar `user`, `profile`, documento, conteúdo de endereço ou preço no
  corpo da revisão.
- Confundir timeout/503 da revisão com prontidão, logout ou sucesso.
- Guardar CPF/CNPJ, telefone, endereço ou ID escolhido em storage, URL,
  logs ou analytics.
- Reenviar POST/PATCH incerto ou declarar um candidato de recuperação como
  gravação comprovada.
- Redirecionar para URL arbitrária, externa, `//host`, `javascript:` ou
  variantes codificadas.

## Constraints

- Código e comentários em inglês; interface em português.
- Sem migrations, dependências novas ou alteração de `.env` real.
- Sem deploy, restart de serviço existente ou ativação em produção.
- A escolha do endereço vive somente em memória e é vinculada ao ID da
  conta autenticada.
- O backend não persiste seleção, prontidão ou snapshot.
- O cache e o limite de CEP continuam por processo.
- A fase termina na revisão; não há conclusão de compra.

## Approaches considered

### A. Exportar os componentes existentes e criar uma página nova (escolhida)

Exportar `ConfirmProfile`, `EditProfile`, `AddressBook` e `AddressLines`
com os defaults atuais. Adicionar props opcionais ao book: seleção,
callback de endereço salvo, revisão de lista e supressão do readiness.
Criar `/pre-checkout` com um estado próprio de escolha e revisão.

Trade-off: a página de endereços ganha alguns props e um caminho de
seleção, mas não ganha uma segunda validação ou recuperação de escrita.
A mudança é pequena e concentrada.

### B. Duplicar os formulários na página de pré-checkout

Rejeitada: duplicaria validação, confirmação de identidade, CEP,
recuperação de escrita incerta e regras de campos. Duas implementações
divergiriam e aumentariam o risco de PII ou escrita duplicada.

### C. Persistir a seleção no backend/sessão

Rejeitada: o escopo proíbe snapshot e recurso comercial. A seleção em
memória + validação a cada revisão é menor e mais segura.

## Backend

### Endpoint

`POST /api/clients/pre-checkout/review/`

- Herda `ClientsAPIView`: flag, sessão, conta ativa no banco, e-mail
  primário verificado, CSRF, método e respostas privadas/no-store com
  `Vary: Cookie`.
- `http_method_names = ["post"]`.
- Corpo permitido: somente `{"address_id": 123}`.
- `address_id` precisa ser inteiro positivo, não booleano, não `null`,
  não string, não array. IDs acima do limite de bigint do PostgreSQL são
  recusados com 400 antes de consultar.
- Campos desconhecidos, inclusive `user`, `profile`, `document`, preço ou
  conteúdo de endereço, retornam 400 sanitizado; chaves e valores não são
  ecoados.

### Serviço de leitura

Novo serviço em `api/clients/services.py`:

```python
@dataclass(frozen=True)
class CheckoutReview:
    profile: ClientProfile
    address: Address
```

`review_checkout_selection(user, address_id)`:

1. Obtém o perfil pelo ator autenticado com `_active_profile(user)`.
2. Valida o perfil com `full_clean(validate_unique=False,
   validate_constraints=False)` e exige telefone.
3. Obtém o endereço com `_owned_address(profile, address_id)`.
4. Valida o endereço com `full_clean(validate_unique=False,
   validate_constraints=False)`.
5. Retorna perfil e endereço; não escreve nada.

Perfil ausente vira `ProfileNotFound`; conta inativa vira `InactiveAccount`.
Perfil/telefone inválido vira `ProfileIncomplete` com nomes de campos
seguros. Endereço inválido vira `AddressIncomplete` com nomes de campos
seguros. Endereço alheio ou inexistente usa `AddressNotFound`, sem
distinguir proprietário ou conteúdo.

A ordem é: perfil ausente antes de endereço; perfil incompleto antes de
buscar o endereço; endereço alheio/inexistente antes de validar conteúdo.
Isso evita revelar existência de endereço de outra conta para uma conta
sem perfil completo.

### Contrato

Sucesso:

```json
{
  "ready": true,
  "profile": {
    "id": 7,
    "person_type": "PF",
    "document_masked": "***.***.***-25",
    "identity_locked": true,
    "full_name": "Ana Silva",
    "phone": "11912345678",
    "created_at": "...",
    "updated_at": "..."
  },
  "address": {
    "id": 12,
    "label": "Casa",
    "postal_code": "01310100",
    "street": "Avenida Paulista",
    "number": "1000",
    "no_number": false,
    "complement": "",
    "district": "Bela Vista",
    "city": "São Paulo",
    "state": "SP",
    "created_at": "...",
    "updated_at": "..."
  }
}
```

Erros:

| Situação | Status | Código |
|---|---|---|
| ID inválido, ausente, booleano, string, array, campo desconhecido | 400 | `validation_error` |
| Perfil ausente | 409 | `profile_required` |
| Perfil/telefone incompletos ou legado inválido | 409 | `profile_incomplete` |
| Endereço próprio incompleto ou legado inválido | 409 | `address_incomplete` |
| Endereço alheio ou inexistente | 404 | `not_found` |
| Não autenticado | 401 | `authentication_required` |
| Conta inativa | 403 | `account_inactive` |
| E-mail não verificado | 403 | `email_verification_required` |
| Flag desativada | 503 | `authentication_api_disabled` |
| CSRF inválido | 403 | `csrf_failed` |
| Método diferente de POST | 405 | `method_not_allowed` |

`profile_incomplete` e `address_incomplete` usam `fields` com nomes
conhecidos e mensagens genéricas. Nenhum valor pessoal é ecoado. O erro
404 é idêntico para endereço alheio e inexistente.

O `ready` do novo endpoint significa somente que perfil e endereço
escolhido estão completos naquela consulta. Não significa estoque, preço,
entrega, pagamento ou autorização futura.

### Testes backend

Novo arquivo `api/clients/tests/test_precheckout_review.py`:

- Perfil completo PF e PJ, endereço próprio válido.
- Perfil ausente, incompleto, telefone inválido e documento legado
  inválido.
- Endereço próprio incompleto, legado inválido, alheio e inexistente.
- Endereço alheio e inexistente com corpos e status idênticos.
- Ator diferente: outro usuário não consegue revisar endereço alheio.
- Tipos: `true`, `false`, `null`, string, array, objeto, campo extra,
  campo extra sensível sem reflexão.
- Autenticação, conta inativa no banco, e-mail não verificado, flag
  desativada, CSRF e métodos.
- Headers privados/no-store/Vary em sucesso e erros.
- Consulta não altera perfil, endereço, auditoria, contagens ou
  `updated_at`.
- Resposta de sucesso não contém documento completo nem dados internos.

## Frontend

### Rota e carrinho

- Nova rota `/pre-checkout`, dentro de `CartProvider` e `AuthProvider`.
- `CartDialog` mostra “Continuar compra” apenas quando `status ===
  'success'` e existem itens resolvidos no catálogo. O clique fecha o
  dialog e navega.
- Carrinho vazio mostra orientação e link ao catálogo.
- Catálogo carregando/erro mostra estado próprio e “Tentar de novo”; não
  vira resumo, não apaga o carrinho e não exibe revisão.
- O carrinho continua usando a chave existente, somente slugs e
  quantidades.

### Estrutura da página

`PreCheckout` usa `AccountLayout`/`ClientPageLayout` e
`useClientPage`. A ordem é:

1. Estado do catálogo e carrinho.
2. Identificação: login/criação existentes; verificação de e-mail quando
   necessária.
3. Dados do comprador: resumo read-only quando já confirmados; botão
   “Editar dados” revela `EditProfile`; perfil ausente mostra
   `ConfirmProfile`.
4. Endereço: `AddressBook` reutilizado, com seleção explícita e
   paginação.
5. Revisão: botão “Revisar dados” chama o backend.

Não há assistente linear obrigatório. Um comprador completo chega à
seleção e revisão sem tocar nos formulários. As etapas são indicadores,
não bloqueios.

### Reutilização

- `CustomerData.jsx` exporta `ConfirmProfile` e `EditProfile`; defaults
  atuais preservados. `PreCheckout` reutiliza `onConfirmed`, `onSaved` e
  `onReload`. `EditProfile` ganha `onWriteUncertain` opcional, chamado
  antes da recuperação de leitura incerta, e publica `clients:changed`
  confirmado/incerto por padrão; `PreCheckout` desliga a publicação e
  trata o evento diretamente.
- `Addresses.jsx` exporta `AddressBook` e `AddressLines`.
- `AddressBook` ganha props opcionais:
  - `selectable`, `selectedId`, `onSelect`;
  - `onAddressSaved(address, editedId)`;
  - `onWriteUncertain(operation)` para avisar quando um POST/PATCH ficou
    sem resposta conclusiva;
  - `onEditingChange(active)` para a página saber que um formulário ou
    recuperação está aberto e bloquear a revisão;
  - `editRequest` (`{ id, nonce }`) para abrir o formulário do endereço
    escolhido, buscando-o por ID se não estiver na página atual;
  - `revision` para recarregar após 404;
  - `notifyChanges` (default `true`) para publicar alterações confirmadas;
  - `showReadiness` (default `true`);
  - `title` (default “Seus endereços”).
- Sem `selectable`, a página atual de endereços permanece igual: sem
  botão de seleção, sem mudança de validação, confirmação ou recuperação.
- Um endereço recém-criado é exibido como “Adicionado agora” com botão de
  seleção explícita, sem auto-seleção.

### Seleção e revisão

Estado da página:

```js
selected = { ownerId, address } | null
review = { phase: 'idle' | 'loading' | 'ready' | 'error', ... }
```

- Selecionar/trocar endereço limpa revisão e pede nova conferência.
- Endereço escolhido editado: atualiza o objeto retornado pela gravação,
  limpa revisão e relê a lista. Se o ID sumiu da lista, a seleção é
  invalidada.
- Editar outro endereço não invalida a revisão do endereço escolhido.
- Perfil salvo/confirmado: atualiza o perfil local e limpa revisão.
- Escrita incerta de edição do perfil: limpa a revisão e bloqueia novo
  pedido de revisão até que a recuperação termine; o aviso oferece uma
  ação explícita para revisar e salvar os dados novamente, sem liberar a
  revisão antes de uma gravação confirmada.
- Enquanto um formulário de perfil/endereço ou uma recuperação estiver
  aberto, “Revisar dados” fica desabilitado. Abrir um editor invalida e
  aborta qualquer revisão em andamento, para que uma resposta 200 não
  desmonte o formulário nem descarte entrada não salva.
- Escrita incerta de edição do endereço escolhido: limpa a revisão e a
  seleção imediatamente. A gravação pode concluir depois; a pessoa precisa
  reselecionar após a recuperação. Escrita incerta de criação ou de outro
  endereço não invalida o endereço escolhido.
- Alteração confirmada ou incerta feita pelo painel global: um evento
  interno `clients:changed` (tipo, ID e sinal `uncertain`, sem PII) faz a
  página invalidar a revisão imediatamente e reler o perfil em segundo
  plano. A releitura da mesma conta é quieta: `AddressBook`, o formulário
  aberto, o rascunho, os erros e a recuperação incerta permanecem
  montados. Enquanto a releitura estiver pendente ou tiver falhado
  (inclusive 503/timeout), “Revisar dados” fica bloqueado com erro seguro
  e ação de repetir somente a leitura; os dados exibidos são identificados
  como a última leitura confirmada. Respostas de conta/requisição anterior
  são descartadas por epoch e checagem de conta. Logout, troca de conta,
  conta inativa ou acesso revogado limpam o estado privado. Se o endereço
  escolhido não existir mais, a seleção é limpa; se a escrita incerta for
  do endereço escolhido, a seleção também é limpa; se for do perfil, novo
  pedido de revisão fica bloqueado até a recuperação. Os componentes
  usados dentro do próprio pré-checkout desligam essa publicação e são
  tratados pelos callbacks diretos.
- Itens ou quantidades mudam: limpa revisão via assinatura do carrinho.
- Sessão/usuário mudam: limpa seleção, revisão e requisições.
- Review 404: limpa seleção, recarrega a lista e mostra erro.
- Review 400/409/503/timeout: mostra erro seguro, mantém carrinho e
  seleção da mesma conta, permite repetir somente a leitura.
- Review 200: mostra “Dados revisados”, dados do servidor, itens atuais e
  subtotal ilustrativo.
- Resposta atrasada de A depois de B é ignorada por epoch + AbortController
  e por checagem de conta/endereço.
- Unmount aborta a revisão.
- Ao concluir a revisão, o heading “Dados revisados” recebe foco; erros
  usam `role="alert"`/`AuthAlert` e as etapas usam `aria-current="step"`.
  Todos os controles mantêm alvo mínimo de 44 px e operação por teclado.

### Conteúdo da revisão

Mostrar:

- comprador PF/PJ, nome, documento mascarado e telefone;
- endereço escolhido completo;
- itens e quantidades atuais;
- “Subtotal ilustrativo”;
- “Dados revisados. A compra ainda não foi realizada.”;
- “Editar dados”, “Editar endereço”, “Voltar ao carrinho”.

“Editar dados” revela `EditProfile` na própria página. “Editar endereço”
envia um `editRequest` ao `AddressBook`, que abre o formulário do ID
escolhido mesmo que ele esteja em outra página. “Voltar ao carrinho” abre
o dialog existente na própria página; não cria rota nem muda o carrinho.

Não mostrar total final, prazo, botão de pagar/finalizar ou promessa de
compra. A revisão não é autorização permanente; um checkout futuro exigirá
nova validação e snapshot próprio.

### Retomada interna

Novo helper `web/src/lib/precheckoutIntent.js`:

- chave fixa `amante-da-picanha.precheckout-intent.v1`, valor fixo
  `precheckout`, sem PII;
- marcação em memória + `sessionStorage` (quando disponível);
- a intenção é criada pelo botão “Continuar compra” e também quando
  `/pre-checkout` é aberta diretamente sem sessão autenticada;
- fallback por `location.state.precheckout === true` para o caso de
  storage indisponível;
- destino permitido é somente `/pre-checkout`; qualquer outro valor,
  query ou state é ignorado;
- logout limpa a intenção;
- ao chegar autenticado em `/pre-checkout`, a intenção é consumida;
- sem intenção, login/signup/verificação/recuperação/Google mantêm
  `/account`.

Fluxos:

- Login e signup preservam a intenção ao navegar entre si, para
  verificação de e-mail e para recuperação de senha.
- Verificação de e-mail continua sem login automático. Em novo contexto,
  a página confirmada oferece link interno explícito para
  `/pre-checkout`; ao abrir a página, ela cria a intenção e a pessoa entra
  normalmente.
- Google mantém state/PKCE/CSRF e callbacks fixos. Somente o fluxo login
  retorna ao pré-checkout quando a intenção existe; `connect` continua
  indo para `/account`.
- Storage indisponível: o fallback em memória/state funciona no fluxo SPA;
  a página mostra instrução explícita para voltar pelo link
  `/pre-checkout` se o retorno automático não ocorrer.
- Nenhum destino arbitrário é aceito. `?next=`, `//host`, `javascript:` e
  variantes codificadas são ignorados.

### Testes frontend

- `PreCheckout.test.jsx`: carrinho vazio, loading/erro do catálogo,
  anônimo, perfil ausente, perfil completo, seleção explícita na segunda
  página, revisão 200, 409, 404, 503, retry, resposta obsoleta A/B,
  mudança de itens, edição de perfil/endereço, escrita incerta do
  endereço escolhido, evento do painel global, troca de conta, logout e
  unmount.
- `Addresses.test.jsx`: seleção opcional, `editRequest` fora da página,
  `onWriteUncertain`, `notifyChanges`, e ausência de mudança no default.
- `precheckoutIntent.test.js`: storage normal, storage indisponível,
  state interno, valores hostis e limpeza.
- Auth pages: login/signup/verify/reset/Google retornam ao pré-checkout só
  com intenção; sem intenção continuam `/account`; connect não muda;
  destino hostil é ignorado.
- `CartDialog`/App: botão só com catálogo carregado e itens válidos;
  carrinho preservado; navegação fecha o dialog.
- Regressões de `Addresses` e `CustomerData` continuam verdes.

## Browser

Backend real e PostgreSQL isolado, com nomes explícitos de banco e teste.
Mockar somente fronteiras externas: ViaCEP, e-mail e Google quando
exercitado. A API local, sessão, CSRF, cache, limite e banco são reais.

Cenários:

- Carrinho → login → comprador completo com vários endereços → seleção na
  segunda página → revisão.
- Novo cadastro → confirmação de e-mail capturada em novo contexto →
  login posterior → retomada explícita → perfil → endereço.
- ViaCEP indisponível → preenchimento manual → salvar → selecionar →
  revisar.
- Recarregar `/pre-checkout` sem guardar PII; conferir URL sem ID de
  endereço e storage sem dados pessoais.
- Conferir ausência de pedido, cobrança, reserva ou recurso comercial.

## Operational checks

- `web/`: `npm test`, `npm run lint`, `npm run build`.
- `api/`: `python manage.py test clients accounts --noinput --keepdb`,
  `python manage.py check`, `python manage.py makemigrations --check
  --dry-run`.
- Rodar com `DATABASES.default.NAME` e `TEST.NAME` explícitos; não usar o
  banco ativo nem runners simultâneos no mesmo banco.
- Preservar as regressões da Fase 4: parser HTTP malformado → 503 JSON
  seguro; `Retry-After` excessivo → 429 seguro; concorrência no
  vencimento sem reiniciar contador de outra requisição.
- Não contar timeout/skip como sucesso.

## Calls made

- O endpoint usa 409 `profile_required` em vez de 404 quando não há
  perfil, para permitir que a UI conduza ao formulário existente.
- Perfil incompleto é verificado antes do endereço para não revelar a
  existência de endereço alheio a uma conta sem perfil completo.
- O endpoint aceita somente `address_id`; qualquer outro campo é 400.
- A seleção não persiste; recarregar exige nova escolha e nova revisão.
- O fallback de storage é estado de navegação interno com um booleano
  fixo, nunca uma URL.
- O resumo usa os dados retornados pelo backend, não os objetos locais,
  e o subtotal continua ilustrativo.
- A própria página cria a intenção ao ser aberta sem sessão autenticada;
  isso faz a visita direta e o link pós-confirmação funcionarem sem URL
  arbitrária.
- Alterações confirmadas no painel global publicam um evento interno sem
  PII, e a página relê o perfil/endereço escolhido. A releitura do perfil
  da mesma conta não desmonta o editor de endereço; a página não mantém
  uma revisão que o painel possa invalidar.
- “Editar endereço” usa um pedido de edição controlado no `AddressBook`;
  “Voltar ao carrinho” abre o dialog existente, sem rota de checkout.
- Uma escrita incerta do endereço escolhido invalida a revisão antes de
  qualquer recuperação; não há avanço dependente de gravação incerta.
