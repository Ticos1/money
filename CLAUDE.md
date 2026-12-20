# Instruções para quem mexe neste projeto

- Antes de mudar qualquer coisa, leia `STATUS-PROJETO.md` (o que já foi feito e o que está autorizado).
- **Toda alteração precisa ser documentada em `ALTERACOES.md`**, na mesma mudança (mesmo commit ou
  merge), com a entrada mais recente no topo: o que mudou, por quê, arquivos, testes e onde está
  (branch/commit e se já foi para a `main`). Commits automáticos da operação não entram.
- Etapas grandes também ganham seção própria em `STATUS-PROJETO.md`.
- Rode `python -m unittest` antes de cada commit.
- Não deixe arquivos gerados em testes locais (ex.: `resumo.md` do `python -m app.report`) no commit:
  use `--out` apontando para fora do repositório.
- Escreva a documentação em português, como o resto do projeto.
