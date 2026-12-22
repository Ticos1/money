"""Resumo semanal em texto (vira uma "issue" no GitHub, que chega no seu e-mail).

  python -m app.report --out resumo.md [--mention seu-usuario]
  python -m app.report --analysis [--days 28] [--apply]

Usa o state/metrics.json (curtidas, comentários, visualizações) dos últimos 7 dias
e mostra quanto conteúdo inédito ainda resta no banco (app/saturation.py).

Indicador principal: TEMPO ASSISTIDO medido (o total informado pela rede, ou visualizações × tempo
médio da própria rede), somando as redes onde foi medido. É o que os algoritmos de vídeo curto
premiam; curtidas e comentários aparecem só como apoio. Desde a Etapa 3 não há estimativa entre
redes: o YouTube sem tempo médio não usa o do Facebook, e fica sem tempo assistido.

Regras de dados (Etapa 3, docs/METRICAS.md): número ausente (null, campo que não veio, falta de
permissão, erro de API) nunca vira zero; um indicador sem dados é None ("—"), não 0. Visualizações
de redes diferentes têm definições diferentes e são mostradas por rede, nunca somadas como se
fossem a mesma unidade; alcance é só o do Instagram (pessoas alcançadas).

--analysis compara os formatos no período (padrão: 28 dias), diz quais cortar e
quais concentrar, e propõe uma agenda mais enxuta. Com --apply, grava essa agenda
em config/settings.json (só com dados suficientes e fora do congelamento da grade,
schedule.frozen_until).

O resumo também traz o teste A/B de ganchos (qual frase de abertura da legenda
prende mais tempo em cada formato) e uma lista de recomendações ("corte X,
aumente Y"), além dos ajustes automáticos da grade (app/adapt.py).
"""
from __future__ import annotations

import argparse
import json
import statistics
import sys
from datetime import date, timedelta
from pathlib import Path

from . import captions, config, openings

TYPE_NAME = {"verse": "Versículo do dia", "quiz": "Desafio de quiz", "curiosity": "Você sabia?",
             "fill": "Complete o versículo", "truefalse": "Verdadeiro ou falso", "book": "Em qual livro está?",
             "compilation": "Vídeo longo de quiz"}
MIN_POSTS_PER_HOUR = 2
# análise de formatos: abaixo disso a diferença entre formatos é ruído
MIN_POSTS_PER_TYPE = 10
MIN_TOTAL_VIEWS = 3000   # visualizações no período, somando as redes
CUT_BELOW = 0.5     # prende menos da metade da média: cortar
FOCUS_ABOVE = 1.3   # prende 30% acima da média: concentrar
MIN_POSTS_PER_HOOK = 10  # teste A/B: abaixo disso o gancho fica "em teste" (3 ou 4 posts é acaso)
MIN_POSTS_PER_OPENING = 14  # teste da abertura do quiz: por versão e por rede
OPENING_GAP = 1.15         # diferença mínima para dizer que uma abertura venceu
HOOK_GAP = 0.6           # o pior gancho rende até 60% do melhor: vale trocar


def _n(v) -> float | int | None:
    """O número informado, ou None. Zero continua zero; ausência continua ausência (nunca vira 0)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    return v


def _sum(values) -> float | int | None:
    """Soma dos números presentes; None se nenhum valor foi informado (não é zero)."""
    nums = [x for x in (_n(v) for v in values) if x is not None]
    return sum(nums) if nums else None


def _mean(values) -> float | None:
    nums = [x for x in (_n(v) for v in values) if x is not None]
    return round(sum(nums) / len(nums), 1) if nums else None


NETS = ("facebook", "instagram", "youtube")
NET_SHORT = {"facebook": "FB", "instagram": "IG", "youtube": "YT"}


def interactions(row: dict, net: str) -> int | None:
    """Curtidas + comentários numa rede (as duas interações que as três redes informam).
    None se a rede não informou as duas: uma soma parcial pareceria completa."""
    d = row.get(net) or {}
    likes, comms = _n(d.get("likes")), _n(d.get("comments"))
    return None if likes is None or comms is None else likes + comms


def engagement(row: dict, nets=NETS) -> float | None:
    """Engajamento = média de interações por rede: média, entre as redes com dado, de curtidas +
    comentários por rede. É uma contagem (interações), NÃO uma taxa percentual de engajamento
    (não divide por alcance nem por seguidores). Média (e não soma) para o post que saiu em mais
    redes não ganhar só por isso; sem pesos. None quando nenhuma rede informou."""
    return _mean(interactions(row, n) for n in nets)


def views_by_net(row: dict, nets=NETS) -> dict[str, float]:
    """Visualizações por rede, só onde a rede informou. Cada rede conta de um jeito
    (Facebook: reproduções/3 s; Instagram: views; YouTube: viewCount): não some como se fosse igual."""
    return {n: v for n in nets if (v := _n((row.get(n) or {}).get("views"))) is not None}


def views(row: dict) -> int | float | None:
    """Volume bruto de visualizações somando as redes (definições diferentes). Use só como volume
    mínimo de dados; para mostrar, use views_by_net. None se nenhuma rede informou."""
    return _sum(views_by_net(row).values())


def _net_watch(d: dict) -> float | None:
    total, avg, v = _n(d.get("watch_time_s")), _n(d.get("avg_watch_s")), _n(d.get("views"))
    if total is not None and total > 0:
        return total
    if avg is not None and v is not None:
        return v * avg
    return total  # zero informado (ou None)


def watch_seconds(row: dict, nets=NETS) -> float | None:
    """Tempo assistido (s) somando as redes onde foi medido: o total informado ou visualizações ×
    tempo médio da própria rede. Sem estimativa entre redes. None quando nenhuma rede mediu
    (ex.: post de imagem, ou YouTube sem o escopo do Analytics)."""
    parts = [w for n in nets if (w := _net_watch(row.get(n) or {})) is not None]
    return round(sum(parts), 1) if parts else None


def comments(row: dict) -> int | None:
    """Comentários somando as redes que informaram (None se nenhuma informou)."""
    return _sum((row.get(n) or {}).get("comments") for n in NETS)


def social_engagement(row: dict) -> float | None:
    """Só Instagram + Facebook, onde todos os formatos saem: compara formatos de forma justa
    (o YouTube só recebe alguns tipos)."""
    return engagement(row, ("facebook", "instagram"))


def reach(row: dict) -> int | None:
    """Alcance DO INSTAGRAM = pessoas alcançadas no Instagram (métrica "reach"). Não é alcance geral:
    Facebook e YouTube não entram, e visualizações não são alcance. None quando o Instagram não
    informou (ex.: sem permissão)."""
    return _n((row.get("instagram") or {}).get("reach"))


def _avg(rows: list[dict], score=engagement) -> float | None:
    """Média do indicador entre os posts que têm o dado; None se nenhum tem."""
    return _mean(score(r) for r in rows)


def _fmt(v) -> str:
    return "—" if v is None else str(v)


def _views_text(per_net: dict) -> str:
    """"FB 120 · IG 30 · YT 55" (cada rede com a própria definição)."""
    return " · ".join(f"{NET_SHORT[n]} {_fmt(per_net.get(n))}" for n in NETS if per_net.get(n) is not None) or "—"


def _avg_views_by_net(rows: list[dict]) -> dict[str, float]:
    return {n: v for n in NETS if (v := _mean(views_by_net(r).get(n) for r in rows)) is not None}


def _window(metrics: dict, today: date, days: int) -> list[dict]:
    """Posts do período para comparar formatos, ganchos e horários. Fica de fora o vídeo longo e o
    repost de domingo (app/repost.py): é o melhor post da semana de novo e inflaria o formato dele."""
    limit = (today - timedelta(days=days)).isoformat()
    return [v for v in (metrics.get("posts") or {}).values()
            if v.get("date", "") >= limit and v.get("type") not in (None, "compilation") and not v.get("repost_of")]


def _avg_watch(rows: list[dict]) -> float | None:
    vals = [w for w in (watch_seconds(r) for r in rows) if w is not None]
    return round(sum(vals) / len(vals), 1) if vals else None


def hook_analysis(metrics: dict, today: date, days: int = 28) -> dict[str, list[dict]]:
    """Teste A/B de ganchos: para cada formato, cada frase de abertura com tempo assistido e
    engajamento médios. A nota ("score") é o tempo assistido médio; sem ele, o engajamento."""
    groups: dict[tuple[str, str], list[dict]] = {}
    for r in _window(metrics, today, days):
        if r.get("hook"):
            groups.setdefault((r["type"], r["hook"]), []).append(r)
    out: dict[str, list[dict]] = {}
    for (t, hook), rows in groups.items():
        out.setdefault(t, []).append({"hook": hook, "posts": len(rows), "watch": _avg_watch(rows),
                                      "engagement": _avg(rows, social_engagement)})
    for t, hooks in out.items():
        use_watch = any(h["watch"] is not None for h in hooks)
        for h in hooks:
            h["score"] = h["watch"] if use_watch else h["engagement"]  # None = sem dado (não é zero)
            h["metric"] = "tempo assistido" if use_watch else "interações médias por rede"
        hooks.sort(key=lambda h: (h["posts"] >= MIN_POSTS_PER_HOOK, h["score"] is not None, h["score"] or 0),
                   reverse=True)
    return out


def hooks_text(result: dict[str, list[dict]], days: int = 28) -> list[str]:
    if not result:
        return ["", "### Ganchos (teste A/B)", "",
                "Ainda sem posts com gancho registrado e métricas. O teste começa a aparecer em alguns dias."]
    lines = ["", f"### Ganchos (teste A/B, últimos {days} dias)", "",
             f"Cada post abre a legenda com um gancho sorteado. Com {MIN_POSTS_PER_HOOK}+ posts, o gancho entra "
             "na comparação; com menos, fica \"em teste\" (a diferença ainda é acaso).", ""]
    for t, hooks in sorted(result.items(), key=lambda kv: TYPE_NAME.get(kv[0], kv[0])):
        lines += [f"**{TYPE_NAME.get(t, t)}**", "", "| Gancho | Posts | Tempo assistido por post | Interações por rede (média) |",
                  "|---|---|---|---|"]
        for h in hooks:
            mark = (" _(aposentado)_" if h["hook"] in captions.RETIRED_HOOKS
                    else "" if h["posts"] >= MIN_POSTS_PER_HOOK else " _(em teste)_")
            lines.append(f"| {h['hook']}{mark} | {h['posts']} | {_fmt_time(h['watch'])} | {_fmt(h['engagement'])} |")
        lines.append("")
    return lines


def _median(values) -> float | None:
    nums = [x for x in (_n(v) for v in values) if x is not None]
    return statistics.median(nums) if nums else None


def opening_analysis(metrics: dict, today: date, days: int = 28) -> dict[str, dict[str, dict]]:
    """Teste A/B da abertura do quiz (app/openings.py), por rede e por versão. Usa a mediana: a API às
    vezes devolve um tempo médio absurdo (232 s por view num vídeo de 9 s). Como as versões têm
    durações diferentes, compara a parte assistida do vídeo (%), não os segundos. Os posts de hoje
    ficam de fora: ainda não tiveram tempo de rodar."""
    rows = [r for r in _window(metrics, today, days)
            if r.get("opening") in openings.NAMES and r["date"] < today.isoformat()]
    out: dict[str, dict[str, dict]] = {}
    for net in NETS:
        for name in openings.NAMES:
            group = [(r[net], _n(r.get("video_s"))) for r in rows
                     if r["opening"] == name and _n((r.get(net) or {}).get("views")) is not None]
            if not group:
                continue
            watched = _median(100 * d["avg_watch_s"] / s for d, s in group
                              if s and d["views"] and _n(d.get("avg_watch_s")) is not None)
            out.setdefault(net, {})[name] = {
                "posts": len(group), "views": _median(d["views"] for d, _ in group),
                "watched": None if watched is None else round(watched),
                "skip": _median(d.get("skip_rate") for d, _ in group)}
    return out


def _opening_verdict(old: dict | None, new: dict | None) -> str:
    if not old or not new or min(old["posts"], new["posts"]) < MIN_POSTS_PER_OPENING:
        return f"em teste (mínimo de {MIN_POSTS_PER_OPENING} posts por versão)."

    def wins(a: dict, b: dict) -> bool:
        """a vence b: passa com folga em views ou na parte assistida, sem perder na outra."""
        pairs = [(a[k], b[k]) for k in ("views", "watched") if a[k] is not None and b[k] is not None]
        return any(x > y * OPENING_GAP for x, y in pairs) and all(x * OPENING_GAP >= y for x, y in pairs)

    if wins(new, old):
        return "**Vence a abertura com relógio.**"
    if wins(old, new):
        return "**Vence a abertura atual.**"
    return "Sem diferença clara."


def opening_text(metrics: dict, today: date, days: int = 28) -> list[str]:
    result = opening_analysis(metrics, today, days)
    if not result:
        return []
    lines = ["", f"### Abertura do vídeo de quiz (teste A/B, últimos {days} dias)", "",
             "| Rede | Abertura | Posts | Views (mediana) | Parte do vídeo assistida | Reels pulados |",
             "|---|---|---|---|---|---|"]
    names = {"facebook": "Facebook", "instagram": "Instagram", "youtube": "YouTube"}
    for net, by in result.items():
        for name, r in by.items():
            pct = ["—" if r[k] is None else f"{r[k]:g}%" for k in ("watched", "skip")]
            lines.append(f"| {names[net]} | {openings.NAMES[name]} | {r['posts']} | {r['views']:g} | {pct[0]} | {pct[1]} |")
    lines.append("")
    lines += [f"- {names[net]}: {_opening_verdict(by.get(openings.CLASSICA), by.get(openings.RELOGIO))}"
              for net, by in result.items()]
    lines += ["", "Para encerrar o teste, troque `video.quiz_opening` em `config/settings.json` de `ab` para "
              "`relogio` ou `classica`."]
    return lines


def _fmt_time(seconds: float | None) -> str:
    if seconds is None:
        return "—"
    if seconds >= 3600:
        return f"{seconds / 3600:.1f} h"
    return f"{seconds / 60:.1f} min" if seconds >= 120 else f"{seconds:.0f} s"


def frozen_until(settings: dict, today: date) -> str | None:
    """Data até quando a grade está congelada (schedule.frozen_until), se ainda vale."""
    until = (settings.get("schedule") or {}).get("frozen_until")
    return until if isinstance(until, str) and until >= today.isoformat() else None


def recommendations(metrics: dict, today: date, settings: dict, days: int = 28) -> list[str]:
    """O que mudar, em frases diretas: formatos, ganchos e horários (pelo tempo assistido)."""
    recs: list[str] = []
    frozen = frozen_until(settings, today)
    if frozen:
        recs.append(f"**Grade congelada até {date.fromisoformat(frozen).strftime('%d/%m')}**: as sugestões abaixo "
                    "são para anotar. Não mude horários nem formatos antes disso, senão nenhum teste conclui.")
    result = analyze(metrics, today, days)
    if not result["enough"]:
        recs.append(f"Formatos: ainda poucos dados para cortar ou aumentar ({result['views']} visualizações em "
                    f"{days} dias, somando as redes só como volume; mínimo {MIN_TOTAL_VIEWS}, e "
                    f"{MIN_POSTS_PER_TYPE} posts por formato com tempo assistido medido). "
                    "Mantenha a grade.")
    in_grid = {s["type"] for s in settings.get("schedule", {}).get("slots", [])}
    for f in result["formats"]:
        name = TYPE_NAME.get(f["type"], f["type"])
        if in_grid and f["type"] not in in_grid:
            continue  # já saiu da grade
        if f["verdict"] == "cortar":
            recs.append(f"**Corte {name}**: prende {f['index']}× a média de tempo assistido ({f['posts']} posts). "
                        "Troque esses horários por um formato que prende mais.")
        elif f["verdict"] == "concentrar":
            recs.append(f"**Aumente {name}**: prende {f['index']}× a média de tempo assistido ({f['posts']} posts).")
    for t, hooks in hook_analysis(metrics, today, days).items():
        tested = [h for h in hooks if h["posts"] >= MIN_POSTS_PER_HOOK and h["score"] is not None
                  and h["hook"] not in captions.RETIRED_HOOKS]  # já aposentado: não recomendar de novo
        if len(tested) < 2:
            continue
        best, worst = tested[0], tested[-1]
        if best["score"] > 0 and worst["score"] <= best["score"] * HOOK_GAP:
            recs.append(f"Gancho em {TYPE_NAME.get(t, t)}: “{best['hook']}” tem {best['metric']} médio "
                        f"{best['score']} contra {worst['score']} de “{worst['hook']}”. Use mais o primeiro e "
                        "aposente o segundo (em app/captions.py).")
    by_hour: dict[str, list[dict]] = {}
    for r in _window(metrics, today, days):
        if r.get("time") and watch_seconds(r) is not None:
            by_hour.setdefault(r["time"], []).append(r)
    hours = sorted(((h, _avg_watch(v)) for h, v in by_hour.items() if len(v) >= MIN_POSTS_PER_TYPE),
                   key=lambda x: x[1], reverse=True)
    if len(hours) >= 2 and hours[0][1] > 0 and hours[-1][1] <= hours[0][1] * CUT_BELOW:
        recs.append(f"Horário: o post das **{hours[-1][0]}** soma {_fmt_time(hours[-1][1])} assistidos, contra "
                    f"{_fmt_time(hours[0][1])} das **{hours[0][0]}**. Mude o das {hours[-1][0]} para perto das "
                    f"{hours[0][0]}.")
    if not any(r.startswith(("**Corte", "**Aumente", "Gancho", "Horário")) for r in recs):
        recs.append("Nada para mudar nesta semana além do que já está acima: siga com a grade atual.")
    return recs


def _adapt_lines(metrics: dict, today: date, settings: dict) -> list[str]:
    from . import adapt  # import tardio: adapt usa as contas daqui

    lines = ["", "### Grade automática", ""]
    recent = [c for c in adapt.load_history().get("changes", [])
              if c.get("date", "") >= (today - timedelta(days=7)).isoformat()]
    for c in recent:
        lines.append(f"- {c['date']}: o horário das {c['time']} passou de {TYPE_NAME.get(c['from'], c['from'])} "
                     f"para {TYPE_NAME.get(c['to'], c['to'])} ({c['reason']}).")
    plan = adapt.plan(metrics, settings, today, adapt.load_history())
    if plan.get("change"):
        c = plan["change"]
        lines.append(f"- Próximo ajuste: {c['time']} de {TYPE_NAME.get(c['from'], c['from'])} para "
                     f"{TYPE_NAME.get(c['to'], c['to'])} ({c['reason']}).")
    elif not recent:
        lines.append(f"- Sem ajuste: {plan.get('skip', 'nenhum formato com alcance zero no Instagram por 2 semanas')}.")
    return lines


def _saturation_lines(today: date) -> list[str]:
    from . import saturation, state  # import tardio: saturation usa TYPE_NAME daqui

    try:
        rows = saturation.status(today, state.load_used(), config.load_settings())
    except (OSError, ValueError) as exc:
        return ["", f"> Saturação do banco indisponível: {exc}"]
    lines = ["", "### Banco de conteúdo", ""] + saturation.markdown(rows)
    return lines + [f"\n> Aviso: {w}" for w in saturation.warnings(rows)]


def retention_lines(rows: list[dict]) -> list[str]:
    """Tempo médio assistido dos vídeos no Facebook: mostra qual vídeo prende a atenção."""
    vids = [r for r in rows if isinstance((r.get("facebook") or {}).get("avg_watch_s"), (int, float))]
    if not vids:
        return []
    vids.sort(key=lambda r: r["facebook"]["avg_watch_s"], reverse=True)
    lines = ["", "### Vídeos que prendem a atenção (Facebook)", ""]
    for r in vids[:3]:
        fb = r["facebook"]
        lines.append(f"- **{fb['avg_watch_s']:.1f} s** de média: {r.get('title', r['id'])} "
                     f"({TYPE_NAME.get(r.get('type'), r.get('type'))}, {_fmt(_n(fb.get('views')))} views no Facebook)")
    if len(vids) > 3:
        worst = vids[-1]
        lines.append(f"- Mais fraco: {worst['facebook']['avg_watch_s']:.1f} s ({worst.get('title', worst['id'])})")
    return lines


def build(metrics: dict, today: date, mention: str = "") -> str | None:
    limit = (today - timedelta(days=7)).isoformat()
    rows = [{"id": k, **v} for k, v in (metrics.get("posts") or {}).items() if v.get("date", "") >= limit]
    if not rows:
        return None
    net_views = {n: _sum((r.get(n) or {}).get("views") for r in rows) for n in NETS}
    measured = [w for w in (watch_seconds(r) for r in rows) if w is not None]
    watched = sum(measured) if measured else None
    reach_ig = _sum(reach(r) for r in rows)
    total_comments = _sum(comments(r) for r in rows)
    view_text = lambda n: f"**{net_views[n]}**" if net_views[n] is not None else "indisponível"  # noqa: E731
    lines = []
    if mention:
        lines.append(f"@{mention}, o resumo da semana está pronto.\n")
    lines += [f"## Semana até {today.strftime('%d/%m/%Y')}", "",
              f"- **{len(rows)} posts** com números coletados",
              f"- **{_fmt_time(watched)}** de tempo assistido medido, somando as redes ({len(measured)} posts com "
              "tempo medido; o indicador principal)",
              f"- Visualizações (cada rede conta de um jeito, não some): {view_text('facebook')} no Facebook, "
              f"{view_text('instagram')} no Instagram e {view_text('youtube')} no YouTube",
              f"- **{reach_ig}** pessoas alcançadas no Instagram" if reach_ig is not None
              else "- Alcance do Instagram: indisponível",
              f"- **{total_comments}** comentários somando as redes que informaram" if total_comments is not None
              else "- Comentários: indisponível", ""]

    try:
        settings = config.load_settings()
    except (OSError, ValueError):
        settings = {}
    lines += ["### Recomendações da semana", ""]
    lines += [f"- {r}" for r in recommendations(metrics, today, settings)]
    lines.append("")

    by_type: dict[str, list[dict]] = {}
    for r in rows:
        by_type.setdefault(r.get("type") or "?", []).append(r)
    lines += ["### Por tipo de post", "",
              "| Tipo | Posts | Tempo assistido por post | Views por post (por rede) | Comentários por post |",
              "|---|---|---|---|---|"]
    for t, items in sorted(by_type.items(), key=lambda kv: _avg_watch(kv[1]) or -1, reverse=True):
        lines.append(f"| {TYPE_NAME.get(t, t)} | {len(items)} | {_fmt_time(_avg_watch(items))} "
                     f"| {_views_text(_avg_views_by_net(items))} | {_fmt(_mean(comments(r) for r in items))} |")

    by_hour: dict[str, list[dict]] = {}
    for r in rows:
        if r.get("time") and watch_seconds(r) is not None:
            by_hour.setdefault(r["time"], []).append(r)
    hours = [(h, _avg_watch(v), len(v)) for h, v in by_hour.items() if len(v) >= MIN_POSTS_PER_HOUR]
    if hours:
        hours.sort(key=lambda x: x[1], reverse=True)
        best, worst = hours[0], hours[-1]
        lines += ["", "### Horários", "",
                  f"- Melhor: **{best[0]}** ({_fmt_time(best[1])} assistidos por post, {best[2]} posts)"]
        if worst[0] != best[0]:
            lines.append(f"- Mais fraco: **{worst[0]}** ({_fmt_time(worst[1])} assistidos por post, {worst[2]} posts)")

    top = sorted((r for r in rows if watch_seconds(r) is not None), key=watch_seconds, reverse=True)[:3]
    lines += ["", "### Os 3 vídeos mais assistidos", ""]
    for i, r in enumerate(top, start=1):
        links = " · ".join(f"[{k}]({u})" for k, u in (r.get("links") or {}).items())
        lines.append(f"{i}. **{r.get('title', r['id'])}** — {_fmt_time(watch_seconds(r))} assistidos, "
                     f"views {_views_text(views_by_net(r))} ({TYPE_NAME.get(r.get('type'), r.get('type'))}, {r.get('date')} "
                     f"{r.get('time')}) {links}")

    lines += retention_lines(rows)

    long_videos = [r for r in rows if r.get("type") == "compilation"]
    for r in long_videos:
        yt = _n((r.get("youtube") or {}).get("views"))
        what = f"{yt} visualizações até agora" if yt is not None else "visualizações ainda indisponíveis"
        lines += ["", f"### Vídeo longo\n\n**{r.get('title')}**: {what}."]
    lines += opening_text(metrics, today)
    lines += hooks_text(hook_analysis(metrics, today))
    if settings:
        lines += _adapt_lines(metrics, today, settings)
    lines += _saturation_lines(today)
    for note in metrics.get("notes") or []:
        lines += ["", f"> Aviso: {note}"]
    lines += ["", "_Gerado automaticamente. Veja os gráficos completos na aba Métricas do painel._"]
    return "\n".join(lines)


def analyze(metrics: dict, today: date, days: int) -> dict:
    """Tempo assistido por formato no período e o veredito de cada um (cortar/manter/concentrar).
    Formatos sem vídeo (imagem) ficam fora da comparação: não têm tempo assistido."""
    rows = _window(metrics, today, days)
    videos = [r for r in rows if watch_seconds(r) is not None]
    overall = _avg_watch(videos) or 0.0
    # volume bruto (definições diferentes por rede): só para saber se já há dados, nunca comparado
    total_views = _sum(views(r) for r in videos) or 0
    enough = total_views >= MIN_TOTAL_VIEWS and overall > 0
    formats = []
    by_type: dict[str, list[dict]] = {}
    for r in rows:
        by_type.setdefault(r["type"], []).append(r)
    for t, items in by_type.items():
        vids = [r for r in items if watch_seconds(r) is not None]
        watch = _avg_watch(vids)
        index = round(watch / overall, 2) if watch is not None and overall else None
        fb_avg = [r["facebook"]["avg_watch_s"] for r in vids
                  if _n((r.get("facebook") or {}).get("avg_watch_s")) is not None
                  and (_n(r["facebook"].get("views")) or 0) > 0]
        if watch is None:
            verdict = "sem vídeo"
        elif not enough or len(vids) < MIN_POSTS_PER_TYPE:
            verdict = "insuficiente"
        elif index < CUT_BELOW:
            verdict = "cortar"
        elif index >= FOCUS_ABOVE:
            verdict = "concentrar"
        else:
            verdict = "manter"
        formats.append({"type": t, "posts": len(items), "watch": watch, "index": index, "verdict": verdict,
                        "net_views": _avg_views_by_net(items),
                        "fb_avg_watch": round(sum(fb_avg) / len(fb_avg), 1) if fb_avg else None,
                        "comments": _mean(comments(r) for r in items),
                        "engagement": _avg(items, social_engagement)})
    formats.sort(key=lambda f: (f["watch"] is not None, f["watch"] or 0), reverse=True)
    return {"days": days, "posts": len(rows), "views": total_views, "overall": overall,
            "enough": enough, "formats": formats}


def proposed_slots(slots: list[dict], result: dict) -> list[dict]:
    """A agenda atual sem os horários dos formatos a cortar (postar menos, só o que rende).
    O Versículo do dia nunca some por inteiro: é a identidade da página."""
    cut = {f["type"] for f in result["formats"] if f["verdict"] == "cortar"}
    keep = [s for s in slots if s["type"] not in cut]
    if any(s["type"] == "verse" for s in slots) and not any(s["type"] == "verse" for s in keep):
        keep.insert(0, next(s for s in slots if s["type"] == "verse"))
    return keep or slots


def analysis_text(result: dict, slots: list[dict]) -> str:
    lines = [f"## Análise de formatos (últimos {result['days']} dias)", "",
             f"{result['posts']} posts com métricas, {result['views']} visualizações somando as redes (só volume: "
             "cada rede conta de um jeito). Indicador: **tempo assistido medido por post** (total informado ou "
             "visualizações × tempo médio da própria rede, somando as redes onde foi medido; sem estimativa entre "
             f"redes); média {_fmt_time(result['overall'])}.", "",
             "| Formato | Posts | Tempo assistido por post | Vs. média | Views por post (FB / IG / YT) "
             "| Tempo médio no FB | Comentários por post | Veredito |",
             "|---|---|---|---|---|---|---|---|"]
    label = {"cortar": "✂️ cortar", "concentrar": "⭐ concentrar", "manter": "manter",
             "insuficiente": "poucos dados", "sem vídeo": "sem tempo assistido medido (fora da comparação)"}
    for f in result["formats"]:
        nv = " / ".join(str(f["net_views"].get(n, "—")) for n in NETS)
        fb = "—" if f["fb_avg_watch"] is None else f"{f['fb_avg_watch']} s"
        idx = "—" if f["index"] is None else f"{f['index']}×"
        lines.append(f"| {TYPE_NAME.get(f['type'], f['type'])} | {f['posts']} | {_fmt_time(f['watch'])} "
                     f"| {idx} | {nv} | {fb} | {_fmt(f['comments'])} | {label[f['verdict']]} |")
    measured = {f["type"] for f in result["formats"]}
    for t in dict.fromkeys(s["type"] for s in slots):
        if t not in measured:
            lines.append(f"| {TYPE_NAME.get(t, t)} | 0 | — | — | — | — | — | sem métricas ainda (fica) |")
    if not result["enough"]:
        lines += ["", f"**Ainda não dá para decidir:** são {result['views']} visualizações no período "
                  f"(mínimo {MIN_TOTAL_VIEWS}). Mantenha a agenda e rode de novo daqui a 1 ou 2 semanas."]
        return "\n".join(lines)
    new = proposed_slots(slots, result)
    if len(new) == len(slots):
        lines += ["", "Nenhum formato prende muito abaixo da média: a agenda atual pode ficar."]
    else:
        lines += ["", f"**Proposta:** de {len(slots)} para {len(new)} posts por dia, sem os formatos marcados "
                  "para cortar. Menos posts, todos dos formatos que prendem, costuma ajudar o alcance.", "",
                  "```json", json.dumps(new, ensure_ascii=False), "```", "",
                  "Para aplicar (depois do congelamento da grade): `python -m app.report --analysis --apply`."]
    focus = [TYPE_NAME.get(f["type"], f["type"]) for f in result["formats"] if f["verdict"] == "concentrar"]
    if focus:
        lines += ["", f"Formatos que mais prendem: **{', '.join(focus)}**. Se for trocar algum horário, "
                  "troque por eles."]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.report")
    parser.add_argument("--out", default="resumo.md")
    parser.add_argument("--mention", default="")
    parser.add_argument("--date")
    parser.add_argument("--analysis", action="store_true", help="compara formatos e propõe a agenda")
    parser.add_argument("--days", type=int, default=28, help="período da análise (padrão: 28)")
    parser.add_argument("--apply", action="store_true", help="com --analysis: grava a agenda proposta")
    args = parser.parse_args(argv)
    path = config.STATE_DIR / "metrics.json"
    metrics = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    today = date.fromisoformat(args.date) if args.date else date.today()
    if args.analysis:
        settings = config.load_settings()
        slots = settings["schedule"]["slots"]
        result = analyze(metrics, today, args.days)
        print(analysis_text(result, slots))
        print("\n".join(hooks_text(hook_analysis(metrics, today, args.days), args.days)))
        print("\n### Recomendações\n")
        print("\n".join(f"- {r}" for r in recommendations(metrics, today, settings, args.days)))
        new = proposed_slots(slots, result)
        frozen = frozen_until(settings, today)
        if args.apply and frozen:
            print(f"\nNada gravado: a grade está congelada até {frozen} (schedule.frozen_until).")
        elif args.apply and result["enough"] and len(new) < len(slots):
            settings["schedule"] = {**settings["schedule"], "slots": new}
            config.CONFIG_PATH.write_text(json.dumps(settings, ensure_ascii=False, indent=1) + "\n",
                                          encoding="utf-8")
            print(f"\nAgenda gravada em {config.CONFIG_PATH.relative_to(config.ROOT)}: {len(new)} posts por dia.")
        elif args.apply:
            print("\nNada gravado: sem dados suficientes ou sem formato para cortar.")
        return 0
    text = build(metrics, today, args.mention)
    if not text:
        print("Sem métricas na última semana: resumo não gerado.")
        return 1
    Path(args.out).write_text(text, encoding="utf-8")
    print(f"resumo salvo em {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
