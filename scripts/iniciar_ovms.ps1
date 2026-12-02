# Arranca OpenVINO Model Server sirviendo el modelo INT4 SOLO en localhost (127.0.0.1:8000).
# Requiere el paquete de Windows "python_on" de OVMS (el "python_off" no permite llamadas a herramientas):
#   https://github.com/openvinotoolkit/model_server/releases  ->  ovms_windows_..._python_on.zip
# Ejecutar desde la carpeta donde se descomprimió OVMS, después de correr setupvars.ps1.

param(
    [string]$Dispositivo = "GPU",                       # CPU, GPU o NPU
    [string]$Modelos = "..\agente-seguimiento-atrasos\modelos"
)

.\ovms.exe --rest_port 8000 --rest_bind_address 127.0.0.1 `
    --model_repository_path $Modelos --source_model OpenVINO/Qwen3-1.7B-int4-ov --model_name Qwen3-1.7B-int4-ov `
    --task text_generation --target_device $Dispositivo --tool_parser hermes3 --cache_size 1
