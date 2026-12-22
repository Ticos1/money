# Registro de alterações

Toda mudança feita no projeto (código, configuração, conteúdo, workflows, painel ou documentação) entra
aqui, a mais recente no topo. Commits automáticos da operação ("publicação", "métricas", "saúde",
"seguidores", "conteúdo") não entram.

Cada entrada diz: **o que mudou**, **por quê**, **arquivos**, **testes** e **onde está** (branch/commit e
se já foi para a `main`).

Etapas grandes têm o detalhe em [STATUS-PROJETO.md](STATUS-PROJETO.md); aqui fica o resumo de cada uma.

---

## 22/12/2026: chamada sem pedir comentário, YouTube com mais V ou F, filtro da IA e histórico enxuto

- **O que mudou:**
  1. **Fim do "Comente a letra: A, B, C ou D"** nas legendas e nos vídeos (quiz, Verdadeiro ou falso, "Complete o
     versículo", "Em qual livro está?" e "Você sabia?"). Agora é "Qual é a sua resposta?"; na abertura com relógio, a frase
     junto da resposta passa a ser "Era essa a sua resposta?". O primeiro comentário do canal no YouTube não mudou
     (a regra é da Meta).
  2. **YouTube:** entra o Verdadeiro ou falso das 10:00 e sai o quiz das 08:00 (`publishing.youtube_times`).
     Continuam 5 por dia: 3 V ou F e 2 quizzes.
  3. **Perguntas da IA:** são recusadas as que só se respondem com o texto aberto ("qual palavra", "qual expressão",
     "qual frase", "no versículo 17"), e o pedido à IA explica isso. Recusada duas vezes, entra uma do banco.
     Citar livro e capítulo continua valendo.
  4. **Histórico de métricas:** dentro do dia, só são gravadas as leituras que mudaram; o índice guarda quantas
     ficaram iguais (`unchanged`). A primeira coleta de cada dia entra inteira. Nada do que já estava gravado mudou.
- **Por quê:**
  1. As views do Facebook caíram cerca de 70% a partir de 14/11/2026, sem mudança no projeto nessa data: o melhor vídeo do
     dia passou de 1.300 a 2.300 views (com 48 h) para 280 a 500, com tempo assistido e curtidas por view iguais.
     A Meta reduz o alcance de quem pede comentário repetidamente. **É uma suspeita, não uma causa confirmada.**
  2. No YouTube, a mediana do V ou F é ~140 views, contra ~80 do quiz (17/11 a 20/12).
  3. 40 das 66 perguntas de IA desde 01/11 citavam versículo, capítulo ou "qual palavra/expressão". No Instagram, quizzes
     assim tiveram mediana de 36 views, contra 73 dos outros (amostra pequena).
  4. O histórico tinha 329 MB, crescia ~13 MB por dia, e 87% das linhas repetiam a leitura anterior.
- **Arquivos:** `app/captions.py`, `app/content.py`, `app/metrics_history.py`, `app/render/quiz.py`,
  `app/render/truefalse.py`, `app/render/curiosity.py`, `config/settings.json`, `tests/test_improvements.py` (novo),
  `tests/test_metrics_history.py`, `docs/HISTORICO-METRICAS.md`, `docs/PUBLICACAO.md`, `README.md`,
  `STATUS-PROJETO.md`, este arquivo.
- **Testes:** 236 passando (`python -m unittest`). Com as 15 coletas reais de 20/12, o arquivo do dia caiu de 12,9 para
  2,8 MB e todas as leituras originais foram reconstruídas sem diferença. `metrics_history verify`: íntegro.
- **Como conferir:** Facebook, se voltam vídeos com mais de 600 views em 1 a 2 semanas (antes de 14/11 eram ~17 por
  semana; depois, quase nenhum).
- **Onde está:** branch `claude/focused-cori-gfooh0` e `main`, em 22/12/2026.

## 22/12/2026: teste A/B da abertura do vídeo de quiz (relógio desde o início)

- **O que mudou:**
  1. **Nova abertura do Desafio de quiz ("relogio")**: chamada "SÓ 5 SEGUNDOS!" (6 ou 7 em perguntas longas),
     relógio e barra de tempo correndo desde o primeiro quadro, alternativas entrando uma a uma até 1,4 s e
     resposta aos 5 a 7 s. O pedido de comentário sai do início e aparece junto da resposta ("Acertou?
     Comente a sua letra"; trocado no mesmo dia, ver a entrada acima). O vídeo fica com 7,6 a 9,6 s.
  2. **Teste A/B** (`video.quiz_opening: "ab"`, `app/openings.py`): metade dos quizzes com cada abertura. Cada
     horário alterna de um dia para o outro, e Facebook e Instagram recebem as duas versões todo dia. `"classica"`
     ou `"relogio"` encerram o teste.
  3. **Métricas**: os posts do teste guardam `opening`, `video_s` (duração) e, no Instagram, `skip_rate` (taxa
     de reels pulados nos 3 primeiros segundos, métrica `reels_skip_rate` da Meta). Ela é pedida à parte: se
     falhar, só gera um aviso.
  4. **Resumo semanal**: seção nova "Abertura do vídeo de quiz", por rede, com mediana de views, parte do
     vídeo assistida e reels pulados. Só dá veredito com 14 posts por versão na rede.
- **Por quê:** o quiz ficava parado na tela até a contagem (em média 4 s). O tempo médio assistido era de 4,6 s no
  Instagram e 4,9 s no Facebook: só 4 de 68 reels e 5 de 155 vídeos tinham média que chegava à resposta.
- **Não mudou:** Verdadeiro ou falso, versículo, "Complete o versículo", legendas, horários, imagens e capa do YouTube.
- **Limite do teste:** chamada, ritmo e duração mudam juntos; ele diz qual versão ganha, não qual detalhe.
- **Arquivos:** `app/openings.py` (novo), `app/render/quiz.py`, `app/generate.py`, `app/metrics.py`,
  `app/report.py`, `config/settings.json`, `tests/test_openings.py` (novo), `docs/METRICAS.md`,
  `docs/PUBLICACAO.md`, `README.md`, `STATUS-PROJETO.md`, este arquivo.
- **Testes:** 229 passando (`python -m unittest`); vídeos com texto curto e longo renderizados e conferidos.
  `reels_skip_rate` ainda não foi testada com a API real.
- **Como conferir:** na primeira coleta depois do merge, comparar `skip_rate` com a "Taxa de reels pulados" do
  app do Instagram. O resultado deve sair cerca de 15 dias depois de o teste entrar no ar.
- **Onde está:** commit `8820c9d` (branch `claude/focused-cori-gfooh0`), já na `main` desde 22/12/2026.

## 20/12/2026: Facebook só nos 6 primeiros horários, fim do horário das 21:30 e convite para seguir

- **O que mudou:**
  1. **Facebook limitado aos 6 primeiros horários do dia** (`publishing.facebook_times`: 08:00, 10:00,
     12:00, 13:30, 15:00, 17:00). Os posts das 18:30 e 20:00 continuam no YouTube (e o das 20:00 no
     Instagram), só não vão mais para o Facebook.
  2. **Horário das 21:30 removido** (Verdadeiro ou falso): ele só ia para o Facebook. A grade passa de 10
     para 9 posts por dia, e o banco de "Verdadeiro ou falso" passa a durar mais (3 por dia em vez de 4).
  3. **Convite para seguir com promessa:** "Siga @versoerocha para mais." virou "Siga @versoerocha e
     encare um desafio bíblico novo todo dia 🔥" (quiz e V ou F), "… e receba um versículo todo dia 🙏"
     (versículo) e "… e aprenda algo novo da Bíblia todo dia 📖" (Você sabia?). No YouTube: "Inscreva-se
     no canal …". Vale para Instagram, Facebook e descrição do YouTube.
  4. Os 2 ganchos de quiz aposentados em 17/11/2026 (commit `d4c0531`) também entraram em
     `captions.RETIRED_HOOKS`, para aparecerem como "(aposentado)" no resumo.
  5. **10 issues antigas do resumo semanal fechadas** (#1, #7 a #11, #13 a #15 e #17).
- **Por quê:** o resumo semanal pedia para tirar o horário das 21:30 (28 s assistidos por post). Olhando
  os dados por rede, o problema não era o horário: em 47 dias (01/11 a 17/12/2026), os 6 primeiros Reels
  de cada dia no Facebook tiveram mediana de ~300 visualizações e o 7º, 8º e 9º tiveram mediana de **3**.
  O Facebook não distribui mais que 6 Reels por dia da Página. Os 3 posts da noite no Facebook não
  rendiam nada (e podem até pesar contra a Página). Mover o das 21:30 para perto das 12:00 só empurraria
  outro post para fora dos 6.
- **Decisões mantidas (sem mudança):**
  - **Grade adaptativa continua desligada:** ela só decide pelo alcance no Instagram, que recebe 3 dos 9
    horários, e todos os formatos têm alcance lá. Ligada, não faria nada.
  - **Repost de domingo continua desligado:** às 19:15 ele não sairia no Facebook (fora dos 6 horários),
    nem no Instagram ou no YouTube (fora das listas de horários). Para ligar, primeiro escolher um
    horário que alguma rede receba.
  - **Stories automáticos continuam ligados** (`publishing.stories: true`, ligado pelo painel em
    17/10/2026). A documentação dizia que estavam desligados; com 5 seguidores parados no Instagram,
    vale testar desligar.
  - `schedule.frozen_until` (31/10/2026) ficou no arquivo, mas já venceu e não tem efeito.
- **Para fazer à mão (a API não permite):** bio do Instagram com a promessa ("Um desafio bíblico por
  dia 🔥 Teste o quanto você conhece a Bíblia") e o link do mini-site `/hoje/` (ver [docs/SITE.md](docs/SITE.md)).
- **Arquivos:** `config/settings.json`, `app/captions.py`, `tests/test_core.py` (2 testes novos),
  `docs/PUBLICACAO.md`, `README.md`, `STATUS-PROJETO.md`, este arquivo.
- **Testes:** 216 passando (`python -m unittest`); `python -m app.validate` ok.
- **Como conferir:** no resumo semanal de 28/12, o Facebook deve ter 6 posts por dia, com
  visualizações parecidas com as atuais dos 6 primeiros; e os seguidores do Instagram em
  `python -m app.account_metrics show`.

## 20/12/2026: registro de alterações

- **O que mudou:** criado este arquivo e o `CLAUDE.md`, com a regra de registrar aqui toda alteração.
  O `STATUS-PROJETO.md` passa a dizer que a Etapa 4 já está na `main` (o texto antigo dizia "merge pendente").
- **Por quê:** pedido para documentar todas as alterações num `.md`.
- **Arquivos:** `ALTERACOES.md` (novo), `CLAUDE.md` (novo), `STATUS-PROJETO.md`.
- **Testes:** só documentação; nenhum código mudou.

## 20/12/2026: dois ganchos aposentados do teste A/B

- **O que mudou:** saíram do sorteio das legendas:
  - quiz: "Só 1% acerta essa pergunta da Bíblia!" (11,8 min assistidos por post, contra 20,2 min de
    "Pergunta bíblica que poucos acertam");
  - verdadeiro ou falso: "Verdadeiro ou falso? Só 1% acerta de primeira!" (5,4 min, contra 14,6 min de
    "Verdade ou mentira? Teste o seu conhecimento bíblico").
  
  Os dois ficam em `captions.RETIRED_HOOKS` para os posts antigos continuarem identificados. No resumo
  semanal aparecem como "(aposentado)" e não são mais recomendados para aposentar.
- **Por quê:** recomendação do resumo semanal de 14/12/2026 (issue #17).
- **Não mudou:** horários, grade, capas "SÓ 1% ACERTA" dos vídeos e do YouTube, gancho do "Em qual livro está?".
- **Arquivos:** `app/captions.py`, `app/report.py`, `tests/test_core.py` (1 teste novo), `STATUS-PROJETO.md`.
- **Testes:** 214 passando (`python -m unittest`); CI do GitHub verde.
- **Onde está:** commits `2326cb1` e `aa976c6` (este remove um `resumo.md` que entrou por engano),
  na `main` desde 20/12/2026. Vale a partir da geração das 05:20 de 20/12.

## 10/12/2026: Etapa 4, crescimento das contas

Seguidores do Facebook e do Instagram e inscritos do YouTube, 1 vez por dia, com variação de 7 e 30 dias
no painel. Commit `bf10dce`. Já está na `main`: coleta real desde 10/12/2026.
Detalhes: [STATUS-PROJETO.md](STATUS-PROJETO.md#etapa-4-crescimento-das-contas-10122026) e
[docs/CRESCIMENTO-CONTAS.md](docs/CRESCIMENTO-CONTAS.md).

## 09/12/2026: Etapa 3, confiabilidade das métricas

Zero só quando a rede informou zero (o resto fica `null` com o motivo), origem das visualizações do
Facebook, horário real de publicação por rede, cálculos sem somar ausência como zero. Commit `7e6cb3f`.
Detalhes: [STATUS-PROJETO.md](STATUS-PROJETO.md#etapa-3-confiabilidade-normalização-e-qualidade-das-métricas-09122026)
e [docs/METRICAS.md](docs/METRICAS.md).

## 09/12/2026: Etapa 2, histórico permanente de métricas

`state/metrics_history/` guarda cada coleta sem apagar por idade, reconstruído a partir do Git
(470.851 registros desde 10/10/2026). Commit `63f984c`.
Detalhes: [STATUS-PROJETO.md](STATUS-PROJETO.md#etapa-2-histórico-permanente-de-métricas-09122026) e
[docs/HISTORICO-METRICAS.md](docs/HISTORICO-METRICAS.md).
