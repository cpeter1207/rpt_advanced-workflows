#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-or-later
set -euo pipefail

# The private signing key is disposable QA material, never an archive key.
target=${1:?Usage: signed-repo.sh NEW_DIR PACKAGE_DIR [PACKAGE_DIR...]}
shift
(( $# > 0 ))
mkdir -- "$target"
target=$(realpath -- "$target")
chmod 0755 "$target"
keydir=$(mktemp -d)
sqop=${RPT_QA_SQOP:-$(command -v sqop || true)}
trap 'rm -rf -- "$keydir"' EXIT

for source in "$@"; do
    packages=("$source"/*.deb)
    [[ -f "${packages[0]}" ]]
    for package in "${packages[@]}"; do
        filename=$(basename -- "$package")
        [[ "$filename" =~ ^[a-zA-Z0-9_.+~-]+\.deb$ ]]
        if [[ -f "$target/$filename" ]]; then
            cmp -- "$package" "$target/$filename"
        else
            install -m 0644 "$package" "$target/$filename"
        fi
    done
done

(
    cd "$target"
    LC_ALL=C dpkg-scanpackages --multiversion . /dev/null > Packages
    {
        printf 'Origin: RPT Advanced disposable defaults QA\nLabel: RPT Advanced QA\n'
        printf 'Date: %s\n' "$(LC_ALL=C date -Ru)"
        printf 'Architectures: amd64 arm64 all\nDescription: Short-lived disposable test packages only\n'
        printf 'SHA256:\n %s %s Packages\n' "$(sha256sum Packages | cut -d' ' -f1)" "$(wc -c < Packages)"
    } > Release
    if [[ -n "$sqop" ]]; then
        # Stateless signing also works where GnuPG agent sockets are unavailable.
        "$sqop" generate-key --no-armor 'RPT Advanced disposable QA signing key' > "$keydir/key.pgp"
        "$sqop" extract-cert --no-armor < "$keydir/key.pgp" > key.gpg
        "$sqop" inline-sign --as clearsigned "$keydir/key.pgp" < Release > InRelease
    else
        gpg --homedir "$keydir" --batch --pinentry-mode loopback --passphrase '' \
            --quick-generate-key 'RPT Advanced disposable QA signing key' ed25519 sign 1d
        gpg --homedir "$keydir" --batch --export > key.gpg
        gpg --homedir "$keydir" --batch --yes --clearsign --output InRelease Release
    fi
    chmod 0644 key.gpg InRelease Release Packages
)
