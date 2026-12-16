# ============================================================
#  build_client.py
#  Script de build PyInstaller para o Cliente SNF
#  Uso: python build_client.py [--onefile|--onedir]
# ============================================================

import os
import sys
import shutil
import subprocess
import argparse
from pathlib import Path
from datetime import datetime

APP_NAME = "SNF_Consulta_PCs"
APP_VERSION = "2.0.0"
APP_DESC = "Consulta e Follow-up de Ordens de Compra SNF"

# Diretorios
ROOT_DIR = Path(__file__).resolve().parent
CLIENT_DIR = ROOT_DIR / "client"
BUILD_DIR = ROOT_DIR / "build"
DIST_DIR = ROOT_DIR / "dist"
SPEC_DIR = ROOT_DIR / "spec"


def check_pyinstaller() -> str:
    """Verifica se PyInstaller esta instalado e retorna o caminho."""
    try:
        import PyInstaller  # noqa: F401
        result = subprocess.run(
            [sys.executable, "-m", "PyInstaller", "--version"],
            capture_output=True, text=True, check=True
        )
        print(f"[OK] PyInstaller {result.stdout.strip()}")
        return sys.executable + " -m PyInstaller"
    except Exception:
        print("[INFO] PyInstaller nao encontrado. Instalando...")
        subprocess.run(
            [sys.executable, "-m", "pip", "install", "pyinstaller>=6.0"],
            check=True
        )
        return sys.executable + " -m PyInstaller"


def clean_previous_builds():
    """Remove builds anteriores."""
    for d in [BUILD_DIR, DIST_DIR, SPEC_DIR]:
        if d.exists():
            print(f"[CLEAN] Removendo {d}")
            shutil.rmtree(d)


def _posix_path(p: Path) -> str:
    """Retorna caminho com barras normais (/) para evitar escape sequences."""
    return str(p).replace("\\", "/")


def generate_spec_file(onefile: bool) -> Path:
    """Gera arquivo .spec customizado para o build."""
    SPEC_DIR.mkdir(parents=True, exist_ok=True)
    spec_path = SPEC_DIR / f"{APP_NAME}.spec"

    # Caminhos com barras normais para evitar \S, \v, etc. no .spec
    main_py = _posix_path(CLIENT_DIR / "main.py")
    root_dir = _posix_path(ROOT_DIR)
    spec_dir = _posix_path(SPEC_DIR)
    client_dir = _posix_path(CLIENT_DIR)
    icon_path = _posix_path(CLIENT_DIR / "assets" / "icon.ico")
    version_path = _posix_path(SPEC_DIR / "version_info.txt")

    # Arquivos a serem incluidos (data files)
    datas = []
    if (CLIENT_DIR / "assets").exists():
        assets_src = _posix_path(CLIENT_DIR / "assets")
        datas.append(f"('{assets_src}', 'client/assets')")

    # Binarios ocultos que PyInstaller pode nao detectar
    hidden_imports = [
        "client.ui_main",
        "client.ui_consulta",
        "client.ui_followup",
        "client.ui_config",
        "client.ui_admin",
        "client.api_client",
        "client.database",
        "PyQt6.sip",
        "PyQt6.QtCore",
        "PyQt6.QtGui",
        "PyQt6.QtWidgets",
    ]

    hidden_imports_str = ",\n    ".join(f"'{h}'" for h in hidden_imports)
    datas_str = ",\n    ".join(datas) if datas else ""

    console = "False"  # Sem console em producao; mude para True para debug

    spec_content = f'''# -*- mode: python ; coding: utf-8 -*-

from PyInstaller.building.build_main import Analysis, PYZ, EXE, COLLECT, BUNDLE

a = Analysis(
    ['{main_py}'],
    pathex=['{root_dir}'],
    binaries=[],
    datas=[{datas_str}],
    hiddenimports=[
    {hidden_imports_str}
    ],
    hookspath=[],
    hooksconfig={{}},
    runtime_hooks=[],
    excludes=[
        'matplotlib',
        'numpy',
        'pandas',
        'scipy',
        'tkinter',
        'unittest',
        'pydoc',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='{APP_NAME}',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console={console},
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version='{version_path}',
    icon='{icon_path}' if os.path.exists('{icon_path}') else None,
)
'''

    spec_path.write_text(spec_content, encoding="utf-8")
    print(f"[SPEC] Gerado: {spec_path}")
    return spec_path


def generate_version_info():
    """Gera arquivo de informacoes de versao para Windows."""
    version_info = f"""VSVersionInfo(
  ffi=FixedFileInfo(
    filevers=({APP_VERSION.replace('.', ', ')}, 0),
    prodvers=({APP_VERSION.replace('.', ', ')}, 0),
    mask=0x3f,
    flags=0x0,
    OS=0x40004,
    fileType=0x1,
    subtype=0x0,
    date=(0, 0)
  ),
  kids=[
    StringFileInfo(
      [
      StringTable(
        '040904B0',
        [StringStruct('CompanyName', 'TI Flopam do Brasil'),
        StringStruct('FileDescription', '{APP_DESC}'),
        StringStruct('FileVersion', '{APP_VERSION}'),
        StringStruct('InternalName', '{APP_NAME}'),
        StringStruct('LegalCopyright', '© 2026 SNF Flopam do Brasil'),
        StringStruct('OriginalFilename', '{APP_NAME}.exe'),
        StringStruct('ProductName', '{APP_NAME}'),
        StringStruct('ProductVersion', '{APP_VERSION}')])
      ]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
"""
    version_path = SPEC_DIR / "version_info.txt"
    version_path.write_text(version_info, encoding="utf-8")


def build(spec_path: Path, onefile: bool):
    """Executa o build via PyInstaller.

    Nota: quando um .spec e fornecido, --onedir/--onefile nao sao
    aceitos como argumentos de CLI. O modo deve estar definido no .spec.
    """
    cmd = [
        sys.executable, "-m", "PyInstaller",
        str(spec_path),
        "--clean",
        "--noconfirm",
        "--distpath", str(DIST_DIR),
        "--workpath", str(BUILD_DIR),
    ]
    # NAO adicionar --onedir/--onefile aqui — o PyInstaller rejeita
    # essas flags quando um arquivo .spec e passado.

    print(f"[BUILD] Executando: {' '.join(cmd)}")
    result = subprocess.run(cmd, capture_output=False, text=True)

    if result.returncode != 0:
        print("[ERRO] Build falhou.")
        sys.exit(1)

    print(f"[OK] Build concluido em: {DIST_DIR}")


def create_installer_package():
    """Cria pacote ZIP do instalador para distribuicao."""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    zip_name = f"{APP_NAME}_v{APP_VERSION}_{timestamp}"
    zip_path = DIST_DIR / f"{zip_name}.zip"

    # Copia scripts auxiliares para o dist
    for script in ["install.ps1", "run.bat"]:
        src = ROOT_DIR / script
        if src.exists():
            shutil.copy2(src, DIST_DIR / script)

    # Cria ZIP
    shutil.make_archive(str(zip_path).replace(".zip", ""), "zip", DIST_DIR)
    print(f"[OK] Pacote de distribuicao: {zip_path}")
    return zip_path


def main():
    parser = argparse.ArgumentParser(description=f"Build {APP_NAME} v{APP_VERSION}")
    parser.add_argument("--onefile", action="store_true", help="Build unico .exe (maior, mais lento no startup)")
    parser.add_argument("--onedir", action="store_true", help="Build em pasta (padrao, recomendado)")
    parser.add_argument("--clean", action="store_true", help="Limpa builds anteriores")
    parser.add_argument("--no-zip", action="store_true", help="Nao gera pacote ZIP de distribuicao")
    args = parser.parse_args()

    onefile = args.onefile
    if not onefile and not args.onedir:
        args.onedir = True  # Padrao

    print(f"=" * 60)
    print(f"  Build {APP_NAME} v{APP_VERSION}")
    print(f"  Modo: {'onefile' if onefile else 'onedir'}")
    print(f"=" * 60)

    check_pyinstaller()

    if args.clean:
        clean_previous_builds()

    SPEC_DIR.mkdir(parents=True, exist_ok=True)
    generate_version_info()
    spec_path = generate_spec_file(onefile)
    build(spec_path, onefile)

    if not args.no_zip:
        create_installer_package()

    print(f"\n[OK] Build finalizado com sucesso!")
    print(f"  Dist: {DIST_DIR}")


if __name__ == "__main__":
    main()
