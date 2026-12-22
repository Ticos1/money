"""Testes do histórico permanente de métricas (app/metrics_history.py e scripts/rebuild_metrics_history.py).
Sem rede: os commits antigos são simulados num repositório Git temporário."""
import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from app import metrics_history as mh
from app.config import ROOT

TZ = ZoneInfo("America/Sao_Paulo")

_spec = importlib.util.spec_from_file_location("rebuild_metrics_history",
                                               ROOT / "scripts" / "rebuild_metrics_history.py")
rebuild = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(rebuild)


def metrics(updated_at="2026-12-01T12:00:00+00:00", **posts):
    data = {"notes": [], "posts": posts}
    if updated_at is not None:
        data["updated_at"] = updated_at
    return data


QUIZ = {"type": "quiz", "date": "2026-11-30", "time": "20:00", "title": "Pergunta?", "hook": "Gancho",
        "links": {"youtube": "https://youtube.com/shorts/abc", "instagram": "https://www.instagram.com/reel/X/",
                  "facebook": "https://www.facebook.com/1/videos/2"},
        "instagram": {"likes": 1, "comments": 0, "reach": 0, "views": 4, "avg_watch_s": 37.4},
        "facebook": {"likes": 0, "comments": 0, "views": 11},
        "youtube": {"views": 144, "likes": 3, "comments": 0}}
VERSE = {"type": "verse", "date": "2026-11-30", "time": "07:00", "title": "Jo 3:16", "hook": None,
         "links": {"facebook": "https://www.facebook.com/1_2", "instagram": "https://www.instagram.com/p/Y/"},
         "instagram": None, "facebook": {"likes": 0, "comments": 0}}
PUBLISHED = {"q1": {"youtube": "2026-11-30T23:00:00+00:00", "instagram": "2026-11-30T23:01:00+00:00",
                    "facebook": "2026-11-30T23:02:00+00:00"}}


class TempHistory(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "metrics_history"
        patcher = mock.patch.object(mh, "HISTORY_DIR", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self._tmp.cleanup)

    def records(self):
        return list(mh.iter_records(self.root))

    def write(self, data, **kw):
        kw.setdefault("source", "live")
        kw.setdefault("published", PUBLISHED)
        kw.setdefault("tz", TZ)
        return mh.write_collections([mh.build_records(data, **kw)], self.root)


class RecordTests(TempHistory):
    def test_one_line_per_post_and_platform(self):
        res = self.write(metrics(q1=QUIZ, v1=VERSE))
        recs = self.records()
        self.assertEqual(res["records_new"], 5)
        self.assertEqual(sorted((r["post_id"], r["platform"]) for r in recs),
                         [("q1", "facebook"), ("q1", "instagram"), ("q1", "youtube"),
                          ("v1", "facebook"), ("v1", "instagram")])
        self.assertEqual(len({r["collection_id"] for r in recs}), 1)
        self.assertTrue(all(r["format"] in ("quiz", "verse") for r in recs))

    def test_original_values_zero_null_and_missing_fields_preserved(self):
        self.write(metrics(q1=QUIZ, v1=VERSE))
        by = {(r["post_id"], r["platform"]): r for r in self.records()}
        self.assertEqual(by[("q1", "instagram")]["metrics"], QUIZ["instagram"])  # zeros e float iguais
        self.assertEqual(by[("q1", "instagram")]["metrics"]["reach"], 0)
        self.assertIsNone(by[("v1", "instagram")]["metrics"])  # null continua null
        self.assertNotIn("views", by[("v1", "facebook")]["metrics"])  # campo ausente continua ausente
        self.assertNotIn(("v1", "youtube"), by)  # rede sem chave no post não vira registro

    def test_real_publication_time_and_scheduled_slot(self):
        self.write(metrics(q1=QUIZ, v1=VERSE))
        by = {(r["post_id"], r["platform"]): r for r in self.records()}
        yt = by[("q1", "youtube")]
        self.assertEqual(yt["published_at"], "2026-11-30T23:00:00+00:00")
        self.assertEqual(yt["age_basis"], "published_at")
        self.assertEqual(yt["age_hours"], 13.0)
        fb = by[("v1", "facebook")]  # sem horário real: idade pela grade (07:00 de Brasília = 10:00 UTC)
        self.assertIsNone(fb["published_at"])
        self.assertEqual(fb["scheduled_at"], "2026-11-30T10:00:00+00:00")  # esquema 2: UTC
        self.assertEqual(fb["age_basis"], "scheduled_slot")
        self.assertEqual(fb["age_hours"], 26.0)

    def test_real_and_estimated_collection_dates(self):
        idx, recs = mh.build_records(metrics(q1=QUIZ), source="git_backfill",
                                     fallback_collected_at="2026-12-02T08:00:00-03:00", tz=TZ)
        self.assertFalse(idx["collected_at_estimated"])
        self.assertEqual(idx["collected_at_source"], "updated_at")
        self.assertEqual(recs[0]["collected_at"], "2026-12-01T12:00:00+00:00")
        idx, recs = mh.build_records(metrics(None, q1=QUIZ), source="git_backfill",
                                     fallback_collected_at="2026-12-02T08:00:00-03:00", tz=TZ)
        self.assertTrue(idx["collected_at_estimated"])
        self.assertEqual(idx["collected_at_source"], "commit_time")
        self.assertTrue(all(r["collected_at_estimated"] for r in recs))
        self.assertEqual(recs[0]["collected_at"], "2026-12-02T11:00:00+00:00")
        with self.assertRaises(mh.HistoryError):  # sem data nenhuma: não inventa
            mh.build_records(metrics(None, q1=QUIZ), source="live", tz=TZ)

    def test_publication_date_is_not_confused_with_collection_date(self):
        _, recs = mh.build_records(metrics(q1=QUIZ), source="live", published=PUBLISHED, tz=TZ)
        for r in recs:
            self.assertNotEqual(r["collected_at"], r["published_at"])
            self.assertEqual(r["collected_at"], "2026-12-01T12:00:00+00:00")

    def test_files_split_by_month_folder_and_day(self):
        self.write(metrics("2026-11-30T23:59:00+00:00", q1=QUIZ))
        self.write(metrics("2026-12-01T00:01:00+00:00", q1=QUIZ))
        files = [p.relative_to(self.root).as_posix() for p in mh.iter_files(self.root)]
        self.assertEqual(files, ["2026-11/2026-11-30.jsonl", "2026-12/2026-12-01.jsonl"])
        self.assertEqual(len(list(mh.iter_records(self.root, start="2026-12-01"))), 3)
        self.assertEqual(len(list(mh.iter_records(self.root, post_id="q1", platform="youtube"))), 2)

    def _index(self):
        return [json.loads(x) for x in (self.root / mh.INDEX_NAME).read_text(encoding="utf-8").splitlines()]

    def test_unchanged_numbers_are_not_repeated_in_the_same_day(self):
        changed = {**QUIZ, "youtube": {"views": 150, "likes": 3, "comments": 0}}
        self.write(metrics("2026-12-01T12:00:00+00:00", q1=QUIZ))
        res = self.write(metrics("2026-12-01T15:00:00+00:00", q1=changed))
        self.assertEqual((res["records_new"], res["records_unchanged"]), (1, 2))  # só o YouTube mudou
        yt = list(mh.iter_records(self.root, platform="youtube"))
        self.assertEqual([r["metrics"]["views"] for r in yt], [144, 150])
        self.assertEqual([(i["records"], i["unchanged"]) for i in self._index()], [(3, 0), (1, 2)])
        # voltou ao valor de antes: é mudança em relação à última linha, então entra
        self.write(metrics("2026-12-01T18:00:00+00:00", q1=QUIZ))
        self.assertEqual([r["metrics"]["views"] for r in mh.iter_records(self.root, platform="youtube")],
                         [144, 150, 144])
        self.assertEqual(mh.verify(self.root), [])

    def test_collection_without_changes_stays_in_the_index_once(self):
        self.write(metrics("2026-12-01T12:00:00+00:00", q1=QUIZ))
        for _ in range(2):  # a repetição do workflow não duplica
            self.write(metrics("2026-12-01T15:00:00+00:00", q1=QUIZ))
        self.assertEqual([(i["collected_at"][11:16], i["records"]) for i in self._index()],
                         [("12:00", 3), ("15:00", 0)])
        self.assertEqual(mh.verify(self.root), [])

    def test_each_day_file_starts_complete(self):
        self.write(metrics("2026-12-01T12:00:00+00:00", q1=QUIZ))
        self.assertEqual(self.write(metrics("2026-12-02T12:00:00+00:00", q1=QUIZ))["records_new"], 3)

    def test_status_change_is_recorded_and_late_collection_is_complete(self):
        self.write(metrics("2026-12-01T12:00:00+00:00", q1=QUIZ))
        failed = {**QUIZ, "metrics_status": {"youtube": "api_error"}}
        self.assertEqual(self.write(metrics("2026-12-01T15:00:00+00:00", q1=failed))["records_new"], 1)
        # coleta antiga recuperada do Git depois: não dá para comparar com a última linha
        self.assertEqual(self.write(metrics("2026-12-01T09:00:00+00:00", q1=QUIZ))["records_new"], 3)
        self.assertEqual(mh.verify(self.root), [])


class IdempotencyAndFailureTests(TempHistory):
    def test_same_collection_twice_does_not_duplicate(self):
        data = metrics(q1=QUIZ, v1=VERSE)
        first = self.write(data)
        second = self.write(json.loads(json.dumps(data)))  # mesmo conteúdo (outra formatação)
        self.assertEqual(first["collections_new"], 1)
        self.assertEqual(second, {"collections_new": 0, "collections_skipped": 1, "records_new": 0,
                                  "records_unchanged": 0})
        self.assertEqual(len(self.records()), 5)
        self.assertEqual(mh.verify(self.root), [])

    def test_append_only_existing_bytes_kept(self):
        self.write(metrics("2026-12-01T12:00:00+00:00", q1=QUIZ))
        path = mh.iter_files(self.root)[0]
        before = path.read_bytes()
        self.write(metrics("2026-12-01T18:00:00+00:00", q1=QUIZ, v1=VERSE))
        self.assertTrue(path.read_bytes().startswith(before))

    def test_failure_while_writing_leaves_file_intact_and_retry_works(self):
        self.write(metrics("2026-12-01T12:00:00+00:00", q1=QUIZ))
        path = mh.iter_files(self.root)[0]
        before = path.read_bytes()
        with mock.patch.object(mh.os, "replace", side_effect=OSError("disco cheio")):
            with self.assertRaises(OSError):
                self.write(metrics("2026-12-01T18:00:00+00:00", q1=QUIZ))
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual([p.name for p in path.parent.iterdir()], [path.name])  # sem temporário perdido
        self.write(metrics("2026-12-01T18:00:00+00:00", q1=QUIZ, v1=VERSE))
        self.assertEqual(len(self.records()), 5)
        self.assertEqual(mh.verify(self.root), [])

    def test_failure_after_records_before_index_is_repaired_without_duplicates(self):
        real = mh._atomic_append

        def fail_on_index(path, lines):
            if path.name == mh.INDEX_NAME:
                raise OSError("falhou no índice")
            return real(path, lines)

        data = metrics(q1=QUIZ)
        with mock.patch.object(mh, "_atomic_append", side_effect=fail_on_index):
            with self.assertRaises(OSError):
                self.write(data)
        self.assertTrue(mh.verify(self.root))  # registros sem índice: a conferência acusa
        res = self.write(data)
        self.assertEqual(res["records_new"], 0)
        self.assertEqual(len(self.records()), 3)
        self.assertEqual(mh.verify(self.root), [])

    def test_truncated_file_is_never_written_over(self):
        self.write(metrics("2026-12-01T12:00:00+00:00", q1=QUIZ))
        path = mh.iter_files(self.root)[0]
        path.write_bytes(path.read_bytes() + b'{"schema_version":1,"coll')
        broken = path.read_bytes()
        with self.assertRaises(mh.HistoryError):
            self.write(metrics("2026-12-01T18:00:00+00:00", q1=QUIZ))
        self.assertEqual(path.read_bytes(), broken)
        self.assertTrue(any("incompleta" in p for p in mh.verify(self.root)))


class IntegrityTests(TempHistory):
    def test_verify_detects_problems(self):
        self.write(metrics(q1=QUIZ))
        path = mh.iter_files(self.root)[0]
        lines = path.read_text(encoding="utf-8").splitlines()
        self.assertEqual(mh.verify(self.root), [])
        for line in lines:  # cada linha é um JSON completo com os campos obrigatórios
            rec = json.loads(line)
            self.assertTrue(set(mh.REQUIRED) <= rec.keys())
        path.write_text("\n".join(lines + [lines[0], "não é json"]) + "\n", encoding="utf-8")
        problems = mh.verify(self.root)
        self.assertTrue(any("repetida" in p for p in problems))
        self.assertTrue(any("JSON inválido" in p for p in problems))
        self.assertTrue(any("diz 3 registros" in p for p in problems))

    def test_verify_detects_record_in_wrong_day_file(self):
        self.write(metrics(q1=QUIZ))
        src = mh.iter_files(self.root)[0]
        dst = self.root / "2026-12" / "2026-12-02.jsonl"
        src.rename(dst)
        self.assertTrue(any("arquivo errado" in p for p in mh.verify(self.root)))


def _git(cwd, *args, env=None):
    subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True,
                   env={**os.environ, **(env or {})})


class GitRebuildTests(TempHistory):
    """Repositório temporário com várias versões de state/metrics.json, como na branch main."""

    def setUp(self):
        super().setUp()
        self.repo = Path(self._tmp.name) / "repo"
        (self.repo / "state").mkdir(parents=True)
        _git(self.repo, "init", "-q", "-b", "main")
        _git(self.repo, "config", "user.email", "t@t")
        _git(self.repo, "config", "user.name", "t")
        versions = [
            ("2026-11-29T10:00:00+00:00", json.dumps(metrics("2026-11-29T09:58:00+00:00", q1=QUIZ))),
            ("2026-11-30T10:00:00+00:00", json.dumps(metrics(None, q1=QUIZ, v1=VERSE), indent=1)),
            ("2026-11-30T12:00:00+00:00", "{ quebrado"),
            ("2026-12-01T12:05:00+00:00", json.dumps(metrics(q1=QUIZ, v1=VERSE))),
        ]
        for when, text in versions:
            (self.repo / "state" / "metrics.json").write_text(text, encoding="utf-8")
            _git(self.repo, "add", "-A")
            _git(self.repo, "commit", "-q", "-m", "métricas",
                 env={"GIT_COMMITTER_DATE": when, "GIT_AUTHOR_DATE": when})
        (self.repo / "outro.txt").write_text("x")  # commit que não mexe nas métricas
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-q", "-m", "outro")

    def collect(self):
        return rebuild.collect("main", "state/metrics.json", cwd=self.repo, published=PUBLISHED)

    def test_recovers_old_versions_with_commit_reference(self):
        result = self.collect()
        self.assertEqual(len(result["found"]), 4)
        self.assertEqual(len(result["collections"]), 3)
        self.assertEqual(len(result["errors"]), 1)  # versão com JSON quebrado é relatada, não inventada
        commits = [c for c, _ in result["found"]]
        idx = [i for i, _ in result["collections"]]
        self.assertEqual([i["source_commit"] for i in idx], [commits[0], commits[1], commits[3]])
        self.assertTrue(all(i["source"] == "git_backfill" for i in idx))
        self.assertEqual([i["collected_at_estimated"] for i in idx], [False, True, False])
        self.assertEqual(idx[1]["collected_at"], "2026-11-30T10:00:00+00:00")  # horário do commit
        self.assertEqual(idx[0]["collected_at"], "2026-11-29T09:58:00+00:00")  # updated_at real

    def test_summary_numbers(self):
        s = rebuild.summarize(self.collect(), self.root)
        self.assertEqual((s["versions_found"], s["collections"], s["versions_errors"]), (4, 3, 1))
        self.assertEqual(s["records"], 3 + 5 + 5)
        self.assertEqual(s["posts"], 2)
        self.assertEqual(s["estimated_dates"], 1)
        self.assertEqual(s["inconsistencies"]["metricas_null"], 2)
        self.assertEqual(s["first"], "2026-11-29T09:58:00+00:00")
        self.assertGreater(s["bytes"], 0)

    def test_rebuild_is_idempotent(self):
        first = mh.write_collections(self.collect()["collections"], self.root)
        snapshot = {p: p.read_bytes() for p in self.root.rglob("*.jsonl")}
        second = mh.write_collections(self.collect()["collections"], self.root)
        self.assertEqual(first["records_new"], 13)
        self.assertEqual(second["records_new"], 0)
        self.assertEqual(second["collections_skipped"], 3)
        self.assertEqual({p: p.read_bytes() for p in self.root.rglob("*.jsonl")}, snapshot)
        self.assertEqual(rebuild.summarize(self.collect(), self.root)["records_new"], 0)
        self.assertEqual(mh.verify(self.root), [])

    def test_live_collection_already_rebuilt_is_not_duplicated(self):
        """A coleta gravada ao vivo e a mesma versão lida depois do Git têm o mesmo identificador."""
        latest = json.loads((self.repo / "state" / "metrics.json").read_text())
        live = self.write(latest)
        rebuilt = mh.write_collections(self.collect()["collections"], self.root)
        self.assertEqual(live["collections_new"], 1)
        self.assertEqual(rebuilt["collections_new"], 2)
        self.assertEqual(rebuilt["collections_skipped"], 1)
        self.assertEqual(mh.verify(self.root), [])


class WorkflowIntegrationTests(TempHistory):
    def test_publish_workflow_appends_after_copy_inside_retry_loop(self):
        text = (ROOT / ".github" / "workflows" / "publish.yml").read_text(encoding="utf-8")
        step = text[text.index("- name: Salvar métricas"):text.index("- name: Resumo semanal")]
        self.assertIn("python -m app.metrics_history append state/metrics.json", step)
        self.assertLess(step.index('cp "$RUNNER_TEMP/metrics.json" state/metrics.json'),
                        step.index("app.metrics_history append"))
        self.assertLess(step.index("git reset -q --hard"), step.index("app.metrics_history append"))
        self.assertLess(step.index("app.metrics_history append"), step.index("git add state"))
        self.assertIn("|| echo", step[step.index("app.metrics_history append"):])  # não derruba o passo

    def test_cli_append_like_the_workflow_with_retries(self):
        """Simula o passo do workflow: grava, "reset --hard" (tentativa refeita) e grava de novo."""
        work = Path(self._tmp.name) / "state"
        work.mkdir()
        mfile = work / "metrics.json"
        mfile.write_text(json.dumps(metrics(q1=QUIZ, v1=VERSE), indent=1), encoding="utf-8")
        with mock.patch.object(mh, "published_lookup", return_value=PUBLISHED), \
                mock.patch.dict(os.environ, {"GITHUB_RUN_ID": "99", "GITHUB_RUN_ATTEMPT": "2"}):
            self.assertEqual(mh.main(["append", str(mfile)]), 0)
            self.assertEqual(mh.main(["append", str(mfile)]), 0)  # nova tentativa, mesma coleta
        self.assertEqual(len(self.records()), 5)
        index = [json.loads(line) for line in (self.root / mh.INDEX_NAME).read_text().splitlines()]
        self.assertEqual(len(index), 1)
        self.assertEqual(index[0]["source"], "live")
        self.assertEqual(index[0]["source_run"], "99/2")
        self.assertEqual(mh.main(["verify"]), 0)
        self.assertEqual(mh.stats(self.root)["records"], 5)

    def test_metrics_json_untouched_by_append(self):
        work = Path(self._tmp.name) / "m.json"
        text = json.dumps(metrics(q1=QUIZ), indent=1)
        work.write_text(text, encoding="utf-8")
        mh.append_metrics_file(work, published=PUBLISHED, root=self.root)
        self.assertEqual(work.read_text(encoding="utf-8"), text)


if __name__ == "__main__":
    unittest.main()
