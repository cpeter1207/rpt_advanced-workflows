ARG DEBIAN_VERSION=13
ARG RUSTUP_INIT_VERSION=1.28.2
ARG RUST_STABLE=1.88.0
ARG RUST_NIGHTLY=nightly-2025-06-24
ARG RUFF_VERSION=0.16.8
FROM ghcr.io/cpeter1207/usbradioplus-quality-debian${DEBIAN_VERSION}:latest
ARG TARGETARCH
ARG RUSTUP_INIT_VERSION
ARG RUST_STABLE
ARG RUST_NIGHTLY
ARG RUFF_VERSION
ARG CARGO_LLVM_COV_VERSION=0.6.21
LABEL org.opencontainers.image.source="https://github.com/cpeter1207/rpt_advanced-workflows"
LABEL org.opencontainers.image.description="rpt_advanced ASL3 quality test environment"
# Conservative defaults also apply when these images run outside the local launcher.
ENV CARGO_BUILD_JOBS=1 RUST_TEST_THREADS=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
ENV RUSTUP_HOME=/opt/rustup
ENV CARGO_HOME=/opt/cargo
ENV PATH="/opt/cargo/bin:/opt/usbradioplus-quality/bin:${PATH}"
COPY --from=dependencies . /tmp/dependencies/
COPY tools/check_native_product_sdk.c /usr/local/libexec/rpt-advanced/check_native_product_sdk.c
COPY tools/compiler_atomic.rs /usr/local/libexec/rpt-advanced/compiler_atomic.rs
RUN set -- /tmp/dependencies/*.deb && \
    if [ -d /tmp/dependencies/media-sdk ]; then set -- "$@" /tmp/dependencies/media-sdk/*.deb; fi && \
    if [ -d /tmp/dependencies/management ]; then set -- "$@" /tmp/dependencies/management/*.deb; fi && \
    printf '%s\n' \
      'deb [signed-by=/usr/share/keyrings/debian-archive-keyring.gpg] https://deb.debian.org/debian trixie-backports main' \
      > /etc/apt/sources.list.d/rpt-compiler-backports.list && \
    printf '%s\n' \
      'Package: rustc cargo libstd-rust-* rust-llvm' \
      'Pin: release n=trixie-backports' 'Pin-Priority: 990' '' \
      'Package: *' 'Pin: release n=trixie-backports' 'Pin-Priority: 100' \
      > /etc/apt/preferences.d/rpt-compiler-backports && \
    apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      rustc/trixie-backports cargo/trixie-backports \
      curl ffmpeg jq libclang-dev libspeexdsp1 libspeexdsp-dev libsystemd-dev \
      libsensors5 libsensors-dev libgpiod3 libgpiod-dev python3-pip sip-tester "$@" && \
    rm -rf /var/lib/apt/lists/* /tmp/dependencies
RUN python3 -m pip install --break-system-packages --no-cache-dir --disable-pip-version-check \
      --no-deps "ruff==${RUFF_VERSION}" && \
    ruff --version | grep -F "${RUFF_VERSION}"
RUN set -eu; case "${TARGETARCH}" in \
      amd64) rustup_host=x86_64-unknown-linux-gnu; rustup_sha=20a06e644b0d9bd2fbdbfd52d42540bdde820ea7df86e92e533c073da0cdd43c ;; \
      arm64) rustup_host=aarch64-unknown-linux-gnu; rustup_sha=e3853c5a252fca15252d07cb23a1bdd9377a8c6f3efa01531109281ae47f841c ;; \
      *) echo "unsupported architecture: ${TARGETARCH}" >&2; exit 1 ;; \
    esac; \
    curl --proto '=https' --tlsv1.2 --fail --silent --show-error \
      "https://static.rust-lang.org/rustup/archive/${RUSTUP_INIT_VERSION}/${rustup_host}/rustup-init" \
      --output /tmp/rustup-init; \
    printf '%s  %s\n' "${rustup_sha}" /tmp/rustup-init > /tmp/rustup-init.sha256; \
    sha256sum --check --status /tmp/rustup-init.sha256; \
    chmod 0755 /tmp/rustup-init; \
    /tmp/rustup-init -y --no-modify-path --default-toolchain none; \
    rm -f /tmp/rustup-init /tmp/rustup-init.sha256; \
    rustup toolchain install "${RUST_STABLE}" --profile minimal --component clippy --component rustfmt; \
    rustup toolchain install "${RUST_NIGHTLY}" --profile minimal --component llvm-tools-preview --component rustfmt; \
    rustup default "${RUST_STABLE}"; \
    cargo +"${RUST_NIGHTLY}" install cargo-llvm-cov --version "${CARGO_LLVM_COV_VERSION}" --locked; \
    rustc_version="$(rustc --version)"; case "$rustc_version" in *"${RUST_STABLE}"*) ;; *) exit 1 ;; esac; \
    rustfmt --version; \
    cargo +"${RUST_NIGHTLY}" fmt --version; \
    coverage_version="$(cargo +"${RUST_NIGHTLY}" llvm-cov --version)"; case "$coverage_version" in *"${CARGO_LLVM_COV_VERSION}"*) ;; *) exit 1 ;; esac; \
    dpkg --compare-versions "$(dpkg-query -W -f='${Version}' rustc)" ge 1.88; \
    dpkg --compare-versions "$(dpkg-query -W -f='${Version}' cargo)" ge 1.88; \
    rustc --edition=2024 --crate-type lib -C opt-level=3 \
      /usr/local/libexec/rpt-advanced/compiler_atomic.rs --emit=obj -o /tmp/compiler-atomic.o; \
    rustc +"${RUST_NIGHTLY}" --edition=2024 --crate-type lib -C opt-level=3 \
      -C instrument-coverage -Z coverage-options=branch \
      /usr/local/libexec/rpt-advanced/compiler_atomic.rs --emit=obj -o /tmp/compiler-atomic-coverage.o; \
    rm -f /tmp/compiler-atomic.o /tmp/compiler-atomic-coverage.o
WORKDIR /work
