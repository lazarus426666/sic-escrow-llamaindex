# Sourced from the upstream checkout before running forge.
# This upstream revision commits foundry.lock but not lib/ or .gitmodules.
prepare_foundry() {
    local revisions forge_std openzeppelin solc_bin version
    revisions="$(python3 - <<'PY'
import json
import re

with open('foundry.lock', encoding='utf-8') as handle:
    lock = json.load(handle)
for name in ('forge-std', 'openzeppelin-contracts'):
    rev = lock[f'lib/{name}']['tag']['rev']
    if not re.fullmatch(r'[0-9a-f]{40}', rev):
        raise SystemExit(f'Invalid locked revision for {name}')
    print(rev)
PY
)" || return 1
    read -r forge_std openzeppelin <<< "${revisions//$'\n'/ }"
    install_locked_dep lib/forge-std https://github.com/foundry-rs/forge-std.git "$forge_std" || return 1
    install_locked_dep lib/openzeppelin-contracts https://github.com/OpenZeppelin/openzeppelin-contracts.git "$openzeppelin" || return 1

    # Foundry's downloaded Linux solc may not run on NixOS. Prefer a working
    # host compiler of the exact version required by the pinned contracts.
    if [[ -z "${FOUNDRY_SOLC:-}" ]]; then
        for solc_bin in solc-0.8.26 solc; do
            if solc_bin="$(command -v "$solc_bin")" &&
                version="$("$solc_bin" --version 2>/dev/null)" &&
                [[ "$version" == *'Version: 0.8.26+'* ]]; then
                export FOUNDRY_SOLC="$solc_bin"
                break
            fi
        done
    fi
}

install_locked_dep() (
    local dest="$1" url="$2" rev="$3" tmp
    if [[ -e "$dest" || -L "$dest" ]]; then
        if [[ ! -e "$dest/.git" || "$(git -C "$dest" rev-parse HEAD)" != "$rev" ]]; then
            printf 'Dependency %s is not at locked commit %s; use a clean upstream checkout.\n' "$dest" "$rev" >&2
            exit 1
        fi
        exit 0
    fi

    mkdir -p lib || exit 1
    tmp="$(mktemp -d lib/.dependency.XXXXXX)" || exit 1
    trap 'rm -rf -- "$tmp"' EXIT
    printf 'Installing %s at %s\n' "$dest" "$rev"
    git -C "$tmp" init --quiet &&
        git -C "$tmp" fetch --quiet --depth 1 "$url" "$rev" &&
        git -C "$tmp" checkout --quiet --detach FETCH_HEAD &&
        mv -- "$tmp" "$dest"
)
