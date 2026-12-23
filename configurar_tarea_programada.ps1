# Configura la tarea programada \ResumenLicitaciones en Windows con recuperación automática.
# - Disparo 1: Lunes a Viernes a las 08:00 AM (despierta el equipo si está suspendido; no corre sábados ni domingos).
# - Disparo 2: Al iniciar sesión el usuario (con 2 min de espera para Wi-Fi), por si la PC estaba apagada.
# - Disparo 3: Chequeo silencioso cada 2 horas de Lunes a Viernes (09:00 a 21:00) vía pythonw.exe --si-corresponde
#              (tarda <0.1s y no abre ninguna ventana; solo corre de Lun a Vie si el envío del día aún no salió).

$ErrorActionPreference = "Stop"
$Raiz = Split-Path -Parent $MyInvocation.MyCommand.Path
$PythonW = Join-Path $Raiz ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $PythonW)) {
    throw "No se encontró pythonw.exe en $PythonW"
}

$NombreTarea = "ResumenLicitaciones"
$DiasHabiles = @("Monday", "Tuesday", "Wednesday", "Thursday", "Friday")

$Accion = New-ScheduledTaskAction `
    -Execute $PythonW `
    -Argument "-m licitaciones --si-corresponde" `
    -WorkingDirectory $Raiz

# 1) Lunes a Viernes a las 08:00 AM (excluye Sábado y Domingo)
$TriggerSemanal = New-ScheduledTaskTrigger `
    -Weekly `
    -DaysOfWeek $DiasHabiles `
    -At "08:00"

# 2) Al iniciar sesión (2 minutos de margen para red; --si-corresponde ignora sábados y domingos)
$TriggerLogon = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$TriggerLogon.Delay = "PT2M"

# 3) Chequeo silencioso de respaldo cada 2 horas de Lunes a Viernes (09:00 a 21:00)
$TriggerRespaldo = New-ScheduledTaskTrigger `
    -Weekly `
    -DaysOfWeek $DiasHabiles `
    -At "09:00"
$TempRep = New-ScheduledTaskTrigger `
    -Once `
    -At "09:00" `
    -RepetitionInterval (New-TimeSpan -Hours 2) `
    -RepetitionDuration (New-TimeSpan -Hours 12)
$TriggerRespaldo.Repetition = $TempRep.Repetition

$Settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -WakeToRun `
    -MultipleInstances IgnoreNew `
    -ExecutionTimeLimit (New-TimeSpan -Hours 1)

$Descripcion = "Resumen automatico de licitaciones (Lunes a Viernes 08:00 AM + recuperacion automatica silenciosa)"

$ModoLogon = "S4U"
try {
    $PrincipalS4U = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType S4U -RunLevel Limited
    Register-ScheduledTask `
        -TaskName $NombreTarea `
        -Action $Accion `
        -Trigger @($TriggerSemanal, $TriggerLogon, $TriggerRespaldo) `
        -Settings $Settings `
        -Principal $PrincipalS4U `
        -Description $Descripcion `
        -Force | Out-Null
} catch {
    $ModoLogon = "Interactive"
    $PrincipalInt = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask `
        -TaskName $NombreTarea `
        -Action $Accion `
        -Trigger @($TriggerSemanal, $TriggerLogon, $TriggerRespaldo) `
        -Settings $Settings `
        -Principal $PrincipalInt `
        -Description $Descripcion `
        -Force | Out-Null
}

Write-Host "Tarea '$NombreTarea' configurada correctamente de Lunes a Viernes (Modo: $ModoLogon)."
Get-ScheduledTaskInfo -TaskName $NombreTarea | Format-List TaskName, LastRunTime, NextRunTime, NumberOfMissedRuns
