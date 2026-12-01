"""Rotina de backup da Base de Leads (04/11/2026).

Uso: python -I rotina_backup.py <banco.sqlite> [--destino PASTA ...]

Sem --destino, usa os três lugares combinados com Ricardo em 04/11/2026:
  1. no notebook:             C:\\Zebuembryo Loc\\02 - Comercial\\Leads\\Base de Dados\\Backups
  2. no OneDrive da empresa:  ...\\OneDrive - F Santanna\\Zebuembryo\\02 - Comercial\\Leads\\Base de Leads\\Backups
  3. no disco externo só da Zebuembryo: a unidade que tiver o arquivo ZEBUEMBRYO-BACKUP.txt na raiz,
     pasta <unidade>:\\Base de Leads\\Backups. Enquanto o disco não estiver ligado, este destino é pulado, com aviso.
Cada backup é conferido por backup_base.py (integridade, contagens, JSON legível, manifesto com SHA-256).
Uma falha num destino não impede os outros; no fim a rotina diz o que deu certo e o que falhou.
Nunca apaga nem sobrescreve backups. aplicar_lote.py chama esta rotina sozinho depois de gravar um lote.
"""
import argparse
import string
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import backup_base  # noqa: E402
from base_leads import BASE_VIVA, dizer, saida_utf8  # noqa: E402

NOTEBOOK = Path(r"C:\Zebuembryo Loc\02 - Comercial\Leads\Base de Dados\Backups")
ONEDRIVE = Path(r"C:\Users\RST\OneDrive - F Santanna\Zebuembryo\02 - Comercial\Leads\Base de Leads\Backups")
MARCA_DISCO = "ZEBUEMBRYO-BACKUP.txt"
PASTA_NO_DISCO = Path("Base de Leads") / "Backups"


def procurar_disco_externo(raizes=None):
    """A pasta de backup no disco externo, se ele estiver ligado (tem o arquivo-marca na raiz); senão None."""
    if raizes is None:
        raizes = [Path(f"{letra}:\\") for letra in string.ascii_uppercase if letra not in "ABC"]
    for raiz in raizes:
        try:
            if (Path(raiz) / MARCA_DISCO).is_file():
                return Path(raiz) / PASTA_NO_DISCO
        except OSError:
            continue
    return None


def executar(banco, destinos=None, raizes=None, saida=dizer):
    """Faz um backup conferido em cada destino. Devolve True só se todos deram certo."""
    if destinos is None:
        # Os destinos de verdade só recebem a base VIVA: um banco de teste nunca vai parar nos backups reais
        if Path(banco).resolve() != BASE_VIVA.resolve():
            saida(f"  BACKUP RECUSADO: os destinos combinados são só para a base viva ({BASE_VIVA}). "
                  f"Para outro banco, diga o destino com --destino.")
            return False
        alvos = [("notebook", NOTEBOOK), ("OneDrive da empresa", ONEDRIVE)]
        disco = procurar_disco_externo(raizes)
        if disco:
            alvos.append(("disco externo", disco))
        else:
            saida(f"AVISO: disco externo não encontrado (nenhuma unidade com {MARCA_DISCO} na raiz): destino pulado.")
    else:
        alvos = [(str(d), Path(d)) for d in destinos]
    tudo_ok = True
    for nome, pasta in alvos:
        try:
            backup_base.main(banco, pasta)
            saida(f"  backup ok: {nome}")
        except SystemExit as e:  # backup_base para com uma mensagem quando a conferência falha
            tudo_ok = False
            saida(f"  BACKUP FALHOU: {nome}: {e}")
        except Exception as e:  # disco cheio, pasta sem permissão...
            tudo_ok = False
            saida(f"  BACKUP FALHOU: {nome}: {type(e).__name__}: {e}")
    return tudo_ok


def main():
    saida_utf8()
    ap = argparse.ArgumentParser(description="Backup conferido da Base de Leads nos três destinos.")
    ap.add_argument("banco")
    ap.add_argument("--destino", action="append", help="pasta de destino (pode repetir); sem isto, os três destinos combinados")
    a = ap.parse_args()
    sys.exit(0 if executar(a.banco, a.destino) else 1)


if __name__ == "__main__":
    main()
