"""Teste A/B da abertura do vídeo do Desafio de quiz (config: video.quiz_opening).

- "classica": tudo parado na tela, depois a contagem de 3 s (a versão de sempre).
- "relogio": relógio e barra de tempo já correndo e alternativas entrando uma a uma.
- "ab": metade dos quizzes com cada uma.

No modo "ab" não há sorteio: cada horário alterna de um dia para o outro, e no mesmo dia horários
vizinhos usam versões diferentes. Assim cada rede recebe as duas versões todo dia, e horário bom ou
dia ruim pesam igual nos dois lados."""
from __future__ import annotations

from datetime import date

CLASSICA, RELOGIO = "classica", "relogio"
NAMES = {CLASSICA: "Atual (contagem de 3 s no fim)", RELOGIO: "Relógio desde o início"}


def choose(settings: dict, day: date, slot: int) -> str:
    """Abertura do quiz do horário `slot` (posição na grade, a partir de 1)."""
    mode = (settings.get("video") or {}).get("quiz_opening", CLASSICA)
    if mode != "ab":
        return mode if mode in NAMES else CLASSICA
    slots = (settings.get("schedule") or {}).get("slots") or []
    rank = sum(1 for s in slots[:max(0, slot - 1)] if s.get("type") == "quiz")
    return (CLASSICA, RELOGIO)[(day.toordinal() + rank) % 2]
