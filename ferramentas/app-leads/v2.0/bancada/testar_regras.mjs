// Bancada das regras da página V2.0, costura 4 (26/11/2026).
//
// As regras moram em app/regras.js, o mesmo arquivo que a página leva dentro dela. Aqui elas rodam no Node, com
// dados inventados, contra valores contados à mão. Sem navegador: as regras não tocam na tela.
// Uso:  node testar_regras.mjs
// Controles negativos:  node testar_regras.mjs --controles  (muda cada regra; os testes dela têm de falhar)
process.env.TZ = "America/Sao_Paulo";  // a hora do notebook: as datas da base são de Brasília
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const FONTE = readFileSync(new URL("../app/regras.js", import.meta.url), "utf8");
// No mesmo "reino" do teste (os objetos comparam igual), com um globalThis só dela: a página faz window.Regras
const carregar = (fonte) => { const raiz = {}; new Function("globalThis", fonte)(raiz); return raiz.Regras; };

const AGORA = new Date(2026, 10, 26, 10, 0);  // quinta, 26/11/2026 10:00
const ETAPAS = [
  ["nao_contatado", "Não contatado", "base"], ["contatado", "Contatado", "andamento"], ["curioso", "RUIM", "andamento"],
  ["interessado", "Interessado", "andamento"], ["oportunidade", "Oportunidade", "oportunidade"],
  ["proposta", "Proposta enviada", "oportunidade"], ["fechado", "Negócio fechado", "encerrado"], ["perdido", "Sem interesse", "encerrado"],
].map(([id, nome, grupo]) => ({ id, nome, grupo, cor: "#5b8db8", descricao: "" }));
const FEIRA = { id: 1, nome: "ExpoZebu 2026", tipo: "Feira", etapas: ETAPAS, receita: 5000 };
const PAGO = { id: 2, nome: "Tráfego pago 2026", tipo: "Tráfego pago", etapas: ETAPAS,
  investimento: 1000, impressoes: 20000, cliques: 400, receita: 3000 };
FEIRA.ano = PAGO.ano = 2026;
const ARQUIVADO = { id: 4, nome: "ExpoZebu 2025", tipo: "Feira", ano: 2025, arquivado: 1, etapas: ETAPAS };

function lead(id, campos = {}) {
  return { id, evento_id: 1, pessoa_id: 1, vendedor_id: 1, conferir_com: null, nome: id, etapa: "contatado", descartado: 0,
    proxima_acao: "", proxima_acao_data: "", entrada: null, entrada_por: "planilha", extras: {}, etapa_desde: null, ...campos };
}
let n = 0;
const msg = (lead_id, data, direcao = "enviada", mais = {}) =>
  ({ id: `m${++n}`, lead_id, data, canal: "WhatsApp", direcao, resumo: "x", etapa_nova: null, ...mais });
const dados = (leads, interacoes = [], mais = {}) =>
  ({ leads, interacoes, eventos: [FEIRA, PAGO], etapas_padrao: ETAPAS, config: { prazos: { atencaoDias: 5, atrasoDias: 7 } }, ...mais });
const linhas = (R, ...a) => Object.fromEntries(R.derivar(dados(...a), AGORA).map((r) => [r.id, r]));
const fu = (r) => r.followUp && [r.followUp.n, r.followUp.prazo];

const TESTES = {
  "follow-up 1 vence em 3 dias, no 3º dia vence hoje, depois atrasa"(R) {
    const r = linhas(R, [lead("A"), lead("B"), lead("C")],
      [msg("A", "2026-11-24T09:00"), msg("B", "2026-11-23T09:00"), msg("C", "2026-11-22T09:00")]);
    assert.deepEqual([fu(r.A), fu(r.B), fu(r.C)], [[1, 1], [1, 0], [1, -1]]);
    assert.equal(r.C.esfriou, false);
    assert.equal(r.C.level, "");  // o bloco de follow-up substitui os prazos de 5/7 dias
  },
  "regra de 1 hora: até 60 minutos é uma mensagem só"(R) {
    const r = linhas(R, [lead("A"), lead("B")], [msg("A", "2026-11-20T09:00"), msg("A", "2026-11-20T10:00"),
      msg("B", "2026-11-20T09:00"), msg("B", "2026-11-20T10:01")]);
    assert.deepEqual([fu(r.A), fu(r.B)], [[1, -3], [2, -3]]);
  },
  "dois follow-ups e mais de 3 dias sem resposta: esfriou"(R) {
    const r = linhas(R, [lead("A"), lead("B")], [msg("A", "2026-11-10T09:00"), msg("A", "2026-11-13T09:00"),
      msg("A", "2026-11-16T09:00"), msg("B", "2026-11-17T09:00"), msg("B", "2026-11-20T09:00"), msg("B", "2026-11-23T09:00")]);
    assert.deepEqual([r.A.esfriou, r.A.followUp, r.A.nFollowUps], [true, null, 2]);
    assert.deepEqual([r.B.esfriou, r.B.followUp], [false, null]);  // 3 dias: ainda não
  },
  "um follow-up só não esfria mais (D15): falta o 2º"(R) {
    const r = linhas(R, [lead("A")], [msg("A", "2026-11-10T09:00"), msg("A", "2026-11-13T09:00")]);
    assert.equal(r.A.esfriou, false);
    assert.deepEqual(fu(r.A), [2, -10]);
    assert.equal(r.A.level, "");  // 13 dias calado: no bloco de follow-up, nunca "atrasado" pelos prazos de 5/7 dias
  },
  "uma resposta do lead começa a conta de novo"(R) {
    const r = linhas(R, [lead("A"), lead("B")], [msg("A", "2026-11-10T09:00"), msg("A", "2026-11-13T09:00"),
      msg("A", "2026-11-15T09:00", "recebida"), msg("A", "2026-11-16T09:00"), msg("B", "2026-11-10T09:00"),
      msg("B", "2026-11-25T09:00", "recebida")]);
    assert.deepEqual([fu(r.A), r.A.awaitingMe], [[1, -7], false]);
    assert.deepEqual([r.B.followUp, r.B.awaitingMe], [null, true]);
  },
  "no dia da troca, um lead frio pela regra de hoje fica frio (v1.6, Q1)"(R) {
    const troca = { troca: { em: "2026-11-26T00:20" } };
    const d = dados([lead("A"), lead("B"), lead("C")], [msg("A", "2026-11-10T09:00"), msg("A", "2026-11-20T09:00"),
      msg("B", "2026-11-17T09:00"), msg("B", "2026-11-24T09:00"), msg("C", "2026-11-10T09:00"), msg("C", "2026-11-20T09:00"),
      msg("C", "2026-11-26T08:00")]);
    d.config = { ...d.config, ...troca };
    const r = Object.fromEntries(R.derivar(d, AGORA).map((x) => [x.id, x]));
    assert.deepEqual([r.A.esfriou, r.A.followUp], [true, null]);
    assert.deepEqual([r.B.esfriou, fu(r.B)], [false, [2, 1]]);
    assert.deepEqual([r.C.esfriou, r.C.nFollowUps], [false, 2]);  // escrevemos de novo: vale a regra nova
  },
  "prazos de 5 e 7 dias fora do bloco de follow-up"(R) {
    const r = linhas(R, [lead("A", { etapa: "oportunidade" }), lead("B", { etapa: "oportunidade" }),
      lead("C", { etapa: "oportunidade" }), lead("D")],
      [msg("A", "2026-11-21T09:00"), msg("B", "2026-11-19T09:00"), msg("C", "2026-11-22T09:00"), msg("D", "2026-11-16T09:00", "recebida")]);
    assert.deepEqual([r.A.level, r.B.level, r.C.level], ["warn", "alert", ""]);
    assert.deepEqual([r.D.level, r.D.awaitingMe, r.D.followUp], ["alert", true, null]);
  },
  "1º contato em 3 dias só no tráfego pago e nos leads à mão (D16)"(R) {
    const r = linhas(R, [
      lead("Pago", { evento_id: 2, etapa: "nao_contatado", entrada: "2026-11-24T10:00", entrada_por: "lote" }),
      lead("Lista", { etapa: "nao_contatado", entrada: "2026-11-24T10:00", entrada_por: "planilha" }),
      lead("Mao", { etapa: "nao_contatado", entrada: "2026-11-22T10:00", entrada_por: "mao" }),
      lead("Troca", { etapa: "nao_contatado", entrada: null, entrada_por: "troca" }),
      lead("Pessoal", { evento_id: null, etapa: "nao_contatado", entrada: "2026-11-26T08:00", entrada_por: "mao" }),
      lead("Falou", { evento_id: 2, etapa: "contatado", entrada: "2026-11-24T10:00", entrada_por: "lote" }),
      lead("Fechou", { evento_id: 2, etapa: "fechado", entrada: "2026-11-20T10:00", entrada_por: "lote" }),
      lead("Desc", { evento_id: 2, etapa: "nao_contatado", entrada: "2026-11-20T10:00", entrada_por: "lote", descartado: 1 }),
      lead("Retido", { evento_id: 2, etapa: "nao_contatado", entrada: "2026-11-25T10:00", entrada_por: "lote", pessoa_id: null,
        vendedor_id: null, conferir_com: "Pago" }),  // D9: sem vendedor, ninguém faz o 1º contato antes da conferência
    ], [msg("Falou", "2026-11-25T09:00")]);
    assert.deepEqual(["Pago", "Lista", "Mao", "Troca", "Pessoal", "Falou", "Fechou", "Desc", "Retido"].map((k) => r[k].prazo1),
      [1, null, -1, null, 3, null, null, null, null]);
  },
  "uma nota nunca é contato nem resposta (v1.4)"(R) {
    const nota = (l, d, mais = {}) => msg(l, d, "recebida", { canal: " Nota ", ...mais });
    const r = linhas(R, [lead("A"), lead("B")], [msg("A", "2026-11-10T09:00"), nota("A", "2026-11-12T09:00"),
      msg("A", "2026-11-13T09:00"), nota("B", "2026-11-20T09:00", { etapa_nova: "contatado" })]);
    assert.deepEqual([r.A.nFollowUps, r.A.awaitingMe], [1, false]);
    assert.deepEqual([R.contatado(r.B), r.B.semHistorico, r.B.msgs.length], [false, false, 0]);
  },
  "pedem retorno: resposta pendente, próxima ação vencida, sem histórico"(R) {
    const r = linhas(R, [lead("Resp"), lead("Acao", { etapa: "oportunidade", proxima_acao_data: "2026-11-25" }),
      lead("Sem", { etapa: "interessado" }), lead("Nada", { etapa: "nao_contatado" }),
      lead("Desc", { etapa: "interessado", descartado: 1 })], [msg("Resp", "2026-11-25T09:00", "recebida"), msg("Acao", "2026-11-25T09:00")]);
    assert.deepEqual(["Resp", "Acao", "Sem", "Nada", "Desc"].map((k) => R.pedeRetorno(r[k])), [true, true, true, false, false]);
  },
  "lead encerrado: a resposta antes da mudança de etapa não pede retorno (v1.2)"(R) {
    const r = linhas(R, [lead("Antes", { etapa: "fechado", etapa_desde: "2026-11-25T10:00:00" }),
      lead("Depois", { etapa: "fechado", etapa_desde: "2026-11-24T10:00:00" })],
      [msg("Antes", "2026-11-25T09:00", "recebida"), msg("Depois", "2026-11-25T09:00", "recebida")]);
    assert.deepEqual([r.Antes.awaitingMe, r.Depois.awaitingMe], [false, true]);
  },
  "cada lead usa as etapas do seu evento (D14)"(R) {
    const outro = { id: 3, nome: "Leilão", tipo: "Outro", etapas: [...ETAPAS, { id: "visita", nome: "Visita", grupo: "oportunidade", cor: "#123456" }] };
    const d = dados([lead("A", { evento_id: 3, etapa: "visita" }), lead("B", { etapa: "visita" })]);
    d.eventos = [FEIRA, PAGO, outro];
    const r = Object.fromEntries(R.derivar(d, AGORA).map((x) => [x.id, x]));
    assert.deepEqual([r.A.st.nome, r.A.st.grupo, r.B.st.grupo], ["Visita", "oportunidade", "desconhecida"]);
  },
  "os números do evento"(R) {
    const rows = R.derivar(dados([lead("L1", { descartado: 1, vendedor_id: 1 }), lead("L2", { etapa: "nao_contatado", vendedor_id: 1 }),
      lead("L3", { vendedor_id: 1 }), lead("L4", { etapa: "interessado", vendedor_id: 2 }),
      lead("L5", { etapa: "proposta", vendedor_id: 2 }), lead("L6", { etapa: "fechado", vendedor_id: 1 }),
      lead("L7", { etapa: "nao_contatado", pessoa_id: null, vendedor_id: null, conferir_com: "L2" })],
    [msg("L3", "2026-11-20T09:00"), msg("L4", "2026-11-20T09:00"), msg("L4", "2026-11-21T09:00", "recebida"),
      msg("L5", "2026-11-21T09:00", "recebida"), msg("L6", "2026-11-21T09:00", "recebida")]), AGORA);
    const n = R.numeros(rows);
    assert.deepEqual([n.leads, n.descartados, n.validos, n.contatados, n.responderam, n.oportunidades, n.propostas, n.fechados],
      [7, 1, 6, 4, 3, 2, 2, 1]);
    assert.deepEqual(R.porVendedor(rows, [1, 2]).map((v) => [v.vendedor, v.leads, v.contatados, v.responderam, v.fechados]),
      [[1, 4, 2, 1, 1], [2, 2, 2, 2, 0], [null, 1, 0, 0, 0]]);
  },
  "dinheiro só no tráfego pago (D6): CPA, ROAS, CTR"(R) {
    assert.deepEqual(R.indicadores([PAGO], { 2: 4 }), { investimento: 1000, leads: 4, receita: 3000, cpa: 250, roas: 3, ctr: 2 });
    assert.deepEqual(R.indicadores([FEIRA], { 1: 9 }), { investimento: 0, leads: 0, receita: 0, cpa: null, roas: null, ctr: null });
    assert.equal(R.indicadores([PAGO, FEIRA], { 1: 9, 2: 4 }).cpa, 250);  // a feira não entra
  },
  "mensagens e respostas por semana (segunda a domingo)"(R) {
    const rows = R.derivar(dados([lead("A"), lead("B")], [msg("A", "2026-11-24T09:00"), msg("A", "2026-11-24T09:30"),
      msg("B", "2026-11-25T09:00", "recebida"), msg("B", "2026-11-17T09:00"), msg("B", "2026-11-24T09:00", "enviada", { canal: "Nota" }),
      msg("B", "2026-10-01T09:00")]), AGORA);
    assert.deepEqual(R.semanas(rows, 3, AGORA), [{ s: "09/11", env: 0, resp: 0 }, { s: "16/11", env: 1, resp: 0 },
      { s: "23/11", env: 2, resp: 1 }]);
  },
  "Hoje: só as pessoas do vendedor, uma vez cada, o que vence hoje ou atrasou"(R) {
    const d = dados([
      lead("A"), lead("B", { evento_id: 2, etapa: "nao_contatado", entrada: "2026-11-23T10:00", entrada_por: "lote" }),
      lead("C", { evento_id: 2, etapa: "nao_contatado", entrada: "2026-11-20T10:00", entrada_por: "lote" }),
      lead("D", { evento_id: 2, etapa: "nao_contatado", entrada: "2026-11-25T10:00", entrada_por: "lote" }),
      lead("E"), lead("F"),
      lead("G", { evento_id: null, etapa: "nao_contatado", proxima_acao: "Ligar", proxima_acao_data: "2026-11-26" }),
      lead("H", { evento_id: null, etapa: "nao_contatado", proxima_acao: "Visita", proxima_acao_data: "2026-11-24" }),
      lead("I", { etapa: "oportunidade", proxima_acao: "Proposta", proxima_acao_data: "2026-11-20" }),
      lead("J", { vendedor_id: 2 }), lead("K", { evento_id: 4 }),
      lead("L", { evento_id: 2, etapa: "nao_contatado", entrada: "2026-11-20T10:00", entrada_por: "lote" }),
      lead("M", { descartado: 1 }), lead("N", { pessoa_id: null, vendedor_id: null, conferir_com: "A" }),
    ], [msg("A", "2026-11-25T09:00", "recebida"), msg("E", "2026-11-22T09:00"), msg("F", "2026-11-24T09:00"),
      msg("I", "2026-11-19T09:00"), msg("J", "2026-11-25T09:00", "recebida"), msg("K", "2026-11-25T09:00", "recebida"),
      msg("L", "2026-11-21T09:00", "recebida"), msg("M", "2026-11-25T09:00", "recebida"), msg("N", "2026-11-25T09:00", "recebida")]);
    d.eventos = [FEIRA, PAGO, ARQUIVADO];
    const h = R.hoje(R.derivar(d, AGORA), 1, AGORA);
    assert.deepEqual(h.map((x) => [x.grupo, x.r.id, x.atrasado]), [["responder", "L", false], ["responder", "A", false],
      ["primeiro", "C", true], ["primeiro", "B", false], ["fu", "E", true], ["acao", "H", true], ["acao", "G", false]]);
  },
  "Painel geral: os eventos do ano (arquivados também), os leads pessoais do ano em que chegaram"(R) {
    const d = dados([
      lead("F1"), lead("F2", { etapa: "fechado" }), lead("F3", { etapa: "nao_contatado" }),
      lead("G1", { evento_id: 2 }), lead("G2", { evento_id: 2, etapa: "nao_contatado" }),
      lead("A1", { evento_id: 4 }),
      lead("P1", { evento_id: null, entrada: "2026-11-20T10:00", entrada_por: "mao" }),
      lead("P2", { evento_id: null, etapa: "nao_contatado", entrada: "2025-05-01T10:00", entrada_por: "mao" }),
    ], [msg("F1", "2026-11-20T09:00"), msg("F2", "2026-11-21T09:00", "recebida"), msg("G1", "2026-10-05T09:00"),
      msg("A1", "2025-06-10T09:00"), msg("A1", "2026-01-15T09:00", "recebida"), msg("P1", "2026-11-22T09:00")]);
    d.eventos = [FEIRA, PAGO, ARQUIVADO];
    const rows = R.derivar(d, AGORA), ids = (rs) => rs.map((r) => r.id).sort().join(" ");
    const p = R.painel(rows, d.eventos, 2026, true);
    assert.deepEqual([p.anos, p.eventos.map((e) => e.id), ids(p.linhas), ids(p.pagos), ids(p.organicos), ids(p.pessoais)],
      [[2026, 2025], [1, 2], "F1 F2 F3 G1 G2 P1", "G1 G2", "F1 F2 F3 P1", "P1"]);
    const n = R.numeros(p.linhas);
    assert.deepEqual([n.leads, n.contatados, n.responderam, n.fechados], [6, 4, 1, 1]);
    assert.deepEqual([ids(R.painel(rows, d.eventos, 2026, false).linhas), ids(R.painel(rows, d.eventos, 2026, false).organicos)],
      ["F1 F2 F3 G1 G2", "F1 F2 F3"]);
    const p25 = R.painel(rows, d.eventos, 2025, true);
    assert.deepEqual([p25.eventos.map((e) => e.id), ids(p25.linhas)], [[4], "A1 P2"]);
    assert.equal(R.painel(rows, d.eventos, "todos", true).linhas.length, 8);
    const m = R.meses(p.linhas, 2026);
    assert.deepEqual([m.length, m[9], m[10], m[0]], [12, { s: "out", env: 1, resp: 0 }, { s: "nov", env: 2, resp: 1 }, { s: "jan", env: 0, resp: 0 }]);
    assert.deepEqual(R.meses(p25.linhas, 2025)[5], { s: "jun", env: 1, resp: 0 });  // a resposta de 2026 fica fora de 2025
    assert.equal(R.meses(p25.linhas, 2025)[0].resp, 0);
  },
  "a página montada leva estas mesmas regras (app-leads-v2.html)"() {
    const pagina = readFileSync(new URL("../app/app-leads-v2.html", import.meta.url), "utf8");
    assert.ok(pagina.includes(FONTE.trim()), "a página não tem o regras.js de agora: rode app/montar_app.py");
  },
};

// Controles negativos: cada regra trocada (o texto tem de existir uma vez em regras.js) e os testes dela têm de falhar
const CONTROLES = [
  ["a regra de hoje (v1.5.1): um follow-up esfria", "fu >= DOIS_FOLLOW_UPS", "fu >= 1",
    ["um follow-up só não esfria mais (D15): falta o 2º"]],
  ["os 3 dias do follow-up", "DIAS_FOLLOW_UP - dias", "DIAS_FOLLOW_UP + 1 - dias",
    ["follow-up 1 vence em 3 dias, no 3º dia vence hoje, depois atrasa"]],
  ["a regra de 1 hora", "MINUTOS_COMO_UMA_SO * 60000", "0", ["regra de 1 hora: até 60 minutos é uma mensagem só"]],
  ["a troca não congela os frios", "congelaNaTroca(r.last, troca)", "false",
    ["no dia da troca, um lead frio pela regra de hoje fica frio (v1.6, Q1)"]],
  ["o 1º contato para todo lead com data de entrada", "comPrazo1(l, ev)", "!!l.entrada",
    ["1º contato em 3 dias só no tráfego pago e nos leads à mão (D16)"]],
  ["a nota conta como mensagem", "const ehNota = (i) => String(i?.canal ?? \"\").trim().toLowerCase() === \"nota\";",
    "const ehNota = () => false;", ["uma nota nunca é contato nem resposta (v1.4)"]],
  ["os prazos de 5/7 dias também no bloco de follow-up", "if (r.active && r.days != null && !r.regime)",
    "if (r.active && r.days != null)", ["um follow-up só não esfria mais (D15): falta o 2º"]],
  ["as etapas de outro evento", "const ev = porEvento.get(l.evento_id) || null;", "const ev = null;",
    ["cada lead usa as etapas do seu evento (D14)", "1º contato em 3 dias só no tráfego pago e nos leads à mão (D16)"]],
  ["um lead Para conferir no 1º contato", "!l.conferir_com && ", "",
    ["1º contato em 3 dias só no tráfego pago e nos leads à mão (D16)"]],
  ["CPA de todo evento", "const pagos = eventos.filter(pago);", "const pagos = eventos;",
    ["dinheiro só no tráfego pago (D6): CPA, ROAS, CTR"]],
  ["a etapa encerrada depois da resposta (v1.2)", "if (desde && r.msgs[r.msgs.length - 1]._d < desde) aguarda = false;", "",
    ["lead encerrado: a resposta antes da mudança de etapa não pede retorno (v1.2)"]],
  ["Hoje com as pessoas de outro vendedor", "r.l.vendedor_id !== vendedor || ", "",
    ["Hoje: só as pessoas do vendedor, uma vez cada, o que vence hoje ou atrasou"]],
  ["Hoje com os eventos arquivados", " || r.ev?.arquivado) continue;", ") continue;",
    ["Hoje: só as pessoas do vendedor, uma vez cada, o que vence hoje ou atrasou"]],
  ["Hoje com o 1º contato que ainda não vence", "r.prazo1 != null && r.prazo1 <= 0", "r.prazo1 != null",
    ["Hoje: só as pessoas do vendedor, uma vez cada, o que vence hoje ou atrasou"]],
  ["Painel sem os arquivados do ano", "ano === \"todos\" || e.ano === ano)", "ano === \"todos\" || (e.ano === ano && !e.arquivado))",
    ["Painel geral: os eventos do ano (arquivados também), os leads pessoais do ano em que chegaram"]],
  ["Painel conta os pessoais com Não contar", "const pessoais = contarPessoais ? ", "const pessoais = true ? ",
    ["Painel geral: os eventos do ano (arquivados também), os leads pessoais do ano em que chegaram"]],
  ["os meses de outro ano", "if (i._d.getFullYear() === ano) ", "",
    ["Painel geral: os eventos do ano (arquivados também), os leads pessoais do ano em que chegaram"]],
];

function rodar(R) {
  const falhas = {};
  for (const [nome, t] of Object.entries(TESTES)) {
    try { t(R); } catch (e) { falhas[nome] = e; }
  }
  return falhas;
}

if (process.argv.includes("--controles")) {
  let certo = true;
  for (const [nome, de, para, esperados] of CONTROLES) {
    const vezes = FONTE.split(de).length - 1;
    if (vezes !== 1) { console.log(`Sem a regra ${nome}: o texto aparece ${vezes} vez(es) em regras.js, não 1`); certo = false; continue; }
    let falhas;
    try { falhas = rodar(carregar(FONTE.replace(de, para))); } catch (e) { falhas = Object.fromEntries(Object.keys(TESTES).map((k) => [k, e])); }
    const nao = esperados.filter((t) => !(t in falhas));
    console.log(`Sem a regra ${nome}: ${Object.keys(falhas).length} teste(s) falham` + (nao.length ? `. NÃO falharam, e deviam: ${nao.join("; ")}` : ", todos os dela."));
    certo &&= !nao.length;
  }
  console.log(certo ? "Controles negativos: OK" : "Controles negativos: FALHOU");
  process.exit(certo ? 0 : 1);
} else {
  const falhas = rodar(carregar(FONTE));
  for (const nome of Object.keys(TESTES)) console.log((nome in falhas ? "FALHA " : "OK    ") + nome + (nome in falhas ? `\n       ${String(falhas[nome].message).split("\n").slice(0, 6).join("\n       ")}` : ""));
  const nf = Object.keys(falhas).length;
  console.log(`${Object.keys(TESTES).length} testes, ${nf} falha(s)`);
  process.exit(nf ? 1 : 0);
}
