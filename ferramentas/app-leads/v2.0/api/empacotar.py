"""Monta a pasta que vai para o site da Release 2.1 (30/11/2026; fatia 11.5) e confere o pacote.

A pasta tem site/ (index.html, as fontes, staticwebapp.config.json) e api/ com a função do Azure e os módulos de que
ela precisa, todos lado a lado (a base, o PostgreSQL, as rotas da 2.0, o lote). Só código, nunca dados nem senhas.
As duas ficam separadas: o código da API nunca vai junto com o conteúdo estático do site.
O swa deploy não instala os pacotes Python no Azure, então eles entram em api/.python_packages/lib/site-packages, na
versão Linux do Python 3.11, a partir da pasta baixada em 01/12/2026 (Ricardo, read 01:57: "Yes, download it"), sem rede.
A conferência roda a API do pacote numa base na memória, com um login inventado, sem o Azure: se faltar um módulo, para.

Uso:  python -I -B empacotar.py <pasta nova>      (a pasta não pode existir: nada é sobrescrito)
"""
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

AQUI = Path(__file__).resolve().parent
V2 = AQUI.parent
FERRAMENTAS = V2.parent.parent
PAGINA = V2 / "app" / "app-leads-v2.html"
PAGINA_SAIU = V2 / "app" / "saiu.html"  # depois de "Sair", aberta sem login (staticwebapp.config.json)
FONTES = V2.parent / "fontes"
PACOTES_LINUX = Path(os.environ.get("LEADS_PACOTES_LINUX",
                                    r"C:\Zebuembryo Loc\02 - Comercial\Leads\Ferramentas\Pacotes Linux (API 2.1)"))
LINUX = ["--only-binary=:all:", "--implementation", "cp", "--python-version", "3.11", "--abi", "cp311", "--abi", "abi3",
         "--abi", "none", "--platform", "manylinux_2_28_x86_64", "--platform", "manylinux_2_17_x86_64",
         "--platform", "manylinux2014_x86_64", "--platform", "any"]
API = [AQUI / n for n in ("function_app.py", "host.json", "requirements.txt", "api_leads.py")] + [
    V2 / "base" / n for n in ("base_v2.py", "motor_pg.py", "planilha_xlsx.py", "schema_v2.sql", "schema_v2_pg.sql")] + [
    V2 / "servidor" / "servidor_v2.py", V2 / "lote" / "aplicar_lote_v2.py"] + [
    FERRAMENTAS / "base-leads" / n for n in ("aplicar_lote.py", "base_leads.py", "schema.sql")]

CONFERIR = r'''
import base64, json, sys
sys.path.insert(0, sys.argv[1])
import api_leads, base_v2 as b
con, ricardo = b.criar(":memory:", "Ricardo Suarez")
b.salvar_equipe(con, ricardo, {}, emails={str(ricardo): "ricardo@zebuembryo.com"})
p = base64.b64encode(json.dumps({"userDetails": "ricardo@zebuembryo.com", "userRoles": ["authenticated", "equipe"]}).encode()).decode()
status, r = api_leads.tratar(con, {"metodo": "GET", "caminho": "/api/eu", "cabecalhos": {"x-ms-client-principal": p}, "corpo": b""})
assert status == 200 and r["nome"] == "Ricardo Suarez", (status, r)
assert "api_leads" in sys.modules and sys.modules["base_v2"].__file__.startswith(sys.argv[1]), sys.modules["base_v2"].__file__
print("pacote conferido: a API do pacote respondeu", r["nome"])
'''


def main():
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    saida = Path(sys.argv[1])
    if saida.exists():
        print(f"RECUSADO: {saida} já existe (nada é sobrescrito).")
        return 1
    faltam = [str(f) for f in [PAGINA, PAGINA_SAIU, *API] if not f.is_file()] + [str(PACOTES_LINUX)] * (not PACOTES_LINUX.is_dir())
    if faltam:
        print("RECUSADO: faltam", ", ".join(faltam))
        return 1
    site = saida / "site"
    (saida / "api").mkdir(parents=True)
    (site / "fontes").mkdir(parents=True)
    shutil.copy2(PAGINA, site / "index.html")
    shutil.copy2(PAGINA_SAIU, site / "saiu.html")
    shutil.copy2(AQUI / "staticwebapp.config.json", site / "staticwebapp.config.json")
    for f in FONTES.glob("*.woff2"):
        shutil.copy2(f, site / "fontes" / f.name)
    for f in API:
        shutil.copy2(f, saida / "api" / f.name)
    pacotes = saida / "api" / ".python_packages" / "lib" / "site-packages"
    r = subprocess.run([sys.executable, "-m", "pip", "install", "--disable-pip-version-check", "--no-index", "--find-links",
                        str(PACOTES_LINUX), "--target", str(pacotes), *LINUX, "-r", str(saida / "api" / "requirements.txt")],
                       capture_output=True, text=True, encoding="utf-8", errors="replace")
    if r.returncode != 0 or not all((pacotes / n).exists() for n in ("psycopg_binary", "typing_extensions.py")):
        print("RECUSADO: os pacotes Linux não entraram:", (r.stdout + r.stderr).strip()[-800:])
        return 3
    r = subprocess.run([sys.executable, "-I", "-B", "-c", CONFERIR, str(saida / "api")], capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    print(r.stdout.strip() or r.stderr.strip()[-800:])
    if r.returncode != 0:
        return 3
    for f in sorted(saida.rglob("*")):
        if f.is_file() and pacotes not in f.parents:
            print(f"{hashlib.sha256(f.read_bytes()).hexdigest()[:16]}  {f.relative_to(saida)}")
    print("pacotes Linux:", ", ".join(sorted(d.name for d in pacotes.glob("*.dist-info"))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
