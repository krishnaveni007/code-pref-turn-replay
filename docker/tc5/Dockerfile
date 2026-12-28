# -tc5 (shard 1 pass) = -tc4 plus toolchains shard 1's repos and recorded sessions use: Rust (fogodev/ars-ui),
# PHP + composer (dwenzel), C++/cmake/make, and small CLIs (sqlite3, zip/unzip, tree, shellcheck).
# Layered on -tc4 so everything the shard 0 runs used stays identical:
#   docker build -t turn-replay-eval:cc2.1.273-tc5 docker/tc5
FROM turn-replay-eval:cc2.1.273-tc4 AS rust
RUN curl --proto '=https' --tlsv1.2 -fsSL https://sh.rustup.rs | sh -s -- -y --profile minimal -c rustfmt -c clippy --no-modify-path

FROM turn-replay-eval:cc2.1.273-tc4
USER root
RUN apt-get update && apt-get install -y --no-install-recommends g++ make cmake pkg-config libssl-dev sqlite3 zip unzip tree \
    shellcheck php-cli php-xml php-mbstring php-curl php-zip php-intl php-sqlite3 composer \
 && rm -rf /var/lib/apt/lists/*
USER agent
COPY --from=rust --chown=agent:agent /home/agent/.cargo /home/agent/.cargo
COPY --from=rust --chown=agent:agent /home/agent/.rustup /home/agent/.rustup
ENV PATH=/home/agent/.cargo/bin:$PATH
