#!/usr/bin/env bash
set -euo pipefail
export LC_ALL=C DEBIAN_FRONTEND=noninteractive CARGO_BUILD_JOBS=2 MAKEFLAGS=-j2 CMAKE_BUILD_PARALLEL_LEVEL=2
[[ "$(dpkg --print-architecture)" == amd64 ]]
source /etc/os-release
[[ "$ID:$VERSION_ID" == debian:13 ]]
export GITHUB_WORKSPACE=$PWD
export MANIFEST_PATH="$PWD/input/manifest.json" INSTALL_PACKAGES=true GITHUB_OUTPUT="$PWD/evidence/action-outputs"
mkdir -p evidence
versions() { dpkg-query -W -f='${Package}\t${Architecture}\t${Version}\n' | sort; }
versions > evidence/installed-before.tsv
printf '%s\n' 'DPkg::Pre-Install-Pkgs { "/bin/bash /usr/local/bin/cohort-apt-inventory"; };' > /etc/apt/apt.conf.d/90cohort-inventory
cat > /usr/local/bin/cohort-apt-inventory <<'HOOK'
#!/usr/bin/env bash
set -euo pipefail
while IFS= read -r input; do
  [[ -f "$input" && "$input" == *.deb ]] || exit 1
  pkg=$(dpkg-deb -f "$input" Package)
  version=$(dpkg-deb -f "$input" Version)
  arch=$(dpkg-deb -f "$input" Architecture)
  hash=$(sha256sum < "$input"); hash=${hash%% *}
  case "$input" in
    */dependencies/packages/bootstrap/*) origin=signed-bootstrap ;;
    */dependencies/packages/*) origin=selected-verified-cohort ;;
    */var/cache/apt/archives/*) origin=signed-system-apt ;;
    *) origin=builder-local ;;
  esac
  printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$(cat "$GITHUB_WORKSPACE/evidence/phase")" "$origin" "$pkg" "$version" "$arch" "$hash" >> "$GITHUB_WORKSPACE/evidence/apt-transactions.raw.tsv"
done
HOOK
payload() {
  printf '%s\n' "$1" > evidence/phase
  shift
  "$@"
}
payload installer-tools bash input/tools.sh
payload signed-download bash input/signed.sh
shopt -s nullglob
signed=(dependencies/packages/*.deb)
(( ${#signed[@]} > 0 ))
sha256sum -- "${signed[@]}" | sort > evidence/signed-before-candidates.sha256
payload candidates bash input/candidate-action/build.sh "$MANIFEST_PATH" "$PWD/dependencies/packages"
payload final-install bash input/install.sh
sort evidence/apt-transactions.raw.tsv > evidence/apt-transactions.tsv
versions > evidence/installed-after.tsv
{
  . /etc/os-release
  printf 'debian=%s\narch=%s\n' "$VERSION_ID" "$(dpkg --print-architecture)"
  rustc -vV
  cargo -V
  cc --version
  clang --version
  ld --version
  dpkg --version
  printf 'native-platform=%s\nsigned-archive=%s\n' "$IMAGE_AMD64" "$SIGNED_SNAPSHOT"
  printf 'candidate-installer=%s\ndependency-action=%s\ncontroller-source=%s\n' "$CANDIDATE_INSTALLER" "$DEPENDENCY_ACTION" "$CONTROLLER_SOURCE"
  sha256sum input/manifest.json input/*.sh
  find input/candidate-action -type f -print0 | sort -z | xargs -0 sha256sum
} > evidence/key-inputs
python3 input/inventory.py "$MANIFEST_PATH" dependencies/packages evidence
