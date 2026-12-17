#!/usr/bin/env bash
# Apply one validated systemd environment flag without modifying the active .env.
set -euo pipefail
umask 077
case "${1:-}" in true|false) flag="$1" ;; *) exit 1 ;; esac

unit=dod-discord.service
directory=/etc/systemd/system/dod-discord.service.d
target="$directory/50-oracle-community.conf"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
printf '[Service]\nEnvironment=DOD_COMMUNITY_ENABLED=%s\n' "$flag" > "$work/next"
printf '[Service]\nEnvironment=DOD_COMMUNITY_ENABLED=true\n' > "$work/true"
printf '[Service]\nEnvironment=DOD_COMMUNITY_ENABLED=false\n' > "$work/false"

sudo -n systemctl is-active --quiet "$unit"
had_previous=false
if sudo -n test -L "$directory" || sudo -n test -L "$target"; then
    echo 'Community flag path unexpectedly uses a symlink. Stopped.'
    exit 1
fi
if sudo -n test -e "$target"; then
    if ! sudo -n test -f "$target" || ! sudo -n cat "$target" > "$work/previous"; then
        echo 'Could not safely read the previous community flag. Stopped.'
        exit 1
    fi
    if ! cmp -s "$work/previous" "$work/true" && ! cmp -s "$work/previous" "$work/false"; then
        echo 'Existing community override has unexpected contents. Stopped.'
        exit 1
    fi
    had_previous=true
fi

invocation() {
    sudo -n systemctl show -p InvocationID --value "$unit"
}

ready() {
    local id="$1"
    [[ "$id" =~ ^[0-9a-f]{32}$ ]] && sudo -n systemctl is-active --quiet "$unit" &&
        sudo -n journalctl --quiet --no-pager -o cat "_SYSTEMD_INVOCATION_ID=$id" |
            grep -E 'Ready as .*; synced [0-9]+ commands to guild [0-9]+' >/dev/null
}

restart_and_verify() {
    local previous current
    previous="$(invocation)" || return 1
    sudo -n systemctl daemon-reload || return 1
    sudo -n systemctl restart "$unit" || return 1
    for ((attempt=0; attempt<20; attempt++)); do
        current="$(invocation)" || return 1
        if [[ "$current" != "$previous" ]] && ready "$current"; then
            return 0
        fi
        sleep 3
    done
    return 1
}

install_flag() {
    sudo -n install -m 0644 "$1" "$directory/.oracle-community.pending" &&
        sudo -n mv -fT "$directory/.oracle-community.pending" "$target"
}

sudo -n install -d -m 0755 "$directory"
if ! install_flag "$work/next"; then
    echo 'The community override could not be installed. No Discord restart requested.'
    exit 1
fi
if restart_and_verify; then
    echo "Discord reconnected and synced commands with community flag $flag."
    exit 0
fi

echo 'Discord did not confirm command sync. Restoring the previous community override.'
if "$had_previous"; then
    install_flag "$work/previous" || { echo 'Rollback of the override failed.'; exit 1; }
else
    sudo -n rm -f "$target" || { echo 'Rollback of the override failed.'; exit 1; }
fi
if restart_and_verify; then
    echo 'Previous override restored and Discord command sync verified.'
else
    echo 'Previous override restored, but Discord command sync could not be verified.'
fi
exit 1
