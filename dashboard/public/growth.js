"use strict";
// Crescimento das contas (Etapa 4): transforma state/account_metrics.json no que os cards mostram.
// Sem DOM: o app.js desenha; os testes (tests/test_account_metrics.py) rodam estas funções no Node.
// Regras: nada de soma entre redes; ausência nunca vira 0; contagem arredondada do YouTube não gera
// conclusão de crescimento quando a faixa possível inclui o zero.

const GROWTH_NETS = [["facebook", "Facebook"], ["instagram", "Instagram"], ["youtube", "YouTube"]];
const GROWTH_STATUS = {
  missing: "a API não informou o número",
  permission_denied: "o token não tem permissão para este dado",
  api_error: "erro na API (tenta de novo na próxima execução)",
  not_configured: "conta não configurada",
  not_applicable: "não se aplica",
  hidden: "contagem oculta pelo canal",
};
const ROUNDED = "rounded_down_3_significant_figures";

function growthFmt(n) { return Number(n).toLocaleString("pt-BR"); }
function growthSigned(n) { return (n > 0 ? "+" : n < 0 ? "−" : "±") + growthFmt(Math.abs(n)); }

// texto de uma variação (7 ou 30 dias). Nunca inventa zero.
function growthChangeText(ch) {
  if (!ch || ch.status === "no_data") return { text: "—", note: "sem observações" };
  if (ch.status === "insufficient_history") {
    const p = ch.partial;
    return { text: "—", note: p
      ? `histórico de ${ch.history_days} dia(s): ${p.conclusive ? growthSigned(p.delta) : "variação inconclusiva"}${p.exact ? "" : " (contagem arredondada)"}`
      : "histórico ainda curto" };
  }
  const days = ch.days !== ch.window_days ? ` em ${ch.days} dias` : "";
  if (!ch.exact && !ch.conclusive) {
    return { text: "inconclusivo", note: `contagem arredondada: entre ${growthSigned(ch.delta_min)} e ${growthSigned(ch.delta_max)}${days}` };
  }
  return { text: (ch.exact ? "" : "≈ ") + growthSigned(ch.delta), note: (ch.exact ? "" : "contagem arredondada") + days, delta: ch.delta };
}

// um card por rede. summary = null/undefined → todas aguardando.
function growthView(summary) {
  const nets = summary?.platforms || {};
  const cards = GROWTH_NETS.map(([key, name]) => {
    const p = nets[key];
    const label = p?.label || (key === "youtube" ? "Inscritos" : "Seguidores");
    const base = { key, name, label, series: p?.series || [] };
    if (!p || (!p.latest && !p.last_attempt)) return { ...base, state: "waiting", message: "Aguardando primeiras observações." };
    if (!p.latest) {
      const st = p.last_attempt.status;
      return { ...base, state: "unavailable", message: `Indisponível: ${GROWTH_STATUS[st] || st}.`,
        detail: p.last_attempt.status_detail || "", updated: p.last_attempt.collected_at };
    }
    const rounded = p.latest.precision === ROUNDED;
    const failedLater = p.last_attempt && p.last_attempt.status !== "available"
      && p.last_attempt.collected_at > p.latest.collected_at;
    return { ...base, state: "ok", value: (rounded ? "≈ " : "") + growthFmt(p.latest.value), raw: p.latest.value,
      c7: growthChangeText(p.change_7d), c30: growthChangeText(p.change_30d),
      updated: p.latest.collected_at, rounded,
      warning: rounded ? "O YouTube arredonda os inscritos para baixo a 3 algarismos (ex.: 12.345 → 12.300). Pequenas variações podem não aparecer." : "",
      stale: failedLater ? `Última tentativa falhou: ${GROWTH_STATUS[p.last_attempt.status] || p.last_attempt.status}.` : "",
      hidden: p.hidden_publicly ? "Contagem oculta para o público (só o dono do canal vê)." : "" };
  });
  return { empty: cards.every((c) => c.state === "waiting"), since: summary?.history_since || null, cards };
}

if (typeof module !== "undefined") module.exports = { growthView, growthChangeText, GROWTH_NETS };
