# Evidencia de exposición de red: ¿OVMS escucha en 127.0.0.1 (solo esta máquina) o en 0.0.0.0 (toda la red)?
"== Puertos en escucha del puerto 8000 =="
netstat -ano | Select-String ":8000"
"== Proceso dueño del puerto =="
Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue |
    ForEach-Object { "{0}:{1}  PID {2}  {3}" -f $_.LocalAddress, $_.LocalPort, $_.OwningProcess, (Get-Process -Id $_.OwningProcess).ProcessName }
"== Wi-Fi =="
netsh interface show interface | Select-String "Wi-Fi"
