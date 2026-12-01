"""O elo da API da Release 2.1 com o Azure (Static Web Apps, funções gerenciadas, Python 3.11; fatia 11.5).

Só liga o pedido do Azure a api_leads.tratar (a costura testada em bancada/testar_api.py): nenhuma regra mora aqui. O
endereço do banco vem da configuração do site (LEADS_BANCO), digitada por Ricardo no portal do Azure: a senha nunca fica
no código, no repositório nem numa conversa. Uma conexão por processo, um pedido de cada vez (a trava): cada gravação da
base é uma transação, e a mesma conexão não é usada por dois pedidos ao mesmo tempo.
"""
import json
import logging
import os
import threading
from urllib.parse import unquote, urlsplit

import azure.functions as func

import api_leads
import base_v2 as b

app = func.FunctionApp(http_auth_level=func.AuthLevel.ANONYMOUS)
_con = None
_trava = threading.Lock()


def _causa(erro, cabecalhos):
    """O porquê de um 503, só para quem tem o papel "equipe" (o cabeçalho vem do Azure, nunca do navegador): o tipo e a
    mensagem do erro, com a senha do banco trocada por ***. Se a senha não puder ser achada, só o tipo (01/12/2026, 11.5)."""
    p = api_leads._principal(cabecalhos)
    if not p or not api_leads._convidado(p):
        return None
    try:
        senha = urlsplit(os.environ.get("LEADS_BANCO", "")).password or ""
        texto = f"{type(erro).__name__}: {erro}"[:400]
        for s in {senha, unquote(senha)} - {""}:
            texto = texto.replace(s, "***")
        return texto
    except Exception:  # noqa: BLE001
        return type(erro).__name__


def _conexao():
    global _con
    if _con is None:
        _con = b.conectar(os.environ["LEADS_BANCO"])
    return _con


@app.route(route="{*caminho}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"])
def api(req: func.HttpRequest) -> func.HttpResponse:
    global _con
    pedido = {"metodo": req.method, "caminho": "/api/" + (req.route_params.get("caminho") or ""),
              "consulta": dict(req.params), "cabecalhos": dict(req.headers), "corpo": req.get_body() or b""}
    with _trava:
        try:
            status, resposta = api_leads.tratar(_conexao(), pedido)
        except Exception as erro:  # noqa: BLE001  a conexão caiu, ou um erro inesperado: a transação desfez tudo
            logging.error("API: %s", type(erro).__name__)
            try:
                if _con is not None:
                    _con.close()
            except Exception:  # noqa: BLE001
                pass
            _con = None
            status, resposta = 503, {"erro": "A base de dados não respondeu. Nada foi gravado.", "codigo": "unavailable"}
            causa = _causa(erro, pedido["cabecalhos"])
            if causa:
                resposta["causa"] = causa
    return func.HttpResponse(json.dumps(resposta, ensure_ascii=False), status_code=status, mimetype="application/json",
                             charset="utf-8", headers={"Cache-Control": "no-store"})
