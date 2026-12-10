"""Etapa 4: crescimento das contas (seguidores do Facebook/Instagram, inscritos do YouTube).

Coleta por plataforma (respostas simuladas, sem rede), status de falha sem virar zero, contagem
arredondada/oculta do YouTube, histórico só-acrescenta e idempotente, retomada após falha parcial,
variações (negativas, com lacunas, sem histórico) e estados vazios do painel (growth.js no Node)."""
import json
import shutil
import subprocess
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from app import account_metrics as am
from app.publishers import PublishError, meta

UTC = ZoneInfo("UTC")
TZ = ZoneInfo("America/Sao_Paulo")
ROOT = Path(__file__).resolve().parents[1]
YT_ENV = {"YT_CLIENT_ID": "id", "YT_CLIENT_SECRET": "sec", "YT_REFRESH_TOKEN": "ref"}


class FakeResp:
    def __init__(self, status, data):
        self.status_code, self._data = status, data

    def json(self):
        return self._data


def meta_call(fb=None, ig=None):
    """_call simulado: fb/ig = dict de resposta ou exceção."""
    def call(method, path, **params):
        res = {"P1": fb, "IG1": ig}[path]
        if isinstance(res, Exception):
            raise res
        return res
    return call


def run_meta(fb=None, ig=None, ig_id="IG1", want=("facebook", "instagram"), account_error=None):
    acc = mock.Mock(ig_id=ig_id, page_id="P1", page_token="T")
    with mock.patch.object(meta, "MetaAccount", side_effect=account_error, return_value=acc), \
            mock.patch.object(meta, "_call", side_effect=meta_call(fb, ig)):
        return {o["platform"]: o for o in am.collect_meta("TOKEN", None, want)}


def run_youtube(get_resp=None, token=None, get_exc=None, env=YT_ENV):
    token = {"access_token": "AT"} if token is None else token
    with mock.patch.object(am.requests, "post", return_value=FakeResp(200, token)), \
            mock.patch.object(am.requests, "get", side_effect=get_exc, return_value=get_resp):
        return {o["metric"]: o for o in am.collect_youtube(env)}


def yt_ok(stats, cid="UC1"):
    return FakeResp(200, {"items": [{"id": cid, "statistics": stats}]})


def rec(platform, day, value, status="available", at=None, cid=None, precision=None, account="A1"):
    metric = am.PRIMARY[platform]
    if status != "available":
        value = None
    precision = precision if precision is not None else am.precision_of(platform, metric, value)
    at = at or f"{day}T10:00:00+00:00"
    cid = cid or f"c-{platform}-{at}"
    return {"schema_version": 1, "record_id": f"{cid}-{metric}", "collection_id": cid, "observation_date": day,
            "timezone": "America/Sao_Paulo", "collected_at": at, "platform": platform, "account_id": account,
            "metric": metric, "value": value, "status": status, "definition": "d", "source": "s",
            "endpoint": "e", "precision": precision}


# ------------------------------------------------------------------ coleta: Facebook e Instagram

class MetaCollectTests(unittest.TestCase):
    def test_valid_responses(self):
        out = run_meta(fb={"followers_count": 1520, "id": "P1"}, ig={"followers_count": 830})
        self.assertEqual((out["facebook"]["value"], out["facebook"]["status"]), (1520, "available"))
        self.assertEqual((out["instagram"]["value"], out["instagram"]["status"]), (830, "available"))
        self.assertEqual(out["facebook"]["account_id"], "P1")
        self.assertEqual(out["instagram"]["account_id"], "IG1")
        self.assertEqual(out["facebook"]["precision"], am.EXACT)

    def test_zero_is_zero(self):
        out = run_meta(fb={"followers_count": 0}, ig={"followers_count": 0})
        self.assertEqual((out["facebook"]["value"], out["facebook"]["status"]), (0, "available"))
        self.assertEqual((out["instagram"]["value"], out["instagram"]["status"]), (0, "available"))

    def test_missing_field_is_null_not_zero(self):
        out = run_meta(fb={"id": "P1"}, ig={"followers_count": None})
        for p in ("facebook", "instagram"):
            self.assertIsNone(out[p]["value"])
            self.assertEqual(out[p]["status"], "missing")
            self.assertIsNone(out[p]["precision"])

    def test_fan_count_is_not_used_as_followers(self):
        out = run_meta(fb={"fan_count": 999}, ig={"followers_count": 5})
        self.assertIsNone(out["facebook"]["value"])
        self.assertEqual(out["facebook"]["status"], "missing")

    def test_permission_denied(self):
        err = PublishError("Meta: (#10) Requires pages_read_engagement permission (código 10)")
        out = run_meta(fb=err, ig={"followers_count": 7})
        self.assertEqual(out["facebook"]["status"], "permission_denied")
        self.assertIsNone(out["facebook"]["value"])
        self.assertEqual(out["instagram"]["value"], 7)  # uma rede não derruba a outra

    def test_api_error(self):
        out = run_meta(fb={"followers_count": 3}, ig=PublishError("Meta: Service temporarily unavailable (código 2)"))
        self.assertEqual(out["instagram"]["status"], "api_error")
        self.assertIsNone(out["instagram"]["value"])
        self.assertEqual(out["facebook"]["value"], 3)

    def test_instagram_not_connected(self):
        out = run_meta(fb={"followers_count": 3}, ig_id=None)
        self.assertEqual(out["instagram"]["status"], "not_configured")

    def test_account_discovery_failure_marks_both(self):
        out = run_meta(account_error=PublishError("nenhuma Página do Facebook encontrada para esse token"))
        self.assertEqual({o["status"] for o in out.values()}, {"api_error"})

    def test_no_token_is_not_configured(self):
        out = {o["platform"]: o for o in am.collect_meta(None, None)}
        self.assertEqual({o["status"] for o in out.values()}, {"not_configured"})

    def test_error_detail_has_no_credentials(self):
        err = PublishError("falha de conexão com a Meta: https://graph.facebook.com/v25.0/P1?access_token=SECRET123&x=1")
        out = run_meta(fb=err, ig={"followers_count": 1})
        self.assertNotIn("SECRET123", out["facebook"]["status_detail"])
        self.assertIn("access_token=***", out["facebook"]["status_detail"])


# ------------------------------------------------------------------ coleta: YouTube

class YouTubeCollectTests(unittest.TestCase):
    def test_valid_small_count_is_exact(self):
        out = run_youtube(yt_ok({"subscriberCount": "742", "viewCount": "51000", "hiddenSubscriberCount": False}))
        s = out["subscriber_count"]
        self.assertEqual((s["value"], s["status"], s["precision"]), (742, "available", am.EXACT))
        self.assertEqual(s["account_id"], "UC1")
        self.assertEqual(out["channel_view_count"]["value"], 51000)

    def test_rounded_count_is_flagged(self):
        out = run_youtube(yt_ok({"subscriberCount": "12300", "hiddenSubscriberCount": False}))
        self.assertEqual(out["subscriber_count"]["precision"], am.ROUNDED_3SF)
        self.assertEqual(am.bounds(12300, am.ROUNDED_3SF), (12300, 12399))
        self.assertEqual(am.bounds(1000, am.ROUNDED_3SF), (1000, 1009))
        self.assertEqual(am.bounds(123000, am.ROUNDED_3SF), (123000, 123999))

    def test_zero_subscribers(self):
        out = run_youtube(yt_ok({"subscriberCount": "0", "hiddenSubscriberCount": False}))
        self.assertEqual((out["subscriber_count"]["value"], out["subscriber_count"]["status"]), (0, "available"))

    def test_hidden_without_value(self):
        out = run_youtube(yt_ok({"hiddenSubscriberCount": True, "viewCount": "10"}))
        s = out["subscriber_count"]
        self.assertEqual((s["value"], s["status"]), (None, "hidden"))
        self.assertTrue(s["hidden_publicly"])

    def test_hidden_publicly_but_owner_sees_value(self):
        out = run_youtube(yt_ok({"hiddenSubscriberCount": True, "subscriberCount": "250"}))
        s = out["subscriber_count"]
        self.assertEqual((s["value"], s["status"]), (250, "available"))
        self.assertTrue(s["hidden_publicly"])

    def test_missing_field(self):
        out = run_youtube(yt_ok({"hiddenSubscriberCount": False}))
        self.assertEqual((out["subscriber_count"]["value"], out["subscriber_count"]["status"]), (None, "missing"))
        self.assertEqual(out["channel_view_count"]["status"], "missing")

    def test_permission_denied_403(self):
        out = run_youtube(FakeResp(403, {"error": {"message": "insufficientPermissions"}}))
        self.assertEqual({o["status"] for o in out.values()}, {"permission_denied"})
        self.assertTrue(all(o["value"] is None for o in out.values()))

    def test_api_error_500_and_network(self):
        out = run_youtube(FakeResp(500, {"error": {"message": "backendError"}}))
        self.assertEqual(out["subscriber_count"]["status"], "api_error")
        out = run_youtube(get_exc=am.requests.ConnectionError("boom"))
        self.assertEqual(out["subscriber_count"]["status"], "api_error")

    def test_token_refused(self):
        out = run_youtube(token={"error": "invalid_grant"})
        self.assertEqual(out["subscriber_count"]["status"], "permission_denied")

    def test_not_configured(self):
        out = run_youtube(env={})
        self.assertEqual(out["subscriber_count"]["status"], "not_configured")

    def test_no_channel(self):
        out = run_youtube(FakeResp(200, {"items": []}))
        self.assertEqual(out["subscriber_count"]["status"], "missing")


# ------------------------------------------------------------------ coleta completa e histórico

NOW = datetime(2026, 12, 10, 9, 30, tzinfo=UTC)  # 06:30 em Brasília


def fake_collect(fb=None, ig=None, yt=None, now=NOW, platforms=am.PLATFORMS):
    yt = yt or yt_ok({"subscriberCount": "742", "viewCount": "100"})
    acc = mock.Mock(ig_id="IG1", page_id="P1", page_token="T")
    with mock.patch.object(meta, "MetaAccount", return_value=acc), \
            mock.patch.object(meta, "_call", side_effect=meta_call(fb, ig)), \
            mock.patch.object(am.requests, "post", return_value=FakeResp(200, {"access_token": "AT"})), \
            mock.patch.object(am.requests, "get", return_value=yt):
        return am.collect(platforms, now=now, tz=TZ, env={"META_ACCESS_TOKEN": "T", **YT_ENV}, run_id="1/1")


class HistoryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name) / "account_metrics_history"

    def tearDown(self):
        self.tmp.cleanup()

    def test_collection_records(self):
        data = fake_collect(fb={"followers_count": 10}, ig={"followers_count": 20})
        self.assertEqual(data["observation_date"], "2026-12-10")
        self.assertEqual(data["collected_at"], "2026-12-10T09:30:00+00:00")
        recs = {(r["platform"], r["metric"]): r for r in data["records"]}
        self.assertEqual(set(recs), set(am.METRICS))
        for r in data["records"]:
            for k in am.REQUIRED:
                self.assertIn(k, r)
            self.assertNotIn("T", {r["account_id"]})  # nenhuma credencial
        self.assertNotIn("TOKEN", json.dumps(data))

    def test_one_platform_failing_does_not_stop_others(self):
        acc = mock.Mock(ig_id="IG1", page_id="P1", page_token="T")
        with mock.patch.object(meta, "MetaAccount", return_value=acc), \
                mock.patch.object(meta, "_call", side_effect=RuntimeError("inesperado")), \
                mock.patch.object(am.requests, "post", return_value=FakeResp(200, {"access_token": "AT"})), \
                mock.patch.object(am.requests, "get", return_value=yt_ok({"subscriberCount": "5"})):
            data = am.collect(now=NOW, tz=TZ, env={"META_ACCESS_TOKEN": "T", **YT_ENV}, run_id="r")
        st = {(r["platform"], r["metric"]): r["status"] for r in data["records"]}
        self.assertEqual(st[("facebook", "followers_count")], "api_error")
        self.assertEqual(st[("instagram", "followers_count")], "api_error")
        self.assertEqual(st[("youtube", "subscriber_count")], "available")

    def test_append_persists_and_is_idempotent(self):
        data = fake_collect(fb={"followers_count": 10}, ig={"followers_count": 20})
        self.assertEqual(am.append(data, self.root)["records_new"], 4)
        res = am.append(data, self.root)  # retry do workflow com a mesma coleta
        self.assertEqual((res["records_new"], res["records_skipped"]), (0, 4))
        self.assertEqual(len(am.load_records(self.root)), 4)
        self.assertTrue((self.root / "2026-12.jsonl").exists())
        self.assertEqual(am.verify(self.root), [])

    def test_append_only_keeps_previous_lines(self):
        first = fake_collect(fb={"followers_count": 10}, ig={"followers_count": 20})
        am.append(first, self.root)
        before = (self.root / "2026-12.jsonl").read_bytes()
        second = fake_collect(fb={"followers_count": 12}, ig={"followers_count": 21},
                              now=datetime(2026, 12, 11, 9, 30, tzinfo=UTC))
        am.append(second, self.root)
        after = (self.root / "2026-12.jsonl").read_bytes()
        self.assertTrue(after.startswith(before))
        self.assertEqual(len(am.load_records(self.root)), 8)

    def test_month_files(self):
        am.append(fake_collect(fb={"followers_count": 1}, ig={"followers_count": 1},
                               now=datetime(2026, 12, 31, 12, tzinfo=UTC)), self.root)
        am.append(fake_collect(fb={"followers_count": 1}, ig={"followers_count": 1},
                               now=datetime(2027, 1, 1, 12, tzinfo=UTC)), self.root)
        self.assertEqual([p.name for p in am.iter_files(self.root)], ["2026-12.jsonl", "2027-01.jsonl"])
        self.assertEqual(am.verify(self.root), [])

    def test_observation_date_uses_project_timezone(self):
        data = fake_collect(fb={"followers_count": 1}, ig={"followers_count": 1},
                            now=datetime(2026, 12, 11, 1, 0, tzinfo=UTC))  # 22:00 de 10/12 em Brasília
        self.assertEqual(data["observation_date"], "2026-12-10")

    def test_failed_collection_never_stored_as_count(self):
        data = fake_collect(fb=PublishError("Meta: erro (código 2)"), ig={"followers_count": 3})
        am.append(data, self.root)
        fb = [r for r in am.load_records(self.root) if r["platform"] == "facebook"][0]
        self.assertEqual((fb["value"], fb["status"]), (None, "api_error"))
        bad = dict(data["records"][0], status="api_error", value=5, record_id="x")
        with self.assertRaises(am.AccountHistoryError):
            am.append({"records": [bad]}, self.root)

    def test_jsonl_integrity_checks(self):
        am.append(fake_collect(fb={"followers_count": 1}, ig={"followers_count": 1}), self.root)
        path = self.root / "2026-12.jsonl"
        lines = path.read_text().splitlines()
        path.write_text("\n".join(lines + [lines[0], "{quebrado"]) + "\n")
        problems = am.verify(self.root)
        self.assertTrue(any("repetido" in p for p in problems))
        self.assertTrue(any("JSON inválido" in p for p in problems))
        path.write_text("\n".join(lines))  # sem \n no fim
        self.assertTrue(any("incompleta" in p for p in am.verify(self.root)))
        with self.assertRaises(am.AccountHistoryError):  # não grava em cima de linha pela metade
            am.append(fake_collect(fb={"followers_count": 2}, ig={"followers_count": 2},
                                   now=datetime(2026, 12, 12, 10, tzinfo=UTC)), self.root)

    def test_due_platforms_and_partial_failure_recovery(self):
        today = "2026-12-10"
        self.assertEqual(am.due_platforms([], today), ["facebook", "instagram", "youtube"])
        data = fake_collect(fb={"followers_count": 10}, ig=PublishError("Meta: instável (código 2)"))
        am.append(data, self.root)
        recs = am.load_records(self.root)
        # só o Instagram (erro passageiro) volta a ser coletado; Facebook e YouTube já estão feitos hoje
        self.assertEqual(am.due_platforms(recs, today), ["instagram"])
        retry = fake_collect(ig={"followers_count": 22}, platforms=("instagram",),
                             now=datetime(2026, 12, 10, 12, 30, tzinfo=UTC))
        self.assertEqual({r["platform"] for r in retry["records"]}, {"instagram"})
        am.append(retry, self.root)
        recs = am.load_records(self.root)
        self.assertEqual(am.due_platforms(recs, today), [])
        self.assertEqual(am.due_platforms(recs, "2026-12-11"), ["facebook", "instagram", "youtube"])
        ig = am.series(recs, "instagram")
        self.assertEqual([(p["date"], p["value"]) for p in ig], [("2026-12-10", 22)])

    def test_permission_denied_not_retried_same_day_and_attempt_limit(self):
        recs = [rec("facebook", "2026-12-10", None, "permission_denied")]
        self.assertNotIn("facebook", am.due_platforms(recs, "2026-12-10"))
        recs = [rec("instagram", "2026-12-10", None, "api_error", at=f"2026-12-10T{h}:00:00+00:00") for h in (10, 13, 16)]
        self.assertNotIn("instagram", am.due_platforms(recs, "2026-12-10"))
        self.assertIn("instagram", am.due_platforms(recs[:2], "2026-12-10"))

    def test_cli_collect_skips_when_already_done(self):
        state_dir = Path(self.tmp.name)
        am.append(fake_collect(fb={"followers_count": 1}, ig={"followers_count": 1}), self.root)
        out = state_dir / "out.json"
        local = datetime(2026, 12, 10, 8, 0, tzinfo=TZ)
        with mock.patch.object(am.config, "STATE_DIR", state_dir), \
                mock.patch.object(am, "project_tz", return_value=TZ), \
                mock.patch.object(am, "_local_now", return_value=local), \
                mock.patch.object(am, "collect", side_effect=AssertionError("não deveria chamar as APIs")):
            self.assertEqual(am.main(["collect", "--out", str(out)]), 0)
        self.assertFalse(out.exists())

    def test_cli_collect_waits_until_collect_after(self):
        out = Path(self.tmp.name) / "out.json"
        with mock.patch.object(am.config, "STATE_DIR", Path(self.tmp.name)), \
                mock.patch.object(am, "project_tz", return_value=TZ), \
                mock.patch.object(am, "_local_now", return_value=datetime(2026, 12, 10, 0, 7, tzinfo=TZ)), \
                mock.patch.object(am, "collect", side_effect=AssertionError("cedo demais")):
            self.assertEqual(am.main(["collect", "--out", str(out)]), 0)
        self.assertFalse(out.exists())

    def test_cli_append_writes_summary(self):
        state_dir = Path(self.tmp.name)
        f = state_dir / "c.json"
        f.write_text(json.dumps(fake_collect(fb={"followers_count": 5}, ig={"followers_count": 6})))
        with mock.patch.object(am.config, "STATE_DIR", state_dir):
            self.assertEqual(am.main(["append", str(f)]), 0)
            self.assertEqual(am.main(["append", str(f)]), 0)
            self.assertEqual(am.main(["verify"]), 0)
        summary = json.loads((state_dir / "account_metrics.json").read_text())
        self.assertEqual(summary["platforms"]["facebook"]["latest"]["value"], 5)
        self.assertEqual(summary["observations"], 4)


# ------------------------------------------------------------------ crescimento

class GrowthTests(unittest.TestCase):
    def test_daily_deltas_and_cumulative(self):
        recs = [rec("facebook", "2026-12-01", 1000), rec("facebook", "2026-12-02", 1012),
                rec("facebook", "2026-12-03", 1019)]
        pts = am.series(recs, "facebook")
        d = am.deltas(pts)
        self.assertEqual([x["delta"] for x in d], [12, 7])
        self.assertTrue(all(x["daily"] and x["days"] == 1 and x["exact"] for x in d))
        self.assertEqual(am.change(pts[0], pts[-1])["delta"], 19)

    def test_negative_change_is_kept(self):
        pts = am.series([rec("instagram", "2026-12-01", 500), rec("instagram", "2026-12-02", 493)], "instagram")
        c = am.deltas(pts)[0]
        self.assertEqual(c["delta"], -7)
        self.assertTrue(c["conclusive"])

    def test_gap_is_not_daily_growth(self):
        pts = am.series([rec("facebook", "2026-12-01", 100), rec("facebook", "2026-12-05", 120)], "facebook")
        c = am.deltas(pts)[0]
        self.assertEqual((c["delta"], c["days"], c["daily"]), (20, 4, False))
        self.assertEqual(c["hours"], 96.0)

    def test_failures_are_skipped_not_zero(self):
        recs = [rec("facebook", "2026-12-01", 100), rec("facebook", "2026-12-02", None, "api_error"),
                rec("facebook", "2026-12-03", 104)]
        pts = am.series(recs, "facebook")
        self.assertEqual([p["value"] for p in pts], [100, 104])
        self.assertEqual(am.deltas(pts)[0]["days"], 2)

    def test_zero_count_is_valid_point(self):
        pts = am.series([rec("youtube", "2026-12-01", 0), rec("youtube", "2026-12-02", 3)], "youtube")
        self.assertEqual(am.deltas(pts)[0]["delta"], 3)

    def test_last_observation_of_day_wins(self):
        recs = [rec("facebook", "2026-12-01", 100, at="2026-12-01T09:00:00+00:00"),
                rec("facebook", "2026-12-01", 101, at="2026-12-01T15:00:00+00:00")]
        self.assertEqual([p["value"] for p in am.series(recs, "facebook")], [101])

    def test_other_account_not_mixed(self):
        recs = [rec("facebook", "2026-12-01", 5000, account="OLD"), rec("facebook", "2026-12-02", 10, account="NEW")]
        self.assertEqual([p["value"] for p in am.series(recs, "facebook")], [10])

    def test_no_previous_observation(self):
        pts = am.series([rec("facebook", "2026-12-01", 100)], "facebook")
        self.assertEqual(am.deltas(pts), [])
        w = am.window_change(pts, 7)
        self.assertEqual(w["status"], "insufficient_history")
        self.assertNotIn("delta", w)
        self.assertEqual(am.window_change([], 7)["status"], "no_data")

    def test_window_change(self):
        recs = [rec("facebook", f"2026-12-{d:02d}", 100 + d) for d in range(1, 11)]
        w = am.window_change(am.series(recs, "facebook"), 7)
        self.assertEqual((w["status"], w["from_date"], w["to_date"], w["delta"], w["days"]),
                         ("available", "2026-12-03", "2026-12-10", 7, 7))
        w30 = am.window_change(am.series(recs, "facebook"), 30)
        self.assertEqual(w30["status"], "insufficient_history")
        self.assertEqual((w30["history_days"], w30["partial"]["delta"]), (9, 9))

    def test_window_with_gap_reports_real_interval(self):
        recs = [rec("facebook", "2026-12-01", 100), rec("facebook", "2026-12-10", 130)]
        w = am.window_change(am.series(recs, "facebook"), 7)
        self.assertEqual((w["days"], w["delta"], w["interval_exceeds_window"]), (9, 30, True))

    def test_rounded_youtube_change_inconclusive(self):
        recs = [rec("youtube", "2026-12-01", 12300), rec("youtube", "2026-12-02", 12300)]
        c = am.deltas(am.series(recs, "youtube"))[0]
        self.assertEqual(c["delta"], 0)
        self.assertFalse(c["exact"])
        self.assertFalse(c["conclusive"])
        self.assertEqual((c["delta_min"], c["delta_max"]), (-99, 99))

    def test_rounded_youtube_change_conclusive_when_large(self):
        recs = [rec("youtube", "2026-12-01", 12300), rec("youtube", "2026-12-08", 12500)]
        c = am.deltas(am.series(recs, "youtube"))[0]
        self.assertTrue(c["conclusive"])
        self.assertEqual((c["delta_min"], c["delta_max"]), (101, 299))

    def test_crossing_rounding_threshold(self):
        recs = [rec("youtube", "2026-12-01", 999), rec("youtube", "2026-12-02", 1000)]
        c = am.deltas(am.series(recs, "youtube"))[0]
        self.assertEqual((c["delta_min"], c["delta_max"], c["conclusive"]), (1, 10, True))

    def test_summary_keeps_platforms_separate(self):
        recs = [rec("facebook", "2026-12-01", 100), rec("instagram", "2026-12-01", 50),
                rec("youtube", "2026-12-01", None, "permission_denied")]
        s = am.summarize(recs, now=NOW)
        self.assertEqual(set(s["platforms"]), {"facebook", "instagram", "youtube"})
        self.assertEqual(set(s), {"schema_version", "updated_at", "observations", "platforms", "history_since"})
        self.assertIsNone(s["platforms"]["youtube"]["latest"])
        self.assertEqual(s["platforms"]["youtube"]["last_attempt"]["status"], "permission_denied")
        self.assertEqual(s["history_since"], "2026-12-01")

    def test_empty_summary(self):
        s = am.summarize([], now=NOW)
        self.assertEqual(s["observations"], 0)
        self.assertIsNone(s["history_since"])
        for p in s["platforms"].values():
            self.assertEqual((p["latest"], p["last_attempt"], p["series"]), (None, None, []))


# ------------------------------------------------------------------ painel (growth.js no Node)

@unittest.skipUnless(shutil.which("node"), "node não instalado")
class DashboardViewTests(unittest.TestCase):
    def view(self, summary):
        script = ("const g = require(process.argv[1]); let d = ''; process.stdin.on('data', c => d += c);"
                  "process.stdin.on('end', () => console.log(JSON.stringify(g.growthView(JSON.parse(d)))));")
        out = subprocess.run(["node", "-e", script, str(ROOT / "dashboard/public/growth.js")],
                             input=json.dumps(summary), capture_output=True, text=True, check=True)
        return json.loads(out.stdout)

    def test_waiting_before_first_collection(self):
        for summary in (None, am.summarize([], now=NOW)):
            v = self.view(summary)
            self.assertTrue(v["empty"])
            self.assertEqual({c["state"] for c in v["cards"]}, {"waiting"})
            self.assertTrue(all(c["message"] == "Aguardando primeiras observações." for c in v["cards"]))
            self.assertTrue(all("value" not in c for c in v["cards"]))

    def test_unavailable_shows_reason_not_zero(self):
        s = am.summarize([rec("facebook", "2026-12-01", 100),
                          rec("youtube", "2026-12-01", None, "permission_denied")], now=NOW)
        v = {c["key"]: c for c in self.view(s)["cards"]}
        self.assertFalse(self.view(s)["empty"])
        self.assertEqual(v["youtube"]["state"], "unavailable")
        self.assertIn("permissão", v["youtube"]["message"])
        self.assertNotIn("value", v["youtube"])
        self.assertEqual(v["instagram"]["state"], "waiting")
        self.assertEqual(v["facebook"]["value"], "100")
        self.assertEqual(v["facebook"]["c7"]["text"], "—")  # 1 observação: sem variação

    def test_rounded_warning_and_inconclusive(self):
        recs = [rec("youtube", f"2026-12-{d:02d}", 12300) for d in range(1, 9)]
        v = {c["key"]: c for c in self.view(am.summarize(recs, now=NOW))["cards"]}["youtube"]
        self.assertTrue(v["rounded"])
        self.assertIn("arredonda", v["warning"])
        self.assertTrue(v["value"].startswith("≈"))
        self.assertEqual(v["c7"]["text"], "inconclusivo")

    def test_negative_and_gap_text(self):
        recs = [rec("instagram", "2026-12-01", 500), rec("instagram", "2026-12-10", 480)]
        v = {c["key"]: c for c in self.view(am.summarize(recs, now=NOW))["cards"]}["instagram"]
        self.assertEqual(v["c7"]["text"], "−20")
        self.assertIn("em 9 dias", v["c7"]["note"])


if __name__ == "__main__":
    unittest.main()
