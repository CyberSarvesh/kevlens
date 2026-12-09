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

## 4. Build and boot a QEMU image (verify)
```sh
source ~/qnx800/qnxsdp-env.sh
mkdir -p ~/qnx-images/x86_64 && cd ~/qnx-images/x86_64
mkqnximage --help            # confirm options before relying on any
mkqnximage --type=qemu --arch=x86_64 --run
```

## 5. First capture (the Day-1 checkpoint)
On the target, as root:
```sh
use tracelogger              # record the real 8.0 options in ARCHITECTURE.md
tracelogger -w -s 5 -f /tmp/first.kev    # wide mode, 5 s   (verify flags)
traceprinter -f /tmp/first.kev | head -100
```
Copy `first.kev` back to the host. That one file settles questions Q1, Q3 and
Q5 in [ARCHITECTURE.md](ARCHITECTURE.md).
