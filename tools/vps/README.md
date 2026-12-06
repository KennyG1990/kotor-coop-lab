# Hetzner VPS & Secondary Test PC Deployment Runbook

`KotOR: Unscripted` uses a **Single-Port UDP Multiplexer** (`--single-port-mux`, default `27016/udp`) so every planet shard binds privately to `127.0.0.1` while external players connect to one UDP port.

Because client and server retail `.bif`/`.rim` fingerprints are verified at handshake (`coopsession.cpp`), both server and client must hold matching retail files. Never bake retail assets into Git repositories or public container images.

---

## Option A: Hetzner Cloud VPS (Ubuntu 24.04 x86_64)

Recommended sizing for Combined K1+K2 (`Xvfb` + Mesa `llvmpipe` software OpenGL):
- **Minimum test shard:** `4 vCPU / 8 GB RAM / 40+ GB NVMe` (`CX32` or `CPX31`).
- **Comfortable group MMO:** `8 vCPU / 16 GB RAM` (`CX42` or `CPX41`).
- **Firewall rules:** Open **only** `22/tcp` (SSH) and `27016/udp` (KotOR MMO mux) in Hetzner Cloud Firewall and `ufw`.

### 1. Prepare Repos & Bootstrap Server (on Hetzner Ubuntu 24.04)
```bash
git clone https://github.com/KennyG1990/kotor-coop-lab.git /opt/kotor/kotor-coop
git clone https://github.com/KennyG1990/kotor-coop-player2.git /opt/kotor/kotor-coop-player2

bash /opt/kotor/kotor-coop/tools/vps/setup_hetzner_ubuntu.sh \
  --coop-dir /opt/kotor/kotor-coop \
  --engine-dir /opt/kotor/kotor-coop-player2 \
  --k1-dir /srv/kotor-data/k1 \
  --k2-dir /srv/kotor-data/k2 \
  --public-host <YOUR_HETZNER_PUBLIC_IP> \
  --port 27016 \
  --galaxy-mode combined \
  --zone manm26aa
```

### 2. Upload Your Retail K1 + K2 Assets (from your Windows PC)
Preview exact commands first with `-DryRun`, then remove `-DryRun`:
```powershell
pwsh -File tools\vps\sync_game_data.ps1 -TargetHost root@<YOUR_HETZNER_PUBLIC_IP> -Mode combined -RemoteOs linux -DryRun
```

### 3. Start Service & Verify Live From Your Local Windows Client
On Hetzner:
```bash
sudo systemctl enable --now xvfb-kotor kotor-unscripted-mmo
sudo journalctl -u kotor-unscripted-mmo -f
```
On your local Windows PC (headless WAN probe + frame capture):
```powershell
python tools\wan_client_probe.py --host <YOUR_HETZNER_PUBLIC_IP>:27016 --galaxy-mode combined --zone manm26aa --screenshot wan-check.png
```
Or play visually from the KotOR: Unscripted Launcher (`Join Address: <YOUR_HETZNER_PUBLIC_IP>:27016|combined`).

---

## Option B: Second Home Computer (LAN / Tailscale Lab)

For fast local testing with real hardware without Hetzner costs:
1. Enable OpenSSH Server (`sshd` on Windows PowerShell or `openssh-server` on Ubuntu) with a dedicated Ed25519 key in `~/.ssh/config` (`Host kotor-lab`).
2. Add Tailscale on both machines (zero router port forwarding, encrypted private IP) or allow `27016/udp` + `22/tcp` on LAN only.
3. Sync K1+K2 assets (`-RemoteOs windows` or `-RemoteOs linux`), start `python tools/sandbox_server.py --galaxy-mode combined --single-port-mux --public-host <PC2_IP> --port 27016`, and verify with `tools/wan_client_probe.py --host <PC2_IP>:27016`.
