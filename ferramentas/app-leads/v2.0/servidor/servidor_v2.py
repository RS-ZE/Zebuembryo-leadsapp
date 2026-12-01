"""Servidor local do app de leads V2.0 (25/11/2026).

O servidor de hoje (servidor-leads\\servidor_leads.py, Auditorias 02 e 03) com as mesmas proteções, ligado à base
V2.0 (base\\base_v2.py), onde moram as regras. Só biblioteca padrão do Python.

Uso (só numa cópia, até o dia da troca):
  python -I -B servidor_v2.py --banco "<base V2.0>" --porta <8791 a 8801>
Depois abra http://127.0.0.1:<porta>/ no navegador. Ctrl+C para parar.

Proteções, como hoje:
  1. escuta só em 127.0.0.1, com a porta exclusiva;
  2. só aceita pedidos endereçados a ele mesmo (cabeçalho Host), o que barra o "DNS rebinding";
  3. toda chamada de dados exige uma chave sorteada a cada partida, que só a página servida por ele conhece;
  4. recusa pedidos de outros sites (Origin, Sec-Fetch-Site) e nunca libera CORS;
  5. a página só fala com o próprio servidor e só roda o script dela (Content-Security-Policy);
  6. cada gravação é UMA chamada a uma função da base V2.0, numa transação (tudo ou nada). O pedido precisa ter
     exatamente os campos da rota, cada um com o seu tipo; as regras (quem pode o quê, o cadeado, D8, D11...) são
     conferidas na base, nunca só na tela;
  7. o registro do servidor anota só método, caminho e resultado: nunca o conteúdo dos dados;
  8. a porta 8770 é só da base viva V2.0; toda resposta diz qual base é servida; numa base de teste, a página
     mostra a marca vermelha "BASE DE TESTE".
Na 2.0 o app roda só neste notebook: quem grava é sempre Ricardo Suarez, Administrador (desenho, seção 2). Na 2.1,
quem grava vem do login de cada um, e as mesmas funções da base conferem o papel.
"""
import argparse
import base64
import hashlib
import hmac
import html
import http.client
import json
import os
import re
import secrets
import socket
import sqlite3
import sys
import threading
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI.parent / "base"))
import base_v2 as b  # noqa: E402

ARQUIVO_APP = "app-leads-v2.html"
LIMITE_CORPO = 2 * 1024 * 1024  # uma planilha de até 5000 linhas (b.LIMITE_LINHAS) cabe; hoje, 256 KB
FONTE = re.compile(r"[a-z0-9-]{1,60}\.woff2")
TABELAS = {"equipe", "eventos", "campos_evento", "evento_vendedores", "etapas", "pessoas", "contatos", "leads",
           "canais", "interacoes", "config", "contexto", "alteracoes"}
SCRIPT_EMBUTIDO = re.compile(r"<script>(.*?)</script>", re.S)
PORTA_OFICIAL = 8770
# o nome da base viva V2.0 (plano da troca, T3); até o dia da troca o arquivo não existe e a 8770 fica recusada
BASE_VIVA = Path(r"C:\Zebuembryo Loc\02 - Comercial\Leads\Base de Dados\base-leads-v2.sqlite")
QUEM = "Ricardo Suarez"  # shortcut: um usuário só no notebook (2.0); na 2.1, quem vem do login
TEMPO_DESCARTE = 5

# Cada rota de gravação: a função da base e os campos do pedido, com o tipo de cada um ("?" = pode ser null).
# Os nomes dos campos são os dos parâmetros da função: o servidor só confere a forma; as regras são da base.
ROTAS_POST = {
    "/api/registrar": (b.registrar_contato, {"lead": "texto", "contato": "objeto", "etapa": "texto?", "etapa_vista": "texto?"}),
    "/api/etapa": (b.mudar_etapa, {"lead": "texto", "etapa": "texto", "etapa_vista": "texto"}),
    "/api/lead/novo": (b.novo_lead, {"evento": "id?", "campos": "objeto", "vendedor": "id?", "etapa": "texto",
                                     "entrada": "texto?"}),
    "/api/lead/levar": (b.levar_para_evento, {"lead": "texto", "evento": "id"}),
    "/api/lead/passar": (b.passar_pessoa, {"lead": "texto", "para": "id"}),
    "/api/lead/conferir": (b.decidir_conferir, {"lead": "texto", "decisao": "texto", "vendedor": "id?"}),
    "/api/importar": (b.importar, {"evento": "id", "linhas": "lista", "vendedores": "objeto", "etapa": "texto",
                                   "repetidos": "texto", "sem_telefone": "texto", "simular": "sim_nao",
                                   "campos_novos": "lista?"}),
    "/api/planilha": (b.ler_planilha, {"nome": "texto", "conteudo": "texto"}),  # só lê: nada é gravado
    "/api/evento/planilha": (b.novo_evento_da_planilha, {"nome": "texto", "linhas": "lista", "campos_novos": "lista",
                                                         "simular": "sim_nao", "vendedores": "objeto", "do_evento": "lista",
                                                         "mesmo_assim": "sim_nao"}),
    "/api/evento/novo": (b.criar_evento, {"nome": "texto", "tipo": "texto", "ano": "id", "vendedores": "lista"}),
    # As telas de configurações gravam a tela inteira numa gravação só (tudo ou nada)
    "/api/evento/configurar": (b.configurar_evento, {
        "evento": "id", "nome": "texto", "tipo": "texto", "situacao": "texto", "local": "texto", "inicio": "texto",
        "fim": "texto", "vendedores": "lista", "passar": "objeto", "etapas": "lista", "destino": "objeto", "campos": "lista",
        "dinheiro": "objeto"}),
    "/api/configuracoes": (b.salvar_padroes, {"etapas": "lista", "destino": "objeto", "prazos": "objeto", "canais": "lista"}),
    "/api/equipe/papeis": (b.salvar_equipe, {"papeis": "objeto", "cargos": "objeto"}),
    "/api/evento/arquivar": (b.arquivar_evento, {"evento": "id"}),
    "/api/evento/restaurar": (b.restaurar_evento, {"evento": "id"}),
    "/api/equipe/novo": (b.adicionar_membro, {"nome": "texto", "papel": "texto"}),
    "/api/equipe/sair": (b.sair_da_equipe, {"membro": "id", "para": "id?"}),
}
TIPOS = {"texto": str, "objeto": dict, "lista": list, "sim_nao": bool}
# Antes de gravar uma planilha, uma cópia de segurança da base (textos aprovados, passo 4 de "Importar")
COPIA_ANTES = {"/api/importar", "/api/evento/planilha"}
PASTA_COPIAS = "Copias de seguranca"


def _tipo_ok(valor, tipo):
    if valor is None:
        return tipo.endswith("?")
    tipo = tipo.rstrip("?")
    if tipo == "id":
        # True não é o id 1; um id fora do que o SQLite guarda daria erro 500 em vez de 400
        return isinstance(valor, int) and not isinstance(valor, bool) and 0 < valor < 2**31
    return isinstance(valor, TIPOS[tipo])


def impressao_da_base(caminho):
    """Uma impressão curta do caminho do arquivo da base: diz QUAL base um servidor serve, sem mostrar o caminho."""
    return hashlib.sha256(os.path.normcase(str(Path(caminho).resolve())).encode("utf-8")).hexdigest()[:16]


def e_a_base_viva(caminho):
    return os.path.normcase(str(Path(caminho).resolve())) == os.path.normcase(str(BASE_VIVA.resolve()))


def linha_injetada(chave, base_de_teste=None):
    """O que entra logo depois do <body>: a chave desta partida e, numa base que não é a viva, a marca vermelha
    "BASE DE TESTE" (fixa no canto, sem bloquear cliques)."""
    linha = f'<meta name="chave-local" content="{chave}">'
    if base_de_teste:
        linha += ('<div id="aviso-base-teste" role="alert" style="position:fixed;top:8px;left:8px;z-index:2147483647;'
                  'pointer-events:none;max-width:calc(100% - 16px);background:#b00020;color:#fff;padding:5px 12px;'
                  'border-radius:4px;font:600 13px/1.35 system-ui,sans-serif;box-shadow:0 2px 8px rgba(0,0,0,.35)">'
                  f'BASE DE TESTE ({html.escape(base_de_teste)}): o que for registrado aqui não vai para a base viva</div>')
    return linha


class Servidor(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # no Windows, reaproveitar endereço deixaria outro programa usar a mesma porta

    def __init__(self, banco, pasta_app, porta, saida=None, fontes=None):
        self.saida = saida or sys.stdout
        self.banco = Path(banco).resolve()
        self.chave = secrets.token_urlsafe(32)   # nova a cada partida
        self.partida = secrets.token_hex(4)
        if not self.banco.is_file():
            raise FileNotFoundError(f"Banco não encontrado: {self.banco}")
        self.viva = e_a_base_viva(self.banco)
        self.impressao = impressao_da_base(self.banco)
        if porta == PORTA_OFICIAL and not self.viva:
            raise ValueError(f"a porta {PORTA_OFICIAL} é só da base viva ({BASE_VIVA}). Para testes, use --porta de 8791 a 8801")
        self.obs = sqlite3.connect(self.banco, timeout=10, check_same_thread=False)  # só lê PRAGMA data_version
        self.obs.execute("PRAGMA busy_timeout = 10000")
        self.obs_trava = threading.Lock()
        try:
            self._conferir_banco()
            self._carregar_app(Path(pasta_app), Path(fontes) if fontes else Path(pasta_app) / "fontes")
            super().__init__(("127.0.0.1", porta), Pedido)
        except BaseException:
            self.obs.close()
            raise
        porta = self.server_address[1]
        self.hosts = {f"127.0.0.1:{porta}", f"localhost:{porta}"}
        self.origens = {f"http://{h}" for h in self.hosts}

    def server_bind(self):
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):  # Windows: ninguém mais escuta nesta porta enquanto ela for nossa
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def _conferir_banco(self):
        tabelas = {r[0] for r in self.obs.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        if not TABELAS <= tabelas:  # a base de hoje (v1.5.1) não tem equipe nem eventos: nunca é servida aqui
            raise ValueError(f"o banco não é uma base V2.0 (faltam: {', '.join(sorted(TABELAS - tabelas))})")
        ok = self.obs.execute("PRAGMA quick_check").fetchone()[0]
        if ok != "ok":
            raise ValueError(f"o banco falhou na verificação de integridade: {ok}")
        r = self.obs.execute("SELECT id FROM equipe WHERE nome = ? AND papel = 'administrador' AND ativo = 1",
                             (QUEM,)).fetchone()
        if r is None:
            raise ValueError(f"a base não tem {QUEM} como Administrador ativo")
        self.quem = r[0]
        n = {t: self.obs.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in ("eventos", "leads", "interacoes")}
        self.resumo = f"{n['eventos']} eventos, {n['leads']} leads, {n['interacoes']} contatos"

    def _carregar_app(self, pasta, fontes):
        arq = pasta / ARQUIVO_APP
        texto = arq.read_text(encoding="utf-8")
        i = texto.find("<body>")
        if texto.count("<body>") != 1 or "<script" in texto[:i]:
            raise ValueError(f"{arq}: a página precisa de um <body> só, antes de qualquer script")
        i += len("<body>")  # a chave entra antes do script da página, que a lê ao abrir
        self.pagina = (texto[:i] + linha_injetada(self.chave, None if self.viva else self.banco.name) + texto[i:]).encode("utf-8")
        hashes = " ".join("'sha256-" + base64.b64encode(hashlib.sha256(s.encode("utf-8")).digest()).decode() + "'"
                          for s in SCRIPT_EMBUTIDO.findall(texto))
        self.csp = ("default-src 'none'; script-src " + (hashes or "'none'") + "; style-src 'unsafe-inline'; "
                    "img-src data:; font-src 'self'; connect-src 'self'; base-uri 'none'; form-action 'none'; "
                    "frame-ancestors 'none'")
        self.fontes = {f.name: f.read_bytes() for f in sorted(fontes.glob("*.woff2")) if FONTE.fullmatch(f.name)}

    def versao(self):
        """Muda sempre que alguém grava na base (o app, o lote diário, qualquer conexão): a página sabe que deve buscar de novo."""
        with self.obs_trava:
            dv = self.obs.execute("PRAGMA data_version").fetchone()[0]
        return f"{self.partida}-{dv}"

    def ler(self, caminho, consulta):
        con = b.conectar(self.banco)
        try:
            if caminho == "/api/dados":
                versao = self.versao()  # lida ANTES: uma gravação no meio só causa uma busca a mais, nunca uma perdida
                return {"versao": versao, **b.dados(con, self.quem)}
            if caminho == "/api/pessoa":
                return {"pessoa": b.quem_e_a_pessoa(con, self.quem, consulta)}
            return {"historico": b.historico(con, self.quem, consulta)}
        finally:
            con.close()

    def _copia_de_seguranca(self):
        """Uma cópia da base inteira, ao lado dela, antes de gravar uma planilha (a API de backup do SQLite)."""
        # shortcut: as cópias ficam até alguém apagar; uma limpeza das antigas vem com a rotina de backup (2.1)
        try:
            pasta = self.banco.parent / PASTA_COPIAS
            pasta.mkdir(exist_ok=True)
            destino = pasta / f"{self.banco.stem}_antes-de-importar_{datetime.now():%Y%m%d-%H%M%S-%f}.sqlite"
            origem, alvo = sqlite3.connect(self.banco), sqlite3.connect(destino)
            try:
                origem.backup(alvo)
            finally:
                alvo.close()
                origem.close()
        except (OSError, sqlite3.Error):
            raise b.Recusado("a cópia de segurança antes de importar falhou") from None

    def gravar(self, rota, corpo):
        if rota in COPIA_ANTES and not corpo.get("simular"):
            self._copia_de_seguranca()
        con = b.conectar(self.banco)
        try:
            return ROTAS_POST[rota][0](con, self.quem, **corpo)
        finally:
            con.close()

    def server_close(self):
        super().server_close()
        self.obs.close()


class Pedido(BaseHTTPRequestHandler):
    server_version = "BaseDeLeads/2"  # o atalho de hoje (BaseDeLeads/1) não confunde um servidor com o outro
    sys_version = ""
    protocol_version = "HTTP/1.1"

    # ---- registro: método, caminho e resultado; nunca o conteúdo
    def log_message(self, formato, *args):
        pass

    def log_request(self, code="-", size="-"):
        caminho = urlsplit(self.path).path if hasattr(self, "path") else "-"  # sem a consulta: o lead não vai ao registro
        if caminho == "/api/versao" and code == 200:
            return  # a página pergunta a cada poucos segundos se a base mudou: isso não enche a janela
        self._anotar(f"{getattr(self, 'command', '-')} {caminho} {code}")

    def _anotar(self, texto):
        try:
            self.server.saida.write(f"{datetime.now():%H:%M:%S} {texto}\n")
            self.server.saida.flush()
        except (OSError, ValueError):
            pass  # a janela do registro falhou: o pedido continua sendo atendido

    # ---- respostas
    def _enviar(self, codigo, corpo, tipo, extra=None):
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("X-Base-de-Leads", self.server.impressao)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(corpo)

    def _json(self, codigo, obj, extra=None):
        self._enviar(codigo, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", extra)

    def _erro(self, codigo, msg, fechar=False):
        if fechar:
            self.close_connection = True
        self._json(codigo, {"erro": msg}, {"Connection": "close"} if fechar else None)

    def _recusar_cedo(self, codigo, msg):
        """Recusa um POST antes de olhar o conteúdo, lendo antes o corpo declarado (Auditoria 02, R-7): fechar com dados
        não lidos faz o Windows mandar um RST, e o cliente perderia a resposta."""
        try:
            n = int(self.headers.get("Content-Length", ""))
        except ValueError:
            n = 0
        if 0 < n <= LIMITE_CORPO:
            antes = self.connection.gettimeout()
            try:
                self.connection.settimeout(TEMPO_DESCARTE)
                while n > 0:
                    bloco = self.rfile.read(min(n, 65536))
                    if not bloco:
                        break
                    n -= len(bloco)
            except OSError:
                pass
            finally:
                try:
                    self.connection.settimeout(antes)
                except OSError:
                    pass
        return self._erro(codigo, msg, fechar=True)

    # ---- portaria
    def _host_ok(self):
        return self.headers.get("Host", "") in self.server.hosts

    def _da_propria_pagina(self):
        origem, site = self.headers.get("Origin"), self.headers.get("Sec-Fetch-Site")
        if origem is not None and origem not in self.server.origens:
            return False
        if site is not None and site != "same-origin":
            return False
        chave = self.headers.get("X-Chave-Local", "")
        return hmac.compare_digest(chave.encode("utf-8", "replace"), self.server.chave.encode("utf-8"))

    # ---- rotas
    def do_GET(self):
        if not self._host_ok():
            return self._erro(421, "Endereço não aceito.")
        partes = urlsplit(self.path)
        caminho = partes.path
        if caminho in ("/", "/index.html"):
            return self._enviar(200, self.server.pagina, "text/html; charset=utf-8",
                                {"Content-Security-Policy": self.server.csp, "X-Frame-Options": "DENY"})
        if caminho.startswith("/fontes/"):
            nome = caminho[len("/fontes/"):]
            if nome in self.server.fontes:
                return self._enviar(200, self.server.fontes[nome], "font/woff2")
            return self._erro(404, "Não encontrado.")
        if caminho not in ("/api/versao", "/api/dados", "/api/historico", "/api/pessoa"):
            return self._erro(404, "Não encontrado.")
        if not self._da_propria_pagina():
            return self._erro(403, "Pedido recusado.")
        consulta = parse_qs(partes.query, keep_blank_values=True)
        if caminho == "/api/historico":
            if set(consulta) != {"lead"} or len(consulta["lead"]) != 1:
                return self._erro(400, "Peça o histórico de um lead: ?lead=<id>.")
            consulta = consulta["lead"][0]
        elif caminho == "/api/pessoa":  # a conferência ao vivo de "Novo lead": ?telefone=...&email=...
            if not consulta or set(consulta) - {"telefone", "email"} or any(len(v) != 1 for v in consulta.values()):
                return self._erro(400, "Peça a pessoa pelo telefone, pelo e-mail ou pelos dois.")
            consulta = {k: v[0] for k, v in consulta.items()}
        elif partes.query:
            return self._erro(400, "Esta chamada não leva consulta.")
        try:
            if caminho == "/api/versao":
                return self._json(200, {"versao": self.server.versao()})
            return self._json(200, self.server.ler(caminho, consulta))
        except b.Recusado as e:
            return self._json(422, {"erro": f"{e}."})
        except sqlite3.Error:
            return self._erro(503, "A base de dados não respondeu. Tente de novo.")
        except Exception as e:  # noqa: BLE001 (a página recebe uma resposta; o registro, só o tipo do erro)
            self._anotar(f"erro interno {type(e).__name__}")
            return self._erro(500, "Erro inesperado no servidor.")

    def do_POST(self):
        if not self._host_ok():
            return self._recusar_cedo(421, "Endereço não aceito.")
        rota = urlsplit(self.path).path
        if rota not in ROTAS_POST:
            return self._recusar_cedo(404, "Não encontrado.")
        if not self._da_propria_pagina():
            return self._recusar_cedo(403, "Pedido recusado.")
        if self.headers.get_content_type() != "application/json":
            return self._recusar_cedo(415, "Envie JSON.")
        try:
            n = int(self.headers.get("Content-Length", ""))
        except ValueError:
            return self._erro(411, "Informe o tamanho do pedido.", fechar=True)
        if not 0 < n <= LIMITE_CORPO:
            return self._erro(413, "Pedido grande demais.", fechar=True)
        try:
            corpo = json.loads(self.rfile.read(n).decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):  # RecursionError: "[[[[…" fundo demais
            return self._erro(400, "JSON inválido.")
        tipos = ROTAS_POST[rota][1]
        if not isinstance(corpo, dict) or set(corpo) != set(tipos):
            return self._erro(400, f"O pedido deve ter exatamente: {', '.join(sorted(tipos))}.")
        errados = [k for k, t in tipos.items() if not _tipo_ok(corpo[k], t)]
        if errados:
            return self._erro(400, f"Nada foi gravado: tipo errado em {', '.join(errados)}.")
        try:
            resultado = self.server.gravar(rota, corpo)
        except b.Recusado as e:
            return self._json(422, {"erro": f"Nada foi gravado: {e}.", "codigo": "failed_precondition"})
        except sqlite3.IntegrityError as e:
            return self._json(422, {"erro": f"Nada foi gravado: a base recusou ({e}).", "codigo": "failed_precondition"})
        except sqlite3.Error:
            return self._json(503, {"erro": "A base de dados não respondeu. Nada foi gravado.", "codigo": "unavailable"})
        except Exception as e:  # noqa: BLE001 (toda gravação da base desfaz a transação inteira num erro)
            self._anotar(f"erro interno {type(e).__name__}")
            return self._json(500, {"erro": "Erro inesperado no servidor. Nada foi gravado.", "codigo": "internal"})
        return self._json(200, {"ok": True, "versao": self.server.versao(), "resultado": resultado})


def impressao_na_porta(porta):
    """A impressão da base que um servidor V2.0 NOSSO serve nesta porta; None se não houver um nele."""
    try:
        c = http.client.HTTPConnection("127.0.0.1", porta, timeout=3)
        c.request("GET", "/", headers={"Host": f"127.0.0.1:{porta}"})
        r = c.getresponse()
        r.read()
        c.close()
        if r.status == 200 and (r.getheader("Server") or "").startswith(Pedido.server_version):
            return r.getheader("X-Base-de-Leads") or "?"
    except OSError:
        pass
    return None


def main():
    for fluxo in (sys.stdout, sys.stderr):
        fluxo.reconfigure(encoding="utf-8", errors="replace")
    ap = argparse.ArgumentParser(description="Servidor local do app de leads V2.0 (só neste notebook).")
    ap.add_argument("--banco", default=str(BASE_VIVA), help="arquivo da base V2.0 (padrão: a base viva V2.0)")
    ap.add_argument("--app", default=str(AQUI.parent / "app"), help=f"pasta com {ARQUIVO_APP}")
    ap.add_argument("--fontes", default=str(AQUI.parent.parent / "fontes"), help="pasta das fontes (as do app de hoje)")
    ap.add_argument("--porta", type=int, default=PORTA_OFICIAL)
    ap.add_argument("--abrir", action="store_true", help="abre o app no navegador")
    a = ap.parse_args()
    url = f"http://127.0.0.1:{a.porta}/"
    try:
        srv = Servidor(a.banco, a.app, a.porta, fontes=a.fontes)
    except (FileNotFoundError, ValueError) as e:  # antes de OSError: "arquivo não encontrado" também é um OSError
        sys.exit(f"PARADO: {e}")
    except OSError as e:
        if a.abrir:
            outra = impressao_na_porta(a.porta)
            if outra == impressao_da_base(a.banco):
                print("O app já estava aberto (em outra janela). Abrindo o navegador nele.")
                webbrowser.open(url)
                return
            if outra is not None:
                sys.exit(f"PARADO: a porta {a.porta} já está com outro servidor V2.0, ligado a OUTRA base. "
                         "Feche a outra janela do servidor e abra o atalho de novo.")
        sys.exit(f"PARADO: não foi possível abrir a porta {a.porta} ({e}). Outro programa está usando esta porta.")
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    print(f"Base de leads V2.0: {srv.banco}\n  {srv.resumo}\nApp: {url}\n"
          "Deixe esta janela aberta enquanto usa o app. Para desligar, feche a janela (ou Ctrl+C).", flush=True)
    if a.abrir:
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
        print("Servidor parado.")


if __name__ == "__main__":
    main()
