"""Coleta métricas dos posts publicados (Instagram, Facebook e YouTube).

  python -m app.metrics --out metrics.json

Roda junto da publicação (GitHub Actions) e grava state/metrics.json, que o
painel mostra na aba "Métricas". Tudo pelas APIs oficiais e com os mesmos
tokens já configurados. Se faltar alguma permissão (ex.: alcance/salvamentos do
Instagram precisam de instagram_manage_insights; visualizações e tempo médio dos
vídeos do Facebook precisam de read_insights; tempo assistido do YouTube precisa do escopo
yt-analytics.readonly), coleta o que der e avisa.

Formato 2 (Etapa 3, docs/HISTORICO-METRICAS.md e docs/METRICAS.md):
- zero só quando a API informou zero. Número que não veio fica null, com o motivo em
  "field_status" (missing, permission_denied, api_error, not_applicable, not_collected);
- "metrics_status" do post diz, por rede, se os números vieram (available) ou por que não;
- visualizações do Facebook com a origem (views_source, views_definition, views_endpoint) e os
  valores brutos de cada métrica em raw_video_insights (definições diferentes nunca são somadas);
- "scheduled_at" (horário previsto) e "published_at" (horário real, por rede), em UTC.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from . import captions, state
from .publishers import PublishError

KEEP_DAYS = 60
# versão do formato do metrics.json. 2 = (Etapa 3) zero só quando a API informou zero; o que não veio
# fica null com o motivo em "field_status"; origem das visualizações do Facebook; horários reais.
SCHEMA_VERSION = 2

# situação de uma métrica (field_status) ou de uma rede inteira (metrics_status)
AVAILABLE = "available"                  # a API devolveu o número (inclusive zero)
MISSING = "missing"                      # a chamada funcionou, mas o número não veio
PERMISSION_DENIED = "permission_denied"  # o token não tem a permissão/escopo
API_ERROR = "api_error"                  # a chamada falhou (erro, limite, rede)
NOT_APPLICABLE = "not_applicable"        # não existe para esse tipo de mídia (ex.: tempo assistido de imagem)
NOT_COLLECTED = "not_collected"          # o sistema não pede esse número (ou a rede não está configurada)
STATUSES = (AVAILABLE, MISSING, PERMISSION_DENIED, API_ERROR, NOT_APPLICABLE, NOT_COLLECTED)
METRIC_NETS = ("instagram", "facebook", "youtube")

IG_INSIGHTS = {
    "REELS": "reach,saved,shares,views,total_interactions,ig_reels_avg_watch_time,ig_reels_video_view_total_time",
    "FEED": "reach,saved,shares,total_interactions",
}
IG_WATCH = {"ig_reels_avg_watch_time": "avg_watch_s", "ig_reels_video_view_total_time": "watch_time_s"}  # ms
# % de quem pulou nos 3 primeiros segundos. Pedido à parte e só para os posts do teste de abertura
# (app/openings.py): métrica nova da Meta ("em desenvolvimento"), não pode derrubar as outras.
IG_SKIP_RATE = "reels_skip_rate"
IG_BASE_FIELDS = ("likes", "comments")
# campos esperados por tipo de mídia, além de curtidas e comentários
IG_INSIGHT_FIELDS = {kind: tuple(IG_WATCH.get(m, m) for m in names.split(","))
                     for kind, names in IG_INSIGHTS.items()}
IG_NOT_APPLICABLE = {"FEED": ("avg_watch_s", "watch_time_s")}  # imagem/carrossel: sem tempo assistido
IG_NOT_COLLECTED = {"FEED": ("views",)}  # a coleta atual não pede views de imagem

# insights de vídeo da Página: campo no metrics.json -> nomes na API, em ordem de preferência.
# O nome que forneceu o valor fica em "<campo>_source" e todos os valores numéricos que a API devolveu
# ficam em "raw_video_insights" (unidades originais: tempos em ms). Nada é somado entre definições.
FB_VIDEO_FIELDS = {
    "views": ("fb_reels_total_plays", "blue_reels_play_count", "total_video_views"),
    "views_3s": ("total_video_views",),
    "viewers": ("total_video_views_unique", "post_impressions_unique"),
    "complete_views": ("total_video_complete_views",),
    "avg_watch_s": ("total_video_avg_time_watched", "post_video_avg_time_watched"),  # vem em ms
    "watch_time_s": ("total_video_view_total_time", "post_video_view_time"),  # vem em ms
}
FB_SOURCE_FIELDS = tuple(f for f, names in FB_VIDEO_FIELDS.items() if len(names) > 1)
FB_VIDEO_ENDPOINT = "GET /{video-id}/video_insights"
# o que cada visualização do Facebook significa (código curto gravado em views_definition).
# Fonte: documentação da Graph API da Meta (Video Insights / Reels); confira lá ao interpretar.
FB_VIEW_DEFINITIONS = {
    "fb_reels_total_plays": "fb_reels_total_plays",   # reproduções de Reels, contando repetições
    "blue_reels_play_count": "fb_reels_initial_plays",  # reproduções iniciais de Reels, sem repetições
    "total_video_views": "fb_video_views_3s",          # visualizações de 3 s ou mais (vídeo comum)
}
# visualizações das outras redes: cada uma tem a própria definição (não são a mesma unidade)
IG_VIEWS_DEFINITION = "ig_views"        # métrica "views" dos insights do Instagram
YT_VIEWS_DEFINITION = "yt_view_count"   # statistics.viewCount da YouTube Data API
FB_POST_FIELDS = ("likes", "comments", "shares")
FB_VIDEO_BASE_FIELDS = ("likes", "comments")
FB_VIDEO_FALLBACK = ("total_video_views,total_video_views_unique,total_video_complete_views,"
                     "total_video_avg_time_watched,total_video_view_total_time")
YT_FIELDS = ("views", "likes", "comments", "avg_watch_s", "watch_time_s")
MAX_PAGES = 10  # 100 itens por página: cobre os 60 dias guardados mesmo com 10+ posts por dia
FB_VIDEO_ID = re.compile(r"/videos/(\w+)")
YT_ID = re.compile(r"(?:shorts/|youtu\.be/|watch\?v=)([\w-]+)")
DEFAULT_TZ = "America/Sao_Paulo"


def _title(post: dict) -> str:
    c = post.get("content", {})
    return c.get("title") or c.get("question") or c.get("ref_label") or post["id"]


def _get(url: str, **params) -> dict:
    resp = requests.get(url, params=params, timeout=60)
    data = resp.json()
    if resp.status_code != 200 or "error" in data:
        err = data.get("error", {}) if isinstance(data, dict) else {}
        raise PublishError(err.get("message") or resp.text[:200])
    return data


def _pages(url: str, **params) -> list[dict]:
    """Todos os itens de uma lista da Graph API, seguindo a paginação (até MAX_PAGES páginas)."""
    items: list[dict] = []
    data = _get(url, **params)
    for _ in range(MAX_PAGES):
        items += data.get("data", [])
        nxt = (data.get("paging") or {}).get("next")
        if not nxt:
            break
        data = _get(nxt)
    return items


def _is_permission_error(exc: Exception) -> bool:
    msg = str(exc).lower()
    return "permission" in msg or "(#10)" in msg or "(#200)" in msg


def _error_status(exc: Exception) -> str:
    return PERMISSION_DENIED if _is_permission_error(exc) else API_ERROR


def _http_status(code: int) -> str:
    return PERMISSION_DENIED if code in (401, 403) else API_ERROR


def _num(value):
    """O número informado, ou None (ausente, null, texto, booleano). Zero continua zero."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def _count(stats: dict, key: str) -> int | None:
    """Contagem do YouTube (a API manda como texto, ex.: "123"). Ausente = None, nunca 0."""
    value = stats.get(key)
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value)
    return None


def finish(values: dict, expected, status: dict | None = None) -> dict:
    """Completa o objeto de uma rede: todo campo esperado sem número vira null, e o motivo vai para
    field_status (campo com número = available, não é listado). Campos extras ficam como vieram."""
    status = status or {}
    out = dict(values)
    reasons = {}
    for field in expected:
        if _num(out.get(field)) is not None:
            continue
        out[field] = None
        reasons[field] = status.get(field) if status.get(field) in STATUSES[1:] else MISSING
    if reasons:
        out["field_status"] = reasons
    elif "field_status" in out:
        del out["field_status"]
    return out


def ig_insights(media_id: str, metrics: str, token: str, failed: list[str],
                status: dict | None = None) -> dict:
    """Insights de um post do Instagram. Se a Meta recusar o pedido junto (ex.: "Please reduce the
    amount of data"), tenta métrica por métrica e pula as que falharem. Só a falta de permissão
    sobe como erro (aí não adianta continuar). Devolve só os números que a API informou; o motivo
    de cada métrica que não veio fica em `status` (campo -> api_error/missing)."""
    from .publishers.meta import GRAPH

    status = {} if status is None else status
    url = f"{GRAPH}/{media_id}/insights"
    try:
        items = _get(url, metric=metrics, access_token=token).get("data", [])
    except PublishError as exc:
        if _is_permission_error(exc):
            raise
        items = []
        for metric in metrics.split(","):
            try:
                items += _get(url, metric=metric, access_token=token).get("data", [])
            except PublishError as one:
                if _is_permission_error(one):
                    raise
                failed.append(f"{media_id}: {one}")
                status[IG_WATCH.get(metric, metric)] = API_ERROR
    out = {}
    for item in items:
        value = _num((item.get("values") or [{}])[0].get("value"))
        if value is not None:
            out[item["name"]] = value
    for name, field in IG_WATCH.items():  # tempo assistido dos Reels vem em ms
        if name in out:
            out[field] = round(out.pop(name) / 1000, 1)
    for metric in metrics.split(","):
        field = IG_WATCH.get(metric, metric)
        if field not in out:
            status.setdefault(field, MISSING)
    return out


def fb_video_insights(video_id: str, token: str) -> dict:
    """Visualizações, views de 3 s, pessoas, vídeos assistidos até o fim e tempo médio (s), com a
    origem de cada número (nome da métrica na API) e todos os valores brutos devolvidos."""
    from .publishers.meta import GRAPH

    data = _get(f"{GRAPH}/{video_id}/video_insights", access_token=token).get("data") or []
    if not data:
        data = _get(f"{GRAPH}/{video_id}/video_insights", metric=FB_VIDEO_FALLBACK,
                    access_token=token).get("data") or []
    raw = {}
    for item in data:
        value = _num((item.get("values") or [{}])[0].get("value"))
        if value is not None and item.get("name") not in raw:
            raw[item["name"]] = value
    out = {}
    for field, names in FB_VIDEO_FIELDS.items():
        name = next((n for n in names if n in raw), None)
        if name is None:
            continue
        value = raw[name]
        out[field] = round(value / 1000, 1) if field.endswith("_s") else int(value)
        if field in FB_SOURCE_FIELDS:
            out[f"{field}_source"] = name
        if field == "views":
            out["views_definition"] = FB_VIEW_DEFINITIONS[name]
            out["views_endpoint"] = FB_VIDEO_ENDPOINT
    if raw:
        out["raw_video_insights"] = raw
    return out


def collect_meta(token: str, page_id: str | None, notes: list[str],
                 video_ids: set[str] | None = None, failures: dict | None = None,
                 skip_links: set[str] | None = None) -> tuple[dict, dict]:
    """Devolve ({permalink_ig: métricas}, {id_fb: métricas}). Para os vídeos em video_ids
    (os publicados pelo sistema) busca também visualizações e tempo médio assistido.
    `failures` recebe o motivo quando uma rede inteira não pôde ser lida ({"instagram": ...}).
    `skip_links`: permalinks do Instagram que também recebem a taxa de reels pulados."""
    from .publishers.meta import GRAPH, MetaAccount

    failures = {} if failures is None else failures
    acc = MetaAccount(token, page_id)
    ig: dict[str, dict] = {}
    if acc.ig_id:
        try:
            media = _pages(f"{GRAPH}/{acc.ig_id}/media", access_token=acc.page_token, limit=100,
                           fields="id,permalink,timestamp,media_product_type,like_count,comments_count")
        except PublishError as exc:
            failures["instagram"] = _error_status(exc)
            notes.append(f"Instagram: {str(exc)[:120]}")
            media = []
        insights_denied = False
        failed: list[str] = []
        for m in media:
            kind = m.get("media_product_type")
            row = {"likes": _num(m.get("like_count")), "comments": _num(m.get("comments_count"))}
            status: dict[str, str] = {}
            fields = IG_INSIGHT_FIELDS.get(kind, ())
            if fields and insights_denied:
                status.update({f: PERMISSION_DENIED for f in fields})
            elif fields:
                try:
                    row.update(ig_insights(m["id"], IG_INSIGHTS[kind], acc.page_token, failed, status))
                except PublishError as exc:
                    insights_denied = True
                    status.update({f: PERMISSION_DENIED for f in fields})
                    notes.append("Instagram: alcance, salvamentos e visualizações precisam da permissão "
                                 f"instagram_manage_insights no token (erro: {str(exc)[:120]})")
            if "views" in fields:
                row["views_definition"] = IG_VIEWS_DEFINITION
            status.update({f: NOT_APPLICABLE for f in IG_NOT_APPLICABLE.get(kind, ())})
            status.update({f: NOT_COLLECTED for f in IG_NOT_COLLECTED.get(kind, ())})
            expected = IG_BASE_FIELDS + fields + IG_NOT_APPLICABLE.get(kind, ()) + IG_NOT_COLLECTED.get(kind, ())
            ig[m.get("permalink", "").rstrip("/")] = finish(row, expected, status)
        if failed:
            notes.append(f"Instagram: a Meta não devolveu algumas métricas de {len(set(failed))} post(s) "
                         f"(erro: {failed[-1][:120]})")
        if not insights_denied:
            add_skip_rates(ig, media, skip_links or set(), acc.page_token, notes)
    else:
        failures["instagram"] = NOT_COLLECTED
    fb_values: dict[str, dict] = {}
    fb_status: dict[str, dict] = {}
    fb_expected: dict[str, tuple] = {}
    try:
        posts = _pages(f"{GRAPH}/{acc.page_id}/posts", access_token=acc.page_token, limit=100,
                       fields="id,reactions.summary(true).limit(0),comments.summary(true).limit(0),shares")
    except PublishError as exc:
        failures["facebook"] = _error_status(exc)
        notes.append(f"Facebook (posts): {str(exc)[:120]}")
        posts = []
    for p in posts:
        # a Graph API omite "shares" quando não há compartilhamento: sem o campo, fica null (missing)
        fb_values[p["id"]] = {"likes": _num((p.get("reactions") or {}).get("summary", {}).get("total_count")),
                              "comments": _num((p.get("comments") or {}).get("summary", {}).get("total_count")),
                              "shares": _num((p.get("shares") or {}).get("count"))}
        fb_expected[p["id"]] = FB_POST_FIELDS
    videos_status = None
    try:
        vids = _pages(f"{GRAPH}/{acc.page_id}/videos", access_token=acc.page_token, limit=100,
                      fields="id,likes.summary(true).limit(0),comments.summary(true).limit(0)")
        for v in vids:
            fb_values[v["id"]] = {"likes": _num((v.get("likes") or {}).get("summary", {}).get("total_count")),
                                  "comments": _num((v.get("comments") or {}).get("summary", {}).get("total_count"))}
            fb_expected[v["id"]] = FB_VIDEO_BASE_FIELDS
            fb_status[v["id"]] = {"shares": NOT_COLLECTED}  # o endpoint de vídeos não informa compartilhamentos
    except PublishError as exc:
        videos_status = _error_status(exc)
        notes.append(f"Facebook (vídeos): {str(exc)[:120]}")
    insights_status = None
    for vid in sorted(video_ids or ()):
        if vid not in fb_expected:  # o vídeo não veio na lista: curtidas/comentários sem número
            fb_values[vid] = {}
            fb_expected[vid] = FB_VIDEO_BASE_FIELDS
            fb_status[vid] = {"likes": videos_status or MISSING, "comments": videos_status or MISSING,
                              "shares": NOT_COLLECTED}
        fb_expected[vid] = tuple(dict.fromkeys(fb_expected[vid] + ("shares",) + tuple(FB_VIDEO_FIELDS)))
        st = fb_status.setdefault(vid, {})
        st.setdefault("shares", NOT_COLLECTED)
        if insights_status:  # a primeira falha interrompe os pedidos (como antes): o resto fica com o mesmo motivo
            st.update({f: insights_status for f in FB_VIDEO_FIELDS})
            continue
        try:
            extra = fb_video_insights(vid, acc.page_token)
        except PublishError as exc:
            insights_status = _error_status(exc)
            st.update({f: insights_status for f in FB_VIDEO_FIELDS})
            notes.append("Facebook: visualizações e tempo médio dos vídeos precisam da permissão "
                         f"read_insights no token (erro: {str(exc)[:120]})")
            continue
        fb_values[vid] = {**fb_values[vid], **extra}
    fb = {fid: finish(values, fb_expected.get(fid, ()), fb_status.get(fid)) for fid, values in fb_values.items()}
    return ig, fb


def collect_youtube(ids: list[str], notes: list[str], failures: dict | None = None) -> dict:
    """{id do vídeo: métricas}. Contagens ausentes ficam null (nunca 0). `failures["youtube"]` recebe
    o motivo quando a rede não pôde ser lida; `failures["youtube_ids"]`, os vídeos sem leitura."""
    failures = {} if failures is None else failures
    env = os.environ.get
    if not ids:
        return {}
    if not (env("YT_CLIENT_ID") and env("YT_CLIENT_SECRET") and env("YT_REFRESH_TOKEN")):
        failures["youtube"] = NOT_COLLECTED
        return {}
    try:
        tok = requests.post("https://oauth2.googleapis.com/token", timeout=30, data={
            "client_id": env("YT_CLIENT_ID"), "client_secret": env("YT_CLIENT_SECRET"),
            "refresh_token": env("YT_REFRESH_TOKEN"), "grant_type": "refresh_token"}).json()
    except (requests.RequestException, ValueError):
        tok = {}
    if "access_token" not in tok:
        notes.append("YouTube: não consegui renovar o acesso")
        failures["youtube"] = API_ERROR
        return {}
    out = {}
    for i in range(0, len(ids), 50):
        chunk = ids[i:i + 50]
        resp = requests.get("https://www.googleapis.com/youtube/v3/videos", timeout=30,
                            params={"part": "statistics", "id": ",".join(chunk)},
                            headers={"Authorization": f"Bearer {tok['access_token']}"})
        if resp.status_code != 200:
            notes.append("YouTube: para ver visualizações, gere o refresh token com os escopos "
                         "youtube.upload e youtube.readonly (veja docs/PUBLICACAO.md)")
            reason = _http_status(resp.status_code)
            failures["youtube_ids"] = {vid: reason for vid in ids[i:]}
            break
        for item in resp.json().get("items", []):
            st = item.get("statistics") or {}
            out[item["id"]] = {"views": _count(st, "viewCount"), "likes": _count(st, "likeCount"),
                               "comments": _count(st, "commentCount"), "views_definition": YT_VIEWS_DEFINITION}
    if not out:
        return out
    watch, watch_status = youtube_watch_time(list(out), tok["access_token"], notes)
    for vid, row in out.items():
        row.update(watch.get(vid, {}))
        status = {f: watch_status for f in ("avg_watch_s", "watch_time_s")} if watch_status else {}
        out[vid] = finish(row, YT_FIELDS, status)
    return out


def youtube_watch_time(ids: list[str], access_token: str, notes: list[str]) -> tuple[dict, str | None]:
    """Tempo médio e total assistido de cada vídeo (YouTube Analytics; os números chegam com
    1 a 2 dias de atraso). Precisa do escopo yt-analytics.readonly no refresh token.
    Devolve ({id: números}, motivo da falha ou None). Vídeo sem linha no relatório fica sem número."""
    out = {}
    today = date.today().isoformat()
    for i in range(0, len(ids), 200):
        resp = requests.get("https://youtubeanalytics.googleapis.com/v2/reports", timeout=30, params={
            "ids": "channel==MINE", "startDate": "2026-01-01", "endDate": today, "dimensions": "video",
            "metrics": "views,averageViewDuration,estimatedMinutesWatched",
            "filters": "video==" + ",".join(ids[i:i + 200])},
            headers={"Authorization": f"Bearer {access_token}"})
        if resp.status_code != 200:
            notes.append("YouTube: para ver o tempo assistido, gere o refresh token também com o escopo "
                         "yt-analytics.readonly (veja docs/PUBLICACAO.md)")
            return out, _http_status(resp.status_code)
        data = resp.json()
        cols = [c["name"] for c in data.get("columnHeaders", [])]
        for row in data.get("rows") or []:
            r = dict(zip(cols, row))
            avg, minutes = _num(r.get("averageViewDuration")), _num(r.get("estimatedMinutesWatched"))
            out[r["video"]] = {"avg_watch_s": None if avg is None else round(float(avg), 1),
                               "watch_time_s": None if minutes is None else round(float(minutes) * 60, 1)}
    return out, None


# ---------------------------------------------------------------- horários

def _settings_tz() -> ZoneInfo:
    try:
        from .config import load_settings
        return ZoneInfo(load_settings().get("timezone") or DEFAULT_TZ)
    except Exception:  # noqa: BLE001 (sem configuração válida, usa o fuso do projeto)
        return ZoneInfo(DEFAULT_TZ)


def utc_iso(value) -> str | None:
    """Horário ISO 8601 com fuso convertido para UTC; None se não der para saber o instante."""
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        return None
    return dt.astimezone(ZoneInfo("UTC")).isoformat(timespec="seconds")


def scheduled_utc(post: dict, tz: ZoneInfo) -> str | None:
    """Horário previsto (publish_at, ou data + hora da grade), no fuso do projeto, em UTC."""
    local = post.get("publish_at") or (f"{post.get('date')}T{post.get('time')}"
                                       if post.get("date") and post.get("time") else None)
    if not isinstance(local, str):
        return None
    try:
        dt = datetime.fromisoformat(local)
    except ValueError:
        return None
    dt = dt if dt.tzinfo else dt.replace(tzinfo=tz)
    return dt.astimezone(ZoneInfo("UTC")).isoformat(timespec="seconds")


def published_times(post: dict, nets=METRIC_NETS) -> dict:
    """Horário real do envio a cada rede (campo "published" gravado pelo app.publish), em UTC.
    Valor que não dá para interpretar é guardado como veio (o histórico sinaliza)."""
    out = {}
    for net in nets:
        raw = (post.get("published") or {}).get(net)
        if raw:
            out[net] = utc_iso(raw) or raw
    return out


def _opening(post: dict) -> str | None:
    """Abertura do vídeo no teste A/B do quiz (None nos posts de fora do teste)."""
    return (post.get("content") or {}).get("opening")


def add_skip_rates(rows: dict[str, dict], media: list[dict], links: set[str], token: str,
                   notes: list[str]) -> None:
    """Taxa de reels pulados dos posts em `links`. Na primeira falha para e avisa: o resto da
    coleta não depende dela."""
    from .publishers.meta import GRAPH

    for m in media:
        link = m.get("permalink", "").rstrip("/")
        if link not in links or m.get("media_product_type") != "REELS":
            continue
        try:
            items = _get(f"{GRAPH}/{m['id']}/insights", metric=IG_SKIP_RATE, access_token=token).get("data") or []
        except PublishError as exc:
            notes.append(f"Instagram: taxa de reels pulados indisponível (erro: {str(exc)[:120]})")
            return
        value = _num(((items[0].get("values") or [{}])[0]).get("value")) if items else None
        if value is not None:
            rows[link]["skip_rate"] = value


def collect(today: date) -> dict:
    notes: list[str] = []
    failures: dict = {}
    limit = (today - timedelta(days=KEEP_DAYS)).isoformat()
    posts = [p for p in state.load_queue() + state.load_history()
             if p.get("date", "") >= limit and p.get("publish_links")]
    ig, fb = {}, {}
    fb_videos = {m.group(1) for p in posts
                 if (m := FB_VIDEO_ID.search(p["publish_links"].get("facebook", "") or ""))}
    if os.environ.get("META_ACCESS_TOKEN"):
        try:
            ig, fb = collect_meta(os.environ["META_ACCESS_TOKEN"], os.environ.get("META_PAGE_ID") or None,
                                  notes, fb_videos, failures,
                                  {p["publish_links"]["instagram"].rstrip("/") for p in posts
                                   if _opening(p) and p["publish_links"].get("instagram")})
        except PublishError as exc:
            notes.append(f"Meta: {str(exc)[:160]}")
            failures.setdefault("instagram", _error_status(exc))
            failures.setdefault("facebook", _error_status(exc))
    else:
        failures.update({"instagram": NOT_COLLECTED, "facebook": NOT_COLLECTED})
    yt_ids = {}
    for p in posts:
        m = YT_ID.search(p["publish_links"].get("youtube", "") or "")
        if m:
            yt_ids[m.group(1)] = p["id"]
    yt = collect_youtube(list(yt_ids), notes, failures)
    yt_failed = failures.get("youtube_ids") or {}
    tz = _settings_tz()

    out = {}
    for p in posts:
        links = p["publish_links"]
        row = {"type": p.get("type"), "date": p.get("date"), "time": p.get("time"), "title": _title(p),
               "hook": captions.hook_of(p),
               **({"opening": opening, "video_s": p.get("video_s")} if (opening := _opening(p)) else {}),
               **({"repost_of": p["repost_of"]} if p.get("repost_of") else {}),
               "links": {k: v for k, v in links.items() if str(v).startswith("http")},
               "scheduled_at": scheduled_utc(p, tz), "published_at": published_times(p)}
        status = {}
        if links.get("instagram"):
            row["instagram"] = ig.get(links["instagram"].rstrip("/"))
            status["instagram"] = AVAILABLE if row["instagram"] else failures.get("instagram", MISSING)
        fb_link = links.get("facebook", "") or ""
        fb_id = fb_link.rstrip("/").split("/")[-1]
        if fb_id:
            row["facebook"] = fb.get(fb_id) or fb.get(fb_id.split("_")[-1])
            status["facebook"] = AVAILABLE if row["facebook"] else failures.get("facebook", MISSING)
        m = YT_ID.search(links.get("youtube", "") or "")
        if m:
            row["youtube"] = yt.get(m.group(1))
            status["youtube"] = AVAILABLE if row["youtube"] else (
                yt_failed.get(m.group(1)) or failures.get("youtube", MISSING))
        row["metrics_status"] = status
        out[p["id"]] = row
    return {"schema_version": SCHEMA_VERSION,
            "updated_at": datetime.now(ZoneInfo("UTC")).isoformat(timespec="seconds"),
            "notes": sorted(set(notes)), "posts": out}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.metrics")
    parser.add_argument("--out", default="metrics.json")
    args = parser.parse_args(argv)
    data = collect(date.today())
    Path(args.out).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"métricas de {len(data['posts'])} post(s); avisos: {data['notes'] or 'nenhum'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
