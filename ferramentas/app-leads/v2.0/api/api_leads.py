"""A API da Release 2.1 (30/11/2026; fatia 11.2): o servidor do notebook, online.

Cada pedido chega do site do Azure (Static Web Apps, plano grátis) já com o login da Microsoft: o cabeçalho
x-ms-client-principal traz o e-mail e os papéis do site. As duas travas (desenho da 2.1, E2):
  1. o papel "equipe" do site, que só vem por convite (o clique do Ricardo no portal); o site já o exige, e a API
     confere de novo;
  2. o e-mail na Equipe do app, ativo (base_v2.membro_pelo_email): quem sai da equipe perde o acesso no próximo pedido.
Depois, cada rota chama a MESMA função da base que o servidor do notebook chama, com quem entrou: as regras (quem
pode o quê, o cadeado, D8, D11...) continuam todas na base. As rotas da 2.0 vêm de servidor_v2.ROTAS_POST, numa
lista só; a 2.1 acrescenta as suas (E7, E8, o e-mail da Equipe). O lote diário entra por uma rota escondida (E4): só a
conta configurada a vê; para qualquer outra, ela não existe (404).

tratar(con, pedido) é a costura testada (bancada/testar_api.py); function_app.py só a liga ao Azure.
"""
import base64
import binascii
import json
import sys
from pathlib import Path

V2 = Path(__file__).resolve().parent.parent
for pasta in (V2 / "base", V2 / "servidor"):
    sys.path.insert(0, str(pasta))
import base_v2 as b  # noqa: E402
import servidor_v2 as sv  # noqa: E402  as rotas e a conferência dos tipos da 2.0, as mesmas

VERSAO = "2.1"
LIMITE_CORPO = sv.LIMITE_CORPO
ROTAS_POST = {
    **sv.ROTAS_POST,
    "/api/equipe/novo": (b.adicionar_membro, {"nome": "texto", "papel": "texto", "email": "texto?"}),
    "/api/equipe/papeis": (b.salvar_equipe, {"papeis": "objeto", "cargos": "objeto", "emails": "objeto?"}),
    "/api/lead/editar": (b.editar_lead, {"lead": "texto", "campos": "objeto"}),
    "/api/registro/corrigir": (b.corrigir_registro, {"registro": "texto", "contato": "objeto"}),
    "/api/registro/anular": (b.anular_registro, {"registro": "texto", "motivo": "texto"}),
    "/api/evento/desfazer": (b.desfazer_importacao, {"importacao": "id", "simular": "sim_nao"}),
}
ROTAS_GET = {"/api/versao", "/api/eu", "/api/dados", "/api/historico", "/api/pessoa", "/api/correcoes", "/api/evento/importacoes"}
ROTA_LOTE = "/api/lote"
NAO_ENCONTRADO = (404, {"erro": "Não encontrado.", "codigo": "nao_encontrado"})


def _sem_acesso(email):
    return 403, {"erro": "Sem acesso.", "codigo": "sem_acesso", "email": email}


def _principal(cabecalhos):
    bruto = cabecalhos.get("x-ms-client-principal")
    if not bruto:
        return None
    try:
        p = json.loads(base64.b64decode(bruto, validate=True).decode("utf-8"))
    except (binascii.Error, ValueError, UnicodeDecodeError):
        return None
    return p if isinstance(p, dict) else None


def _convidado(p):
    """A primeira trava: o papel "equipe" do site, que só vem por convite."""
    return "equipe" in (p.get("userRoles") or [])


def _campos_ok(tipos, dados):
    return isinstance(dados, dict) and set(dados) == set(tipos) and all(sv._tipo_ok(dados[k], t) for k, t in tipos.items())


def _id(valor):
    try:
        return int(valor)
    except (TypeError, ValueError):
        raise b.Recusado("o evento vem como número") from None


def _versao_dos_dados(con):
    """Muda sempre que alguém grava (toda gravação deixa linhas no registro de alterações): a página de cada pessoa
    busca de novo só então."""
    return str(b._ultimo_n(con))


def _ler(con, quem, caminho, c):
    if caminho == "/api/versao":
        return {"versao": _versao_dos_dados(con)}
    if caminho == "/api/eu":
        m = b._membro(con, quem)
        return {"id": m["id"], "nome": m["nome"], "papel": m["papel"], "cargo": m["cargo"], "versao": VERSAO}
    if caminho == "/api/dados":
        return {**b.dados(con, quem), "versao": _versao_dos_dados(con), "app": VERSAO}
    if caminho == "/api/historico":
        return {"historico": b.historico(con, quem, c.get("lead", ""))}
    if caminho == "/api/pessoa":
        return {"pessoa": b.quem_e_a_pessoa(con, quem, dict(c))}
    if caminho == "/api/correcoes":
        return {"correcoes": b.correcoes(con, quem, c.get("pessoa") or None, c.get("desde") or None)}
    return {"importacoes": b.importacoes_do_evento(con, quem, _id(c.get("evento")))}


def _lote(con, quem, dados):
    """E4: o lote diário, pela conta configurada; a mesma simulação e gravação do lote de hoje."""
    sys.path.insert(0, str(V2 / "lote"))
    import aplicar_lote_v2 as alv
    if not _campos_ok({"lote": "objeto", "simular": "sim_nao"}, dados):
        raise b.Recusado("o pedido do lote tem exatamente: lote, simular")
    try:
        return alv.conferir_e_gravar(con, dados["lote"], simular=dados["simular"])
    except alv.LoteRecusado as e:
        raise b.Recusado(str(e)) from None


def tratar(con, pedido):
    """Um pedido: {metodo, caminho, consulta, cabecalhos, corpo (bytes)} -> (status, resposta em JSON)."""
    cab = {str(k).lower(): v for k, v in (pedido.get("cabecalhos") or {}).items()}
    p = _principal(cab)
    if p is None:
        return 401, {"erro": "Entre com a conta da empresa.", "codigo": "nao_entrou"}
    email = str(p.get("userDetails") or "").strip().lower()
    if not _convidado(p):
        return _sem_acesso(email)
    try:
        quem = b.membro_pelo_email(con, email)
    except b.Recusado:
        return _sem_acesso(email)
    b.registrar_acesso(con, quem)  # maquete 20.2: "Ativo · entrou hoje"
    metodo, caminho = pedido.get("metodo"), pedido.get("caminho")
    try:
        if metodo == "GET":
            return (200, _ler(con, quem, caminho, pedido.get("consulta") or {})) if caminho in ROTAS_GET else NAO_ENCONTRADO
        if metodo != "POST":
            return 405, {"erro": "Método não aceito.", "codigo": "metodo"}
        if caminho == ROTA_LOTE:
            try:
                b.pode_carregar_lote(con, quem)
            except b.Recusado:
                return NAO_ENCONTRADO  # discreto: para quem não pode, a rota não existe
        elif caminho not in ROTAS_POST:
            return NAO_ENCONTRADO
        if str(cab.get("content-type") or "").split(";")[0].strip() != "application/json":
            return 415, {"erro": "Envie JSON.", "codigo": "formato"}
        corpo = pedido.get("corpo") or b""
        if not 0 < len(corpo) <= LIMITE_CORPO:
            return 413, {"erro": "Pedido grande demais.", "codigo": "tamanho"}
        try:
            dados = json.loads(corpo.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
            return 400, {"erro": "JSON inválido.", "codigo": "formato"}
        if caminho == ROTA_LOTE:
            return 200, {"ok": True, "versao": VERSAO, "resultado": _lote(con, quem, dados)}
        funcao, tipos = ROTAS_POST[caminho]
        if not _campos_ok(tipos, dados):
            return 400, {"erro": f"O pedido deve ter exatamente, com o tipo certo: {', '.join(sorted(tipos))}.", "codigo": "formato"}
        return 200, {"ok": True, "versao": VERSAO, "resultado": funcao(con, quem, **dados)}
    except b.Recusado as e:
        return 422, {"erro": f"{'Nada foi gravado: ' if metodo == 'POST' else ''}{e}.", "codigo": "failed_precondition"}
    except b.ERROS_DE_INTEGRIDADE:
        return 422, {"erro": "Nada foi gravado: a base recusou.", "codigo": "failed_precondition"}
