"""Base de Leads V2.0: as funções de gravação (25/11/2026).

Todas as regras do desenho V2.0 (Desenho-v2.0-2026-11-25.md, seção 5) moram aqui, para irem junto quando o
app for para a nuvem (Release 2.1). Cada gravação é UMA transação (tudo ou nada); uma regra violada levanta
Recusado com a explicação, e nada é gravado. O esquema (schema_v2.sql) repete as regras baratas por baixo.

`quem` é sempre o id de quem grava, na Equipe: o papel dele decide o que pode (D11).
"""
import base64
import binascii
import hashlib
import json
import re
import sqlite3
import unicodedata
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import planilha_xlsx  # noqa: E402 (a mesma pasta)

ESQUEMA = Path(__file__).resolve().parent / "schema_v2.sql"


class Recusado(ValueError):
    """Uma regra recusou a gravação. A mensagem explica o motivo; nada foi gravado."""


ERROS_DE_INTEGRIDADE = (sqlite3.IntegrityError,)  # o banco recusou (chave, único, CHECK): a última barreira
try:
    import psycopg  # só o PostgreSQL (Release 2.1) precisa; a 2.0 no notebook roda sem ele
    ERROS_DE_INTEGRIDADE += (psycopg.IntegrityError,)
except ImportError:
    pass
ESQUEMA_PG = Path(__file__).resolve().parent / "schema_v2_pg.sql"


def _e_pg(destino):
    return str(destino).startswith("postgresql://")


def conectar(caminho):
    if _e_pg(caminho):
        import motor_pg  # a mesma pasta
        return motor_pg.Conexao(str(caminho))
    con = sqlite3.connect(caminho, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA busy_timeout = 10000")
    return con


@contextmanager
def escrita(con, autor):
    """Tudo ou nada. BEGIN IMMEDIATE pega a vez de escrever ANTES de conferir as regras."""
    con.isolation_level = None
    con.execute("BEGIN IMMEDIATE")
    try:
        con.execute("UPDATE contexto SET autor = ? WHERE id = 1", (autor,))
        yield con
        con.execute("UPDATE contexto SET autor = NULL WHERE id = 1")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    con.execute("COMMIT")


@contextmanager
def leitura(con):
    """Uma leitura de várias consultas vê a base num instante só (nenhuma gravação no meio)."""
    con.isolation_level = None
    con.execute("BEGIN")
    try:
        yield con
    finally:
        con.execute("ROLLBACK")  # só leu: não há nada a guardar


# Tabelas com registro de alterações, e a chave de cada linha no registro
AUDITADAS = {"equipe": "{q}.id", "eventos": "{q}.id", "evento_vendedores": "{q}.evento_id || ':' || {q}.vendedor_id",
             "etapas": "coalesce({q}.evento_id, 0) || ':' || {q}.id", "canais": "{q}.nome",
             "campos_evento": "{q}.evento_id || ':' || {q}.chave", "config": "{q}.chave",
             "pessoas": "{q}.id", "contatos": "{q}.tipo || ':' || {q}.valor", "leads": "{q}.id", "interacoes": "{q}.id"}
AUTOR_ATUAL = "coalesce((SELECT autor FROM contexto WHERE id = 1), 'desconhecido')"


def _gatilhos(con, tabela, chave):
    """Os três gatilhos de uma tabela: a linha inteira (todas as colunas) vai para o registro de alterações."""
    colunas = [r["name"] for r in con.execute(f"PRAGMA table_info({tabela})")]
    linha = lambda q: "json_object(" + ", ".join(f"'{c}', {q}.{c}" for c in colunas) + ")"  # noqa: E731
    reg = lambda q: chave.format(q=q)  # noqa: E731
    con.executescript(f"""
CREATE TRIGGER {tabela}_ins AFTER INSERT ON {tabela} BEGIN
  INSERT INTO alteracoes (tabela, registro, acao, depois, autor)
  VALUES ('{tabela}', {reg('NEW')}, 'inserir', {linha('NEW')}, {AUTOR_ATUAL}); END;
CREATE TRIGGER {tabela}_upd AFTER UPDATE ON {tabela} BEGIN
  INSERT INTO alteracoes (tabela, registro, acao, antes, depois, autor)
  VALUES ('{tabela}', {reg('NEW')}, 'alterar', {linha('OLD')}, {linha('NEW')}, {AUTOR_ATUAL}); END;
CREATE TRIGGER {tabela}_del AFTER DELETE ON {tabela} BEGIN
  INSERT INTO alteracoes (tabela, registro, acao, antes, autor)
  VALUES ('{tabela}', {reg('OLD')}, 'excluir', {linha('OLD')}, {AUTOR_ATUAL}); END;""")


def _gatilhos_pg(con, tabela, chave):
    """Os mesmos três registros no PostgreSQL. row_to_json: as colunas na ordem da tabela, sem espaços, como o
    json_object do SQLite."""
    reg = lambda q: chave.format(q=q)  # noqa: E731
    con.executescript(f"""
CREATE FUNCTION {tabela}_alteracao() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'INSERT' THEN
    INSERT INTO alteracoes (tabela, registro, acao, depois, autor)
    VALUES ('{tabela}', {reg('NEW')}, 'inserir', row_to_json(NEW)::text, {AUTOR_ATUAL});
  ELSIF TG_OP = 'UPDATE' THEN
    INSERT INTO alteracoes (tabela, registro, acao, antes, depois, autor)
    VALUES ('{tabela}', {reg('NEW')}, 'alterar', row_to_json(OLD)::text, row_to_json(NEW)::text, {AUTOR_ATUAL});
  ELSE
    INSERT INTO alteracoes (tabela, registro, acao, antes, autor)
    VALUES ('{tabela}', {reg('OLD')}, 'excluir', row_to_json(OLD)::text, {AUTOR_ATUAL});
  END IF;
  RETURN NULL;
END $$;
CREATE TRIGGER {tabela}_alteracao AFTER INSERT OR UPDATE OR DELETE ON {tabela}
  FOR EACH ROW EXECUTE FUNCTION {tabela}_alteracao();""")


def criar_esquema(con, gatilhos=True):
    """Só as tabelas, sem ninguém na Equipe. A mudança para o PostgreSQL e a cópia de todo dia (fatia 11.4) copiam as
    linhas primeiro e ligam os gatilhos depois (gatilhos=False): senão cada linha copiada iria para o registro."""
    pg = getattr(con, "motor", "sqlite") == "pg"
    con.executescript((ESQUEMA_PG if pg else ESQUEMA).read_text(encoding="utf-8"))
    if gatilhos:
        criar_gatilhos(con)


def criar_gatilhos(con):
    pg = getattr(con, "motor", "sqlite") == "pg"
    for tabela, chave in AUDITADAS.items():
        (_gatilhos_pg if pg else _gatilhos)(con, tabela, chave)


def criar(caminho, administrador, iniciais=True):
    """Cria uma base vazia com o primeiro Administrador. Devolve (conexão, id dele). iniciais=False: sem as etapas e os
    canais de partida (a troca traz os da base de hoje). Um endereço postgresql://… cria a base no PostgreSQL (2.1),
    num esquema vazio."""
    pg = _e_pg(caminho)
    if not pg:
        caminho = Path(caminho)
        if caminho.exists():
            raise FileExistsError(f"já existe: {caminho}")
    con = conectar(caminho)
    if pg:
        if con.execute("SELECT to_regclass('equipe')").fetchone()[0]:
            con.close()
            raise FileExistsError("já existe uma base neste esquema do PostgreSQL")
    criar_esquema(con)
    with escrita(con, "criação da base"):
        rid = con.execute("INSERT INTO equipe (nome, papel) VALUES (?, 'administrador') RETURNING id", (administrador,)).fetchone()[0]
        if iniciais:
            _gravar_etapas(con, None, ETAPAS_INICIAIS)
            con.executemany("INSERT INTO canais (nome, ordem) VALUES (?, ?)",
                            [(c, i) for i, c in enumerate(CANAIS_INICIAIS, 1)])
    return con, rid


CANAIS_INICIAIS = ["WhatsApp", "E-mail", "Ligação", "Presencial"]  # os de hoje; a troca (D13) traz os da base viva


# As etapas de hoje (v1.5.1), com "Curioso" chamado RUIM (Ricardo, 06/11/2026). A troca (D13) traz as da base viva.
ETAPAS_INICIAIS = [
    {"id": "nao_contatado", "nome": "Não contatado", "cor": "#8a94a3", "grupo": "base",
     "descricao": "Ainda não recebeu a mensagem de apresentação."},
    {"id": "contatado", "nome": "Contatado", "cor": "#5b8db8", "grupo": "andamento",
     "descricao": "Mensagem de apresentação enviada, ainda sem resposta."},
    {"id": "curioso", "nome": "RUIM", "cor": "#3fb0bd", "grupo": "andamento",
     "descricao": "Respondeu e pediu informações gerais, sem interesse concreto."},
    {"id": "interessado", "nome": "Interessado", "cor": "#d9a032", "grupo": "andamento",
     "descricao": "Demonstrou interesse concreto em um serviço ou produto."},
    {"id": "oportunidade", "nome": "Oportunidade", "cor": "#e07a36", "grupo": "oportunidade",
     "descricao": "Oportunidade real de negócio: pediu orçamento, reunião ou visita."},
    {"id": "proposta", "nome": "Proposta enviada", "cor": "#9a72d6", "grupo": "oportunidade",
     "descricao": "Proposta comercial enviada, aguardando decisão."},
    {"id": "fechado", "nome": "Negócio fechado", "cor": "#3aa865", "grupo": "encerrado",
     "descricao": "Contrato ou venda concluída."},
    {"id": "perdido", "nome": "Sem interesse", "cor": "#c4545b", "grupo": "encerrado",
     "descricao": "Declinou ou deixou de responder após as tentativas de retorno."},
]
# D14: as regras do app dependem destas quatro (1º contato, frio, "Pedem retorno"): ficam em todo evento
ETAPAS_FIXAS = {"nao_contatado", "contatado", "interessado", "fechado"}
GRUPO_FIXO = {"nao_contatado": "base", "contatado": "andamento", "interessado": "andamento", "fechado": "encerrado"}
CAMPOS_ETAPA = ("id", "nome", "cor", "grupo", "descricao")


def _gravar_etapas(con, evento, etapas):
    """Grava a lista de etapas do evento (ou as padrão), na ordem dada, mexendo só no que muda."""
    for ordem, e in enumerate(etapas, 1):
        con.execute("INSERT INTO etapas (evento_id, id, nome, cor, grupo, descricao, ordem) VALUES (?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT ((coalesce(evento_id, 0)), id) DO UPDATE SET nome = excluded.nome, cor = excluded.cor, "
                    "grupo = excluded.grupo, descricao = excluded.descricao, ordem = excluded.ordem "
                    "WHERE (etapas.nome, etapas.cor, etapas.grupo, etapas.descricao, etapas.ordem) IS DISTINCT FROM (excluded.nome, excluded.cor, excluded.grupo, "
                    "excluded.descricao, excluded.ordem)",
                    (evento, e["id"], e["nome"], e["cor"], e["grupo"], e.get("descricao", ""), ordem))


def etapas_do_evento(con, evento):
    """As etapas do evento, em ordem; evento None = as Etapas padrão."""
    return [{c: r[c] for c in CAMPOS_ETAPA} for r in con.execute(
        "SELECT * FROM etapas WHERE evento_id IS NOT DISTINCT FROM ? ORDER BY ordem", (evento,))]


def salvar_etapas(con, quem, evento, etapas, destino=None):
    """O Administrador salva a lista de etapas de um evento (D14). Uma etapa que sai e tem leads precisa de destino."""
    with escrita(con, _autor(con, quem)):
        _so_administrador(con, quem, "mudar as etapas")
        _evento_gravavel(con, evento)
        _salvar_etapas(con, evento, etapas, destino or {})


GRUPOS_ETAPA = ("base", "andamento", "oportunidade", "encerrado")
NOME_DO_GRUPO = {"base": "Antes do contato", "andamento": "Em andamento", "oportunidade": "Oportunidade", "encerrado": "Encerrado"}  # os da tela


def _salvar_etapas(con, evento, etapas, destino):
    """As etapas de um evento (ou as padrão), dentro de uma escrita: as quatro fixas ficam (D14); uma etapa que sai e
    tem leads leva-os para a etapa que `destino` diz."""
    if not isinstance(etapas, list) or not all(
            isinstance(e, dict) and {"id", "nome", "cor", "grupo"} <= set(e) <= set(CAMPOS_ETAPA) for e in etapas):
        raise Recusado("cada etapa tem id, nome, cor, grupo e, se quiser, descrição")
    for e in etapas:
        _texto(e["nome"], "nome da etapa", 40, vazio_ok=False)
        _texto(e.get("descricao", ""), "significado da etapa", 200)
        if not isinstance(e["id"], str) or not re.fullmatch(r"[a-z0-9_]{1,40}", e["id"]):
            raise Recusado(f"a etapa {e['nome']} precisa de um id de letras minúsculas, números e _")
        if not isinstance(e["cor"], str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", e["cor"]):
            raise Recusado(f"a cor da etapa {e['nome']} é #RRGGBB")
        if e["grupo"] not in GRUPOS_ETAPA:
            raise Recusado(f"o grupo da etapa {e['nome']} é {', '.join(GRUPOS_ETAPA)}")
    if not isinstance(destino, dict):
        raise Recusado("o destino das etapas que saem vem como etapa: etapa")
    novas = [e["id"] for e in etapas]
    if len(set(novas)) != len(novas):
        raise Recusado("há etapas repetidas")
    faltam = ETAPAS_FIXAS - set(novas)
    if faltam:
        raise Recusado(f"a etapa {', '.join(sorted(faltam))} é fixa: as regras do app dependem dela")
    for e in etapas:
        if e["id"] in ETAPAS_FIXAS and e["grupo"] != GRUPO_FIXO[e["id"]]:
            raise Recusado(f"a etapa {e['nome']} é fixa: o grupo dela fica {NOME_DO_GRUPO[GRUPO_FIXO[e['id']]]}")
    for saindo in [e["id"] for e in etapas_do_evento(con, evento)]:
        if saindo not in novas:
            _levar_os_leads(con, evento, saindo, destino.get(saindo), novas)
            con.execute("DELETE FROM etapas WHERE evento_id IS NOT DISTINCT FROM ? AND id = ?", (evento, saindo))
    _gravar_etapas(con, evento, etapas)


def _levar_os_leads(con, evento, saindo, para, novas):
    """Os leads de uma etapa que sai vão para a etapa que o Administrador escolheu; sem escolha, nada sai (D14)."""
    n = con.execute("SELECT count(*) FROM leads WHERE evento_id IS NOT DISTINCT FROM ? AND etapa = ?", (evento, saindo)).fetchone()[0]
    if n:
        if para not in novas:
            nome = con.execute("SELECT nome FROM etapas WHERE evento_id IS NOT DISTINCT FROM ? AND id = ?", (evento, saindo)).fetchone()[0]
            raise Recusado(f"a etapa {nome} tem {n} lead{'s' if n > 1 else ''}: escolha para qual etapa "
                           f"{'ele vai' if n == 1 else 'eles vão'}")
        con.execute("UPDATE leads SET etapa = ? WHERE evento_id IS NOT DISTINCT FROM ? AND etapa = ?", (para, evento, saindo))


def _etapa_existe(con, evento, etapa):
    return con.execute("SELECT 1 FROM etapas WHERE evento_id IS NOT DISTINCT FROM ? AND id = ?", (evento, etapa)).fetchone() is not None


def _membro(con, quem):
    m = con.execute("SELECT id, nome, papel, cargo FROM equipe WHERE id = ? AND ativo = 1", (quem,)).fetchone()
    if m is None:
        raise Recusado("quem grava não está na Equipe")
    return m


def _autor(con, quem):
    return f"app ({_membro(con, quem)['nome']})"


def _nome(con, membro):
    return con.execute("SELECT nome FROM equipe WHERE id = ?", (membro,)).fetchone()["nome"]


def _so_administrador(con, quem, o_que):
    if _membro(con, quem)["papel"] != "administrador":
        raise Recusado(f"só um Administrador pode {o_que}")


def _pode_escrever(con, quem):
    if _membro(con, quem)["papel"] == "leitura":
        raise Recusado("Somente leitura não grava nada")


def _email_da_equipe(con, email, membro=None):
    """2.1 (maquete 19.5): o e-mail da empresa de uma pessoa da Equipe, minúsculo e sem espaços; vazio tira o e-mail.
    Um e-mail é de uma pessoa só."""
    email = _texto(email or "", "e-mail", 200).strip().lower()
    if not email:
        return None
    if not _email_valido(email):
        raise Recusado(f"{email} não é um e-mail")
    r = con.execute("SELECT nome FROM equipe WHERE email = ? AND id IS DISTINCT FROM ?", (email, membro)).fetchone()
    if r is not None:
        raise Recusado(f"o e-mail {email} já está na Equipe, com {r['nome']}")
    return email


def adicionar_membro(con, quem, nome, papel, email=None):
    with escrita(con, _autor(con, quem)):
        _so_administrador(con, quem, "mudar a Equipe")
        return con.execute("INSERT INTO equipe (nome, papel, email) VALUES (?, ?, ?) RETURNING id",
                           (_texto(nome, "nome", 80, vazio_ok=False), papel, _email_da_equipe(con, email))).fetchone()[0]


def _membro_com_acesso(con, membro):
    return con.execute("SELECT * FROM equipe WHERE id = ?", (membro,)).fetchone()


def registrar_acesso(con, quem):
    """Maquete 20.2: o dia do último acesso de cada pessoa (\"Ativo · entrou hoje\"; \"Ainda não entrou\" sem ele).
    Grava só uma vez por dia: os outros pedidos do dia não escrevem nada."""
    hoje = datetime.now(FUSO_BRASILIA).strftime("%Y-%m-%d")
    if _membro_com_acesso(con, quem)["ultimo_acesso"] == hoje:
        return
    with escrita(con, _autor(con, quem)):
        con.execute("UPDATE equipe SET ultimo_acesso = ? WHERE id = ? AND ultimo_acesso IS DISTINCT FROM ?", (hoje, quem, hoje))


def membro_pelo_email(con, email):
    """2.1, a segunda trava (E2): quem entrou com a conta da empresa só abre o app se o e-mail está na Equipe, ativo.
    Sair da equipe fecha o acesso no próximo clique."""
    email = (email or "").strip().lower()
    r = con.execute("SELECT id FROM equipe WHERE email = ? AND ativo = 1", (email,)).fetchone() if email else None
    if r is None:
        raise Recusado(f"o e-mail {email or '(nenhum)'} não está na Equipe do app")
    return r["id"]


def criar_evento(con, quem, nome, tipo, ano, vendedores):
    with escrita(con, _autor(con, quem)):
        _so_administrador(con, quem, "criar um evento")
        return _criar_evento(con, nome, tipo, ano, vendedores)


def _criar_evento(con, nome, tipo, ano, vendedores):
    if not isinstance(vendedores, list) or not vendedores or not all(_id(v) for v in vendedores):
        raise Recusado("escolha os vendedores do evento (pelo menos um, da Equipe)")
    for v in vendedores:
        _vendedor_valido(con, v)
    if con.execute("SELECT 1 FROM eventos WHERE nome = ?", (nome,)).fetchone():
        raise Recusado(f"já existe um evento chamado {nome}")
    eid = con.execute("INSERT INTO eventos (nome, tipo, ano) VALUES (?, ?, ?) RETURNING id",
                      (_texto(nome, "nome do evento", 80, vazio_ok=False), tipo, ano)).fetchone()[0]
    con.executemany("INSERT INTO evento_vendedores (evento_id, vendedor_id) VALUES (?, ?)", [(eid, v) for v in vendedores])
    _gravar_etapas(con, eid, etapas_do_evento(con, None))  # D14: começa das Etapas padrão
    return eid


def _digitos(telefone):
    return re.sub(r"[^0-9]", "", telefone or "")


# O DDI pelo país escrito na planilha (Ricardo, 26/11/2026: "We would usually have a column with the country written
# down"): os dez países do formulário "Novo lead", em português, espanhol ou inglês, comparados sem acento. Com o maior
# número nacional de cada um, para reconhecer um número que já traz o DDI sem o "+" (5534999991234).
DDI_DO_PAIS = {"brasil": "55", "brazil": "55", "colombia": "57", "bolivia": "591", "equador": "593", "ecuador": "593",
               "paraguai": "595", "paraguay": "595", "peru": "51", "argentina": "54", "uruguai": "598", "uruguay": "598",
               "mexico": "52", "etiopia": "251", "ethiopia": "251"}
NACIONAL_MAX = {"55": 11, "57": 10, "591": 8, "593": 9, "595": 9, "51": 9, "54": 10, "598": 8, "52": 10, "251": 9}


def _chave_telefone(campos):
    """O telefone como se compara (V2-M3 da Auditoria 21): DDI e número, só dígitos. O DDI vem do próprio telefone
    ("+"), da coluna DDI ou do país, nessa ordem; sem nenhum dos três o número não é de ninguém (Ricardo, 26/11/2026:
    "Invalid lead, we cannot be trying to guess that much"). Um zero na frente do número nacional sai, também logo
    depois do DDI (+593 099..., como o formulário e a importação o escrevem); o "00" internacional antes do DDI vale o
    "+" (a reverificação da auditoria); e um dígito de largura cheia vira o comum (N5)."""
    t = unicodedata.normalize("NFKC", campos.get("telefone") or "").strip()
    d = _digitos(t)
    if not t.startswith("+") and d.startswith("00") and _ddi_no_inicio(d[2:]):
        t, d = "+", d[2:]
    if t.startswith("+") or not d:
        ddi = _ddi_no_inicio(d)
        return ddi + d[len(ddi):].lstrip("0") if ddi else d  # um DDI que a regra não conhece fica como está
    ddi = _digitos(campos.get("ddi")).lstrip("0") or DDI_DO_PAIS.get(_normal(campos.get("pais")), "")
    if not ddi:
        return ""
    if d.startswith(ddi) and len(d) > NACIONAL_MAX.get(ddi, 10):
        d = d[len(ddi):]  # já traz o DDI, sem o "+"
    return ddi + d.lstrip("0")


def _ddi_no_inicio(digitos):
    """O DDI conhecido com que o número começa, ou "". Os DDIs não são prefixo um do outro, então há no máximo um."""
    return next((ddi for ddi in NACIONAL_MAX if digitos.startswith(ddi)), "")


def _pessoa_do_contato(con, tipo, valor):
    r = con.execute("SELECT pessoa_id FROM contatos WHERE tipo = ? AND valor = ?", (tipo, valor)).fetchone()
    return r["pessoa_id"] if r else None


def _novo_id_lead(con):
    """O próximo L000, que nunca foi usado: nem por um lead que existe, nem por um que foi apagado."""
    r = con.execute("UPDATE sequencias SET ultimo = ultimo + 1 WHERE nome = 'lead' RETURNING ultimo").fetchone()
    if r is None:  # a primeira vez nesta base: começa depois de todo L que o registro de alterações já viu
        n = max((int(m[1]) for (reg,) in con.execute("SELECT DISTINCT registro FROM alteracoes WHERE tabela = 'leads' "
                                                     "AND registro LIKE 'L%'") if (m := re.match(r"L(\d+)", reg))), default=0)
        r = ((n or 0) + 1,)
        con.execute("INSERT INTO sequencias (nome, ultimo) VALUES ('lead', ?)", r)
    return f"L{r[0]:03d}"


def _contatos(campos):
    """Os contatos que identificam a pessoa, no formato de comparação: telefone com o DDI, só dígitos (_chave_telefone),
    e-mail minúsculo. Só um telefone de verdade e um e-mail de verdade: "+591 00000000", "000" ou "-" não são de ninguém
    (a revisão da fatia 8)."""
    c = {"telefone": _chave_telefone(campos), "email": (campos.get("email") or "").strip().lower()}
    return {t: v for t, v in c.items() if (_telefone_valido(v) if t == "telefone" else _email_valido(v))}


def _email_valido(email):
    return re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", email) is not None


def _pessoa_dos_contatos(con, contatos):
    achadas = {_pessoa_do_contato(con, t, v) for t, v in contatos.items()} - {None}
    if len(achadas) > 1:
        raise Recusado("o telefone e o e-mail são de duas pessoas diferentes na base. Confira os dois antes de gravar")
    return achadas.pop() if achadas else None


def _vendedor_de_pessoa_nova(con, quem, evento, vendedor):
    """Uma pessoa nova: o Vendedor a cadastra para si; o Administrador escolhe entre os vendedores do evento."""
    if _membro(con, quem)["papel"] == "vendedor":
        if vendedor not in (None, quem):
            raise Recusado("um Vendedor cadastra pessoas novas só para si")
        vendedor = quem
    if vendedor is None:
        raise Recusado("escolha o vendedor responsável")
    _vendedor_valido(con, vendedor)
    if evento is not None and con.execute("SELECT 1 FROM evento_vendedores WHERE evento_id = ? AND vendedor_id = ?",
                                          (evento, vendedor)).fetchone() is None:
        raise Recusado("o vendedor responsável precisa estar entre os vendedores deste evento")
    return vendedor


# Os campos da base que um lead à mão pode trazer, e o tamanho máximo de cada um
CAMPOS_LEAD = {"nome": 200, "telefone": 40, "ddi": 8, "pais": 60, "empresa": 200, "tipo": 60, "email": 200,
               "observacoes": 4000, "proxima_acao": 400, "proxima_acao_data": 10, "como_chegou": 400}


def _conferir_campos(campos):
    if not isinstance(campos, dict):
        raise Recusado("os campos do lead vêm como nome e valor")
    for c, v in campos.items():
        _texto(v, c, CAMPOS_LEAD.get(c, 400))
    if campos.get("proxima_acao_data"):
        _data_valida(campos["proxima_acao_data"], "data da próxima ação")
    return campos


def _data_valida(valor, nome):
    """Uma data AAAA-MM-DD que existe no calendário."""
    try:
        datetime.strptime(valor, "%Y-%m-%d")
    except (TypeError, ValueError):
        raise Recusado(f"{nome}: use a data AAAA-MM-DD") from None
    return valor


def _ja_no_evento(con, pessoa, evento):
    """D18: num evento, a pessoa é um lead só. Um lead pessoal não repete uma pessoa que já está num evento aberto
    (não arquivado) nem nos leads pessoais (textos aprovados: "Abra o lead que já existe")."""
    if evento is not None:
        r = con.execute("SELECT id, nome FROM leads WHERE evento_id = ? AND pessoa_id = ?", (evento, pessoa)).fetchone()
        if r is not None:
            raise Recusado(f"esta pessoa já é um lead deste evento: {r['nome'] or r['id']}. Abra o lead que já existe")
        return
    r = con.execute("SELECT e.nome FROM leads l JOIN eventos e ON e.id = l.evento_id WHERE l.pessoa_id = ? AND e.arquivado = 0 "
                    "ORDER BY e.ano DESC, e.id DESC", (pessoa,)).fetchone()
    if r is not None:
        raise Recusado(f"esta pessoa já está em {r['nome']}. Abra o lead que já existe")
    if con.execute("SELECT 1 FROM leads WHERE evento_id IS NULL AND pessoa_id = ?", (pessoa,)).fetchone():
        raise Recusado("esta pessoa já está nos leads pessoais. Abra o lead que já existe")


def _separar_campos(con, evento, campos):
    """Os campos da base vão para as colunas; os do evento (Q7), conferidos pelo tipo, para extras."""
    base = {c: v for c, v in campos.items() if c in CAMPOS_LEAD}
    proprios = {c: v for c, v in campos.items() if c not in CAMPOS_LEAD}
    definidos = {r["chave"]: r for r in con.execute("SELECT * FROM campos_evento WHERE evento_id IS NOT DISTINCT FROM ?", (evento,))}
    for c, v in proprios.items():
        d = definidos.get(c)
        if d is None:
            raise Recusado(f"o campo {c} não existe neste evento")
        if not v.strip():
            continue
        if d["tipo"] == "Número" and not re.fullmatch(r"\d+([.,]\d+)?", v.strip()):
            raise Recusado(f"{d['rotulo']}: precisa ser um número")
        if d["tipo"] == "Data":
            try:
                datetime.strptime(v, "%Y-%m-%d")
            except ValueError:
                raise Recusado(f"{d['rotulo']}: use a data AAAA-MM-DD") from None
        if d["tipo"] == "Lista" and v not in json.loads(d["opcoes"]):
            raise Recusado(f"{d['rotulo']}: escolha uma das opções da lista")
    return base, proprios


def _evento_gravavel(con, evento):
    """D2: um evento arquivado é somente leitura até ser restaurado."""
    if evento is None:
        return None
    r = con.execute("SELECT * FROM eventos WHERE id = ?", (evento,)).fetchone()
    if r is None:
        raise Recusado("o evento não existe")
    if r["arquivado"]:
        raise Recusado("este evento está arquivado: somente leitura. Restaure-o para gravar")
    return r


def novo_lead(con, quem, evento, campos, vendedor=None, etapa="nao_contatado", entrada=None):
    """Um lead à mão, num evento ou pessoal (evento None). Uma pessoa já conhecida (pelo telefone ou pelo e-mail)
    traz o vendedor dela (D8); se ele saiu da equipe, a pessoa vai para o vendedor escolhido (textos aprovados). Um
    lead pessoal é sempre de quem o cadastra (D5). etapa: a etapa inicial; entrada: a data do primeiro contato do lead
    (AAAA-MM-DD; sem ela, hoje)."""
    contatos = _contatos(_conferir_campos(campos))
    _texto(etapa, "etapa", 40, vazio_ok=False)
    if entrada is not None:
        _data_valida(entrada, "data do primeiro contato do lead")
        if entrada > datetime.now(FUSO_BRASILIA).strftime("%Y-%m-%d"):
            raise Recusado("data do primeiro contato do lead: não pode estar no futuro")
    with escrita(con, _autor(con, quem)):
        _pode_escrever(con, quem)
        _evento_gravavel(con, evento)
        if not _etapa_existe(con, evento, etapa):
            raise Recusado(f"a etapa {etapa} não existe neste evento")
        campos, proprios = _separar_campos(con, evento, campos)
        if evento is None and vendedor not in (None, quem):
            raise Recusado("um lead pessoal é de quem o cadastra")
        if evento is not None and _membro(con, quem)["papel"] == "vendedor" and con.execute(
                "SELECT 1 FROM evento_vendedores WHERE evento_id = ? AND vendedor_id = ?", (evento, quem)).fetchone() is None:
            raise Recusado("um Vendedor cadastra leads só nos eventos em que está entre os vendedores deste evento")
        pessoa = _pessoa_dos_contatos(con, contatos)
        if pessoa is not None:
            dono = con.execute("SELECT p.vendedor_id, e.ativo FROM pessoas p JOIN equipe e ON e.id = p.vendedor_id "
                               "WHERE p.id = ?", (pessoa,)).fetchone()
            if not dono["ativo"]:  # o vendedor dela saiu da equipe: um vendedor disponível, como na importação (passo 4)
                novo = quem if evento is None else _vendedor_de_pessoa_nova(con, quem, evento, vendedor)
                con.execute("UPDATE pessoas SET vendedor_id = ? WHERE id = ?", (novo, pessoa))
            else:
                dono = dono["vendedor_id"]
                if vendedor is not None and vendedor != dono:
                    raise Recusado(f"esta pessoa já tem vendedor: {_nome(con, dono)}. Só um Administrador passa a pessoa "
                                   "para outro vendedor (Passar para)")
                if dono != quem and (evento is None or _membro(con, quem)["papel"] != "administrador"):
                    raise Recusado(f"esta pessoa já tem vendedor: {_nome(con, dono)}. Só {_nome(con, dono)} cadastra leads "
                                   "dela; para mudar, fale com um Administrador")
            _ja_no_evento(con, pessoa, evento)
        else:
            vendedor = quem if evento is None else _vendedor_de_pessoa_nova(con, quem, evento, vendedor)
            pessoa = con.execute("INSERT INTO pessoas (vendedor_id) VALUES (?) RETURNING id", (vendedor,)).fetchone()[0]
        con.executemany("INSERT INTO contatos (pessoa_id, tipo, valor) VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                        [(pessoa, t, v) for t, v in contatos.items()])
        lid = _novo_id_lead(con)
        if entrada is not None:
            campos["entrada"] = entrada
        colunas = ["id", "evento_id", "pessoa_id", "etapa", "extras", *campos]
        con.execute(f"INSERT INTO leads ({', '.join(colunas)}) VALUES ({', '.join('?' * len(colunas))})",
                    (lid, evento, pessoa, etapa, json.dumps(proprios, ensure_ascii=False), *campos.values()))
        return lid


def campos_do_lead(con, lead):
    """Os valores dos campos próprios do evento (Q7)."""
    return json.loads(_lead(con, lead)["extras"])


TIPOS_CAMPO = {"Texto", "Número", "Data", "Lista"}


def salvar_campos_evento(con, quem, evento, campos):
    """O Administrador define os campos próprios de um evento (Q7), na ordem dada."""
    with escrita(con, _autor(con, quem)):
        _so_administrador(con, quem, "mudar os campos do evento")
        _evento_gravavel(con, evento)
        _gravar_campos(con, evento, campos)


def _gravar_campos(con, evento, campos):
    """Grava os campos próprios do evento, na ordem dada, dentro de uma escrita (Q7)."""
    if not isinstance(campos, list):
        raise Recusado("os campos do evento vêm numa lista")
    chaves = []
    for ordem, c in enumerate(campos, 1):
        if not isinstance(c, dict) or not {"chave", "rotulo", "tipo"} <= set(c) <= {"chave", "rotulo", "tipo", "opcoes"}:
            raise Recusado("cada campo tem chave, rótulo, tipo e, numa lista, as opções")
        if c["chave"] in CAMPOS_LEAD or not re.fullmatch(r"[a-z0-9][a-z0-9_]{0,39}", str(c["chave"])):
            raise Recusado(f"a chave {c['chave']} não serve: use letras minúsculas, números e _, e não um campo da base")
        if c["tipo"] not in TIPOS_CAMPO:
            raise Recusado(f"o tipo de um campo é {', '.join(sorted(TIPOS_CAMPO))}")
        opcoes = c.get("opcoes", [])
        if not isinstance(opcoes, list) or not all(isinstance(o, str) and o.strip() for o in opcoes) or \
                (c["tipo"] == "Lista") != bool(opcoes):
            raise Recusado("só um campo do tipo Lista tem opções, e ele precisa delas")
        con.execute("INSERT INTO campos_evento (evento_id, chave, rotulo, tipo, opcoes, ordem) VALUES (?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT (evento_id, chave) DO UPDATE SET rotulo = excluded.rotulo, tipo = excluded.tipo, "
                    "opcoes = excluded.opcoes, ordem = excluded.ordem WHERE (campos_evento.rotulo, campos_evento.tipo, campos_evento.opcoes, campos_evento.ordem) IS DISTINCT FROM "
                    "(excluded.rotulo, excluded.tipo, excluded.opcoes, excluded.ordem)",
                    (evento, c["chave"], _texto(c["rotulo"], "rótulo", 80, vazio_ok=False), c["tipo"],
                     json.dumps(opcoes, ensure_ascii=False), ordem))
        chaves.append(c["chave"])
    con.execute(f"DELETE FROM campos_evento WHERE evento_id = ?"
                + (f" AND chave NOT IN ({', '.join('?' * len(chaves))})" if chaves else ""), (evento, *chaves))


DINHEIRO = ("investimento", "impressoes", "cliques", "receita")


def salvar_dinheiro(con, quem, evento, valores):
    """D6: investimento, impressões e cliques só num tráfego pago; o valor dos negócios em qualquer evento."""
    with escrita(con, _autor(con, quem)):
        _so_administrador(con, quem, "mudar o dinheiro do evento")
        ev = _evento_gravavel(con, evento)
        _conferir_dinheiro(ev["tipo"], valores)
        for k, v in valores.items():
            con.execute(f"UPDATE eventos SET {k} = ? WHERE id = ? AND {k} IS DISTINCT FROM ?", (v, evento, v))


def _conferir_dinheiro(tipo, valores):
    """D6: investimento, impressões e cliques só num tráfego pago; o valor dos negócios em qualquer evento."""
    if not isinstance(valores, dict) or set(valores) - set(DINHEIRO):
        raise Recusado(f"os valores são {', '.join(DINHEIRO)}")
    for k, v in valores.items():
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 1e12):
            raise Recusado(f"{k}: precisa ser um número, zero ou mais")
        if k in ("impressoes", "cliques") and v is not None and v != int(v):
            raise Recusado(f"{k}: precisa ser um número inteiro")
    if tipo != "Tráfego pago" and any(valores.get(k) is not None for k in ("investimento", "impressoes", "cliques")):
        raise Recusado("um evento orgânico não tem investimento, impressões nem cliques: só o valor dos negócios (D6)")


TIPOS_EVENTO = ("Feira", "Tráfego pago", "Lista de prospects", "Outro")


def _dia(valor, nome):
    """Uma data do evento: vazia, ou AAAA-MM-DD que existe, de 2000 a 2100 (o ano do evento segue o início)."""
    if valor in (None, ""):
        return ""
    if not isinstance(valor, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", valor) or not "2000" <= valor[:4] <= "2100":
        raise Recusado(f"{nome}: use a data AAAA-MM-DD, de 2000 a 2100")
    return _data_valida(valor, nome)


def _id(v):
    return isinstance(v, int) and not isinstance(v, bool)


def configurar_evento(con, quem, evento, nome, tipo, situacao, local, inicio, fim, vendedores, passar, etapas, destino,
                      campos, dinheiro):
    """A tela "Configurações do evento" (a página 1 dele) numa gravação só: tudo ou nada. `dinheiro` são os valores da
    tela; um valor que ela não manda fica vazio. `passar`: {vendedor que sai: um dos que ficam}, para as pessoas que
    quem sai tem neste evento (D8: a pessoa passa inteira, com os leads dela em todo lugar)."""
    with escrita(con, _autor(con, quem)):
        _so_administrador(con, quem, "mudar as configurações do evento")
        atual = _evento_gravavel(con, evento)
        nome = _texto(nome, "nome do evento", 80, vazio_ok=False).strip()
        if con.execute("SELECT 1 FROM eventos WHERE nome = ? AND id != ?", (nome, evento)).fetchone():
            raise Recusado(f"já existe um evento chamado {nome}")
        if tipo not in TIPOS_EVENTO:
            raise Recusado(f"o tipo é {', '.join(TIPOS_EVENTO)}")
        if situacao not in ("Ativo", "Encerrado"):
            raise Recusado("a situação é Ativo ou Encerrado")
        local = _texto(local, "local", 120).strip()
        inicio, fim = _dia(inicio, "início"), _dia(fim, "fim")
        if inicio and fim and fim < inicio:
            raise Recusado("o fim do evento vem antes do início")
        _conferir_dinheiro(tipo, dinheiro)
        colunas = ("nome", "tipo", "ano", "situacao", "local", "inicio", "fim") + DINHEIRO
        novo = (nome, tipo, int(inicio[:4]) if inicio else atual["ano"], situacao, local, inicio, fim,
                *(dinheiro.get(k) for k in DINHEIRO))
        con.execute(f"UPDATE eventos SET {', '.join(c + ' = ?' for c in colunas)} WHERE id = ? "
                    f"AND ({', '.join(colunas)}) IS DISTINCT FROM ({', '.join('?' * len(colunas))})", (*novo, evento, *novo))
        _vendedores_do_evento(con, evento, vendedores, passar)
        _salvar_etapas(con, evento, etapas, destino)
        _gravar_campos(con, evento, campos)


def _vendedores_do_evento(con, evento, vendedores, passar):
    """Os vendedores do evento vêm da Equipe (pelo menos um). Quem sai do evento deixa as pessoas que tem nele com quem
    `passar` diz; nenhum lead do evento fica sem vendedor."""
    if (not isinstance(vendedores, list) or not vendedores or not all(_id(v) for v in vendedores)
            or len(set(vendedores)) != len(vendedores)):
        raise Recusado("o evento precisa de pelo menos um vendedor da Equipe, sem repetir")
    for v in vendedores:
        _vendedor_valido(con, v)
    if not isinstance(passar, dict):
        raise Recusado("para quem passam os leads vem como vendedor: vendedor")
    for (saindo,) in con.execute("SELECT vendedor_id FROM evento_vendedores WHERE evento_id = ?", (evento,)).fetchall():
        if saindo in vendedores:
            continue
        pessoas = [r[0] for r in con.execute(
            "SELECT DISTINCT l.pessoa_id FROM leads l JOIN pessoas p ON p.id = l.pessoa_id "
            "WHERE l.evento_id = ? AND p.vendedor_id = ?", (evento, saindo))]
        if pessoas:
            para = passar.get(str(saindo))
            if not _id(para) or para not in vendedores:
                n = con.execute("SELECT count(*) FROM leads l JOIN pessoas p ON p.id = l.pessoa_id "
                                "WHERE l.evento_id = ? AND p.vendedor_id = ?", (evento, saindo)).fetchone()[0]
                raise Recusado(f"{_nome(con, saindo)} tem {n} lead{'s' if n > 1 else ''} neste evento: escolha para qual "
                               "dos vendedores que ficam eles passam")
            con.executemany("UPDATE pessoas SET vendedor_id = ? WHERE id = ?", [(para, x) for x in pessoas])
        con.execute("DELETE FROM evento_vendedores WHERE evento_id = ? AND vendedor_id = ?", (evento, saindo))
    con.executemany("INSERT INTO evento_vendedores (evento_id, vendedor_id) VALUES (?, ?) ON CONFLICT DO NOTHING",
                    [(evento, v) for v in vendedores])


def salvar_padroes(con, quem, etapas, destino, prazos, canais):
    """A tela "Etapas padrão, prazos e canais" numa gravação só (as Configurações de hoje). D14: os eventos novos e os
    leads pessoais usam as etapas padrão; os eventos que já existem ficam com as suas. Um canal com contatos fica."""
    with escrita(con, _autor(con, quem)):
        _so_administrador(con, quem, "mudar as Configurações")
        _salvar_etapas(con, None, etapas, destino)
        if (not isinstance(prazos, dict) or set(prazos) != {"atencaoDias", "atrasoDias"}
                or not all(_id(v) and 1 <= v <= 365 for v in prazos.values())
                or prazos["atencaoDias"] >= prazos["atrasoDias"]):
            raise Recusado("os prazos são dias inteiros de 1 a 365, e o de atenção é menor que o de atraso")
        valor = json.dumps({"atencaoDias": prazos["atencaoDias"], "atrasoDias": prazos["atrasoDias"]})
        con.execute("INSERT INTO config (chave, valor) VALUES ('prazos', ?) ON CONFLICT (chave) DO UPDATE "
                    "SET valor = excluded.valor WHERE config.valor IS DISTINCT FROM excluded.valor", (valor,))
        if not isinstance(canais, list) or not canais or not all(isinstance(c, str) and c.strip() for c in canais):
            raise Recusado("os canais vêm numa lista, sem canal vazio")
        canais = [_texto(c, "canal", 40).strip() for c in canais]
        if len(set(canais)) != len(canais):
            raise Recusado("há canais repetidos")
        for (c,) in con.execute("SELECT nome FROM canais").fetchall():
            if c not in canais:
                n = con.execute("SELECT count(*) FROM interacoes WHERE canal = ?", (c,)).fetchone()[0]
                if n:
                    raise Recusado(f"o canal {c} tem {n} contato{'s' if n > 1 else ''} registrado{'s' if n > 1 else ''}: fica")
                con.execute("DELETE FROM canais WHERE nome = ?", (c,))
        for ordem, c in enumerate(canais, 1):
            con.execute("INSERT INTO canais (nome, ordem) VALUES (?, ?) ON CONFLICT (nome) DO UPDATE "
                        "SET ordem = excluded.ordem WHERE canais.ordem IS DISTINCT FROM excluded.ordem", (c, ordem))


PAPEIS = ("administrador", "vendedor", "leitura")


def salvar_equipe(con, quem, papeis, cargos=None, emails=None):
    """O acesso e o cargo de cada pessoa da Equipe (D11; maquete 19.1), numa gravação só: {id: acesso} e {id: cargo}.
    Sempre um Administrador; quem ainda é vendedor (de uma pessoa ou de um evento) não vira Somente leitura."""
    with escrita(con, _autor(con, quem)):
        _so_administrador(con, quem, "mudar a Equipe")
        if not isinstance(papeis, dict) or not isinstance(cargos or {}, dict) or not isinstance(emails or {}, dict):
            raise Recusado("o acesso vem como pessoa: acesso")
        for chave, email in (emails or {}).items():  # 2.1 (maquete 19.5): o e-mail da empresa
            if not re.fullmatch(r"[0-9]{1,9}", str(chave)) or con.execute(
                    "SELECT 1 FROM equipe WHERE id = ? AND ativo = 1", (int(chave),)).fetchone() is None:
                raise Recusado("esta pessoa não está na Equipe")
            con.execute("UPDATE equipe SET email = ? WHERE id = ?", (_email_da_equipe(con, email, int(chave)), int(chave)))
        for chave, cargo in (cargos or {}).items():
            if not re.fullmatch(r"[0-9]{1,9}", str(chave)) or con.execute(
                    "SELECT 1 FROM equipe WHERE id = ? AND ativo = 1", (int(chave),)).fetchone() is None:
                raise Recusado("esta pessoa não está na Equipe")
            con.execute("UPDATE equipe SET cargo = ? WHERE id = ?", (_texto(cargo, "cargo", 80).strip(), int(chave)))
        for chave, papel in papeis.items():
            if not re.fullmatch(r"[0-9]{1,9}", str(chave)) or papel not in PAPEIS:
                raise Recusado(f"o acesso é {', '.join(PAPEIS)}")
            membro = int(chave)
            m = con.execute("SELECT nome FROM equipe WHERE id = ? AND ativo = 1", (membro,)).fetchone()
            if m is None:
                raise Recusado("esta pessoa não está na Equipe")
            if membro == quem and papel != "administrador":  # V2-m5: sem ele, o servidor não abre mais a base
                raise Recusado("você não tira o seu próprio acesso de Administrador")
            if papel == "leitura":
                n = con.execute("SELECT count(*) FROM pessoas WHERE vendedor_id = ?", (membro,)).fetchone()[0]
                ev = con.execute("SELECT count(*) FROM evento_vendedores WHERE vendedor_id = ?", (membro,)).fetchone()[0]
                if n or ev:
                    raise Recusado(f"{m['nome']} ainda é vendedor ({n} pessoa{'s' if n != 1 else ''}, {ev} evento"
                                   f"{'s' if ev != 1 else ''}): passe as pessoas e tire dos eventos antes de mudar para "
                                   "Somente leitura")
            con.execute("UPDATE equipe SET papel = ? WHERE id = ? AND papel IS DISTINCT FROM ?", (papel, membro, papel))
        # Sempre um Administrador: quem grava é um e não tira o próprio acesso (V2-m5), então a Equipe nunca fica sem


def dinheiro_do_evento(con, evento):
    r = con.execute(f"SELECT {', '.join(DINHEIRO)} FROM eventos WHERE id = ?", (evento,)).fetchone()
    return dict(r)


def _mudar_evento(con, quem, evento, coluna, valor, o_que, so_aberto=False):
    with escrita(con, _autor(con, quem)):
        _so_administrador(con, quem, o_que)
        if con.execute("SELECT 1 FROM eventos WHERE id = ?", (evento,)).fetchone() is None:
            raise Recusado("o evento não existe")
        if so_aberto:
            _evento_gravavel(con, evento)
        con.execute(f"UPDATE eventos SET {coluna} = ? WHERE id = ? AND {coluna} IS DISTINCT FROM ?", (valor, evento, valor))


def arquivar_evento(con, quem, evento):
    _mudar_evento(con, quem, evento, "arquivado", 1, "arquivar um evento")


def restaurar_evento(con, quem, evento):
    _mudar_evento(con, quem, evento, "arquivado", 0, "restaurar um evento")


def mudar_situacao(con, quem, evento, situacao):
    if situacao not in ("Ativo", "Encerrado"):
        raise Recusado("a situação é Ativo ou Encerrado")
    _mudar_evento(con, quem, evento, "situacao", situacao, "mudar a situação de um evento", so_aberto=True)


def leads_pessoais(con, quem):
    """D5, D7: o Administrador vê os de todos; o Vendedor, só os seus; Somente leitura, nenhum (só os totais)."""
    papel = _membro(con, quem)["papel"]
    if papel == "leitura":
        return []
    return [r["id"] for r in con.execute(
        "SELECT l.id FROM leads l JOIN pessoas p ON p.id = l.pessoa_id WHERE l.evento_id IS NULL "
        "AND (? = 'administrador' OR p.vendedor_id = ?) ORDER BY l.id", (papel, quem))]


def levar_para_evento(con, quem, lead, evento):
    """Leva um lead pessoal, com todo o histórico, para um evento orgânico aberto onde o vendedor dele trabalha.
    Nunca para um tráfego pago, e sem volta (desenho, seção 5). Leva o vendedor do lead ou um Administrador (o painel
    aprovado, "Levar para um evento"); o vendedor continua o mesmo."""
    with escrita(con, _autor(con, quem)):
        r = _lead(con, lead)
        if r["evento_id"] is not None:
            raise Recusado("só leads pessoais vão para um evento: um lead de evento fica no evento dele")
        if _membro(con, quem)["papel"] != "administrador":
            _so_o_vendedor(con, quem, lead)
        dono = vendedor_do_lead(con, lead)
        ev = _evento_gravavel(con, evento)
        if ev is None:
            raise Recusado("o evento não existe")
        if ev["situacao"] != "Ativo":
            raise Recusado("um lead pessoal só vai para um evento Ativo")
        if ev["tipo"] == "Tráfego pago":
            raise Recusado("um lead pessoal nunca vai para um tráfego pago")
        if con.execute("SELECT 1 FROM evento_vendedores WHERE evento_id = ? AND vendedor_id = ?",
                       (evento, dono)).fetchone() is None:
            raise Recusado("o vendedor do lead precisa estar entre os vendedores deste evento")
        if con.execute("SELECT 1 FROM leads WHERE evento_id = ? AND pessoa_id = ?", (evento, r["pessoa_id"])).fetchone():
            raise Recusado("esta pessoa já é um lead deste evento")
        if not _etapa_existe(con, evento, r["etapa"]):
            raise Recusado(f"o evento não tem a etapa {r['etapa']}: mude a etapa do lead antes de levá-lo")
        con.execute("UPDATE leads SET evento_id = ? WHERE id = ?", (evento, lead))


def _lead(con, lead):
    r = con.execute("SELECT * FROM leads WHERE id = ?", (lead,)).fetchone()
    if r is None:
        raise Recusado(f"o lead {lead} não existe na base")
    return r


def _so_o_vendedor(con, quem, lead):
    """O cadeado (D8, D11): só o vendedor da pessoa grava nos leads dela, nem o Administrador."""
    if _lead(con, lead)["pessoa_id"] is None:
        raise Recusado("este lead está Para conferir: ninguém registra contato até um Administrador decidir se é a "
                       "mesma pessoa ou outra")
    dono = vendedor_do_lead(con, lead)
    if dono != quem:
        raise Recusado(f"este lead é de {_nome(con, dono)}: só o vendedor dele registra contatos e muda a etapa. "
                       "Para mudar o vendedor, um Administrador passa a pessoa (Passar para)")


FUSO_BRASILIA = timezone(timedelta(hours=-3))  # sem horário de verão desde 2019, como o esquema
ID_MANUAL = re.compile(r"man-[A-Za-z0-9_-]{1,96}")  # o app só grava registros manuais; os do lote diário (wa-, lig-) não
CAMPOS_CONTATO = {"id", "data", "canal", "direcao", "resumo"}


def _texto(valor, nome, maximo, vazio_ok=True):
    if not isinstance(valor, str):
        raise Recusado(f"{nome}: precisa ser texto")
    if len(valor) > maximo:
        raise Recusado(f"{nome}: passa de {maximo} caracteres")
    if not vazio_ok and not valor.strip():
        raise Recusado(f"{nome}: não pode ficar vazio")
    return valor


def _data_hora(valor):
    if not isinstance(valor, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}", valor):
        raise Recusado("data: use o formato AAAA-MM-DDTHH:MM")
    try:
        datetime.strptime(valor, "%Y-%m-%dT%H:%M")
    except ValueError:
        raise Recusado(f"data: {valor} não existe no calendário") from None
    if valor > (datetime.now(FUSO_BRASILIA) + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M"):
        raise Recusado("data: não pode estar no futuro (horário de Brasília)")
    return valor


def _conferir_contato(contato):
    """O que a página manda, conferido antes de abrir a transação (a mesma conferência de hoje)."""
    if not isinstance(contato, dict) or set(contato) != CAMPOS_CONTATO:
        raise Recusado(f"o registro tem exatamente: {', '.join(sorted(CAMPOS_CONTATO))}")
    if not isinstance(contato["id"], str) or not ID_MANUAL.fullmatch(contato["id"]):
        raise Recusado("o app só grava registros manuais (identificador man-...)")
    return _conteudo_contato(contato)


def _conteudo_contato(contato):
    if contato["direcao"] not in ("enviada", "recebida"):
        raise Recusado("direcao: use enviada ou recebida")
    return (_data_hora(contato["data"]), _texto(contato["canal"], "canal", 40, vazio_ok=False), contato["direcao"],
            _texto(contato["resumo"], "resumo", 4000, vazio_ok=False))


def _etapa_vista_confere(atual, etapa, etapa_vista, repeticao):
    if etapa and atual != etapa_vista and not repeticao:
        # 2.1 (01/12/2026): a mensagem chega às telas da equipe, onde os lotes só levam o nome de Ricardo (regra da v1.3)
        raise Recusado("a etapa deste lead mudou enquanto a ficha estava aberta (outra gravação, por exemplo um lote "
                       "de atualização). Confira a ficha, que já mostra a etapa atual, e registre de novo")


def registrar_contato(con, quem, lead, contato, etapa=None, etapa_vista=None):
    """Um contato registrado e, se pedido, a nova etapa do lead, na mesma transação.

    Como hoje (Auditoria 02, A2-C3): etapa_vista é a etapa que a página mostrava; se a etapa do lead mudou nesse
    meio-tempo, nada é gravado. Repetir um registro que já entrou inteiro (a resposta se perdeu) não duplica nada."""
    data, canal, direcao, resumo = _conferir_contato(contato)
    if etapa is not None:
        _texto(etapa, "etapa", 40, vazio_ok=False)
    with escrita(con, _autor(con, quem)):
        _so_o_vendedor(con, quem, lead)
        atual = _lead(con, lead)
        _evento_gravavel(con, atual["evento_id"])
        if con.execute("SELECT 1 FROM canais WHERE nome = ?", (canal,)).fetchone() is None:
            raise Recusado(f"o canal {canal} não existe nas Configurações")
        if etapa and not _etapa_existe(con, atual["evento_id"], etapa):
            raise Recusado(f"a etapa {etapa} não existe neste evento")
        novo = (lead, data, canal, direcao, resumo, etapa)
        velho = con.execute("SELECT lead_id, data, canal, direcao, resumo, etapa_nova FROM interacoes WHERE id = ?",
                            (contato["id"],)).fetchone()
        if velho is not None and velho["lead_id"] != lead:
            raise Recusado(f"o registro {contato['id']} é de outro lead")
        if velho is not None and tuple(velho) != novo:
            raise Recusado(f"o registro {contato['id']} já existe, com outro conteúdo: nada foi gravado")
        repeticao = velho is not None and (not etapa or atual["etapa"] == etapa)
        _etapa_vista_confere(atual["etapa"], etapa, etapa_vista, repeticao)
        if velho is None:
            con.execute("INSERT INTO interacoes (id, lead_id, data, canal, direcao, resumo, etapa_nova, registrado_por) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (contato["id"], *novo, _nome(con, quem)))
        elif tuple(velho) != novo:
            con.execute("UPDATE interacoes SET data = ?, canal = ?, direcao = ?, resumo = ?, etapa_nova = ? WHERE id = ?",
                        (*novo[1:], contato["id"]))
        if etapa:
            con.execute("UPDATE leads SET etapa = ? WHERE id = ? AND etapa IS DISTINCT FROM ?", (etapa, lead, etapa))


def mudar_etapa(con, quem, lead, etapa, etapa_vista):
    """"Mudar a etapa" do painel do lead, sem contato. O cadeado e a etapa que a página mostrava, como num registro;
    repetir (a resposta se perdeu) não muda nada."""
    _texto(etapa, "etapa", 40, vazio_ok=False)
    _texto(etapa_vista, "etapa vista", 40)
    with escrita(con, _autor(con, quem)):
        _so_o_vendedor(con, quem, lead)
        atual = _lead(con, lead)
        _evento_gravavel(con, atual["evento_id"])
        if not _etapa_existe(con, atual["evento_id"], etapa):
            raise Recusado(f"a etapa {etapa} não existe neste evento")
        _etapa_vista_confere(atual["etapa"], etapa, etapa_vista, atual["etapa"] == etapa)
        con.execute("UPDATE leads SET etapa = ? WHERE id = ? AND etapa IS DISTINCT FROM ?", (etapa, lead, etapa))


def passar_pessoa(con, quem, lead, para):
    """Passa a pessoa do lead, com todos os leads dela, para outro vendedor (D8). Só um Administrador."""
    with escrita(con, _autor(con, quem)):
        _so_administrador(con, quem, "passar uma pessoa para outro vendedor")
        _vendedor_valido(con, para)
        r = _lead(con, lead)
        _evento_gravavel(con, r["evento_id"])  # V2-m3 (Ricardo, 26/11/2026: "Hide it"): de um arquivado, não (D2)
        pessoa = r["pessoa_id"]
        if pessoa is None:
            raise Recusado("este lead está Para conferir: decida antes se é a mesma pessoa ou outra")
        con.execute("UPDATE pessoas SET vendedor_id = ? WHERE id = ? AND vendedor_id IS DISTINCT FROM ?", (para, pessoa, para))


def lead_para_conferir(con, quem, evento, campos, parece):
    """Um provável igual ao lead `parece` (D9), num evento: entra sem pessoa e sem vendedor (a bancada e a base de
    exemplo; a importação e a troca gravam os seus por dentro)."""
    with escrita(con, _autor(con, quem)):
        _so_administrador(con, quem, "importar leads")
        if evento is None:
            raise Recusado("um Para conferir é sempre de um evento")
        _evento_gravavel(con, evento)
        _lead(con, parece)
        lid = _novo_id_lead(con)
        con.execute("INSERT INTO leads (id, evento_id, conferir_com, nome, telefone, email, etapa, entrada_por) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, 'planilha')",
                    (lid, evento, parece, campos.get("nome", ""), campos.get("telefone", ""), campos.get("email", ""),
                     "nao_contatado"))
        return lid


def _vendedor_valido(con, vendedor):
    alvo = con.execute("SELECT papel FROM equipe WHERE id = ? AND ativo = 1", (vendedor,)).fetchone()
    if alvo is None or alvo["papel"] == "leitura":
        raise Recusado("o vendedor precisa estar na Equipe, como Administrador ou Vendedor")


def decidir_conferir(con, quem, lead, decisao, vendedor=None):
    """O Administrador decide um "Para conferir": "mesma" pessoa (junta à pessoa do lead parecido, com o vendedor
    dela; no mesmo evento, junta ao lead que já existe) ou "diferente" (pessoa nova, com o vendedor escolhido)."""
    with escrita(con, _autor(con, quem)):
        _so_administrador(con, quem, "decidir um Para conferir")
        r = _lead(con, lead)
        if r["conferir_com"] is None:
            raise Recusado(f"o lead {lead} não está Para conferir")
        _evento_gravavel(con, r["evento_id"])
        contatos = _contatos(dict(r))
        dona = _pessoa_do_contato(con, "telefone", contatos["telefone"]) if "telefone" in contatos else None
        if decisao == "mesma":
            pessoa = _lead(con, r["conferir_com"])["pessoa_id"]
            _telefone_de_outra(con, dona, pessoa)
            no_evento = con.execute("SELECT * FROM leads WHERE evento_id IS NOT DISTINCT FROM ? AND pessoa_id = ?",
                                    (r["evento_id"], pessoa)).fetchone()
            if no_evento and r["entrada_por"] != "troca":
                # V2-m2 (Ricardo, 26/11/2026: "Yes, fill empty"): o que a linha trouxe completa os campos vazios do lead
                _completar(con, no_evento, {c: r[c] for c in CAMPOS_LEAD},
                           {k: str(v) for k, v in json.loads(r["extras"]).items() if not k.startswith("_")})
                con.execute("DELETE FROM leads WHERE id = ?", (lead,))  # D18: no evento, a pessoa é um lead só
            # um lead da troca tem o histórico de hoje: junta-se à pessoa e fica (D13, os dois leads ficam)
            else:
                con.execute("UPDATE leads SET pessoa_id = ?, conferir_com = NULL, extras = json_remove(extras, '$._conferir') "
                            "WHERE id = ?", (pessoa, lead))
        elif decisao == "diferente":
            _vendedor_valido(con, vendedor)
            _telefone_de_outra(con, dona, None)
            pessoa = con.execute("INSERT INTO pessoas (vendedor_id) VALUES (?) RETURNING id", (vendedor,)).fetchone()[0]
            con.execute("UPDATE leads SET pessoa_id = ?, conferir_com = NULL, extras = json_remove(extras, '$._conferir') "
                        "WHERE id = ?", (pessoa, lead))
        else:
            raise Recusado("a decisão é mesma ou diferente")
        # shortcut: um e-mail que já é de outra pessoa (o e-mail de uma fazenda) fica com a primeira; revisar se a
        # troca (D13) mostrar e-mails assim que precisem achar as duas pessoas. O telefone não: _telefone_de_outra.
        con.executemany("INSERT INTO contatos (pessoa_id, tipo, valor) VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                        [(pessoa, t, v) for t, v in contatos.items()])


def _telefone_de_outra(con, dona, pessoa):
    """V2-m8 da Auditoria 21: enquanto um lead espera "Para conferir", o telefone dele pode ter ido para outra pessoa.
    A decisão não o separa: um telefone é de uma pessoa só (D13)."""
    if dona is not None and dona != pessoa:
        outro = con.execute("SELECT id FROM leads WHERE pessoa_id = ? ORDER BY id", (dona,)).fetchone()
        raise Recusado(f"o telefone deste lead já é de outra pessoa: {_onde_lead(con, outro['id'])}, com "
                       f"{_nome(con, vendedor_do_lead(con, outro['id']))}. Um telefone é de uma pessoa só: confira o "
                       "número antes de decidir")


def sair_da_equipe(con, quem, membro, para=None):
    """D3: quem sai deixa de gravar; as pessoas dele vão todas para `para` ou, sem `para`, para os outros vendedores
    dos eventos de cada pessoa, divididas por igual. O nome dele fica no histórico. Só um Administrador."""
    with escrita(con, _autor(con, quem)):
        _so_administrador(con, quem, "tirar alguém da Equipe")
        saindo = con.execute("SELECT nome, papel FROM equipe WHERE id = ? AND ativo = 1", (membro,)).fetchone()
        if saindo is None:
            raise Recusado("esta pessoa não está na Equipe")
        if saindo["papel"] == "administrador":  # maquete 11: "O Administrador não sai da equipe por aqui."
            raise Recusado("um Administrador não sai da Equipe por aqui: mude o acesso dele antes")
        if para is not None:
            _vendedor_valido(con, para)
            if para == membro:
                raise Recusado("as pessoas vão para outro vendedor")
        ativos = {r["id"] for r in con.execute(
            "SELECT id FROM equipe WHERE ativo = 1 AND papel != 'leitura' AND id != ?", (membro,))}
        carga = {}
        for (pessoa,) in con.execute("SELECT id FROM pessoas WHERE vendedor_id = ? ORDER BY id", (membro,)).fetchall():
            novo = para
            if novo is None:
                candidatos = set(ativos)
                for (evento,) in con.execute("SELECT DISTINCT evento_id FROM leads WHERE pessoa_id = ? AND evento_id IS NOT NULL",
                                             (pessoa,)).fetchall():
                    candidatos &= {r["vendedor_id"] for r in con.execute(
                        "SELECT vendedor_id FROM evento_vendedores WHERE evento_id = ?", (evento,))}
                if not candidatos:  # maquete 11: "Num evento sem outro vendedor, os leads ficam com o Administrador."
                    candidatos = {quem}
                novo = min(candidatos, key=lambda v: (carga.get(v, 0), v))
            carga[novo] = carga.get(novo, 0) + 1
            con.execute("UPDATE pessoas SET vendedor_id = ? WHERE id = ?", (novo, pessoa))
        con.execute("UPDATE equipe SET ativo = 0 WHERE id = ?", (membro,))
        sem_ninguem = [r[0] for r in con.execute(
            "SELECT evento_id FROM evento_vendedores WHERE vendedor_id = ? AND evento_id NOT IN "
            "(SELECT evento_id FROM evento_vendedores WHERE vendedor_id != ?)", (membro, membro))]
        con.execute("DELETE FROM evento_vendedores WHERE vendedor_id = ?", (membro,))
        con.executemany("INSERT INTO evento_vendedores (evento_id, vendedor_id) VALUES (?, ?)", [(e, quem) for e in sem_ninguem])


class _Simulacao(Exception):
    """Desfaz a transação de uma simulação, levando o relatório: o que a simulação diz é o que a gravação faria."""

    def __init__(self, relatorio):
        super().__init__("simulação")
        self.relatorio = relatorio


LIMITE_LINHAS = 5000


def _normal(texto):
    """Para comparar nomes, fazendas e cidades: sem acentos, minúsculo, um espaço só."""
    t = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower()
    return " ".join(t.split())


def _telefone_valido(digitos):
    """De 8 a 15 dígitos (o máximo internacional, E.164), e não um número de enfeite: a base de hoje tem
    +591 00000000 em quatro leads diferentes."""
    return 8 <= len(digitos) <= 15 and digitos[-8:] != "0" * 8


def importar(con, quem, evento, linhas, *, vendedores, etapa="nao_contatado", repetidos="deixar",
             sem_telefone="importar", simular=False, campos_novos=None):
    """Importa as linhas de uma planilha num evento (passos 3 e 4 da tela), numa transação só.

    linhas: um dicionário por linha, com as colunas já ligadas aos campos (da base ou do evento); "vendedor" é a
    coluna ligada a "Vendedor responsável", quando houver. vendedores: {"modo": "igual", "lista": [...]},
    {"modo": "um", "vendedor": id} ou {"modo": "coluna", "vendedor": id para as linhas sem nome}.
    repetidos (D18): "deixar" ou "completar" (só os campos vazios). sem_telefone: "importar" ou "nao".
    simular=True faz tudo e desfaz no fim: devolve o mesmo relatório, sem gravar nada. campos_novos: os campos do
    evento criados na tela ("Criar campo deste evento"), gravados na mesma transação."""
    if repetidos not in ("deixar", "completar") or sem_telefone not in ("importar", "nao"):
        raise Recusado("escolha o que fazer com os repetidos e com os telefones inválidos")
    _conferir_linhas(linhas)
    impressao = _impressao(linhas)
    try:
        with escrita(con, _autor(con, quem)):
            n0 = _ultimo_n(con)  # E8: a faixa desta lista no registro de alterações
            ja = con.execute("SELECT p.quando, e.nome FROM planilhas p JOIN eventos e ON e.id = p.evento_id "
                             "WHERE p.impressao = ? AND p.evento_id = ?", (impressao, evento)).fetchone()
            if ja and not simular:  # maquete 19.4 C
                raise Recusado(f"esta planilha já foi importada em {ja['nome']}, em {_data_br(ja['quando'])}")
            if campos_novos:
                _so_administrador(con, quem, "importar uma planilha")
                _evento_gravavel(con, evento)
                _gravar_campos(con, evento, _campos_atuais(con, evento) + _lista(campos_novos))
            relatorio = _importar(con, quem, evento, linhas, vendedores, etapa, repetidos, sem_telefone)
            if ja:
                relatorio["ja_importada"] = {"evento": evento, "nome": ja["nome"], "quando": ja["quando"]}
            if simular:
                raise _Simulacao(relatorio)
            _guardar_impressao(con, impressao, evento, "importar")
            _guardar_importacao(con, quem, evento, "importar", n0, impressao)
        return relatorio
    except _Simulacao as s:
        return s.relatorio


def _conferir_linhas(linhas):
    if not isinstance(linhas, list) or not 0 < len(linhas) <= LIMITE_LINHAS:
        raise Recusado(f"a planilha precisa ter de 1 a {LIMITE_LINHAS} linhas")
    for linha in linhas:
        _conferir_campos(linha)


def _lista(x):
    if not isinstance(x, list):
        raise Recusado("os campos novos vêm numa lista")
    return x


def _campos_atuais(con, evento):
    return [{"chave": r["chave"], "rotulo": r["rotulo"], "tipo": r["tipo"], "opcoes": json.loads(r["opcoes"])}
            for r in con.execute("SELECT * FROM campos_evento WHERE evento_id = ? ORDER BY ordem", (evento,))]


def ler_planilha(con, quem, nome, conteudo):
    """Importar e Novo evento, passo 1: as abas de uma planilha Excel (.xlsx), sem gravar nada. Só quem importa (o
    Administrador) manda planilhas."""
    _so_administrador(con, quem, "importar uma planilha")
    if not str(nome).lower().endswith(".xlsx"):
        raise Recusado("somente arquivo Excel (.xlsx)")
    try:
        dados = base64.b64decode(conteudo, validate=True)
    except (binascii.Error, ValueError):
        raise Recusado("o arquivo não chegou inteiro") from None
    try:
        return planilha_xlsx.ler_xlsx(dados)
    except planilha_xlsx.PlanilhaRuim as e:
        raise Recusado(str(e)) from None


def novo_evento_da_planilha(con, quem, nome, linhas, campos_novos, simular=False, vendedores=None, do_evento=None,
                            mesmo_assim=False):
    """Novo evento (Q5b): só a partir da planilha dele, numa transação. Começa como Feira, do ano escrito no nome (ou
    deste ano), com as Etapas padrão. Os vendedores do evento (do_evento) e quem fica com os leads novos (vendedores:
    pela coluna, todos para um ou dividir igualmente, como no Importar) são escolhidos já aqui (maquete 19.3); quem
    já tem vendedor fica com ele (D8). Sem a escolha, como antes: pela coluna "Vendedor responsável", e os outros com
    quem cria. Telefones inválidos e linhas repetidas não entram ("leads válidos" na tela). Os vendedores do evento
    são os escolhidos, os nomeados pela coluna (quando é ela que decide) e quem ficou com leads. A mesma lista não cria
    outro evento (maquete 19.4 A); uma lista em que mais da metade das pessoas já está num mesmo evento só cria com
    mesmo_assim (B)."""
    # shortcut: o Tipo e o ano começam assim e se ajustam nas configurações do evento (fatia 6)
    _conferir_linhas(linhas)
    _lista(campos_novos)
    impressao = _impressao(linhas)
    try:
        with escrita(con, _autor(con, quem)):
            _so_administrador(con, quem, "criar um evento")
            n0 = _ultimo_n(con)  # E8
            criou = con.execute("SELECT p.evento_id, e.nome, p.quando FROM planilhas p JOIN eventos e ON e.id = p.evento_id "
                                "WHERE p.impressao = ? AND p.como = 'novo evento'", (impressao,)).fetchone()
            if criou and not simular:  # maquete 19.4 A: sem "mesmo assim"
                raise Recusado(f"esta planilha já criou o evento {criou['nome']}, em {_data_br(criou['quando'])}")
            achado = re.search(r"(?<!\d)(20\d\d)(?!\d)", nome or "")
            ano = int(achado.group(1)) if achado else datetime.now(FUSO_BRASILIA).year
            equipe = {_normal(r["nome"]): r["id"] for r in con.execute(
                "SELECT id, nome FROM equipe WHERE ativo = 1 AND papel != 'leitura'")}
            nomeados = {equipe[_normal(x.get("vendedor", ""))] for x in linhas if _normal(x.get("vendedor", "")) in equipe}
            vendedores = {"modo": "coluna", "vendedor": quem} if vendedores is None else vendedores
            escolhidos = [quem] if do_evento is None else do_evento
            if not isinstance(escolhidos, list) or not escolhidos or not all(_id(v) for v in escolhidos):
                raise Recusado("escolha os vendedores do evento (pelo menos um, da Equipe)")
            coluna = nomeados if isinstance(vendedores, dict) and vendedores.get("modo") == "coluna" else set()
            eid = _criar_evento(con, nome, "Feira", ano, list(dict.fromkeys([*escolhidos, *sorted(coluna)])))
            if campos_novos:
                _gravar_campos(con, eid, campos_novos)
            rel = _importar(con, quem, eid, linhas, vendedores, "nao_contatado", "deixar", "nao")
            con.execute("INSERT INTO evento_vendedores (evento_id, vendedor_id) SELECT DISTINCT ?, p.vendedor_id "
                        "FROM leads l JOIN pessoas p ON p.id = l.pessoa_id WHERE l.evento_id = ? ON CONFLICT DO NOTHING", (eid, eid))
            rel["evento"] = eid
            if criou:
                rel["ja_criou"] = {"evento": criou["evento_id"], "nome": criou["nome"], "quando": criou["quando"]}
            parecida = _parecida(con, eid, rel)
            if parecida:
                rel["parecida"] = parecida
            if simular:
                raise _Simulacao(rel)
            if parecida and mesmo_assim is not True:  # maquete 19.4 B
                raise Recusado(f"{parecida['pessoas']} das {parecida['validos']} pessoas desta lista já estão em "
                               f"{parecida['nome']}: marque que é mesmo um evento novo")
            _guardar_impressao(con, impressao, eid, "novo evento")
            _guardar_importacao(con, quem, eid, "novo evento", n0, impressao)
        return rel
    except _Simulacao as s:
        return s.relatorio


def _impressao(linhas):
    """A impressão digital de uma lista (maquete 19.4): o conteúdo das linhas, sem a ordem delas, sem espaços nas pontas
    e sem diferença de maiúsculas; nunca o nome do arquivo. Salvar de novo no Excel não a muda."""
    normal = lambda v: unicodedata.normalize("NFKC", str(v)).strip().casefold()  # noqa: E731
    texto = "\n".join(sorted(json.dumps(sorted((normal(k), normal(v)) for k, v in linha.items() if normal(v)), ensure_ascii=False)
                               for linha in linhas))
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def _guardar_impressao(con, impressao, evento, como):
    con.execute("INSERT INTO planilhas (impressao, evento_id, como, quando) VALUES (?, ?, ?, ?) ON CONFLICT DO NOTHING",
                (impressao, evento, como, datetime.now(FUSO_BRASILIA).strftime("%Y-%m-%dT%H:%M")))


def _data_br(quando):
    return f"{quando[8:10]}/{quando[5:7]}/{quando[:4]}"


def _parecida(con, evento, rel):
    """Maquete 19.4 B: o outro evento em que está mais da metade das pessoas desta lista (as válidas), ou None."""
    validos = rel["linhas"] - rel["nao_importados"] - rel["repetidos"]
    r = con.execute("SELECT o.evento_id, e.nome, count(DISTINCT o.pessoa_id) AS n FROM leads l "
                    "JOIN leads o ON o.pessoa_id = l.pessoa_id AND o.evento_id != l.evento_id JOIN eventos e ON e.id = o.evento_id "
                    "WHERE l.evento_id = ? GROUP BY o.evento_id, e.nome ORDER BY n DESC, o.evento_id LIMIT 1", (evento,)).fetchone()
    if r and validos and 2 * r["n"] > validos:
        return {"evento": r["evento_id"], "nome": r["nome"], "pessoas": r["n"], "validos": validos}
    return None


def _onde_lead(con, lead):
    r = con.execute("SELECT l.nome, e.nome AS evento FROM leads l LEFT JOIN eventos e ON e.id = l.evento_id WHERE l.id = ?",
                    (lead,)).fetchone()
    return f"{r['nome']} · {r['evento'] or 'Leads pessoais'}"


def _onde_da_pessoa(con, pessoa, evento):
    """O outro evento mais recente da pessoa (os abertos primeiro), para "Está ou esteve em"."""
    r = con.execute("SELECT e.nome, e.arquivado FROM leads l JOIN eventos e ON e.id = l.evento_id WHERE l.pessoa_id = ? "
                    "AND l.evento_id != ? ORDER BY e.arquivado, e.ano DESC, e.id DESC", (pessoa, evento)).fetchone()
    return (r["nome"], bool(r["arquivado"])) if r else ("Leads pessoais", False)


def _distribuidor(con, vendedores, do_evento):
    """Quem fica com cada lead novo (passo 4). Devolve a função que escolhe, pela coluna "vendedor" da linha."""
    if not isinstance(vendedores, dict):
        raise Recusado("escolha quem fica com os leads novos")
    modo = vendedores.get("modo")
    escolhidos = vendedores.get("lista", []) if modo == "igual" else [vendedores.get("vendedor")]
    if modo not in ("igual", "um", "coluna") or not isinstance(escolhidos, list) or not escolhidos or \
            any(v not in do_evento for v in escolhidos):
        raise Recusado("quem recebe os leads novos precisa estar entre os vendedores deste evento")
    if modo == "um":
        return lambda _coluna, rel: escolhidos[0]
    if modo == "igual":
        vez = iter(range(10 ** 9))
        return lambda _coluna, rel: escolhidos[next(vez) % len(escolhidos)]
    por_nome = {_normal(r["nome"]): r["id"] for r in con.execute(
        f"SELECT id, nome FROM equipe WHERE id IN ({', '.join('?' * len(do_evento))})", tuple(do_evento))}

    def pela_coluna(coluna, rel):
        v = por_nome.get(_normal(coluna))
        if v is None:
            rel["sem_vendedor_na_coluna"] += 1
            return escolhidos[0]
        return v
    return pela_coluna


def _completar(con, lead, base, proprios):
    """D18, "Completar só os campos vazios": nada do que já está na base é apagado. Diz se mudou algo."""
    novos = {c: v for c, v in base.items() if v.strip() and not lead[c].strip()}
    extras = json.loads(lead["extras"])
    novos_extras = {c: v for c, v in proprios.items() if v.strip() and not str(extras.get(c, "")).strip()}
    if novos_extras:
        novos["extras"] = json.dumps({**extras, **novos_extras}, ensure_ascii=False)
    if novos:
        con.execute(f"UPDATE leads SET {', '.join(c + ' = ?' for c in novos)} WHERE id = ?", (*novos.values(), lead["id"]))
    return bool(novos)


def _importar(con, quem, evento, linhas, vendedores, etapa, repetidos, sem_telefone):
    _so_administrador(con, quem, "importar uma planilha")
    ev = _evento_gravavel(con, evento)
    if ev is None:
        raise Recusado("uma planilha entra num evento")
    if not _etapa_existe(con, evento, etapa):
        raise Recusado(f"a etapa {etapa} não existe neste evento")
    do_evento = {r["vendedor_id"] for r in con.execute(
        "SELECT v.vendedor_id FROM evento_vendedores v JOIN equipe e ON e.id = v.vendedor_id "
        "WHERE v.evento_id = ? AND e.ativo = 1 AND e.papel != 'leitura'", (evento,))}
    escolher = _distribuidor(con, vendedores, do_evento)
    rel = dict.fromkeys(("linhas", "novos", "ficam_com_vendedor", "recebem_vendedor", "pessoais_juntados", "para_conferir",
                         "ja_no_evento", "completados", "invalidos", "nao_importados", "repetidos",
                         "sem_vendedor_na_coluna"), 0)
    rel["linhas"] = len(linhas)
    total, recebem, detalhe = {}, {}, []

    def anota(n, linha, situacao, **mais):
        detalhe.append({"linha": n, "nome": linha.get("nome", ""), "pais": linha.get("pais", ""), "situacao": situacao, **mais})

    def com_quem(lead):
        v = vendedor_do_lead(con, lead)
        return _nome(con, v) if v is not None else "Sem vendedor"
    parecidos = {}  # nome normalizado -> [(lead, fazenda, cidade)], para os prováveis iguais (D9)
    for r in con.execute("SELECT id, nome, empresa, extras FROM leads WHERE pessoa_id IS NOT NULL"):
        parecidos.setdefault(_normal(r["nome"]), []).append(
            (r["id"], _normal(r["empresa"]), _normal(json.loads(r["extras"]).get("cidade", ""))))
    vistos = set()

    def novo_lead_aqui(pessoa, base, proprios, aviso, conferir=None):
        lid = _novo_id_lead(con)
        colunas = ["id", "evento_id", "pessoa_id", "conferir_com", "etapa", "entrada_por", "aviso", "extras", *base]
        con.execute(f"INSERT INTO leads ({', '.join(colunas)}) VALUES ({', '.join('?' * len(colunas))})",
                    (lid, evento, pessoa, conferir, etapa, "planilha", aviso, json.dumps(proprios, ensure_ascii=False),
                     *base.values()))
        if pessoa is not None:
            parecidos.setdefault(_normal(base.get("nome", "")), []).append(
                (lid, _normal(base.get("empresa", "")), _normal(proprios.get("cidade", ""))))
        return lid

    def contou(vendedor, recebeu):
        nome = _nome(con, vendedor)
        total[nome] = total.get(nome, 0) + 1
        if recebeu:
            recebem[nome] = recebem.get(nome, 0) + 1
            rel["recebem_vendedor"] += 1
        else:
            rel["ficam_com_vendedor"] += 1
        rel["novos"] += 1

    for n, linha in enumerate(linhas, 1):
        coluna = linha.get("vendedor", "")
        campos = {c: v for c, v in linha.items() if c != "vendedor"}
        contatos, aviso = _contatos(campos), ""  # só os de verdade: um telefone inválido não é contato de ninguém
        if _digitos(campos.get("telefone")) and "telefone" not in contatos:  # curto, de enfeite ou sem DDI (V2-M3)
            rel["invalidos"] += 1
            if sem_telefone == "nao":
                rel["nao_importados"] += 1
                anota(n, linha, "Telefone inválido: não importado")
                continue
            aviso = "Telefone inválido"
        chaves = set(contatos.items())
        if chaves & vistos:
            rel["repetidos"] += 1  # entra uma vez só
            anota(n, linha, "Repetida na planilha")
            continue
        vistos |= chaves
        base, proprios = _separar_campos(con, evento, campos)
        try:
            pessoa = _pessoa_dos_contatos(con, contatos)
        except Recusado:  # o telefone é de uma pessoa e o e-mail de outra: o Administrador confere
            dona = _pessoa_do_contato(con, "telefone", contatos["telefone"])
            parece = con.execute("SELECT id FROM leads WHERE pessoa_id = ? ORDER BY id", (dona,)).fetchone()["id"]
            novo_lead_aqui(None, base, proprios, aviso, conferir=parece)
            rel["para_conferir"] += 1
            anota(n, linha, "Para conferir", parece=_onde_lead(con, parece), com=com_quem(parece),
                  porque="o telefone é de uma pessoa e o e-mail de outra")
            continue
        if pessoa is not None:
            ja = con.execute("SELECT * FROM leads WHERE evento_id = ? AND pessoa_id = ?", (evento, pessoa)).fetchone()
            if ja is not None:
                rel["ja_no_evento"] += 1
                anota(n, linha, "Já neste evento")
                if repetidos == "completar" and _completar(con, ja, base, proprios):
                    rel["completados"] += 1
                    con.executemany("INSERT INTO contatos (pessoa_id, tipo, valor) VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                                    [(pessoa, t, v) for t, v in contatos.items()])
                continue
            pessoal = con.execute("SELECT * FROM leads WHERE evento_id IS NULL AND pessoa_id = ?", (pessoa,)).fetchone()
            if pessoal is not None and (ev["tipo"] == "Tráfego pago" or ev["situacao"] == "Encerrado"):
                # V2-m4 (Ricardo, 26/11/2026: "Para conferir"): como em "Levar para um evento", um lead pessoal não vai
                # para um tráfego pago nem para um evento encerrado; a linha espera a decisão de um Administrador
                novo_lead_aqui(None, base, {**proprios, "_conferir": "pessoal"}, aviso, conferir=pessoal["id"])  # V2-m10
                rel["para_conferir"] += 1
                anota(n, linha, "Para conferir", parece=_onde_lead(con, pessoal["id"]), com=com_quem(pessoal["id"]),
                      porque="o telefone ou o e-mail é de um lead pessoal")
                continue
            dono = con.execute("SELECT p.vendedor_id, e.ativo FROM pessoas p JOIN equipe e ON e.id = p.vendedor_id "
                               "WHERE p.id = ?", (pessoa,)).fetchone()
            vendedor, recebeu = dono["vendedor_id"], not dono["ativo"]
            com, (onde, arquivado) = _nome(con, vendedor), _onde_da_pessoa(con, pessoa, evento)
            if recebeu:  # o vendedor dela saiu da equipe: um vendedor disponível (passo 4)
                vendedor = escolher(coluna, rel)
                con.execute("UPDATE pessoas SET vendedor_id = ? WHERE id = ?", (vendedor, pessoa))
            if pessoal is not None:  # o lead pessoal junta-se ao lead deste evento, com o histórico
                etapa_dele = pessoal["etapa"] if _etapa_existe(con, evento, pessoal["etapa"]) else etapa
                con.execute("UPDATE leads SET evento_id = ?, etapa = ? WHERE id = ?", (evento, etapa_dele, pessoal["id"]))
                _completar(con, con.execute("SELECT * FROM leads WHERE id = ?", (pessoal["id"],)).fetchone(), base, proprios)
                rel["pessoais_juntados"] += 1
                anota(n, linha, "Lead pessoal: junta-se", onde="Leads pessoais", arquivado=False, com=com, saiu=recebeu,
                      fica_com=_nome(con, vendedor))
            else:
                novo_lead_aqui(pessoa, base, proprios, aviso)
                anota(n, linha, "Em outro evento", onde=onde, arquivado=arquivado, com=com, saiu=recebeu,
                      fica_com=_nome(con, vendedor))
            con.executemany("INSERT INTO contatos (pessoa_id, tipo, valor) VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                            [(pessoa, t, v) for t, v in contatos.items()])
            contou(vendedor, recebeu)
            continue
        nome, fazenda, cidade = _normal(base.get("nome", "")), _normal(base.get("empresa", "")), \
            _normal(proprios.get("cidade", ""))
        parece = next((lid for lid, f, c in parecidos.get(nome, []) if nome and ((fazenda and f == fazenda) or
                                                                                (cidade and c == cidade))), None)
        if parece is not None:  # D9: mesmo nome e mesma fazenda ou cidade, outro telefone ou e-mail
            pela_fazenda = any(lid == parece and fazenda and f == fazenda for lid, f, _c in parecidos.get(nome, []))
            novo_lead_aqui(None, base, proprios, aviso, conferir=parece)
            rel["para_conferir"] += 1
            anota(n, linha, "Para conferir", parece=_onde_lead(con, parece), com=com_quem(parece),
                  porque=f"mesmo nome e mesma {'fazenda' if pela_fazenda else 'cidade'}; outro telefone")
            continue
        vendedor = escolher(coluna, rel)
        pessoa = con.execute("INSERT INTO pessoas (vendedor_id) VALUES (?) RETURNING id", (vendedor,)).fetchone()[0]
        con.executemany("INSERT INTO contatos (pessoa_id, tipo, valor) VALUES (?, ?, ?)",
                        [(pessoa, t, v) for t, v in contatos.items()])
        novo_lead_aqui(pessoa, base, proprios, aviso)
        contou(vendedor, True)
        anota(n, linha, "Telefone inválido" if aviso else "Novo", fica_com=_nome(con, vendedor))
    rel["total_por_vendedor"], rel["recebem_por_vendedor"], rel["linhas_detalhe"] = total, recebem, detalhe
    return rel


# v1.3 (Ricardo, 06/11/2026): nas telas, os lotes aparecem com o nome de Ricardo. Os registros dos lotes diários são das conversas de
# Ricardo no WhatsApp dele; quem registrou continua na base como está.
NA_TELA = {"Amy": "Ricardo Suarez", "Ricardo": "Ricardo Suarez"}


def _quem_gravou(autor):
    # "app (Nome)" e o lote diário, "lote (Nome)" ou "lote (Nome; impressão do arquivo)": nas telas, só o nome
    m = re.fullmatch(r"(?:app|lote) \(([^;)]*)(?:; [0-9a-f]+)?\)", autor)
    nome = (m.group(1) if m else autor).strip()
    return NA_TELA.get(nome, nome)


def _nome_etapa(con, evento, etapa):
    r = con.execute("SELECT nome FROM etapas WHERE evento_id IS NOT DISTINCT FROM ? AND id = ?", (evento, etapa)).fetchone()
    return r["nome"] if r else etapa


def _nome_evento(con, evento):
    return con.execute("SELECT nome FROM eventos WHERE id = ?", (evento,)).fetchone()["nome"]


def _linha_de_entrada(con, n, quando, novo, autor):
    """A primeira linha do histórico: como o lead entrou (textos aprovados do painel do lead)."""
    if novo["entrada_por"] == "mao":
        return f"Cadastrado à mão por {autor}" + (f" · como chegou: {novo['como_chegou']}" if novo["como_chegou"] else "")
    if novo["entrada_por"] == "troca":
        return "Veio do app v1.5.1"
    if novo["entrada_por"] == "lote":
        return f"Entrou pelo WhatsApp, por {autor}"
    if novo["conferir_com"]:
        # o nome de um lead pessoal não vai para o histórico de um lead de evento: quem o lê pode não vê-lo (D5, D7)
        parece = con.execute("SELECT nome, evento_id FROM leads WHERE id = ?", (novo["conferir_com"],)).fetchone()
        com = ("um lead pessoal" if parece["evento_id"] is None else parece["nome"]) if parece else novo["conferir_com"]
        return f"Entrou pela planilha de {quando[8:10]}/{quando[5:7]} · parece {com}: para conferir"
    dono = con.execute("SELECT depois FROM alteracoes WHERE tabela = 'pessoas' AND registro = ? AND n < ? AND depois IS NOT NULL "
                       "ORDER BY n DESC LIMIT 1", (str(novo["pessoa_id"]), n)).fetchone()
    vendedor = _nome(con, json.loads(dono["depois"])["vendedor_id"]) if dono else "?"
    return f"Entrou pela planilha de {_nome_evento(con, novo['evento_id'])} · vendedor responsável: {vendedor}"


def historico_do_lead(con, lead, detalhe=False):
    """As linhas do histórico do lead: primeiro como ele entrou, depois o resto pela data. {quando, texto}.
    E7: um contato corrigido ou anulado traz "correcao" (e "anulado"); os dados corrigidos são uma linha. detalhe: o
    Administrador vê quando e o que era (e o motivo); o resto da equipe, e a visão dos colegas, só quem corrigiu."""
    atual = _lead(con, lead)
    entrada, linhas = [], []
    for r in con.execute("SELECT n, quando, acao, antes, depois, autor FROM alteracoes WHERE tabela = 'leads' AND registro = ? "
                         "ORDER BY n", (lead,)):
        autor = _quem_gravou(r["autor"])
        if r["acao"] == "inserir":
            entrada.append({"quando": r["quando"], "texto": _linha_de_entrada(con, r["n"], r["quando"], json.loads(r["depois"]), autor)})
            continue
        if r["acao"] != "alterar":
            continue
        antes, depois = json.loads(r["antes"]), json.loads(r["depois"])
        if antes["evento_id"] is None and depois["evento_id"] is not None:
            linhas.append({"quando": r["quando"], "texto": f"Levado para {_nome_evento(con, depois['evento_id'])}, por {autor}"})
        if antes["etapa"] != depois["etapa"]:
            ev = depois["evento_id"]
            linhas.append({"quando": r["quando"], "texto": f"Etapa: {_nome_etapa(con, ev, antes['etapa'])} → "
                                                           f"{_nome_etapa(con, ev, depois['etapa'])}, por {autor}"})
        if antes["conferir_com"] and not depois["conferir_com"]:
            linhas.append({"quando": r["quando"], "texto": f"Conferido por {autor}: não está mais para conferir"})
    ultima = {}
    for c in con.execute("SELECT * FROM correcoes WHERE lead_id = ? ORDER BY n", (lead,)):
        if c["tipo"] == "dados":
            linhas.append({"quando": c["quando"], "texto": _linha_de_dados(con, c, detalhe, atual["evento_id"])})
        elif c["tipo"] in ("contato", "anular"):
            ultima[c["registro"]] = c
    for r in con.execute("SELECT id, data, resumo, registrado_por, extras FROM interacoes WHERE lead_id = ?", (lead,)):
        h = {"quando": r["data"], "texto": f"{r['resumo']}, por {_quem_gravou(r['registrado_por'])}", "contato": r["id"]}
        if r["id"] in ultima:
            h["correcao"] = _linha_de_contato(ultima[r["id"]], detalhe)
        if "_anulado" in json.loads(r["extras"]):
            h["anulado"] = True
        linhas.append(h)
    if atual["pessoa_id"] is not None:
        for r in con.execute("SELECT quando, antes, depois, autor FROM alteracoes WHERE tabela = 'pessoas' AND registro = ? "
                             "AND acao = 'alterar' ORDER BY n", (str(atual["pessoa_id"]),)):
            de, para = (json.loads(r[c])["vendedor_id"] for c in ("antes", "depois"))
            if de != para:
                linhas.append({"quando": r["quando"], "texto": f"Vendedor responsável: {_nome(con, de)} → "
                                                               f"{_nome(con, para)}, por {_quem_gravou(r['autor'])}"})
    return entrada + sorted(linhas, key=lambda h: h["quando"])


def quem_e_a_pessoa(con, quem, campos):
    """A conferência ao vivo da tela "Novo lead": a pessoa deste telefone ou e-mail, o vendedor dela e onde ela está
    (todo evento, ano e lista pessoal). Um lead pessoal que quem pergunta não vê (D5) aparece só como "Leads pessoais".
    None: ninguém; {"conflito": True}: o telefone é de uma pessoa e o e-mail de outra."""
    contatos = _contatos(_conferir_campos(campos))
    with leitura(con):
        try:
            pessoa = _pessoa_dos_contatos(con, contatos)
        except Recusado:
            return {"conflito": True}
        if pessoa is None:
            return None
        v = con.execute("SELECT e.id, e.nome, e.ativo FROM pessoas p JOIN equipe e ON e.id = p.vendedor_id WHERE p.id = ?",
                        (pessoa,)).fetchone()
        vistos, leads = set(leads_pessoais(con, quem)), []
        for r in con.execute("SELECT l.id, l.etapa, l.evento_id, e.nome AS evento, e.arquivado FROM leads l "
                             "LEFT JOIN eventos e ON e.id = l.evento_id WHERE l.pessoa_id = ? ORDER BY e.ano DESC NULLS LAST, l.id", (pessoa,)):
            pessoal = r["evento_id"] is None
            if pessoal and r["id"] not in vistos:
                leads.append({"lead": None, "onde": "Leads pessoais", "arquivado": False, "etapa": None, "ultimo": None})
                continue
            ultimo = con.execute("SELECT max(data) FROM interacoes WHERE lead_id = ? AND lower(trim(canal)) != 'nota' "
                                 "AND json_extract(extras, '$._anulado') IS NULL",
                                 (r["id"],)).fetchone()[0]
            leads.append({"lead": r["id"], "onde": "Leads pessoais" if pessoal else r["evento"], "arquivado": bool(r["arquivado"]),
                          "etapa": _nome_etapa(con, r["evento_id"], r["etapa"]), "ultimo": ultimo})
        return {"pessoa": pessoa, "vendedor_id": v["id"], "vendedor": v["nome"], "ativo": bool(v["ativo"]), "leads": leads}


def _pode_ver(con, quem, lead):
    """D5, D7: um lead pessoal só é lido por quem o vê na lista de leads pessoais."""
    r = _lead(con, lead)
    if r["evento_id"] is None and lead not in leads_pessoais(con, quem):
        raise Recusado("este lead pessoal não é seu")
    return r


def historico(con, quem, lead):
    """O histórico do painel do lead, para quem pode vê-lo."""
    with leitura(con):
        _pode_ver(con, quem, lead)
        return historico_do_lead(con, lead, detalhe=_membro(con, quem)["papel"] == "administrador")


# ---------------------------------------------------------------------------------------------------------------------
# E7, corrigir erros (Release 2.1; Ricardo, 30/11/2026, maquetes 21 v2): "Editar dados", "Corrigir" e "Anular", sem prazo.
# Nada se apaga: cada correção vai para a tabela correcoes (quem, quando, o que era, o que ficou, o motivo).

ROTULOS = {"nome": "Nome", "telefone": "Telefone", "ddi": "DDI", "pais": "País", "empresa": "Empresa", "tipo": "Tipo",
           "email": "E-mail", "observacoes": "Observações", "proxima_acao": "Próxima ação",
           "proxima_acao_data": "Data da próxima ação", "como_chegou": "Como chegou"}
TIPOS_CORRECAO = {"dados": "Mudou dados", "contato": "Corrigiu um contato", "anular": "Anulou um contato",
                  "desfazer": "Desfez uma lista"}
CAMPOS_CORRECAO = {"data", "canal", "direcao", "resumo"}


def _registrar_correcao(con, quem, tipo, lead=None, registro=None, evento=None, antes=None, depois=None, motivo=""):
    con.execute("INSERT INTO correcoes (quem, tipo, lead_id, registro, evento_id, antes, depois, motivo) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)", (_nome(con, quem), tipo, lead, registro, evento,
                                                    json.dumps(antes or {}, ensure_ascii=False),
                                                    json.dumps(depois or {}, ensure_ascii=False), motivo))


def _pode_corrigir_lead(con, quem, lead):
    """Editar dados: o vendedor do lead e os Administradores; Somente leitura, nunca."""
    _pode_escrever(con, quem)
    if _membro(con, quem)["papel"] == "administrador":
        return
    dono = vendedor_do_lead(con, lead)
    if dono is None:
        raise Recusado("este lead está Para conferir: só um Administrador corrige os dados dele")
    if dono != quem:
        raise Recusado(f"este lead é de {_nome(con, dono)}: só ele e os Administradores corrigem os dados dele")


def _trocar_contatos(con, atual, campos):
    """O telefone ou o e-mail mudou: o novo não pode ser de outra pessoa; o velho deixa de identificar a pessoa, a menos
    que outro lead dela ainda o tenha."""
    pessoa = atual["pessoa_id"]
    velhos, novos = _contatos(dict(zip(atual.keys(), atual))), _contatos(campos)
    for t, v in novos.items():
        de_quem = _pessoa_do_contato(con, t, v)
        if de_quem not in (None, pessoa):
            raise Recusado(f"o {'telefone' if t == 'telefone' else 'e-mail'} novo já é de outra pessoa na base. Confira "
                           "antes de salvar")
    outros = set()
    for r in con.execute("SELECT * FROM leads WHERE pessoa_id = ? AND id != ?", (pessoa, atual["id"])):
        outros |= set(_contatos(dict(zip(r.keys(), r))).items())
    for t, v in velhos.items():
        if novos.get(t) != v and (t, v) not in outros:
            con.execute("DELETE FROM contatos WHERE pessoa_id = ? AND tipo = ? AND valor = ?", (pessoa, t, v))
    con.executemany("INSERT INTO contatos (pessoa_id, tipo, valor) VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                    [(pessoa, t, v) for t, v in novos.items()])


def editar_lead(con, quem, lead, campos):
    """"Editar dados" no painel do lead: os campos da base e os do evento. Devolve os campos que mudaram, na ordem dada
    (vazio: nada mudou, nada foi gravado)."""
    _conferir_campos(campos)
    with escrita(con, _autor(con, quem)):
        atual = _lead(con, lead)
        _pode_corrigir_lead(con, quem, lead)
        _evento_gravavel(con, atual["evento_id"])
        base, proprios = _separar_campos(con, atual["evento_id"], campos)
        extras = json.loads(atual["extras"])
        mudou = {c: v for c, v in base.items() if (atual[c] or "") != v}
        mudou_prop = {c: v for c, v in proprios.items() if extras.get(c, "") != v}
        if not mudou and not mudou_prop:
            return []
        antes = {**{c: atual[c] or "" for c in mudou}, **{c: extras.get(c, "") for c in mudou_prop}}
        if {"telefone", "ddi", "pais", "email"} & set(mudou) and atual["pessoa_id"] is not None:
            _trocar_contatos(con, atual, {**dict(zip(atual.keys(), atual)), **mudou})
        if mudou:
            con.execute(f"UPDATE leads SET {', '.join(c + ' = ?' for c in mudou)} WHERE id = ?", (*mudou.values(), lead))
        if mudou_prop:
            con.execute("UPDATE leads SET extras = ? WHERE id = ?", (json.dumps({**extras, **mudou_prop}, ensure_ascii=False), lead))
        depois = {**mudou, **mudou_prop}
        _registrar_correcao(con, quem, "dados", lead=lead, evento=atual["evento_id"], antes=antes, depois=depois)
        return [c for c in campos if c in depois]


def _registro_do_lead(con, quem, registro):
    """O contato, o lead dele (num evento que se grava) e quem pode corrigi-lo: quem registrou e os Administradores."""
    r = con.execute("SELECT * FROM interacoes WHERE id = ?", (registro,)).fetchone()
    if r is None:
        raise Recusado(f"o registro {registro} não existe na base")
    atual = _lead(con, r["lead_id"])
    _evento_gravavel(con, atual["evento_id"])
    _pode_escrever(con, quem)
    quem_registrou = _quem_gravou(r["registrado_por"])
    if _membro(con, quem)["papel"] != "administrador" and quem_registrou != _nome(con, quem):
        raise Recusado(f"este contato foi registrado por {quem_registrou}: só quem registrou e os Administradores o corrigem")
    if "_anulado" in json.loads(r["extras"]):
        raise Recusado("este contato foi anulado: não se corrige nem se anula de novo")
    return r, atual


def corrigir_registro(con, quem, registro, contato):
    """"Corrigir" num contato do histórico: a data, o canal, a direção e o resumo. A etapa não muda aqui."""
    if not isinstance(contato, dict) or set(contato) != CAMPOS_CORRECAO:
        raise Recusado(f"a correção tem exatamente: {', '.join(sorted(CAMPOS_CORRECAO))}")
    novo = _conteudo_contato(contato)
    with escrita(con, _autor(con, quem)):
        r, atual = _registro_do_lead(con, quem, registro)
        if con.execute("SELECT 1 FROM canais WHERE nome = ?", (novo[1],)).fetchone() is None:
            raise Recusado(f"o canal {novo[1]} não existe nas Configurações")
        chaves = ("data", "canal", "direcao", "resumo")
        velho = tuple(r[c] for c in chaves)
        if velho == novo:
            return False
        con.execute("UPDATE interacoes SET data = ?, canal = ?, direcao = ?, resumo = ? WHERE id = ?", (*novo, registro))
        _registrar_correcao(con, quem, "contato", lead=r["lead_id"], registro=registro, evento=atual["evento_id"],
                            antes=dict(zip(chaves, velho)), depois=dict(zip(chaves, novo)))
        return True


def anular_registro(con, quem, registro, motivo):
    """"Anular" um contato: ele fica no histórico, riscado, e deixa de contar nas regras. A etapa não muda."""
    if not isinstance(motivo, str) or not motivo.strip():
        raise Recusado("anular pede o motivo")
    motivo = _texto(motivo.strip(), "motivo", 400)
    with escrita(con, _autor(con, quem)):
        r, atual = _registro_do_lead(con, quem, registro)
        con.execute("UPDATE interacoes SET extras = ? WHERE id = ?",
                    (json.dumps({**json.loads(r["extras"]), "_anulado": motivo}, ensure_ascii=False), registro))
        _registrar_correcao(con, quem, "anular", lead=r["lead_id"], registro=registro, evento=atual["evento_id"],
                            antes={c: r[c] for c in ("data", "canal", "direcao", "resumo")}, motivo=motivo)


def _quando_curto(quando):
    return f"{quando[8:10]}/{quando[5:7]} às {quando[11:16]}"


def _valor(v):
    return v if v not in ("", None) else "(vazio)"


def _mudancas_de_dados(con, c, evento):
    antes, depois = json.loads(c["antes"]), json.loads(c["depois"])
    rotulos = {**ROTULOS, **{r["chave"]: r["rotulo"] for r in con.execute(
        "SELECT chave, rotulo FROM campos_evento WHERE evento_id IS NOT DISTINCT FROM ?", (evento,))}}
    return "; ".join(f"{rotulos.get(k, k)} {_valor(antes.get(k))} → {_valor(v)}" for k, v in depois.items())


def _linha_de_dados(con, c, detalhe, evento):
    if not detalhe:
        return f"Dados corrigidos por {c['quem']}."
    return f"Dados corrigidos por {c['quem']} em {_quando_curto(c['quando'])}: {_mudancas_de_dados(con, c, evento)}."


def _linha_de_contato(c, detalhe):
    if c["tipo"] == "anular":
        return f"Anulado por {c['quem']}." if not detalhe else \
            f"Anulado por {c['quem']} em {_quando_curto(c['quando'])}: {c['motivo']}."
    if not detalhe:
        return f"Corrigido por {c['quem']}."
    a = json.loads(c["antes"])
    return (f"Corrigido por {c['quem']} em {_quando_curto(c['quando'])}. Antes: \"{a['resumo']}\" · {a['canal']}, "
            f"{a['direcao']} · {a['data'][8:10]}/{a['data'][5:7]}.")


def _detalhe_correcao(con, c):
    if c["tipo"] == "dados":
        return _mudancas_de_dados(con, c, c["evento_id"])
    a, d = json.loads(c["antes"]), json.loads(c["depois"])
    if c["tipo"] == "anular":
        return f"{a['canal']}, {a['data'][8:10]}/{a['data'][5:7]} · motivo: {c['motivo']}"
    if c["tipo"] == "desfazer":
        return _detalhe_desfazer(c)
    if c["tipo"] == "contato":
        partes = [f"\"{a['resumo']}\" → \"{d['resumo']}\"" if a["resumo"] != d["resumo"] else ""]
        partes += [f"{k} {a[k]} → {d[k]}" for k in ("data", "canal", "direcao") if a[k] != d[k]]
        return "; ".join(p for p in partes if p)
    return c["motivo"]


def correcoes(con, quem, pessoa=None, desde=None):
    """"Correções": toda correção feita no app, a mais nova primeiro. Só Administradores (Ricardo, 30/11/2026).
    pessoa: o nome de quem corrigiu; desde: AAAA-MM-DD."""
    with leitura(con):
        _so_administrador(con, quem, "ver as correções")
        sql, par = "SELECT * FROM correcoes WHERE 1 = 1", []
        if pessoa:
            sql, par = sql + " AND quem = ?", par + [pessoa]
        if desde:
            sql, par = sql + " AND quando >= ?", par + [_data_valida(desde, "desde")]
        return [{"n": c["n"], "quando": c["quando"], "quem": c["quem"], "lead": c["lead_id"], "evento": c["evento_id"],
                 "tipo": TIPOS_CORRECAO[c["tipo"]], "detalhe": _detalhe_correcao(con, c)}
                for c in con.execute(sql + " ORDER BY n DESC", par)]


# ---------------------------------------------------------------------------------------------------------------------
# E8, desfazer uma lista que entrou errada (Release 2.1; Ricardo, 30/11/2026, maquete 22 v2). Cada importação (e cada
# evento criado de uma lista) é uma gravação só; importacoes guarda a faixa dela no registro de alterações (n_ini, n_fim].
# Desfazer lê essa faixa: sai exatamente o que a lista trouxe; um lead trabalhado depois fica; nada some do registro.
# Listas de antes da 2.1 não têm faixa e não se desfazem.

def _ultimo_n(con):
    return con.execute("SELECT coalesce(max(n), 0) FROM alteracoes").fetchone()[0]


def _guardar_importacao(con, quem, evento, como, n_ini, impressao):
    con.execute("INSERT INTO importacoes (evento_id, como, quem, n_ini, n_fim, impressao) VALUES (?, ?, ?, ?, ?, ?)",
                (evento, como, _nome(con, quem), n_ini, _ultimo_n(con), impressao))


def _faixa(con, imp):
    return con.execute("SELECT * FROM alteracoes WHERE n > ? AND n <= ? ORDER BY n", (imp["n_ini"], imp["n_fim"])).fetchall()


def importacoes_do_evento(con, quem, evento):
    """22.1: cada lista que entrou no evento desde a 2.1, a mais nova primeiro. Só Administradores."""
    with leitura(con):
        _so_administrador(con, quem, "ver as importações do evento")
        saida = []
        for imp in con.execute("SELECT * FROM importacoes WHERE evento_id = ? ORDER BY id DESC", (evento,)).fetchall():
            faixa = _faixa(con, imp)
            novos = {r["registro"] for r in faixa if r["tabela"] == "leads" and r["acao"] == "inserir"}
            completados = {r["registro"] for r in faixa if r["tabela"] == "leads" and r["acao"] == "alterar"} - novos
            saida.append({"id": imp["id"], "como": imp["como"], "quando": imp["quando"], "quem": imp["quem"],
                          "novos": len(novos), "completados": len(completados), "desfeita": imp["desfeita"]})
        return saida


def _trabalho_depois(con, lead, pessoa, fim):
    """Por que um lead da lista fica: o primeiro trabalho nele depois da lista (22.3), ou None."""
    r = con.execute("SELECT * FROM alteracoes WHERE n > ? AND ((tabela = 'leads' AND registro = ?) OR "
                    "(tabela = 'interacoes' AND json_extract(depois, '$.lead_id') = ?) OR "
                    "(tabela = 'pessoas' AND registro = ?)) ORDER BY n LIMIT 1", (fim, lead, lead, str(pessoa))).fetchone()
    if r is None:
        return None
    if r["tabela"] == "interacoes":
        o_que = "contato registrado"
    elif r["tabela"] == "pessoas":
        o_que = "vendedor mudado"
    elif json.loads(r["antes"] or "{}").get("etapa") != json.loads(r["depois"] or "{}").get("etapa"):
        o_que = "etapa mudada"
    else:
        o_que = "dados mudados"
    return f"{o_que} por {_quem_gravou(r['autor'])} em {r['quando'][8:10]}/{r['quando'][5:7]}"


def _desfazer(con, imp):
    faixa, fim = _faixa(con, imp), imp["n_fim"]
    novos = [r for r in faixa if r["tabela"] == "leads" and r["acao"] == "inserir"]
    ids_novos = {r["registro"] for r in novos}
    ficam, saem = [], []
    for r in novos:
        lead = con.execute("SELECT * FROM leads WHERE id = ?", (r["registro"],)).fetchone()
        if lead is None:
            continue
        motivo = _trabalho_depois(con, lead["id"], lead["pessoa_id"], fim)
        if motivo:
            ficam.append({"lead": lead["id"], "nome": lead["nome"], "motivo": motivo})
        else:
            saem.append(lead["id"])
    for lead in reversed(saem):  # um lead para conferir aponta para um anterior: o mais novo sai primeiro
        con.execute("DELETE FROM leads WHERE id = ?", (lead,))
    completados = 0
    for lead, antes in {r["registro"]: r["antes"] for r in reversed(faixa)
                        if r["tabela"] == "leads" and r["acao"] == "alterar" and r["registro"] not in ids_novos}.items():
        atual = con.execute("SELECT * FROM leads WHERE id = ?", (lead,)).fetchone()  # antes: o da primeira mudança
        if atual is None or _trabalho_depois(con, lead, atual["pessoa_id"], fim):
            continue
        a = json.loads(antes)
        colunas = [c for c in a if c != "id" and c in atual.keys() and atual[c] != a[c]]
        if colunas:
            con.execute(f"UPDATE leads SET {', '.join(c + ' = ?' for c in colunas)} WHERE id = ?", (*(a[c] for c in colunas), lead))
            completados += 1
    pessoas = 0
    for r in faixa:
        if r["tabela"] == "pessoas" and r["acao"] == "inserir":
            p = json.loads(r["depois"])["id"]
            if con.execute("SELECT 1 FROM leads WHERE pessoa_id = ?", (p,)).fetchone() is None:
                con.execute("DELETE FROM contatos WHERE pessoa_id = ?", (p,))
                con.execute("DELETE FROM pessoas WHERE id = ?", (p,))
                pessoas += 1
    for r in faixa:  # um contato novo numa pessoa que já existia: sai se nenhum lead que fica o tem
        if r["tabela"] == "contatos" and r["acao"] == "inserir":
            c = json.loads(r["depois"])
            restantes = set()
            for x in con.execute("SELECT * FROM leads WHERE pessoa_id = ?", (c["pessoa_id"],)):
                restantes |= set(_contatos(dict(zip(x.keys(), x))).items())
            if (c["tipo"], c["valor"]) not in restantes:
                con.execute("DELETE FROM contatos WHERE pessoa_id = ? AND tipo = ? AND valor = ?", (c["pessoa_id"], c["tipo"], c["valor"]))
    evento = imp["evento_id"]
    criou = any(r["tabela"] == "eventos" and r["acao"] == "inserir" for r in faixa)
    evento_sai = criou and con.execute("SELECT 1 FROM leads WHERE evento_id = ?", (evento,)).fetchone() is None
    con.execute("DELETE FROM planilhas WHERE impressao = ? AND evento_id = ?", (imp["impressao"], evento))
    if evento_sai:
        for tabela in ("evento_vendedores", "campos_evento", "etapas", "planilhas"):
            con.execute(f"DELETE FROM {tabela} WHERE evento_id = ?", (evento,))
        con.execute("DELETE FROM eventos WHERE id = ?", (evento,))
    return {"saem": len(saem), "pessoas": pessoas, "completados": completados, "ficam": ficam, "evento_sai": evento_sai}


def desfazer_importacao(con, quem, importacao, simular=False):
    """22.2 e 22.3: desfaz uma lista. simular=True faz tudo e desfaz no fim, para a confirmação dizer o que sai."""
    try:
        with escrita(con, _autor(con, quem)):
            _so_administrador(con, quem, "desfazer uma lista")
            imp = con.execute("SELECT * FROM importacoes WHERE id = ?", (importacao,)).fetchone()
            if imp is None:
                raise Recusado("esta lista não existe (as de antes da 2.1 não se desfazem)")
            if imp["desfeita"]:
                raise Recusado(f"esta lista já foi desfeita, em {_data_br(imp['desfeita'])}")
            _evento_gravavel(con, imp["evento_id"])
            rel = _desfazer(con, imp)
            if simular:
                raise _Simulacao(rel)
            con.execute("UPDATE importacoes SET desfeita = ? WHERE id = ?",
                        (datetime.now(FUSO_BRASILIA).strftime("%Y-%m-%dT%H:%M:%S"), importacao))
            _registrar_correcao(con, quem, "desfazer", evento=imp["evento_id"],
                                antes={"lista": imp["quando"], "saem": rel["saem"], "ficam": len(rel["ficam"])})
        return rel
    except _Simulacao as s:
        return s.relatorio


def pode_carregar_lote(con, quem):
    """E4 (Ricardo, 30/11/2026: "Yes, go with that"): o lote entra só pela conta que está na configuração "lote" (a
    dele), nem pelos outros Administradores; sem a configuração, por ninguém. A tela não existe e o texto não diz de
    onde vem o lote (discreto). Recusado quando esta conta não pode."""
    r = con.execute("SELECT valor FROM config WHERE chave = 'lote'").fetchone()
    if r is None or json.loads(r["valor"]).get("quem") != quem:
        raise Recusado("este lote não pode ser carregado por esta conta")
    _pode_escrever(con, quem)


def _detalhe_desfazer(c):
    a = json.loads(c["antes"])
    n, k = a["saem"], a["ficam"]
    texto = f"Lista de {_quando_curto(a['lista'])}: {n} lead{'s' if n != 1 else ''} saí{'ram' if n != 1 else 'u'}"
    return texto + (f", {k} ficaram (trabalhados)" if k > 1 else ", 1 ficou (trabalhado)" if k == 1 else "")


# Quando a etapa de cada lead mudou pela última vez ("Pedem retorno", v1.2). A troca não conta: ela só copiou as etapas
# de hoje, e a hora de verdade veio em extras._v151.etapa_desde.
SQL_ETAPA_DESDE = (
    "SELECT registro, max(quando) FROM alteracoes WHERE tabela = 'leads' AND autor NOT LIKE 'troca (%' "
    "AND (acao = 'inserir' OR (acao = 'alterar' AND json_extract(antes, '$.etapa') IS DISTINCT FROM json_extract(depois, '$.etapa'))) "
    "GROUP BY registro")
# D2: quando cada evento foi arquivado pela última vez, do registro de alterações (a tabela não guarda a data)
SQL_ARQUIVADO_EM = (
    "SELECT registro, max(quando) FROM alteracoes WHERE tabela = 'eventos' AND CAST(json_extract(depois, '$.arquivado') AS TEXT) = '1' "
    "AND CAST(json_extract(antes, '$.arquivado') AS TEXT) IS DISTINCT FROM '1' GROUP BY registro")
# D3: quando cada pessoa saiu da Equipe ("Saíram da equipe: X (em dd/mm/aaaa)"), do mesmo registro
SQL_SAIU_EM = (
    "SELECT registro, max(quando) FROM alteracoes WHERE tabela = 'equipe' AND CAST(json_extract(depois, '$.ativo') AS TEXT) = '0' "
    "AND CAST(json_extract(antes, '$.ativo') AS TEXT) IS DISTINCT FROM '0' GROUP BY registro")


def dados(con, quem, _visor=None):
    """Tudo o que a página mostra a `quem`, num instante só. Os leads pessoais seguem D5 e D7 (Somente leitura recebe
    só os totais por etapa); quem registrou cada contato sai como nas telas (v1.3), nunca como está na base."""
    # shortcut: o que Somente leitura vê dos leads de evento (telefone, e-mail, notas) é decidido com o login da 2.1;
    # na 2.0 só Ricardo usa o app. A visão dos colegas de hoje esconde os três.
    with leitura(con):
        eu = _visor or _membro(con, quem)
        pessoais = set() if _visor else set(leads_pessoais(con, quem))
        desde = dict(con.execute(SQL_ETAPA_DESDE).fetchall())
        leads, ocultos = [], {}
        for r in con.execute("SELECT l.*, p.vendedor_id FROM leads l LEFT JOIN pessoas p ON p.id = l.pessoa_id ORDER BY l.id"):
            if r["evento_id"] is None and r["id"] not in pessoais:
                ocultos[r["etapa"]] = ocultos.get(r["etapa"], 0) + 1
                continue
            extras = json.loads(r["extras"])
            leads.append({**dict(r), "extras": extras,
                          "etapa_desde": desde.get(r["id"]) or extras.get("_v151", {}).get("etapa_desde")})
        vistos = {lead["id"] for lead in leads}
        interacoes = [{**{c: r[c] for c in r.keys() if c not in ("registrado_por", "extras")},
                       "por": _quem_gravou(r["registrado_por"])}
                      for r in con.execute("SELECT * FROM interacoes ORDER BY data, id")
                      if r["lead_id"] in vistos and "_anulado" not in json.loads(r["extras"])]  # E7: anulado não conta
        eventos, arquivado_em = [], dict(con.execute(SQL_ARQUIVADO_EM).fetchall())
        for r in con.execute("SELECT * FROM eventos ORDER BY ano DESC, nome"):
            eventos.append({**dict(r), "arquivado_em": arquivado_em.get(str(r["id"])) if r["arquivado"] else None,
                            "etapas": etapas_do_evento(con, r["id"]),
                            "vendedores": [v[0] for v in con.execute(
                                "SELECT vendedor_id FROM evento_vendedores WHERE evento_id = ? ORDER BY vendedor_id", (r["id"],))],
                            "campos": [{"chave": c["chave"], "rotulo": c["rotulo"], "tipo": c["tipo"],
                                        "opcoes": json.loads(c["opcoes"])} for c in con.execute(
                                "SELECT * FROM campos_evento WHERE evento_id = ? ORDER BY ordem", (r["id"],))]})
        config = {r["chave"]: json.loads(r["valor"]) for r in con.execute("SELECT chave, valor FROM config")}
        if isinstance(config.get("atualizadoPor"), str):  # o carimbo da última atualização, como nas telas (v1.3)
            config["atualizadoPor"] = _quem_gravou(config["atualizadoPor"])
        saiu_em = dict(con.execute(SQL_SAIU_EM).fetchall())
        return {"eu": dict(eu),
                "equipe": [{**dict(r), "saiu_em": None if r["ativo"] else saiu_em.get(str(r["id"]))}
                           for r in con.execute("SELECT id, nome, papel, ativo, cargo" + (
                               ", email, ultimo_acesso" if _visor is None and _membro(con, quem)["papel"] == "administrador"
                               else "") + " FROM equipe ORDER BY id")],  # 2.1: o e-mail e o acesso, só para o Administrador
                "eventos": eventos, "etapas_padrao": etapas_do_evento(con, None),
                "canais": [r[0] for r in con.execute("SELECT nome FROM canais ORDER BY ordem")],
                "config": config,
                "leads": leads, "interacoes": interacoes,
                "pessoais_por_etapa": ocultos if eu["papel"] == "leitura" else {}}


def dados_somente_leitura(con):
    """O que a visão dos colegas lê: os dados como Somente leitura (D7), para quem entra pelo Azure sem estar na Equipe."""
    return dados(con, None, _visor={"id": 0, "nome": "Somente leitura", "papel": "leitura", "ativo": 1})


def etapa_do_lead(con, lead):
    return con.execute("SELECT etapa FROM leads WHERE id = ?", (lead,)).fetchone()["etapa"]


def contatos_do_lead(con, lead):
    return [dict(r) for r in con.execute("SELECT * FROM interacoes WHERE lead_id = ? ORDER BY data, id", (lead,))]


def lead(con, lead):
    """O lead inteiro, como um dicionário (para as telas e a bancada)."""
    return dict(_lead(con, lead))


def leads_do_evento(con, evento):
    return [r["id"] for r in con.execute("SELECT id FROM leads WHERE evento_id = ? ORDER BY id", (evento,))]


def vendedor_do_lead(con, lead):
    r = con.execute("SELECT p.vendedor_id FROM leads l JOIN pessoas p ON p.id = l.pessoa_id WHERE l.id = ?",
                    (lead,)).fetchone()
    return r["vendedor_id"] if r else None
