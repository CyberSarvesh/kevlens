# Setting up QNX SDP 8.0 and a QEMU target

Working notes for the development setup. They will turn into the README
quickstart once every step has been run end to end. Steps marked **(verify)**
have not been run yet on this project.

Host used: Windows 11 → WSL2 → Ubuntu 22.04.
Installed: QNX Software Center 2.0.4 (build 202501021438) and SDP 8.0 package `com.qnx.qnx800` 8.0 Build 141 at `~/qnx800`; toolchain GCC 12.2.0 (`gcc_ntox86_64`, `gcc_ntoaarch64le`). Everything below runs inside the
Ubuntu shell unless noted.

## 1. Licence and installer (done by you, in a browser)
1. Create or sign in to your myQNX account on qnx.com.
2. Get the free non-commercial **QNX Everywhere** licence and accept its terms.
3. Download the **QNX Software Center** installer for **Linux** (it goes into WSL, not Windows).

## 2. Install SDP 8.0 into WSL
```sh
# copy the installer from Windows Downloads into WSL, then:
chmod +x qnx-setup-*.run
./qnx-setup-*.run            # installs QNX Software Center   (verify)
# In Software Center: sign in, activate the licence, install
# "QNX Software Development Platform 8.0" into ~/qnx800 (the default).
```

Check it:
```sh
source ~/qnx800/qnxsdp-env.sh
qcc -V                       # lists available compiler targets
```

## 3. Let QEMU use KVM (one-off)
`/dev/kvm` exists in this WSL distro but is owned by group `kvm`, which your user is not in:
```sh
sudo usermod -aG kvm "$USER"
# then from Windows PowerShell:  wsl --shutdown   and reopen Ubuntu
ls -l /dev/kvm && id | grep -q kvm && echo "kvm ok"
```

## 4. Build and boot a QEMU image (verified 2026-12-09)
```sh
source ~/qnx800/qnxsdp-env.sh
# A key without a passphrase, used only for this local VM, so scripts can log in.
ssh-keygen -q -t ed25519 -N "" -f ~/.ssh/qnx_vm_ed25519
mkdir -p ~/qnx-images/x86_64 && cd ~/qnx-images/x86_64
mkqnximage --noprompt --type=qemu --arch=x86_64 --cpu=2 --ram=1G     --hostname=deadline-qemu --ssh-ident=$HOME/.ssh/qnx_vm_ed25519.pub
```
`mkqnximage --run` needs a host network bridge (bridge-utils and sudo). Our
launcher uses QEMU user-mode networking instead and needs no root:
```sh
tools/qemu-run.sh -d     # from the repo root; boots in the background, about 25 s
ssh -i ~/.ssh/qnx_vm_ed25519 -p 2222     -o UserKnownHostsFile=~/qnx-images/x86_64/local/ssh-ident root@localhost
```

## 5. First capture (verified 2026-12-09)
On the target, as root:
```sh
tracelogger -w -s 3 -f /data/first.kev
```
On the host:
```sh
scp -i ~/.ssh/qnx_vm_ed25519 -P 2222     -o UserKnownHostsFile=~/qnx-images/x86_64/local/ssh-ident root@localhost:/data/first.kev .
traceprinter -f first.kev | less        # host traceprinter ships with SDP 8.0
```
What this capture contains is written up in [TRACE_FINDINGS.md](TRACE_FINDINGS.md).
