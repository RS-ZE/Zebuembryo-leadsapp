"""Backup seguro da Base de Leads (04/11/2026).

Uso: python -I backup_base.py <banco.sqlite> <pasta_destino>

Faz, numa pasta fora do banco vivo (ex.: OneDrive da empresa ou o disco externo):
  1. uma cópia fechada do banco pela API de backup do SQLite (nunca uma cópia pela metade,
     mesmo com o banco em uso);
  2. confere a cópia: integridade ok e as mesmas contagens do banco vivo;
  3. uma exportação JSON legível sem nenhuma ferramenta (mesmo formato do app antigo);
  4. uma linha no manifesto.csv com data, contagens e impressão digital (SHA-256) de cada arquivo.
Nunca sobrescreve um backup existente. Não apaga backups antigos.
"""
import csv
import hashlib
import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from base_leads import conectar, dizer, para_formato_app, saida_utf8  # noqa: E402

BRT = timezone(timedelta(hours=-3))
TABELAS = ("leads", "interacoes", "etapas", "canais", "config", "alteracoes")


def contagens(con):
    return {t: con.execute(f"SELECT count(*) FROM {t}").fetchone()[0] for t in TABELAS}


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as fh:
        for bloco in iter(lambda: fh.read(1 << 20), b""):
            h.update(bloco)
    return h.hexdigest()


def main(caminho_db, destino):
    destino = Path(destino)
    destino.mkdir(parents=True, exist_ok=True)
    carimbo = datetime.now(BRT).strftime("%Y%m%d-%H%M%S")
    copia = destino / f"base-leads_{carimbo}.sqlite"
    js = destino / f"base-leads_{carimbo}.json"
    if copia.exists() or js.exists():
        sys.exit(f"PARADO: já existe um backup com o carimbo {carimbo}.")

    viva = conectar(caminho_db)
    try:
        antes = contagens(viva)
        alvo = sqlite3.connect(copia)
        try:
            with alvo:
                viva.backup(alvo)
            alvo.execute("PRAGMA journal_mode = DELETE")  # cópia em um arquivo só, sem -wal
        finally:
            alvo.close()
        dados = para_formato_app(viva)
    finally:
        viva.close()

    chk = conectar(copia)
    try:
        integ = chk.execute("PRAGMA integrity_check").fetchone()[0]
        depois = contagens(chk)
    finally:
        chk.close()
    if integ != "ok" or depois != antes:
        copia.unlink(missing_ok=True)
        sys.exit(f"PARADO: cópia não conferiu (integridade={integ}, contagens {antes} x {depois}). Cópia removida.")

    js.write_text(json.dumps(dados, ensure_ascii=False, indent=1), encoding="utf-8")
    if len(dados["leads"]) != antes["leads"] or len(dados["interacoes"]) != antes["interacoes"]:
        sys.exit("PARADO: a exportação JSON não tem as mesmas contagens do banco.")

    man = destino / "manifesto.csv"
    novo = not man.exists()
    with open(man, "a", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh, delimiter=";")
        if novo:
            w.writerow(["quando", "arquivo", "leads", "interacoes", "alteracoes", "sha256"])
        for p in (copia, js):
            w.writerow([carimbo, p.name, antes["leads"], antes["interacoes"], antes["alteracoes"], sha256(p)])
    dizer(f"Backup ok: {copia.name} + {js.name} em {destino}")
    dizer(f"  leads {antes['leads']} | interações {antes['interacoes']} | alterações {antes['alteracoes']} | integridade ok")


if __name__ == "__main__":
    saida_utf8()
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
