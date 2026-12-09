"""Reconstrói o histórico permanente de métricas a partir das versões antigas de state/metrics.json no Git.

Cada commit que alterou state/metrics.json guarda uma coleta inteira. Este script lê todas essas
versões (da mais antiga para a mais nova) e grava cada uma em state/metrics_history/ com o mesmo
formato das coletas novas (app/metrics_history.py), registrando o commit de origem.

- Horário da coleta: o "updated_at" do próprio metrics.json (real). Só se ele faltar usa o horário
  do commit, marcado como estimado (collected_at_estimated = true, collected_at_source = commit_time).
- Horário de publicação: o horário real de envio a cada rede guardado em state/history.json e
  state/queue.json; se não houver, a idade é calculada pelo horário da grade e marcada como tal.
- Pode rodar quantas vezes quiser: coleta já gravada (mesmo collection_id) é pulada.

Uso:
  python scripts/rebuild_metrics_history.py --dry-run      # simulação: só mostra os números
  python scripts/rebuild_metrics_history.py                # grava
  opções: --ref origin/main (padrão: origin/main, ou main se não houver) --path state/metrics.json
Precisa do histórico completo do Git (num clone raso: git fetch --unshallow origin main).
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import zlib
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import metrics_history as mh  # noqa: E402
from app.config import ROOT  # noqa: E402


def _git(*args: str, cwd: Path = ROOT) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], capture_output=True, text=True, cwd=cwd)


def default_ref(cwd: Path = ROOT) -> str:
    for ref in ("origin/main", "main"):
        if _git("rev-parse", "--verify", "-q", ref, cwd=cwd).returncode == 0:
            return ref
    raise SystemExit("não encontrei a branch main (nem origin/main)")


def versions(ref: str, path: str, cwd: Path = ROOT) -> list[tuple[str, str]]:
    """[(commit, horário do commit ISO)] que alteraram `path`, do mais antigo ao mais novo."""
    res = _git("log", "--reverse", "--format=%H %cI", ref, "--", path, cwd=cwd)
    if res.returncode:
        raise SystemExit(f"git log falhou: {res.stderr.strip()}")
    return [tuple(line.split(" ", 1)) for line in res.stdout.splitlines() if line.strip()]


def load_version(commit: str, path: str, cwd: Path = ROOT) -> dict | None:
    res = _git("show", f"{commit}:{path}", cwd=cwd)
    if res.returncode:
        return None  # arquivo apagado nesse commit
    return json.loads(res.stdout)


def collect(ref: str, path: str, cwd: Path = ROOT, published: dict | None = None) -> dict:
    """Lê todas as versões e monta as coletas. Não grava nada."""
    tz = mh._timezone()
    published = mh.published_lookup() if published is None else published
    found = versions(ref, path, cwd)
    collections, errors, seen = [], [], set()
    for commit, when in found:
        try:
            data = load_version(commit, path, cwd)
            if data is None:
                errors.append((commit, "arquivo ausente nesse commit"))
                continue
            index, records = mh.build_records(data, source="git_backfill", fallback_collected_at=when,
                                              source_commit=commit, published=published, tz=tz)
        except (ValueError, mh.HistoryError) as exc:
            errors.append((commit, str(exc)[:160]))
            continue
        if index["collection_id"] in seen:  # mesmo conteúdo em dois commits (ex.: revert)
            continue
        seen.add(index["collection_id"])
        collections.append((index, records))
    return {"found": found, "collections": collections, "errors": errors}


def summarize(result: dict, root: Path | None = None) -> dict:
    root = root or mh.HISTORY_DIR
    cols = result["collections"]
    incons, posts, platforms, per_month, per_day = Counter(), set(), Counter(), Counter(), Counter()
    bad_records, total_bytes, comp_bytes, comp = 0, 0, 0, zlib.compressobj(6)
    existing = mh._ids_in(root / mh.INDEX_NAME)
    new_records = 0
    for index, records in cols:
        if index["collection_id"] not in existing:
            new_records += len(records)
        for r in records:
            posts.add(r["post_id"])
            platforms[r["platform"]] += 1
            kinds = mh.inconsistencies(r)
            if any(k in ("metricas_null", "sem_formato", "sem_idade", "idade_negativa") for k in kinds):
                bad_records += 1
            incons.update(kinds)
            line = (mh._dumps(r) + "\n").encode("utf-8")
            total_bytes += len(line)
            comp_bytes += len(comp.compress(line))
            per_month[index["file"][:7]] += len(line)
            per_day[index["file"]] += len(line)
    comp_bytes += len(comp.flush())
    collected = sorted(i["collected_at"] for i, _ in cols)
    return {"versions_found": len(result["found"]), "versions_errors": len(result["errors"]), "collections": len(cols),
            "collections_already_saved": sum(1 for i, _ in cols if i["collection_id"] in existing),
            "estimated_dates": sum(1 for i, _ in cols if i["collected_at_estimated"]),
            "posts": len(posts), "records": sum(len(r) for _, r in cols), "records_new": new_records,
            "records_by_platform": dict(platforms), "records_with_inconsistency": bad_records,
            "inconsistencies": dict(incons), "first": collected[0] if collected else None,
            "last": collected[-1] if collected else None, "bytes": total_bytes,
            "bytes_compressed_estimate": comp_bytes, "bytes_by_month": dict(sorted(per_month.items())),
            "largest_day_file": max(per_day.items(), key=lambda kv: kv[1]) if per_day else None,
            "errors": result["errors"][:20]}


def _mb(n: int) -> str:
    return f"{n / 1_000_000:.1f} MB"


def print_summary(s: dict, dry: bool) -> None:
    print(("SIMULAÇÃO (nada gravado)" if dry else "RECONSTRUÇÃO") + "\n")
    print(f"versões de metrics.json encontradas: {s['versions_found']}")
    print(f"versões processáveis:                {s['collections']} "
          f"(com erro: {s['versions_errors']}; datas estimadas: {s['estimated_dates']})")
    print(f"coletas já no histórico:             {s['collections_already_saved']}")
    print(f"publicações recuperadas:             {s['posts']}")
    print(f"registros históricos previstos:      {s['records']} (novos: {s['records_new']})")
    print(f"  por rede: {s['records_by_platform']}")
    print(f"registros com inconsistência:        {s['records_with_inconsistency']} "
          "(métricas null, sem formato, sem idade ou idade negativa; guardados como vieram)")
    print(f"  observações: {s['inconsistencies']}")
    print(f"período coberto:                     {s['first']} → {s['last']}")
    print(f"tamanho estimado:                    {_mb(s['bytes'])} em texto "
          f"(~{_mb(s['bytes_compressed_estimate'])} comprimido no Git)")
    for month, size in s["bytes_by_month"].items():
        print(f"  {month}: {_mb(size)}")
    if s["largest_day_file"]:
        print(f"  maior arquivo diário: {s['largest_day_file'][0]} ({_mb(s['largest_day_file'][1])})")
    for commit, err in s["errors"]:
        print(f"  erro {commit[:10]}: {err}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python scripts/rebuild_metrics_history.py")
    parser.add_argument("--dry-run", action="store_true", help="só simula e mostra os números")
    parser.add_argument("--ref", default=None, help="branch/commit a percorrer (padrão: origin/main ou main)")
    parser.add_argument("--path", default="state/metrics.json")
    parser.add_argument("--json", action="store_true", help="imprime o resumo em JSON")
    args = parser.parse_args(argv)
    if _git("rev-parse", "--is-shallow-repository").stdout.strip() == "true":
        print("aviso: clone raso, só parte das versões está disponível "
              "(rode: git fetch --unshallow origin main)", file=sys.stderr)
    ref = args.ref or default_ref()
    result = collect(ref, args.path)
    summary = summarize(result)
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=1))
    else:
        print(f"ref: {ref}")
        print_summary(summary, args.dry_run)
    if args.dry_run:
        return 0
    written = mh.write_collections(result["collections"])
    print(f"\ngravado: {written['collections_new']} coleta(s) novas, {written['records_new']} registro(s); "
          f"{written['collections_skipped']} coleta(s) já existiam")
    problems = mh.verify()
    print("conferência: " + ("histórico íntegro" if not problems else f"{len(problems)} problema(s)"))
    for p in problems[:20]:
        print("  " + p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
