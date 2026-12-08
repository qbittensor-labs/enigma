# Breaking BTC reference solver image.
#
# Builds RCKangaroo (RetiredC/RCKangaroo) — the state-of-the-art public GPU
# Pollard-kangaroo for secp256k1 — from source, and runs it behind our MIT
# wrapper (breaking_btc.py). RCKangaroo is GPLv3: it is NOT vendored into this
# (MIT) repo; it is cloned and compiled here at image-build time, so each builder
# fetches the GPL source themselves. The wrapper merely invokes the binary.
#
# Base image: CUDA 12.8 (required for Blackwell / sm_120, the RTX PRO 6000) on
# Ubuntu 24.04, whose system Python is 3.12 (the challenge package needs >= 3.12).
# Build-time has network; the validator runs the container with --network none,
# so all fetching/compiling happens here.
FROM nvidia/cuda:12.8.1-devel-ubuntu24.04

ENV DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
        git ca-certificates build-essential cmake python3 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# RCKangaroo v4.0 (turbo kernels, 19.4 GKeys/s measured on an RTX PRO 6000).
# Upstream builds with CMake (the Makefile was removed in July 2026); its
# CMakeLists expects CUDA at /usr/local/cuda-12.8, which this image provides.
# The turbo kernels ship as precompiled .cubin files in the repo root and are
# loaded from the working directory; the wrapper links them in via RCK_CUBIN_DIR.
#
# Driver requirement: the turbo kernel depends on the host NVIDIA driver. It runs
# on 580.178 and hangs at 0 keys/s on 615.71 (same card). There is deliberately no
# slower fallback: the wrapper fails fast (~40 s) so a bad driver is obvious.
ARG RCK_COMMIT=618473acd7f5e696be5ec4f8377c18cc55c1361c
RUN git clone https://github.com/RetiredC/RCKangaroo.git \
    && cd RCKangaroo && git checkout "${RCK_COMMIT}" \
    && cmake -S . -B build -DCMAKE_BUILD_TYPE=Release \
    && cmake --build build -j"$(nproc)" \
    && test -x build/bin/rckangaroo \
    && test -f kernel_sm120.cubin

ENV RCKANGAROO_BIN=/app/RCKangaroo/build/bin/rckangaroo \
    RCK_CUBIN_DIR=/app/RCKangaroo

# Create non-root user (validator/workbench hardening: --user + read-only rootfs).
# The solver writes only to /tmp at runtime.
RUN useradd -r -s /sbin/nologin -d /app -U miner

COPY --chown=miner:miner enigma_challenges /app/enigma_challenges/
COPY --chown=miner:miner breaking_btc.py /app/

USER miner
ENTRYPOINT ["python3", "/app/breaking_btc.py"]
