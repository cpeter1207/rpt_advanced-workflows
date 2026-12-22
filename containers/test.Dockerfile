# syntax=docker/dockerfile:1.7
ARG DEBIAN_VERSION=13
FROM ghcr.io/cpeter1207/rpt-advanced-quality-debian${DEBIAN_VERSION}:latest AS sofia
COPY tools/package_release_sofia.py tools/provision_private_sofia.py /tmp/
# External SIP uses the authenticated Sofia runtime. Only older controllers
# build against Sofia directly and need the pinned local runtime and SDK.
RUN --mount=from=dependencies,target=/tmp/dependencies,ro \
    set -- /tmp/dependencies/libsofia-sip-ua0_*.deb /tmp/dependencies/librptadv-sip-adapter-dev_*.deb && \
    if [ -f "$1" ] || [ -f "$2" ]; then \
      test "$#" -eq 2 && test -f "$1" && test -f "$2" && \
        mkdir /sofia-packages && cp "$1" /sofia-packages/; \
    else \
      apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        debhelper dh-autoreconf libglib2.0-dev libssl-dev && \
      DEB_BUILD_OPTIONS='nocheck parallel=2' python3 /tmp/package_release_sofia.py /sofia-packages; \
    fi

FROM debian:${DEBIAN_VERSION} AS clean-standalone
ARG DEBIAN_VERSION
# Conservative defaults also apply when these images run outside the local launcher.
ENV CARGO_BUILD_JOBS=1 RUST_TEST_THREADS=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
# Associate published images with the production repository so its workflow
# token owns the corresponding GHCR packages.
LABEL org.opencontainers.image.source="https://github.com/cpeter1207/rpt_advanced"
COPY --from=dependencies . /tmp/dependencies/
COPY --from=sofia /sofia-packages/libsofia-sip-ua0_*.deb /tmp/dependencies/
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      ca-certificates /tmp/dependencies/*.deb && \
    rm -rf /var/lib/apt/lists/* /tmp/dependencies

FROM debian:${DEBIAN_VERSION} AS clean
ARG DEBIAN_VERSION
# Conservative defaults also apply when these images run outside the local launcher.
ENV CARGO_BUILD_JOBS=1 RUST_TEST_THREADS=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
# Associate published images with the production repository so its workflow
# token owns the corresponding GHCR packages.
LABEL org.opencontainers.image.source="https://github.com/cpeter1207/rpt_advanced"
COPY --from=dependencies . /tmp/dependencies/
COPY --from=sofia /sofia-packages/libsofia-sip-ua0_*.deb /tmp/dependencies/
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      ca-certificates wget && \
    wget -qO /tmp/asl-repo.deb \
      "https://repo.allstarlink.org/public/asl-apt-repos.deb${DEBIAN_VERSION}_all.deb" && \
    dpkg -i /tmp/asl-repo.deb && apt-get update && \
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      asl3-asterisk /tmp/dependencies/*.deb && \
    rm -rf /var/lib/apt/lists/* /tmp/asl-repo.deb /tmp/dependencies

FROM ghcr.io/cpeter1207/rpt-advanced-quality-debian${DEBIAN_VERSION}:latest AS build
COPY --from=dependencies . /tmp/dependencies/
COPY --from=sofia /sofia-packages/*.deb /tmp/dependencies/
RUN set -- /tmp/dependencies/*.deb && \
    if [ -d /tmp/dependencies/media-sdk ]; then set -- "$@" /tmp/dependencies/media-sdk/*.deb; fi && \
    apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install --reinstall --allow-downgrades -y --no-install-recommends \
      libssl-dev "$@" && \
    rm -rf /var/lib/apt/lists/* /tmp/dependencies
WORKDIR /source
# The caller binds this named context to the exact tested production revision.
COPY --from=production . ./
RUN DEB_BUILD_OPTIONS=nocheck dpkg-buildpackage -us -uc -b && \
    if grep -Fxq "Package: app-rpt-advanced" debian/control; then \
      make build/chan_rpt_fixture.so build/asterisk-fixture/libusbradioplus_asterisk.so.1; \
    fi

FROM build AS runtime-packages
COPY tools/stage_test_image_packages.py /tmp/stage_test_image_packages.py
# Preserve source-built adapters, Product and CLI. Add the signed services
# only to the installed image's package transaction.
RUN --mount=from=dependencies,target=/tmp/dependencies,ro \
    python3 /tmp/stage_test_image_packages.py / /test-packages debian/control && \
    if [ -d /tmp/dependencies/media-runtime ]; then \
      set -- /tmp/dependencies/media-runtime/rpt-advanced-media_*.deb; \
      test "$#" -eq 1 && test -f "$1" && cp "$1" /test-packages/ || exit 1; \
    fi && \
    if grep -q '^[[:space:]]*rpt-advanced-management (' debian/control; then \
      set -- /tmp/dependencies/management/rpt-advanced-management_*.deb; \
      test "$#" -eq 1 && cp "$1" /test-packages/; \
    fi && \
    if [ -d /tmp/dependencies/api ]; then \
      set -- /tmp/dependencies/api/rpt-advanced-api_*.deb; \
      test "$#" -eq 1 && cp "$1" /test-packages/; \
    fi && \
    if [ -d /tmp/dependencies/gateways ] && ! grep -Fxq 'Package: app-rpt-advanced' debian/control; then \
      for kind in asl echolink phone webrtc; do \
        set -- /tmp/dependencies/gateways/rpt-advanced-"$kind"-gateway_*.deb; \
        test "$#" -eq 1 && cp "$1" /test-packages/ || exit 1; \
      done; \
    fi

FROM clean AS installed
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      ffmpeg openssl python3 && rm -rf /var/lib/apt/lists/*
COPY --from=runtime-packages /test-packages/ /tmp/packages/
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install --reinstall -y --no-install-recommends /tmp/packages/*.deb && \
    rm -rf /var/lib/apt/lists/* /tmp/packages
RUN ldconfig
WORKDIR /opt/rpt-testing
# Test fixtures remain separate from the installed module and its configuration.
COPY --from=build /source/build/chan_rpt_fixture.so ./build/
COPY --from=build /source/build/asterisk-fixture/ ./build/asterisk-fixture/
COPY --from=build /source/rust/peer-support/tests/https-pki.sh ./rust/peer-support/tests/
COPY --from=build \
    /source/tests/test_rust_asterisk_lifecycle.py \
    /source/tests/test_asterisk_integration.py \
    /source/tests/test_link_integration.py \
    /source/tests/asterisk_working_store.py \
    /source/tests/echolink_fixture.py \
    /source/tests/managed_direct_echo.py \
    ./tests/
# The separate API's helper is needed by the newer paired Asterisk smoke tests.
RUN --mount=from=build,source=/source/tests,target=/fixture-tests,ro \
    if grep -q '^from api_fixture import ' tests/asterisk_working_store.py; then \
      install -m 0644 /fixture-tests/api_fixture.py tests/api_fixture.py; \
    fi
# Load the packaged module in place so its relative RUNPATH resolves correctly.
RUN module="$(dpkg-query -L app-rpt-advanced | grep '/asterisk/modules/app_rpt_advanced[.]so$')" && \
    test -f "$module" && \
    mkdir -p examples && \
    test -x /usr/bin/rpt-advanced-store && \
    case "$(dpkg-query -S /usr/bin/rpt-advanced-store)" in \
      rpt-advanced-management:*) : ;; \
      rpt-advanced:*) ln -s /usr/bin/rpt-advanced-store build/rpt-advanced-store ;; \
      *) exit 1 ;; \
    esac && \
    install -m 0755 build/chan_rpt_fixture.so "${module%/*}/chan_rpt_fixture.so" && \
    cp /usr/share/doc/rpt-advanced/examples/rpt_advanced.service.json examples/ && \
    printf '%s\n' "${module%/*}" > .module-directory && \
    links="$(ldd "$module")" && printf '%s\n' "$links" && \
    ! printf '%s\n' "$links" | grep -q '=> not found'
CMD ["sh", "-ec", "RPT_TEST_MODULE_DIR=$(cat .module-directory) && export RPT_TEST_MODULE_DIR && python3 tests/test_rust_asterisk_lifecycle.py && python3 tests/test_asterisk_integration.py && python3 tests/test_link_integration.py"]

FROM clean-standalone AS installed-standalone
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
      ffmpeg openssl python3 && rm -rf /var/lib/apt/lists/*
COPY --from=runtime-packages /test-packages/ /tmp/packages/
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install --reinstall -y --no-install-recommends /tmp/packages/*.deb && \
    rm -rf /var/lib/apt/lists/* /tmp/packages
RUN ldconfig
# Execute only the installed provider-health entry point, never unprovisioned hardware.
USER rpt-advanced
CMD ["/usr/bin/rpt-advanced", "--check-providers"]
