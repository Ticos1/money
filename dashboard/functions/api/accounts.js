import { GitHub, json } from "../../lib/github.js";

// GET: crescimento das contas (state/account_metrics.json, resumo gerado por app/account_metrics.py).
// Antes da primeira coleta o arquivo não existe: devolve null e o painel mostra "Aguardando primeiras observações".
export async function onRequestGet({ env }) {
  try {
    const { data } = await new GitHub(env).getJson("state/account_metrics.json", null);
    return json({ summary: data });
  } catch (err) {
    return json({ error: err.message }, 500);
  }
}
