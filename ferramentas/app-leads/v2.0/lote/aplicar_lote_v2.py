"""O lote diário na V2.0 (26/11/2026; D8, D12, D14, D18; costura 6).

O mesmo arquivo JSON e o mesmo fluxo do lote de hoje (ferramentas/base-leads/aplicar_lote.py, Auditoria 02): simulação
primeiro, --aplicar grava tudo numa transação só, a prévia fica salva ao lado do lote, o backup vem depois. A leitura
do arquivo, a prévia exata e as conferências de cada campo são as de hoje, importadas de lá (nada copiado).

Uso:
  python -I -B aplicar_lote_v2.py <base V2.0> <lote.json>              SIMULAÇÃO: a base não muda
  python -I -B aplicar_lote_v2.py <base V2.0> <lote.json> --aplicar    grava numa transação só e faz o backup

O que muda na V2.0:
  - "por" é a pessoa da Equipe por quem o lote grava ("Ricardo Suarez"), com acesso de Administrador ou Vendedor. O
    histórico mostra o nome dela; nenhuma tela mostra "Amy" (06/11/2026);
  - um lead novo (T000) vai para o "Tráfego pago <ano do carimbo>" aberto (D12), com a origem "Tráfego pago", e fica
    com quem grava. Sem nenhum no ano, o primeiro lead novo do ano o abre (um Administrador grava; as Etapas padrão),
    e a prévia o diz (Ricardo, 26/11/2026, "Go for 4.2"). Uma pessoa já conhecida pelo telefone fica com o vendedor dela (D8), e a prévia avisa; o telefone
    repetido continua declarado em "telefoneRepetidoDe" (os leads dessa pessoa, em todo evento). Num mesmo evento a
    pessoa é um lead só (D18). Um e-mail que já é de outra pessoa é recusado;
  - o cadeado (D8, D11): o lote só grava nas pessoas de quem grava; nunca num lead "Para conferir" (D9) nem num evento
    arquivado (D2);
  - a etapa é a do evento do lead (D14);
  - telefone, e-mail e origem de um lead que já existe não mudam pelo lote (o telefone e o e-mail acham a pessoa, D8).
"""
import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

V2 = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(V2 / "base"))
sys.path.insert(0, str(V2.parent.parent / "base-leads"))
import base_v2 as b  # noqa: E402
import aplicar_lote as hoje  # noqa: E402  o lote de hoje: a leitura, a prévia exata, as conferências de campo
import base_leads as bl  # noqa: E402

LoteRecusado, _Simulacao, ler_lote = hoje.LoteRecusado, hoje._Simulacao, hoje.ler_lote
ID_LEAD_NOVO = re.compile(r"T[0-9]{3,5}")  # D12: o lote só traz leads novos do tráfego pago
ID_AMY = re.compile(r"(wa|lig|em|pre|nota)-([LT][0-9]{3,5})-([0-9]{12})([a-z]?)")  # na V2.0 os L passam de L999
ORIGEM_DO_LOTE = "Tráfego pago"
# Os campos do lote (os nomes do app de hoje) e as colunas da V2.0; num lead que já existe, só estes mudam
COLUNA = {"nome": "nome", "telefone": "telefone", "ddi": "ddi", "pais": "pais", "tipo": "tipo", "empresa": "empresa",
          "email": "email", "etapa": "etapa", "descartado": "descartado", "motivoDescarte": "motivo_descarte",
          "proximaAcao": "proxima_acao", "proximaAcaoData": "proxima_acao_data", "observacoes": "observacoes"}
NAO_MUDAM = {"telefone", "email", "origem", "origemNova", "dataEntrada", "refOrigem", "numOriginal"}


def _quem_grava(con, por, erros):
    """A pessoa da Equipe de "por": ativa e com acesso para gravar."""
    m = con.execute("SELECT id, papel FROM equipe WHERE nome = ? AND ativo = 1", (por,)).fetchone() if isinstance(por, str) else None
    if m is None:
        erros.append(f"por: {por!r} não é uma pessoa da Equipe. O lote grava por quem trabalha os leads (\"Ricardo Suarez\")")
        return None
    if m["papel"] == "leitura":
        erros.append(f"por: {por} é Somente leitura e não grava nada")
        return None
    return m["id"]


def _trafego_pago_do_ano(con, ano, erros, quem):
    """D12: um "Tráfego pago" por ano; os leads novos do lote vão para o aberto (não arquivado) do ano do carimbo. Sem
    nenhum no ano, o primeiro lead novo do ano o abre, com quem grava (um Administrador) como vendedor e as Etapas
    padrão (Ricardo, 26/11/2026, "Go for 4.2"); dentro da transação do lote, então uma recusa ou a simulação o desfaz.
    Devolve (evento, criado agora)."""
    evs = con.execute("SELECT * FROM eventos WHERE tipo = 'Tráfego pago' AND ano = ?", (ano,)).fetchall()
    abertos = [e for e in evs if not e["arquivado"]]
    if len(abertos) == 1:
        return abertos[0], False
    if abertos:
        erros.append(f"leadsNovos: há {len(abertos)} Tráfego pago {ano} abertos na base; um lead novo do lote vai para o "
                     "Tráfego pago do ano. Fale com o administrador do app")
        return None, False
    if evs:  # o do ano está arquivado: o lote não abre um segundo
        erros.append(f"leadsNovos: o Tráfego pago {ano} está arquivado. Para o lote gravar nele, restaure-o em Arquivados")
        return None, False
    if quem is None:
        return None, False  # "por" já foi recusado acima
    if b._membro(con, quem)["papel"] != "administrador":
        erros.append(f"leadsNovos: o Tráfego pago {ano} ainda não existe, e só um Administrador o abre (D11)")
        return None, False
    try:
        eid = b._criar_evento(con, f"Tráfego pago {ano}", "Tráfego pago", ano, [quem])
    except b.Recusado as e:
        erros.append(f"leadsNovos: o Tráfego pago {ano} não pôde ser aberto: {e}")
        return None, False
    return con.execute("SELECT * FROM eventos WHERE id = ?", (eid,)).fetchone(), True


def _cadeado(con, quem, lead):
    """D8, D9, D2: o lote só grava nas pessoas de quem grava, num lead que não está Para conferir, fora de um arquivado."""
    b._so_o_vendedor(con, quem, lead["id"])
    b._evento_gravavel(con, lead["evento_id"])


def _pessoa_do_lead_novo(con, campos, quem, evento):
    """(pessoa, vendedor, aviso) de um lead novo: a pessoa do telefone, com o vendedor dela (D8; se ele saiu da Equipe,
    quem grava); sem ela, uma pessoa nova de quem grava. Um e-mail que é de outra pessoa é recusado, e num mesmo
    evento a pessoa é um lead só (D18)."""
    c = b._contatos(campos)
    por_tel = b._pessoa_do_contato(con, "telefone", c["telefone"]) if "telefone" in c else None
    por_email = b._pessoa_do_contato(con, "email", c["email"]) if "email" in c else None
    if por_email is not None and por_email != por_tel:
        outro = con.execute("SELECT id FROM leads WHERE pessoa_id = ? ORDER BY id", (por_email,)).fetchone()
        raise b.Recusado(f"o e-mail já é de outra pessoa ({outro['id'] if outro else '?'}). Se for a mesma pessoa, use o "
                         "lead que já existe; se não, deixe o e-mail vazio e confira com o Ricardo")
    if por_tel is None:
        return None, quem, None
    b._ja_no_evento(con, por_tel, evento)
    dono = con.execute("SELECT p.vendedor_id, e.nome, e.ativo FROM pessoas p JOIN equipe e ON e.id = p.vendedor_id "
                       "WHERE p.id = ?", (por_tel,)).fetchone()
    if not dono["ativo"]:
        return por_tel, quem, f"{dono['nome']} saiu da Equipe: a pessoa passa para {b._nome(con, quem)}"
    if dono["vendedor_id"] != quem:
        if b._membro(con, quem)["papel"] != "administrador":  # como o cadastro à mão (base_v2.novo_lead)
            raise b.Recusado(f"esta pessoa já tem vendedor: {dono['nome']}. Só {dono['nome']} cadastra leads dela; para "
                             "mudar, fale com um Administrador")
        return por_tel, dono["vendedor_id"], (f"esta pessoa já é de {dono['nome']} (D8): o lead fica com {dono['nome']}, e "
                                              f"só {dono['nome']} registra contatos nele")
    return por_tel, quem, None


def conferir_e_gravar(con, lote, simular=True, autor=None):
    """Confere o lote inteiro e grava numa transação. Devolve (linhas da prévia, avisos, n antes, n depois) do registro
    de alterações. Na simulação grava, confere e desfaz tudo no fim (levanta _Simulacao com o mesmo resultado).
    Levanta LoteRecusado com todos os erros; nada é gravado."""
    resumo, avisos, erros = [], [], []
    por = lote.get("por") if isinstance(lote, dict) else None
    autor = autor or f"lote ({por if isinstance(por, str) and por.strip() else '?'})"
    with b.escrita(con, autor[:120]):
        n_antes = con.execute("SELECT coalesce(max(n), 0) FROM alteracoes").fetchone()[0]
        if not isinstance(lote, dict):
            raise LoteRecusado(["o lote precisa ser um objeto JSON"])
        if set(lote) - hoje.SECOES:
            erros.append(f"seções desconhecidas: {', '.join(sorted(set(lote) - hoje.SECOES))}")
        quem = _quem_grava(con, por, erros)
        carimbo = lote.get("carimbo")
        cfg = {r["chave"]: json.loads(r["valor"]) for r in con.execute("SELECT chave, valor FROM config")}
        if not hoje._data_hora_valida(carimbo):
            erros.append("carimbo: use AAAA-MM-DDTHH:MM")
        else:
            if carimbo > hoje._limite_futuro():
                erros.append("carimbo: não pode estar no futuro (horário de Brasília)")
            atual = cfg.get("ultimaAtualizacao") or ""
            if atual and carimbo < atual:
                erros.append(f"carimbo {carimbo} é anterior ao da base ({atual}): os lotes entram em ordem")
        secao = {k: lote.get(k, {}) for k in ("leadsNovos", "leadsAlterar", "interacoesNovas", "interacoesCorrigir")}
        for k, v in secao.items():
            if not isinstance(v, dict):
                erros.append(f"{k} precisa ser um objeto {{identificador: dados}}")
                secao[k] = {}
        novos, alterar = secao["leadsNovos"], secao["leadsAlterar"]

        leads = {r["id"]: dict(r) for r in con.execute(
            "SELECT l.*, p.vendedor_id FROM leads l LEFT JOIN pessoas p ON p.id = l.pessoa_id")}
        ints = {r["id"]: dict(r) for r in con.execute("SELECT * FROM interacoes")}
        canais = {r[0] for r in con.execute("SELECT nome FROM canais")}
        etapas_de = {}  # evento (None = Etapas padrão) -> {id da etapa: nome}

        def etapas(evento):
            if evento not in etapas_de:
                etapas_de[evento] = {e["id"]: e["nome"] for e in b.etapas_do_evento(con, evento)}
            return etapas_de[evento]

        pago, pago_novo = (_trafego_pago_do_ano(con, int(carimbo[:4]), erros, quem) if novos and hoje._data_hora_valida(carimbo)
                           else (None, False))
        if pago_novo:
            avisos.append(f"leadsNovos: o {pago['nome']} ainda não existe: este lote o abre, com {b._nome(con, quem)} como "
                          "vendedor e as Etapas padrão")
        if pago is not None and quem is not None and b._membro(con, quem)["papel"] == "vendedor" and con.execute(
                "SELECT 1 FROM evento_vendedores WHERE evento_id = ? AND vendedor_id = ?", (pago["id"], quem)).fetchone() is None:
            erros.append(f"leadsNovos: {por} é Vendedor de outros eventos: um Vendedor cadastra leads só nos eventos em que "
                         f"está entre os vendedores deste evento ({pago['nome']})")
        evento_de = {lid: l["evento_id"] for lid, l in leads.items()}
        vendedor_de = {lid: l["vendedor_id"] for lid, l in leads.items()}

        def travado(lid, onde):
            """O cadeado num lead da base (os novos do lote já ficaram com o vendedor certo, conferido abaixo)."""
            if lid in leads and quem is not None:
                try:
                    _cadeado(con, quem, leads[lid])
                except b.Recusado as e:
                    erros.append(f"{onde}: {e}")
                    return True
            return False

        # ---- leads novos (D12): o tráfego pago do ano, a pessoa (D8, D18)
        pessoa_nova = {}  # lead novo -> (pessoa, vendedor)
        maior_t = max([int(i[1:]) for i in leads if i[0] == "T"] or [0])
        for lid, d in novos.items():
            onde = f"lead novo {lid}"
            if not ID_LEAD_NOVO.fullmatch(lid):
                erros.append(f"{onde}: identificador inválido. Na V2.0 um lead novo do lote é do tráfego pago: T000")
                continue
            if lid in leads:
                erros.append(f"{onde}: já existe na base")
                continue
            if not isinstance(d, dict):
                erros.append(f"{onde}: precisa ser um objeto")
                continue
            if "origemNova" in d:
                erros.append(f"{onde}: origemNova não existe na V2.0: uma lista nova de leads entra pela tela Importar outra planilha")
            dados = {k: v for k, v in d.items() if k not in hoje.DECLARACOES_LEAD}
            if set(dados) - hoje.CAMPOS_LEAD_AMY:
                erros.append(f"{onde}: campos não aceitos: {', '.join(sorted(set(dados) - hoje.CAMPOS_LEAD_AMY))}")
            if hoje.CAMPOS_LEAD_OBRIGATORIOS - set(dados):
                erros.append(f"{onde}: faltam os campos {', '.join(sorted(hoje.CAMPOS_LEAD_OBRIGATORIOS - set(dados)))}")
            hoje._conferir_campos_lead({k: v for k, v in dados.items() if k in hoje.CAMPOS_LEAD_AMY}, onde, erros,
                                       etapas(pago["id"]) if pago else {})
            if dados.get("origem") != ORIGEM_DO_LOTE:
                erros.append(f"{onde}: na V2.0 um lead novo do lote vai para o tráfego pago do ano: origem "
                             f"\"{ORIGEM_DO_LOTE}\". Uma lista nova de leads entra pela tela Importar outra planilha")
            tel, ddi = dados.get("telefone"), dados.get("ddi")
            if isinstance(tel, str) and isinstance(ddi, str) and tel and ddi and not tel.startswith(ddi):
                erros.append(f"{onde}: o telefone não começa com o ddi {ddi}")
            if pago is None or quem is None or not isinstance(tel, str) or not isinstance(d.get("email", ""), str):
                continue
            try:
                pessoa, vendedor, aviso = _pessoa_do_lead_novo(con, {"telefone": tel, "email": d.get("email", "")}, quem, pago["id"])
            except b.Recusado as e:
                erros.append(f"{onde}: {e}")
                continue
            donos = {r[0] for r in con.execute("SELECT id FROM leads WHERE pessoa_id = ?", (pessoa,))} if pessoa else set()
            declarado = d.get("telefoneRepetidoDe")
            declarado = set(declarado) if isinstance(declarado, list) else {declarado} if isinstance(declarado, str) else set()
            if donos and declarado != donos:
                erros.append(f"{onde}: o telefone já é de {', '.join(sorted(donos))}. Se for mesmo esta pessoa, diga "
                             f"\"telefoneRepetidoDe\": {sorted(donos)}")
            elif not donos and declarado:
                erros.append(f"{onde}: telefoneRepetidoDe informado, mas o telefone não está em nenhum lead")
            mesma = [x for x in pessoa_nova if tel and b._chave_telefone({"telefone": novos[x]["telefone"]}) ==
                     b._chave_telefone({"telefone": tel})]  # +55 062… é +55 62… (V2-M3)
            if mesma:  # D18 dentro do mesmo lote: o mesmo telefone em dois leads novos
                erros.append(f"{onde}: o telefone é o do lead novo {mesma[0]}, deste lote: em {pago['nome']} a pessoa é um lead só")
            email = b._contatos({"email": d.get("email", "")}).get("email")
            mesmo_email = [x for x in pessoa_nova if email and b._contatos({"email": novos[x].get("email", "")}).get("email") == email]
            if mesmo_email:  # o segundo ficaria sem o e-mail como contato (um e-mail é de uma pessoa só)
                erros.append(f"{onde}: o e-mail é o do lead novo {mesmo_email[0]}, deste lote: um e-mail é de uma pessoa só")
            if aviso:
                avisos.append(f"{onde}: {aviso}")
            pessoa_nova[lid] = (pessoa, vendedor)
            evento_de[lid], vendedor_de[lid] = pago["id"], vendedor
            if int(lid[1:]) != maior_t + 1 and not any(i[0] == "T" and int(i[1:]) == int(lid[1:]) - 1 for i in novos):
                avisos.append(f"{onde}: não é o próximo número da sequência (o maior T na base é T{maior_t:03d})")

        # ---- leads a alterar: o cadeado, os campos que mudam, a etapa do evento do lead
        for lid, d in alterar.items():
            onde = f"lead {lid}"
            if lid not in leads:
                erros.append(f"{onde}: não existe na base")
                continue
            if not isinstance(d, dict) or not d:
                erros.append(f"{onde}: diga quais campos mudam")
                continue
            if travado(lid, onde):
                continue
            if set(d) & NAO_MUDAM:
                erros.append(f"{onde}: {', '.join(sorted(set(d) & NAO_MUDAM))} não muda(m) pelo lote na V2.0 (telefone e "
                             "e-mail acham a pessoa; a origem virou o evento). Fale com o administrador do app")
            if set(d) - set(COLUNA) - NAO_MUDAM:
                erros.append(f"{onde}: campos não aceitos: {', '.join(sorted(set(d) - set(COLUNA) - NAO_MUDAM))}")
            hoje._conferir_campos_lead({k: v for k, v in d.items() if k in COLUNA}, onde, erros, etapas(leads[lid]["evento_id"]))

        # ---- contatos novos: o identificador do lote, o lead, o cadeado, a etapa do evento do lead
        for iid, d in secao["interacoesNovas"].items():
            onde = f"interação nova {iid}"
            m = ID_AMY.fullmatch(iid)
            if not m:
                erros.append(f"{onde}: identificador inválido (use wa-/lig-/em-/pre-/nota-<lead>-<AAAAMMDDHHMM>)")
                continue
            if iid in ints:
                erros.append(f"{onde}: já existe na base (para mudar um registro, use interacoesCorrigir)")
                continue
            if not isinstance(d, dict) or set(d) != hoje.CAMPOS_INTERACAO:
                erros.append(f"{onde}: precisa dos campos {', '.join(sorted(hoje.CAMPOS_INTERACAO))}")
                continue
            lid = d["leadId"]
            if d["registradoPor"] not in ("Amy", "Ricardo", por):  # nenhum outro nome chega à base nem ao histórico
                erros.append(f"{onde}: registradoPor é \"Amy\", \"Ricardo\" ou {por!r}, quem grava o lote")
            if lid not in leads and lid not in pessoa_nova:
                erros.append(f"{onde}: o lead {lid} não existe" + (" (foi recusado acima)" if lid in novos else ""))
            elif lid in pessoa_nova and pessoa_nova[lid][1] != quem:
                erros.append(f"{onde}: o lead novo {lid} é de {b._nome(con, pessoa_nova[lid][1])} (D8): só esse vendedor "
                             "registra contatos nele. Tire esta linha do lote")
            else:
                travado(lid, onde)
            if m.group(2) != lid:
                erros.append(f"{onde}: o identificador é do lead {m.group(2)}, mas a interação diz {lid}")
            if isinstance(d["data"], str) and m.group(3) != re.sub(r"[^0-9]", "", d["data"]):
                erros.append(f"{onde}: a data do identificador não é a da interação ({d['data']})")
            if hoje.CANAL_DO_PREFIXO[m.group(1)] != d["canal"]:
                erros.append(f"{onde}: o prefixo {m.group(1)}- é de {hoje.CANAL_DO_PREFIXO[m.group(1)]}, mas o canal é {d['canal']}")
            if m.group(1) == "nota":  # uma nota não é mensagem: sempre "enviada" e sem linha de WhatsApp
                if d["direcao"] != "enviada":
                    erros.append(f"{onde}: uma nota vai com direcao \"enviada\" (nenhuma mensagem saiu nem chegou)")
                if d["linha"] != "":
                    erros.append(f"{onde}: uma nota não tem linha de WhatsApp (linha \"\")")
            hoje._conferir_campos_interacao(d, onde, erros, etapas(evento_de.get(lid)) if lid in evento_de else {}, canais)

        # ---- correções: as regras de hoje (A2-M3, A2-M4, a nota do Ricardo), com o cadeado
        renomear, tomados, corr_ok = {}, {}, {}
        for iid, d in secao["interacoesCorrigir"].items():
            onde = f"correção de {iid}"
            if iid not in ints:
                erros.append(f"{onde}: não existe na base")
                continue
            if travado(ints[iid]["lead_id"], onde):
                continue
            manual = iid.startswith("man-")
            if manual and not hoje._so_canal_nota(d):
                erros.append(f"{onde}: é um registro manual do Ricardo; correções nele só com ele. A única correção aceita "
                             "aqui é o canal passar a Nota, sem mudar mais nada")
                continue
            if not isinstance(d, dict) or not d:
                erros.append(f"{onde}: diga quais campos mudam")
                continue
            n_erros = len(erros)
            if set(d) - hoje.CAMPOS_CORRIGIVEIS:
                erros.append(f"{onde}: campos que não se corrigem por aqui: {', '.join(sorted(set(d) - hoje.CAMPOS_CORRIGIVEIS))}")
            canal_final = d.get("canal", ints[iid]["canal"])
            hoje._conferir_campos_interacao(d, onde, erros, etapas(evento_de.get(ints[iid]["lead_id"])), canais,
                                            canal_final=canal_final)
            if not manual and len(erros) == n_erros:
                era_nota, vira_nota = hoje._e_canal_nota(ints[iid]["canal"]), hoje._e_canal_nota(canal_final)
                if vira_nota and (d.get("direcao", ints[iid]["direcao"]) != "enviada" or (d.get("linha", ints[iid]["linha"]) or "") != ""):
                    erros.append(f"{onde}: uma nota fica \"enviada\" e sem linha de WhatsApp: corrija também direcao "
                                 "(\"enviada\") e linha (\"\")")
                if era_nota and not vira_nota and not {"direcao", "linha"} <= set(d):
                    erros.append(f"{onde}: deixando de ser nota, diga também a direcao e a linha da mensagem")
            if len(erros) == n_erros and ("data" in d or "canal" in d) and not manual:
                atual = ints[iid]
                data_n, canal_n = d.get("data", atual["data"]), d.get("canal", atual["canal"])
                m = ID_AMY.fullmatch(iid)
                if not m:
                    erros.append(f"{onde}: o identificador não segue o padrão wa-/lig-/em-/pre-/nota-<lead>-<AAAAMMDDHHMM>: "
                                 "a data e o canal deste registro não se corrigem por aqui")
                elif canal_n not in hoje.PREFIXO_DO_CANAL:
                    erros.append(f"{onde}: o canal {canal_n} não tem prefixo de identificador (wa-, lig-, em-, pre-, nota-)")
                else:
                    novo_id = f"{hoje.PREFIXO_DO_CANAL[canal_n]}-{atual['lead_id']}-{re.sub(r'[^0-9]', '', data_n)}{m.group(4)}"
                    if novo_id != iid:
                        dono = (f"da interação {novo_id}, que já está na base" if novo_id in ints else
                                f"da interação nova {novo_id}, deste lote" if novo_id in secao["interacoesNovas"] else
                                f"da correção de {tomados[novo_id]}, deste lote" if novo_id in tomados else None)
                        if dono:
                            erros.append(f"{onde}: com a data e o canal corrigidos, o identificador passaria a ser {novo_id}, "
                                         f"mas esse já é {dono}. Se for a mesma conversa, ela já está registrada; se for "
                                         "outra conversa no mesmo minuto, fale com o administrador do app")
                        else:
                            renomear[iid], tomados[novo_id] = novo_id, iid
            if len(erros) == n_erros:
                corr_ok[iid] = d

        etapa_final = _etapa_final(leads, ints, secao["interacoesNovas"], corr_ok, renomear, alterar, erros, avisos, etapas)
        if erros:
            raise LoteRecusado(erros)

        # ---------------------------------------------------------- gravação (a mesma na simulação)
        def mostrar_etapa(evento, x):
            return f"{etapas(evento).get(x, x)} ({x})" if x else "(nenhuma)"
        try:
            if pago_novo:  # já gravado acima, na mesma transação
                resumo.append(f"+ evento {pago['nome']} (novo: o primeiro lead do tráfego pago de {pago['ano']}), com "
                              f"{b._nome(con, quem)} como vendedor e as Etapas padrão")
            for lid, d in novos.items():
                pessoa, vendedor = pessoa_nova[lid]
                if pessoa is None:
                    pessoa = con.execute("INSERT INTO pessoas (vendedor_id) VALUES (?)", (vendedor,)).lastrowid
                elif vendedor_de_pessoa(con, pessoa) != vendedor:  # o vendedor saiu da Equipe: quem grava
                    con.execute("UPDATE pessoas SET vendedor_id = ? WHERE id = ?", (vendedor, pessoa))
                con.executemany("INSERT OR IGNORE INTO contatos (pessoa_id, tipo, valor) VALUES (?, ?, ?)",
                                [(pessoa, t, v) for t, v in b._contatos({"telefone": d["telefone"], "email": d["email"]}).items()])
                extras = {k: v for k, v in (("num_original", d.get("numOriginal")), ("ref_origem", d.get("refOrigem") or None))
                          if v is not None}
                vals = {COLUNA[k]: ((1 if d[k] else 0) if k == "descartado" else d[k]) for k in COLUNA}
                vals.update(id=lid, evento_id=pago["id"], pessoa_id=pessoa, entrada=d.get("dataEntrada") or None,
                            entrada_por="lote", extras=json.dumps({"_lote": extras} if extras else {}, ensure_ascii=False))
                con.execute(f"INSERT INTO leads ({', '.join(vals)}) VALUES ({', '.join('?' * len(vals))})", tuple(vals.values()))
                resumo.append(f"+ lead {lid} (novo), em {pago['nome']}, com {b._nome(con, vendedor)}")
                for app, rotulo in hoje.ROTULOS_LEAD.items():
                    if app == "origem":
                        continue
                    if app not in d:
                        resumo.append(f"    {rotulo}: (o lead não tem este campo)")
                    else:
                        resumo.append(f"    {rotulo}: {mostrar_etapa(pago['id'], d[app]) if app == 'etapa' else hoje._exato(d[app])}")
            for lid, d in alterar.items():
                antes, mud, linhas = leads[lid], {}, []
                for app, v in d.items():
                    col = COLUNA[app]  # nomes de coluna vêm da lista fixa, nunca do lote
                    v_db = (1 if v else 0) if app == "descartado" else v
                    if antes[col] != v_db:
                        mud[col] = v_db
                        mostrar = ((lambda x, ev=antes["evento_id"]: mostrar_etapa(ev, x)) if app == "etapa" else
                                   (lambda x: hoje._exato(bool(x))) if app == "descartado" else hoje._exato)
                        linhas += hoje._mudanca(hoje.ROTULOS_LEAD[app], antes[col], v_db, mostrar)
                if mud:  # uma gravação por lead: uma linha só no registro de alterações
                    con.execute(f"UPDATE leads SET {', '.join(c + ' = ?' for c in mud)} WHERE id = ?", (*mud.values(), lid))
                nome = hoje._exato(antes["nome"]) if antes["nome"] else "(sem nome)"  # V2-m9: uma linha só, sempre
                resumo += [f"~ lead {lid} {nome}:", *linhas] if linhas else [f"~ lead {lid} {nome}: nada muda (valores iguais)"]
            for iid, d in secao["interacoesNovas"].items():
                con.execute("INSERT INTO interacoes (id, lead_id, data, canal, direcao, resumo, etapa_nova, registrado_por, linha) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (iid, d["leadId"], d["data"], d["canal"], d["direcao"], d["resumo"], d["etapaNova"] or None,
                             d["registradoPor"], d["linha"]))
                resumo.append(f"+ interação {iid}")
                for app, rotulo in hoje.ROTULOS_INTERACAO.items():
                    v = d[app]
                    resumo.append(f"    {rotulo}: " + ((mostrar_etapa(evento_de[d['leadId']], v) if v else "(sem mudança de etapa)")
                                                       if app == "etapaNova" else hoje._exato(v)))
            for iid, d in secao["interacoesCorrigir"].items():
                antes, mud, linhas = ints[iid], {}, []
                ev = evento_de.get(antes["lead_id"])
                for app, v in d.items():
                    col = bl.CAMPOS_INTERACAO[app]
                    v_db = (v or None) if app == "etapaNova" else v
                    if antes[col] != v_db:
                        mud[col] = v_db
                        linhas += hoje._mudanca(hoje.ROTULOS_INTERACAO[app], antes[col], v_db,
                                                (lambda x: mostrar_etapa(ev, x)) if app == "etapaNova" else hoje._exato)
                novo_id = renomear.get(iid)
                if novo_id:
                    mud["id"] = novo_id  # o identificador acompanha o registro (A2-M4); o registro de alterações guarda os dois
                    linhas.insert(0, f"    identificador: {iid} → {novo_id} (a data ou o canal mudou: o identificador acompanha o registro)")
                if mud:
                    con.execute(f"UPDATE interacoes SET {', '.join(c + ' = ?' for c in mud)} WHERE id = ?", (*mud.values(), iid))
                cabeca = f"~ interação {iid}" + (f" → {novo_id}" if novo_id else "")
                resumo += [cabeca + ":", *linhas] if linhas else [cabeca + ": nada muda (valores iguais)"]
            for lid, (etapa, porque) in sorted(etapa_final.items()):
                atual = con.execute("SELECT etapa FROM leads WHERE id = ?", (lid,)).fetchone()[0]
                if atual != etapa:
                    con.execute("UPDATE leads SET etapa = ? WHERE id = ?", (etapa, lid))
                    ev = evento_de[lid]
                    resumo.append(f"~ lead {lid}: etapa {etapas(ev).get(atual, atual)} → {etapas(ev)[etapa]} ({porque})")
            for chave, valor in (("ultimaAtualizacao", carimbo), ("atualizadoPor", por)):
                con.execute("INSERT INTO config (chave, valor) VALUES (?, ?) ON CONFLICT (chave) DO UPDATE SET valor = excluded.valor "
                            "WHERE valor IS NOT excluded.valor", (chave, json.dumps(valor, ensure_ascii=False)))
            resumo.append(f"~ carimbo: {cfg.get('ultimaAtualizacao') or '(vazio)'} por {cfg.get('atualizadoPor') or '?'} → {carimbo} por {por}")
            quebradas = con.execute("PRAGMA foreign_key_check").fetchall()
            if quebradas:
                raise LoteRecusado([f"o banco recusou: {len(quebradas)} referência(s) quebrada(s)"])
        except sqlite3.IntegrityError as e:
            raise LoteRecusado([f"o banco recusou: {e}"]) from None
        n_depois = con.execute("SELECT coalesce(max(n), 0) FROM alteracoes").fetchone()[0]
        if simular:
            raise _Simulacao((resumo, avisos, n_antes, n_depois))
    return resumo, avisos, n_antes, n_depois


def vendedor_de_pessoa(con, pessoa):
    return con.execute("SELECT vendedor_id FROM pessoas WHERE id = ?", (pessoa,)).fetchone()[0]


def _etapa_final(leads, ints, novas, corr_ok, renomear, alterar, erros, avisos, etapas):
    """A etapa de cada lead depois do lote, pela regra de hoje (aplicar_lote.py; A2-M3): uma interação nova com mudança
    de etapa decide (a mais recente), a menos que seja anterior a uma mudança que já está na base; uma correção na última
    mudança de etapa do histórico leva o lead junto, se a etapa dele veio dela. Devolve {lead: (etapa, por quê)}."""
    def etapa_explicita(lid):
        d = alterar.get(lid)
        return d.get("etapa") if isinstance(d, dict) else None

    def ultima_mudanca(lid, com_correcoes):
        h = []
        for i, r in ints.items():
            if r["lead_id"] != lid:
                continue
            data, etapa, ident = r["data"], r["etapa_nova"], i
            if com_correcoes and i in corr_ok:
                c = corr_ok[i]
                data = c.get("data", data)
                if "etapaNova" in c:
                    etapa = c["etapaNova"] or None
                ident = renomear.get(i, i)
            if etapa:
                h.append((data, ident, etapa, i))
        return max(h) if h else None

    por_lead = {}
    for iid, d in novas.items():
        if isinstance(d, dict) and d.get("etapaNova") and ID_AMY.fullmatch(iid) and hoje._data_hora_valida(d.get("data")):
            por_lead.setdefault(d.get("leadId"), []).append((d.get("data"), iid, d["etapaNova"]))
    leads_corrigidos = {ints[i]["lead_id"] for i in corr_ok}
    depois_corr = {lid: ultima_mudanca(lid, True) for lid in leads_corrigidos | set(por_lead)}
    final = {}
    for lid, lista in por_lead.items():
        data, iid, etapa = max(lista)
        na_base = depois_corr.get(lid)
        if na_base and (na_base[0], na_base[1]) > (data, iid):
            avisos.append(f"lead {lid}: a mudança de etapa de {iid} é anterior a {na_base[1]}, que já está na base: "
                          f"a etapa do lead não muda por ela")
            continue
        explicita = etapa_explicita(lid)
        if explicita and explicita != etapa:
            erros.append(f"lead {lid}: leadsAlterar diz etapa {explicita}, mas a interação mais recente do lote ({iid}) muda para {etapa}")
        final[lid] = (etapa, f"pela interação {iid}")
    for lid in sorted(leads_corrigidos):
        if lid in final:
            continue
        antes_u, depois_u = ultima_mudanca(lid, False), depois_corr[lid]
        etapa_antes, etapa_depois = (antes_u[2] if antes_u else None), (depois_u[2] if depois_u else None)
        if etapa_antes == etapa_depois:
            continue
        nomes = etapas(leads[lid]["evento_id"])
        etapa_lead, explicita = leads[lid]["etapa"], etapa_explicita(lid)
        corrigidas = ", ".join(sorted(i for i in corr_ok if ints[i]["lead_id"] == lid))
        if antes_u and etapa_lead == etapa_antes:
            origem_corr = corr_ok.get(antes_u[3], {})
            if "etapaNova" in origem_corr and not origem_corr["etapaNova"]:
                if not explicita:
                    erros.append(f"lead {lid}: a correção de {antes_u[3]} tira a mudança de etapa de onde veio a etapa atual "
                                 f"do lead ({nomes.get(etapa_lead, etapa_lead)}). Diga a etapa certa do lead em leadsAlterar, "
                                 "no mesmo lote")
            elif depois_u:
                if explicita and explicita != etapa_depois:
                    erros.append(f"lead {lid}: leadsAlterar diz etapa {explicita}, mas a correção de {corrigidas} muda a "
                                 f"última mudança de etapa do histórico para {etapa_depois}")
                elif not explicita:
                    final[lid] = (etapa_depois, f"pela correção de {corrigidas}")
        else:
            avisos.append(f"lead {lid}: a etapa do lead ({nomes.get(etapa_lead, etapa_lead)}) não veio da última mudança de "
                          f"etapa do histórico. Com a correção de {corrigidas}, a última mudança de etapa passa a ser "
                          + (f"{nomes.get(etapa_depois, etapa_depois)} ({depois_u[1]})" if depois_u else "nenhuma")
                          + ". A etapa do lead não muda: confira")
    return final


def processar(banco, caminho_lote, aplicar=False, saida=bl.dizer):
    """Lê, confere e (se pedido) grava o lote, como o de hoje. Devolve True se gravou, False na simulação. Depois da
    gravação, nada aqui pode parar o programa (A2-C1): mostrar e salvar a prévia nunca impede o backup."""
    lote, digital = ler_lote(caminho_lote)
    por = lote.get("por") if isinstance(lote, dict) else None
    autor = f"lote ({por if isinstance(por, str) and por.strip() else '?'}; {digital[:16]})"
    con = b.conectar(banco)
    try:
        try:
            resumo, avisos, n0, n1 = conferir_e_gravar(con, lote, simular=not aplicar, autor=autor)
            gravado = True
        except _Simulacao as s:
            resumo, avisos, n0, n1 = s.args[0]
            gravado = False
    finally:
        con.close()
    n = n1 - n0
    if gravado:
        fim = ["GRAVADO numa transação só. Registro de alterações: "
               + (f"n {n0 + 1} a {n1} ({n} {'linha' if n == 1 else 'linhas'})." if n else "nenhuma linha nova (nada mudou).")]
    else:
        fim = [f"SIMULAÇÃO: as regras da base aprovaram tudo ({n} {'alteração seria registrada' if n == 1 else 'alterações seriam registradas'}). "
               "NADA foi gravado na base.", "Para gravar, rode de novo com --aplicar."]
    detalhe, alertas = ["  " + x for x in resumo], ["  AVISO: " + a for a in avisos]
    try:
        arquivo, falha = hoje._salvar_previa(banco, caminho_lote, digital, gravado, detalhe + alertas + fim), None
    except Exception as e:  # noqa: BLE001 - salvar a prévia nunca impede o resto (o backup, a mensagem final)
        arquivo, falha = None, f"{type(e).__name__}: {e}"
    saida(f"Lote {Path(caminho_lote).name} (SHA-256 {digital[:16]}…), base V2.0")
    usado, cortada = 0, False
    for i, linha in enumerate(detalhe):
        usado += len(linha) + 1
        if usado > hoje.LIMITE_TELA:
            cortada = True
            saida(f"  … a prévia continua ({len(detalhe) - i} linha(s) a mais, longa demais para a tela): está inteira no arquivo abaixo.")
            break
        saida(linha)
    for linha in alertas + fim:
        saida(linha)
    if arquivo:
        saida(("Relatório do que foi gravado: " if gravado else "Prévia completa: ") + str(arquivo))
    elif cortada:
        saida(f"ATENÇÃO: a prévia foi cortada na tela e o arquivo dela não pôde ser salvo ({falha}). "
              "Não aprove este lote sem ver a prévia inteira.")
    else:
        saida(f"ATENÇÃO: o arquivo da prévia não pôde ser salvo ({falha}). A prévia inteira está na tela, acima.")
    return gravado


def main():
    bl.saida_utf8()
    ap = argparse.ArgumentParser(description="O lote diário na base V2.0 (simulação primeiro).")
    ap.add_argument("banco")
    ap.add_argument("lote")
    ap.add_argument("--aplicar", action="store_true", help="grava de verdade (sem isto, só simula)")
    ap.add_argument("--sem-backup", action="store_true", help="não faz o backup depois de gravar (só para testes)")
    a = ap.parse_args()
    if not Path(a.banco).exists():
        sys.exit(f"PARADO: a base não existe: {a.banco}")
    try:
        gravado = processar(a.banco, a.lote, aplicar=a.aplicar)
    except LoteRecusado as e:
        bl.dizer(f"LOTE RECUSADO: {len(e.erros)} erro(s). NADA foi gravado.")
        for x in e.erros:
            bl.dizer("  - " + x)
        sys.exit(1)
    except FileNotFoundError as e:
        sys.exit(f"PARADO: {e}")
    if gravado and not a.sem_backup:
        # fatia 10.1: os três lugares, em "Backups V2.0"; numa base que não é a viva V2.0 o backup é recusado (código 2)
        import rotina_backup_v2
        if not rotina_backup_v2.executar(a.banco, saida=bl.dizer):
            bl.dizer("ATENÇÃO: o lote está gravado, mas algum backup falhou. Rode rotina_backup_v2.py de novo.")
            sys.exit(2)


if __name__ == "__main__":
    try:
        main()
    finally:
        bl.fechar_saida()
