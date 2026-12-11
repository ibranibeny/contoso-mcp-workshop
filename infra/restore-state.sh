# Recomputes the values the labs derive, for example after you open a new terminal:
#   source infra/variables.sh && source infra/restore-state.sh
# Read-only lookups; a resource that doesn't exist yet leaves its variable empty.
_get() { az "$@" -o tsv 2> /dev/null || true; }
export UAMI_ID="$(_get identity show -n "$UAMI" -g "$RG" --query id)"
export UAMI_CLIENT="$(_get identity show -n "$UAMI" -g "$RG" --query clientId)"
export UAMI_PRINCIPAL="$(_get identity show -n "$UAMI" -g "$RG" --query principalId)"
export ENV_DOMAIN="$(_get containerapp env show -n "$ENV_NAME" -g "$RG" --query properties.defaultDomain)"
export FQDN_A="$(_get containerapp show -n ca-llm-mcp -g "$RG" --query properties.configuration.ingress.fqdn)"
export FQDN_B="$(_get containerapp show -n ca-sales-db-mcp -g "$RG" --query properties.configuration.ingress.fqdn)"
_keys="$(_get keyvault secret show --vault-name "$KV" -n mcp-api-keys --query value)"
export KEY1="${_keys%%,*}"
unset _keys
for _v in UAMI_ID UAMI_CLIENT UAMI_PRINCIPAL ENV_DOMAIN FQDN_A FQDN_B KEY1; do
  if [ -n "${!_v}" ]; then echo "$_v is set"; else echo "$_v is empty (not created yet)"; fi
done
unset _v
