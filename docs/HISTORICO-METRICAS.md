# Histórico permanente de métricas

O `state/metrics.json` continua igual: é sobrescrito a cada coleta e só cobre os posts dos últimos
60 dias. É o que o painel, o resumo semanal, o repost e a grade adaptativa leem.

Ao lado dele, `state/metrics_history/` guarda **cada observação de cada publicação em cada coleta**,
para sempre, só acrescentando linhas. Código: `app/metrics_history.py`.

Seguidores e inscritos das contas ficam num histórico separado, `state/account_metrics_history/`
(Etapa 4): [CRESCIMENTO-CONTAS.md](CRESCIMENTO-CONTAS.md).

## Arquivos

```
state/metrics_history/
  collections.jsonl          1 linha por coleta (índice)
  2026-10/2026-10-10.jsonl   1 linha por post × rede × coleta, das coletas feitas nesse dia (UTC)
  2026-11/...
  2026-12/...
```

- **Pasta por mês, arquivo por dia.** Cada coleta grava cerca de 1.000 linhas e há cerca de 14
  coletas por dia (≈ 5 MB/dia). Um arquivo por mês (`AAAA-MM.jsonl`) passaria de 100 MB, o limite
  por arquivo do GitHub, e o push das métricas passaria a falhar. O maior arquivo diário chegou a ~14 MB;
  gravando só o que muda (desde 22/12/2026), fica em ~3 MB.
- O dia do arquivo é a **data da coleta** (UTC), não a data de publicação.

### Linha de observação (`AAAA-MM/AAAA-MM-DD.jsonl`)

| Campo | O que é |
|---|---|
| `schema_version` | versão do formato da linha: `1` (Etapa 2) ou `2` (Etapa 3, ver abaixo) |
| `collection_id` | identificador da coleta: hash do conteúdo do metrics.json daquela coleta |
| `collected_at` | horário da coleta (UTC) |
| `collected_at_estimated` | `false` = horário real (`updated_at` do metrics.json); `true` = horário do commit, usado só se faltar `updated_at` |
| `post_id` | ID do post (o mesmo de `state/history.json`) |
| `format` | tipo do post (`verse`, `quiz`, `truefalse`, `fill`, `curiosity`, `book`) |
| `platform` | `instagram`, `facebook` ou `youtube` (as redes que o `app.metrics` mede) |
| `published_at` | horário real do envio para essa rede (UTC), ou `null`. Esquema 2: lido do metrics.json da própria coleta |
| `scheduled_at` | horário previsto, ou `null`. Esquema 1: data + hora da grade com fuso de Brasília (`2026-11-30T07:00-03:00`); esquema 2: `publish_at` em UTC (`2026-11-30T10:03:00+00:00`) |
| `age_hours` | idade do post na coleta, em horas (`collected_at` − referência) |
| `age_basis` | referência da idade: `published_at` (real), `scheduled_slot` (sem horário real) ou `null` |
| `repost_of` | só nos reposts: o post original |
| `metrics` | o objeto da rede **exatamente como estava** no metrics.json (zeros, `null` e campos ausentes preservados) |

### Esquema 2 (Etapa 3)

Linhas gravadas a partir da Etapa 3 têm `schema_version: 2` e mais estes campos:

| Campo | O que é |
|---|---|
| `metrics_schema` | formato do metrics.json de onde a linha veio: `1` = antigo (zero pode ser "não veio"), `2` = zero é zero e ausência é `null` com motivo (`docs/METRICAS.md`) |
| `published_at_source` | `collection` (horário gravado no metrics.json da coleta), `state_lookup` (metrics.json antigo: horário do estado atual de history/queue, como no esquema 1) ou `null` (sem horário real) |
| `metrics_status` | situação da rede nessa coleta (`available`, `missing`, `permission_denied`, `api_error`, `not_collected`), ou `null` em coleta antiga |
| `time_flags` | avisos de horário, sem corrigir nada: `negative_age` (coleta antes da publicação), `invalid_published_at` (horário ilegível), `age_from_schedule` (idade pelo horário previsto), `published_far_from_schedule` (real e previsto a mais de 6 h) |
| `published_at_raw` | só quando o horário real não pôde ser lido: o valor como veio |

`age_hours` negativo nunca vira zero. `metrics_history.zero_is_reliable(linha)` diz se um zero da
linha foi de fato informado pela API (`metrics_schema` ≥ 2).

**Compatibilidade:** as linhas do esquema 1 continuam como estão (não são reescritas) e o `verify`
aceita os dois esquemas, conferindo os campos obrigatórios de cada um. Coletas antigas que entrarem
depois pela reconstrução do Git saem no esquema 2, mas com `metrics_schema: 1` e
`published_at_source: "state_lookup"`, então dá para separá-las. `inconsistencies()` sinaliza
`zero_ambiguo` e `publicacao_pelo_estado_atual` nesses casos.

Título, gancho e links não se repetem em cada linha: estão em `state/history.json`, que guarda os
posts publicados (junte por `post_id`).

### Linha do índice (`collections.jsonl`)

`collection_id`, `collected_at`, `collected_at_source` (`updated_at` ou `commit_time`),
`collected_at_estimated`, `metrics_schema` (esquema 2), `source` (`live` = coleta do workflow; `git_backfill` = reconstruída do Git),
`source_commit` (commit de onde a versão foi lida, nas reconstruídas), `source_run`
(`GITHUB_RUN_ID/tentativa`, nas coletas ao vivo), `file`, `posts`, `records`, `unchanged` (desde 22/12/2026), `notes` (avisos da coleta).

## Regras

- **Só acrescenta.** Linhas gravadas nunca são alteradas nem apagadas, e nada é removido por idade.
- **Nada é reinterpretado.** As métricas são copiadas como vieram. Desde a Etapa 3 a própria coleta
  distingue zero de "não veio" (`docs/METRICAS.md`); as linhas antigas não são corrigidas.
- **Sem duplicação.** A mesma coleta (mesmo `collection_id`) nunca entra duas vezes: nem em novas
  tentativas do workflow, nem ao reconstruir do Git uma coleta que já entrou ao vivo.
- **Só o que mudou (desde 22/12/2026).** Dentro do arquivo do dia, a leitura igual à última linha do mesmo
  post × rede não é gravada de novo: vale a última linha. O índice registra toda coleta, com `records`
  (linhas gravadas) e `unchanged` (leituras iguais). A primeira coleta do dia entra inteira, então cada arquivo
  se lê sozinho. Coleta recuperada do Git mais velha que a última do arquivo também entra inteira. Até
  21/12/2026 toda leitura foi gravada, mesmo igual. Limite: se um post some da coleta no meio do dia, isso não
  se distingue de "sem mudança" (falha de rede não é esse caso: ela muda a situação e é gravada).
- **Gravação atômica.** O arquivo novo é escrito ao lado e trocado de uma vez (`os.replace`), então
  uma falha no meio não deixa linha pela metade. Se o índice falhar depois dos registros, a próxima
  gravação completa o índice sem duplicar os registros. Um arquivo com a última linha incompleta
  nunca é sobrescrito: a gravação para com erro.

## Coletas novas (produção)

No `.github/workflows/publish.yml`, passo **"Salvar métricas e ajustar a grade"**, logo depois de
copiar a coleta para `state/metrics.json`:

```bash
python -m app.metrics_history append state/metrics.json || echo "::warning::..."
```

- A persistência é a mesma do metrics.json: o passo faz `git add state config`, commit e push para a
  `main`. O armazenamento local do runner não é usado entre execuções.
- Nas tentativas do laço (fetch → `reset --hard` → copiar → gravar → push), cada tentativa parte da
  versão da `main` e grava de novo; se a coleta já estiver lá, é pulada.
- Se a gravação do histórico falhar, o metrics.json é salvo assim mesmo (aviso no log). Como cada
  metrics.json fica no Git, a coleta perdida volta com a reconstrução abaixo.

## Reconstrução a partir do Git

`scripts/rebuild_metrics_history.py` percorre todas as versões de `state/metrics.json` na `main`
(da mais antiga para a mais nova) e grava cada uma como coleta `git_backfill`, com o commit de origem.

```bash
git fetch --unshallow origin main        # só se o clone for raso (o script avisa)
python scripts/rebuild_metrics_history.py --dry-run   # simulação: versões, registros, período, tamanho
python scripts/rebuild_metrics_history.py             # grava e confere a integridade
```

Opções: `--ref` (padrão `origin/main`, ou `main`), `--path` (padrão `state/metrics.json`), `--json`.
Pode rodar quantas vezes quiser: só entra o que falta. Use também para preencher coletas que
ficaram fora do histórico (ex.: commits feitos na `main` antes deste código entrar nela).

## Consultas e conferência

```bash
python -m app.metrics_history stats     # coletas, registros, período, tamanho
python -m app.metrics_history verify    # JSON válido, campos, arquivo certo, sem repetição, índice batendo
```

Em Python: `metrics_history.iter_records(post_id=..., platform=..., start="2026-11-01", end=...)`.

## Limitações conhecidas

- **Tamanho.** A reconstrução de 10/10 a 09/12/2026 ocupa ~197 MB em texto (~11 MB comprimidos no
  Git). No ritmo atual, são ~150 MB de texto por mês. Isso pesa no checkout de cada execução do
  Actions, que baixa a árvore inteira. Se pesar, dá para comprimir os meses fechados (`.jsonl.gz`)
  ou mover o histórico para uma branch própria.
- **Esquema 1: `published_at` vem do estado atual** (`history.json`/`queue.json`), não do estado da
  época. Em 2 posts de 11/10/2026, refeitos com o mesmo ID pelo bug do cron (veja
  `scripts/recover_history.py`), o horário de publicação é posterior ao de coletas antigas: 33 linhas
  com `age_hours` negativo, guardadas como estão. Desde a Etapa 3 (esquema 2) o horário vem do
  metrics.json da própria coleta.
- **Tamanho no esquema 2:** cada linha ficou ~40–60% maior (campos de qualidade, `field_status`,
  origem das views do Facebook e `raw_video_insights`): ~200–230 MB de texto por mês no ritmo atual.
- **131 linhas com `metrics: null`** (7 coletas antigas): a rede tinha link, mas a API não devolveu
  números. Ficam `null`, sem inventar valores.
- O app só mede Instagram, Facebook e YouTube. Stories, TikTok, Kwai e WhatsApp não têm métricas.
- A reconstrução só enxerga o que foi commitado. Coletas que nunca chegaram à `main` (push que falhou
  5 vezes) não existem em lugar nenhum.
