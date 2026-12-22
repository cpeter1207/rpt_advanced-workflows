# rpt_advanced-workflows

Workflow implementation repository for
[rpt_advanced](https://github.com/cpeter1207/rpt_advanced).

The project's [platform and quality requirements](https://github.com/cpeter1207/rpt_advanced/blob/main/QUALITY.md)
are maintained in the production repository. Workflow implementations belong
here; production code does not.

Production callers follow `main`. A production push calls the reusable
preflight, which runs only formatting, lint, and static analysis. A pull request
calls the reusable full quality gate: shared checks followed by native-platform
test jobs and a parallel amd64 coverage job. Workflow-only updates do not start
production builds. Workflow validation runs independently on pull requests.

Controllers shipping `tests/run_signed_managed_fixture_inside.sh` also receive
`RPTADV_MANAGED_FIXTURE_RUNNER` in both native review lanes. The runner takes
`native` or `coverage`, the selected Cargo reviewer, operator CLI and station
executable. It stages those exact files and their matching adapters, real
signed API, catalogs, three ordinary gateways and the paired media services
in a separate systemd sibling with only loopback. It uses the quality image's
Asterisk solely as an isolated IAX test peer. Only AMD64 coverage returns
profiles, after verifying the reviewer and Product build IDs. The separate
TURN, EchoLink, phone and serial fixtures keep their own entry points.

The manually dispatched **Publish quality images** workflow builds Debian 13
images on native amd64/arm64 runners. It provides the current Rust toolchain,
FFmpeg, libclang, and SpeexDSP runtime and development files. Both images
also provide `libsystemd-dev` for the Product speech client. The image check
verifies that its linker alias resolves to the installed runtime. Debian's
`sip-tester` supplies independent SIPp protocol scenarios; both native image smoke
tests execute its version command, which conventionally exits 99. This is a test
prerequisite. The image also installs pinned ring, samplerate, PortAudio/ALSA,
and FFmpeg development packages from
the production dependency manifest, plus released radio-core, GPIO, IAX2, and
nine functional-provider packages. Radio uses ABI 5
from v0.1.0-alpha.10; squelch and CTCSS use ABI 2 from v0.1.0-alpha.2, while
DCS, signaling, tone, Morse, DTMF, template, and schedule remain ABI 1. The
radio product runtime and development
packages (`libusbradioplus-product1` and `libusbradioplus-product-dev`) and their
RNNoise runtime dependencies come from USBRadioPlus's existing signed Debian 13
APT repository. Downloads use an isolated source/list directory and the
established signing-key fingerprint; they do not change the runner's APT sources
or install the USBRadioPlus Asterisk integration. The image verifies the product
header, native request ABI 4, pkg-config ABI 1, and `libusbradioplus_product.so.1`.
It requires USBRadioPlus alpha35 or newer and checks the installed runtime's
complete configuration, maintenance, update, observation and processing
descriptor tail without opening hardware. Owner/provider pkg-config metadata
and SONAMEs are also checked. The `latest` manifest is
updated only after both native builds pass. These are quality images, not
clean-install or installed-release images.

Normal RPT compilation uses pinned Rust 1.88.0; branch coverage uses
`nightly-2025-06-24`. These LLVM backends compile the SIP stack's optimized
atomic trait-object slot, which fails instruction selection with the previous
compilers. Each native image builds a reduced regression with both compilers
at optimization level 3, including branch instrumentation on nightly. Genuine
Debian Rust/Cargo packages from signed `trixie-backports` satisfy RPT's 1.88
build-dependency floor. Only compiler and standard-library packages receive the
backports preference; normal compilation still uses the pinned Rustup toolchain.
Other shared providers keep their own compiler requirements.

Dependency APT requests revalidation of cached HTTP/HTTPS metadata to avoid
pairing a stale cached release with a newer index during a package-site update.
The isolated source/list directory, pinned signing key, index hashes and SDK version floor
remain enforced. A native local-repository test reproduces the stale-index
failure and verifies revalidation without disabling hash checks.

Verified package archives are reinstalled into disposable CI jobs. An explicitly
selected version may replace a newer preinstalled image package.

When a dependency manifest selects EchoLink, the same signed repository supplies
the released jitter runtime in `dependencies/packages/bootstrap/`. Candidate
build containers install that prerequisite before building EchoLink. The returned
package set also contains the runtime for clean images; installed-source images
reinstall their own freshly built packages over any same-version prerequisite.

When `debian/control` declares `rpt-advanced-management (>= 0.1.0~alpha1-1)`,
the dependency action reads the version floor from that checkout and downloads
the helper package from the same signed Debian 13 index. Both a workspace
checkout and `production/.github/dependencies.json` select this behavior.
An unpublished, ambiguous, wrong-architecture or incompatible package stops
the build. A checkout predating the ownership transfer keeps its existing
controller-owned store helper.

Native jobs with `install: 'true'` and quality images install the signed
management package, Product ABI 3 and CLI from `dependencies/packages/management/`.
The Product, CLI and existing jitter packages must match and be at least
`0.1.0~alpha29-1`. The installed ASL3 test image stages only management from
that directory in the transaction with the controller, CLI, Product and jitter
built from the selected source. The image check verifies the installed
`/usr/bin/rpt-advanced-store` owner and digest against the signed package.
Release the management package to signed APT before enabling the dependency
in the controller. Refresh both native images after the source transition.

A direct Standalone dependency on `rpt-advanced-media (>= VERSION)` selects
the worker and both crosspoint packages at one exact binary version. The
worker’s signed `Depends` field also selects the independent facade runtime.
The image gate checks the installed facade even when Product no longer
imports it. The installed transaction uses the newly built File and Speech
adapters alongside the signed worker. The gate compares both executables,
both units and the sysusers declaration with the native archive.
The media runtime must meet both the signed dependency and the minimum
version `0.1.0~alpha3-1` for read-only file descriptors.
Activation and live playback are separate controller checks.

Checkouts that declare `rpt-advanced-lang-en-us` require the version 1
catalog from signed APT. Publish the data package before changing the
controller dependency. The action validates its version, architecture,
Multi-Arch field and installed path. Coverage and installed-image tests
read `/usr/share/rpt-advanced/messages/v1/en-US.ftl` from that package.
Older checkouts continue to supply their own English messages.

Declare a minimum version for each extracted provider in Debian
`Build-Depends`, one dependency per line. The action downloads the
matching status, controller API and media runtime and development packages
from the same signed index. It checks each native pair's version, header
and SONAME path. Omit these repositories from the source candidate
manifest. The media development package and its exact file and speech
adapter pairs go only to builders. Clean installations use the released
media runtime with the controller's newly built adapter packages.

The functional-library extraction requires all nine providers and updated
radio/GPIO owner releases, followed by refreshed USBRadioPlus consumer packages
in the signed repository, before these dependency pins are merged and both
native quality images are refreshed. Only then can hosted rpt_advanced checks
and package builds consume the new boundary. Local candidate packages do not
satisfy this release/image-refresh prerequisite.

**Publish verified controller test images** resolves a production ref to one
commit. New Standalone-only commits build a clean Debian 13 Standalone image and
an installed-package image. The installed image runs the packaged controller's
provider check as its service user, without networking or radio hardware. An
explicit historic source ref that still publishes `app-rpt-advanced` selects
the original ASL3 clean image and installed Asterisk smoke suite. This choice
uses the source's package inventory; no new package can switch hosts.
The workflow does not repeat the pull-request quality gate. Debian 13 images
are published under `rpt-advanced-test-standalone-debian13` (or the historic
`rpt-advanced-test-asl3-debian13`) and `rpt-advanced-test-installed-debian13`
after both native-platform builds and smoke tests pass.

When Standalone declares gateway dependencies, the installed image requires
all four signed workers. The dependency step checks each native package's
version, executable and systemd units. Only the installed image adds the
workers alongside the source-built controller and its adapters. Clean images
and runner installations omit them. External SIP keeps the signed Sofia
runtime. The installed check compares the service user's view of the gateway
binaries, required language pack and media library with the signed packages.
For the media library it hashes the regular file behind the SONAME link.
No worker starts during these checks.
The workflow also supports `workflow_call` with `code_ref` so release automation
can reuse it for the exact release revision. No workflow-only push starts it.

The reusable **Verified source release** workflow accepts version-tag callers.
It requires the tagged main commit to be the merged result of a pull request,
requires its source tree to match that pull request's successful full quality
gate, then runs artifact-specific image publication and Debian package builds.
Package builds reinstall the shared dependencies selected by that production
revision before compiling, so the quality image cannot supply a stale SDK.
It does not repeat the full gate. Both images, Debian 13 amd64/arm64 packages,
and the source archive use the caller's exact commit. Tags with a suffix are
GitHub prereleases. Creating or editing workflow code does not create a release;
the production repository must push a version tag through its thin caller.

Component releases publish release-manifest.json with package versions,
architecture, SHA-256 digests and corresponding source. An optional
IMAGE_BUILD_DISPATCH_TOKEN starts the SD image workflow after release.
The image repository also checks for newly published manifests on a schedule.

After a validated change reaches `main`, the thin documentation caller rebuilds
and publishes that revision's Doxygen and Rustdoc sites. It installs the released
shared dependencies selected by that checkout before generating documentation,
so a quality image's older SDK cannot supply the build headers. Documentation
validation remains part of the pull-request gate; publication is intentionally
separate from the fast push preflight and releases.

The production repository's branch protection requires pull requests, linear
history, resolved review conversations, and the full `Required quality / Required
quality gate` pull-request check; it prohibits force pushes and branch deletion.
This workflow repository requires only its independent `validate` check, so a
workflow repair never depends on the production workflow it repairs.

The **Focused Rust verification** dispatch accepts `check=integration` with an
exact production commit. After installing that revision's candidate dependencies,
it runs the selected revision's existing `make integration` target without
coverage. New Standalone-only revisions exercise the full surviving routes. The workflow unsets its SDK override for
that command so the production Makefile must select the source-built SDK itself.
This targeted check does not replace the complete pull-request gate.

## Local production-workspace containers

`tools/run-in-quality-container.sh IMAGE WORKSPACE COMMAND [ARG...]` runs an
explicit production workspace in a freshly pulled labeled quality container.
It reports the image digest, removes only stopped containers matching that
workspace, and removes its own container on exit. For example:

```sh
tools/run-in-quality-container.sh \
  ghcr.io/cpeter1207/rpt-advanced-quality-debian13:latest \
  /path/to/rpt_advanced make rust-coverage
```

### Paired media checks

The public media workflow calls `tools/prepare-media-quality-image.sh`
through Bash on a native runner. It sends the committed Dockerfile, package
table, both lockfiles and the Cargo inputs for target discovery to Docker.
It does not send the rest of the checkout. Build the dependency image
before launching the offline checks.

For a media job, set `RPTADV_CONTAINER_PROFILE=media` and
`RPTADV_CONTAINER_PULL=0`. The launcher uses the runner's non-root UID
and GID, disables networking, drops capabilities and rejects a Docker
socket. The caller must check the isolated voice fixture before approving
speech tests. Selecting this profile never grants that approval.

For a checked speech run on AMD64, the trusted launcher must keep the
attempt in a private directory outside the checkout. Start with only
the checked `objects.tsv`. Pin its SHA-256, the Git tree ID and a SHA-256
of the immutable guest inputs. Prepare the run before any guest boots.

```sh
run_sha=$(python3 tools/speech_return.py prepare "$attempt" "$tree" "$inputs_sha" "$objects_sha")
```

Give each guest only its own nonce from `run.tsv`. After all guests stop,
put the independently filtered console file `events` and the uncompressed
`speech-fixture.tar` in each of `amy`, `absent` and `memory` under that
directory. Use absolute paths with an unused destination.

```sh
python3 tools/speech_return.py collect "$attempt" "$destination" "$run_sha" "$objects_sha"
```

The command checks the invocation order, exit status, archive digest
and owner of every profile. It publishes the return directory only after
all three cases pass and prints its manifest digest. Pass that digest
and the original run digest to the isolated worker for its own object
and LLVM checks. Never derive either pin from the returned archive.

### Checked speech on native AMD64

Use a trusted checkout of these tools outside the candidate workspace.
The opt-in launcher needs a disposable Linux AMD64 runner with Docker
BuildKit, Python 3.11 or later, `/usr/bin/qemu-system-x86_64` and existing
read and write access to `/dev/kvm` for the non-root runner. Missing KVM
stops the job. Keep the runner free of station credentials and devices.
Pull requests that change guest preparation build its five verified files
on a disposable AMD64 runner. The slim stage directs APT to the CA bundle
from the pinned quality image before it reads the signed Debian snapshots.
This check finishes before guest startup and runs no media tests.

Prepare the dependency image first. Run the following from the trusted
checkout for a clean, committed media candidate.

```sh
set -eu
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
export RPTADV_SPEECH_BASE="$work/boot"
pin=$(bash tools/prepare-speech-guest.sh "$RPTADV_SPEECH_BASE")
export RPTADV_SPEECH_BASE_SHA256="$pin"
export RPTADV_CONTAINER_PULL=0 RPTADV_CONTAINER_PROFILE=media
sh tools/run-in-quality-container.sh shared-quality:local "$candidate" --checked-speech
```

The guest build context contains only the pinned tools' Dockerfile, guest
script and systemd unit. It checks Debian signatures and the two fixed
package tables from the 15 December 2026 snapshot. Only that historical
security snapshot permits an expired date. The current project archive
must supply the exact signed packages. The guest uses the Debian 13.8
kernel and runtime that the three fixture supervisors require.

The first start runs `make checked-speech-pair`. After a clean exit, the
host checks source, provider and binary identities. Each guest boots a
fresh snapshot with no NIC. A read-only disk delivers one challenge and
its inputs. The host reads the bounded archive from a separate raw disk
and verifies process receipts, shutdown and profile ownership before
starting another case. It rechecks the original pair before returning
eight profiles for nine process exits. One interrupted companion in
the memory case must have no profile.

Only the host can populate the read-only inbox. The second start of
the same container runs `make platform-verify` once and then `make coverage`
to verify the reports. Keep challenge data, raw profiles and guest disks
out of release assets. This tool runs only when explicitly requested.
The ordinary media job and the ARM64 and package-only paths are unchanged.

### Constrained shared hosts

Set `RPTADV_CONTAINER_PROFILE=constrained` for local runs on a small shared host.
The launcher enforces one CPU, 1536 MiB RAM, no container swap, 256 tasks,
single Cargo build/test/OpenMP/BLAS concurrency, serial Make defaults, one active
constrained run per host account, and a 20-minute command deadline (TERM, then
KILL after 15 seconds). It still pulls
latest, records the digest and cleans only its own labeled containers. Passing
the host Docker socket or disabling the fresh pull is rejected in this profile.
Quality and clean/installed test images default Cargo builds, Rust tests, OpenMP
and BLAS to one worker. Docker resource bounds still require the constrained
launcher profile; image metadata alone cannot impose cgroup limits. The default
launcher profile and required hosted quality checks remain unchanged.

Only the constrained launcher sets glibc's `MALLOC_MMAP_THRESHOLD_=131072`
and `MALLOC_TRIM_THRESHOLD_=131072`. Fixed 128 KiB thresholds let freed large
allocations return to the OS rather than retaining a large high-water mark
between sequential stress tests. These are allocator reclamation settings, not
a reduction in test workload or a replacement for the memory limit. They are
not image-wide defaults and do not change production services. Non-glibc
allocators may ignore these settings.

Resource exhaustion or timeout is a failed run, never a skipped or passed test.
Do not increase these bounds on a shared production host without checking its
headroom. Some large stress tests may require a dedicated larger runner. This
profile does not replace the full native amd64/arm64 gate or coverage.

```sh
RPTADV_CONTAINER_PROFILE=constrained tools/run-in-quality-container.sh \
  ghcr.io/cpeter1207/rpt-advanced-quality-debian13:latest \
  /path/to/rpt_advanced make rust-check
```

## Automated performance and memory reports

Every full controller pull-request gate now attaches `resources-platform-verify-debian13-{amd64,arm64}`,
`resources-packaging-debian13-{amd64,arm64}`,
`resources-source-archive-debian13-{amd64,arm64}`, and
`resources-coverage-debian13-amd64`, with a readable GitHub job summary.
Both native package lanes check the extracted source archive before running
Debian packaging and alongside the native test lanes. Local
`make platform-verify` still runs the archive check itself.
Each artifact contains `report.md`, versioned `report.json`, the original
`command.log`, and any test lifecycle snapshots. Failed commands still produce
reports and keep their original failure status. The suite is unchanged: reports
observe the existing commands rather than running a second benchmark.

Start with the slowest Rust suites and largest sampled process contributors.
Compiler/build memory is separate from the test process; fixture waits are not
audio processing time. The controller's existing 2000-peer admission regression
optionally records baseline, admitted, stopped and fixture-dropped observations.
Compare RSS with glibc arena-in-use, free-retained and mmap totals to distinguish
retained allocator storage from a live-allocation lead. These are aggregate
observations, not allocation call stacks or proof of a leak. The admission
fixture keeps all 2000 sessions and 48 kHz buffers, but does not run 2000 active
audio streams. The test-only recorder never trims memory or changes allocator
settings. Serial tests avoid unrelated tests contaminating lifecycle comparisons.

Existing detailed audio measurements are reused, not replaced:
`rpt_advanced/tests/peer_egress_load.py` emits real loopback egress throughput,
callback/queue latency and loss JSON; USBRadioPlus's
`tests/test_rms_agc_ladspa.c` reports CPU cost for voiced audio and silence.
The loopback experiment remains opt-in. To measure it locally, put this
repository's reporter in the mounted development workspace and wrap the existing
command, for example inside a maintained labeled quality container:

```sh
python3 workflows/tools/resource_report.py --label loopback-1000-release \
  --output .work/resource-reports/loopback-1000-release -- \
  python3 tests/peer_egress_load.py --peers 1000 --seconds 120 \
  --output .work/loopback-1000.json
```

Use an empty output directory for each run; stale reports are rejected.
Respect the constrained launcher and coordinate local runs on shared hosts.
Reporting itself starts no per-peer threads and samples process statistics every
250 ms. No timing or memory thresholds replace functional assertions.

Compare only matching workload/source/dependency/build/architecture identities,
CPU and memory limits, allocator settings and cache conditions. The report stores
Cargo/dependency hashes, dependency manifest contents, installed package versions,
compiler versions, CPU affinity/quota and memory/swap/pid limits. Local launcher
runs record the freshly pulled immutable image digest. Hosted container jobs
record the image tag and package inventory; when an immutable digest is not
available, the report says so. Dependency source pins may be unpublished
candidates; neither the reporter nor its package inventory asserts release status.

Kernel `wait4` high-water RSS is the largest child/descendant process, not total
concurrent usage. Sampled process-tree RSS can miss short peaks and double-counts
shared pages. Lifecycle RSS includes fixture storage and process history; glibc
counters have tcache/other-allocator limits. Coverage and optimized/debug runs
are separate workloads. Missing observations are unavailable, never estimated
as zero, and abrupt OOM/SIGKILL of the reporter can prevent final artifacts.

Malformed or incomplete lifecycle snapshots are retained as raw artifacts and
listed as diagnostics, without hiding the command status or other measurements.
Log streaming uses bounded chunks; suite timing is parsed without loading the
whole log. glibc arena/mmap totals describe allocator address space, not resident
pages, and can exceed RSS or the container memory limit.

Installed test images stage exactly the eight named application/adapter packages
and one numeric-SONAME product runtime package (including product2 and product3).
Missing or duplicate artifacts fail before staging; development, debug and
unrelated packages are excluded. The source-build stage remains independently
usable by dependency smoke tests.

## Private SIP CI prerequisite

Preflight and quality jobs provision unmodified Sofia-SIP 1.13.19 in an ephemeral
`RUNNER_TEMP` prefix. The checksum-pinned external build is serial, dynamic-only,
and keeps upstream default features (including OpenSSL). Both Make and Cargo
receive the same verified prefix. No Sofia source, DSO, image or combined package
is published by this action. This is not license or distribution clearance.
The controller's real Debian development-package dependency and final package
qualification remain required; private provisioning does not bypass them.

Pinned candidate radio builds receive the released RNNoise adapter development
package and its runtime pair through the existing signed-APT bootstrap directory.
This satisfies declared build dependencies before candidate packaging; it does
not replace dependency checks or publish new packages.
