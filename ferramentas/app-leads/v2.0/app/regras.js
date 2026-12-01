/* Regras do app de leads V2.0 (26/11/2026).

   As regras de hoje (derive() do app v1.5.1), com o que o desenho V2.0 muda (o desenho aprovado em 25/11/2026, seção 5):
   - D15 (o desenho v1.6): dois follow-ups antes de esfriar, com o prazo de cada um; no dia da troca, um lead frio pela
     regra de hoje fica frio (v1.6, Q1: "No, stay cold");
   - D16: o 1º contato em 3 dias só para o tráfego pago e os leads à mão; os de uma lista de evento esperam sem prazo;
   - D14: cada lead usa as etapas do seu evento (um lead pessoal, as Etapas padrão).
   Só regras: nada aqui toca na tela. A página leva este arquivo dentro dela; a bancada (bancada/testar_regras.mjs)
   roda o mesmo arquivo no Node. As datas da base são de Brasília e são lidas na hora do notebook, como hoje. */
(function (raiz) {
  "use strict";
  const DIA = 86400000;
  const PRAZO_1O_CONTATO = 3;   // D16: dias corridos depois de o lead chegar
  const DIAS_FOLLOW_UP = 3;     // D15: o follow-up 1 vence 3 dias depois da nossa mensagem; o 2º, 3 dias depois do 1º
  const DOIS_FOLLOW_UPS = 2;    // D15: esfria só depois do 2º follow-up...
  const DIAS_PARA_ESFRIAR = 3;  // ...com mais de 3 dias sem resposta
  const MINUTOS_COMO_UMA_SO = 60;  // mensagens nossas com até 1 hora entre si são uma só (06/11/2026)
  const ETAPAS_QUE_ESFRIAM = ["contatado", "interessado"];  // pelo id: renomear a etapa não muda a regra
  const ETAPA_DESCONHECIDA = { id: "__desconhecida", nome: "Etapa desconhecida", cor: "#b3261e", grupo: "desconhecida" };

  // Só o formato da base (AAAA-MM-DD ou AAAA-MM-DDTHH:MM[:SS]) e datas que existem no calendário (M1, como hoje)
  const DATA_RE = /^(\d{4})-(\d{2})-(\d{2})(?:T(\d{2}):(\d{2})(?::(\d{2}))?)?$/;
  const parseD = (s) => {
    const m = DATA_RE.exec(String(s ?? "")); if (!m) return null;
    const [, a, mes, dia, h = "12", min = "00", seg = "00"] = m;
    const d = new Date(+a, +mes - 1, +dia, +h, +min, +seg);
    return d.getFullYear() === +a && d.getMonth() === +mes - 1 && d.getDate() === +dia && d.getHours() === +h && d.getMinutes() === +min ? d : null;
  };
  const dia0 = (d) => { const x = new Date(d); x.setHours(0, 0, 0, 0); return x; };
  const diasEntre = (de, ate) => Math.round((dia0(ate) - dia0(de)) / DIA);
  // v1.2: a hora da última mudança de etapa, cortada no minuto como as interações
  const dataEtapa = (v) => (typeof v === "string" && /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::[0-5]\d)?$/.test(v) && parseD(v) ? parseD(v.slice(0, 16)) : null);

  // v1.4: uma nota (canal "Nota") nunca é contato nem resposta, qualquer que seja a direção gravada
  const ehNota = (i) => String(i?.canal ?? "").trim().toLowerCase() === "nota";
  const recebida = (i) => !ehNota(i) && i.direcao === "recebida";
  const pago = (ev) => !!ev && ev.tipo === "Tráfego pago";
  // M5: uma etapa que o evento não tem aparece como "Etapa desconhecida", nunca passa por "antes do contato"
  const etapaDe = (etapas, id) => (etapas || []).find((s) => s.id === id)
    || (id ? { id, nome: `${ETAPA_DESCONHECIDA.nome} (${id})`, cor: ETAPA_DESCONHECIDA.cor, grupo: ETAPA_DESCONHECIDA.grupo } : { id, nome: "—", cor: "#8a94a3", grupo: "base" });
  // D16: tráfego pago e leads à mão (um lead pessoal é sempre à mão); uma lista de evento ("planilha") espera sem prazo
  const comPrazo1 = (l, ev) => !!l.entrada && (!ev || pago(ev) || l.entrada_por === "mao" || l.entrada_por === "lote");
  // v1.6, Q1: com um follow-up só, já frio pela regra de hoje no dia da troca (mais de 3 dias), sem nada depois
  const congelaNaTroca = (last, troca) => { const t = troca && parseD(String(troca.em ?? "").slice(0, 16)); return !!t && diasEntre(last, t) > DIAS_PARA_ESFRIAR; };

  function derivar(d, agora = new Date()) {
    const porEvento = new Map((d.eventos || []).map((e) => [e.id, e]));
    const prazos = d.config?.prazos || {}, troca = d.config?.troca || null;
    const porLead = new Map();
    for (const i of d.interacoes || []) {
      const dt = parseD(i.data); if (!dt) continue;  // a base só aceita o formato; uma data impossível fica fora (semData)
      if (!porLead.has(i.lead_id)) porLead.set(i.lead_id, []);
      porLead.get(i.lead_id).push({ ...i, _d: dt });
    }
    // v1.4: no mesmo minuto, uma nota vem depois da mensagem
    for (const lista of porLead.values()) lista.sort((a, b) => (a._d - b._d) || (ehNota(a) - ehNota(b)));
    return (d.leads || []).map((l) => {
      const ev = porEvento.get(l.evento_id) || null;
      const r = { id: l.id, l, ev, etapas: ev ? ev.etapas : (d.etapas_padrao || []), ints: porLead.get(l.id) || [] };
      r.msgs = r.ints.filter((i) => !ehNota(i));
      r.first = r.msgs[0]?._d || null;
      r.last = r.msgs[r.msgs.length - 1]?._d || null;
      r.st = etapaDe(r.etapas, l.etapa || "nao_contatado");
      let ultMud = null;
      for (let k = r.ints.length - 1; k >= 0; k--) if (r.ints[k].etapa_nova) { ultMud = r.ints[k]; break; }
      r.etapaPorNota = !!ultMud && ehNota(ultMud) && ultMud.etapa_nova === r.st.id;
      r.days = r.last ? diasEntre(r.last, agora) : null;
      const descartado = !!l.descartado;
      r.active = !descartado && (r.st.grupo === "andamento" || r.st.grupo === "oportunidade");

      // 1. "Aguarda sua resposta": a última mensagem veio do lead, em qualquer etapa (M4, 04/11). Numa etapa encerrada,
      //    não conta a conversa que encerrou o lead (04/11), nem uma etapa encerrada posta depois da última mensagem (v1.2,
      //    V12-M1: só quando nenhum registro explica a etapa atual)
      let aguarda = !descartado && r.msgs.length > 0 && recebida(r.msgs[r.msgs.length - 1]);
      if (aguarda && r.st.grupo === "encerrado") {
        let fechou = -1;
        for (let k = r.ints.length - 1; k >= 0; k--) if (r.ints[k].etapa_nova && etapaDe(r.etapas, r.ints[k].etapa_nova).grupo === "encerrado") { fechou = k; break; }
        if (fechou >= r.ints.lastIndexOf(r.msgs[r.msgs.length - 1])) aguarda = false;
        const desde = (ultMud ? ultMud.etapa_nova : null) === l.etapa ? null : dataEtapa(l.etapa_desde);
        if (desde && r.msgs[r.msgs.length - 1]._d < desde) aguarda = false;
      }
      r.awaitingMe = aguarda;

      // 2. D15: os follow-ups contam só as nossas mensagens depois da última resposta do lead. A primeira é o 1º contato
      //    (ou a nossa resposta); cada uma mais de 1 hora depois da anterior é um follow-up.
      let k = r.msgs.length;
      while (k > 0 && !recebida(r.msgs[k - 1])) k--;
      const nossas = r.msgs.slice(k);
      let envios = 0;
      for (let j = 0; j < nossas.length; j++) if (j === 0 || nossas[j]._d - nossas[j - 1]._d > MINUTOS_COMO_UMA_SO * 60000) envios++;
      const fu = Math.max(0, envios - 1);
      r.nFollowUps = fu;
      // o bloco de follow-up: em Contatado e Interessado, com a última mensagem nossa; ele substitui os prazos de 5/7 dias
      r.regime = !descartado && ETAPAS_QUE_ESFRIAM.includes(r.st.id) && nossas.length > 0;
      r.esfriou = false;
      r.followUp = null;  // { n: 1 ou 2, prazo: dias até vencer (0 = hoje; negativo = atrasado) }
      if (r.regime) {
        const dias = r.days;
        if (fu >= DOIS_FOLLOW_UPS) r.esfriou = dias > DIAS_PARA_ESFRIAR;
        else if (fu === 1 && congelaNaTroca(r.last, troca)) r.esfriou = true;
        else r.followUp = { n: fu + 1, prazo: DIAS_FOLLOW_UP - dias };
      }

      // 3. D16: o 1º contato em até 3 dias de quando o lead chegou, enquanto não mandamos nenhuma mensagem (v1.4: uma
      //    etapa encerrada sai do bloco; uma nota não é mensagem; um lead Para conferir espera a conferência, D9)
      const entrada = l.entrada ? parseD(l.entrada) : null;
      r.prazo1 = !l.conferir_com && comPrazo1(l, ev) && entrada && !descartado && r.st.grupo !== "encerrado" && !r.msgs.some((i) => !recebida(i))
        ? PRAZO_1O_CONTATO - diasEntre(entrada, agora) : null;

      // 4. Sem contato há N dias (prazos das Configurações), nas etapas ativas, fora do bloco de follow-up
      r.level = "";
      if (r.active && r.days != null && !r.regime) {
        if (r.days >= (prazos.atrasoDias ?? 14)) r.level = "alert";
        else if (r.days >= (prazos.atencaoDias ?? 7)) r.level = "warn";
      }
      // 5. A data da próxima ação já passou (antes de hoje)
      r.dataAcao = parseD(l.proxima_acao_data);
      r.acaoVencida = !descartado && !!r.dataAcao && diasEntre(r.dataAcao, agora) > 0;
      // 6. Contatado ou depois, sem nenhum registro
      r.semHistorico = !descartado && r.st.grupo !== "base" && !r.ints.length;
      return r;
    });
  }

  // v1.4: contatado = alguma mensagem, ou uma etapa além de "Não contatado" que não veio de uma nota
  const contatado = (r) => r.msgs.length > 0 || (r.st.grupo !== "base" && !r.etapaPorNota);
  const pedeRetorno = (r) => r.awaitingMe || !!r.level || r.acaoVencida || r.semHistorico;
  const semData = (interacoes) => (interacoes || []).filter((i) => !parseD(i.data));

  /* Os números de uma lista de leads (um evento, um vendedor). Cada um tem uma definição só:
     leads: todos, descartados incluídos; válidos: os não descartados; contatados: válidos com contato (acima);
     responderam: contatados com alguma mensagem do lead; oportunidades: contatados no grupo Oportunidade ou em Negócio
     fechado; propostas: contatados em "Proposta enviada" ou em Negócio fechado; fechados: válidos em Negócio fechado;
     pedem retorno: os da lista "Pedem seu retorno". */
  function numeros(rows) {
    const validos = rows.filter((r) => !r.l.descartado), cont = validos.filter(contatado);
    return {
      leads: rows.length, descartados: rows.length - validos.length, validos: validos.length, contatados: cont.length,
      responderam: cont.filter((r) => r.msgs.some(recebida)).length,
      oportunidades: cont.filter((r) => r.st.grupo === "oportunidade" || r.st.id === "fechado").length,
      propostas: cont.filter((r) => r.st.id === "proposta" || r.st.id === "fechado").length,
      fechados: validos.filter((r) => r.st.id === "fechado").length,
      pedemRetorno: rows.filter(pedeRetorno).length,
    };
  }
  // Por vendedor: os do evento, depois quem mais tiver leads nele (uma pessoa passada), e os sem vendedor (Para conferir)
  function porVendedor(rows, vendedores) {
    const extra = [...new Set(rows.map((r) => r.l.vendedor_id).filter((v) => v != null && !vendedores.includes(v)))];
    const linha = (v, rs) => { const n = numeros(rs); return { vendedor: v, leads: n.leads, contatados: n.contatados, responderam: n.responderam, oportunidades: n.oportunidades, fechados: n.fechados }; };
    const out = [...vendedores, ...extra].map((v) => linha(v, rows.filter((r) => r.l.vendedor_id === v)));
    const sem = rows.filter((r) => r.l.vendedor_id == null);
    if (sem.length) out.push(linha(null, sem));
    return out;
  }
  /* D6 e Q2: só o tráfego pago tem dinheiro. CPA = investimento ÷ leads do tráfego pago; ROAS = valor dos negócios do
     tráfego pago ÷ investimento; CTR = cliques ÷ impressões, em %. leadsPorEvento: {id do evento: número de leads}. */
  function indicadores(eventos, leadsPorEvento) {
    const pagos = eventos.filter(pago);
    const s = (f) => pagos.reduce((a, e) => a + (Number(f(e)) || 0), 0);
    const investimento = s((e) => e.investimento), leads = s((e) => leadsPorEvento[e.id]), receita = s((e) => e.receita);
    const imp = s((e) => e.impressoes), cl = s((e) => e.cliques);
    return { investimento, leads, receita, cpa: investimento && leads ? investimento / leads : null,
      roas: investimento ? receita / investimento : null, ctr: imp ? 100 * cl / imp : null };
  }
  // Mensagens enviadas e respostas por semana (segunda a domingo), as últimas n semanas até a desta; notas não contam
  function semanas(rows, n, agora = new Date()) {
    const seg = dia0(agora);
    seg.setDate(seg.getDate() - ((seg.getDay() + 6) % 7));
    const ini = new Date(seg);
    ini.setDate(ini.getDate() - 7 * (n - 1));
    const dd = (d) => `${String(d.getDate()).padStart(2, "0")}/${String(d.getMonth() + 1).padStart(2, "0")}`;
    const out = Array.from({ length: n }, (_, k) => { const d = new Date(ini); d.setDate(d.getDate() + 7 * k); return { s: dd(d), env: 0, resp: 0 }; });
    for (const r of rows) for (const i of r.msgs) {
      const k = Math.floor(diasEntre(ini, i._d) / 7);
      if (k >= 0 && k < n) out[k][recebida(i) ? "resp" : "env"]++;
    }
    return out;
  }

  /* "Hoje" (D17, maquete 18): o trabalho de hoje de um vendedor, só as pessoas dele (D8), em todo evento não arquivado e
     nos leads pessoais. Cada lead entra uma vez, no primeiro grupo que valer: "responder" (aguarda sua resposta; a resposta
     mais antiga primeiro), "primeiro" (1º contato que vence hoje ou atrasou, D16), "fu" (follow-up que vence hoje ou
     atrasou, D15), "acao" (próxima ação de um lead pessoal, de hoje ou atrasada). atrasado: a borda vermelha. */
  const GRUPOS_HOJE = ["responder", "primeiro", "fu", "acao"];
  function hoje(rows, vendedor, agora = new Date()) {
    const out = [];
    for (const r of rows) {
      if (r.l.vendedor_id !== vendedor || r.ev?.arquivado) continue;
      const item = r.awaitingMe ? { grupo: "responder", atrasado: false, ord: +r.last }
        : r.prazo1 != null && r.prazo1 <= 0 ? { grupo: "primeiro", atrasado: r.prazo1 < 0, ord: r.prazo1 }
        : r.followUp && r.followUp.prazo <= 0 ? { grupo: "fu", atrasado: r.followUp.prazo < 0, ord: r.followUp.prazo }
        : !r.ev && !r.l.descartado && r.dataAcao && diasEntre(r.dataAcao, agora) >= 0 ? { grupo: "acao", atrasado: r.acaoVencida, ord: +r.dataAcao }
        : null;
      if (item) out.push({ ...item, r });
    }
    return out.sort((a, b) => (GRUPOS_HOJE.indexOf(a.grupo) - GRUPOS_HOJE.indexOf(b.grupo)) || (a.ord - b.ord));
  }
  /* O Painel geral de um ano (D2): os eventos daquele ano, arquivados também; os leads pessoais contam no ano em que
     chegaram (sem data de chegada, só em "Todos os anos") e só com "Contar". ano: um número ou "todos".
     anos: os anos que existem, o mais novo primeiro. pagos: os leads do tráfego pago; organicos: o resto (D6). */
  const anoDe = (r) => parseD(r.l.entrada)?.getFullYear() ?? null;
  function painel(rows, eventos, ano, contarPessoais) {
    const doAno = eventos.filter((e) => ano === "todos" || e.ano === ano), ids = new Set(doAno.map((e) => e.id));
    const pessoais = contarPessoais ? rows.filter((r) => !r.ev && (ano === "todos" || anoDe(r) === ano)) : [];
    const doEvento = rows.filter((r) => r.ev && ids.has(r.ev.id));
    const anos = [...new Set([...eventos.map((e) => e.ano), ...rows.filter((r) => !r.ev).map(anoDe).filter((a) => a != null)])].sort((a, b) => b - a);
    return { anos, eventos: doAno, linhas: [...doEvento, ...pessoais], pessoais,
      pagos: doEvento.filter((r) => pago(r.ev)), organicos: [...doEvento.filter((r) => !pago(r.ev)), ...pessoais] };
  }
  // Mensagens enviadas e respostas por mês de um ano (jan a dez), pela data de cada mensagem; notas não contam
  const MESES = ["jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez"];
  function meses(rows, ano) {
    const out = MESES.map((s) => ({ s, env: 0, resp: 0 }));
    for (const r of rows) for (const i of r.msgs) if (i._d.getFullYear() === ano) out[i._d.getMonth()][recebida(i) ? "resp" : "env"]++;
    return out;
  }

  raiz.Regras = { derivar, contatado, pedeRetorno, numeros, porVendedor, indicadores, semanas, semData, parseD, diasEntre,
    ehNota, recebida, pago, etapaDe, hoje, painel, meses, PRAZO_1O_CONTATO, DIAS_FOLLOW_UP, DIAS_PARA_ESFRIAR, ETAPA_DESCONHECIDA };
})(globalThis);
