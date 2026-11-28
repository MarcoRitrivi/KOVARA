#!/usr/bin/env bash
# Build CUDA di stable-diffusion.cpp sulla Jetson (Orin, sm_87, CUDA 12.6).
#
# Nasce per documentare il build lanciato il 2026-11-26: la prima esecuzione e'
# partita a mano (senza script) e la sessione e' caduta mentre compilava. Il
# build e' sopravvissuto perche' era stato avviato con log su file; questo
# script rende quel passo ripetibile e riprendibile.
#
# Uso dal coordinatore:
#   ssh jetson@192.168.1.24 'bash -s' < scripts/jetson_build_sd_cuda.sh
#   ssh jetson@192.168.1.24 'bash -s' -- --status-only < scripts/jetson_build_sd_cuda.sh
#   BASE_DIR=/tmp/prova bash scripts/jetson_build_sd_cuda.sh --configure-only
#
# Regole: scrittura solo sotto SRC_DIR/build-cuda, nessun servizio toccato
# (llama-swap 8080 e llama-embed 8081 restano attivi), work-limit -j2/-j3
# dichiarato in base alla RAM libera, log su file per sopravvivere a una
# disconnessione ssh.
#
# Misurazione del 2026-11-26 17:56:18 (kernel, journal -k): con -j3 il build e'
# stato interrotto dall'OOM-killer - "Out of memory: Killed process 16970 (cicc)
# total-vm:4730772kB, anon-rss:1732716kB" mentre src/core/cuda/cute_attention.cu
# (CUTLASS/CuTe) compilava e llama-server in preload occupava 1,74 GB. RAM a 238
# MB liberi. Da qui: -j1 di default sotto 4500 MB liberi e opzione --no-cutlass.
#
# Secondo tentativo (-j1, 18:05:00): stesso file, OOM di nuovo con picco piu' alto:
# "Killed process 17639 (cicc) total-vm:8881356kB, anon-rss:4005752kB" -> 4,0 GB di
# RSS per un solo file. Concludenza misurata: cute_attention.cu non e' compilabile
# su questa Jetson con llama-swap in preload. --no-cutlass salta i 5 file CUTLASS
# (cute_attention, i8_projection, i8_gated_residual, i8_gemm, bf16_gemm) e resta
# sulle vie cuBLAS/ggml: e' la configurazione usata qui.
set -euo pipefail

BASE_DIR="${BASE_DIR:-/home/jetson/ai}"
SRC_DIR="${SRC_DIR:-$BASE_DIR/stable-diffusion.cpp}"
BUILD_DIR="${BUILD_DIR:-$SRC_DIR/build-cuda}"
LOG_FILE="${LOG_FILE:-}"
CUDA_ARCH="${CUDA_ARCH:-87}"
JOBS="${JOBS:-}"   # vuoto = adattivo (sotto); -j3 fisso e' andato in OOM

CONFIGURE_ONLY=0
STATUS_ONLY=0
NO_CUTLASS=0
for arg in "$@"; do
  case "$arg" in
    --configure-only) CONFIGURE_ONLY=1 ;;
    --status-only)    STATUS_ONLY=1 ;;
    --no-cutlass)     NO_CUTLASS=1 ;;
    *) echo "opzione sconosciuta: $arg"; exit 2 ;;
  esac
done
if [ "$NO_CUTLASS" = "1" ]; then
  # CUTLASS/CuTe e' la parte che ha esaurito la RAM: senza, restano le vie cuBLAS.
  BUILD_DIR="${BUILD_DIR_NO_CUTLASS:-$SRC_DIR/build-cuda-min}"
  # log separato: i tentativi con e senza CUTLASS non vanno mescolati
  LOG_FILE="${LOG_FILE:-$BASE_DIR/sd_cuda_min_build.log}"
else
  LOG_FILE="${LOG_FILE:-$BASE_DIR/sd_cuda_build.log}"
fi

[ -d "$SRC_DIR" ] || { echo "ERRORE: sorgente assente: $SRC_DIR"; exit 1; }

stato() {
  # Ogni lettura e' protetta: con `set -euo pipefail` un `find` su cartella inesistente
  # fa fallire l'assegnazione e interrompe lo script (misurato il 2026-11-26: il build
  # non partiva proprio per questo, senza stampa di errore).
  local last pct objs binari
  last=$(tail -1 "$LOG_FILE" 2>/dev/null || true)
  [ -n "$last" ] || last="nessun log"
  pct=$(grep -oE "\[ *[0-9]+%\]" "$LOG_FILE" 2>/dev/null | tail -1 || true)
  [ -n "$pct" ] || pct="n/d"
  objs=$(find "$BUILD_DIR" -name "*.o" 2>/dev/null | wc -l || true)
  [ -n "$objs" ] || objs=0
  binari=$(ls "$BUILD_DIR/bin" 2>/dev/null | tr '\n' ' ' || true)
  [ -n "$binari" ] || binari="nessuno"
  echo "progresso   : $pct (ultima riga log: $last)"
  echo "oggetti .o  : $objs in $BUILD_DIR"
  echo "binari      : $binari"
}

echo "=== audit ==="
echo "host        : $(uname -n) $(uname -m)"
echo "sorgente    : $SRC_DIR"
echo "build dir   : $BUILD_DIR"
echo "log         : $LOG_FILE"
echo "ram libere  : $(free -m | awk '/^Mem:/{print $7}') MB"
echo "disco libero: $(df -m "$BASE_DIR" | awk 'NR==2{print $4}') MB"
NVCC="$(command -v nvcc || true)"
if [ -z "$NVCC" ] && [ -x /usr/local/cuda-12.6/bin/nvcc ]; then NVCC=/usr/local/cuda-12.6/bin/nvcc; fi
echo "nvcc        : ${NVCC:-ASSENTE}${NVCC:+ ($($NVCC --version | awk '/release/{print $NF}'))}"
echo "llama-swap  : $(systemctl is-active llama-swap.service 2>/dev/null || echo non gestito)"
echo "llama-embed : $(systemctl is-active llama-embed.service 2>/dev/null || echo non gestito)"
RAM_LIBERA=$(free -m | awk '/^Mem:/{print $7}')
# Work-limit adattivo, misurato: -j3 ha prodotto un OOM-kill (cicc 1,73 GB).
if [ -z "$JOBS" ]; then
  if [ "$RAM_LIBERA" -lt 4500 ]; then JOBS=1
  elif [ "$RAM_LIBERA" -lt 6000 ]; then JOBS=2
  else JOBS=3; fi
  echo "JOBS        : $JOBS (adattivo su ${RAM_LIBERA} MB liberi; -j3 e' andato in OOM)"
fi
stato
[ "$STATUS_ONLY" = "1" ] && exit 0

echo
do_configure() {
  # nvcc non e' nel PATH di una sessione ssh non-login (/usr/local/cuda-12.6/bin).
  # Misurato il 2026-11-26 su build-cuda-min: senza questo, CMake scrive
  # 'CMAKE_CUDA_COMPILER-NOTFOUND' e 'Compiling the CUDA compiler identification
  # source file "CMakeCUDACompilerId.cu" failed' -> configure incompleta.
  CMAKE_ARGS=(-S "$SRC_DIR" -B "$BUILD_DIR"
    -DCMAKE_BUILD_TYPE=Release
    -DGGML_CUDA=ON
    -DCMAKE_CUDA_ARCHITECTURES="$CUDA_ARCH"
    -DGGML_CUDA_FA_ALL_QUANTS=OFF
    -DSD_WEBP=OFF -DSD_WEBM=OFF)
  if [ -n "$NVCC" ]; then
    export PATH="$(dirname "$NVCC"):$PATH"
    CMAKE_ARGS+=(-DCMAKE_CUDA_COMPILER="$NVCC")
    echo "CMAKE_CUDA_COMPILER: $NVCC (PATH integrato con $(dirname "$NVCC"))"
  else
    echo "AVVISO: nvcc non trovato: il configure CUDA fallira' (CMAKE_CUDA_COMPILER-NOTFOUND)"
  fi
  if [ "$NO_CUTLASS" = "1" ]; then
    CMAKE_ARGS+=(-DSD_CUDA_CUTLASS_PATH=)
  fi
  cmake "${CMAKE_ARGS[@]}"
}

cache_sana() {
  # Una cache con CUDA NON risolto non e' riutilizzabile: il build successivi
  # parte e fallisce senza spiegare niente.
  local cc
  [ -f "$BUILD_DIR/CMakeCache.txt" ] || return 1
  [ -f "$BUILD_DIR/Makefile" ] || return 1
  cc=$(grep -E '^CMAKE_CUDA_COMPILER:FILEPATH=' "$BUILD_DIR/CMakeCache.txt" | head -1 || true)
  [ -n "$cc" ] || { echo "cache senza CMAKE_CUDA_COMPILER dichiarato"; return 1; }
  case "$cc" in
    *NOTFOUND*) echo "cache con CUDA non risolto: $cc"; return 1 ;;
  esac
  echo "cache esistente e CUDA risolto: $cc"
  return 0
}

echo "=== configure (idempotente: non cancella un build buono) ==="
if cache_sana; then
  :
else
  if [ -d "$BUILD_DIR" ]; then
    echo "cache incompleta: ripulisco SOLO $BUILD_DIR (la sorgente non viene toccata) e riconfiguro"
    rm -rf "$BUILD_DIR"
  fi
  do_configure
fi
[ "$CONFIGURE_ONLY" = "1" ] && { echo "--configure-only: fermato qui"; exit 0; }

echo
echo "=== build (già avviato? viene ripreso, non riavviato) ==="
if pgrep -f "cmake --build $BUILD_DIR" >/dev/null 2>&1; then
  echo "un build di $BUILD_DIR e' gia' in corso: non ne avvio un secondo"
  echo "processi: $(pgrep -fc 'cmake --build' || true)"
  exit 0
fi

RAM_LIBERA=$(free -m | awk '/^Mem:/{print $7}')
[ "$RAM_LIBERA" -ge 2500 ] || { echo "ERRORE: RAM libere ${RAM_LIBERA} MB < 2500 MB (nvcc/cicc ha raggiunto 1,73 GB per un solo file)"; exit 1; }

# nohup + log su file: il build sopravvive alla disconnessione ssh
nohup cmake --build "$BUILD_DIR" --config Release -j "$JOBS" >> "$LOG_FILE" 2>&1 &
echo "build avviato in background (pid $!, log $LOG_FILE, -j$JOBS)"
echo "per seguire: ssh jetson@192.168.1.24 'tail -f $LOG_FILE'"
