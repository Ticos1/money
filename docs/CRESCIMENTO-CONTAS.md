# Crescimento das contas (Etapa 4)

Série histórica permanente de **seguidores do Facebook**, **seguidores do Instagram** e **inscritos do
YouTube**, coletada uma vez por dia. Serve para descobrir, com o tempo, qual plataforma está
construindo mais audiência. Código: `app/account_metrics.py`. Painel: aba **Métricas**, seção
**Crescimento das contas**.

O histórico começa na primeira coleta depois desta etapa. **Não existe dado anterior e nada foi
reconstruído ou estimado.**

## 1. O que é coletado

| Plataforma | Métrica gravada | Endpoint | Definição | Precisão |
|---|---|---|---|---|
| Facebook | `followers_count` | `GET /{page-id}?fields=followers_count` (Graph API v25.0, token da Página) | Seguidores da Página ("Number of page followers") | `exact` (inteiro informado; a Meta não documenta arredondamento) |
| Instagram | `followers_count` | `GET /{ig-user-id}?fields=followers_count` (Graph API v25.0, token da Página) | Total de contas que seguem o perfil profissional | `exact` |
| YouTube | `subscriber_count` | `GET /youtube/v3/channels?part=id,statistics&mine=true` | Inscritos do canal (`statistics.subscriberCount`) | `exact` abaixo de 1.000; `rounded_down_3_significant_figures` a partir de 1.000 |
| YouTube | `channel_view_count` | mesma chamada (sem custo extra) | Visualizações somadas do canal (`statistics.viewCount`); indicador secundário, não aparece nos cards | `exact` |

Custo por dia: 1 chamada `/me` (descoberta da Página, como já fazia a publicação) + 1 chamada por conta
da Meta; 1 renovação de token + 1 chamada `channels.list` (1 unidade de cota) no YouTube.

### O que NÃO é cada número

- **Facebook:** `followers_count` não é `fan_count`. `fan_count` = "pessoas que curtiram a Página"; na
  documentação atual, em Páginas da Nova Experiência ele devolve o próprio `followers_count`, então não
  é um indicador independente e **não é coletado**. Também não são "novos seguidores" nem "novas curtidas".
- **Instagram:** `followers_count` é o total atual. Não é quantos seguiram no período.
- **YouTube:** é a contagem pública arredondada (ver abaixo), não a contagem exata do YouTube Studio.
- **Variação líquida não é ganho nem perda:** +12 entre dois dias pode ser 30 novos e 18 que saíram.
  Novos seguidores e deixaram de seguir são outras métricas (seção 6).
- **Sem soma entre redes:** não existe "total de seguidores". Cada plataforma é uma série separada.

## 2. Precisão do YouTube (importante)

Desde 10/09/2019 a YouTube Data API devolve `subscriberCount` **arredondado para baixo a três
algarismos significativos** quando passa de 1.000 (ex.: 123.456 → 123.000). Só o YouTube Studio mostra
o número exato. Por isso:

- cada linha grava `precision` (`exact` ou `rounded_down_3_significant_figures`);
- o valor real de uma contagem arredondada está em `[v, v + passo − 1]` (passo = 10^(dígitos − 3));
  ex.: 12.300 → entre 12.300 e 12.399;
- toda variação traz `delta_min`/`delta_max` (faixa possível) e `conclusive`: se a faixa inclui o zero,
  **não dá para dizer se cresceu ou caiu** e o painel mostra "inconclusivo";
- no painel o valor aparece como "≈ 12.300" com o aviso de arredondamento.

`hiddenSubscriberCount = true` (contagem oculta ao público): como a consulta é feita pelo dono do canal
(`mine=true`), a API ainda devolve o número; a linha fica `available` com `hidden_publicly: true`. Se o
número não vier, a linha fica `status: "hidden"`, sem valor.

## 3. Histórico (`state/account_metrics_history/AAAA-MM.jsonl`)

1 linha por **plataforma × métrica × coleta**, arquivo por mês da data de observação (são ~4 linhas por
dia, ~120 por mês: o arquivo mensal fica pequeno). Só acrescenta: nenhuma linha é alterada ou apagada.

| Campo | O que é |
|---|---|
| `schema_version` | versão do formato da linha (1) |
| `record_id` | identificador único da linha (hash de coleta + plataforma + métrica) |
| `collection_id` | identificador da coleta (hash do horário + execução do Actions + plataformas) |
| `observation_date` | data da observação no fuso do projeto (`America/Sao_Paulo`) |
| `timezone` | fuso usado na data |
| `collected_at` | horário da coleta, UTC |
| `platform` | `facebook`, `instagram` ou `youtube` |
| `account_id` | ID da Página, do perfil do Instagram ou do canal (sem credenciais) |
| `metric` | `followers_count`, `subscriber_count` ou `channel_view_count` |
| `value` | o número informado, ou `null` quando não veio |
| `status` | `available`, `missing`, `permission_denied`, `api_error`, `not_configured`, `not_applicable`, `hidden` |
| `status_detail` | motivo curto quando não veio (mensagem da API, sem tokens) |
| `definition`, `source`, `endpoint` | significado do número, API e chamada usadas |
| `precision` | `exact`, `rounded_down_3_significant_figures` ou `null` (sem valor) |
| `hidden_publicly` | só YouTube: a contagem está oculta ao público |
| `source_run` | `GITHUB_RUN_ID/tentativa` da execução que coletou |

Exemplo:

```json
{"schema_version":1,"record_id":"9f2c…","collection_id":"a41b…","observation_date":"2026-12-11",
 "timezone":"America/Sao_Paulo","collected_at":"2026-12-11T09:07:41+00:00","platform":"youtube",
 "account_id":"UC…","metric":"subscriber_count","value":12300,"status":"available",
 "definition":"Inscritos do canal (statistics.subscriberCount)…","source":"YouTube Data API v3 (channels.list)",
 "endpoint":"GET /youtube/v3/channels?part=statistics&mine=true",
 "precision":"rounded_down_3_significant_figures","source_run":"123/1","hidden_publicly":false}
```

Regras:

- **Ausência nunca vira zero.** Falha = `value: null` + motivo. Zero só quando a API informou zero.
- **Coleta fracassada não é contagem:** `append` e `verify` recusam linha sem sucesso com valor.
- **Idempotente:** linha com `record_id` já gravado é pulada (novas tentativas do laço de push).
- **Gravação atômica** (mesma rotina do histórico de métricas dos posts): arquivo com a última linha
  incompleta nunca é sobrescrito.

### Resumo para o painel (`state/account_metrics.json`)

Derivado do histórico e sobrescrito a cada gravação: por plataforma, a última contagem válida, a
última tentativa (com o status), as variações de 7 e 30 dias, a série diária e as variações entre
observações consecutivas. Pode ser refeito a qualquer momento com `python -m app.account_metrics summary`.

## 4. Cálculo do crescimento

1. **Contagem atual:** a última observação `available` da plataforma.
2. **Série diária:** uma observação válida por dia (a última do dia). Falhas ficam de fora (nunca como
   zero). Se o `account_id` mudar, só a conta mais recente entra.
3. **Variação entre observações** (`deltas`): `delta` = valor novo − valor anterior, com `days`
   (dias de calendário entre as datas), `hours` (entre as coletas), `daily` (só `true` com 1 dia de
   diferença: uma lacuna de 4 dias **não** é crescimento diário), `exact`, `delta_min`, `delta_max`,
   `conclusive`. Variações negativas aparecem como negativas.
4. **Variação em 7 e 30 dias** (`change_7d`, `change_30d`): da última observação de até N dias antes
   da mais recente até a mais recente. Se houver lacuna e a observação-base for mais antiga, `days`
   mostra o intervalo real e `interval_exceeds_window: true` (o painel escreve "em 9 dias"). Sem
   observação tão antiga: `status: "insufficient_history"`, sem valor, e à parte (`partial`) a variação
   desde a primeira observação com o número real de dias.

Exemplo: 1.000 → 1.012 → 1.019 = +12, +7; acumulado +19.

## 5. Frequência e GitHub Actions

Passo **"Coletar seguidores e inscritos (1x por dia)"** em `.github/workflows/publish.yml`, logo depois
de "Salvar métricas e ajustar a grade" e antes do resumo semanal. Nenhum workflow novo, nenhuma
execução nova: o `publish.yml` já roda várias vezes por dia (disparado pelo Worker a cada post e para
renovar métricas a partir das 06:00, mais o cron de reserva a cada 3 h).

- `collect` só chama as APIs se: já passou das **06:00** (fuso do projeto) **e** a plataforma ainda
  não tem resultado hoje no histórico. Nas outras execuções do dia escreve "coleta de hoje já feita" e
  não faz nenhuma chamada. Antes das 06:00 (ex.: cron de reserva à meia-noite) também não coleta, para
  a hora da observação ficar parecida todos os dias.
- **Resultado final do dia:** `available`, `permission_denied`, `not_configured`, `hidden`,
  `not_applicable` (não adianta repetir sem ação humana). **Erro passageiro** (`api_error`, `missing`):
  a plataforma volta a ser coletada nas execuções seguintes do mesmo dia, até 3 tentativas. As outras
  plataformas não são recoletadas (retomada após falha parcial).
- Gravação: laço de 5 tentativas igual aos outros passos (fetch → `reset --hard` → `append` → commit
  "seguidores …" → push na `main`). Persistência = commit na `main` (checkout limpo enxerga tudo).
- O passo tem `continue-on-error` e sai com aviso se algo falhar: **não afeta a publicação** (que já
  foi salva antes) nem as métricas dos posts. Se o push falhar 5 vezes, nada é gravado e a próxima
  execução coleta de novo (o histórico não tem a coleta, então ela continua "devida").
- Usa os mesmos segredos já existentes (`META_ACCESS_TOKEN`, `META_PAGE_ID`, `YT_CLIENT_ID`,
  `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN`). Nenhum segredo, token ou permissão foi alterado.

## 6. Indicadores adicionais (não implementados nesta etapa)

| Indicador | Onde | Permissão | Situação |
|---|---|---|---|
| Novos seguidores / deixaram de seguir (Instagram) | `GET /{ig-user-id}/insights?metric=follows_and_unfollows&period=day&metric_type=total_value&breakdown=follow_type` | `instagram_manage_insights` (o token atual tem: o alcance dos posts já é coletado) | **Disponível com as permissões atuais.** Limites: não vem com menos de 100 seguidores; atraso de até 48 h; sem dado a API devolve vazio, não zero. Candidato à Etapa 5 |
| Seguidores ganhos por dia (Instagram, `follower_count`) | insights do IG User | `instagram_manage_insights` | Citado só nas limitações da documentação atual (indisponível com menos de 100 seguidores); definição/período não confirmados. Etapa 5 |
| Novos seguidores / deixaram de seguir (Facebook) | Page Insights: `page_daily_follows_unique`, `page_daily_unfollows_unique` (`day`, `week`, `days_28`) | `read_insights` + `pages_read_engagement` (o token atual tem `read_insights`: as views dos vídeos já vêm) | **Provavelmente disponível**, mas a documentação marca `page_daily_follows_unique` como "Not defined", ambos são estimados, e avisa de novas descontinuações em 15/06/2026 sem dizer quais. Verificar antes de usar. Etapa 5 |
| `page_fans`, `page_fan_adds`, `page_fan_removes` (Facebook) | Page Insights | — | **Descontinuadas** em 15/11/2025 em todas as versões (substituta: `page_follows`). Não usar |
| `page_follows` (Facebook) | Page Insights | `read_insights` | Equivale ao total de seguidores (follows − unfollows); redundante com `followers_count` |
| Inscritos ganhos / perdidos (YouTube) | YouTube Analytics `subscribersGained`, `subscribersLost` | `yt-analytics.readonly` (o token atual **não** tem) | Exige token novo: **Etapa 5** |
| Contagem exata de inscritos (YouTube) | só no YouTube Studio | — | A API pública não oferece. A Analytics (ganhos − perdidos) permite reconstruir variação exata a partir da Etapa 5 |

## 7. Consultar os dados

```bash
python -m app.account_metrics show                     # séries e variações de 7/30 dias, por rede
python -m app.account_metrics show --platform youtube
python -m app.account_metrics verify                   # integridade do histórico
python -m app.account_metrics summary                  # refaz state/account_metrics.json
python -m app.account_metrics collect --out c.json --force   # coleta manual (precisa dos segredos)
python -m app.account_metrics append c.json                  # grava a coleta manual
```

Em Python: `account_metrics.load_records()`, `series(records, "instagram")`, `deltas(pontos)`,
`window_change(pontos, 7)`.

## 8. Limitações

- Histórico só a partir da primeira coleta (sem dados anteriores, sem reconstrução).
- YouTube arredondado a 3 algarismos a partir de 1.000: pequenas variações ficam invisíveis.
- Meta: `followers_count` não tem arredondamento documentado, mas também não tem garantia de
  "tempo real"; a data/hora gravada é a da consulta.
- A primeira execução depois das 06:00 depende do Worker/cron; se o Actions não rodar num dia, esse dia
  fica sem observação e a próxima variação mostra o intervalo real (não é tratada como diária).
- Dentro de um mesmo dia, se uma plataforma só der certo na 2ª ou 3ª tentativa, o horário daquela
  observação será mais tarde (registrado em `collected_at`).
- `fan_count` não é coletado (semântica ambígua nas Páginas da Nova Experiência).
