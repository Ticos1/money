"""Melhorias de 22/12/2026: chamada neutra (sem pedir comentário), filtro das perguntas da IA e
horários do YouTube."""
import random
import re
import unittest

from app import captions, config, content, derived, validate
from app.render import quiz, truefalse
from tests.test_core import SETTINGS, FakeGroq

ASKS = re.compile(r"\bcoment[ea]\b", re.I)


class NeutralCallTests(unittest.TestCase):
    def test_captions_and_video_do_not_ask_for_comments(self):
        """A Meta reduz o alcance de quem pede comentário repetidamente (engagement bait)."""
        base = validate.validate("quiz", dict(validate.load_bank("quiz")[0]))
        settings = {**SETTINGS, "groq": {"enabled": False}}
        for seed in range(10):
            for kind, item in (("quiz", base), ("truefalse", derived.make_truefalse(base, random.Random(seed)))):
                caps, _ = captions.build(kind, item, settings, FakeGroq([]), random.Random(seed), [])
                for net in ("instagram", "facebook"):
                    self.assertNotRegex(caps[net], ASKS)
                    self.assertIn("sua resposta", caps[net])
        for text in (quiz.COMMENT_CTA, quiz.ANSWER_CTA, truefalse.COMMENT_CTA, *captions.CURIOSITY_CTAS):
            self.assertNotRegex(text, ASKS)


class AiQuestionTests(unittest.TestCase):
    WEAK = ("Qual palavra do versículo 17 descreve quem recebe o empréstimo?",
            "Qual expressão Salmo 95:2 convida a fazer?", "Qual é a palavra usada para descrever o lugar?",
            "Qual a frase que o tolo diz no coração em Salmos 14:1?", "Qual elemento cobre a glória no versículo 5?")
    GOOD = ("Em Marcos 6, o que Jesus permitiu que os doze levassem para a viagem?",
            "Quem Deus chamou de 'seu ungido' em Isaías 45?", "Quantos batos o mar podia receber?")

    def test_weak_and_good_questions(self):
        for q in self.WEAK:
            self.assertTrue(content.depends_on_text(q), q)
        for q in self.GOOD:
            self.assertFalse(content.depends_on_text(q), q)

    def test_weak_ai_question_is_refused(self):
        answer = {"question": self.WEAK[0], "options": ["a", "b", "c", "d"], "answer": 0, "verse": "1"}
        with self.assertRaisesRegex(validate.ContentError, "depende do texto"):
            content._groq_quiz(FakeGroq([answer]), [], ("GEN", 1))


class YouTubeTimesTests(unittest.TestCase):
    def test_three_true_or_false_and_two_quizzes_a_day(self):
        s = config.load_settings()
        by_time = {x["time"]: x["type"] for x in s["schedule"]["slots"]}
        types = [by_time[t] for t in s["publishing"]["youtube_times"]]
        self.assertEqual((types.count("truefalse"), types.count("quiz")), (3, 2))
        self.assertLessEqual(len(types), s["publishing"]["youtube_max_per_day"])


if __name__ == "__main__":
    unittest.main()
