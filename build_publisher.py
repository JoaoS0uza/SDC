# build_publisher.py
# Script para gerar o executavel standalone do SDC Publisher.
# Uso: python build_publisher.py

import subprocess
import sys
from pathlib import Path
import shutil
import tempfile

# Diretorio base do projeto
BASE = Path(__file__).parent.resolve()
PUBLISHER_DIR = BASE / 'publisher'
DIST_DIR = BASE / 'dist'
BUILD_DIR = BASE / 'build'

# Limpa builds antigos
for d in [BUILD_DIR, DIST_DIR / 'SDC-Publisher']:
    if d.exists():
        print(f'Limpando {d}...')
        shutil.rmtree(d, ignore_errors=True)

# Detecta separador de add-data conforme plataforma
sep = ';' if sys.platform.startswith('win') else ':'

# Argumentos do PyInstaller
args = [
    sys.executable, '-m', 'PyInstaller',
    '--name=SDC-Publisher',
    '--onefile',
    '--windowed',
    f'--distpath={DIST_DIR}',
    f'--workpath={BUILD_DIR}',
    '--clean',
    '--noconfirm',
    # Forca inclusao do signing.py no bundle
    '--hidden-import=signing',
    # Adiciona o diretorio publisher ao path de busca de modulos
    f'--paths={PUBLISHER_DIR}',
    # Inclui signing.py explicitamente na raiz do bundle
    f'--add-data={PUBLISHER_DIR / "signing.py"}{sep}.',
    # Inclui a pasta keys se existir
    f'--add-data={PUBLISHER_DIR / "keys"}{sep}keys' if (PUBLISHER_DIR / 'keys').exists() else None,
    str(PUBLISHER_DIR / 'publisher_app.py'),
]

# Remove argumentos None (quando keys nao existe)
args = [a for a in args if a is not None]

print('Executando PyInstaller...')
print(' '.join(str(a) for a in args))
result = subprocess.run(args, cwd=str(BASE))

if result.returncode != 0:
    print('ERRO: PyInstaller falhou.')
    sys.exit(1)

print('\nBuild concluido com sucesso!')
print(f'Executavel: {DIST_DIR / "SDC-Publisher.exe"}')
