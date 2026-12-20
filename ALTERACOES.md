# Registro de alterações

Toda mudança feita no projeto (código, configuração, conteúdo, workflows, painel ou documentação) entra
aqui, a mais recente no topo. Commits automáticos da operação ("publicação", "métricas", "saúde",
"seguidores", "conteúdo") não entram.

Cada entrada diz: **o que mudou**, **por quê**, **arquivos**, **testes** e **onde está** (branch/commit e
se já foi para a `main`).

Etapas grandes têm o detalhe em [STATUS-PROJETO.md](STATUS-PROJETO.md); aqui fica o resumo de cada uma.

---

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
