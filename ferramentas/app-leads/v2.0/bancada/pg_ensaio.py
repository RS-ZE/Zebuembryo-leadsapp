"""Um PostgreSQL de ensaio, só para as bancadas (30/11/2026; Release 2.1, fatia 11.1).

Cria um servidor novo numa pasta temporária (initdb), em 127.0.0.1 numa porta livre, sem senha (trust) e só com
dados inventados; no fim, para e apaga tudo. Os programas vêm de PG_BIN, ou da cópia de testes do notebook
(Ricardo, 30/11/2026: "Yes, download them"). A ordem do texto é a "C" (binária), a mesma do SQLite: o banco do app
no Azure é criado com LOCALE 'C' (schema_v2_pg.sql), para as listas virem na mesma ordem da 2.0.
"""
import os
import shutil
import socket
import subprocess
import tempfile
from contextlib import contextmanager
from pathlib import Path

PG_BIN = Path(os.environ.get("PG_BIN", r"C:\Zebuembryo Loc\02 - Comercial\Leads\Ferramentas\PostgreSQL 18.7 (testes)\pgsql\bin"))
QUIETO = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _porta_livre():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextmanager
def servidor():
    """Devolve o endereço (URI) do banco "postgres" de um servidor novo; no fim, para e apaga a pasta."""
    if not any((PG_BIN / f"pg_ctl{x}").exists() for x in (".exe", "")):
        raise RuntimeError(f"PostgreSQL de ensaio não encontrado em {PG_BIN} (defina PG_BIN)")
    pasta = Path(tempfile.mkdtemp(prefix="pg-ensaio-"))
    dados, porta = pasta / "dados", _porta_livre()
    try:
        subprocess.run([str(PG_BIN / "initdb"), "-D", str(dados), "-U", "ensaio", "--auth=trust", "--encoding=UTF8",
                        "--no-locale"], check=True, **QUIETO)
        # A saída num arquivo e nada herdado: com um pipe, quem chama esperaria o servidor fechar
        # fsync desligado: é um ensaio, mais rápido.
        subprocess.run([str(PG_BIN / "pg_ctl"), "-D", str(dados), "-l", str(pasta / "log.txt"), "-w",
                        "-o", f"-p {porta} -c listen_addresses=127.0.0.1 -c fsync=off", "start"], check=True, **QUIETO)
        try:
            yield f"postgresql://ensaio@127.0.0.1:{porta}/postgres"
        finally:
            subprocess.run([str(PG_BIN / "pg_ctl"), "-D", str(dados), "-w", "-m", "fast", "stop"], **QUIETO)
    finally:
        shutil.rmtree(pasta, ignore_errors=True)
