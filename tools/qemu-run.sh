#!/usr/bin/env bash
# Boot a QNX 8.0 image built with `mkqnximage --type=qemu` without root.
#
# mkqnximage's own runner (`mkqnximage --run`) uses a host network bridge,
# which needs bridge-utils and sudo. This launcher passes the same QEMU
# arguments but uses QEMU user-mode networking instead, forwarding the
# target's SSH port to localhost. The target gets its address from QEMU's
# built-in DHCP server, which matches mkqnximage's default --ip=dhcp.
#
# Usage: tools/qemu-run.sh [-d] [IMAGE_DIR]
#   -d          run in the background (console goes to IMAGE_DIR/output/qemu.out)
#   IMAGE_DIR   directory mkqnximage was run in (default: ~/qnx-images/x86_64)
#
# Environment:
#   DEADLINE_SSH_PORT  host port forwarded to target port 22 (default 2222)
set -euo pipefail

background=0
if [[ "${1:-}" == "-d" ]]; then background=1; shift; fi
image_dir="${1:-$HOME/qnx-images/x86_64}"
ssh_port="${DEADLINE_SSH_PORT:-2222}"

die() { echo "qemu-run: $*" >&2; exit 1; }

[[ -f "$image_dir/output/ifs.bin" ]] || die "no image in $image_dir/output. Build one first:
  source ~/qnx800/qnxsdp-env.sh && cd $image_dir && mkqnximage --type=qemu --arch=x86_64"
command -v qemu-system-x86_64 >/dev/null || die "qemu-system-x86_64 not found. Install it: sudo apt install qemu-system-x86"
opts="$image_dir/local/options"
[[ -f "$opts" ]] || die "missing $opts (was the image built with mkqnximage?)"

# Read the values mkqnximage recorded for this image (lines like OPT_CPU='2').
opt() { sed -n "s/^OPT_$1='\(.*\)'$/\1/p" "$opts" | tail -1; }
cpus="$(opt CPU)"; cpus="${cpus:-2}"
ram="$(opt RAM)"; ram="${ram:-1G}"
mac="$(opt MACADDR)"

if [[ -w /dev/kvm ]]; then
  accel=(-enable-kvm -cpu host)
else
  echo "qemu-run: WARNING: /dev/kvm is not writable, falling back to slow emulation." >&2
  echo "          Fix: sudo usermod -aG kvm \"\$USER\" and restart your session." >&2
  accel=(-cpu max)
fi

if pid="$(cat "$image_dir/output/qemu.pid" 2>/dev/null)" && kill -0 "$pid" 2>/dev/null; then
  die "a VM from $image_dir is already running (pid $pid). Stop it with: kill $pid"
fi

cd "$image_dir"
args=(
  -smp "$cpus" "${accel[@]}" -m "$ram"
  -drive file=output/disk-qemu.vmdk,if=ide,id=drv0
  -netdev "user,id=net0,hostfwd=tcp:127.0.0.1:${ssh_port}-:22"
  -device "virtio-net-pci,netdev=net0${mac:+,mac=$mac}"
  -object rng-random,filename=/dev/urandom,id=rng0 -device virtio-rng-pci,rng=rng0
  -pidfile output/qemu.pid -nographic
  -kernel output/ifs.bin
)

if (( background )); then
  rm -f output/qemu.out
  # setsid detaches QEMU from this shell's session so it survives the shell
  # (and, under WSL, the `wsl` invocation) exiting.
  setsid nohup qemu-system-x86_64 "${args[@]}" -serial file:output/qemu.out -monitor none \
    </dev/null >output/qemu.log 2>&1 &
  echo "QNX VM starting in background. Console: $image_dir/output/qemu.out"
  echo "SSH when ready: ssh -p $ssh_port root@localhost"
else
  exec qemu-system-x86_64 "${args[@]}" -serial mon:stdio
fi
