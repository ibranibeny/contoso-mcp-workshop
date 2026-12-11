# Workshop settings (no secrets). Copy to infra/variables.sh (git-ignored), edit the values, then run:
#   source infra/variables.sh
export PREFIX="<your-alias>"            # 3-8 lowercase letters or digits, unique in the workshop, e.g. beny01
export LOCATION="southeastasia"
export RG="rg-mcp-$PREFIX"
export VNET="vnet-mcp-$PREFIX"
export ENV_NAME="cae-mcp-$PREFIX"
export ACR="acrmcp$PREFIX"              # globally unique, letters and digits only
export KV="kv-mcp-$PREFIX"              # globally unique
export UAMI="id-mcp-$PREFIX"
# From the facilitator (shared Azure AI Gateway in front of Foundry model router and Qwen):
export AIGW_BASE="https://<gateway-host>/default"
export AIGW_ID="/subscriptions/<sub>/resourceGroups/<rg>/providers/Microsoft.ApiManagement/aigateways/<name>"
