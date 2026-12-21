# Actualizacion diaria de la lista de prioridad (para el Programador de tareas de Windows).
#
#   1. lote <lista> --diario      recorre la lista completa (evento -> nucleos -> miembros) una vez por jornada
#   2. barrido --prioridad        revisa en el DATA LAKE que falta (solo lectura)
#   3. lote de lo que falte       y vuelve al 2 (hasta 2 vueltas) mientras el plan no quede en 0
#   4. barrido final              queda en logs/ como reporte del dia
#   5. calidad --base todas       informe con solo conteos en logs/calidad/ (evidencia diaria)
#
# No empieza consultas nuevas despues de -Hasta (def. 02:00). Relanzarlo en la misma jornada retoma.
# -IncluirFuente: la primera vuelta del barrido tambien reintenta las fallas conocidas de la fuente
# (usarlo una vez por semana para ver si la SNGR las corrigio).
#
#   powershell -ExecutionPolicy Bypass -File scripts\diario.ps1 [-Lista prioridad.txt] [-Hasta 02:00] [-IncluirFuente]

param(
    [string]$Lista = "prioridad.txt",
    [string]$Hasta = "02:00",
    [switch]$IncluirFuente
)

$ErrorActionPreference = "Continue"
Set-Location (Split-Path $PSScriptRoot -Parent)
$consumo = ".venv\Scripts\consumo.exe"
$env:PYTHONIOENCODING = "utf-8"

# limite absoluto: la proxima vez que el reloj marque -Hasta
$h, $m = $Hasta.Split(":")
$limite = (Get-Date).Date.AddHours([int]$h).AddMinutes([int]$m)
if ($limite -le (Get-Date)) { $limite = $limite.AddDays(1) }

New-Item -ItemType Directory -Force logs | Out-Null
Start-Transcript -Path ("logs\diario_{0:yyyyMMdd_HHmm}.txt" -f (Get-Date)) -Append | Out-Null
Write-Host "== Actualizacion diaria de $Lista - no empieza consultas nuevas despues de $($limite.ToString('yyyy-MM-dd HH:mm'))"

& $consumo lote $Lista --diario --hasta $Hasta

$opciones = @{
    "8145" = @("--paquete", "8145", "--sin-cascada")
    "8144" = @("--paquete", "8144", "--saltar-horas", "720")
    "8143" = @("--paquete", "8143")
}
for ($vuelta = 1; $vuelta -le 2; $vuelta++) {
    if ((Get-Date) -ge $limite) { Write-Host "== Fuera de horario: no se barre."; break }
    $inicio = Get-Date
    $arg = @("barrido", "--prioridad", $Lista)
    if ($IncluirFuente -and $vuelta -eq 1) { $arg += "--incluir-fuente" }
    & $consumo @arg
    if ($LASTEXITCODE -eq 0) { Write-Host "== Plan en 0: el data lake tiene todo lo que entrega la fuente."; break }
    foreach ($paq in "8145", "8144", "8143") {
        $archivo = Get-ChildItem "logs\barrido\barrido_*_$paq.txt" -ErrorAction SilentlyContinue |
            Where-Object { $_.LastWriteTime -ge $inicio.AddSeconds(-2) } |
            Sort-Object LastWriteTime | Select-Object -Last 1
        if (-not $archivo) { continue }
        if ((Get-Date) -ge $limite) { Write-Host "== Fuera de horario: queda para la proxima jornada."; break }
        Write-Host "== Vuelta $vuelta - repetir $paq desde $($archivo.Name)"
        $lote = @("lote", $archivo.FullName) + $opciones[$paq] + @("--hasta", $Hasta)
        if ($IncluirFuente -and $vuelta -eq 1) { $lote += "--reintentar-errores" }
        & $consumo @lote
    }
}

Write-Host "== Reporte final"
& $consumo barrido --prioridad $Lista
$final = $LASTEXITCODE
Write-Host "== Indicadores de calidad (data lake y replicas)"
& $consumo calidad --base todas
if ($LASTEXITCODE -ne 0 -and $final -eq 0) { $final = $LASTEXITCODE }
Stop-Transcript | Out-Null
exit $final
