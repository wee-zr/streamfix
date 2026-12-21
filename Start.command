#!/bin/sh
# Launch from Finder or a shell without changing the caller's working directory.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
python="$root/.venv/bin/python"
if [ ! -x "$python" ]; then
    if ! python3 -I -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
        echo 'Bitte zuerst Python 3.10 oder neuer installieren: https://www.python.org/downloads/' >&2
        exit 1
    fi
    echo 'Erster Start · Richte eine lokale Python-Umgebung ein …'
    python3 -I -m venv "$root/.venv"
fi
if ! "$python" -I -c 'from importlib.util import find_spec; import sys; sys.exit(any(find_spec(m) is None for m in ("av","numpy","scipy","sounddevice")))'; then
    echo 'Erster Start · Lade die benötigten Python-Pakete …'
    "$python" -I -m pip install --disable-pip-version-check "$root"
fi
exec "$python" -I "$root/streamfix.py" "$@"
