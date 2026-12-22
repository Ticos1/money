"""Teste A/B da abertura do vídeo de quiz (app/openings.py). Sem rede e sem FFmpeg."""
import random
import unittest
from datetime import date, timedelta
from unittest import mock

from app import config, generate, metrics, openings, report
from app.publishers import PublishError
from app.render import quiz
from tests.test_metrics_quality import ig_post, insight, media, run_collect

TODAY = date(2027, 1, 10)
AB = {"video": {"quiz_opening": "ab"}}
ITEM = {"question": "Quem Deus chamou de 'seu ungido' em Isaías 45?", "answer": 2, "ref_label": "Isaías 45:1",
        "options": ["Nabucodonosor", "Davi", "Ciro", "Dario"], "passage": "x"}


class ChoiceTests(unittest.TestCase):
    def setUp(self):
        self.slots = config.load_settings()["schedule"]["slots"]
        self.quiz_idx = [i for i, s in enumerate(self.slots, 1) if s["type"] == "quiz"]

    def _day(self, day):
        settings = {**AB, "schedule": {"slots": self.slots}}
        return {i: openings.choose(settings, day, i) for i in self.quiz_idx}

    def test_every_slot_alternates_and_is_balanced_over_14_days(self):
        days = [self._day(TODAY + timedelta(days=n)) for n in range(14)]
        for i in self.quiz_idx:
            got = [d[i] for d in days]
            self.assertEqual(got.count(openings.RELOGIO), 7)
            self.assertTrue(all(a != b for a, b in zip(got, got[1:])))

    def test_each_network_gets_both_openings_every_day(self):
        pub = config.load_settings()["publishing"]
        day = self._day(TODAY)
        for key in ("instagram_times", "facebook_times"):
            got = [day[i] for i in self.quiz_idx if self.slots[i - 1]["time"] in pub[key]]
            self.assertEqual(got.count(openings.RELOGIO), got.count(openings.CLASSICA), key)

    def test_fixed_modes_and_default(self):
        slots = {"schedule": {"slots": self.slots}}
        i = self.quiz_idx[0]
        for mode in (openings.CLASSICA, openings.RELOGIO):
            self.assertEqual(openings.choose({**slots, "video": {"quiz_opening": mode}}, TODAY, i), mode)
        self.assertEqual(openings.choose(slots, TODAY, i), openings.CLASSICA)
        self.assertEqual(openings.choose({**slots, "video": {"quiz_opening": "???"}}, TODAY, i), openings.CLASSICA)

    def test_opening_survives_in_saved_content(self):
        # o painel refaz o vídeo a partir do conteúdo salvo: a versão não pode mudar no meio do teste
        self.assertIn("opening", generate.CONTENT_FIELDS["quiz"])


class RenderTests(unittest.TestCase):
    def test_seconds_grow_with_text(self):
        long = {**ITEM, "question": "x" * 140, "options": ["y" * 48] * 4}
        self.assertEqual(quiz.clock_timeline(ITEM)["count"], 5)
        self.assertEqual(quiz.clock_timeline(long)["count"], 7)
        for it in (ITEM, long):
            tl = quiz.clock_timeline(it)
            self.assertEqual((tl["count_in"], tl["reveal"]), (0.0, tl["count"]))
            self.assertLess(max(tl["opts_in"]), 1.5)
            self.assertLessEqual(tl["total"], 12)

    def _render(self, item):
        with mock.patch.object(quiz, "render_video", return_value=("a", 9.0, 1.0)) as old, \
                mock.patch.object(quiz, "render_clock_video", return_value=("b", 7.6, 4.5)) as new, \
                mock.patch.object(quiz.video, "add_music"), mock.patch.object(quiz.video, "poster"), \
                mock.patch.object(quiz, "still_question"), mock.patch.object(quiz, "still_answer"):
            from pathlib import Path
            info = quiz.render(item, {}, Path("/x"), 1, Path("/m"), random.Random(0), Path("/w"))
        return old.called, new.called, info["duration"]

    def test_render_picks_the_version_of_the_post(self):
        self.assertEqual(self._render(ITEM), (True, False, 9.0))
        self.assertEqual(self._render({**ITEM, "opening": "classica"}), (True, False, 9.0))
        self.assertEqual(self._render({**ITEM, "opening": "relogio"}), (False, True, 7.6))


class MetricsTests(unittest.TestCase):
    def _row(self, skip, **extra):
        calls = []

        def fake_get(url, **params):
            if url.endswith("/IG1/media"):
                return media(like_count=1, comments_count=0)
            if url.endswith("/insights"):
                calls.append(params["metric"])
                if params["metric"] == "reels_skip_rate":
                    if isinstance(skip, Exception):
                        raise skip
                    return {"data": [insight("reels_skip_rate", skip)]}
                return {"data": [insight(m, 5) for m in params["metric"].split(",")]}
            return {"data": []}
        post = ig_post(**extra)
        data = run_collect([post], fake_get)
        return data["posts"][post["id"]], calls, data["notes"]

    def test_test_posts_keep_opening_duration_and_skip_rate(self):
        row, calls, _ = self._row(56.7, content={"question": "?", "opening": "relogio"}, video_s=7.6)
        self.assertEqual((row["opening"], row["video_s"]), ("relogio", 7.6))
        self.assertEqual(row["instagram"]["skip_rate"], 56.7)
        self.assertIn("reels_skip_rate", calls)

    def test_other_posts_do_not_cost_an_extra_call(self):
        row, calls, _ = self._row(56.7)
        self.assertNotIn("reels_skip_rate", calls)
        self.assertNotIn("opening", row)
        self.assertNotIn("skip_rate", row["instagram"])

    def test_skip_rate_failure_keeps_the_other_numbers(self):
        for error in ("(#100) metric must be one of", "(#10) Application does not have permission for this action"):
            row, _, notes = self._row(PublishError(error), content={"question": "?", "opening": "classica"})
            self.assertEqual(row["instagram"]["views"], 5)
            self.assertIsNone(row["instagram"].get("skip_rate"))
            self.assertTrue(any("reels pulados" in n for n in notes))


def _posts(n, clock_views=200, clock_watch=5.0, classic_views=100, classic_watch=4.0, day=date(2027, 1, 5)):
    out = {}
    for name, v, w, s in (("classica", classic_views, classic_watch, 10), ("relogio", clock_views, clock_watch, 8)):
        for i in range(n):
            out[f"{name}{i}"] = {"type": "quiz", "date": day.isoformat(), "opening": name, "video_s": s,
                                 "facebook": {"views": v, "avg_watch_s": w}}
    return {"posts": out}


class ReportTests(unittest.TestCase):
    def test_no_section_without_test_posts(self):
        self.assertEqual(report.opening_text({"posts": {"a": {"type": "quiz", "date": "2027-01-05"}}}, TODAY), [])

    def test_waits_for_enough_posts(self):
        text = "\n".join(report.opening_text(_posts(report.MIN_POSTS_PER_OPENING - 1), TODAY))
        self.assertIn("em teste", text)
        self.assertNotIn("Vence", text)

    def test_verdicts(self):
        n = report.MIN_POSTS_PER_OPENING
        cases = (({}, "Vence a abertura com relógio"),
                 (dict(clock_views=50, clock_watch=2.0), "Vence a abertura atual"),
                 (dict(clock_views=101, clock_watch=3.2), "Sem diferença clara"),
                 (dict(clock_views=200, clock_watch=2.0), "Sem diferença clara"))  # sinais opostos
        for kw, expected in cases:
            self.assertIn(expected, "\n".join(report.opening_text(_posts(n, **kw), TODAY)), kw)

    def test_shows_share_of_video_watched_and_ignores_outlier_and_today(self):
        m = _posts(15)
        m["posts"]["relogio0"]["facebook"] = {"views": 77, "avg_watch_s": 232.0}  # valor anômalo da API
        m["posts"]["hoje"] = {"type": "quiz", "date": TODAY.isoformat(), "opening": "relogio", "video_s": 8,
                              "facebook": {"views": 0}}
        row = report.opening_analysis(m, TODAY)["facebook"]["relogio"]
        self.assertEqual((row["posts"], row["views"], row["watched"]), (15, 200, 62))


if __name__ == "__main__":
    unittest.main()
