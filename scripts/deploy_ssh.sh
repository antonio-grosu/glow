#!/usr/bin/env bash
# The SSH forced command of the GitHub "Deploy" workflow's key (docs/deploy.md §6). Installed once outside the repo,
# owned by root, next to the deploy logic (/usr/local/lib/glow/deploy_ssh.sh and deploy.sh), so no checkout can
# change what the key runs. In the deploy user's ~/.ssh/authorized_keys, on one line:
#
#   restrict,command="GLOW_DEPLOY_REPO=/srv/glow /usr/local/lib/glow/deploy_ssh.sh https://glow.grosu-development.com" ssh-ed25519 AAAA…
#
# Whatever the key's holder asks for, sshd runs this instead, with what was asked in $SSH_ORIGINAL_COMMAND. The
# workflow asks for the ref alone (`ssh deploy@server main`); this checks it and runs the deploy.sh next to it with the
# address written above. So the key can deploy a ref of the repo and nothing else: no shell, no other command, no
# forwarding (`restrict`).
set -uo pipefail

if [ $# -ne 1 ]; then
    echo "usage, as a forced command: $0 <base url>" >&2
    exit 2
fi
ref=${SSH_ORIGINAL_COMMAND:-}
if ! [[ $ref =~ ^[A-Za-z0-9][A-Za-z0-9._/-]{0,199}$ ]] || [[ $ref == *..* ]]; then   # as scripts/deploy.sh
    echo "refused: send only the branch, tag or commit to deploy, e.g. 'main'" >&2
    exit 2
fi
exec bash "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/deploy.sh" "$ref" "$1"
