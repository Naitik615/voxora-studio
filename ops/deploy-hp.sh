#!/usr/bin/env bash
# Run on Debian as the Voxora checkout owner, from an interactive terminal.
set -euo pipefail
units=()
while read -r unit _; do
    [[ "$unit" == *.service ]] || continue
    start=$(systemctl show "$unit" -p ExecStart --value)
    if [[ "$start" == *gateway.main:app* ]]; then
        units+=("$unit")
    fi
done < <(systemctl list-units --type=service --state=running --no-legend --plain)
if [[ ${#units[@]} != 1 ]]; then
    echo 'Expected a single running gateway.main:app systemd service. Check the service names below.'
    systemctl list-unit-files 'voxora*' --no-pager
    exit 1
fi
service=${units[0]}
dir=$(systemctl show "$service" -p WorkingDirectory --value)
[[ -n "$dir" ]] || { echo 'Gateway service has no WorkingDirectory.'; exit 1; }
cd "$dir"
cd "$(git rev-parse --show-toplevel)"
[[ $(git remote get-url origin) =~ [:/]Naitik615/voxora-studio(\.git)?$ && $(git branch --show-current) == main ]] || { echo 'Unexpected checkout. Stopped.'; exit 1; }
git diff --quiet && git diff --cached --quiet || { echo 'Local changes on HP. Stopped before pulling.'; exit 1; }
echo "Updating $service in $PWD"
git pull --ff-only origin main
[[ -f gateway/orders/admin.py && -f colab/royal_quality/motion.py ]]
if ! command -v ffmpeg >/dev/null; then sudo apt-get install -y ffmpeg; fi
read -rp 'Voxora operator account UUID from /api/me (blank keeps existing configuration): ' admin
if [[ -n "$admin" ]]; then
    [[ "$admin" =~ ^[a-fA-F0-9]{8}(-[a-fA-F0-9]{4}){3}-[a-fA-F0-9]{12}$ ]] || { echo 'Invalid UUID'; exit 1; }
    sudo mkdir -p "/etc/systemd/system/$service.d"
    printf '[Service]\nEnvironment="VOXORA_ADMIN_IDS=%s"\n' "$admin" | sudo tee "/etc/systemd/system/$service.d/voxora-operator.conf" >/dev/null
    sudo systemctl daemon-reload
fi
sudo systemctl restart "$service"
sleep 3
systemctl is-active "$service"
git log -1 --oneline
