"""Histórico permanente de métricas (append-only), ao lado do state/metrics.json.

O state/metrics.json continua sendo sobrescrito a cada coleta (é o que o painel, o resumo semanal
e a grade adaptativa leem). Este módulo guarda, além dele, cada observação de cada publicação em
cada coleta, sem apagar nada por idade:

  state/metrics_history/AAAA-MM/AAAA-MM-DD.jsonl   uma linha = 1 post × 1 rede × 1 coleta
  state/metrics_history/collections.jsonl          uma linha = 1 coleta (índice)

O arquivo do dia é escolhido pela data (UTC) da coleta. A pasta é por mês para facilitar as consultas;
o arquivo é por dia porque cada coleta registra ~1.000 linhas e há ~14 coletas por dia: um arquivo
por mês passaria do limite de 100 MB por arquivo do GitHub.

Regras:
- append-only: linhas já gravadas nunca são alteradas nem apagadas;
- as métricas são copiadas exatamente como vieram (zeros, null e campos ausentes continuam assim);
- idempotente: cada coleta tem um identificador derivado do conteúdo do metrics.json
  (collection_id); gravar a mesma coleta de novo não duplica nada;
- gravação atômica: o arquivo novo é escrito ao lado e trocado de uma vez (os.replace), então uma
  falha no meio não deixa linha pela metade.

Uso:
  python -m app.metrics_history append state/metrics.json   # depois de cada coleta (publish.yml)
  python -m app.metrics_history verify                      # confere a integridade dos arquivos
  python -m app.metrics_history stats                       # resumo do que está guardado
A reconstrução a partir das versões antigas do Git fica em scripts/rebuild_metrics_history.py.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator
from zoneinfo import ZoneInfo

from . import state
from .config import STATE_DIR

SCHEMA_VERSION = 1
HISTORY_DIR = STATE_DIR / "metrics_history"
INDEX_NAME = "collections.jsonl"
DEFAULT_TZ = "America/Sao_Paulo"
# redes cujas métricas o app.metrics grava em cada post (chave com o mesmo nome no post)
METRIC_PLATFORMS = state.PLATFORMS
REQUIRED = ("schema_version", "collection_id", "collected_at", "collected_at_estimated",
            "post_id", "format", "platform", "published_at", "scheduled_at", "age_hours", "age_basis",
            "metrics")


class HistoryError(Exception):
    """Arquivo do histórico em estado inesperado (nada é gravado por cima)."""


# ---------------------------------------------------------------- identificação da coleta

def collection_id(data: dict) -> str:
    """Identificador estável da coleta: hash do conteúdo do metrics.json (independe da formatação).
    A mesma coleta lida do Git ou do arquivo recém-gravado tem o mesmo identificador."""
    canon = json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return "c" + hashlib.sha256(canon.encode("utf-8")).hexdigest()[:20]


def _parse_dt(value) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return dt if dt.tzinfo else None  # sem fuso não dá para saber o instante: não adivinha


def _utc_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


# ---------------------------------------------------------------- horários de publicação

def published_lookup(posts: Iterable[dict] | None = None) -> dict[str, dict[str, str]]:
    """{post_id: {rede: horário real da publicação}} a partir de state/queue.json + history.json
    (campo "published", gravado pelo app.publish no momento do envio)."""
    if posts is None:
        posts = state.load_history() + state.load_queue()
    out: dict[str, dict[str, str]] = {}
    for p in posts:
        pub = {k: v for k, v in (p.get("published") or {}).items() if _parse_dt(v)}
        if pub and p.get("id"):
            out.setdefault(p["id"], {}).update(pub)
    return out


def _timezone() -> ZoneInfo:
    try:
        from .config import load_settings
        return ZoneInfo(load_settings().get("timezone") or DEFAULT_TZ)
    except Exception:  # noqa: BLE001 (sem configuração válida, usa o fuso do projeto)
        return ZoneInfo(DEFAULT_TZ)


def _slot_dt(day, hhmm, tz: ZoneInfo) -> datetime | None:
    if not isinstance(day, str) or not isinstance(hhmm, str):
        return None
    try:
        return datetime.fromisoformat(f"{day}T{hhmm}").replace(tzinfo=tz)
    except ValueError:
        return None


# ---------------------------------------------------------------- registros

def build_records(data: dict, *, source: str, fallback_collected_at: str | None = None,
                  source_commit: str | None = None, source_run: str | None = None,
                  published: dict[str, dict[str, str]] | None = None,
                  tz: ZoneInfo | None = None) -> tuple[dict, list[dict]]:
    """Transforma um metrics.json em (linha do índice, registros). Uma linha por post × rede presente
    no post (a chave da rede existe no metrics.json, mesmo com valor null). Nada é inventado: rede
    sem chave no post não vira registro; métricas são copiadas como estão."""
    if not isinstance(data, dict) or not isinstance(data.get("posts"), dict):
        raise HistoryError("metrics.json sem o objeto 'posts'")
    published = published or {}
    tz = tz or ZoneInfo(DEFAULT_TZ)
    real = _parse_dt(data.get("updated_at"))
    if real:
        collected, col_source, estimated = real, "updated_at", False
    else:
        collected = _parse_dt(fallback_collected_at)
        col_source, estimated = "commit_time", True
        if not collected:
            raise HistoryError("coleta sem horário: metrics.json sem updated_at e sem horário de commit")
    cid = collection_id(data)
    collected_iso = _utc_iso(collected)
    # dados da coleta que valem para todas as linhas (origem, commit, execução) ficam só no índice
    base = {"schema_version": SCHEMA_VERSION, "collection_id": cid, "collected_at": collected_iso,
            "collected_at_estimated": estimated}
    records = []
    for post_id in sorted(data["posts"]):
        row = data["posts"][post_id]
        if not isinstance(row, dict):
            continue
        slot = _slot_dt(row.get("date"), row.get("time"), tz)
        for platform in METRIC_PLATFORMS:
            if platform not in row:
                continue
            pub_dt = _parse_dt((published.get(post_id) or {}).get(platform))
            ref, basis = (pub_dt, "published_at") if pub_dt else (slot, "scheduled_slot" if slot else None)
            rec = {**base, "post_id": post_id, "format": row.get("type"), "platform": platform,
                   "published_at": _utc_iso(pub_dt) if pub_dt else None,
                   "scheduled_at": slot.isoformat(timespec="minutes") if slot else None,
                   "age_hours": round((collected - ref).total_seconds() / 3600, 2) if ref else None,
                   "age_basis": basis}
            if "repost_of" in row:
                rec["repost_of"] = row["repost_of"]
            rec["metrics"] = row[platform]
            records.append(rec)
    index = {"schema_version": SCHEMA_VERSION, "collection_id": cid, "collected_at": collected_iso,
             "collected_at_source": col_source, "collected_at_estimated": estimated, "source": source,
             "source_commit": source_commit, "source_run": source_run,
             "file": _rel_day_file(collected_iso), "posts": len(data["posts"]),
             "records": len(records), "notes": data.get("notes")}
    return index, records


def _rel_day_file(collected_iso: str) -> str:
    day = collected_iso[:10]
    return f"{day[:7]}/{day}.jsonl"


def day_file(collected_iso: str, root: Path | None = None) -> Path:
    return (root or HISTORY_DIR) / _rel_day_file(collected_iso)


def inconsistencies(rec: dict) -> list[str]:
    """Situações a registrar no relatório (o registro é guardado assim mesmo, sem correção)."""
    out = []
    if rec.get("metrics") is None:
        out.append("metricas_null")
    if not rec.get("format"):
        out.append("sem_formato")
    if rec.get("age_hours") is None:
        out.append("sem_idade")
    elif rec["age_hours"] < 0:
        out.append("idade_negativa")
    if rec.get("age_basis") == "scheduled_slot":
        out.append("idade_pelo_horario_da_grade")
    if rec.get("collected_at_estimated"):
        out.append("coleta_com_data_estimada")
    return out


def _dumps(obj: dict) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


# ---------------------------------------------------------------- gravação

def _atomic_append(path: Path, lines: list[str]) -> None:
    """Acrescenta linhas reescrevendo o arquivo numa cópia e trocando de uma vez. Confere que o
    conteúdo antigo continua intacto no começo do arquivo novo (append-only)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    old = path.read_bytes() if path.exists() else b""
    if old and not old.endswith(b"\n"):
        raise HistoryError(f"{path}: última linha incompleta; rode 'python -m app.metrics_history verify'")
    new = old + "".join(line + "\n" for line in lines).encode("utf-8")
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(new)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def _ids_in(path: Path, field: str = "collection_id") -> set[str]:
    out = set()
    if not path.exists():
        return out
    with path.open(encoding="utf-8") as fh:
        for n, line in enumerate(fh, 1):
            if not line.strip():
                continue
            try:
                out.add(json.loads(line)[field])
            except (ValueError, KeyError, TypeError) as exc:
                raise HistoryError(f"{path}:{n}: linha inválida ({exc})") from exc
    return out


def write_collections(collections: list[tuple[dict, list[dict]]], root: Path | None = None) -> dict:
    """Grava várias coletas (cada uma: índice + registros). Pula as que já estão no arquivo do dia.
    Devolve contadores {"collections_new", "collections_skipped", "records_new"}."""
    root = root or HISTORY_DIR
    by_file: dict[Path, list[tuple[dict, list[dict]]]] = defaultdict(list)
    for index, records in collections:
        by_file[root / index["file"]].append((index, records))
    index_path = root / INDEX_NAME
    indexed = _ids_in(index_path)
    stats = Counter()
    pending_index: list[dict] = []
    for path in sorted(by_file):
        present = _ids_in(path)
        lines = []
        for index, records in by_file[path]:
            cid = index["collection_id"]
            if cid in present:
                stats["collections_skipped"] += 1
            else:
                present.add(cid)
                lines += [_dumps(r) for r in records]
                stats["collections_new"] += 1
                stats["records_new"] += len(records)
            if cid not in indexed:  # inclui coleta gravada antes de uma falha no índice
                indexed.add(cid)
                pending_index.append(index)
        if lines:
            _atomic_append(path, lines)
    if pending_index:
        pending_index.sort(key=lambda i: (i["collected_at"], i["collection_id"]))
        _atomic_append(index_path, [_dumps(i) for i in pending_index])
    return {k: stats.get(k, 0) for k in ("collections_new", "collections_skipped", "records_new")}


def append_metrics_file(path: Path, *, source: str = "live", source_commit: str | None = None,
                        source_run: str | None = None, root: Path | None = None,
                        published: dict | None = None) -> dict:
    """Registra no histórico a coleta gravada em `path` (normalmente state/metrics.json)."""
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    index, records = build_records(
        data, source=source, source_commit=source_commit, source_run=source_run,
        published=published_lookup() if published is None else published, tz=_timezone())
    result = write_collections([(index, records)], root)
    return {**result, "collection_id": index["collection_id"], "collected_at": index["collected_at"],
            "records": len(records)}


# ---------------------------------------------------------------- leitura e conferência

def iter_files(root: Path | None = None) -> list[Path]:
    root = root or HISTORY_DIR
    return sorted(p for p in root.glob("[0-9][0-9][0-9][0-9]-[0-9][0-9]/*.jsonl"))


def iter_records(root: Path | None = None, *, post_id: str | None = None,
                 platform: str | None = None, start: str | None = None,
                 end: str | None = None) -> Iterator[dict]:
    """Percorre as observações em ordem de arquivo (dia). start/end: AAAA-MM-DD (UTC, inclusive)."""
    for path in iter_files(root):
        day = path.stem
        if (start and day < start) or (end and day > end):
            continue
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                if not line.strip():
                    continue
                rec = json.loads(line)
                if post_id and rec.get("post_id") != post_id:
                    continue
                if platform and rec.get("platform") != platform:
                    continue
                yield rec


def verify(root: Path | None = None) -> list[str]:
    """Confere todos os arquivos: JSON válido, campos obrigatórios, versão do esquema, arquivo certo
    para a data, sem observação repetida e o índice batendo com os registros. Devolve os problemas."""
    root = root or HISTORY_DIR
    problems: list[str] = []
    counts: Counter = Counter()
    seen: set[tuple] = set()
    for path in iter_files(root):
        raw = path.read_bytes()
        if raw and not raw.endswith(b"\n"):
            problems.append(f"{path.relative_to(root)}: última linha incompleta")
        for n, line in enumerate(raw.decode("utf-8").splitlines(), 1):
            if not line.strip():
                continue
            where = f"{path.relative_to(root)}:{n}"
            try:
                rec = json.loads(line)
            except ValueError as exc:
                problems.append(f"{where}: JSON inválido ({exc})")
                continue
            missing = [k for k in REQUIRED if k not in rec]
            if missing:
                problems.append(f"{where}: faltam campos {missing}")
                continue
            if rec["schema_version"] != SCHEMA_VERSION:
                problems.append(f"{where}: versão de esquema desconhecida {rec['schema_version']}")
            if _rel_day_file(rec["collected_at"]) != path.relative_to(root).as_posix():
                problems.append(f"{where}: coleta de {rec['collected_at']} no arquivo errado")
            key = (rec["collection_id"], rec["post_id"], rec["platform"])
            if key in seen:
                problems.append(f"{where}: observação repetida {key}")
            seen.add(key)
            counts[rec["collection_id"]] += 1
    index_path = root / INDEX_NAME
    indexed: dict[str, dict] = {}
    if index_path.exists():
        for n, line in enumerate(index_path.read_text(encoding="utf-8").splitlines(), 1):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except ValueError as exc:
                problems.append(f"{INDEX_NAME}:{n}: JSON inválido ({exc})")
                continue
            if item.get("collection_id") in indexed:
                problems.append(f"{INDEX_NAME}:{n}: coleta repetida no índice")
            indexed[item.get("collection_id")] = item
    for cid, item in indexed.items():
        if counts.get(cid, 0) != item.get("records"):
            problems.append(f"{INDEX_NAME}: coleta {cid} diz {item.get('records')} registros, "
                            f"há {counts.get(cid, 0)}")
    for cid in counts.keys() - indexed.keys():
        problems.append(f"coleta {cid} sem linha no índice")
    return problems


def stats(root: Path | None = None) -> dict:
    root = root or HISTORY_DIR
    index_path = root / INDEX_NAME
    items = [json.loads(line) for line in index_path.read_text(encoding="utf-8").splitlines()
             if line.strip()] if index_path.exists() else []
    files = iter_files(root)
    return {"collections": len(items), "records": sum(i.get("records", 0) for i in items),
            "estimated_dates": sum(1 for i in items if i.get("collected_at_estimated")),
            "by_source": dict(Counter(i.get("source") for i in items)),
            "first": min((i["collected_at"] for i in items), default=None),
            "last": max((i["collected_at"] for i in items), default=None),
            "files": len(files), "bytes": sum(p.stat().st_size for p in files)
            + (index_path.stat().st_size if index_path.exists() else 0)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.metrics_history")
    sub = parser.add_subparsers(dest="cmd", required=True)
    ap = sub.add_parser("append", help="registra uma coleta (metrics.json) no histórico")
    ap.add_argument("file", nargs="?", default=str(STATE_DIR / "metrics.json"))
    ap.add_argument("--source", default="live")
    ap.add_argument("--commit", default=None, help="commit de origem, se houver")
    sub.add_parser("verify", help="confere a integridade dos arquivos")
    sub.add_parser("stats", help="resumo do histórico")
    args = parser.parse_args(argv)
    if args.cmd == "append":
        run = os.environ.get("GITHUB_RUN_ID")
        if run and os.environ.get("GITHUB_RUN_ATTEMPT"):
            run = f"{run}/{os.environ['GITHUB_RUN_ATTEMPT']}"
        res = append_metrics_file(Path(args.file), source=args.source, source_commit=args.commit,
                                  source_run=run)
        what = "já estava no histórico" if res["collections_skipped"] else f"{res['records_new']} registro(s) novos"
        print(f"histórico de métricas: coleta {res['collection_id']} ({res['collected_at']}): {what}")
        return 0
    if args.cmd == "verify":
        problems = verify()
        for p in problems[:50]:
            print(p)
        print(f"{len(problems)} problema(s)" if problems else "histórico íntegro")
        return 1 if problems else 0
    print(json.dumps(stats(), ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
