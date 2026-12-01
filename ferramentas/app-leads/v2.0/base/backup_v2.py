"""Backup de uma base V2.0 (26/11/2026), como o de hoje (base-leads/backup_base.py) sem a exportação JSON no
formato do app antigo: a V2.0 se lê pela própria base.

Uso:  python -I -B backup_v2.py <base V2.0> <pasta de destino>

1. uma cópia fechada pela API de backup do SQLite (nunca uma cópia pela metade, mesmo com a base em uso);
2. a cópia confere: integridade ok e as mesmas contagens da base;
3. uma linha no manifesto.csv da pasta, no formato de hoje: quando;arquivo;leads;interacoes;alteracoes;sha256.
Nunca sobrescreve um backup; não apaga os antigos.
"""
import csv
import hashlib
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

BRT = timezone(timedelta(hours=-3))
TABELAS = ("leads", "interacoes", "alteracoes")
CABECALHO = ["quando", "arquivo", "leads", "interacoes", "alteracoes", "sha256"]


def contagens(con):
    return [con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in TABELAS]


def fazer_backup(banco, pasta, agora=None):
    """Faz o backup e devolve o caminho da cópia. Para (ValueError) se algo não confere; a cópia ruim é apagada."""
    banco, pasta = Path(banco), Path(pasta)
    if not banco.is_file() or not pasta.is_dir():
        raise ValueError("a base e a pasta de destino precisam existir")
    quando = (agora or datetime.now(BRT)).strftime("%Y%m%d-%H%M%S")
    alvo = pasta / f"base-leads-v2_{quando}.sqlite"
    if alvo.exists():
        raise ValueError(f"o backup {alvo.name} já existe: nada foi sobrescrito")
    origem = sqlite3.connect(f"file:{banco.resolve().as_posix()}?mode=ro", uri=True)
    destino = sqlite3.connect(alvo)
    bom = igual = False
    try:
        origem.backup(destino)
        bom = destino.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        n = contagens(destino)
        igual = n == contagens(origem)
    finally:
        destino.close()
        origem.close()
        if not (bom and igual):
            alvo.unlink(missing_ok=True)  # uma cópia que falhou, no meio ou na conferência, não fica na pasta
    if not (bom and igual):
        raise ValueError("a cópia não conferiu (integridade ou contagens): nada foi guardado. Tente de novo")
    sha = hashlib.sha256(alvo.read_bytes()).hexdigest()
    manifesto = pasta / "manifesto.csv"
    novo = not manifesto.exists()
    with open(manifesto, "a", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter=";")
        if novo:
            w.writerow(CABECALHO)
        w.writerow([quando, alvo.name, *n, sha])
    return alvo


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("Uso: python -I -B backup_v2.py <base V2.0> <pasta de destino>")
    try:
        print(f"OK: {fazer_backup(sys.argv[1], sys.argv[2])}")
    except ValueError as e:
        sys.exit(f"PARADO: {e}")
