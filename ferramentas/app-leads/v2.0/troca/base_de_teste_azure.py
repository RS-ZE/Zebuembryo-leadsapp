"""O passo 4 do site de teste da Release 2.1 (01/12/2026; fatia 11.5): a base de teste no PostgreSQL do Azure,
com dados INVENTADOS (os mesmos do site de ensaio), nunca a base viva.

1. Pede a senha do administrador do PostgreSQL num prompt escondido: ela não aparece na tela e não fica em arquivo,
   no histórico nem na linha de comando.
2. Cria o banco leads_teste com a ordem de texto 'C' (a da SQLite e dos testes), se ainda não existe; se existe com
   outra ordem, para.
3. Monta a base inventada numa pasta temporária e a muda para o leads_teste (mudanca_pg.mover: tudo ou nada, e recusa
   um banco que já tem base), com o seu e-mail da empresa na Equipe.
4. Confere linha por linha (mudanca_pg.conferir) e apaga a pasta temporária.

Uso (no PowerShell de Ricardo):  python -I -B base_de_teste_azure.py <seu e-mail da empresa>
"""
import getpass
import sys
import tempfile
from pathlib import Path
from urllib.parse import quote

AQUI = Path(__file__).resolve().parent
V2 = AQUI.parent
for pasta in (V2 / "base", V2 / "api", V2 / "bancada", AQUI):
    sys.path.insert(0, str(pasta))
import psycopg  # noqa: E402
import mudanca_pg as m  # noqa: E402
from site_de_ensaio import base_inventada  # noqa: E402

AZURE = {"host": "zebuembryo-leads-teste.postgres.database.azure.com", "porta": 5432, "usuario": "leadsadmin",
         "ssl": "require"}
BANCO = "leads_teste"


def endereco(senha, banco, host, porta, usuario, ssl):
    # A senha vai codificada: um @, : ou / nela quebraria o endereço
    return f"postgresql://{quote(usuario, safe='')}:{quote(senha, safe='')}@{host}:{porta}/{banco}?sslmode={ssl}"


def criar_banco(senha, **servidor):
    with psycopg.connect(endereco(senha, "postgres", **servidor), autocommit=True) as con:
        r = con.execute("SELECT datcollate FROM pg_database WHERE datname = %s", (BANCO,)).fetchone()
        if r is None:
            con.execute(f"CREATE DATABASE {BANCO} TEMPLATE template0 ENCODING 'UTF8' LOCALE 'C'")
            return "criado"
        if r[0] != "C":
            raise m.MudancaRecusada(f"o banco {BANCO} já existe com a ordem {r[0]}, não 'C': apague-o no portal")
        return "já existia"


def preparar(senha, email, **servidor):
    """Devolve (o que houve com o banco, as diferenças do conferidor: vazio é igual)."""
    estado = criar_banco(senha, **servidor)
    destino = endereco(senha, BANCO, **servidor)
    with tempfile.TemporaryDirectory(prefix="base-teste-azure-") as pasta:
        base = Path(pasta) / "base-inventada.sqlite"
        base_inventada(base).close()
        m.mover(base, destino, email)
        return estado, m.conferir(base, destino)


def main():
    if len(sys.argv) != 2 or "@" not in sys.argv[1]:
        print(__doc__)
        return 2
    senha = getpass.getpass(f"Senha do {AZURE['usuario']} (não aparece enquanto você digita): ")
    try:
        estado, diferencas = preparar(senha, sys.argv[1].strip().lower(), **AZURE)
    except Exception as erro:  # a mensagem sem a senha, por garantia
        texto = str(erro)
        for s in {senha, quote(senha, safe="")} - {""}:
            texto = texto.replace(s, "***")
        print(f"PAROU: {type(erro).__name__}: {texto}")
        return 1
    print(f"Banco {BANCO}: {estado}. Base inventada carregada.")
    print("\n".join(diferencas) if diferencas else "Conferência: 0 diferenças, linha por linha.")
    return 1 if diferencas else 0


if __name__ == "__main__":
    sys.exit(main())
