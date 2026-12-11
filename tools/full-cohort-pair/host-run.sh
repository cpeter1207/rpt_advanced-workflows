#!/usr/bin/env bash
set -euo pipefail
export CONTROLLER_SOURCE=7a8f464b201c79f925860e8be760b04c3bbac0b3
export DEPENDENCY_ACTION=7f752bf7ecefa841660d4f937db136a91be736aa
export CANDIDATE_INSTALLER=eeabab3d51727eb12c5b70e80d660c3421763776
export SIGNED_SNAPSHOT=7d4625c4120bbe093e476b49ce55151c252ae766
export IMAGE_AMD64=sha256:039255d13e2625f3abfc1766e2adb9cb0d8dfe1d38f4673557fc2ac89c725011
index=sha256:c3800ed0094d0d01284b70481d3189a76044042b2900594115db2e2a41f2d0fa
image="ghcr.io/cpeter1207/rpt-advanced-quality-debian13@$IMAGE_AMD64"
[[ $(uname -m) == x86_64 ]]
[[ -n ${GH_TOKEN:-} ]]
inputs=$(realpath "$1")
suite=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$2"
report=$(realpath "$2")
for tuple in "controller:$CONTROLLER_SOURCE" "workflows:$DEPENDENCY_ACTION" "shared-library:$CANDIDATE_INSTALLER"; do
  [[ $(git -C "$inputs/${tuple%%:*}" rev-parse HEAD) == "${tuple#*:}" ]]
done
scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
mkdir "$scratch/input"
python3 "$suite/materialize.py" "$inputs" "$scratch/input" "$SIGNED_SNAPSHOT"
cp "$suite"/{lane.sh,inventory.py} "$scratch/input/"
cp "$inputs/workflows/tools/resource_report.py" "$scratch/input/"
printf 'image-index=%s\namd64-manifest=%s\nsigned-bootstrap-tree=%s\n' "$index" "$IMAGE_AMD64" "$SIGNED_SNAPSHOT" > "$report/pinned-inputs"
docker pull --platform linux/amd64 "$image"
for lane in first different-second-root; do
  local_root="$scratch/$lane"
  mkdir "$local_root"
  # Measure inside the native container, not just the Docker client's process tree.
  status=0
  docker run --rm --platform linux/amd64 --cpus=2 --label rpt_advanced.test=true \
    -e GH_TOKEN -e IMAGE_AMD64 -e SIGNED_SNAPSHOT \
    -e DEPENDENCY_ACTION -e CANDIDATE_INSTALLER -e CONTROLLER_SOURCE \
    --mount "type=bind,source=$scratch/input,target=/$lane/input,readonly" \
    --mount "type=bind,source=$local_root,target=/$lane" -w "/$lane" \
    "$image" python3 input/resource_report.py --label "candidate-cohort-$lane" \
    --output "evidence/resources" -- bash input/lane.sh 2>&1 | tee "$report/$lane.log" || status=$?
  if [[ -d "$local_root/evidence" ]]; then cp -r "$local_root/evidence" "$report/$lane"; fi
  (( status == 0 )) || exit "$status"
done
rc=0
for item in archive-inventory.tsv bootstrap-overlap.tsv key-inputs installed-before.tsv installed-after.tsv apt-transactions.tsv; do
  diff -u "$report/first/$item" "$report/different-second-root/$item" > "$report/$item.diff" || rc=1
done
exit "$rc"
