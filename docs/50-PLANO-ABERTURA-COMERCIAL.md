# 50 — Plano para abertura comercial (único plano de execução)

Base: `feature/diferenciais-clube` (PR #33). A homolog é só referência histórica.
Testes controlados continuam livres; cada item abaixo é **obrigatório antes de vender**.

| # | Item | Risco | Status | Evidência |
|---|---|---|---|---|
| 1 | Cupom do site com resultado incerto não libera saldo | Crédito usado duas vezes | **Feito** | `sales.0013`, `reconcile_coupon`, 10 testes em `test_online_redemption.py`, e2e "confirmando" |
| 2 | Política central Teste x Comercial por loja (substitui `pilot_allowed()` e a exceção em `points/services.py`) | Motor financeiro ligado sem controles | **Feito** | `apps/sales/policy.py`, `sales.0014`, comando `set_store_operation`, 7 testes em `test_operation_policy.py`, e2e do aviso no painel |
| 3 | Limites financeiros em R$: teto por venda, orçamento, limite menor no modo Teste | Erro de digitação vira prejuízo (antes até R$ 1.000/venda e R$ 100.000) | **Feito** | Teste: R$ 50/compra e R$ 2.000 no total. Comercial: R$ 200 e R$ 10.000. Aplicado na hora, mesmo para tetos já salvos |
| 4 | Balcão: papel Vendedor (registra, não confere) e gerente sem autoconferir venda alta | Funcionário concede saldo a si mesmo | **Depende de convites de equipe** | Hoje não existe convite ("Convites em breve"): só o proprietário confere. Fazer junto com Equipe |
| 5 | Pedido cancelado/estornado depois de usar cupom | Cliente perde o crédito ou ganho indevido continua | **Feito** | Ganho do pedido estornado; crédito usado volta uma vez (`site-refund:`), sem gastar orçamento; 2 testes |
| 6 | Teste real ponta a ponta numa loja Nuvemshop (OAuth → pedido pago → cupom → uso → reembolso) | CI usa mocks | Pendente (operador) | Roteiro: docs/51, partes B, C e D |
| 7 | Deploy conferido: commit implantado, migrações aplicadas, API/beat/nuvemshop-sync saudáveis | Versão defasada | Pendente (operador) | `python manage.py club_readiness` (docs/51, parte A) |

## Revisão do parecer externo (19/11/2026)
| # | Ponto | Status | O que foi feito |
|---|---|---|---|
| 8 | Falha do clube escondida com o pedido marcado `checked` | **Feito** | Falha grava `club_retry` e a tarefa repete; esgotadas as tentativas, a rotina horária devolve o pedido à fila (sem limite de dias); `club_readiness` mostra ✖ |
| 8a | Baixa e concessão misturadas (concederia antes da titularidade / com contato contraditório) | **Feito** | Etapa 1 (logo após conferir loja/pedido): só baixas — cupom usado, estorno, devolução. Etapa 2 (depois de identidade coerente e titularidade): concessão. Contato contraditório ou violação param antes da etapa 2 |
| 9 | Cupom incerto liberado após uma consulta negativa e 10 min | **Feito, com risco residual** | Libera só com cupom de 1 h+ e duas consultas negativas com 30 min de intervalo. A busca da Nuvemshop por código pode ser incompleta: se o cupom existir e for usado depois, o uso tardio debita o saldo que houver e registra a falta |
| 10 | "Pago" na Nuvemshop não é liquidação comprovada | **Proteção de risco (não é prova)** | Comercial exige carência de 7+ dias no site; reconsulta OAuth; estorno automático em cancelado/reembolsado/anulado. Contestação depois da carência continua possível, limitada ao teto por compra (R$ 200) |
| 11 | Concorrência real com PostgreSQL e worker caindo | **Feito (CI)** | `test_concurrency_postgres.py`: duas conexões ao mesmo tempo gerando cupom, processando o mesmo pedido pago e gastando o mesmo saldo; testes do clube também rodam em PostgreSQL no job `external_database_smoke`. Corrigido: pedido duplicado simultâneo não tenta criar o lote duas vezes |
| 11a | **Bug real achado pelo PostgreSQL do CI**: Confirmar venda (Conferir, individual e em lote) dava erro 500 em PostgreSQL (`FOR UPDATE cannot be applied to the nullable side of an outer join`) | **Feito** | Lock só na linha da venda (`select_for_update(of=("self",))`). No SQLite o erro não aparece, por isso o CI comum passava |
| 11b | **Achado no teste real**: pedidos de clientes paravam em "Contato informado exige conferência manual" (motor antigo recusa telefone sem +55 e contato fora do cadastro verificado) antes de o clube conceder | **Feito** | Clube concede com regra própria logo após a titularidade: e-mail confirmado no clube; celular brasileiro válido e diferente do cadastrado desmente e bloqueia; celular ilegível não bloqueia. Pedidos parados agora aparecem no `club_readiness` como conferência manual |
| 13 | Cadastros com e-mail confirmado parados em "aguardando a loja" (pendências manuais) | **Feito** | Loja com clube: e-mail confirmado = participação ativa, sem aprovação; vínculo Nuvemshop vira complemento. `activate_verified_members` corrige os parados |
| 14 | Compra no site com outro e-mail não contava; compras feitas antes da ativação ficavam sem crédito | **Feito** | Cliente da Nuvemshop lembrado na 1ª compra reconhecida; crédito retroativo automático dos pedidos pagos depois da adesão (até 30 dias), sem duplicar |
| 15 | Apagar cliente e venda de balcão | **Feito** | Remover cliente: cupom do site cancelado, saldo zerado no ledger, dados pessoais apagados ("Cliente removido"). Apagar venda: motivo obrigatório, saldo gerado estornado, crédito usado volta, número do cupom liberado, some de listas e resultados |
| 16 | Cadastro manual de cliente | **Feito** | Nome, e-mail, celular e autorização declarada; participação ativa na hora; site conta depois que a cliente confirma o e-mail |
| 17 | Auditoria do commit 70f94aa: anular venda cujo saldo já foi gasto | **Feito** | "Apagar" virou **Anular venda**. Crédito pendente/disponível é estornado; o que a cliente já gastou é descontado do saldo dela; sem saldo para cobrir, a anulação é **recusada** e nada muda. Venda com crédito reservado no caixa também é recusada até a reserva sair |
| 18 | Crédito retroativo por caminho próprio | **Feito** | Agora só **encontra** os pedidos dela (busca na Nuvemshop pelo e-mail confirmado, em lotes de 50) e passa cada um pela **mesma reconsulta** dos pedidos normais (loja, status, titularidade, regra do clube). Falha vira `club_retry` e é retentada de hora em hora. Pedido pago antes da adesão nunca gera crédito |
| 18b | Auditoria do 527e52e: retroativo repetia os mesmos 50 pedidos; só 1ª página; data de pagamento ausente passava | **Feito** | Cursor por id do pedido (crescente): o lote seguinte começa depois do último tentado, mesmo inelegível ou bloqueado. Busca lê todas as páginas (200 por página) e filtra por **data de alteração**, então pedido criado antes e pago depois da adesão aparece. Na reconsulta, pedido sem `paid_at` confiável não ganha saldo e vai para conferência manual. Teste antigo com data fixa corrigido |
| 18c | Auditoria do 2b0d852: busca fora do ar encerrava o retroativo; pedido sem webhook ficava só no relatório | **Feito** | Busca indisponível → a tarefa tenta de novo (5, 10, 20… min, até 6 vezes) com o mesmo cursor. Pedido achado sem aviso ganha uma entrada de **reconciliação** (tópico `reconcile/backfill`, não finge webhook) e passa pela mesma reconsulta; migração `nuvemshop.0012` |
| 22 | Consolidação de jornada (parecer pós-a0da369): resgate com duas regras no portal | **Feito** | `apps/sales/redeem.py` decide por recompensa e canal (pronto · libera em breve · faltam N · pausado · esgotado · indisponível) com as MESMAS condições do cupom do site e do vale do caixa; o portal só exibe. Recompensa só do site agora gera cupom (antes exigia canal balcão) |
| 23 | Ficha da cliente só mostrava o disponível | **Feito** | Disponível (e quando vence), aguardando liberação (com data, "libera sozinho"), reservado em cupom, compras/conferências e últimas movimentações do ledger. Nenhum botão de aprovar ou liberar: liberação é automática |
| 24 | Solicitações misturava participação, e-mail e vínculo | **Feito** | Loja com o clube: fila só de exceções (e-mail confirmado que não virou participação). Esperar a cliente confirmar o e-mail não é tarefa da loja (só contagem). Cadastro repetido de quem já participa some. "Ativar participação" usa o mesmo caminho da confirmação do e-mail. Cadastro feito pela loja fecha a solicitação quando a cliente confirma |
| 25 | Textos do balcão em loja só do site; "custo real" | **Feito** | Passo 3 e botão de ativação seguem os canais da loja; "custo real" virou "desconto concedido" (% das vendas do clube) |
| 26 | Fase 1: cliente nunca conseguia trocar | **Feito** | `_pilot_redemption_ready` exige 4 flags fixas em `False` no código (`POINTS_WRITES`, `LEDGER_WRITES`, `LOYALTY_FINANCIAL_EXECUTION`, `TRUSTED_PAYMENT_ADAPTERS`), sem env que ligue. Quem decide agora é `apps/sales/redeem.py`, por recompensa e canal, com as mesmas condições do cupom do site e do vale do caixa |
| 27 | Fase 1: duas rotas de resgate na mesma tela | **Feito** | A tela "Trocar pontos" tinha dois botões: "Cupom para o site" (motor novo) e "Trocar" (motor antigo, `/vouchers/issue/`, que só podia falhar). O caminho antigo saiu do frontend, com `clubIssueVoucher`, `participantWallet` e os componentes órfãos de `MemberOverview` (134 → 41 linhas). E2e garante que `/vouchers/issue/` nunca mais é chamado |
| 28 | Fase 2 (pendente): aposentar `apps.loyalty` e `apps.wallets` no backend | Pendente | Tirar as rotas de `config/urls.py` mantendo modelos e migrações. Quatro arquivos de teste citam essas rotas por nome (`loyalty/tests.py`, `wallets/tests.py`, `nuvemshop/test_pr25_pilot.py`, `participants/test_complete_homolog_journey.py`) e precisam ser ajustados **com o CI rodando** — não dá para verificar Django fora do CI |
| 29 | Fase 2: painel do lojista com telas que não entregam | **Feito (frontend)** | Saíram do painel: **Campanhas** (só salvava rascunho, nunca enviava), **Custo dos benefícios**, **Custos dos produtos** e **Conciliação do catálogo** — nenhuma delas estava no menu, só alcançável por link. Menu fica com 6 itens, todos com tela de verdade. −2.274 linhas. A conexão da loja continua em Configurações → Canais de venda, que é onde sempre esteve |
| 30 | Fase 2 (backend): o que **não** dá para remover | Verificado | `apps.catalog` **fica**: `catalog/client.py` é o cliente HTTP da Nuvemshop, usado por `sales/online.py`, `customer_lookup`, `coupon_client` e `webhook_setup`. `apps.campaigns` fica: `nuvemshop/privacy_erasure.py` apaga rascunhos na exclusão LGPD. `apps.costs` e `apps.margin` só são usados pelo motor antigo e saem junto com ele |
| 31 | Fase 2 (backend, pendente): rotas de `loyalty` e `wallets` | Pendente | Quatro arquivos de teste citam essas rotas por nome. Sem CI com saldo e sem `pypi.org` liberado, não há como rodar o Django e verificar. Liberar `pypi.org` em Configurações → Capabilities resolve: dá para rodar a suíte do backend aqui |
| 19 | Remoção de cliente vs. dados pessoais | **Feito** | Vínculo com o cliente da Nuvemshop também é anonimizado; registro auditável `ParticipantRemoval` com motivo, quem fez, quanto estornou, cupons cancelados e resultado dos dados (`erased` ou `retained` quando um registro protegido precisa ficar). A tela não promete apagar o que ficou retido |
| 20 | Resultados contavam desconto de venda anulada | **Feito** | Venda anulada sai também dos descontos usados. O **orçamento** do teste continua contando o que já foi emitido (exposição histórica), de propósito: anular não devolve teto |
| 21 | Confirmação de e-mail de cliente cadastrada pela loja | **Feito** | Cadastro pela loja = participação ativa; site só concede depois do e-mail confirmado. Confirmar o e-mail depois responde "participação existente — e-mail confirmado" |
| 12 | Documentação legada contraditória | Pendente | docs/52 corrigido; consolidar 38–49 num guia único depois do teste real |

## Política de operação (item 2)
- **Teste** (padrão de toda loja): tudo funciona, com tetos fixos baixos. Não precisa liberar nada.
- **Comercial**: só pelo comando, rodado por superusuário no serviço `api` do Coolify:
  `python manage.py set_store_operation --tenant <slug> --mode commercial --actor <superusuario> --confirm COMMERCIAL`
  Recusa se faltar requisito. Voltar: `--mode test --confirm TEST` (sempre aceito).
- Requisitos do comercial, conferidos a cada operação (caiu → bloqueia o canal na hora):
  regulamento e privacidade publicados; regra salva; liberação registrada; no site, pedidos pagos,
  cancelados e reembolsados chegando e reconsultados; cupons liberados; nenhum cupom sem
  confirmação há mais de 24 h (este só bloqueia novos cupons).
- Baixas (resgate, estorno, vencimento, devolução de reserva) acontecem mesmo com o clube pausado:
  pausar não deixa cupom usado sem baixa. Crédito novo, liberação e reserva exigem poder operar.
- A flag global `FIDELIZA_POINTS_WRITES_ENABLED` não fura a política em loja com clube; ela só vale
  para o motor antigo, em lojas sem clube.

## O que é testado onde
- **Mocks (CI)**: regras do ledger, cupom incerto, conferência, corrida caixa x site, webhook repetido.
- **Navegador local (Playwright, API simulada)**: telas e estados (inclusive "confirmando").
- **Integração real**: só nos itens 6 e 7, feitos pelo operador com a loja piloto.
