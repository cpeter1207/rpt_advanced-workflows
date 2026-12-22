#!/bin/bash
# Called from the pinned, trusted workflow checkout. The candidate repository
# never enters this build, even as a Dockerfile or an ignored context file.
set -euo pipefail
umask 077
[[ $# == 1 && $EUID != 0 && $(uname -m) == x86_64 ]]
out=$1
[[ $out == /* && $out != *,* && ! -L $out && $(realpath -m -- "$out") == "$out" ]]
if [[ ! -e $out ]]; then mkdir -m0700 -- "$out"; fi
[[ -d $out && -O $out && $(stat -c %a "$out") == 700 ]]
[[ -z $(find "$out" -mindepth 1 -maxdepth 1 -print -quit) ]]
cd -- "$(dirname -- "$0")"
for file in speech-root.Dockerfile speech-guest.service speech-guest.sh; do
    [[ -f $file && ! -L $file ]]
done
tar -cf - -- speech-root.Dockerfile speech-guest.service speech-guest.sh |
    docker build --pull --platform linux/amd64 --file speech-root.Dockerfile \
        --output "type=local,dest=$out" - >&2
cd -- "$out"
shopt -s dotglob
files=(*)
[[ ${#files[@]} == 5 ]]
for file in root.raw vmlinuz initrd speech.deb boot.sha256; do
    [[ -s $file && -f $file && ! -L $file ]]
done
sha256sum root.raw vmlinuz initrd speech.deb | cmp -s - boot.sha256
sha256sum boot.sha256 | cut -d' ' -f1
