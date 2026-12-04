# Shared settings of the T2 oracle scripts (sourced). S: this session's scratchpad; T: the throwaway tenant (T1's user).
S=/tmp/claude-1000/-home-jo-rf-ragflow-go/9e728d68-8c1a-4e5b-8fda-3a58b1fd8d79/scratchpad
T=108f079994f84930bcc669dcbeb3fd7d
G=/home/jo/rf/ragflow_go/docs/develop/audits/p_parsers_20261202/oracle_t2
RT=/home/jo/rf/ragflow_go/.runtime/vision; SC=/home/jo/rf/ragflow_go/vision_sidecar
CHAT_ID=t2-chat@chat-o@OpenRouter; CHAT2_ID=t2-chat2@chat-o@OpenRouter
q(){ docker exec ragflow-go-stack-mysql-go-1 sh -c 'MYSQL_PWD="$(cat /run/secrets/mysql-password)" mysql -ugolab ragflow_go -N --raw -e "$0"' "$1"; }
labpy(){ # lab interpreter, no network, sidecar read-only; extra docker args before "--"
  local extra=(); while [ "$1" != "--" ]; do extra+=("$1"); shift; done; shift
  docker run --rm --network none --user 0:1000 -v "$RT/python:/lab-python:ro" -v "$RT/site-packages:/lab-python/lib/python3.13/site-packages:ro" \
    -v "$SC:/sidecar:ro" "${extra[@]}" --cap-drop ALL --security-opt no-new-privileges --tmpfs /tmp -e PYTHONDONTWRITEBYTECODE=1 \
    --entrypoint /lab-python/bin/python ragflow-go-lab-app:local -B "$@"
}
