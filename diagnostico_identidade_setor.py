# ============================================================
#  diagnostico_identidade_setor.py
#  Diagnostica identificadores de "setor" disponíveis no Windows,
#  para decidir como a pagina web (opcao C) identifica o setor do
#  visitante SEM instalar nada e SEM login novo.
#
#  COMO USAR:
#    Rode este script em UMA MAQUINA DE CADA SETOR (incluindo
#    compras e almoxarifado). Compare as saidas: o atributo que
#    DIFERE entre setores e se repete DENTRO do mesmo setor e o
#    candidato vencedor.
#
#  PRIVACIDADE: coleta apenas identificadores tecnicos (nome da
#  maquina, IPs, usuario, grupos de AD, impressoras, variaveis de
#  ambiente, MACs). Nenhuma senha ou dado pessoal e coletado.
#  Funciona fora do projeto (nao importa nada do SDC).
# ============================================================
import getpass
import os
import re
import shutil
import socket
import subprocess
import sys

# Mascara valores de variaveis sensiveis (o diagnostico da sessao anterior
# expôs a senha do SharePoint no output — nao repetir).
_SENSIVEL_RE = re.compile(r"PASS|TOKEN|SECRET|CRED|KEY", re.IGNORECASE)


def _mascarar(chave: str, valor: str) -> str:
    if _SENSIVEL_RE.search(chave):
        return "***" + str(valor)[-2:] if valor else "***"
    return valor

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")
    sys.stderr.reconfigure(encoding="utf-8", errors="backslashreplace")
except Exception:
    pass

IS_WINDOWS = sys.platform.startswith("win")


def secao(titulo: str) -> None:
    print("")
    print("=" * 64)
    print(titulo)
    print("=" * 64)


def rodar(cmd: list, timeout: int = 20) -> str:
    """Roda comando e retorna stdout; nunca levanta excecao."""
    try:
        p = subprocess.run(
            cmd, capture_output=True, text=True,
            timeout=timeout, encoding="utf-8", errors="replace",
        )
        return (p.stdout or "") + (p.stderr or "")
    except Exception as e:
        return f"<falhou: {e}>"


def fase1_identidade() -> None:
    secao("FASE 1 — IDENTIDADE BASICA DA MAQUINA/SESSAO")
    print(f"  hostname            {socket.gethostname()}")
    print(f"  FQDN                {socket.getfqdn()}")
    print(f"  usuario logado      {getpass.getuser()}")
    print(f"  USERNAME            {os.environ.get('USERNAME', '?')}")
    print(f"  USERDOMAIN          {os.environ.get('USERDOMAIN', '?')}")
    print(f"  LOGONSERVER         {os.environ.get('LOGONSERVER', '?')}")
    print(f"  USERDNSDOMAIN       {os.environ.get('USERDNSDOMAIN', '?')}")
    print(f"  SESSIONNAME         {os.environ.get('SESSIONNAME', '?')}")


def fase2_rede() -> None:
    secao("FASE 2 — REDE (IP / SUB-REDE / GATEWAY)")
    print("  -- IP local (todas as interfaces) --")
    try:
        host = socket.gethostname()
        print("  " + rodar(["ipconfig"]).strip().replace(
            "\n", "\n  ") if IS_WINDOWS else
            "  " + rodar(["ip", "addr"]).strip().replace("\n", "\n  "))
    except Exception as e:
        print(f"  <falhou: {e}>")
    if IS_WINDOWS:
        print("  -- Resumo IPv4 + gateway (PowerShell) --")
        print("  " + rodar([
            "powershell", "-NoProfile", "-Command",
            "Get-NetIPAddress -AddressFamily IPv4 | "
            "Select-Object InterfaceAlias,IPAddress,PrefixLength | "
            "Format-Table -AutoSize | Out-String -Width 120",
        ]).strip().replace("\n", "\n  "))
        print("  -- Gateway padrao --")
        print("  " + rodar([
            "powershell", "-NoProfile", "-Command",
            "Get-NetRoute -DestinationPrefix 0.0.0.0/0 | "
            "Select-Object InterfaceAlias,NextHop | "
            "Format-Table -AutoSize | Out-String -Width 120",
        ]).strip().replace("\n", "\n  "))


def fase3_grupos_ad() -> None:
    secao("FASE 3 — GRUPOS DO ACTIVE DIRECTORY DO USUARIO")
    if not IS_WINDOWS:
        print("  <somente Windows>")
        return
    saida = rodar(["whoami", "/groups"], timeout=15)
    linhas = [l.rstrip() for l in saida.splitlines() if l.strip()]
    print(f"  ({len(linhas)} linhas — procure grupos com nome de setor)")
    for l in linhas:
        print("  " + l)


def fase4_variaveis() -> None:
    secao("FASE 4 — VARIAVEIS DE AMBIENTE (destaque para as NAO padrao)")
    padrao = {
        "ALLUSERSPROFILE", "APPDATA", "COMMONPROGRAMFILES",
        "COMMONPROGRAMFILES(X86)", "COMPUTERNAME", "COMSPEC",
        "DRIVERDATA", "HOMEDRIVE", "HOMEPATH", "LOCALAPPDATA",
        "LOGONSERVER", "NUMBER_OF_PROCESSORS", "OS", "PATH",
        "PATHEXT", "PROCESSOR_ARCHITECTURE", "PROCESSOR_IDENTIFIER",
        "PROCESSOR_LEVEL", "PROCESSOR_REVISION", "PROGRAMDATA",
        "PROGRAMFILES", "PROGRAMFILES(X86)", "PSMODULEPATH",
        "PUBLIC", "SESSIONNAME", "SYSTEMDRIVE", "SYSTEMROOT",
        "TEMP", "TMP", "USERDOMAIN", "USERDOMAIN_ROAMINGPROFILE",
        "USERNAME", "USERPROFILE", "WINDIR", "COMSPEC", "Z_PATH",
        "COMMONPROGRAMW6432", "PROGRAMW6432",
    }
    for chave in sorted(os.environ):
        marca = "   <-- NAO PADRAO (candidato!)" \
            if chave.upper() not in padrao else ""
        print(f"  {chave}={_mascarar(chave, os.environ[chave])}{marca}")


def fase5_impressoras() -> None:
    secao("FASE 5 — IMPRESSORAS INSTALADAS (espelham o setor?)")
    if not IS_WINDOWS:
        print("  <somente Windows>")
        return
    print("  " + rodar([
        "powershell", "-NoProfile", "-Command",
        "Get-Printer | Select-Object Name,PrinterStatus,PortName | "
        "Format-Table -AutoSize | Out-String -Width 140",
    ]).strip().replace("\n", "\n  "))


def fase6_mapeamentos() -> None:
    secao("FASE 6 — UNIDADES MAPEADAS (net use)")
    if not IS_WINDOWS:
        print("  <somente Windows>")
        return
    print("  " + rodar(["net", "use"]).strip().replace("\n", "\n  "))


def fase7_macs() -> None:
    secao("FASE 7 — ADAPTADORES DE REDE (MAC — identifica a maquina)")
    if not IS_WINDOWS:
        print("  <somente Windows>")
        return
    print("  " + rodar([
        "powershell", "-NoProfile", "-Command",
        "Get-NetAdapter | Select-Object Name,InterfaceDescription,"
        "MacAddress,Status | Format-Table -AutoSize | "
        "Out-String -Width 140",
    ]).strip().replace("\n", "\n  "))


def resumo() -> None:
    secao("RESUMO — COMO ANALISAR")
    print("""
  1. Rode em UMA maquina DE CADA setor (compras, almoxarifado e 2-3
     setores requisitantes diferentes).
  2. Compare as saidas lado a lado procurando um atributo que:
       (a) DIFERE entre setores distintos;
       (b) se repete ENTRE maquinas do MESMO setor;
       (c) e estavel (nao muda a cada boot/login).
  3. Ordem de desejo tecnico:
       - Sub-rede/IP por setor  -> auth por IP no servidor (zero login)
       - Grupo de AD por setor  -> login simples validado no AD
       - Nome da maquina        -> tabela maquina->setor no servidor
       - Variavel de ambiente   -> GPO setando SETOR=xxx (a TI cria)
  4. Se NADA diferir, a alternativa e login com usuario/senha do
     Windows validado contra o AD (o usuario ja carrega os grupos).
  Nada neste script altera a maquina. E somente leitura.""")


def main() -> int:
    print("=" * 64)
    print("DIAGNOSTICO DE IDENTIDADE DE SETOR (somente leitura)")
    print("=" * 64)
    fase1_identidade()
    fase2_rede()
    fase3_grupos_ad()
    fase4_variaveis()
    fase5_impressoras()
    fase6_mapeamentos()
    fase7_macs()
    resumo()
    print("")
    input("Pressione Enter para sair...")
    return 0


if __name__ == "__main__":
    sys.exit(main())
