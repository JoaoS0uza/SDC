# diagnostico_forcado.py
import importlib
import sys
import os

# Remove qualquer cache do modulo folder_parsers
modulos_para_remover = [k for k in sys.modules.keys() if 'folder_parsers' in k]
for m in modulos_para_remover:
    del sys.modules[m]

# Agora importa fresco
from server.folder_parsers import parse_folder_name, _DEFAULT_PARSERS

print('=' * 60)
print('DIAGNOSTICO FORCADO - Modulo recarregado')
print('=' * 60)

# Mostra qual arquivo foi carregado
import server.folder_parsers as fp
print(f'\nArquivo carregado: {fp.__file__}')

# Mostra os parsers
print(f'\nParsers registrados ({len(_DEFAULT_PARSERS)}):')
for i, p in enumerate(_DEFAULT_PARSERS):
    print(f'  {i+1}. {p.__class__.__name__}')

# Testa com pastas REAIS do Z:
print('\n[Testes com pastas REAIS do Z:]')
pastas_teste = [
    r'Z:\PURCHASES\001 - PURCHASE ORDERS\PURCHASE ORDER 2021\2021-0001 - MC - tintas',
    r'Z:\PURCHASES\001 - PURCHASE ORDERS\PURCHASE ORDER 2020\2020-0001 - azoiques SNF',
    r'Z:\PURCHASES\001 - PURCHASE ORDERS\PURCHASE ORDER 2019\2019-012 - MERSE (laboratorio)',
]

for caminho in pastas_teste:
    nome = os.path.basename(caminho)
    existe = os.path.exists(caminho)
    resultado = parse_folder_name(nome)
    print(f'\n  Pasta: {nome}')
    print(f'  Existe no disco: {existe}')
    print(f'  Parse -> PC:"{resultado.pc_number}" Ano:"{resultado.year}" Forn:"{resultado.supplier}"')
    if not resultado.pc_number:
        print(f'  *** PROBLEMA: PC vazio! Parser nao reconheceu esta pasta.')

# Conta quantas pastas novas existem
print('\n[Contagem de pastas organizadas]')
for ano in ['2019', '2020', '2021']:
    caminho = fr'Z:\PURCHASES\001 - PURCHASE ORDERS\PURCHASE ORDER {ano}'
    if os.path.exists(caminho):
        pastas = [p for p in os.listdir(caminho) if os.path.isdir(os.path.join(caminho, p))]
        organizadas = [p for p in pastas if p[0:4].isdigit() and '-' in p[:10]]
        print(f'  {ano}: {len(organizadas)} pastas no formato AAAA-NNNN')

print('\n' + '=' * 60)
input('Pressione Enter para sair...')
