"""Atualização diária na Base de Leads (04/11/2026; correções da Auditoria 02 em 04/11/2026).

Uso:
  python -I aplicar_lote.py <banco.sqlite> <lote.json>              SIMULAÇÃO: mostra tudo o que mudaria; a base não muda
  python -I aplicar_lote.py <banco.sqlite> <lote.json> --aplicar    grava tudo numa transação só e faz o backup

O lote é um arquivo JSON (UTF-8) no mesmo formato da exportação do app:
  "por":                quem atualizou (ex.: "Amy")                               obrigatório
  "carimbo":            quando, "AAAA-MM-DDTHH:MM", horário de Brasília             obrigatório; vira o "Atualizado por" do app
  "leadsNovos":         {"T138": {lead completo}}
  "leadsAlterar":       {"T083": {só os campos que mudam}}
  "interacoesNovas":    {"wa-T083-202611051010": {interação completa}}
  "interacoesCorrigir": {"wa-T001-202610221455": {só os campos que mudam}}

Regras. Qualquer erro recusa o lote INTEIRO, com a lista de todos os erros, e nada é gravado:
  - o carimbo não pode estar no futuro nem ser anterior ao carimbo atual da base (os lotes entram em ordem);
  - lead novo: identificador L000/T000 livre e todos os campos; telefone +<país><número>, só dígitos;
    telefone já cadastrado só entra com "telefoneRepetidoDe" dizendo exatamente de quais leads;
  - telefone alterado: não pode acabar igual ao de outro lead, contando a base e o lote inteiro (A2-M5);
  - origem: só as que já estão na base, escritas exatamente igual. Uma lista nova de leads precisa de
    "origemNova": true no lead; uma origem que só difere de outra em maiúsculas, acentos ou espaços é sempre
    recusada (A2-M6);
  - interação nova: identificador wa-/lig-/em-/pre-/nota-<lead>-<AAAAMMDDHHMM>, coerente com o lead, a data e o canal;
    uma nota (nota-, canal Nota: a conclusão ou classificação do Ricardo, sem mensagem; Ricardo, 09/11/2026) vai como "enviada" e sem linha de WhatsApp;
    data real e nunca no futuro; lead, canal e etapa existentes; resumo preenchido;
  - correção de data ou de canal: o identificador passa a ser o que a regra dá para o registro corrigido (a letra
    do fim, como o "r" de resposta, continua). Se esse identificador já existir, o lote é recusado (A2-M4);
  - os registros manuais do Ricardo (man-...) não são corrigidos por aqui. A única exceção (Ricardo, 09/11/2026: "Note
    type in the app"): o canal passar a Nota, quando o registro era uma classificação ou comentário dele sem mensagem.
    Nada mais muda (o texto dele, a data, a direção, a etapa), e o identificador continua o mesmo;
  - uma interação com mudança de etapa muda também a etapa do lead (vale a mais recente do lote), a menos que seja
    anterior a uma mudança de etapa que já está na base: aí só avisa;
  - correção de etapa no histórico (A2-M3): se a etapa do lead veio da última mudança de etapa do histórico e a
    correção muda essa última mudança, o lead acompanha. Se a etapa do lead veio de outro jeito, ela fica e a prévia
    avisa. Tirar a etapa da mudança de onde veio a etapa do lead exige a etapa certa em leadsAlterar, no mesmo lote;
  - tudo numa transação: entra tudo ou nada. As regras do banco (schema.sql) continuam valendo por baixo.
A simulação roda exatamente a mesma gravação e a desfaz no fim: o que ela aprova, o banco também aprova.

A prévia (A2-M1) mostra cada campo por inteiro, como será gravado (textos entre aspas: espaços e quebras de linha
ficam visíveis). Ela fica salva ao lado do lote: <lote>.simulacao.txt na simulação (refeita a cada simulação) e
<lote>.gravado.txt depois de gravar (nunca sobrescrito). Na tela, uma prévia muito longa aparece só no começo;
os avisos e o resultado sempre aparecem.
"""
import argparse
import hashlib
import json
import re
import sqlite3
import sys
import unicodedata
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import base_leads as bl  # noqa: E402

SECOES = {"por", "carimbo", "leadsNovos", "leadsAlterar", "interacoesNovas", "interacoesCorrigir"}
ID_LEAD = re.compile(r"[LT]\d{3}")
TELEFONE = re.compile(r"\+\d{8,15}")
DDI = re.compile(r"\+\d{1,4}")
DATA = re.compile(r"\d{4}-\d{2}-\d{2}")
ID_AMY = re.compile(r"(wa|lig|em|pre|nota)-([LT]\d{3})-(\d{12})([a-z]?)")
CANAL_DO_PREFIXO = {"wa": "WhatsApp", "lig": "Ligação", "em": "E-mail", "pre": "Presencial", "nota": "Nota"}
PREFIXO_DO_CANAL = {canal: prefixo for prefixo, canal in CANAL_DO_PREFIXO.items()}
CAMPOS_LEAD_OBRIGATORIOS = {"nome", "telefone", "ddi", "pais", "origem", "tipo", "empresa", "email", "etapa", "descartado",
                            "motivoDescarte", "proximaAcao", "proximaAcaoData", "observacoes", "numOriginal"}
CAMPOS_LEAD_AMY = CAMPOS_LEAD_OBRIGATORIOS | {"dataEntrada", "refOrigem"}
DECLARACOES_LEAD = {"telefoneRepetidoDe", "origemNova"}  # declarações para a conferência: nunca são gravadas
CAMPOS_INTERACAO = set(bl.CAMPOS_INTERACAO)
CAMPOS_CORRIGIVEIS = {"data", "canal", "direcao", "resumo", "etapaNova", "linha"}
# O canal das notas do Ricardo (09/11/2026), comparado sem maiúsculas e sem espaços nas pontas. A mesma regra está em
# painel-diario\gerar_painel.py (CANAL_NOTA) e no app v1.4 (isNota): mudando uma, mudam as três.
CANAL_NOTA = "nota"
ROTULOS_LEAD = {"nome": "nome", "telefone": "telefone", "ddi": "ddi", "pais": "país", "origem": "origem", "tipo": "tipo",
                "empresa": "empresa", "email": "e-mail", "etapa": "etapa", "descartado": "descartado",
                "motivoDescarte": "motivo do descarte", "proximaAcao": "próxima ação", "proximaAcaoData": "data da próxima ação",
                "observacoes": "observações", "dataEntrada": "data de entrada", "refOrigem": "referência da origem",
                "numOriginal": "nº original"}
ROTULOS_INTERACAO = {"leadId": "lead", "data": "data", "canal": "canal", "direcao": "direção", "etapaNova": "etapa nova",
                     "linha": "linha", "registradoPor": "registrado por", "resumo": "resumo"}
LIMITE_TELA = 20000  # caracteres de prévia na tela; a janela mostra uns 30.000. O arquivo da prévia sempre tem tudo


class LoteRecusado(Exception):
    def __init__(self, erros):
        super().__init__(f"{len(erros)} erro(s)")
        self.erros = erros


class _Simulacao(Exception):
    """Interrompe a transação no fim da simulação: o banco desfaz tudo."""


def _sem_chaves_repetidas(pares):
    d = {}
    for k, v in pares:
        if k in d:
            raise ValueError(f"a chave {k!r} aparece duas vezes")
        d[k] = v
    return d


def ler_lote(caminho):
    bruto = Path(caminho).read_bytes()
    try:
        lote = json.loads(bruto.decode("utf-8-sig"), object_pairs_hook=_sem_chaves_repetidas)
    except (UnicodeDecodeError, ValueError) as e:
        raise LoteRecusado([f"o arquivo não é um JSON válido em UTF-8: {e}"]) from None
    return lote, hashlib.sha256(bruto).hexdigest()


def _data_valida(s):
    if not isinstance(s, str) or not DATA.fullmatch(s):
        return False
    try:
        datetime.strptime(s, "%Y-%m-%d")
        return True
    except ValueError:
        return False


def _data_hora_valida(s):
    if not isinstance(s, str) or not bl.DATA_HORA.fullmatch(s):
        return False
    try:
        datetime.strptime(s, "%Y-%m-%dT%H:%M")
        return True
    except ValueError:
        return False


def _limite_futuro():
    return (datetime.now(bl.FUSO_BRASILIA) + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M")


# ------------------------------------------------------------------ a prévia exata (A2-M1)

def _visivel(c):
    """Falso para o que não se vê ou se confunde com um espaço comum: controles, caracteres de formatação (como o espaço
    de largura zero U+200B), separadores de linha e de parágrafo, e todo espaço que não é o espaço comum (como o não
    separável U+00A0). Eles chegam com texto copiado do WhatsApp ou da web (re-checagem da Auditoria 02, R-6)."""
    cat = unicodedata.category(c)
    return not (cat in ("Cc", "Cf", "Cs", "Co", "Cn", "Zl", "Zp") or (cat == "Zs" and c != " "))


def _exato(v):
    """O valor exatamente como será gravado: textos entre aspas, com espaços e quebras de linha visíveis. O que não se vê
    aparece como código (\\u200b, \\u00a0...), para a prévia nunca esconder uma mudança (R-6)."""
    if v is None:
        return "(nada)"
    return "".join(c if _visivel(c) else (f"\\u{ord(c):04x}" if ord(c) <= 0xFFFF else f"\\U{ord(c):08x}")
                   for c in json.dumps(v, ensure_ascii=False))


def _onde_difere(a, b):
    """A posição (contando de 1) do primeiro caractere em que dois textos diferem."""
    return next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b))) + 1


def _mudanca(rotulo, antes, depois, mostrar=_exato):
    """As linhas da prévia para um campo que muda: o valor inteiro, antes e depois; num texto longo, onde muda.
    Se os dois valores pareceriam iguais na tela (o mesmo acento escrito de dois jeitos, por exemplo), mostra os dois
    em códigos, com um aviso (R-6)."""
    a, d = mostrar(antes), mostrar(depois)
    parecem_iguais = antes != depois and unicodedata.normalize("NFC", a) == unicodedata.normalize("NFC", d)
    if parecem_iguais:
        a, d = json.dumps(antes, ensure_ascii=True), json.dumps(depois, ensure_ascii=True)
    linhas = [f"    {rotulo}: {a} → {d}"] if len(a) + len(d) <= 100 else [f"    {rotulo}, antes:  {a}", f"    {rotulo}, depois: {d}"]
    if parecem_iguais:
        linhas.append("      (na tela os dois pareceriam iguais: a diferença está na forma de escrever as letras; veja os códigos)")
    if isinstance(antes, str) and isinstance(depois, str) and max(len(antes), len(depois)) > 40:
        linhas.append(f"      (o texto muda a partir do caractere {_onde_difere(antes, depois)})")
    return linhas


def _chave_origem(s):
    """A origem sem acentos, maiúsculas nem espaços sobrando: duas origens com a mesma chave são a mesma escrita de outro jeito."""
    sem_acento = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    return " ".join(sem_acento.casefold().split())


# ------------------------------------------------------------------ conferências de campos

def _conferir_campos_lead(d, onde, erros, etapas):
    def e(msg):
        erros.append(f"{onde}: {msg}")

    def texto(k, maximo, vazio=True):
        v = d[k]
        if not isinstance(v, str):
            e(f"{k} precisa ser texto")
        elif len(v) > maximo:
            e(f"{k} passa de {maximo} caracteres")
        elif not vazio and not v.strip():
            e(f"{k} não pode ficar vazio")

    limites = {"nome": 120, "pais": 60, "tipo": 40, "empresa": 120, "motivoDescarte": 300, "proximaAcao": 300,
               "observacoes": 4000, "refOrigem": 200}
    for k in d:
        if k in limites:
            texto(k, limites[k])
        elif k == "origem":
            texto(k, 80, vazio=False)
        elif k == "telefone":
            if not isinstance(d[k], str) or (d[k] and not TELEFONE.fullmatch(d[k])):
                e("telefone: use +<código do país><número>, só dígitos (ex.: +573000000000), ou deixe vazio")
        elif k == "ddi":
            if not isinstance(d[k], str) or (d[k] and not DDI.fullmatch(d[k])):
                e("ddi: use + e de 1 a 4 dígitos (ex.: +57), ou deixe vazio")
        elif k == "email":
            texto(k, 120)
            if isinstance(d[k], str) and d[k] and ("@" not in d[k] or " " in d[k].strip()):
                e("email inválido")
        elif k == "etapa":
            if d[k] not in etapas:
                e(f"a etapa {d[k]!r} não existe nas Configurações")
        elif k == "descartado":
            if not isinstance(d[k], bool):
                e("descartado: use true ou false")
        elif k in ("dataEntrada", "proximaAcaoData"):
            if not isinstance(d[k], str) or (d[k] and not _data_valida(d[k])):
                e(f"{k}: use AAAA-MM-DD (uma data real) ou deixe vazio")
        elif k == "numOriginal":
            if d[k] is not None and (not isinstance(d[k], int) or isinstance(d[k], bool) or d[k] < 0):
                e("numOriginal: use um número inteiro")


def _so_canal_nota(d):
    """A única correção aceita num registro manual do Ricardo (09/11/2026): o canal passar a Nota, e nada mais."""
    return isinstance(d, dict) and set(d) == {"canal"} and _e_canal_nota(d["canal"])


def _e_canal_nota(canal):
    return isinstance(canal, str) and canal.strip().casefold() == CANAL_NOTA


def _conferir_campos_interacao(d, onde, erros, etapas, canais, canal_final=None):
    def e(msg):
        erros.append(f"{onde}: {msg}")
    if "data" in d and not _data_hora_valida(d["data"]):
        e("data: use AAAA-MM-DDTHH:MM, uma data e hora reais")
    elif "data" in d and d["data"] > _limite_futuro():
        e("data: não pode estar no futuro (horário de Brasília)")
    if "canal" in d and d["canal"] not in canais:
        e(f"o canal {d['canal']!r} não existe nas Configurações")
    if "direcao" in d and d["direcao"] not in ("enviada", "recebida"):
        e("direcao: use enviada ou recebida")
    if "resumo" in d and (not isinstance(d["resumo"], str) or not d["resumo"].strip() or len(d["resumo"]) > 4000):
        e("resumo: escreva o resumo (até 4000 caracteres)")
    if "etapaNova" in d and d["etapaNova"] not in ("", *etapas):
        e(f"a etapa {d['etapaNova']!r} não existe nas Configurações")
    if "registradoPor" in d and (not isinstance(d["registradoPor"], str) or not d["registradoPor"].strip() or len(d["registradoPor"]) > 60):
        e("registradoPor: diga quem registrou")
    # uma nota não tem linha de WhatsApp (09/11/2026): a regra da linha vale só para as mensagens. Numa correção, conta o
    # canal com que o registro fica (canal_final)
    nota = _e_canal_nota(canal_final if canal_final is not None else d.get("canal"))
    if "linha" in d and not nota and (not isinstance(d["linha"], str) or not d["linha"].strip() or len(d["linha"]) > 40):
        e("linha: diga em qual linha de WhatsApp foi a conversa (ex.: Pessoal)")


# ------------------------------------------------------------------ o lote

def _ler_base(con):
    leads = {r["id"]: dict(r) for r in con.execute("SELECT * FROM leads")}
    ints = {r["id"]: dict(r) for r in con.execute("SELECT * FROM interacoes")}
    etapas = {r["id"]: r["nome"] for r in con.execute("SELECT id, nome FROM etapas")}
    canais = {r["nome"] for r in con.execute("SELECT nome FROM canais")}
    cfg = {r["chave"]: json.loads(r["valor"]) for r in con.execute("SELECT chave, valor FROM config")}
    return leads, ints, etapas, canais, cfg


def conferir_e_gravar(con, lote, simular=True, autor=None):
    """Confere o lote inteiro e grava numa transação. Devolve (linhas da prévia, avisos, alterações antes/depois).
    Na simulação grava, confere e desfaz tudo no fim. Levanta LoteRecusado com todos os erros.
    autor: quem grava, para o registro de alterações (A2-m1); processar() usa "<por> (lote <impressão digital>)"."""
    resumo, avisos = [], []
    if autor is None:
        por = lote.get("por") if isinstance(lote, dict) else None
        autor = f"{por if isinstance(por, str) and por.strip() else '?'} (lote)"
    if not con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'contexto'").fetchone():
        raise LoteRecusado(["esta base foi criada por uma versão anterior das ferramentas (sem o registro de alterações "
                            "completo). Nada foi gravado: importe a exportação de novo"])
    with bl.escrita(con, autor[:120]):
        leads, ints, etapas, canais, cfg = _ler_base(con)
        n_antes = con.execute("SELECT coalesce(max(n), 0) FROM alteracoes").fetchone()[0]
        erros = []
        if not isinstance(lote, dict):
            raise LoteRecusado(["o lote precisa ser um objeto JSON"])
        sobra = set(lote) - SECOES
        if sobra:
            erros.append(f"seções desconhecidas: {', '.join(sorted(sobra))}")
        por, carimbo = lote.get("por"), lote.get("carimbo")
        if not isinstance(por, str) or not por.strip() or len(por) > 60:
            erros.append("por: diga quem fez a atualização (ex.: Ricardo)")
        if not _data_hora_valida(carimbo):
            erros.append("carimbo: use AAAA-MM-DDTHH:MM")
        else:
            if carimbo > _limite_futuro():
                erros.append("carimbo: não pode estar no futuro (horário de Brasília)")
            atual = cfg.get("ultimaAtualizacao") or ""
            if atual and carimbo < atual:
                erros.append(f"carimbo {carimbo} é anterior ao da base ({atual}): os lotes entram em ordem")
        secao = {k: lote.get(k, {}) for k in ("leadsNovos", "leadsAlterar", "interacoesNovas", "interacoesCorrigir")}
        for k, v in secao.items():
            if not isinstance(v, dict):
                erros.append(f"{k} precisa ser um objeto {{identificador: dados}}")
                secao[k] = {}
        alterar = secao["leadsAlterar"]

        def mostrar_etapa(x):
            return f"{etapas.get(x, x)} ({x})" if x else "(nenhuma)"

        def etapa_explicita(lid):
            d = alterar.get(lid)
            return d.get("etapa") if isinstance(d, dict) else None

        # ---- telefones como ficarão depois das alterações do lote (A2-M5); os leads novos entram ao serem conferidos
        telefones = {}
        for lid, l in leads.items():
            t = l["telefone"]
            if isinstance(alterar.get(lid), dict) and isinstance(alterar[lid].get("telefone"), str):
                t = alterar[lid]["telefone"]
            if t:
                telefones.setdefault(t, set()).add(lid)

        # ---- origens (A2-M6): só as da base, escritas igual; uma lista nova precisa ser declarada
        origens = {l["origem"] for l in leads.values() if l["origem"]}
        novas_origens = set()

        def conferir_origem(onde, d):
            o, declarada = d.get("origem"), d.get("origemNova")
            if "origemNova" in d and declarada is not True:
                erros.append(f"{onde}: origemNova: use true (ou tire o campo)")
                return
            if "origemNova" in d and "origem" not in d:
                erros.append(f"{onde}: origemNova só vale junto com a origem")
                return
            if not isinstance(o, str) or not o.strip() or len(o) > 80:
                return  # o erro de formato já foi anotado
            if o in origens:
                if declarada:
                    erros.append(f"{onde}: origemNova informada, mas a origem {o!r} já existe na base")
                return
            parecidas = sorted(x for x in origens | novas_origens if x != o and _chave_origem(x) == _chave_origem(o))
            if parecidas:
                erros.append(f"{onde}: a origem {o!r} parece {parecidas[0]!r} escrita de outro jeito: use exatamente {parecidas[0]!r}")
            elif not declarada:
                erros.append(f"{onde}: a origem {o!r} não existe na base (as origens são: {', '.join(sorted(origens))}). "
                             "Se for mesmo uma lista nova de leads, diga \"origemNova\": true neste lead")
            else:
                novas_origens.add(o)
                avisos.append(f"{onde}: origem NOVA {o!r}, declarada no lote (uma lista nova de leads)")

        # ---- leads novos
        for lid, d in secao["leadsNovos"].items():
            onde = f"lead novo {lid}"
            if not ID_LEAD.fullmatch(lid):
                erros.append(f"{onde}: identificador inválido (use L000 ou T000)")
                continue
            if lid in leads:
                erros.append(f"{onde}: já existe na base")
                continue
            if not isinstance(d, dict):
                erros.append(f"{onde}: precisa ser um objeto")
                continue
            dados = {k: v for k, v in d.items() if k not in DECLARACOES_LEAD}
            if set(dados) - CAMPOS_LEAD_AMY:
                erros.append(f"{onde}: campos não aceitos: {', '.join(sorted(set(dados) - CAMPOS_LEAD_AMY))}")
            if CAMPOS_LEAD_OBRIGATORIOS - set(dados):
                erros.append(f"{onde}: faltam os campos {', '.join(sorted(CAMPOS_LEAD_OBRIGATORIOS - set(dados)))}")
            _conferir_campos_lead({k: v for k, v in dados.items() if k in CAMPOS_LEAD_AMY}, onde, erros, etapas)
            conferir_origem(onde, d)
            tel, ddi = dados.get("telefone"), dados.get("ddi")
            if isinstance(tel, str) and isinstance(ddi, str) and tel and ddi and not tel.startswith(ddi):
                erros.append(f"{onde}: o telefone não começa com o ddi {ddi}")
            if isinstance(tel, str) and tel:
                donos = telefones.get(tel, set())
                declarado = d.get("telefoneRepetidoDe")
                declarado = set(declarado) if isinstance(declarado, list) else {declarado} if isinstance(declarado, str) else set()
                if donos and declarado != donos:
                    erros.append(f"{onde}: o telefone já é de {', '.join(sorted(donos))}. Se for mesmo outra pessoa ou um "
                                 f"cadastro repetido de propósito, diga \"telefoneRepetidoDe\": {sorted(donos)}")
                elif not donos and declarado:
                    erros.append(f"{onde}: telefoneRepetidoDe informado, mas o telefone não está em nenhum lead")
                elif donos:
                    avisos.append(f"{onde}: telefone repetido de {', '.join(sorted(donos))}, declarado no lote")
                telefones.setdefault(tel, set()).add(lid)
            if lid[0] == "T":
                maior = max([int(i[1:]) for i in leads if i[0] == "T"] or [0])
                if int(lid[1:]) != maior + 1 and not any(i[0] == "T" and int(i[1:]) == int(lid[1:]) - 1 for i in secao["leadsNovos"]):
                    avisos.append(f"{onde}: não é o próximo número da sequência (o maior T na base é T{maior:03d})")

        # ---- leads a alterar
        for lid, d in alterar.items():
            onde = f"lead {lid}"
            if lid not in leads:
                erros.append(f"{onde}: não existe na base")
                continue
            if not isinstance(d, dict) or not d:
                erros.append(f"{onde}: diga quais campos mudam")
                continue
            campos = {k: v for k, v in d.items() if k != "origemNova"}
            if set(campos) - CAMPOS_LEAD_AMY:
                erros.append(f"{onde}: campos não aceitos: {', '.join(sorted(set(campos) - CAMPOS_LEAD_AMY))}")
            _conferir_campos_lead({k: v for k, v in campos.items() if k in CAMPOS_LEAD_AMY}, onde, erros, etapas)
            if "origem" in d or "origemNova" in d:
                conferir_origem(onde, d)
            if "telefone" in d or "ddi" in d:
                novo = {"telefone": leads[lid]["telefone"], "ddi": leads[lid]["ddi"], **{k: d[k] for k in ("telefone", "ddi") if k in d}}
                if isinstance(novo["telefone"], str) and isinstance(novo["ddi"], str) and novo["telefone"] and novo["ddi"] \
                        and not novo["telefone"].startswith(novo["ddi"]):
                    erros.append(f"{onde}: o telefone não começa com o ddi {novo['ddi']}")
                t = d.get("telefone")
                if isinstance(t, str) and t and t != leads[lid]["telefone"]:
                    outros = telefones.get(t, set()) - {lid}  # a base depois do lote inteiro, com os leads novos (A2-M5)
                    if outros:
                        erros.append(f"{onde}: o telefone novo já é de {', '.join(sorted(outros))} (contando a base e este lote)")

        # ---- interações novas
        ids_novos_leads = set(secao["leadsNovos"])
        for iid, d in secao["interacoesNovas"].items():
            onde = f"interação nova {iid}"
            m = ID_AMY.fullmatch(iid)
            if not m:
                erros.append(f"{onde}: identificador inválido (use wa-/lig-/em-/pre-/nota-<lead>-<AAAAMMDDHHMM>)")
                continue
            if iid in ints:
                erros.append(f"{onde}: já existe na base (para mudar um registro, use interacoesCorrigir)")
                continue
            if not isinstance(d, dict):
                erros.append(f"{onde}: precisa ser um objeto")
                continue
            if set(d) != CAMPOS_INTERACAO:
                falta, sobra = CAMPOS_INTERACAO - set(d), set(d) - CAMPOS_INTERACAO
                erros.append(f"{onde}: " + "; ".join(x for x in (falta and f"faltam {', '.join(sorted(falta))}",
                                                                 sobra and f"campos não aceitos: {', '.join(sorted(sobra))}") if x))
                continue
            if d["leadId"] not in leads and d["leadId"] not in ids_novos_leads:
                erros.append(f"{onde}: o lead {d['leadId']} não existe")
            if m.group(2) != d["leadId"]:
                erros.append(f"{onde}: o identificador é do lead {m.group(2)}, mas a interação diz {d['leadId']}")
            if isinstance(d["data"], str) and m.group(3) != re.sub(r"\D", "", d["data"]):
                erros.append(f"{onde}: a data do identificador não é a da interação ({d['data']})")
            if CANAL_DO_PREFIXO[m.group(1)] != d["canal"]:
                erros.append(f"{onde}: o prefixo {m.group(1)}- é de {CANAL_DO_PREFIXO[m.group(1)]}, mas o canal é {d['canal']}")
            if m.group(1) == "nota":  # uma nota não é mensagem: sempre "enviada" e sem linha de WhatsApp
                if d["direcao"] != "enviada":
                    erros.append(f"{onde}: uma nota vai com direcao \"enviada\" (nenhuma mensagem saiu nem chegou)")
                if d["linha"] != "":
                    erros.append(f"{onde}: uma nota não tem linha de WhatsApp (linha \"\")")
            _conferir_campos_interacao(d, onde, erros, etapas, canais)

        # ---- interações a corrigir
        renomear = {}  # identificador antigo -> novo, quando a data ou o canal mudam (A2-M4)
        tomados = {}   # identificador novo -> correção que o tomou, para achar colisões dentro do lote
        corr_ok = {}   # correções sem erro (para a etapa do lead, A2-M3)
        for iid, d in secao["interacoesCorrigir"].items():
            onde = f"correção de {iid}"
            if iid not in ints:
                erros.append(f"{onde}: não existe na base")
                continue
            manual = iid.startswith("man-")
            if manual and not _so_canal_nota(d):
                erros.append(f"{onde}: é um registro manual do Ricardo; correções nele só com ele. A única correção aceita "
                             "aqui é o canal passar a Nota, sem mudar mais nada")
                continue
            if not isinstance(d, dict) or not d:
                erros.append(f"{onde}: diga quais campos mudam")
                continue
            n_erros = len(erros)
            if set(d) - CAMPOS_CORRIGIVEIS:
                erros.append(f"{onde}: campos que não se corrigem por aqui: {', '.join(sorted(set(d) - CAMPOS_CORRIGIVEIS))}")
            canal_final = d.get("canal", ints[iid]["canal"])
            _conferir_campos_interacao(d, onde, erros, etapas, canais, canal_final=canal_final)
            if not manual and len(erros) == n_erros:
                # o registro como fica depois da correção (09/11/2026): uma nota é sempre "enviada" e sem linha; um
                # registro que deixa de ser nota diz a direção e a linha da mensagem (os registros manuais do Ricardo
                # só podem passar a Nota e guardam a direção dele)
                era_nota, vira_nota = _e_canal_nota(ints[iid]["canal"]), _e_canal_nota(canal_final)
                if vira_nota and (d.get("direcao", ints[iid]["direcao"]) != "enviada" or (d.get("linha", ints[iid]["linha"]) or "") != ""):
                    erros.append(f"{onde}: uma nota fica \"enviada\" e sem linha de WhatsApp: corrija também direcao "
                                 "(\"enviada\") e linha (\"\")")
                if era_nota and not vira_nota and not {"direcao", "linha"} <= set(d):
                    erros.append(f"{onde}: deixando de ser nota, diga também a direcao e a linha da mensagem")
            # o identificador de um registro manual (man-<lead>-<data>-<sufixo>) não diz o canal: ele fica como está
            if len(erros) == n_erros and ("data" in d or "canal" in d) and not manual:
                atual = ints[iid]
                data_n, canal_n = d.get("data", atual["data"]), d.get("canal", atual["canal"])
                m = ID_AMY.fullmatch(iid)
                if not m:
                    erros.append(f"{onde}: o identificador não segue o padrão wa-/lig-/em-/pre-/nota-<lead>-<AAAAMMDDHHMM>: "
                                 "a data e o canal deste registro não se corrigem por aqui")
                elif canal_n not in PREFIXO_DO_CANAL:
                    erros.append(f"{onde}: o canal {canal_n} não tem prefixo de identificador (wa-, lig-, em-, pre-, nota-)")
                else:
                    digitos = re.sub(r"\D", "", data_n)
                    novo_id = f"{PREFIXO_DO_CANAL[canal_n]}-{atual['lead_id']}-{digitos}{m.group(4)}"
                    if novo_id != iid:
                        dono = (f"da interação {novo_id}, que já está na base" if novo_id in ints else
                                f"da interação nova {novo_id}, deste lote" if novo_id in secao["interacoesNovas"] else
                                f"da correção de {tomados[novo_id]}, deste lote" if novo_id in tomados else None)
                        if dono:
                            erros.append(f"{onde}: com a data e o canal corrigidos, o identificador passaria a ser {novo_id}, mas esse "
                                         f"já é {dono}. Se for a mesma conversa, ela já está registrada; se for outra conversa "
                                         "no mesmo minuto, fale com o administrador do app")
                        else:
                            renomear[iid], tomados[novo_id] = novo_id, iid
            if len(erros) == n_erros:
                corr_ok[iid] = d

        # ---- a etapa do lead: a última mudança de etapa do histórico, antes e depois das correções do lote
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
        for iid, d in secao["interacoesNovas"].items():
            # só interações com data válida entram na comparação (as outras já viraram erro acima)
            if isinstance(d, dict) and d.get("etapaNova") and ID_AMY.fullmatch(iid) and _data_hora_valida(d.get("data")):
                por_lead.setdefault(d.get("leadId"), []).append((d.get("data"), iid, d["etapaNova"]))
        leads_corrigidos = {ints[i]["lead_id"] for i in corr_ok}
        depois_corr = {lid: ultima_mudanca(lid, True) for lid in leads_corrigidos | set(por_lead)}
        etapa_final = {}  # lead -> (etapa, por quê)

        # interações novas com mudança de etapa: vale a mais recente, a menos que seja anterior à da base (já corrigida)
        for lid, lista in por_lead.items():
            data, iid, etapa = max(lista)
            na_base = depois_corr.get(lid)
            if na_base and (na_base[0], na_base[1]) > (data, iid):
                avisos.append(f"lead {lid}: a mudança de etapa de {iid} é anterior a {na_base[1]}, que já está na base: "
                              f"a etapa do lead não muda por ela")
                continue
            explicita = etapa_explicita(lid)
            if explicita and explicita != etapa:
                erros.append(f"lead {lid}: leadsAlterar diz etapa {explicita}, mas a interação mais recente do lote ({iid}) "
                             f"muda para {etapa}")
            etapa_final[lid] = (etapa, f"pela interação {iid}")

        # correções no histórico (A2-M3)
        for lid in sorted(leads_corrigidos):
            if lid in etapa_final:
                continue  # uma interação nova, mais recente, já decide a etapa do lead
            antes_u, depois_u = ultima_mudanca(lid, False), depois_corr[lid]
            etapa_antes, etapa_depois = (antes_u[2] if antes_u else None), (depois_u[2] if depois_u else None)
            if etapa_antes == etapa_depois:
                continue
            etapa_lead, explicita = leads[lid]["etapa"], etapa_explicita(lid)
            corrigidas = ", ".join(sorted(i for i in corr_ok if ints[i]["lead_id"] == lid))
            if antes_u and etapa_lead == etapa_antes:  # a etapa do lead veio da última mudança de etapa do histórico
                origem_corr = corr_ok.get(antes_u[3], {})
                if "etapaNova" in origem_corr and not origem_corr["etapaNova"]:
                    if not explicita:
                        erros.append(f"lead {lid}: a correção de {antes_u[3]} tira a mudança de etapa de onde veio a etapa atual "
                                     f"do lead ({etapas.get(etapa_lead, etapa_lead)}). Diga a etapa certa do lead em leadsAlterar, "
                                     "no mesmo lote")
                elif depois_u:
                    if explicita and explicita != etapa_depois:
                        erros.append(f"lead {lid}: leadsAlterar diz etapa {explicita}, mas a correção de {corrigidas} muda a "
                                     f"última mudança de etapa do histórico para {etapa_depois}")
                    elif not explicita:
                        etapa_final[lid] = (etapa_depois, f"pela correção de {corrigidas}")
            else:
                avisos.append(f"lead {lid}: a etapa do lead ({etapas.get(etapa_lead, etapa_lead)}) não veio da última mudança de "
                              f"etapa do histórico. Com a correção de {corrigidas}, a última mudança de etapa passa a ser "
                              + (f"{etapas.get(etapa_depois, etapa_depois)} ({depois_u[1]})" if depois_u else "nenhuma")
                              + ". A etapa do lead não muda: confira")

        if erros:
            raise LoteRecusado(erros)

        # ---------------------------------------------------------- gravação (a mesma na simulação)
        try:
            for lid, d in secao["leadsNovos"].items():
                vals = {col: d.get(app) for app, col in bl.CAMPOS_LEAD.items()}
                vals["descartado"] = 1 if d["descartado"] else 0
                cols = ["id", *vals, "extras"]
                con.execute(f"INSERT INTO leads ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", [lid, *vals.values(), "{}"])
                resumo.append(f"+ lead {lid} (novo)")
                for app, rotulo in ROTULOS_LEAD.items():
                    if app not in d:
                        resumo.append(f"    {rotulo}: (o lead não tem este campo)")
                    else:
                        resumo.append(f"    {rotulo}: {mostrar_etapa(d[app]) if app == 'etapa' else _exato(d[app])}")
            for lid, d in alterar.items():
                antes = leads[lid]
                novos, mudou = {}, []
                for app, v in d.items():
                    if app in DECLARACOES_LEAD:
                        continue
                    col = bl.CAMPOS_LEAD[app]  # nomes de coluna vêm da lista fixa, nunca do lote
                    v_db = (1 if v else 0) if app == "descartado" else v
                    if antes[col] != v_db:
                        novos[col] = v_db
                        mostrar = mostrar_etapa if app == "etapa" else (lambda x: _exato(bool(x))) if app == "descartado" else _exato
                        mudou += _mudanca(ROTULOS_LEAD[app], antes[col], v_db, mostrar)
                if novos:  # uma gravação por lead: uma linha só no registro de alterações
                    con.execute(f"UPDATE leads SET {', '.join(c + ' = ?' for c in novos)} WHERE id = ?", (*novos.values(), lid))
                nome = antes["nome"] or "(sem nome)"
                resumo += [f"~ lead {lid} {nome}:", *mudou] if mudou else [f"~ lead {lid} {nome}: nada muda (valores iguais)"]
            for iid, d in secao["interacoesNovas"].items():
                con.execute("INSERT INTO interacoes (id, lead_id, data, canal, direcao, resumo, etapa_nova, registrado_por, linha) "
                            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                            (iid, d["leadId"], d["data"], d["canal"], d["direcao"], d["resumo"], d["etapaNova"] or None,
                             d["registradoPor"], d["linha"]))
                resumo.append(f"+ interação {iid}")
                for app, rotulo in ROTULOS_INTERACAO.items():
                    v = d[app]
                    resumo.append(f"    {rotulo}: " + ((mostrar_etapa(v) if v else "(sem mudança de etapa)") if app == "etapaNova" else _exato(v)))
            for iid, d in secao["interacoesCorrigir"].items():
                antes = ints[iid]
                novos, mudou = {}, []
                for app, v in d.items():
                    col = bl.CAMPOS_INTERACAO[app]
                    v_db = (v or None) if app == "etapaNova" else v
                    if antes[col] != v_db:
                        novos[col] = v_db
                        mudou += _mudanca(ROTULOS_INTERACAO[app], antes[col], v_db, mostrar_etapa if app == "etapaNova" else _exato)
                novo_id = renomear.get(iid)
                if novo_id:
                    novos["id"] = novo_id  # o identificador acompanha o registro (A2-M4); o registro de alterações guarda os dois
                if novos:
                    con.execute(f"UPDATE interacoes SET {', '.join(c + ' = ?' for c in novos)} WHERE id = ?", (*novos.values(), iid))
                cabeca = f"~ interação {iid}" + (f" → {novo_id}" if novo_id else "")
                if iid.startswith("man-") and mudou:  # a nota do Ricardo: o que fica igual, para ele conferir antes do go
                    mudou += [f"    {ROTULOS_INTERACAO['data']} (não muda): {_exato(antes['data'])}",
                              f"    {ROTULOS_INTERACAO['direcao']} (não muda): {_exato(antes['direcao'])}",
                              f"    {ROTULOS_INTERACAO['etapaNova']} (não muda): {mostrar_etapa(antes['etapa_nova'])}",
                              f"    {ROTULOS_INTERACAO['resumo']} (não muda): {_exato(antes['resumo'])}"]
                if novo_id:
                    mudou.insert(0, f"    identificador: {iid} → {novo_id} (a data ou o canal mudou: o identificador acompanha o registro)")
                resumo += [cabeca + ":", *mudou] if mudou else [cabeca + ": nada muda (valores iguais)"]
            for lid, (etapa, porque) in sorted(etapa_final.items()):
                atual = con.execute("SELECT etapa FROM leads WHERE id = ?", (lid,)).fetchone()[0]
                if atual != etapa:
                    con.execute("UPDATE leads SET etapa = ? WHERE id = ?", (etapa, lid))
                    resumo.append(f"~ lead {lid}: etapa {etapas.get(atual, atual)} → {etapas[etapa]} ({porque})")
            for chave, valor in (("ultimaAtualizacao", carimbo), ("atualizadoPor", por)):
                bl._guardar_config(con, chave, valor)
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


def _salvar_previa(banco, caminho_lote, digital, gravado, linhas):
    """Salva a prévia ao lado do lote, em UTF-8 (A2-M1). A da simulação é refeita a cada simulação;
    o relatório de uma gravação nunca é sobrescrito (uma segunda gravação do mesmo lote ganha -2, -3...)."""
    p = Path(caminho_lote)
    cabecalho = [f"Lote: {p.name}", f"SHA-256 do lote: {digital}", f"Base: {Path(banco).resolve()}",
                 f"Quando: {datetime.now(bl.FUSO_BRASILIA):%d/%m/%Y %H:%M} (horário de Brasília)", ""]
    if gravado:
        alvo, k = p.with_name(f"{p.stem}.gravado.txt"), 2
        while alvo.exists():
            alvo, k = p.with_name(f"{p.stem}.gravado-{k}.txt"), k + 1
        modo = "x"
    else:
        alvo, modo = p.with_name(f"{p.stem}.simulacao.txt"), "w"
    with open(alvo, modo, encoding="utf-8") as fh:
        fh.write("\n".join(cabecalho + linhas) + "\n")
    return alvo


def processar(banco, caminho_lote, aplicar=False, saida=bl.dizer):
    """Lê, confere e (se pedido) grava o lote. Devolve True se gravou, False na simulação.
    Depois da gravação, nada aqui pode parar o programa (A2-C1): mostrar e salvar a prévia nunca impede o backup."""
    lote, digital = ler_lote(caminho_lote)
    por = lote.get("por") if isinstance(lote, dict) else None
    autor = f"{por if isinstance(por, str) and por.strip() else '?'} (lote {digital[:16]})"
    con = bl.conectar(banco)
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
    detalhe = ["  " + x for x in resumo]
    alertas = ["  AVISO: " + a for a in avisos]
    try:
        arquivo, falha = _salvar_previa(banco, caminho_lote, digital, gravado, detalhe + alertas + fim), None
    except Exception as e:  # noqa: BLE001 - salvar a prévia nunca impede o resto (o backup, a mensagem final)
        arquivo, falha = None, f"{type(e).__name__}: {e}"
    saida(f"Lote {Path(caminho_lote).name} (SHA-256 {digital[:16]}…)")
    usado, cortada = 0, False
    for i, linha in enumerate(detalhe):
        usado += len(linha) + 1
        if usado > LIMITE_TELA:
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
    bl.saida_utf8()  # A2-C1: numa sessão a saída é capturada; em UTF-8 ela chega legível e nunca para o programa
    ap = argparse.ArgumentParser(description="Atualização diária da Base de Leads (simulação primeiro).")
    ap.add_argument("banco")
    ap.add_argument("lote")
    ap.add_argument("--aplicar", action="store_true", help="grava de verdade (sem isto, só simula)")
    ap.add_argument("--sem-backup", action="store_true", help="não faz o backup depois de gravar (só para testes)")
    a = ap.parse_args()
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
        import rotina_backup
        if not rotina_backup.executar(a.banco, saida=bl.dizer):
            bl.dizer("ATENÇÃO: o lote está gravado, mas algum backup falhou. Rode rotina_backup.py de novo.")
            sys.exit(2)


if __name__ == "__main__":
    try:
        main()
    finally:
        bl.fechar_saida()  # R-2: se a sessão parou de ler, o código de saída ainda reflete o trabalho feito
