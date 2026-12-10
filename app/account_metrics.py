"""Crescimento das contas (Etapa 4): seguidores do Facebook e do Instagram e inscritos do YouTube.

  python -m app.account_metrics collect --out contas.json   # coleta 1x por dia (só o que falta hoje)
  python -m app.account_metrics append contas.json          # grava no histórico + atualiza o resumo
  python -m app.account_metrics summary                     # refaz state/account_metrics.json
  python -m app.account_metrics verify                      # confere o histórico
  python -m app.account_metrics show [--platform youtube]   # série e variações, no terminal

Histórico permanente, só acrescenta: state/account_metrics_history/AAAA-MM.jsonl (1 linha por
plataforma × métrica × coleta). Resumo para o painel (sobrescrito, derivado do histórico):
state/account_metrics.json. Documentação: docs/CRESCIMENTO-CONTAS.md.

Regras:
- uma métrica que não veio fica value=null com o motivo em status (nunca vira zero);
- cada plataforma é coletada à parte: a falha de uma não impede as outras;
- 1 coleta por dia por plataforma (a primeira execução do publish.yml depois de COLLECT_AFTER, no fuso
  do projeto). Se falhar por erro passageiro, tenta de novo nas execuções seguintes do mesmo dia, até
  MAX_ATTEMPTS_PER_DAY; falta de permissão ou de configuração não é repetida no mesmo dia;
- a contagem do YouTube é arredondada para baixo a 3 algarismos significativos (acima de 1.000): a
  precisão vai em cada linha e as variações dizem quando não dá para concluir nada;
- sem soma entre plataformas: cada rede é uma série separada.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import requests

from . import config
from .publishers import PublishError

SCHEMA_VERSION = 1
SUMMARY_SCHEMA_VERSION = 1
HISTORY_DIRNAME = "account_metrics_history"
SUMMARY_NAME = "account_metrics.json"
DEFAULT_TZ = "America/Sao_Paulo"
COLLECT_AFTER = "06:00"          # horário local: a coleta do dia sai na 1ª execução depois disso
MAX_ATTEMPTS_PER_DAY = 3         # tentativas por plataforma por dia (só para erros passageiros)
PLATFORMS = ("facebook", "instagram", "youtube")

# status de uma observação
AVAILABLE = "available"
MISSING = "missing"
PERMISSION_DENIED = "permission_denied"
API_ERROR = "api_error"
NOT_CONFIGURED = "not_configured"
NOT_APPLICABLE = "not_applicable"
HIDDEN = "hidden"
STATUSES = (AVAILABLE, MISSING, PERMISSION_DENIED, API_ERROR, NOT_CONFIGURED, NOT_APPLICABLE, HIDDEN)
# não adianta repetir no mesmo dia (precisa de ação humana: token, permissão, configuração)
FINAL_STATUSES = (AVAILABLE, PERMISSION_DENIED, NOT_CONFIGURED, NOT_APPLICABLE, HIDDEN)

# precisão do valor
EXACT = "exact"                                   # inteiro informado pela API, sem arredondamento documentado
ROUNDED_3SF = "rounded_down_3_significant_figures"  # YouTube, contagens a partir de 1.000

GRAPH_VERSION = os.environ.get("META_GRAPH_VERSION", "v25.0")
YT_CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels"
YT_TOKEN_URL = "https://oauth2.googleapis.com/token"

# métricas coletadas: (plataforma, métrica) -> descrição fixa gravada em cada linha
METRICS = {
    ("facebook", "followers_count"): {
        "definition": "Seguidores da Página (campo followers_count do nó Page: 'Number of page followers'). "
                      "Não é fan_count (curtidas da Página) nem novos seguidores do período.",
        "source": f"Facebook Graph API {GRAPH_VERSION} (nó Page)",
        "endpoint": "GET /{page-id}?fields=followers_count",
        "label": "Seguidores",
    },
    ("instagram", "followers_count"): {
        "definition": "Total de contas que seguem o perfil profissional (campo followers_count do IG User). "
                      "É o total atual, não os seguidores ganhos no período.",
        "source": f"Instagram Graph API (Facebook Login) {GRAPH_VERSION} (nó IG User)",
        "endpoint": "GET /{ig-user-id}?fields=followers_count",
        "label": "Seguidores",
    },
    ("youtube", "subscriber_count"): {
        "definition": "Inscritos do canal (statistics.subscriberCount). A partir de 1.000 a API arredonda "
                      "para baixo a 3 algarismos significativos (ex.: 123.456 → 123.000).",
        "source": "YouTube Data API v3 (channels.list)",
        "endpoint": "GET /youtube/v3/channels?part=statistics&mine=true",
        "label": "Inscritos",
    },
    ("youtube", "channel_view_count"): {
        "definition": "Visualizações somadas de todos os vídeos do canal (statistics.viewCount). Indicador "
                      "secundário: desde 2026 conta a partir do início da reprodução e inclui co-visualizações.",
        "source": "YouTube Data API v3 (channels.list)",
        "endpoint": "GET /youtube/v3/channels?part=statistics&mine=true",
        "label": "Visualizações do canal",
    },
}
PRIMARY = {"facebook": "followers_count", "instagram": "followers_count", "youtube": "subscriber_count"}
PLATFORM_METRICS = {p: tuple(m for (pp, m) in METRICS if pp == p) for p in PLATFORMS}
REQUIRED = ("schema_version", "record_id", "collection_id", "observation_date", "timezone", "collected_at",
            "platform", "account_id", "metric", "value", "status", "definition", "source", "endpoint",
            "precision")

_SECRET = re.compile(r"(access_token|client_secret|refresh_token|key)=[^&\s'\"]+", re.I)


class AccountHistoryError(Exception):
    pass


# ---------------------------------------------------------------- caminhos e horário

def history_dir(root: Path | None = None) -> Path:
    return root if root is not None else config.STATE_DIR / HISTORY_DIRNAME


def summary_path(state_dir: Path | None = None) -> Path:
    return (state_dir or config.STATE_DIR) / SUMMARY_NAME


def project_tz() -> ZoneInfo:
    try:
        return ZoneInfo(config.load_settings().get("timezone") or DEFAULT_TZ)
    except Exception:  # noqa: BLE001 (sem configuração válida, usa o fuso do projeto)
        return ZoneInfo(DEFAULT_TZ)


def _utc_now() -> datetime:
    return datetime.now(ZoneInfo("UTC")).replace(microsecond=0)


def _clean(msg) -> str:
    """Mensagem de erro curta e sem credenciais."""
    return _SECRET.sub(r"\1=***", " ".join(str(msg).split()))[:200]


# ---------------------------------------------------------------- precisão (YouTube)

def precision_of(platform: str, metric: str, value) -> str | None:
    if value is None:
        return None
    if platform == "youtube" and metric == "subscriber_count" and value >= 1000:
        return ROUNDED_3SF
    return EXACT


def bounds(value: int, precision: str | None) -> tuple[int, int]:
    """Intervalo do valor real. Arredondado para baixo a 3 algarismos: real ∈ [v, v + passo − 1]."""
    if precision != ROUNDED_3SF:
        return value, value
    step = 10 ** max(len(str(int(value))) - 3, 0)
    return value, value + step - 1


# ---------------------------------------------------------------- coleta (APIs simuláveis nos testes)

def _obs(platform, metric, value=None, status=AVAILABLE, account_id=None, detail=None, **extra) -> dict:
    if status == AVAILABLE and (isinstance(value, bool) or not isinstance(value, int)):
        value, status = None, MISSING  # sem número inteiro, não é uma contagem válida
    if status != AVAILABLE:
        value = None
    out = {"platform": platform, "metric": metric, "account_id": account_id, "value": value, "status": status,
           "precision": precision_of(platform, metric, value)}
    if detail:
        out["status_detail"] = _clean(detail)
    out.update(extra)
    return out


def _as_int(value):
    """Contagem informada: int, ou texto só com dígitos (YouTube). Qualquer outra coisa = None."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and value.strip().isdigit():
        return int(value)
    return None


def _meta_status(exc: Exception) -> str:
    msg = str(exc).lower()
    return PERMISSION_DENIED if ("permission" in msg or "(#10)" in msg or "(#200)" in msg
                                 or "código 10)" in msg or "código 200)" in msg) else API_ERROR


def collect_meta(token: str | None, page_id: str | None, want=("facebook", "instagram")) -> list[dict]:
    """Seguidores da Página e do Instagram ligado. Uma chamada por conta, com o token da Página."""
    from .publishers.meta import MetaAccount, _call

    want = [p for p in ("facebook", "instagram") if p in want]
    if not want:
        return []
    if not token:
        return [_obs(p, PRIMARY[p], status=NOT_CONFIGURED, detail="META_ACCESS_TOKEN não configurado") for p in want]
    try:
        acc = MetaAccount(token, page_id)
    except PublishError as exc:
        return [_obs(p, PRIMARY[p], status=_meta_status(exc), detail=exc) for p in want]
    out = []
    targets = {"facebook": acc.page_id, "instagram": acc.ig_id}
    for platform in want:
        account = targets[platform]
        if not account:
            out.append(_obs(platform, "followers_count", status=NOT_CONFIGURED,
                            detail="a Página não tem um Instagram profissional conectado"))
            continue
        try:
            data = _call("GET", str(account), fields="followers_count", access_token=acc.page_token)
        except PublishError as exc:
            out.append(_obs(platform, "followers_count", status=_meta_status(exc), account_id=account, detail=exc))
            continue
        value = _as_int(data.get("followers_count"))
        out.append(_obs(platform, "followers_count", value, AVAILABLE if value is not None else MISSING,
                        account_id=account, detail=None if value is not None else "followers_count ausente na resposta"))
    return out


def _yt_failure(status: str, detail: str) -> list[dict]:
    return [_obs("youtube", m, status=status, detail=detail) for m in PLATFORM_METRICS["youtube"]]


def collect_youtube(env=os.environ) -> list[dict]:
    """Inscritos e visualizações do canal (channels.list mine=true, 1 unidade de cota).
    Precisa de um escopo de leitura (youtube.readonly, youtube, youtube.force-ssl); youtube.upload
    sozinho não basta (403 → permission_denied)."""
    cid, secret, refresh = env.get("YT_CLIENT_ID"), env.get("YT_CLIENT_SECRET"), env.get("YT_REFRESH_TOKEN")
    if not (cid and secret and refresh):
        return _yt_failure(NOT_CONFIGURED, "YT_CLIENT_ID/YT_CLIENT_SECRET/YT_REFRESH_TOKEN não configurados")
    try:
        tok = requests.post(YT_TOKEN_URL, timeout=30, data={
            "client_id": cid, "client_secret": secret, "refresh_token": refresh,
            "grant_type": "refresh_token"}).json()
    except (requests.RequestException, ValueError) as exc:
        return _yt_failure(API_ERROR, f"falha ao renovar o acesso: {exc}")
    if "access_token" not in tok:
        err = tok.get("error") if isinstance(tok, dict) else None
        status = PERMISSION_DENIED if err in ("invalid_grant", "unauthorized_client", "invalid_scope") else API_ERROR
        return _yt_failure(status, f"Google recusou o token: {err}")
    try:
        resp = requests.get(YT_CHANNELS_URL, timeout=30, params={"part": "id,statistics", "mine": "true"},
                            headers={"Authorization": f"Bearer {tok['access_token']}"})
        data = resp.json()
    except (requests.RequestException, ValueError) as exc:
        return _yt_failure(API_ERROR, f"falha na consulta: {exc}")
    if resp.status_code != 200:
        msg = ((data or {}).get("error") or {}).get("message") if isinstance(data, dict) else None
        status = PERMISSION_DENIED if resp.status_code in (401, 403) else API_ERROR
        return _yt_failure(status, f"HTTP {resp.status_code}: {msg or ''}")
    items = data.get("items") or []
    if not items:
        return _yt_failure(MISSING, "nenhum canal ligado a este token")
    item = items[0]
    channel, st = item.get("id"), item.get("statistics") or {}
    hidden = st.get("hiddenSubscriberCount") is True
    subs = _as_int(st.get("subscriberCount"))
    if subs is not None:
        sub_obs = _obs("youtube", "subscriber_count", subs, account_id=channel, hidden_publicly=hidden)
    elif hidden:
        sub_obs = _obs("youtube", "subscriber_count", status=HIDDEN, account_id=channel, hidden_publicly=True,
                       detail="contagem de inscritos oculta (hiddenSubscriberCount)")
    else:
        sub_obs = _obs("youtube", "subscriber_count", status=MISSING, account_id=channel,
                       detail="subscriberCount ausente na resposta")
    views = _as_int(st.get("viewCount"))
    view_obs = _obs("youtube", "channel_view_count", views, AVAILABLE if views is not None else MISSING,
                    account_id=channel, detail=None if views is not None else "viewCount ausente na resposta")
    return [sub_obs, view_obs]


def collect(platforms=PLATFORMS, *, now: datetime | None = None, tz: ZoneInfo | None = None,
            env=os.environ, run_id: str | None = None) -> dict:
    """Coleta as plataformas pedidas. Cada uma isolada: exceção inesperada vira api_error da própria."""
    now = (now or _utc_now()).astimezone(ZoneInfo("UTC")).replace(microsecond=0)
    tz = tz or project_tz()
    observations: list[dict] = []
    meta_want = [p for p in platforms if p in ("facebook", "instagram")]
    if meta_want:
        try:
            observations += collect_meta(env.get("META_ACCESS_TOKEN"), env.get("META_PAGE_ID") or None, meta_want)
        except Exception as exc:  # noqa: BLE001 (uma rede não derruba as outras)
            observations += [_obs(p, PRIMARY[p], status=API_ERROR, detail=exc) for p in meta_want]
    if "youtube" in platforms:
        try:
            observations += collect_youtube(env)
        except Exception as exc:  # noqa: BLE001
            observations += _yt_failure(API_ERROR, str(exc))
    collected_at = now.isoformat()
    run = run_id if run_id is not None else (
        f"{env.get('GITHUB_RUN_ID')}/{env.get('GITHUB_RUN_ATTEMPT', '1')}" if env.get("GITHUB_RUN_ID") else None)
    cid = "a" + hashlib.sha256(f"{collected_at}|{run}|{','.join(sorted(platforms))}".encode()).hexdigest()[:19]
    obs_date = now.astimezone(tz).date().isoformat()
    records = []
    for o in observations:
        meta = METRICS[(o["platform"], o["metric"])]
        rec = {"schema_version": SCHEMA_VERSION,
               "record_id": hashlib.sha256(f"{cid}|{o['platform']}|{o['metric']}".encode()).hexdigest()[:24],
               "collection_id": cid, "observation_date": obs_date, "timezone": tz.key,
               "collected_at": collected_at, "platform": o["platform"], "account_id": o["account_id"],
               "metric": o["metric"], "value": o["value"], "status": o["status"],
               "definition": meta["definition"], "source": meta["source"], "endpoint": meta["endpoint"],
               "precision": o["precision"], "source_run": run}
        for k in ("status_detail", "hidden_publicly"):
            if k in o:
                rec[k] = o[k]
        records.append(rec)
    return {"schema_version": SCHEMA_VERSION, "collection_id": cid, "collected_at": collected_at,
            "observation_date": obs_date, "timezone": tz.key, "platforms": list(platforms), "records": records}


# ---------------------------------------------------------------- histórico (só acrescenta)

def iter_files(root: Path | None = None) -> list[Path]:
    d = history_dir(root)
    return sorted(d.glob("*.jsonl")) if d.exists() else []


def load_records(root: Path | None = None) -> list[dict]:
    out = []
    for path in iter_files(root):
        with path.open(encoding="utf-8") as fh:
            for n, line in enumerate(fh, 1):
                if not line.strip():
                    continue
                try:
                    out.append(json.loads(line))
                except ValueError as exc:
                    raise AccountHistoryError(f"{path}:{n}: linha inválida ({exc})") from exc
    return out


def _atomic_append(path: Path, lines: list[str]) -> None:
    from .metrics_history import HistoryError, _atomic_append as base
    try:
        base(path, lines)
    except HistoryError as exc:
        raise AccountHistoryError(str(exc)) from exc


def append(collection: dict, root: Path | None = None) -> dict:
    """Grava as linhas que ainda não estão no histórico (record_id). Novas tentativas do workflow
    com a mesma coleta não duplicam nada. Arquivo por mês da data de observação."""
    root = history_dir(root)
    records = collection.get("records") or []
    for rec in records:
        missing = [k for k in REQUIRED if k not in rec]
        if missing:
            raise AccountHistoryError(f"registro sem {missing}")
        if rec["status"] not in STATUSES:
            raise AccountHistoryError(f"status inválido: {rec['status']}")
        if rec["status"] != AVAILABLE and rec["value"] is not None:
            raise AccountHistoryError("coleta sem sucesso não pode ter valor")
    existing = {r["record_id"] for r in load_records(root)}
    by_file: dict[Path, list[str]] = {}
    new = 0
    for rec in records:
        if rec["record_id"] in existing:
            continue
        existing.add(rec["record_id"])
        path = root / f"{rec['observation_date'][:7]}.jsonl"
        by_file.setdefault(path, []).append(json.dumps(rec, ensure_ascii=False, separators=(",", ":")))
        new += 1
    for path, lines in sorted(by_file.items()):
        _atomic_append(path, lines)
    return {"records_new": new, "records_skipped": len(records) - new}


def verify(root: Path | None = None) -> list[str]:
    problems, seen = [], set()
    for path in iter_files(root):
        raw = path.read_bytes()
        if raw and not raw.endswith(b"\n"):
            problems.append(f"{path.name}: última linha incompleta")
        for n, line in enumerate(raw.decode("utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                rec = json.loads(line)
            except ValueError:
                problems.append(f"{path.name}:{n}: JSON inválido")
                continue
            missing = [k for k in REQUIRED if k not in rec]
            if missing:
                problems.append(f"{path.name}:{n}: faltam {missing}")
                continue
            if rec["record_id"] in seen:
                problems.append(f"{path.name}:{n}: registro repetido {rec['record_id']}")
            seen.add(rec["record_id"])
            if rec["status"] not in STATUSES:
                problems.append(f"{path.name}:{n}: status inválido {rec['status']}")
            if rec["status"] != AVAILABLE and rec["value"] is not None:
                problems.append(f"{path.name}:{n}: valor em coleta sem sucesso")
            if rec["status"] == AVAILABLE and (isinstance(rec["value"], bool) or not isinstance(rec["value"], int)):
                problems.append(f"{path.name}:{n}: available sem contagem inteira")
            if not path.name.startswith(rec["observation_date"][:7]):
                problems.append(f"{path.name}:{n}: data {rec['observation_date']} no arquivo errado")
    return problems


# ---------------------------------------------------------------- o que coletar hoje

def due_platforms(records: list[dict], today: str, platforms=PLATFORMS,
                  max_attempts: int = MAX_ATTEMPTS_PER_DAY) -> list[str]:
    """Plataformas que ainda precisam de coleta hoje. Pronta = já tem resultado final hoje
    (sucesso, falta de permissão/configuração, oculta) ou esgotou as tentativas."""
    due = []
    for p in platforms:
        metric = PRIMARY[p]
        today_recs = [r for r in records if r.get("platform") == p and r.get("metric") == metric
                      and r.get("observation_date") == today]
        if any(r.get("status") in FINAL_STATUSES for r in today_recs):
            continue
        if len({r.get("collection_id") for r in today_recs}) >= max_attempts:
            continue
        due.append(p)
    return due


# ---------------------------------------------------------------- crescimento

def _days(a: str, b: str) -> int:
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def series(records: list[dict], platform: str, metric: str | None = None) -> list[dict]:
    """Uma observação válida por dia (a última do dia), em ordem. Falhas não entram (nunca viram 0).
    Se a conta mudar (outro account_id), só a conta mais recente entra."""
    metric = metric or PRIMARY[platform]
    valid = [r for r in records if r.get("platform") == platform and r.get("metric") == metric
             and r.get("status") == AVAILABLE and isinstance(r.get("value"), int)
             and not isinstance(r.get("value"), bool)]
    if not valid:
        return []
    valid.sort(key=lambda r: (r["observation_date"], r["collected_at"]))
    account = valid[-1].get("account_id")
    by_day = {}
    for r in valid:
        if r.get("account_id") == account:
            by_day[r["observation_date"]] = r
    return [{"date": d, "value": r["value"], "precision": r.get("precision"), "collected_at": r["collected_at"]}
            for d, r in sorted(by_day.items())]


def change(a: dict, b: dict) -> dict:
    """Variação líquida entre duas observações válidas (a → b), com o intervalo real.
    Com contagem arredondada, delta_min/delta_max dão a faixa possível e `conclusive` diz se o
    sentido (subiu/caiu/igual) é certo."""
    lo_a, hi_a = bounds(a["value"], a.get("precision"))
    lo_b, hi_b = bounds(b["value"], b.get("precision"))
    exact = lo_a == hi_a and lo_b == hi_b
    dmin, dmax = lo_b - hi_a, hi_b - lo_a
    hours = None
    try:
        hours = round((datetime.fromisoformat(b["collected_at"]) - datetime.fromisoformat(a["collected_at"]))
                      .total_seconds() / 3600, 1)
    except (KeyError, TypeError, ValueError):
        pass
    days = _days(a["date"], b["date"])
    return {"from_date": a["date"], "to_date": b["date"], "days": days, "hours": hours,
            "from_value": a["value"], "to_value": b["value"], "delta": b["value"] - a["value"],
            "exact": exact, "delta_min": dmin, "delta_max": dmax,
            "conclusive": exact or dmin > 0 or dmax < 0 or (dmin == dmax == 0),
            "daily": days == 1}


def deltas(points: list[dict]) -> list[dict]:
    """Variação entre observações consecutivas. Com lacuna, `days` > 1 e `daily` = False (não é diário)."""
    return [change(a, b) for a, b in zip(points, points[1:])]


def window_change(points: list[dict], window_days: int) -> dict:
    """Variação em N dias: da última observação de até N dias antes da mais recente até a mais recente.
    Sem observação tão antiga: status insufficient_history, value None e, à parte, a variação desde a
    primeira observação (`partial`), com o número real de dias."""
    if not points:
        return {"status": "no_data", "window_days": window_days}
    last = points[-1]
    target = (date.fromisoformat(last["date"]) - timedelta(days=window_days)).isoformat()
    base = [p for p in points if p["date"] <= target]
    if base:
        c = change(base[-1], last)
        return {"status": "available", "window_days": window_days, **c,
                "interval_exceeds_window": c["days"] > window_days}
    out = {"status": "insufficient_history", "window_days": window_days,
           "history_days": _days(points[0]["date"], last["date"])}
    if len(points) > 1:
        out["partial"] = change(points[0], last)
    return out


def summarize(records: list[dict], *, now: datetime | None = None) -> dict:
    now = (now or _utc_now()).astimezone(ZoneInfo("UTC"))
    out = {"schema_version": SUMMARY_SCHEMA_VERSION, "updated_at": now.isoformat(timespec="seconds"),
           "observations": len(records), "platforms": {}}
    for p in PLATFORMS:
        metric = PRIMARY[p]
        recs = sorted((r for r in records if r.get("platform") == p and r.get("metric") == metric),
                      key=lambda r: r.get("collected_at") or "")
        pts = series(records, p, metric)
        last = recs[-1] if recs else None
        latest = pts[-1] if pts else None
        info = {"metric": metric, "label": METRICS[(p, metric)]["label"],
                "definition": METRICS[(p, metric)]["definition"],
                "endpoint": METRICS[(p, metric)]["endpoint"],
                "account_id": (last or {}).get("account_id"),
                "latest": latest,
                "last_attempt": None if not last else {
                    "observation_date": last["observation_date"], "collected_at": last["collected_at"],
                    "status": last["status"], "status_detail": last.get("status_detail")},
                "hidden_publicly": (last or {}).get("hidden_publicly"),
                "change_7d": window_change(pts, 7), "change_30d": window_change(pts, 30),
                "series": pts, "deltas": deltas(pts)}
        out["platforms"][p] = info
    out["history_since"] = min((r["observation_date"] for r in records), default=None)
    return out


def write_summary(state_dir: Path | None = None, root: Path | None = None, now: datetime | None = None) -> dict:
    data = summarize(load_records(root), now=now)
    path = summary_path(state_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return data


# ---------------------------------------------------------------- linha de comando

def _local_now(tz: ZoneInfo) -> datetime:
    return _utc_now().astimezone(tz)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.account_metrics")
    sub = parser.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("collect", help="coleta o que falta hoje (grava o arquivo só se coletou algo)")
    c.add_argument("--out", required=True)
    c.add_argument("--force", action="store_true", help="ignora o horário e o 'já coletado hoje'")
    c.add_argument("--platform", choices=PLATFORMS, action="append")
    a = sub.add_parser("append", help="grava uma coleta no histórico e atualiza o resumo")
    a.add_argument("file")
    sub.add_parser("summary", help="refaz state/account_metrics.json a partir do histórico")
    sub.add_parser("verify", help="confere o histórico")
    s = sub.add_parser("show", help="série e variações no terminal")
    s.add_argument("--platform", choices=PLATFORMS)
    args = parser.parse_args(argv)

    if args.cmd == "collect":
        tz = project_tz()
        now = _local_now(tz)
        wanted = tuple(args.platform or PLATFORMS)
        if args.force:
            due = list(wanted)
        else:
            if now.strftime("%H:%M") < COLLECT_AFTER:
                print(f"seguidores: antes das {COLLECT_AFTER} ({tz.key}); a coleta do dia fica para depois")
                return 0
            due = due_platforms(load_records(), now.date().isoformat(), wanted)
        if not due:
            print("seguidores: coleta de hoje já feita")
            return 0
        data = collect(tuple(due), now=now, tz=tz)  # o mesmo instante usado para decidir
        Path(args.out).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        for r in data["records"]:
            print(f"· {r['platform']} {r['metric']}: {r['value'] if r['value'] is not None else '—'} "
                  f"({r['status']}{', ' + r['precision'] if r['precision'] else ''})"
                  f"{' ' + r['status_detail'] if r.get('status_detail') else ''}")
        return 0
    if args.cmd == "append":
        data = json.loads(Path(args.file).read_text(encoding="utf-8"))
        res = append(data)
        write_summary()
        print(f"seguidores: {res['records_new']} linha(s) nova(s), {res['records_skipped']} já estavam no histórico")
        return 0
    if args.cmd == "summary":
        data = write_summary()
        print(f"resumo atualizado: {data['observations']} observação(ões)")
        return 0
    if args.cmd == "verify":
        problems = verify()
        for p in problems:
            print("✗", p)
        print("histórico de seguidores íntegro" if not problems else f"{len(problems)} problema(s)")
        return 1 if problems else 0
    data = summarize(load_records())
    for p, info in data["platforms"].items():
        if args.platform and p != args.platform:
            continue
        print(f"\n{p} · {info['label']}")
        for pt in info["series"]:
            print(f"  {pt['date']}  {pt['value']:>10}  {pt['precision']}")
        for k in ("change_7d", "change_30d"):
            print(f"  {k}: {json.dumps(info[k], ensure_ascii=False)}")
        if not info["series"]:
            print("  sem observações válidas", f"(última tentativa: {info['last_attempt']})" if info["last_attempt"] else "")
    return 0


if __name__ == "__main__":
    sys.exit(main())
