# Conversión y compresión del modelo con optimum-cli (NNCF por debajo). Correr en un entorno aparte
# con Python 3.12:  py -3.12 -m venv .venv-conversion ; .venv-conversion\Scripts\Activate.ps1
#                   pip install "optimum[openvino]" nncf
# Descarga el modelo original de Hugging Face (BF16, ~3.4 GB) y lo exporta a IR de OpenVINO en INT4.

$modelo = "Qwen/Qwen3-1.7B"
$salida = "modelos\Qwen3-1.7B-int4-ov"

optimum-cli export openvino --model $modelo --task text-generation-with-past `
    --weight-format int4 --sym --group-size 128 --ratio 1.0 --trust-remote-code $salida

# Tamaño antes (caché de Hugging Face) y después (IR INT4)
$cache = "$env:USERPROFILE\.cache\huggingface\hub\models--Qwen--Qwen3-1.7B"
"Antes (original):  {0:N2} GB" -f ((Get-ChildItem $cache -Recurse -File | Measure-Object Length -Sum).Sum / 1GB)
"Despues (INT4 IR): {0:N2} GB" -f ((Get-ChildItem $salida -Recurse -File | Measure-Object Length -Sum).Sum / 1GB)
