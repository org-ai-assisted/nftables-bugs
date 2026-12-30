#!/bin/bash

## AI-Assisted

## Reload a table with 'flush table' and a ruleset that names neither the old
## policy nor the old set element. Shows what is left of the old ruleset.
## Runs in its own user and network namespace.
##
## Exit code: 0 reproduced, 1 not reproduced, 2 could not run.

set -o errexit
set -o nounset
set -o pipefail
set -o errtrace
shopt -s inherit_errexit
shopt -s shift_verbose
export LC_ALL=C
export PATH="${PATH}:/usr/sbin:/sbin"

if [ "${1:-}" != "--inside" ]; then
  if ! unshare --user --map-root-user --net -- true; then
    printf '%s\n' "CANNOT RUN: no user and network namespace"
    exit 2
  fi
  exit_code=0
  unshare --user --map-root-user --net -- bash "$0" --inside || exit_code="$?"
  exit "${exit_code}"
fi

## Called by the trap.
# shellcheck disable=SC2317
cannot_run() {
  printf '%s\n' "CANNOT RUN: line ${BASH_LINENO[0]}"
  exit 2
}
trap cannot_run ERR

nft --file - << 'EOF'
table inet t {
  set allowed {
    type ipv4_addr
    elements = { 192.0.2.1 }
  }
  chain input {
    type filter hook input priority filter; policy drop;
    ip saddr @allowed accept
  }
}
EOF

nft --file - << 'EOF'
flush table inet t
table inet t {
  set allowed {
    type ipv4_addr
    elements = { 192.0.2.99 }
  }
  chain input {
    type filter hook input priority filter;
    ip saddr @allowed accept
  }
}
EOF

ruleset="$(nft list ruleset)"
printf '%s\n' "ruleset after the reload:" "${ruleset}" ""

result=0
if [[ "${ruleset}" == *"policy drop;"* ]]; then
  printf '%s\n' "KEPT: 'policy drop', the new ruleset names no policy"
else
  result=1
fi
if [[ "${ruleset}" == *"192.0.2.1,"* ]]; then
  printf '%s\n' "KEPT: element 192.0.2.1, the new ruleset does not have it"
else
  result=1
fi

## Another priority: the kernel refuses the whole transaction.
if message="$(nft --file - 2>&1 << 'EOF'
flush table inet t
table inet t {
  chain input {
    type filter hook input priority filter + 1; policy drop;
  }
}
EOF
)"; then
  printf '%s\n' "ACCEPTED: another priority for the same chain"
  result=1
elif [[ "${message}" == *"with different declaration"* ]] \
  || [[ "${message}" == *"Operation not supported"* ]]; then
  ## nft 1.0.6 only prints the error of the kernel, the second text.
  printf '%s\n' "REFUSED: another priority for the same chain" "${message}"
else
  printf '%s\n' "CANNOT RUN: unexpected error of nft" "${message}"
  exit 2
fi

if [ "${result}" = "0" ]; then
  printf '%s\n' "REPRODUCED"
else
  printf '%s\n' "NOT REPRODUCED"
fi
exit "${result}"
