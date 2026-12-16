
import os
print("TESTE DE ACESSO")
print("=" * 40)

# Testa Z: com barras normais
caminhos = [
    r"Z:/PURCHASES/001 - PURCHASE ORDERS/PURCHASE ORDER 2020",
    r"Z:/PURCHASES/001 - PURCHASE ORDERS/PURCHASE ORDER 2019",
    r"Z:/PURCHASES/001 - PURCHASE ORDERS/PURCHASE ORDER 2021",
]

print("\n[Z: com barras normais]")
for c in caminhos:
    try:
        existe = os.path.exists(c)
        print(f"  {c}")
        print(f"    -> Existe: {existe}")
        if existe:
            pastas = [p for p in os.listdir(c) if os.path.isdir(os.path.join(c, p))]
            print(f"    -> Pastas: {len(pastas)}")
    except Exception as e:
        print(f"  {c}")
        print(f"    -> ERRO: {e}")

# Testa UNC
print("\n[UNC]")
unc = r"//BRCA-DC2.FLOPAMDOBRASIL/DFS_FLOPAMDOBRASIL/PURCHASES/001 - PURCHASE ORDERS/PURCHASE ORDER 2020"
try:
    existe = os.path.exists(unc)
    print(f"  {unc}")
    print(f"    -> Existe: {existe}")
    if existe:
        pastas = [p for p in os.listdir(unc) if os.path.isdir(os.path.join(unc, p))]
        print(f"    -> Pastas: {len(pastas)}")
except Exception as e:
    print(f"  {unc}")
    print(f"    -> ERRO: {e}")

print("\n" + "=" * 40)
input("Pressione Enter...")
