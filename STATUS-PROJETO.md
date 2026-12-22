# Status do projeto: Palavra Diária

Arquivo de continuidade entre sessões. Leia este arquivo antes de mexer no projeto: ele resume o que
já foi auditado e implementado, para não ser preciso refazer a auditoria geral.
O registro de todas as alterações, uma por entrada, fica em [ALTERACOES.md](ALTERACOES.md).

## Etapas

| Etapa | Situação | Resumo |
|---|---|---|
| 1. Auditoria técnica | ✅ concluída e aprovada | Mostrou que é preciso guardar todas as observações históricas antes de otimizar |
| 2. Histórico permanente de métricas | ✅ concluída, commit `63f984c` (branch `claude/youthful-fermi-yjkdh1`) | `state/metrics_history/` + reconstrução do Git + coleta integrada ao `publish.yml` |
| 3. Confiabilidade e normalização das métricas | ✅ concluída e aprovada, commit `7e6cb3f` (consolidada na branch `claude/youthful-fermi-yjkdh1`; `claude/dazzling-einstein-pgtaw9` = backup; sem merge na `main`) | Zero x null com motivo, origem das views do Facebook, horário real por rede, cálculos sem ausência virando zero |
| 4. Crescimento das contas | ✅ concluída e aprovada, commit `bf10dce` (já na `main`; coleta real desde 10/12/2026) | Seguidores FB/IG e inscritos YT 1x por dia em `state/account_metrics_history/`, variações 7/30 dias, seção no painel |
| Ajuste de ganchos (20/12/2026) | ✅ feito | Aposentados os 2 ganchos mais fracos do teste A/B (ver abaixo) |
| Facebook 6 por dia + grade de 9 (20/12/2026) | ✅ feito | Ver [ALTERACOES.md](ALTERACOES.md) |
| Teste A/B da abertura do quiz (22/12/2026) | 🧪 em teste, na `main` desde 22/12/2026 (commit `8820c9d`) | Relógio desde o início x abertura atual, ver [ALTERACOES.md](ALTERACOES.md) |
| Chamada neutra, YouTube com mais V ou F, filtro da IA e histórico enxuto (22/12/2026) | ✅ feito | Suspeita: queda do Facebook desde 14/11 por pedir comentário. Ver [ALTERACOES.md](ALTERACOES.md) |
| 5. em diante | ⏸ não autorizadas | Ver "Preparado para a Etapa 5" abaixo |

## Ajuste de ganchos (20/12/2026)

Aplicada a recomendação do resumo semanal de 14/12 (issue #17): saem do sorteio
"Só 1% acerta essa pergunta da Bíblia!" (quiz, 11.8 min assistidos por post contra 20.2 min do melhor)
e "Verdadeiro ou falso? Só 1% acerta de primeira!" (V ou F, 5.4 min contra 14.6 min). Ficam em
`captions.RETIRED_HOOKS` para os posts antigos continuarem identificados; o resumo os marca como
"(aposentado)" e não volta a recomendar aposentá-los. Nada mais mudou (grade, horários, capas
"SÓ 1% ACERTA" do vídeo/YouTube e o gancho do "Em qual livro está?" seguem iguais). 214 testes passando.

## Etapa 4: crescimento das contas (10/12/2026)

Documentação: [docs/CRESCIMENTO-CONTAS.md](docs/CRESCIMENTO-CONTAS.md). Partiu do commit `7e6cb3f`
(o clone local estava em `63f984c` e foi avançado por fast-forward até `origin`, árvore limpa).

### Situação (aprovação)

- **Etapa 4: concluída e aprovada.**
- **Commit:** `bf10dceab0651067d3719b5275ac4f8874e9812d` ("Etapa 4: monitoramento do crescimento das contas", 14 arquivos).
- **Branch oficial:** `claude/youthful-fermi-yjkdh1`. Push feito; branch local e remota sincronizadas.
- **Testes:** 213 aprovados (`python -m unittest`).
- **Coleta real das APIs ainda não validada em produção:** nenhuma chamada real foi feita (sem segredos
  na sessão). A primeira coleta real acontece na primeira execução do `publish.yml` depois das 06:00
  (Brasília) depois do merge. Conferir então `python -m app.account_metrics show` e os status gravados.
- **Merge para a `main`: feito.** A coleta real roda desde 10/12/2026 (atualizado em 20/12/2026).

### O que foi feito

1. **Coleta** (`app/account_metrics.py`), com os tokens atuais, cada plataforma isolada:
   - Facebook: `GET /{page-id}?fields=followers_count` (Graph API v25.0, token da Página). `fan_count` não é usado.
   - Instagram: `GET /{ig-user-id}?fields=followers_count`.
   - YouTube: `GET /youtube/v3/channels?part=id,statistics&mine=true` → `subscriber_count` (precisão
     registrada: arredondado a 3 algarismos a partir de 1.000) e `channel_view_count` (secundário).
   - Status: `available`, `missing`, `permission_denied`, `api_error`, `not_configured`,
     `not_applicable`, `hidden`. Falha = `value: null`. Mensagens de erro sem tokens.
2. **Histórico** `state/account_metrics_history/AAAA-MM.jsonl` (só acrescenta, `record_id` único,
   gravação atômica reaproveitada de `metrics_history`) + resumo `state/account_metrics.json` (derivado).
3. **Crescimento:** série diária (última observação válida do dia), variações consecutivas com dias,
   horas, `daily`, faixa `delta_min/delta_max` e `conclusive` (contagem arredondada), janelas de 7 e
   30 dias com intervalo real ou `insufficient_history`.
4. **Workflow:** passo "Coletar seguidores e inscritos (1x por dia)" no `publish.yml`, depois das
   métricas dos posts, `continue-on-error`. Só chama as APIs depois das 06:00 (Brasília) e se a
   plataforma ainda não tem resultado hoje; erro passageiro tenta de novo até 3x no dia.
5. **Painel:** seção "Crescimento das contas" no topo da aba Métricas: 3 cards (valor atual, 7 dias,
   30 dias, última atualização, aviso de arredondamento do YouTube) com gráfico de evolução por rede
   (eixo de datas proporcional; lacunas tracejadas). Estados: "Aguardando primeiras observações." e
   "Indisponível: motivo". Nova rota `GET /api/accounts`; lógica de texto em `dashboard/public/growth.js`.

### Métricas disponíveis x indisponíveis

| | Coletado agora | Disponível, não implementado | Exige permissão nova (Etapa 5) |
|---|---|---|---|
| Facebook | `followers_count` | `page_daily_follows_unique`/`page_daily_unfollows_unique` (read_insights; definições "Not defined"/estimadas, descontinuações anunciadas para 15/06/2026 sem lista) | — (`page_fans`/`page_fan_adds`/`page_fan_removes` descontinuadas em 15/11/2025) |
| Instagram | `followers_count` | `follows_and_unfollows` (instagram_manage_insights; ≥100 seguidores, atraso até 48 h) | — |
| YouTube | `subscriber_count` (arredondado), `channel_view_count` | — | `subscribersGained`/`subscribersLost` (`yt-analytics.readonly`) |

Permissões deduzidas das coletas atuais (não testadas ao vivo nesta etapa: nenhuma chamada real foi
feita): o token da Meta já lê insights do Instagram e dos vídeos do Facebook; o refresh token do
YouTube lê `videos.list` mas não a Analytics. `channels.list mine=true` aceita `youtube.readonly`,
`youtube`, `youtube.force-ssl` (o passo a passo do projeto gera com `youtube.force-ssl`); se o token
tiver só `youtube.upload`, a coleta grava `permission_denied` e segue.

### Arquivos

- **Criados:** `app/account_metrics.py`, `tests/test_account_metrics.py` (53 testes),
  `dashboard/functions/api/accounts.js`, `dashboard/public/growth.js`, `docs/CRESCIMENTO-CONTAS.md`.
- **Modificados:** `.github/workflows/publish.yml` (1 passo novo), `dashboard/public/app.js` (seção
  nova), `dashboard/public/index.html` (carrega `growth.js`), `dashboard/public/style.css`,
  `README.md`, `docs/METRICAS.md`, `docs/HISTORICO-METRICAS.md`, `docs/PUBLICACAO.md`, este arquivo.
- **Não modificados:** `state/` (nenhum histórico existente tocado; `state/account_metrics_history/`
  nasce na 1ª coleta real), `config/settings.json`, segredos, grade, horários, publicação, adapt,
  repost, `app/metrics.py`, `app/metrics_history.py`, `pipeline.yml`, `ci.yml`, Worker.

### Testes

- `python -m unittest`: **213 testes, todos passando** (160 anteriores + 53 novos).
- Novos cobrem: coleta de cada plataforma (válida, zero, campo ausente, `fan_count` não usado, sem
  permissão, erro de API, sem configuração, Instagram não conectado, erro sem credenciais), YouTube
  arredondado/oculto/sem canal/token recusado, falha de uma rede não para as outras, append-only,
  idempotência, arquivos por mês, data no fuso do projeto, falha nunca gravada como contagem,
  integridade do JSONL, "já coletado hoje", horário mínimo, retomada após falha parcial, limite de
  tentativas, variações (diárias, negativas, lacunas, sem histórico, janelas, arredondamento,
  limiar de 1.000), resumo sem soma, e estados do painel rodando `growth.js` no Node.
- Simulação do passo do workflow num remoto bare com checkouts rasos (sem credenciais → `not_configured`):
  antes das 06:00 não coleta; 1ª execução grava 4 linhas e faz push; 2ª no mesmo dia: "coleta de hoje
  já feita" sem chamar API; dia seguinte grava de novo; reaplicar a mesma coleta: 0 linhas novas;
  checkout limpo final: `verify` íntegro.
- Painel conferido no Chromium (vazio, parcial com indisponibilidade, 40 dias com lacuna), claro e
  escuro, sem erros de console. `node --check` em todo o `dashboard/`. `python -m app.validate` ok.

### Limitações conhecidas

- Sem dados antes da primeira coleta real (nada reconstruído).
- YouTube: contagem pública arredondada; variações pequenas aparecem como "inconclusivo".
- Nenhuma chamada real às APIs foi feita nesta sessão (sem segredos aqui): o primeiro resultado real
  sai na primeira execução do `publish.yml` depois das 06:00 após o merge na `main`.
- O passo só roda na `main` (onde o `publish.yml` é disparado); antes do merge nada é coletado.

### Preparado para a Etapa 5

- Status por plataforma separa "sem permissão" de "erro" e de "oculto": após ampliar o token, o
  efeito aparece direto no histórico.
- Formato de linha genérico (plataforma × métrica): `subscribersGained`/`subscribersLost` e
  `follows_and_unfollows` entram como novas métricas em `METRICS`, sem mudar o esquema.
- Faixa de incerteza (`delta_min/delta_max`) pronta para comparar com ganhos − perdas exatos da Analytics.

### Fora do escopo da Etapa 4 (não implementado de propósito)

Regeneração de token / `yt-analytics.readonly`; inscritos ganhos/perdidos; novos seguidores/deixaram
de seguir; retenção e tempo assistido; análise por publicação; comparação de formatos e de 24 h / 7
dias; grade, horários, frequência, adapt e repost; decisões automáticas; reconstrução de seguidores
antigos.

## Etapa 3: confiabilidade, normalização e qualidade das métricas (09/12/2026)

Documentação: [docs/METRICAS.md](docs/METRICAS.md) (regras e significado de cada número) e
[docs/HISTORICO-METRICAS.md](docs/HISTORICO-METRICAS.md#esquema-2-etapa-3) (esquema 2 do histórico).
Partiu do commit `63f984c` (Etapa 2), árvore limpa.

### O que mudou

1. **Zero x null** (`app/metrics.py`, formato 2 do `metrics.json`, `"schema_version": 2`):
   todos os `.get(..., 0)` / `int(... or 0)` foram trocados. Número que não veio = `null`, com o
   motivo em `field_status` (`missing`, `permission_denied`, `api_error`, `not_applicable`,
   `not_collected`); `metrics_status` por post diz se cada rede veio. Zero informado continua zero.
   Pontos corrigidos: `like_count`/`comments_count` do Instagram, `value` dos insights do Instagram,
   reações/comentários/compartilhamentos do Facebook, estatísticas e Analytics do YouTube.
2. **Visualizações do Facebook:** `views_source` (nome da métrica na API), `views_definition`
   (`fb_reels_total_plays`, `fb_reels_initial_plays`, `fb_video_views_3s`), `views_endpoint`;
   `<campo>_source` para viewers e tempos; `raw_video_insights` com todos os valores originais.
   Instagram e YouTube ganharam `views_definition` (`ig_views`, `yt_view_count`).
3. **Horário real:** cada post no `metrics.json` traz `scheduled_at` (UTC) e `published_at` por rede
   (UTC). O histórico (esquema 2) usa esses campos da própria coleta, não o estado atual.
4. **Histórico esquema 2** (`app/metrics_history.py`): `metrics_schema`, `published_at_source`,
   `metrics_status`, `time_flags` (`negative_age`, `invalid_published_at`, `age_from_schedule`,
   `published_far_from_schedule`), `scheduled_at` em UTC, `zero_is_reliable()`. `verify` aceita os
   esquemas 1 e 2. Nenhuma linha antiga reescrita.
5. **Cálculos** (`app/report.py`, `app/adapt.py`, `app/repost.py`, painel): `_n()` devolve `None`
   para ausência; somas/médias ignoram ausentes e dão `None` sem dados; `reach()` = só alcance do
   Instagram; `engagement()` = média por rede de curtidas + comentários (sem pesos, sem favorecer
   quem está em mais redes); tempo assistido sem a estimativa YouTube ← tempo médio do Facebook;
   visualizações mostradas por rede. A grade adaptativa não soma mais alcance com interações.
6. **Painel** (`dashboard/public/app.js`): mesmas regras (conferido com os mesmos casos em Python e
   Node); views por rede em "Todas as redes"; CSV sem `views_total`, com `facebook_views_source` e
   `facebook_views_3s`. Sem gráficos novos nem redesenho.

### Ajuste final de nomenclatura (pedido na aprovação)

- `reach()` aparece sempre como **alcance do Instagram** ("pessoas alcançadas no Instagram",
  "Alcance IG/post" no painel, "alcance zero no Instagram" na grade adaptativa), nunca como alcance geral.
- `engagement()` aparece como **interações médias por rede** (coluna "Interações por rede (média)" no
  teste A/B de ganchos, log do repost), deixando claro que é contagem, não taxa percentual.
- Só textos e docstrings mudaram; nenhuma conta foi alterada. Testes: 160, todos passando.

### Arquivos

- **Modificados:** `app/metrics.py`, `app/metrics_history.py`, `app/report.py`, `app/adapt.py`,
  `app/repost.py`, `dashboard/public/app.js`, `tests/test_core.py`, `tests/test_datas.py`,
  `tests/test_metrics_history.py`, `docs/HISTORICO-METRICAS.md`, `README.md`, este arquivo.
- **Criados:** `docs/METRICAS.md`, `tests/test_metrics_quality.py` (39 testes).
- **Não modificados:** `state/` (inclusive `metrics.json` e as 470.851 linhas do histórico),
  `config/settings.json`, workflows, grade, horários, publicação, `scripts/rebuild_metrics_history.py`.

### Testes

- `python -m unittest`: **160 testes, todos passando** (121 antes + 39 novos), executados de novo após
  o ajuste de nomenclatura.
- Testes existentes ajustados de propósito por mudança de regra: `scheduled_at` em UTC no esquema 2;
  objetos de rede com `null` + `field_status`; YouTube sem tempo médio não usa o do Facebook
  (`test_youtube_without_avg_does_not_borrow_facebook_avg`); no repost, post precisa de curtidas e
  comentários informados para concorrer.
- Os testes novos falham com o comportamento antigo (conferido: 18 de 25 falham ao reintroduzir o
  `_n`/coleta antigos em memória).
- `python -m app.metrics_history verify` no histórico real: íntegro (848 coletas, todas esquema 1).
- `python scripts/rebuild_metrics_history.py --dry-run --ref HEAD`: 0 registros novos (idempotente).
- `python -m app.report` e `--analysis` rodados com o `metrics.json` real (saída coerente);
  `python -m app.adapt`: sem ajuste (desligado).

### Limitações conhecidas

- **Histórico antigo:** zeros das linhas anteriores (todas com `metrics_schema` 1/esquema 1) não dá
  para separar de "não veio". Ficam como estão, marcados como ambíguos ao ler (`zero_ambiguo`).
- O `metrics.json` atual em `state/` ainda é do formato 1 até a próxima coleta real (não rodei coleta
  nem publicação). Até lá, painel e resumo leem zeros antigos como zeros.
- **Tamanho:** linhas do esquema 2 são ~40–60% maiores → ~200–230 MB de texto por mês.
- Definições das métricas de views do Facebook resumem a documentação da Meta; conferir lá.
- `shares` do Facebook ausente fica `null` (a API omite quando é zero, mas não diz).
- Tempo assistido somado ainda cresce com o número de redes em que o post saiu (é um total); a
  comparação justa por plataforma e por idade é da Etapa 6. Média de engajamento entre redes mistura
  públicos de tamanhos diferentes.
- Tempo assistido do YouTube segue indisponível sem o escopo `yt-analytics.readonly` (agora aparece
  como `permission_denied`, não como estimativa). Com isso o tempo assistido total caiu (ex.: análise
  de 28 dias: média 21,5 → 16,4 min por post) — é a remoção de números estimados, não queda real.
- Repost e grade adaptativa usam as contas novas, mas estão desligados em `config/settings.json`.

### Proposta separada (não implementada): horários históricos exatos

As linhas do esquema 1 usam o horário de publicação do estado atual. Dá para recuperar o horário
**da época** de cada coleta lendo, para cada commit de `state/metrics.json`, a versão de
`state/history.json` + `state/queue.json` do mesmo commit (`git show <commit>:state/queue.json`).
Como o histórico é append-only, isso **não** reescreveria as linhas: seria um arquivo à parte
(ex.: `state/metrics_history/corrections/published_at.jsonl`, por `collection_id` + post + rede) ou
uma reconstrução nova. Precisa do histórico completo do Git (este clone é raso). Aguarda autorização.

### Preparado para a Etapa 4

- Toda coleta nova diz por rede e por campo se o número veio e por quê: dá para medir cobertura de
  permissões (ex.: quantos posts sem `instagram_manage_insights`) sem confundir com desempenho.
- `zero_is_reliable()` e `metrics_schema` separam dados confiáveis dos antigos nas consultas.
- Idade por rede a partir do horário real da coleta, com `time_flags` para filtrar casos estranhos.

### Fora do escopo da Etapa 3 (não implementado de propósito)

Seguidores/inscritos; novas permissões do YouTube Analytics; retenção; gráficos novos; reestruturação
do relatório; comparações de 24 h / 7 dias; horários, grade, formatos e frequência de posts; repost e
grade adaptativa (só os cálculos que eles usam foram corrigidos); decisões automáticas; migração de
dados antigos.

## Etapa 2: histórico permanente de métricas (09/12/2026)

Documentação completa: [docs/HISTORICO-METRICAS.md](docs/HISTORICO-METRICAS.md).

### Como as métricas fluem

1. `scheduler/worker.js` (Cloudflare) dispara `.github/workflows/publish.yml`. O cron a cada 3 h é reserva.
2. Passo "Coletar métricas": `python -m app.metrics --out $RUNNER_TEMP/metrics.json`, com os posts com
   link dos últimos 60 dias, por Instagram, Facebook e YouTube.
3. Passo "Salvar métricas e ajustar a grade": laço de até 5 tentativas (fetch → reset → copia para
   `state/metrics.json` → **`python -m app.metrics_history append state/metrics.json`** → `app.adapt`
   → `git add state config` → commit "métricas ..." → push na `main`).
4. Persistência = commits na `main`. O runner não guarda nada entre execuções.

### O que foi criado/modificado

- **Criado** `app/metrics_history.py`: formato, gravação atômica e idempotente, `iter_records`,
  `verify`, `stats`, CLI `append|verify|stats`.
- **Criado** `scripts/rebuild_metrics_history.py`: reconstrução a partir das versões de
  `state/metrics.json` no Git, com `--dry-run`.
- **Criado** `tests/test_metrics_history.py`: 21 testes.
- **Criado** `docs/HISTORICO-METRICAS.md` e este `STATUS-PROJETO.md`.
- **Criado** `state/metrics_history/`: histórico reconstruído (61 arquivos diários + `collections.jsonl`).
- **Modificado** `.github/workflows/publish.yml`: uma chamada `append` depois de copiar o metrics.json
  (falha só gera aviso).
- **Modificado** `README.md`: estrutura, comandos e link para a documentação.
- **Não modificado:** `app/metrics.py`, `state/metrics.json`, relatório, painel, grade e publicação.

### Resultado da reconstrução

- 848 versões de `state/metrics.json` na `main`, 848 processadas, 0 com erro.
- Todas tinham `updated_at`: 0 datas estimadas.
- 470.851 registros (Instagram 121.479 · Facebook 218.975 · YouTube 130.397) de 566 publicações.
- Período: 2026-10-10T10:25:30Z → 2026-12-09T05:43:54Z (o primeiro commit de métricas é de 10/10).
- 164 registros sinalizados: 131 com `metrics: null` e 33 com idade negativa (ver limitações). Todos
  guardados como vieram.
- ~197 MB em texto (~11 MB comprimidos no Git). Maior arquivo diário: 6,4 MB.
- Segunda execução: 0 registros novos (idempotente). `verify`: íntegro.

### Validação da persistência

Num sandbox com remoto bare e checkouts rasos, como o `actions/checkout`, o script do passo do
`publish.yml` foi executado como está. Resultados:

1. Coleta nova: 1.058 registros, commit e push.
2. Mesma coleta de novo: "já estava no histórico" e "Nada para salvar".
3. Coleta seguinte com números iguais: 1.058 registros novos.
4. Checkout limpo depois: as 2 coletas `live` estão lá e `verify` dá íntegro.

### Pendências da Etapa 2 (registro)

- O histórico foi reconstruído até o commit `91d70de` (métricas de 2026-12-09 05:43). As coletas
  que entrarem na `main` antes deste código serão recuperadas rodando de novo
  `python scripts/rebuild_metrics_history.py` (idempotente) logo antes do commit ou depois do merge.
- O CI (`ci.yml`) roda os testes novos. Eles precisam do `git`, que já existe no runner.

### Limitações conhecidas

- Crescimento de ~150 MB de texto por mês, que pesa no checkout de cada execução. Opções futuras:
  comprimir meses fechados ou usar uma branch própria.
- `published_at` vem do estado atual. 2 posts de 11/10 (bug antigo do cron) dão idade negativa em coletas antigas.
- Só Instagram, Facebook e YouTube têm métricas.

### Preparado para a Etapa 3

- Série temporal por post × rede × coleta, com idade em horas: dá para comparar posts na mesma idade
  (ex.: 24 h, 72 h, 7 dias), por formato e rede, além dos 60 dias.
- `iter_records()` para filtrar por post, rede e período. O índice tem os avisos (`notes`) de cada
  coleta, útil para saber quando faltava permissão.
- As linhas guardam o valor original, então a próxima etapa pode tratar zero e null sem perder nada.

### Fora do escopo da Etapa 2 (não implementado de propósito)

Distinção zero/null; cálculos de alcance/engajamento; visualizações do Facebook; YouTube Analytics;
seguidores/inscritos; relatório; painel; grade, horários, formatos e quantidade de posts; decisões
automáticas novas.
