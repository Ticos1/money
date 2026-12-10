"""Etapa 3: confiabilidade das métricas.

Zero x null (com o motivo da ausência), origem das visualizações do Facebook, horário real de
publicação por rede, agregações que não transformam ausência em zero e compatibilidade do histórico
(esquema 1 e 2). Sem rede: as APIs são simuladas."""
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock
from zoneinfo import ZoneInfo

from app import adapt, metrics, metrics_history as mh, report, state
from app.publishers import PublishError, meta

TZ = ZoneInfo("America/Sao_Paulo")


class FakeResp:
    def __init__(self, status, data):
        self.status_code, self._data = status, data

    def json(self):
        return self._data


def run_collect(posts, fake_get, ig_id="IG1", youtube=None, env=None):
    """metrics.collect() com a Graph API simulada por fake_get e o YouTube por `youtube`."""
    acc = mock.Mock(ig_id=ig_id, page_id="P1", page_token="T")
    env = {"META_ACCESS_TOKEN": "T", **(env or {})}
    with tempfile.TemporaryDirectory() as tmp, mock.patch.object(state, "STATE_DIR", Path(tmp)), \
            mock.patch.dict("os.environ", env, clear=False), \
            mock.patch.object(meta, "MetaAccount", return_value=acc), \
            mock.patch.object(metrics, "_get", side_effect=fake_get), \
            mock.patch.object(metrics, "_settings_tz", return_value=TZ), \
            mock.patch.object(metrics, "collect_youtube",
                              side_effect=youtube or (lambda ids, notes, failures=None: {})):
        state.save_history(posts)
        return metrics.collect(date(2026, 12, 1))


def ig_post(pid="2026-12-01-2-quiz", link="https://www.instagram.com/reel/AAA/", **extra):
    return {"id": pid, "date": "2026-12-01", "time": "09:00", "type": "quiz", "content": {"question": "?"},
            "publish_links": {"instagram": link}, **extra}


def media(kind="REELS", **fields):
    return {"data": [{"id": "M1", "permalink": "https://www.instagram.com/reel/AAA/", "media_product_type": kind,
                      **fields}]}


def insight(name, value="__absent__"):
    item = {"name": name, "values": [{}] if value == "__absent__" else [{"value": value}]}
    return item


# ------------------------------------------------------------------ zero x null

class ZeroVersusNullTests(unittest.TestCase):
    def _ig(self, media_resp, insights):
        def fake_get(url, **params):
            if url.endswith("/IG1/media"):
                return media_resp
            if url.endswith("/insights"):
                return insights(params) if callable(insights) else insights
            return {"data": []}
        data = run_collect([ig_post()], fake_get)
        return data["posts"]["2026-12-01-2-quiz"]

    def test_real_zero_from_api_is_kept_as_zero(self):
        row = self._ig(media(like_count=0, comments_count=0),
                       {"data": [insight(m, 0) for m in metrics.IG_INSIGHTS["REELS"].split(",")]})
        ig = row["instagram"]
        self.assertEqual((ig["likes"], ig["comments"], ig["reach"], ig["views"], ig["avg_watch_s"]), (0, 0, 0, 0, 0.0))
        self.assertNotIn("field_status", ig)  # tudo informado: nada a explicar
        self.assertEqual(row["metrics_status"]["instagram"], "available")

    def test_absent_field_is_null_with_reason(self):
        row = self._ig(media(comments_count=3), {"data": [insight("reach", 12)]})  # like_count não veio
        ig = row["instagram"]
        self.assertIsNone(ig["likes"])
        self.assertEqual(ig["field_status"]["likes"], "missing")
        self.assertEqual(ig["comments"], 3)
        self.assertEqual(ig["reach"], 12)
        self.assertIsNone(ig["saved"])  # pedido, mas não veio na resposta
        self.assertEqual(ig["field_status"]["saved"], "missing")

    def test_explicit_null_and_value_absent_are_null_not_zero(self):
        row = self._ig(media(like_count=None, comments_count=1),
                       {"data": [insight("reach", None), insight("saved")]})
        ig = row["instagram"]
        self.assertIsNone(ig["likes"])
        self.assertIsNone(ig["reach"])  # value: null
        self.assertIsNone(ig["saved"])  # values sem "value" (antes virava 0)
        self.assertEqual(ig["field_status"]["reach"], "missing")
        self.assertEqual(ig["field_status"]["saved"], "missing")

    def test_permission_denied_is_not_zero(self):
        def denied(params):
            raise PublishError("(#10) Application does not have permission for this action")
        row = self._ig(media(like_count=2, comments_count=0), denied)
        ig = row["instagram"]
        self.assertEqual(ig["likes"], 2)
        self.assertIsNone(ig["reach"])
        self.assertEqual(ig["field_status"]["reach"], "permission_denied")
        self.assertEqual(ig["field_status"]["avg_watch_s"], "permission_denied")

    def test_api_error_for_one_metric(self):
        def flaky(params):
            if "," in params["metric"] or params["metric"] == "saved":
                raise PublishError("Please reduce the amount of data you're asking for")
            return {"data": [insight(params["metric"], 5)]}
        ig = self._ig(media(like_count=1, comments_count=1), flaky)["instagram"]
        self.assertEqual(ig["reach"], 5)
        self.assertIsNone(ig["saved"])
        self.assertEqual(ig["field_status"]["saved"], "api_error")

    def test_whole_platform_api_error_marks_status(self):
        def fake_get(url, **params):
            if url.endswith("/IG1/media"):
                raise PublishError("An unexpected error has occurred. Please retry your request later.")
            return {"data": []}
        row = run_collect([ig_post()], fake_get)["posts"]["2026-12-01-2-quiz"]
        self.assertIsNone(row["instagram"])
        self.assertEqual(row["metrics_status"]["instagram"], "api_error")

    def test_post_not_returned_by_api_is_missing(self):
        def fake_get(url, **params):
            return {"data": []}
        row = run_collect([ig_post()], fake_get)["posts"]["2026-12-01-2-quiz"]
        self.assertIsNone(row["instagram"])
        self.assertEqual(row["metrics_status"]["instagram"], "missing")

    def test_not_applicable_and_not_collected_for_images(self):
        row = self._ig(media("FEED", like_count=4, comments_count=0),
                       {"data": [insight(m, 1) for m in metrics.IG_INSIGHTS["FEED"].split(",")]})
        ig = row["instagram"]
        self.assertEqual(ig["field_status"]["avg_watch_s"], "not_applicable")
        self.assertEqual(ig["field_status"]["watch_time_s"], "not_applicable")
        self.assertEqual(ig["field_status"]["views"], "not_collected")
        self.assertEqual(ig["comments"], 0)

    def test_finish_does_not_treat_falsy_numbers_as_missing(self):
        out = metrics.finish({"a": 0, "b": 0.0, "c": False, "d": "", "e": None}, ("a", "b", "c", "d", "e", "f"))
        self.assertEqual((out["a"], out["b"]), (0, 0.0))
        self.assertEqual(set(out["field_status"]), {"c", "d", "e", "f"})
        self.assertTrue(all(out[k] is None for k in "cdef"))

    def test_facebook_shares_absent_is_null(self):
        def fake_get(url, **params):
            if url.endswith("/posts"):
                return {"data": [{"id": "P1_9", "reactions": {"summary": {"total_count": 0}},
                                  "comments": {"summary": {"total_count": 0}}}]}
            return {"data": []}
        post = {**ig_post(), "type": "verse", "publish_links": {"facebook": "https://www.facebook.com/P1_9"}}
        fb = run_collect([post], fake_get, ig_id=None)["posts"][post["id"]]["facebook"]
        self.assertEqual((fb["likes"], fb["comments"]), (0, 0))
        self.assertIsNone(fb["shares"])
        self.assertEqual(fb["field_status"], {"shares": "missing"})

    def test_meta_not_configured_is_not_collected(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(state, "STATE_DIR", Path(tmp)), \
                mock.patch.dict("os.environ", {"META_ACCESS_TOKEN": ""}, clear=False), \
                mock.patch.object(metrics, "collect_youtube", return_value={}):
            state.save_history([ig_post()])
            row = metrics.collect(date(2026, 12, 1))["posts"]["2026-12-01-2-quiz"]
        self.assertEqual(row["metrics_status"]["instagram"], "not_collected")


class YouTubeNullTests(unittest.TestCase):
    ENV = {"YT_CLIENT_ID": "c", "YT_CLIENT_SECRET": "s", "YT_REFRESH_TOKEN": "r"}

    def _run(self, stats_resp, analytics_resp):
        def fake_get(url, **kw):
            return stats_resp if "youtube/v3" in url else analytics_resp
        notes, failures = [], {}
        with mock.patch.dict("os.environ", self.ENV, clear=False), \
                mock.patch.object(metrics.requests, "post", return_value=FakeResp(200, {"access_token": "A"})), \
                mock.patch.object(metrics.requests, "get", side_effect=fake_get):
            out = metrics.collect_youtube(["V1", "V2"], notes, failures)
        return out, notes, failures

    def test_hidden_counts_are_null_and_string_zero_is_zero(self):
        stats = FakeResp(200, {"items": [{"id": "V1", "statistics": {"viewCount": "0", "commentCount": "0"}},
                                         {"id": "V2", "statistics": {"viewCount": "17", "likeCount": "2"}}]})
        analytics = FakeResp(403, {"error": "insufficient scope"})
        out, notes, _ = self._run(stats, analytics)
        self.assertEqual((out["V1"]["views"], out["V1"]["comments"]), (0, 0))
        self.assertIsNone(out["V1"]["likes"])  # curtidas ocultas: não é zero
        self.assertEqual(out["V1"]["field_status"]["likes"], "missing")
        self.assertIsNone(out["V2"]["comments"])
        self.assertEqual(out["V1"]["field_status"]["avg_watch_s"], "permission_denied")
        self.assertEqual(out["V1"]["views_definition"], "yt_view_count")
        self.assertTrue(any("yt-analytics" in n for n in notes))

    def test_statistics_error_marks_videos_and_never_fills_zero(self):
        out, _, failures = self._run(FakeResp(500, {}), FakeResp(200, {}))
        self.assertEqual(out, {})
        self.assertEqual(failures["youtube_ids"], {"V1": "api_error", "V2": "api_error"})

    def test_analytics_row_without_duration_is_null(self):
        stats = FakeResp(200, {"items": [{"id": "V1", "statistics": {"viewCount": "5", "likeCount": "0",
                                                                     "commentCount": "0"}}]})
        analytics = FakeResp(200, {"columnHeaders": [{"name": "video"}, {"name": "views"},
                                                     {"name": "averageViewDuration"},
                                                     {"name": "estimatedMinutesWatched"}],
                                   "rows": [["V1", 5, None, 0]]})
        out, _, _ = self._run(stats, analytics)
        self.assertIsNone(out["V1"]["avg_watch_s"])  # antes virava 0
        self.assertEqual(out["V1"]["watch_time_s"], 0.0)  # zero informado
        self.assertEqual(out["V1"]["field_status"], {"avg_watch_s": "missing"})


# ------------------------------------------------------------------ Facebook: origem das visualizações

class FacebookViewsSourceTests(unittest.TestCase):
    def _insights(self, items):
        with mock.patch.object(metrics, "_get", return_value={"data": items}):
            return metrics.fb_video_insights("V9", "T")

    def test_each_possible_source_is_identified(self):
        for name, definition in metrics.FB_VIEW_DEFINITIONS.items():
            with self.subTest(name=name):
                out = self._insights([insight(name, 42)])
                self.assertEqual(out["views"], 42)
                self.assertEqual(out["views_source"], name)
                self.assertEqual(out["views_definition"], definition)
                self.assertEqual(out["views_endpoint"], metrics.FB_VIDEO_ENDPOINT)
                self.assertEqual(out["raw_video_insights"], {name: 42})

    def test_several_definitions_kept_separately(self):
        out = self._insights([insight("total_video_views", 130), insight("blue_reels_play_count", 95),
                              insight("fb_reels_total_plays", 120), insight("total_video_avg_time_watched", 4300),
                              insight("post_impressions_unique", 80)])
        self.assertEqual((out["views"], out["views_source"]), (120, "fb_reels_total_plays"))
        self.assertEqual(out["views_3s"], 130)  # 3 s fica no próprio campo, nunca somado a "views"
        self.assertEqual(out["raw_video_insights"], {"total_video_views": 130, "blue_reels_play_count": 95,
                                                     "fb_reels_total_plays": 120,
                                                     "total_video_avg_time_watched": 4300,
                                                     "post_impressions_unique": 80})  # valores originais (ms)
        self.assertEqual(out["avg_watch_s"], 4.3)
        self.assertEqual(out["avg_watch_s_source"], "total_video_avg_time_watched")
        self.assertEqual(out["viewers_source"], "post_impressions_unique")

    def test_no_view_metric_available(self):
        calls = []

        def fake_get(url, **params):
            calls.append(params.get("metric"))
            return {"data": []}
        with mock.patch.object(metrics, "_get", side_effect=fake_get):
            self.assertEqual(metrics.fb_video_insights("V9", "T"), {})
        self.assertEqual(len(calls), 2)  # tentou o pedido padrão e o de reserva
        done = metrics.finish({}, tuple(metrics.FB_VIDEO_FIELDS))
        self.assertIsNone(done["views"])
        self.assertEqual(done["field_status"]["views"], "missing")

    def test_non_numeric_and_null_values_are_not_used(self):
        out = self._insights([insight("fb_reels_total_plays", None), insight("blue_reels_play_count", 7),
                              insight("total_video_view_time_by_age_bucket_and_gender", {"F.65+": 9})])
        self.assertEqual((out["views"], out["views_source"]), (7, "blue_reels_play_count"))
        self.assertNotIn("total_video_view_time_by_age_bucket_and_gender", out["raw_video_insights"])

    def test_collect_keeps_source_in_metrics_json(self):
        post = {"id": "2026-12-01-3-quiz", "date": "2026-12-01", "time": "12:00", "type": "quiz",
                "content": {"question": "?"}, "publish_links": {"facebook": "https://www.facebook.com/P1/videos/V9"}}

        def fake_get(url, **params):
            if url.endswith("/video_insights"):
                return {"data": [insight("blue_reels_play_count", 33)]}
            if url.endswith("/videos"):
                return {"data": [{"id": "V9", "likes": {"summary": {"total_count": 0}},
                                  "comments": {"summary": {"total_count": 0}}}]}
            return {"data": []}
        fb = run_collect([post], fake_get, ig_id=None)["posts"][post["id"]]["facebook"]
        self.assertEqual((fb["views"], fb["views_source"], fb["views_definition"]),
                         (33, "blue_reels_play_count", "fb_reels_initial_plays"))
        self.assertIsNone(fb["views_3s"])  # não existe total_video_views: não copia de outra definição
        self.assertEqual(fb["field_status"]["views_3s"], "missing")
        self.assertEqual(fb["field_status"]["shares"], "not_collected")


# ------------------------------------------------------------------ horários

class PublicationTimeTests(unittest.TestCase):
    def test_scheduled_differs_from_real_and_each_platform_has_its_own_time(self):
        post = {**ig_post(), "publish_at": "2026-12-01T09:07",
                "publish_links": {"instagram": "https://www.instagram.com/reel/AAA/",
                                  "facebook": "https://www.facebook.com/P1_9"},
                "published": {"instagram": "2026-12-01T12:09:30+00:00", "facebook": "2026-12-01T09:20:00-03:00",
                              "tiktok": None}}
        row = run_collect([post], lambda url, **p: {"data": []})["posts"][post["id"]]
        self.assertEqual(row["scheduled_at"], "2026-12-01T12:07:00+00:00")  # 09:07 de Brasília, em UTC
        self.assertEqual(row["published_at"], {"instagram": "2026-12-01T12:09:30+00:00",
                                               "facebook": "2026-12-01T12:20:00+00:00"})

    def test_utc_and_invalid_dates(self):
        self.assertEqual(metrics.utc_iso("2026-12-01T09:00:00-03:00"), "2026-12-01T12:00:00+00:00")
        self.assertEqual(metrics.utc_iso("2026-12-01T12:00:00Z"), "2026-12-01T12:00:00+00:00")
        self.assertIsNone(metrics.utc_iso("2026-12-01T12:00:00"))  # sem fuso: não adivinha
        self.assertIsNone(metrics.utc_iso("ontem"))
        self.assertIsNone(metrics.scheduled_utc({"date": "2026-13-40", "time": "09:00"}, TZ))
        self.assertEqual(metrics.published_times({"published": {"youtube": "quebrado"}}), {"youtube": "quebrado"})

    def _record(self, row, published=None, updated="2026-12-01T18:00:00+00:00"):
        data = {"schema_version": 2, "updated_at": updated, "notes": [], "posts": {"p1": row}}
        _, recs = mh.build_records(data, source="live", published=published or {}, tz=TZ)
        return {r["platform"]: r for r in recs}

    BASE = {"type": "quiz", "date": "2026-12-01", "time": "09:00", "scheduled_at": "2026-12-01T12:07:00+00:00",
            "metrics_status": {"instagram": "available", "facebook": "missing"},
            "instagram": {"likes": 0}, "facebook": None}

    def test_age_uses_real_time_of_each_platform_from_the_collection_itself(self):
        row = {**self.BASE, "published_at": {"instagram": "2026-12-01T12:00:00+00:00",
                                             "facebook": "2026-12-01T15:00:00+00:00"}}
        # o estado atual (lookup) diz outra coisa: a coleta v2 não usa o estado atual
        by = self._record(row, published={"p1": {"instagram": "2026-12-01T17:00:00+00:00"}})
        self.assertEqual((by["instagram"]["age_hours"], by["facebook"]["age_hours"]), (6.0, 3.0))
        self.assertEqual(by["instagram"]["published_at_source"], "collection")
        self.assertEqual(by["instagram"]["scheduled_at"], "2026-12-01T12:07:00+00:00")
        self.assertEqual(by["instagram"]["collected_at"], "2026-12-01T18:00:00+00:00")
        self.assertEqual(by["facebook"]["metrics_status"], "missing")
        self.assertEqual(by["instagram"]["metrics_schema"], 2)

    def test_negative_age_is_kept_and_flagged(self):
        row = {**self.BASE, "published_at": {"instagram": "2026-12-01T20:00:00+00:00"}}
        rec = self._record(row)["instagram"]
        self.assertEqual(rec["age_hours"], -2.0)  # nunca vira zero
        self.assertIn("negative_age", rec["time_flags"])
        self.assertIn("published_far_from_schedule", rec["time_flags"])
        self.assertIn("idade_negativa", mh.inconsistencies(rec))

    def test_invalid_publication_time_is_preserved_and_flagged(self):
        row = {**self.BASE, "published_at": {"instagram": "2026-12-01 sem fuso"}}
        rec = self._record(row)["instagram"]
        self.assertIsNone(rec["published_at"])
        self.assertEqual(rec["published_at_raw"], "2026-12-01 sem fuso")
        self.assertEqual(rec["time_flags"], ["invalid_published_at", "age_from_schedule"])
        self.assertEqual(rec["age_basis"], "scheduled_slot")
        self.assertAlmostEqual(rec["age_hours"], 5.88, places=2)  # pelo horário previsto (12:07 UTC)

    def test_not_published_on_platform_uses_schedule(self):
        rec = self._record({**self.BASE, "published_at": {}})["facebook"]
        self.assertIsNone(rec["published_at"])
        self.assertIsNone(rec["published_at_source"])
        self.assertEqual(rec["age_basis"], "scheduled_slot")


# ------------------------------------------------------------------ agregações

class AggregationTests(unittest.TestCase):
    def test_n_keeps_zero_and_absence(self):
        self.assertEqual(report._n(0), 0)
        self.assertEqual(report._n(0.0), 0.0)
        self.assertIsNone(report._n(None))
        self.assertIsNone(report._n("12"))
        self.assertIsNone(report._n(False))
        self.assertIsNone(report._sum([None, None]))
        self.assertEqual(report._sum([None, 0]), 0)
        self.assertIsNone(report._mean([]))

    def test_aggregations_with_null_fields(self):
        row = {"instagram": {"likes": None, "comments": None, "reach": None, "views": None},
               "facebook": {"likes": None, "comments": 0, "views": None}}
        self.assertIsNone(report.engagement(row))  # nada informado: indisponível, não zero
        self.assertIsNone(report.reach(row))
        self.assertIsNone(report.watch_seconds(row))
        self.assertIsNone(report.views(row))
        self.assertEqual(report.views_by_net(row), {})
        self.assertEqual(report.comments(row), 0)  # o zero informado continua valendo

    def test_insufficient_data_returns_none_not_zero(self):
        result = report.analyze({"posts": {"a": {"type": "quiz", "date": "2026-12-01",
                                                 "instagram": {"likes": None}}}}, date(2026, 12, 2), 28)
        f = result["formats"][0]
        self.assertIsNone(f["watch"])
        self.assertIsNone(f["index"])
        self.assertIsNone(f["engagement"])
        self.assertIsNone(f["comments"])
        self.assertEqual(f["verdict"], "sem vídeo")
        text = report.analysis_text(result, [])
        self.assertIn("| — |", text)

    def test_reach_is_only_instagram_people(self):
        row = {"instagram": {"reach": 30}, "youtube": {"views": 1000}, "facebook": {"views": 500}}
        self.assertEqual(report.reach(row), 30)
        self.assertIsNone(report.reach({"youtube": {"views": 1000}}))  # views do YouTube não são alcance

    def test_views_are_not_summed_as_one_unit_in_the_report(self):
        posts = {"p": {"type": "quiz", "date": "2026-12-01", "time": "09:00", "title": "T",
                       "facebook": {"views": 100, "avg_watch_s": 2.0}, "youtube": {"views": 50},
                       "instagram": {"views": 7, "reach": 0}}}
        text = report.build({"posts": posts}, date(2026, 12, 2))
        self.assertIn("**100** no Facebook, **7** no Instagram e **50** no YouTube", text)
        self.assertIn("FB 100 · IG 7 · YT 50", text)
        self.assertNotIn("157 views", text)
        self.assertIn("**0** pessoas alcançadas no Instagram", text)  # zero informado aparece como zero

    def test_unknown_reach_is_reported_as_unavailable(self):
        posts = {"p": {"type": "quiz", "date": "2026-12-01", "facebook": {"views": 3}}}
        text = report.build({"posts": posts}, date(2026, 12, 2))
        self.assertIn("Alcance do Instagram: indisponível", text)
        self.assertIn("Comentários: indisponível", text)

    def test_more_networks_does_not_mean_more_engagement(self):
        three = {"instagram": {"likes": 4, "comments": 1}, "facebook": {"likes": 3, "comments": 2},
                 "youtube": {"likes": 5, "comments": 0}}
        one = {"facebook": {"likes": 5, "comments": 0}}
        self.assertEqual(report.engagement(three), report.engagement(one))  # 5 por rede nos dois
        self.assertEqual(report.engagement(three), 5.0)

    def test_partial_interactions_are_not_presented_as_complete(self):
        self.assertIsNone(report.interactions({"instagram": {"likes": 9, "comments": None}}, "instagram"))
        self.assertEqual(report.engagement({"instagram": {"likes": 9}, "facebook": {"likes": 1, "comments": 1}}), 2.0)

    def test_adapt_does_not_add_people_to_interactions_and_ignores_missing_reach(self):
        self.assertEqual(adapt._signal({"instagram": {"reach": 10, "likes": 2, "comments": 1}}), (10, 3))
        self.assertIsNone(adapt._signal({"youtube": {"views": 99}, "instagram": {"likes": 1, "comments": 0}}))


# ------------------------------------------------------------------ histórico

class HistoryCompatibilityTests(unittest.TestCase):
    OLD = {"updated_at": "2026-11-30T12:00:00+00:00", "notes": [], "posts": {
        "q1": {"type": "quiz", "date": "2026-11-30", "time": "08:00",
               "instagram": {"likes": 0, "comments": 0, "reach": 0}, "youtube": {"views": 0, "likes": 0}}}}

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name) / "metrics_history"

    def _v1_lines(self):
        """Grava uma coleta como a Etapa 2 gravava (esquema 1), para simular o histórico existente."""
        with mock.patch.object(mh, "SCHEMA_VERSION", 1):
            idx, recs = mh.build_records(self.OLD, source="git_backfill", tz=TZ,
                                         published={"q1": {"instagram": "2026-11-30T11:00:00+00:00"}})
        legacy = ("published_at_source", "metrics_schema", "metrics_status", "time_flags")
        recs = [{k: v for k, v in r.items() if k not in legacy} for r in recs]
        idx = {k: v for k, v in idx.items() if k != "metrics_schema"}
        mh.write_collections([(idx, recs)], self.root)
        return recs

    def _new_collection(self):
        return {"schema_version": 2, "updated_at": "2026-11-30T15:00:00+00:00", "notes": [], "posts": {
            "q1": {"type": "quiz", "date": "2026-11-30", "time": "08:00",
                   "scheduled_at": "2026-11-30T11:03:00+00:00",
                   "published_at": {"instagram": "2026-11-30T11:05:00+00:00"},
                   "metrics_status": {"instagram": "available", "youtube": "permission_denied"},
                   "instagram": {"likes": 0, "comments": 0, "reach": None,
                                 "field_status": {"reach": "permission_denied"}},
                   "youtube": None}}}

    def test_old_records_preserved_and_new_ones_get_the_new_fields(self):
        self._v1_lines()
        day = self.root / "2026-11" / "2026-11-30.jsonl"
        before = day.read_bytes()
        idx, recs = mh.build_records(self._new_collection(), source="live", tz=TZ)
        res = mh.write_collections([(idx, recs)], self.root)
        self.assertEqual(res["records_new"], 2)
        after = day.read_bytes()
        self.assertTrue(after.startswith(before))  # nenhuma linha anterior alterada
        lines = [json.loads(x) for x in after.decode().splitlines()]
        self.assertEqual([r["schema_version"] for r in lines], [1, 1, 2, 2])
        new = {r["platform"]: r for r in lines[2:]}
        ig = new["instagram"]
        self.assertEqual((ig["published_at"], ig["published_at_source"], ig["age_hours"]),
                         ("2026-11-30T11:05:00+00:00", "collection", 3.92))
        self.assertEqual(ig["metrics"]["field_status"], {"reach": "permission_denied"})
        self.assertEqual(new["youtube"]["metrics_status"], "permission_denied")
        self.assertIsNone(new["youtube"]["metrics"])
        self.assertTrue(mh.zero_is_reliable(ig))
        self.assertFalse(mh.zero_is_reliable(lines[0]))
        self.assertIn("zero_ambiguo", mh.inconsistencies(lines[0]))
        self.assertEqual(mh.verify(self.root), [])  # esquemas 1 e 2 convivem

    def test_idempotency_still_holds(self):
        data = self._new_collection()
        first = mh.write_collections([mh.build_records(data, source="live", tz=TZ)], self.root)
        again = mh.write_collections([mh.build_records(json.loads(json.dumps(data)), source="git_backfill",
                                                       tz=TZ)], self.root)
        self.assertEqual((first["records_new"], again["records_new"], again["collections_skipped"]), (2, 0, 1))
        self.assertEqual(mh.verify(self.root), [])

    def test_old_metrics_json_rebuilt_with_new_code_is_marked_ambiguous(self):
        _, recs = mh.build_records(self.OLD, source="git_backfill", tz=TZ,
                                   published={"q1": {"instagram": "2026-11-30T11:00:00+00:00"}})
        ig = {r["platform"]: r for r in recs}["instagram"]
        self.assertEqual((ig["schema_version"], ig["metrics_schema"]), (2, 1))
        self.assertEqual(ig["published_at_source"], "state_lookup")
        self.assertEqual(ig["metrics"], self.OLD["posts"]["q1"]["instagram"])  # zeros copiados como vieram
        self.assertIn("zero_ambiguo", mh.inconsistencies(ig))
        self.assertIn("publicacao_pelo_estado_atual", mh.inconsistencies(ig))

    def test_verify_checks_fields_by_schema_version(self):
        self._v1_lines()
        day = self.root / "2026-11" / "2026-11-30.jsonl"
        rec = json.loads(day.read_text().splitlines()[0])
        bad_v2 = {**rec, "schema_version": 2}  # v2 sem os campos novos
        unknown = {**rec, "schema_version": 3}
        with day.open("a") as fh:
            fh.write(json.dumps(bad_v2) + "\n" + json.dumps(unknown) + "\n")
        problems = "\n".join(mh.verify(self.root))
        self.assertIn("faltam campos", problems)
        self.assertIn("versão de esquema desconhecida 3", problems)

    def test_collect_output_goes_into_history_end_to_end(self):
        post = {**ig_post(), "publish_at": "2026-12-01T09:04",
                "published": {"instagram": "2026-12-01T12:06:00+00:00"}}

        def fake_get(url, **params):
            if url.endswith("/IG1/media"):
                return media(like_count=0, comments_count=0)
            if url.endswith("/insights"):
                raise PublishError("(#10) permission")
            return {"data": []}
        data = run_collect([post], fake_get)
        path = Path(self._tmp.name) / "metrics.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        with mock.patch.object(mh, "_timezone", return_value=TZ):
            res = mh.append_metrics_file(path, root=self.root, published={})
            again = mh.append_metrics_file(path, root=self.root, published={})
        self.assertEqual((res["records_new"], again["records_new"]), (1, 0))
        rec = next(mh.iter_records(self.root))
        self.assertEqual(rec["schema_version"], 2)
        self.assertEqual(rec["metrics_schema"], 2)
        self.assertEqual(rec["published_at"], "2026-12-01T12:06:00+00:00")
        self.assertEqual(rec["scheduled_at"], "2026-12-01T12:04:00+00:00")
        self.assertEqual(rec["metrics"]["likes"], 0)
        self.assertEqual(rec["metrics"]["field_status"]["reach"], "permission_denied")
        self.assertEqual(mh.verify(self.root), [])


if __name__ == "__main__":
    unittest.main()
