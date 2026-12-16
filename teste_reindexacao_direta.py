# teste_reindexacao_direta.py
import os
import sys
from pathlib import Path

BASE = Path(__file__).parent.resolve()
if str(BASE) not in sys.path:
    sys.path.insert(0, str(BASE))

# Força reimportação limpa
modulos_remover = [k for k in sys.modules.keys() if 'server' in k]
for m in modulos_remover:
    del sys.modules[m]

from server.indexer import OrderIndexer
from server.database import upsert_order, get_order_count

print('=' * 60)
print('TESTE DE REINDEXACAO DIRETA')
print('=' * 60)

# Cria indexer fresco
idx = OrderIndexer()
print(f'\nIndexer criado. Stop event: {idx._stop_event.is_set()}')

# Força reset manual
idx._stop_event.clear()
print(f'Após clear: {idx._stop_event.is_set()}')

# Testa indexação de UMA pasta
print('\n[Indexando PURCHASE ORDER 2020...]')
try:
    count = idx.index_directory(r'Z:\PURCHASES\001 - PURCHASE ORDERS\PURCHASE ORDER 2020')
    print(f'Resultado: {count} pastas indexadas')
except Exception as e:
    print(f'ERRO: {e}')
    import traceback
    traceback.print_exc()

# Verifica total no banco
print(f'\nTotal no banco agora: {get_order_count()}')

print('\n' + '=' * 60)
input('Pressione Enter...')
