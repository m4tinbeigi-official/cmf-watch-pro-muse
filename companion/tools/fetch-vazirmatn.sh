#!/bin/sh
# Copy Vazirmatn (OFL-1.1) TTFs from the project checkout into the
# companion assets. Font binaries are not committed to git; this is
# a local build step. Source: phone-stub/fonts/ (see OFL.txt there),
# originally https://github.com/rastikerdar/vazirmatn
set -eu
here=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
src="$here/../../phone-stub/fonts"
dst="$here/../app/src/main/assets/fonts"
mkdir -p "$dst"
for f in Vazirmatn-Bold.ttf Vazirmatn-Regular.ttf; do
    if [ ! -f "$src/$f" ]; then
        echo "missing $src/$f" >&2
        echo "download Vazirmatn from https://github.com/rastikerdar/vazirmatn" >&2
        echo "and copy $f into $dst" >&2
        exit 1
    fi
    cp "$src/$f" "$dst/$f"
    echo "copied $f -> app/src/main/assets/fonts/"
done
