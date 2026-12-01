#!/bin/sh
cd "$(dirname "$0")" || exit 1
# Finder may start Terminal without Homebrew's PATH.
for radar_python in python3 /opt/homebrew/bin/python3 /usr/local/bin/python3; do
    if "$radar_python" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
        "$radar_python" server.py --host 127.0.0.1 --open
        radar_status=$?
        if [ "$radar_status" -ne 0 ] && [ -t 0 ]; then
            printf 'Appuie sur Entrée pour fermer. '
            read -r radar_unused
        fi
        exit "$radar_status"
    fi
done
printf '%s\n' 'Python 3.10 ou supérieur est nécessaire. Installe-le depuis https://www.python.org/downloads/macos/.'
if [ -t 0 ]; then
    printf 'Appuie sur Entrée pour fermer. '
    read -r radar_unused
fi
exit 1
