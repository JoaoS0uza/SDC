# organizar_pedidos.ps1
# Copia arquivos para pastas nomeadas com numero + fornecedor.
# Originais sao mantidos.

$basePath = 'Z:\PURCHASES\001 - PURCHASE ORDERS'
$folders = @('PURCHASE ORDER 2019','PURCHASE ORDER 2020','PURCHASE ORDER 2021')

foreach ($folderName in $folders) {
    $pastaAno = Join-Path $basePath $folderName
    if (!(Test-Path $pastaAno)) { Write-Warning "Nao encontrado: $pastaAno"; continue }
    Write-Host "`n>>> $folderName" -ForegroundColor Cyan
    Set-Location $pastaAno

    # Agrupa por numero de pedido
    $grupos = @{}
    Get-ChildItem -File | ForEach-Object {
        $nome = $_.BaseName
        if ($nome -match '(\d{4})\s*[-]?\s*(\d{3,4}[A-Z]?)') {
            $pedido = "$($Matches[1])-$($Matches[2])"
            if (-not $grupos[$pedido]) { $grupos[$pedido] = @() }
            $grupos[$pedido] += $_
        } else {
            Write-Warning "  IGNORADO: $($_.Name)"
        }
    }

    foreach ($pedido in $grupos.Keys) {
        $arqs = $grupos[$pedido]
        # Extrai fornecedor do primeiro arquivo
        $nomeBase = $arqs[0].BaseName
        # Remove prefixos comuns e o numero do pedido do inicio
        $sufixo = $nomeBase -replace '^PO\s*', '' -replace '^MC\s*[-]?\s*', '' -replace '^RM\s*[-]?\s*', '' -replace '^(\d{4})\s*[-]?\s*(\d{3,4}[A-Z]?)\s*[-]?\s*', ''
        $sufixo = $sufixo.Trim(' -')
        if ($sufixo.Length -lt 2) { $nomePasta = $pedido }
        else { $nomePasta = "$pedido - $sufixo" }
        $nomePasta = $nomePasta -replace '[<>:"/\\|?*]', '_'

        $novaPasta = Join-Path $pastaAno $nomePasta
        if (!(Test-Path $novaPasta)) {
            New-Item -ItemType Directory -Path $novaPasta | Out-Null
            Write-Host "  [PASTA] $nomePasta" -ForegroundColor DarkGray
        }

        foreach ($arquivo in $arqs) {
            $destino = Join-Path $novaPasta $arquivo.Name
            if (!(Test-Path $destino)) {
                Copy-Item $arquivo.FullName $destino -Force
                Write-Host "  [OK] $($arquivo.Name)" -ForegroundColor Green
            } else {
                Write-Host "  [JA EXISTE] $($arquivo.Name)" -ForegroundColor Yellow
            }
        }
    }
}

Write-Host "`n========================================" -ForegroundColor Cyan
Write-Host "CONCLUIDO! Originais mantidos intactos." -ForegroundColor Cyan
Write-Host "========================================" -ForegroundColor Cyan
