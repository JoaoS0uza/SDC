# diagnostico_simples.py
import os
import sys
import re

print('=' * 60)
print('DIAGNOSTICO SIMPLES DE INDEXACAO')
print('=' * 60)

# Verifica se o arquivo folder_parsers.py existe e tem o parser
parser_file = r'C:\SNF\snf_compras\server\folder_parsers.py'
print(f'\n[1] Arquivo folder_parsers.py existe: {os.path.exists(parser_file)}')

if os.path.exists(parser_file):
    with open(parser_file, 'r', encoding='utf-8') as f:
        content = f.read()
    has_organized = 'OrganizedFolderParser' in content
    print(f'[2] Tem OrganizedFolderParser: {has_organized}')

    # Mostra as classes que estao no arquivo
    classes = re.findall(r'class (\w+)', content)
    print(f'[3] Classes encontradas: {classes}')

# Verifica caminhos configurados
print('\n[4] Caminhos de YEAR_FOLDERS:')
caminhos = [
    r'Z:\PURCHASES\001 - PURCHASE ORDERS\PURCHASE ORDER 2019',
    r'Z:\PURCHASES\001 - PURCHASE ORDERS\PURCHASE ORDER 2020',
    r'Z:\PURCHASES\001 - PURCHASE ORDERS\PURCHASE ORDER 2021',
]
for caminho in caminhos:
    existe = os.path.exists(caminho)
    print(f'    {caminho}')
    print(f'    -> Existe: {existe}')
    if existe:
        try:
            itens = os.listdir(caminho)
            pastas = [p for p in itens if os.path.isdir(os.path.join(caminho, p))]
            print(f'    -> Total de itens: {len(itens)}')
            print(f'    -> Total de pastas: {len(pastas)}')
            print(f'    -> Primeiras 5 pastas: {pastas[:5]}')
        except Exception as e:
            print(f'    -> ERRO: {e}')

# Teste manual do regex
print('\n[5] Teste de regex manual:')
pattern = re.compile(r'^(\d{4})-(\d{3,4}[A-Z]?)\s*-\s*(.*)$', re.IGNORECASE)
testes = [
    '2021-0001 - MC - tintas',
    '2020-0375 - JUNTA - MAGNALUX',
    '2019-063A - FERRAMENTAS GERAIS',
]
for nome in testes:
    match = pattern.match(nome)
    if match:
        print(f'    OK: {nome} -> PC:{match.group(2)} Ano:{match.group(1)}')
    else:
        print(f'    FALHOU: {nome}')

print('\n' + '=' * 60)
input('Pressione Enter para sair...')
