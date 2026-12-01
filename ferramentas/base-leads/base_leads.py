"""Base de Leads Zebuembryo: funções comuns (04/11/2026).

conectar()      abre o banco com as regras ligadas (chaves estrangeiras, WAL, espera em bloqueio).
para_formato_app()  devolve o banco no formato do app da versão na nuvem ({colecao: {id: documento}}),
                usado para conferir a importação campo a campo, para a exportação JSON dos backups
                e pelo servidor local do app (servidor-leads).
leitura()       uma leitura consistente: todas as coleções vêm do mesmo instante.
saida_utf8(), dizer()  a saída dos programas em UTF-8 e sem nunca parar o programa (Auditoria 02, A2-C1).

Gravações que o APP pode fazer (servidor-leads), cada uma numa transação só (tudo ou nada):
  app_registrar_interacao()  registro manual de uma conversa + mudança de etapa do lead, juntos
  app_mudar_lead()           muda a etapa de um lead (o único campo que o app altera)
  app_salvar_config()        etapas, prazos e canais das Configurações
Qualquer regra violada levanta Recusado (com a explicação) e nada é gravado. As regras do próprio
banco (schema.sql) continuam valendo por baixo, como última barreira.
"""
import json
import os
import re
import sqlite3
import sys
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

PASTA = Path(__file__).resolve().parent
ESQUEMA = PASTA / "schema.sql"
# A base VIVA do app local. Só passa a existir no dia da troca (importação de uma exportação nova da versão na nuvem).
# Até lá, base-leads.sqlite na mesma pasta é a cópia de segurança da versão na nuvem, e nunca é servida nem alterada.
BASE_VIVA = Path(r"C:\Zebuembryo Loc\02 - Comercial\Leads\Base de Dados\base-leads-viva.sqlite")

# nome no app -> coluna no banco
CAMPOS_LEAD = {
    "nome": "nome", "telefone": "telefone", "ddi": "ddi", "pais": "pais", "origem": "origem",
    "tipo": "tipo", "empresa": "empresa", "email": "email", "etapa": "etapa",
    "descartado": "descartado", "motivoDescarte": "motivo_descarte", "dataEntrada": "data_entrada",
    "proximaAcao": "proxima_acao", "proximaAcaoData": "proxima_acao_data",
    "observacoes": "observacoes", "numOriginal": "num_original", "refOrigem": "ref_origem",
}
# campos que só alguns leads têm no app (só os de tráfego pago): exportados apenas quando existiam
CAMPOS_LEAD_OPCIONAIS = {"dataEntrada", "refOrigem"}
CAMPOS_INTERACAO = {
    "leadId": "lead_id", "data": "data", "canal": "canal", "direcao": "direcao", "resumo": "resumo",
    "etapaNova": "etapa_nova", "registradoPor": "registrado_por", "linha": "linha",
}


def saida_utf8():
    """Saída em UTF-8 que nunca para o programa por causa de um caractere (Auditoria 02, A2-C1).

    Com -I, o Python ignora a configuração da sessão: quando a saída é capturada (num terminal sem console, por
    exemplo), ele escreve no código de página do Windows (cp1252), enquanto a sessão lê UTF-8. Os acentos chegavam
    trocados, e um "→" parava o programa. Aqui a saída passa a UTF-8, e um caractere que não puder ser escrito é
    trocado, nunca levanta erro. Numa janela de console nada muda: o Python já escreve direto na tela.
    """
    for fluxo in (sys.stdout, sys.stderr):
        try:
            fluxo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


def dizer(texto=""):
    """Escreve uma linha na tela. Se a tela ou a sessão falhar (saída fechada), segue em frente: nada do que
    importa (a gravação, o backup) depende de a mensagem ter chegado."""
    try:
        print(texto, flush=True)
    except (OSError, ValueError):
        pass


def fechar_saida():
    """No fim do programa (re-checagem da Auditoria 02, R-2): se a sessão parou de ler a saída, o Python falharia ao
    esvaziá-la ao sair e terminaria com o código 120, embora tudo tenha sido gravado e copiado. Aqui uma saída que não
    aceita mais nada passa a apontar para os.devnull: o código de saída volta a dizer o que o programa fez."""
    for fluxo in (sys.stdout, sys.stderr):
        try:
            fluxo.flush()
        except (OSError, ValueError, AttributeError):
            try:
                os.dup2(os.open(os.devnull, os.O_WRONLY), fluxo.fileno())
            except (OSError, ValueError, AttributeError):
                pass


def conectar(caminho, criar=False):
    caminho = Path(caminho)
    if not criar and not caminho.exists():
        raise FileNotFoundError(f"Banco não encontrado: {caminho}")
    con = sqlite3.connect(caminho, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA busy_timeout = 10000")
    if not criar:
        con.execute("PRAGMA journal_mode = WAL")
    return con


def para_formato_app(con):
    out = {"leads": {}, "interacoes": {}, "config": {}}
    for r in con.execute("SELECT * FROM leads ORDER BY id"):
        doc = {}
        for app, col in CAMPOS_LEAD.items():
            v = r[col]
            if app in CAMPOS_LEAD_OPCIONAIS and v is None:
                continue
            doc[app] = bool(v) if app == "descartado" else v
        doc.update(json.loads(r["extras"]))
        out["leads"][r["id"]] = doc
    for r in con.execute("SELECT * FROM interacoes ORDER BY id"):
        doc = {app: r[col] for app, col in CAMPOS_INTERACAO.items()}
        if doc["etapaNova"] is None:
            doc["etapaNova"] = ""
        if doc["linha"] is None:  # campo ausente no app: continua ausente na volta
            del doc["linha"]
        doc.update(json.loads(r["extras"]))
        out["interacoes"][r["id"]] = doc
    geral = {k["chave"]: json.loads(k["valor"]) for k in con.execute(
        "SELECT chave, valor FROM config WHERE chave IN ('atualizadoPor', 'ultimaAtualizacao', 'prazos')")}
    geral["etapas"] = [dict(cor=r["cor"], descricao=r["descricao"], grupo=r["grupo"], id=r["id"], nome=r["nome"])
                       for r in con.execute("SELECT * FROM etapas ORDER BY ordem")]
    geral["canais"] = [r["nome"] for r in con.execute("SELECT nome FROM canais ORDER BY ordem")]
    out["config"]["geral"] = geral
    return out


# ---------------------------------------------------------------- transações

@contextmanager
def leitura(con):
    """Leitura consistente: tudo o que for lido aqui vem do mesmo instante da base."""
    con.isolation_level = None
    con.execute("BEGIN")
    try:
        yield con
    finally:
        con.execute("COMMIT")


@contextmanager
def escrita(con, autor=None):
    """Transação de escrita: tudo ou nada. BEGIN IMMEDIATE pega a vez de escrever ANTES de conferir,
    então ninguém muda a base entre a conferência e a gravação.

    autor (A2-m1): quem grava, anotado em cada linha do registro de alterações desta transação
    ("app (Ricardo)", "Amy (lote ...)"). Ele vale só dentro da transação: é apagado antes do fim."""
    con.isolation_level = None
    con.execute("BEGIN IMMEDIATE")
    try:
        if autor is not None:
            try:
                con.execute("UPDATE contexto SET autor = ? WHERE id = 1", (autor,))
            except sqlite3.OperationalError:
                raise Recusado("esta base foi criada por uma versão anterior das ferramentas (falta a tabela contexto do "
                               "registro de alterações). Nada foi gravado: importe a exportação de novo") from None
        yield con
        if autor is not None:
            con.execute("UPDATE contexto SET autor = NULL WHERE id = 1")
    except BaseException:
        con.execute("ROLLBACK")
        raise
    con.execute("COMMIT")


# ---------------------------------------------------------------- regras das gravações do app

class Recusado(ValueError):
    """Uma regra recusou a gravação. A mensagem explica o motivo; nada foi gravado."""


# Brasília não tem horário de verão desde 2019: UTC-3 fixo, o mesmo que o esquema usa no registro de alterações
FUSO_BRASILIA = timezone(timedelta(hours=-3))
DATA_HORA = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")
ID_MANUAL = re.compile(r"man-[A-Za-z0-9_-]{1,96}")        # os registros manuais do app: man-<lead>-<data>-<sorte>
ID_LEAD = re.compile(r"[LT][0-9]{3}")
ID_ETAPA = re.compile(r"[a-z0-9_]{1,40}")
COR = re.compile(r"#[0-9a-fA-F]{6}")
GRUPOS = {"base", "andamento", "oportunidade", "encerrado"}
CAMPOS_REGISTRO = set(CAMPOS_INTERACAO)                     # exatamente o que o formulário do app manda
OBRIGATORIOS_REGISTRO = {"leadId", "data", "canal", "direcao", "resumo", "registradoPor"}
CAMPOS_LEAD_APP = {"etapa"}                                 # o app só muda a etapa; o resto do lead é do lote diário
CAMPOS_ETAPA = {"id", "nome", "cor", "grupo", "descricao"}
CAMPOS_CONFIG_APP = {"etapas", "prazos", "canais"}           # o carimbo do lote diário é só da ferramenta dela (A2-M2)
AUTOR_APP = "app (Ricardo)"                                 # o autor das gravações do app no registro de alterações


def agora_brasilia():
    return datetime.now(FUSO_BRASILIA).strftime("%Y-%m-%dT%H:%M")


def _texto(valor, nome, maximo, vazio_ok=True):
    if not isinstance(valor, str):
        raise Recusado(f"{nome}: precisa ser texto")
    if len(valor) > maximo:
        raise Recusado(f"{nome}: passa de {maximo} caracteres")
    if not vazio_ok and not valor.strip():
        raise Recusado(f"{nome}: não pode ficar vazio")
    return valor


def _data_hora(valor):
    if not isinstance(valor, str) or not DATA_HORA.fullmatch(valor):
        raise Recusado("data: use o formato AAAA-MM-DDTHH:MM")
    try:
        datetime.strptime(valor, "%Y-%m-%dT%H:%M")
    except ValueError:
        raise Recusado(f"data: {valor} não existe no calendário") from None
    limite = (datetime.now(FUSO_BRASILIA) + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M")
    if valor > limite:
        raise Recusado("data: não pode estar no futuro (horário de Brasília)")
    return valor


def _so_campos(obj, permitidos, nome, obrigatorios=()):
    if not isinstance(obj, dict):
        raise Recusado(f"{nome}: formato inválido")
    sobra = set(obj) - set(permitidos)
    if sobra:
        raise Recusado(f"{nome}: campos não aceitos: {', '.join(sorted(sobra))}")
    falta = set(obrigatorios) - set(obj)
    if falta:
        raise Recusado(f"{nome}: faltam os campos {', '.join(sorted(falta))}")


def _existe(con, sql, valor):
    return con.execute(sql, (valor,)).fetchone() is not None


def _mudar_etapa(con, lead_id, etapa):
    """Só grava se a etapa realmente muda: repetir não suja o registro de alterações."""
    con.execute("UPDATE leads SET etapa = ? WHERE id = ? AND etapa IS NOT ?", (etapa, lead_id, etapa))


def app_registrar_interacao(con, iid, doc, etapa_lead="", etapa_vista=""):
    """Registro manual feito no app: grava a interação e, se pedido, a nova etapa do lead, na MESMA transação.

    Repetir com o mesmo id (quando a resposta se perdeu) não duplica nada. Só registros manuais (man-...)
    entram por aqui, e um registro manual só pode ser regravado para o mesmo lead. Os registros do lote diário
    (wa-..., lig-...) nunca são alterados pelo app.

    etapa_vista (A2-C3): a etapa que a página mostrava para o lead. Quando o registro muda a etapa, a etapa atual
    do lead precisa ser essa; se mudou nesse meio-tempo (um lote diário, por exemplo), nada é gravado e a página
    pede para conferir e registrar de novo. Exceção: repetir um registro que já entrou inteiro (a resposta se
    perdeu) é aceito, sem mudar nada.
    """
    if not isinstance(iid, str) or not ID_MANUAL.fullmatch(iid):
        raise Recusado("o app só grava registros manuais (identificador man-...)")
    _so_campos(doc, CAMPOS_REGISTRO, "interação", OBRIGATORIOS_REGISTRO)
    lead_id = _texto(doc["leadId"], "leadId", 10, vazio_ok=False)
    data = _data_hora(doc["data"])
    canal = _texto(doc["canal"], "canal", 40, vazio_ok=False)
    direcao = doc["direcao"]
    if direcao not in ("enviada", "recebida"):
        raise Recusado("direcao: use enviada ou recebida")
    resumo = _texto(doc["resumo"], "resumo", 4000, vazio_ok=False)
    etapa_nova = _texto(doc.get("etapaNova", ""), "etapaNova", 40) or None
    registrado_por = _texto(doc["registradoPor"], "registradoPor", 60, vazio_ok=False)
    linha = _texto(doc["linha"], "linha", 40) if "linha" in doc else None
    etapa_lead = _texto(etapa_lead if etapa_lead is not None else "", "etapaLead", 40)
    etapa_vista = _texto(etapa_vista if etapa_vista is not None else "", "etapaVista", 40)
    if etapa_nova and etapa_lead != etapa_nova:
        raise Recusado(f"a nova etapa do lead ({etapa_lead or 'nenhuma'}) não é a etapa nova do registro ({etapa_nova})")

    with escrita(con, AUTOR_APP):
        lead = con.execute("SELECT etapa FROM leads WHERE id = ?", (lead_id,)).fetchone()
        if lead is None:
            raise Recusado(f"o lead {lead_id} não existe na base")
        if not _existe(con, "SELECT 1 FROM canais WHERE nome = ?", canal):
            raise Recusado(f"o canal {canal} não existe nas Configurações")
        for e in (etapa_nova, etapa_lead):
            if e and not _existe(con, "SELECT 1 FROM etapas WHERE id = ?", e):
                raise Recusado(f"a etapa {e} não existe nas Configurações")
        novo = (lead_id, data, canal, direcao, resumo, etapa_nova, registrado_por, linha)
        velho = con.execute("SELECT lead_id, data, canal, direcao, resumo, etapa_nova, registrado_por, linha "
                            "FROM interacoes WHERE id = ?", (iid,)).fetchone()
        repeticao = velho is not None and tuple(velho) == novo and lead["etapa"] == etapa_lead
        if etapa_lead and lead["etapa"] != etapa_vista and not repeticao:
            nome = con.execute("SELECT nome FROM etapas WHERE id = ?", (lead["etapa"],)).fetchone()
            raise Recusado(f"a etapa deste lead mudou para {nome[0] if nome else lead['etapa']} enquanto a ficha estava aberta "
                           "(outra gravação, por exemplo um lote diário). Confira a ficha, que já mostra a etapa atual, e clique "
                           "em Registrar de novo")
        if velho is None:
            con.execute("INSERT INTO interacoes (id, lead_id, data, canal, direcao, resumo, etapa_nova, registrado_por, linha) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", (iid, *novo))
        elif tuple(velho) != novo:
            if velho["lead_id"] != lead_id:
                raise Recusado(f"o registro {iid} é de outro lead")
            con.execute("UPDATE interacoes SET lead_id = ?, data = ?, canal = ?, direcao = ?, resumo = ?, etapa_nova = ?, "
                        "registrado_por = ?, linha = ? WHERE id = ?", (*novo, iid))
        if etapa_lead:
            _mudar_etapa(con, lead_id, etapa_lead)


def app_mudar_lead(con, lead_id, campos):
    """O app só muda a etapa de um lead (botão "refazer só a etapa" e o caminho em duas gravações)."""
    if not isinstance(lead_id, str) or not ID_LEAD.fullmatch(lead_id):
        raise Recusado("identificador de lead inválido")
    _so_campos(campos, CAMPOS_LEAD_APP, "lead", CAMPOS_LEAD_APP)
    etapa = _texto(campos["etapa"], "etapa", 40, vazio_ok=False)
    with escrita(con, AUTOR_APP):
        if not _existe(con, "SELECT 1 FROM leads WHERE id = ?", lead_id):
            raise Recusado(f"o lead {lead_id} não existe na base")
        if not _existe(con, "SELECT 1 FROM etapas WHERE id = ?", etapa):
            raise Recusado(f"a etapa {etapa} não existe nas Configurações")
        _mudar_etapa(con, lead_id, etapa)


def _conferir_etapas(etapas):
    if not isinstance(etapas, list) or not 1 <= len(etapas) <= 30:
        raise Recusado("etapas: informe de 1 a 30 etapas")
    ids = []
    for e in etapas:
        _so_campos(e, CAMPOS_ETAPA, "etapa", ("id", "nome", "grupo"))
        if not isinstance(e["id"], str) or not ID_ETAPA.fullmatch(e["id"]):
            raise Recusado("etapa: identificador inválido")
        _texto(e["nome"], "nome da etapa", 60, vazio_ok=False)
        cor = _texto(e.get("cor", ""), "cor da etapa", 7)
        if cor and not COR.fullmatch(cor):
            raise Recusado(f"cor da etapa {e['nome']}: use o formato #rrggbb")
        if e["grupo"] not in GRUPOS:
            raise Recusado(f"grupo da etapa {e['nome']}: use {', '.join(sorted(GRUPOS))}")
        _texto(e.get("descricao", ""), "descrição da etapa", 300)
        ids.append(e["id"])
    if len(set(ids)) != len(ids):
        raise Recusado("etapas: há identificadores repetidos")


def _conferir_canais(canais):
    if not isinstance(canais, list) or not 1 <= len(canais) <= 20:
        raise Recusado("canais: informe de 1 a 20 canais")
    for c in canais:
        _texto(c, "canal", 40, vazio_ok=False)
    if len(set(canais)) != len(canais):
        raise Recusado("canais: há canais repetidos")


def _conferir_prazos(prazos):
    _so_campos(prazos, {"atencaoDias", "atrasoDias"}, "prazos", {"atencaoDias", "atrasoDias"})
    a, b = prazos["atencaoDias"], prazos["atrasoDias"]
    if not all(isinstance(x, int) and not isinstance(x, bool) for x in (a, b)) or not (1 <= a <= 90 and 1 <= b <= 180):
        raise Recusado("prazos: atenção de 1 a 90 dias e atraso de 1 a 180 dias, em números inteiros")
    if b <= a:
        raise Recusado("prazos: o prazo de atraso deve ser maior que o de atenção")


def _guardar_config(con, chave, valor):
    con.execute("INSERT INTO config (chave, valor) VALUES (?, ?) ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor "
                "WHERE valor IS NOT excluded.valor", (chave, json.dumps(valor, ensure_ascii=False)))


def app_salvar_config(con, campos):
    """Configurações do app: só etapas, prazos e canais. O carimbo da última atualização do lote diário (ultimaAtualizacao,
    atualizadoPor) é recusado: só a ferramenta do lote diário o grava, e ele mantém os lotes em ordem (A2-M2).
    Uma etapa ou um canal em uso não pode sair da lista: a gravação inteira é recusada e nada muda."""
    _so_campos(campos, CAMPOS_CONFIG_APP, "configurações")
    if not campos:
        raise Recusado("configurações: nada para salvar")
    if "etapas" in campos:
        _conferir_etapas(campos["etapas"])
    if "canais" in campos:
        _conferir_canais(campos["canais"])
    if "prazos" in campos:
        _conferir_prazos(campos["prazos"])

    with escrita(con, AUTOR_APP):
        if "etapas" in campos:
            atuais = {r["id"]: r for r in con.execute("SELECT id, nome, descricao, cor, grupo, ordem FROM etapas").fetchall()}
            final = {e["id"]: (e["nome"], e.get("descricao", ""), e.get("cor", ""), e["grupo"], i) for i, e in enumerate(campos["etapas"], 1)}
            for sid, r in atuais.items():
                if sid in final:
                    continue
                n_leads = con.execute("SELECT count(*) FROM leads WHERE etapa = ?", (sid,)).fetchone()[0]
                n_ints = con.execute("SELECT count(*) FROM interacoes WHERE etapa_nova = ?", (sid,)).fetchone()[0]
                if n_leads or n_ints:
                    raise Recusado(f"a etapa {r['nome']} não pode sair: está em uso por {n_leads} lead(s) e {n_ints} interação(ões)")
                con.execute("DELETE FROM etapas WHERE id = ?", (sid,))
            _gravar_so_o_que_muda(con, "etapas", "id", ("nome", "descricao", "cor", "grupo", "ordem"), atuais, final)
        if "canais" in campos:
            atuais = {r["nome"]: r for r in con.execute("SELECT nome, ordem FROM canais").fetchall()}
            final = {c: (i,) for i, c in enumerate(campos["canais"], 1)}
            for nome in atuais:
                if nome in final:
                    continue
                n = con.execute("SELECT count(*) FROM interacoes WHERE canal = ?", (nome,)).fetchone()[0]
                if n:
                    raise Recusado(f"o canal {nome} não pode sair: está em uso por {n} interação(ões)")
                con.execute("DELETE FROM canais WHERE nome = ?", (nome,))
            _gravar_so_o_que_muda(con, "canais", "nome", ("ordem",), atuais, final)
        if "prazos" in campos:
            _guardar_config(con, "prazos", campos["prazos"])


def _gravar_so_o_que_muda(con, tabela, chave, colunas, atuais, final):
    """Grava em etapas/canais só as linhas que mudam, para o registro de alterações mostrar só o que mudou (A2-m1).
    A ordem é única: quem muda de lugar passa antes por um lugar provisório (o negativo do lugar final), e só então
    vai para o lugar certo. As linhas que ficam como estavam não são tocadas."""
    sql_cols = ", ".join(colunas)
    mudam_de_lugar = [k for k, v in final.items() if k in atuais and atuais[k]["ordem"] != v[-1]]
    for k in mudam_de_lugar:
        con.execute(f"UPDATE {tabela} SET ordem = ? WHERE {chave} = ?", (-final[k][-1], k))
    for k, v in final.items():
        if k not in atuais:
            con.execute(f"INSERT INTO {tabela} ({chave}, {sql_cols}) VALUES (?, {', '.join('?' * len(colunas))})", (k, *v))
        elif tuple(atuais[k][c] for c in colunas) != v or k in mudam_de_lugar:
            con.execute(f"UPDATE {tabela} SET {', '.join(c + ' = ?' for c in colunas)} WHERE {chave} = ?", (*v, k))
