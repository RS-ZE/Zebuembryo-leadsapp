"""Rotina de backup da base V2.0 (27/11/2026; fatia 10.1, Plano-da-troca-v2.0-2026-11-27.md, T3 e T4).

Uso: python -I -B rotina_backup_v2.py <base V2.0> [--destino PASTA ...]

Sem --destino: os três lugares de hoje (rotina_backup.py, combinados com Ricardo em 04/11/2026), em pastas novas
"Backups V2.0" ao lado das de hoje (T4: os dois formatos nunca se misturam num manifesto):
  1. no notebook:             C:\\Zebuembryo Loc\\02 - Comercial\\Leads\\Base de Dados\\Backups V2.0
  2. no OneDrive da empresa:  ...\\OneDrive - F Santanna\\Zebuembryo\\02 - Comercial\\Leads\\Base de Leads\\Backups V2.0
  3. no disco externo só da Zebuembryo (o do arquivo-marca, como hoje): <unidade>:\\Base de Leads\\Backups V2.0
Cada backup é o de backup_v2.py (API de backup do SQLite, integridade, contagens, manifesto com SHA-256). A rotina
nunca cria pasta: uma que falta é uma falha daquele lugar (as pastas do OneDrive da empresa são feitas pela equipe).
Uma falha num lugar não impede os outros; nunca apaga nem sobrescreve. aplicar_lote_v2.py chama esta rotina depois
de gravar um lote.
"""
import argparse
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
sys.path.insert(0, str(AQUI))
sys.path.insert(0, str(AQUI.parent.parent.parent / "base-leads"))
import backup_v2  # noqa: E402
from base_leads import dizer, saida_utf8  # noqa: E402
from rotina_backup import MARCA_DISCO, procurar_disco_externo  # noqa: E402,F401  o disco externo é o mesmo de hoje

BASE_VIVA = Path(r"C:\Zebuembryo Loc\02 - Comercial\Leads\Base de Dados\base-leads-v2.sqlite")  # T3; a mesma do servidor_v2
PASTA = "Backups V2.0"
NOTEBOOK = Path(r"C:\Zebuembryo Loc\02 - Comercial\Leads\Base de Dados") / PASTA
ONEDRIVE = Path(r"C:\Users\RST\OneDrive - F Santanna\Zebuembryo\02 - Comercial\Leads\Base de Leads") / PASTA


def executar(banco, destinos=None, raizes=None, saida=dizer):
    """Faz um backup conferido em cada lugar. Devolve True só se todos deram certo."""
    if destinos is None:
        # os lugares de verdade só recebem a base viva V2.0: uma base de teste nunca vai parar nos backups reais
        if Path(banco).resolve() != BASE_VIVA.resolve():
            saida(f"  BACKUP RECUSADO: os lugares combinados são só para a base viva V2.0 ({BASE_VIVA}). "
                  f"Para outra base, diga a pasta com --destino.")
            return False
        alvos = [("notebook", NOTEBOOK), ("OneDrive da empresa", ONEDRIVE)]
        disco = procurar_disco_externo(raizes)
        if disco:
            alvos.append(("disco externo", disco.parent / PASTA))
        else:
            saida(f"AVISO: disco externo não encontrado (nenhuma unidade com {MARCA_DISCO} na raiz): lugar pulado.")
    else:
        alvos = [(str(d), Path(d)) for d in destinos]
    tudo_ok = True
    for nome, pasta in alvos:
        if not pasta.is_dir():
            tudo_ok = False
            saida(f"  BACKUP FALHOU: {nome}: a pasta não existe ({pasta}); a rotina não cria pastas")
            continue
        try:
            saida(f"  backup ok: {nome} ({backup_v2.fazer_backup(banco, pasta).name})")
        except ValueError as e:  # backup_v2 para com a razão quando a cópia não confere
            tudo_ok = False
            saida(f"  BACKUP FALHOU: {nome}: {e}")
        except Exception as e:  # disco cheio, pasta sem permissão...
            tudo_ok = False
            saida(f"  BACKUP FALHOU: {nome}: {type(e).__name__}: {e}")
    return tudo_ok


def main():
    saida_utf8()
    ap = argparse.ArgumentParser(description="Backup conferido da base V2.0 nos três lugares.")
    ap.add_argument("banco")
    ap.add_argument("--destino", action="append", help="pasta de destino (pode repetir); sem isto, os três lugares")
    a = ap.parse_args()
    sys.exit(0 if executar(a.banco, a.destino) else 1)


if __name__ == "__main__":
    main()
