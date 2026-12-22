# Métricas: o que cada número significa (Etapa 3)

Regras de confiabilidade usadas na coleta (`app/metrics.py`), no histórico
(`app/metrics_history.py`), no resumo semanal (`app/report.py`), na grade adaptativa
(`app/adapt.py`), no repost (`app/repost.py`) e no painel (`dashboard/public/app.js`, aba Métricas).

Seguidores e inscritos das contas (Etapa 4) têm regras próprias, no mesmo espírito (ausência ≠ zero,
precisão registrada, sem soma entre redes): [CRESCIMENTO-CONTAS.md](CRESCIMENTO-CONTAS.md).

**Objetivo:** guardar só o que as APIs realmente informaram. Nenhum número é preenchido, e um
indicador sem dados aparece como indisponível ("—"), não como zero.

## 1. Zero x null

Desde o formato 2 do `metrics.json` (`"schema_version": 2` no topo do arquivo):

| Situação | Valor gravado | `field_status` do campo |
|---|---|---|
| A API devolveu o número (inclusive 0) | o número | (não aparece = `available`) |
| A chamada funcionou, mas o número não veio (campo ausente, `value` ausente ou `null`) | `null` | `missing` |
| O token não tem a permissão/escopo | `null` | `permission_denied` |
| A chamada falhou (erro, limite, rede) | `null` | `api_error` |
| Não existe para esse tipo de mídia (ex.: tempo assistido de imagem no Instagram) | `null` | `not_applicable` |
| O sistema não pede esse número (ex.: views de imagem do Instagram; compartilhamentos no endpoint de vídeos do Facebook) | `null` | `not_collected` |

Exemplo de um Reel sem a permissão de insights:

```json
"instagram": {"likes": 0, "comments": 2, "reach": null, "saved": null, "shares": null, "views": null,
              "total_interactions": null, "avg_watch_s": null, "watch_time_s": null,
              "views_definition": "ig_views",
              "field_status": {"reach": "permission_denied", "saved": "permission_denied", "...": "..."}}
```

Situação da rede inteira, por post, em `metrics_status`:

```json
"metrics_status": {"instagram": "available", "facebook": "api_error", "youtube": "permission_denied"}
```

`available` = a rede devolveu o objeto do post (mesmo que alguns campos sejam `null`). Se não, o
objeto da rede continua `null` (como antes) e o motivo fica aqui: `missing` (a lista da API não
trouxe o post), `api_error`, `permission_denied` ou `not_collected` (rede sem token configurado).

Campos esperados por rede:

| Rede | Campos |
|---|---|
| Instagram (Reels) | likes, comments, reach, saved, shares, views, total_interactions, avg_watch_s, watch_time_s |
| Instagram (Reels do teste de abertura do quiz) | os de cima + `skip_rate` (% de visualizações puladas nos 3 primeiros segundos, `reels_skip_rate`; ausente se a API não informar) |
| Instagram (imagem/carrossel, FEED) | likes, comments, reach, saved, shares, total_interactions (+ views `not_collected`, avg_watch_s/watch_time_s `not_applicable`) |
| Facebook (post de imagem/link) | likes (reações), comments, shares |
| Facebook (vídeo publicado pelo sistema) | likes, comments, views, views_3s, viewers, complete_views, avg_watch_s, watch_time_s (+ shares `not_collected`) |
| YouTube | views, likes, comments, avg_watch_s, watch_time_s |

Observações de API (comportamento conhecido, registrado sem converter em zero):

- Facebook `/posts`: a Graph API omite `shares` quando não houve compartilhamento. Fica `null`
  (`missing`): pode significar zero, mas a API não disse.
- YouTube: `likeCount` some quando as curtidas estão ocultas; `commentCount`, quando os comentários
  estão desligados. Ficam `null`. As contagens vêm como texto (`"0"`) e viram número (0 é 0).
- YouTube Analytics (tempo assistido) exige o escopo `yt-analytics.readonly`. Sem ele, `avg_watch_s`
  e `watch_time_s` ficam `null` com `permission_denied` (não foi pedida permissão nova nesta etapa).

## 2. Visualizações: cada rede conta de um jeito

As visualizações **não são a mesma unidade** nas três redes. Cada objeto com views diz qual é:

| Rede | `views_definition` | Origem |
|---|---|---|
| Instagram | `ig_views` | métrica `views` de `GET /{media-id}/insights` |
| YouTube | `yt_view_count` | `statistics.viewCount` de `GET /youtube/v3/videos` |
| Facebook | `fb_reels_total_plays` | `fb_reels_total_plays`: reproduções do Reel, contando repetições |
| Facebook | `fb_reels_initial_plays` | `blue_reels_play_count`: reproduções iniciais do Reel, sem repetições |
| Facebook | `fb_video_views_3s` | `total_video_views`: visualizações de 3 s ou mais |

As definições do Facebook resumem a documentação da Graph API da Meta (Video Insights / Reels). Ao
interpretar, confira a documentação atual da Meta.

No Facebook, `views` continua escolhendo a primeira métrica disponível nessa ordem (para a série
continuar comparável com o histórico), mas agora com a origem registrada:

```json
"facebook": {"views": 120, "views_source": "fb_reels_total_plays",
             "views_definition": "fb_reels_total_plays",
             "views_endpoint": "GET /{video-id}/video_insights",
             "views_3s": 130, "viewers": 80, "viewers_source": "post_impressions_unique",
             "avg_watch_s": 4.3, "avg_watch_s_source": "total_video_avg_time_watched",
             "raw_video_insights": {"fb_reels_total_plays": 120, "total_video_views": 130,
                                    "post_impressions_unique": 80, "total_video_avg_time_watched": 4300}}
```

- `views_3s` só vem de `total_video_views`; nunca é copiado de outra definição.
- `raw_video_insights` guarda **todos** os valores numéricos que a API devolveu, separados, nas
  unidades originais (tempos em milissegundos). Se várias definições vierem juntas, todas ficam ali.
- `viewers`, `avg_watch_s` e `watch_time_s` também têm mais de um nome possível na API; o usado fica
  em `<campo>_source`. Atenção: `post_impressions_unique` é alcance da publicação, não pessoas que
  viram 3 s; o `viewers_source` mostra qual foi.

## 3. Horários

Cada post no `metrics.json` (formato 2) traz:

- `scheduled_at`: horário previsto (`publish_at` do post, com o sorteio de minutos; sem ele, data +
  hora da grade), no fuso do projeto, convertido para **UTC**.
- `published_at`: `{rede: horário real do envio}`, em UTC, lido do campo `published` que o
  `app.publish` grava no momento do envio. Cada rede tem o seu (um post pode sair em horários
  diferentes em cada rede). Valor que não dá para interpretar é guardado como veio.

O histórico usa esses campos **da própria coleta** para `published_at` e `age_hours`. Ver
[HISTORICO-METRICAS.md](HISTORICO-METRICAS.md#esquema-2-etapa-3).

## 4. Indicadores (resumo semanal, painel, grade e repost)

| Indicador | Regra |
|---|---|
| `_n(v)` | o número ou `None`. Zero continua zero; ausência continua `None` |
| Somas e médias | só com os números presentes. Nenhum presente → `None` ("—"/"indisponível") |
| **Tempo assistido** (indicador principal) | por rede: total informado (`watch_time_s` > 0) ou views × `avg_watch_s` **da própria rede**; soma das redes onde foi medido. **Sem estimativa entre redes** (o YouTube sem tempo médio não usa o do Facebook). Nenhuma rede mediu → `None` |
| **Visualizações** | mostradas **por rede** (FB / IG / YT). A soma bruta das redes só é usada como volume mínimo de dados na análise de formatos (`MIN_TOTAL_VIEWS`) e é dita como tal |
| **Alcance do Instagram** (`reach`) | só pessoas alcançadas no Instagram; **não é alcance geral** (Facebook e YouTube não entram). Visualizações não são alcance. Nos textos aparece sempre como "alcance do Instagram" / "Alcance IG" |
| **Interações** (`interactions`) | curtidas + comentários numa rede; `None` se a rede não informou os dois (soma parcial não se passa por completa) |
| **Engajamento** (`engagement`) = interações médias por rede | média, entre as redes com dado, das interações por rede. É uma **contagem**, não uma taxa percentual (não divide por alcance nem seguidores); nos textos aparece como "interações médias por rede". Média e sem pesos: o post que saiu em mais redes não ganha só por isso. `social_engagement` = o mesmo só com Instagram + Facebook |
| Grade adaptativa | "alcance zero" = alcance do Instagram 0 **e** nenhuma curtida/comentário no Instagram nos posts medidos; post sem alcance informado não conta. A comparação entre formatos usa só o alcance médio (não soma pessoas com interações) |
| Repost | maior engajamento; post sem dado não concorre; empate pelo alcance do Instagram |

O painel (JavaScript) usa as mesmas regras. Em "Todas as redes", as colunas de views mostram cada rede
separada; o CSV não tem mais `views_total` e ganhou `facebook_views_source` e `facebook_views_3s`.

### Limitações conhecidas destes indicadores

- **Tempo assistido somado** ainda é maior para o post que saiu em mais redes (é um total de
  atenção, não uma taxa). A comparação justa por plataforma e por idade fixa é da Etapa 6.
- Médias de engajamento entre redes diferentes misturam públicos de tamanhos diferentes.
- `metrics.json` antigos (sem `schema_version`) têm zeros que podem ser "não veio". O painel e o
  resumo leem só o `metrics.json` atual, que já é do formato 2 a partir da primeira coleta nova.
