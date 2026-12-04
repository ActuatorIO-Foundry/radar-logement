#!/bin/sh
# Installe le dépôt autonome dans le dossier personnel ou à l’emplacement indiqué.
set -eu

remote='https://github.com/ActuatorIO-Foundry/radar-logement.git'
if [ "$#" -gt 1 ]; then
    echo 'Usage : Installer-Radar-Logement.command [dossier de destination]' >&2
    exit 2
fi
destination=${1:-"$HOME/radar-logement"}
case "$destination" in /*) ;; *) destination="$PWD/$destination" ;; esac
if ! command -v git >/dev/null 2>&1 || ! git --version >/dev/null 2>&1; then
    echo 'Git est nécessaire. Sur macOS, installez les outils de ligne de commande Apple, puis relancez ce fichier.' >&2
    exit 1
fi

if [ -L "$destination" ]; then
    echo "La destination est un lien symbolique. Choisissez un dossier ordinaire : $destination" >&2
    exit 1
elif [ -e "$destination" ]; then
    top=$(git -C "$destination" rev-parse --show-toplevel 2>/dev/null || true)
    actual=$(CDPATH= cd -- "$destination" 2>/dev/null && pwd -P) || actual=''
    origin=$(git -C "$destination" config --local --get-all remote.origin.url 2>/dev/null || true)
    if [ -z "$top" ] || [ "$top" != "$actual" ] ||
       ! printf '%s\n' "$origin" | LC_ALL=C awk '
            BEGIN { valid = 0 }
            { if (tolower($0) ~ /^(https:\/\/github\.com\/|git@github\.com:|ssh:\/\/git@github\.com\/)(actuatorio-foundry\/radar-logement)(\.git)?\/?$/) valid++ }
            END { exit !(NR == 1 && valid == 1) }'; then
        echo "Ce chemin est déjà occupé et ne correspond pas au dépôt Radar logement : $destination" >&2
        exit 1
    fi
    printf 'Le dépôt Radar logement est déjà installé dans %s.\n' "$destination"
else
    mkdir -p -- "$(dirname -- "$destination")"
    git clone --no-recurse-submodules -- "$remote" "$destination"
    printf 'Radar logement installé dans %s.\n' "$destination"
fi

printf 'Ouvrir le dossier : open "%s"\n' "$destination"
if [ "$#" -eq 0 ] && [ -t 0 ] && [ -x "$destination/Radar.command" ]; then
    exec "$destination/Radar.command"
fi
