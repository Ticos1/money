# Status do projeto: Palavra Diária

Arquivo de continuidade entre sessões. Leia este arquivo antes de mexer no projeto: ele resume o que
já foi auditado e implementado, para não ser preciso refazer a auditoria geral.

## Etapas

| Etapa | Situação | Resumo |
|---|---|---|
| 1. Auditoria técnica | ✅ concluída e aprovada | Mostrou que é preciso guardar todas as observações históricas antes de otimizar |
| 2. Histórico permanente de métricas | ✅ implementada (aguardando avaliação, sem commit) | `state/metrics_history/` + reconstrução do Git + coleta integrada ao `publish.yml` |
| 3. em diante | ⏸ não autorizadas | Ver "Fora do escopo da Etapa 2" abaixo |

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

### Pendências para quando o commit for autorizado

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
