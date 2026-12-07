#!/usr/bin/env bash
# Bootstrap KotOR: Unscripted Dedicated MMO Cluster on Ubuntu 24.04 (Hetzner VPS or Linux test PC).
# Builds only `engine` + `shaderpack`, bundles non-system shared libraries into play/fork/host/,
# records `linux_sha256` in play/fork/engine.json, and optionally configures ufw + systemd.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
COOP_DIR="$(cd "$SCRIPT_DIR/../.." && pwd -P)"
if [ -f "$COOP_DIR/engine/CMakeLists.txt" ]; then
    ENGINE_DIR="$COOP_DIR/engine"
else
    ENGINE_DIR="$(cd "$COOP_DIR/../kotor-coop-player2" 2>/dev/null && pwd -P || true)"
fi
K1_DIR="$COOP_DIR/test-install"
K2_DIR="$COOP_DIR/games/k2"
STATE_DIR="/var/lib/kotor-unscripted"
PUBLIC_HOST=""
PORT="27016"
GALAXY_MODE="combined"
ZONE="manm26aa"
MAX_PLAYERS="16"
RCON_PORT="27099"
PRESET="standard"
SERVICE_USER="${SUDO_USER:-$(id -un)}"
JOBS=""
SKIP_DEPS=0
SKIP_FIREWALL=0
SKIP_SYSTEMD=0

usage() {
    cat <<'EOF'
Usage: setup_hetzner_ubuntu.sh [options]
  --coop-dir DIR       Path to kotor-unscripted checkout (default: auto-detected)
  --engine-dir DIR     Path to engine CMake tree (default: <coop-dir>/engine)
  --k1-dir DIR         Path to KotOR I retail data dir (default: <coop-dir>/test-install)
  --k2-dir DIR         Path to KotOR II retail data dir (default: <coop-dir>/games/k2)
  --state-dir DIR      Cluster runtime & shard state dir (default: /var/lib/kotor-unscripted)
  --public-host IP     Public IP or DNS hostname advertised by ClusterUdpMux
  --port PORT          Single-port UDP mux listen port (default: 27016)
  --galaxy-mode MODE   combined | k1 | k2 (default: combined)
  --zone ZONE          Starting gateway zone module (default: manm26aa)
  --max-players N      Max concurrent players 1..16 (default: 16)
  --rcon-port PORT     Loopback-only RCON HTTP port for SSH tunneling (default: 27099)
  --preset NAME        Conan-style preset: standard | hardcore | fast-progression | raid-night (default: standard)
  --user USER          Systemd service Linux username (default: invoking user)
  --jobs N             Parallel compile jobs, capped at 8 (auto-capped at 1 on <= 4.5 GB RAM)
  --skip-deps          Skip apt / SDL3 / GameNetworkingSockets source install
  --skip-firewall      Skip ufw rule configuration
  --skip-systemd       Skip installing xvfb-kotor and kotor-unscripted-mmo services
  -h, --help           Show this help and exit
EOF
}

while [ $# -gt 0 ]; do
    case "$1" in
        --coop-dir) COOP_DIR="$2"; shift 2 ;;
        --engine-dir) ENGINE_DIR="$2"; shift 2 ;;
        --k1-dir) K1_DIR="$2"; shift 2 ;;
        --k2-dir) K2_DIR="$2"; shift 2 ;;
        --state-dir) STATE_DIR="$2"; shift 2 ;;
        --public-host) PUBLIC_HOST="$2"; shift 2 ;;
        --port) PORT="$2"; shift 2 ;;
        --galaxy-mode) GALAXY_MODE="$2"; shift 2 ;;
        --zone) ZONE="$2"; shift 2 ;;
        --max-players) MAX_PLAYERS="$2"; shift 2 ;;
        --rcon-port) RCON_PORT="$2"; shift 2 ;;
        --preset) PRESET="$2"; shift 2 ;;
        --user) SERVICE_USER="$2"; shift 2 ;;
        --jobs) JOBS="$2"; shift 2 ;;
        --skip-deps) SKIP_DEPS=1; shift ;;
        --skip-firewall) SKIP_FIREWALL=1; shift ;;
        --skip-systemd) SKIP_SYSTEMD=1; shift ;;
        -h|--help) usage; exit 0 ;;
        *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
    esac
done

case "$GALAXY_MODE" in
    combined|k1|k2) ;;
    *) echo "Invalid --galaxy-mode: $GALAXY_MODE (expected combined, k1, or k2)" >&2; exit 2 ;;
esac

if ! [[ "$PORT" =~ ^[0-9]+$ ]] || [ "$PORT" -lt 1024 ] || [ "$PORT" -gt 65535 ]; then
    echo "Invalid --port: $PORT (expected 1024..65535)" >&2
    exit 2
fi
if ! [[ "$RCON_PORT" =~ ^[0-9]+$ ]] || [ "$RCON_PORT" -lt 1024 ] || [ "$RCON_PORT" -gt 65535 ]; then
    echo "Invalid --rcon-port: $RCON_PORT (expected 1024..65535)" >&2
    exit 2
fi
case "$PRESET" in
    standard|hardcore|fast-progression|raid-night) ;;
    *) echo "Invalid --preset: $PRESET" >&2; exit 2 ;;
esac

if [ -z "$ENGINE_DIR" ] || [ ! -f "$ENGINE_DIR/CMakeLists.txt" ]; then
    echo "Engine CMakeLists.txt not found (expected <coop-dir>/engine or pass --engine-dir DIR)" >&2
    exit 1
fi

CPU_COUNT="$(nproc 2>/dev/null || echo 4)"
MEM_TOTAL_MB="$(awk '/MemTotal:/ {printf "%d", $2/1024}' /proc/meminfo 2>/dev/null || echo 0)"
SWAP_TOTAL_MB="$(awk '/SwapTotal:/ {printf "%d", $2/1024}' /proc/meminfo 2>/dev/null || echo 0)"
if [ -z "$JOBS" ]; then
    JOBS="$CPU_COUNT"
    if [ "$MEM_TOTAL_MB" -gt 0 ] && [ "$MEM_TOTAL_MB" -le 4600 ]; then
        JOBS=1
        echo "Detected ${MEM_TOTAL_MB} MB RAM (<= 4.5 GB): auto-capping JOBS=1 to prevent C++ OOM." >&2
    fi
fi
if [ "$MEM_TOTAL_MB" -gt 0 ] && [ "$MEM_TOTAL_MB" -le 4600 ] && [ "$SWAP_TOTAL_MB" -lt 2048 ]; then
    echo "WARNING: ${MEM_TOTAL_MB} MB RAM with only ${SWAP_TOTAL_MB} MB swap — add a 4 GB swapfile before building if OOM occurs." >&2
fi
if [ "$JOBS" -gt 8 ]; then
    JOBS=8
fi
export JOBS

SUDO=""
if [ "$(id -u)" -ne 0 ]; then
    SUDO="sudo"
fi

if [ "$SKIP_DEPS" -eq 0 ]; then
    export DEBIAN_FRONTEND=noninteractive
    $SUDO apt-get update -qq
    $SUDO apt-get install -y -qq python3 rsync ufw xvfb libgl1-mesa-dri mesa-utils
    # Reuse repo's vetted Ubuntu 24.04 dependency installer (SDL3 3.4.8 + GNS 1.6.0).
    # shellcheck source=/dev/null
    . "$ENGINE_DIR/tools/cloud/linux_deps.sh"
else
    SKIP_DEPS=1
    # shellcheck source=/dev/null
    . "$ENGINE_DIR/tools/cloud/linux_deps.sh"
fi

BUILD_DIR="$ENGINE_DIR/build-linux-vps"
cmake -S "$ENGINE_DIR" -B "$BUILD_DIR" -G Ninja -DCMAKE_BUILD_TYPE=Release \
    -DBUILD_TESTS=OFF -DBUILD_LAUNCHER=OFF -DBUILD_TOOLKIT=OFF \
    -DBUILD_DATAMINER=OFF -DBUILD_GFF2JSON=OFF -DBUILD_UNERF=OFF \
    -DBUILD_NCSRUN=OFF -DBUILD_TEXGEN=OFF
cmake --build "$BUILD_DIR" --target shaderpack engine --parallel "$JOBS"

"$BUILD_DIR/bin/engine" --help >/dev/null

STAGE_HOST="$COOP_DIR/play/fork/host"
mkdir -p "$STAGE_HOST"
cp -f "$BUILD_DIR/bin/engine" "$STAGE_HOST/engine"
chmod +x "$STAGE_HOST/engine"
(cd "$STAGE_HOST" && "$BUILD_DIR/bin/shaderpack" "$ENGINE_DIR/glsl" "$STAGE_HOST") >/dev/null
[ -f "$STAGE_HOST/shaderpack.erf" ] || { echo "shaderpack.erf generation failed" >&2; exit 1; }

EXCLUDE='^(ld-linux.*|libc|libm|libdl|libpthread|librt|libutil|libresolv|libnsl|libanl|libBrokenLocale|libstdc\+\+|libgcc_s|libGL|libGLX|libGLdispatch|libOpenGL|libEGL|libGLESv2|libgbm|libdrm.*|libvulkan|libX11|libXext|libxcb.*|libwayland.*|libxkbcommon|libasound|libpulse.*|libpipewire.*|libudev|libdbus-1|libsystemd)\.so'
bundle_deps() {
    local target="$1"
    local line lib path base
    while IFS= read -r line; do
        lib=$(awk '{print $1}' <<<"$line")
        path=$(awk '/=>/ {print $3}' <<<"$line")
        base=${lib##*/}
        [ -n "$path" ] && [ -f "$path" ] || continue
        if [[ "$base" =~ $EXCLUDE ]]; then
            continue
        fi
        if [ ! -f "$STAGE_HOST/$base" ]; then
            cp -L "$path" "$STAGE_HOST/$base"
            chmod u+w "$STAGE_HOST/$base"
            bundle_deps "$STAGE_HOST/$base"
        fi
    done < <(ldd "$target" 2>/dev/null)
}
bundle_deps "$STAGE_HOST/engine"
patchelf --set-rpath '$ORIGIN' "$STAGE_HOST/engine"
for sofile in "$STAGE_HOST"/*.so*; do
    [ -e "$sofile" ] && patchelf --set-rpath '$ORIGIN' "$sofile" || true
done

missing="$(LD_LIBRARY_PATH="$STAGE_HOST" ldd "$STAGE_HOST/engine" 2>/dev/null | grep 'not found' || true)"
if [ -n "$missing" ]; then
    echo "Refusing incomplete Linux stage; missing libraries:" >&2
    echo "$missing" >&2
    exit 1
fi

LINUX_SHA="$(sha256sum "$STAGE_HOST/engine" | awk '{print $1}')"
MANIFEST="$COOP_DIR/play/fork/engine.json"
python3 - "$MANIFEST" "$LINUX_SHA" <<'PY'
import json
import sys
from pathlib import Path

manifest_path = Path(sys.argv[1])
linux_sha = sys.argv[2]
data = {}
if manifest_path.is_file():
    data = json.loads(manifest_path.read_text(encoding='utf-8'))
data.setdefault('name', 'fork self-directed-levelup (linux+windows)')
if 'sha256' not in data:
    data['sha256'] = linux_sha
data['linux_sha256'] = linux_sha
manifest_path.parent.mkdir(parents=True, exist_ok=True)
manifest_path.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
PY

echo "Staged Linux host binary: $STAGE_HOST/engine (sha256=$LINUX_SHA)"

if [ "$SKIP_FIREWALL" -eq 0 ] && command -v ufw >/dev/null 2>&1; then
    $SUDO ufw allow 22/tcp comment "SSH"
    $SUDO ufw allow "${PORT}/udp" comment "KotOR Unscripted MMO (--single-port-mux)"
    echo "Configured ufw rules for 22/tcp and ${PORT}/udp (enable manually with 'sudo ufw enable' if inactive)."
fi

if [ "$SKIP_SYSTEMD" -eq 0 ] && [ -d /etc/systemd/system ]; then
    $SUDO mkdir -p "$STATE_DIR"
    $SUDO chown -R "$SERVICE_USER:$SERVICE_USER" "$STATE_DIR" "$STAGE_HOST"
    ESC_USER="${SERVICE_USER//&/\\&}"
    ESC_COOP="${COOP_DIR//&/\\&}"
    ESC_K1="${K1_DIR//&/\\&}"
    ESC_K2="${K2_DIR//&/\\&}"
    ESC_STATE="${STATE_DIR//&/\\&}"
    ESC_PUB="${PUBLIC_HOST//&/\\&}"
    sed "s|__SERVICE_USER__|$ESC_USER|g" "$SCRIPT_DIR/xvfb-kotor.service.template" \
        | $SUDO tee /etc/systemd/system/xvfb-kotor.service >/dev/null
    sed -e "s|__SERVICE_USER__|$ESC_USER|g" \
        -e "s|__COOP_DIR__|$ESC_COOP|g" \
        -e "s|__GALAXY_MODE__|$GALAXY_MODE|g" \
        -e "s|__PORT__|$PORT|g" \
        -e "s|__ZONE__|$ZONE|g" \
        -e "s|__MAX_PLAYERS__|$MAX_PLAYERS|g" \
        -e "s|__RCON_PORT__|$RCON_PORT|g" \
        -e "s|__PRESET__|$PRESET|g" \
        -e "s|__PUBLIC_HOST__|$ESC_PUB|g" \
        -e "s|__K1_DIR__|$ESC_K1|g" \
        -e "s|__K2_DIR__|$ESC_K2|g" \
        -e "s|__STATE_DIR__|$ESC_STATE|g" \
        "$SCRIPT_DIR/kotor-unscripted-mmo.service.template" \
        | $SUDO tee /etc/systemd/system/kotor-unscripted-mmo.service >/dev/null
    $SUDO systemctl daemon-reload
    echo "Installed systemd units: xvfb-kotor.service & kotor-unscripted-mmo.service"
    echo "Start after syncing retail K1/K2 data: sudo systemctl enable --now xvfb-kotor kotor-unscripted-mmo"
fi
