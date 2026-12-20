# Private HAOS VM runner viability

**No attached real HAOS Supervisor. No Actions job, spending, image
download, VM boot or publication was initiated by this assessment.**

The project H44 workflow already exercises Desktop and Portal staged
containers on hosted amd64 and aarch64. The containers are not a
Supervisor add-on discovery / install / update / rollback test.

## Can a standard hosted amd64 job work?

A public repository's standard `ubuntu-24.04` runner is free and provides
4 vCPU, 16 GB RAM and a documented 14 GB SSD. That fits the official
HAOS guest memory recommendation (4 GB and 2 vCPU); ephemeral disk use
must be measured after loading the real images. Nested virtualization
is officially unsupported, so do not design a required job around
`/dev/kvm`. QEMU software emulation (TCG) is a possible boot experiment,
not verified performance or an HAOS upgrade result. Avoid larger or
private billed runners without explicit approval.

HAOS OVA uses a QCOW2 image, UEFI without Secure Boot and supported
virtual disk controller. The untouched official disk is not an
offline-ready Supervisor candidate: initial HAOS provisioning downloads
Core. Thus a strict network-free test of the actual Supervisor update
requires a separately warmed *fictional only* HAOS disk, with local
Supervisor/Core images, exact old app image and candidate base image
already present. The preloaded disk must be empty of personal data,
connections and production secrets, independently checksummed, and
not distributed via public Actions artifacts. None is available to this
worker. Cold-booting a downloaded disk without required images could
prove a bootloader only.

## Opt-in preflight and no-network boot command

The checked-in helper is a local script, not a workflow:

```sh
python3 scripts/private_haos_vm_boot_gate.py --private-fictional capabilities
```

It reports QEMU and KVM availability and never reports that Supervisor
was tested. Dot Cloud currently reports amd64, no `/dev/kvm`, and no
`qemu-system-x86_64` or `qemu-img`. No local Docker/Podman/HA command was
found. A supplied offline disk and matching UEFI firmware are not
present either.

Only in an authorized disposable amd64 environment with QEMU and three
independently verified files, use `boot-preloaded` with `--disk`,
`--disk-sha256`, `--firmware`, `--firmware-sha256`, `--variables`,
`--variables-sha256`. It runs QEMU TCG for at most 240 seconds, uses
a disposable copy of the UEFI variables and a temporary disk overlay,
does not expose any NIC or port and does not access a physical disk
or user's Mac. No backing or external data file is allowed. Original disk
hash is checked again after the process. This can establish offline boot
and console readiness, not yet execute the separate
[Supervisor upgrade protocol](private-haos-beta1-supervisor-check.md).

**Suggested next gate:** design a one-shot, explicit manual job on the public
repository, not a required check and no automatic trigger. Run first a
bounded preflight for exact prerequisites and unattended console access.
Use only the standard runner and stop on missing prerequisite, any network
listener, a large/paid runner, timeout, or missing real Supervisor
evidence. Turn the [upgrade protocol](private-haos-beta1-supervisor-check.md)
into the next test only after a genuine disposable Supervisor is available.
No private VM or credential could be fetched or uploaded by this script.

Primary references: [GitHub runner limits and public pricing](https://docs.github.com/en/actions/reference/runners/github-hosted-runners),
[GitHub experimental nested VM policy](https://docs.github.com/en/actions/concepts/runners/github-hosted-runners),
[HAOS Linux VM installation](https://www.home-assistant.io/installation/linux/),
[HAOS virtual machine formats](https://contributors.home-assistant.io/os/operating-system/virtual-machine/),
[official first-boot lifecycle](https://contributors.home-assistant.io/os/operating-system/).

## Concrete stock input and Supervisor serial probe

One explicit shell command fetches only the [official HAOS 18.3 x86-64 OVA
QCOW2 asset](https://github.com/home-assistant/operating-system/releases/expanded_assets/18.3),
with its published SHA-256, 120-second and 512-MiB download caps, bounded XZ
expansion, no credential setup and no image override:

```sh
bash scripts/private_haos_official_input.sh --private-fictional NEW_STOCK_INPUT_DIR
```

This input is deliberately labeled stock. A separate disposable preparation
host must pin/verify the actual Supervisor/Core and candidate/old app image
digests, warm them with **only** authorized official dependencies, record
them alongside the independently checksummed flattened fictional-only disk,
and then disconnect it. This script does not prewarm or permit arbitrary
guest egress. HAOS can retrieve moving versions on initial startup; an
unrestricted SLIRP guest could also reach private destinations. The default
public runner cannot rely on its KVM support or a trusted prewarmed image;
neither an automatic Actions job nor a permissive prewarm was added.

Boot the independently prepared disk without any NIC via the existing
`boot-preloaded` command, now adding `--expected-haos 18.3`. The process
sends only `info --raw-json` on the guest's serial CLI once it sees the
CLI prompt. Only a structured successful reply with the expected OS and
reported Supervisor/Core/Docker versions emits
`guest_supervisor_info_ok: true`. This is a guest's live Supervisor info
response, not evidence that Core is running, both apps are installed or
that the staged upgrade passed. No response by 240 seconds is a failure;
the guest is stopped and original disk integrity is rechecked. This
interaction was tested with an artificial serial subprocess solely to test
the parser and bounded transport; no genuine Supervisor response exists
for this handoff. Continue the separate offline upgrade evidence protocol
only when actual guest output is available.

### Verified stock boot in software emulation

The signed Debian package index supplied QEMU/OVMF, unpacked as ordinary
user files in the disposable workspace, and the published stock HAOS
checksum matched. With no KVM, no NIC, no host ports, and QEMU's temporary
disk overlay, the x86-64 guest booted its HAOS kernel and reached init.
Use `--observe-stock` instead of `--expected-haos` to reproduce this
narrow result. The host disk checksum is rechecked afterward. This output
does not claim Supervisor readiness or any upgrade result.

## Owner-labeled native readiness workflow

`Private fictional HAOS native readiness` is separate from LTM app CI.
It has no opened, synchronize, push, schedule, or dispatch trigger. If the
candidate workflow is in a same-repository PR targeting `develop-2.0.0`,
the repository owner can review the exact PR head, then add the
`haos-native-readiness-opt-in` PR label to trigger one experimental run.
A pre-existing label needs removing and adding again deliberately. The
workflow checks the sender is the repository owner, the repository is
public, and the head is from that same repository; no fork workflow is
given credentials. The concrete owner operation is the PR Labels UI (or
`gh pr edit <PR> --add-label haos-native-readiness-opt-in` as that owner).
Do not add the label if the PR SHA changed during review.

The only runner is standard public `ubuntu-24.04`. The external inputs
are the standard Ubuntu package repo for QEMU/OVMF and the exact
[upstream Home Assistant Full Image release](https://github.com/home-assistant/operating-system-full-images/releases/expanded_assets/stable-e8c42efb54f4fe4b8cf579b1ca04bf54804957a0):
amd64 OVA 18.4, preloaded Core 2026.12.1, published SHA-256
`20f70693370a0f4c89019df81bd7eb2282b973f4d20884268620a3a455482db5`.
This replaces only the old stock-download dependency of this workflow;
the independent stock-image checks still mean kernel/init only.
The runner's guest NIC is absent, no host ports or remote console are
opened, no LTM package or user data is injected, and no artifacts or
unfiltered guest logs are uploaded. Host tools and this workflow take no
guest secrets. Deadline for guest readiness is 430 seconds, and the job
has a 13-minute hard cap including tooling and download.

The automatic local login is limited to this checksum-pinned stock
*full* image, with QEMU no-NIC and read-only input/temporary overlay.
HAOS upstream [documents the local root console](https://contributors.home-assistant.io/os/operating-system/debugging/).
The exact `homeassistant login:` prompt receives only `root` once; a shell
prompt then receives only `ha info --raw-json`, and the CLI's `ha >`
receives only `info --raw-json`. Password prompts fail and unsolicited
guest text is never run. At most six read-only probes are made across
returning prompts. Logs show only the four validated version fields if a
real structured successful reply matches OS and Core. This proves native
Supervisor API responsiveness only, not a Core UI, persistent operation,
LTM installation, sync or the upgrade/rollback proof. A failed or timed-out
job is not evidence that the official image cannot boot elsewhere.

The official console path emits one sanitized `offline_guest_diagnostics`
JSON summary on completion or failure: boot milestones, recognized prompts,
whether it requested local entry, number and kind of structured info
responses, which required keys appeared, whether the pinned OS/Core versions
appeared, and terminal/cleanup outcome. It emits no raw serial output.
Matching middleware info still requires every valid version field; seeing a
prompt, partial fields or an OK envelope is not a pass. Neither the NIC
settings nor the allowed guest commands changed.

The earlier long root diagnostic packet did not produce status markers
or JSON in the real isolated guest; it did not establish unit state. The
separate transport-only run #50667114225 subsequently confirmed a short
CR-terminated marker and both Docker and Supervisor units active. It
intentionally did not establish Supervisor info responsiveness.

The default readiness path applies just that canonical Enter behavior:
`timeout 15 ha info --raw-json` at the trusted documented root prompt or
`info --raw-json` at `ha >`, each as one short line terminated by CR.
The [installed CLI’s info
command](https://github.com/home-assistant/cli/blob/5.6.0/cmd/info.go)
uses the Supervisor [system info API](https://contributors.home-assistant.io/apps/supervisor-api/supervisor/#system).
The original structured OS/Core/Supervisor/Docker requirements still
apply; transport receipt, a command echo, an OK response with missing keys,
or active services are not a pass. No long packet or optional unit reads
are part of default readiness and neither owner label is changed.

For the failed long-command experiment, `boot-official-full
--probe-serial-transport` is a distinct optional **transport-only** check.
At the exact documented local serial login and subsequent root prompt it
sends just one short harmless split-literal printf, terminated by CR
(canonical Enter). The returned complete marker is not a literal part of
the echoed command. No unit command is allowed without that marker; after
receipt, at most two separate short `systemctl is-active` status reads are
allowed at returning root prompts. Only known enums, fixed booleans and the
probe outcome are reported. This mode never requests Supervisor info,
changes a service, or declares native Supervisor readiness. The host QEMU
run still uses no NIC or host ports. No automatic workflow trigger was added.

### Final offline container-versus-CLI check

Real native readiness run [50668322091](https://github.com/Bib007/LTM-Local-Territory-Manager/actions/runs/50668322091)
at `971cac095f6023eb813fbff7ab8d35beed599127` did not return JSON
after three short CR queries. The earlier real transport-only run proved
the CR marker and active Docker/Supervisor *units*, not the presence of the
CLI container.

The optional local flag `boot-official-full --probe-container-cli` is a
distinct bounded diagnostic mode, not a readiness fallback. The existing
owner-only readiness label selects this mode; the serial-only label is
unchanged. The exact [HAOS 18.4 host wrapper](https://github.com/home-assistant/operating-system/blob/18.4/buildroot-external/rootfs-overlay/usr/bin/ha)
can select interactive Docker exec for host TTY output. On the exact
official full test disk only, check state of two named guest containers,
`hassio_supervisor` and `hassio_cli`, using short CR-terminated Docker
inspect commands. An unsuccessful inspect is only classified as absent
if a separate successful exact-name list finds no matching container.
Otherwise it is unconfirmed. Stop before asking for info unless both
containers report running.

The one allowed info operation is the normal
`timeout 15 docker exec hassio_cli ha info --no-progress --raw-json`
without interactive Docker flags. The flag is defined in [CLI
5.6.0](https://github.com/home-assistant/cli/blob/5.6.0/cmd/root.go);
[the CLI plug-in 2026.10.1](https://github.com/home-assistant/plugin-cli/blob/2026.10.1/Dockerfile)
pins that binary. No other CLI operation, service mutation, networking,
container configuration, token, or socket inspection is performed. It
prints only whitelisted guest progress/status enums and, on complete
matching success, the same validated Supervisor info fields used by
ordinary readiness. No JSON, a missing container, or a non-running
container are failures with distinct observations. The tests use fake
console output only. No app is discovered, installed, started, or built.


### Separately approved cloud bootstrap

Actual offline run [50670784683](https://github.com/Bib007/LTM-Local-Territory-Manager/actions/runs/50670784683)
saw the Supervisor container running but confirmed that the CLI container
was absent. It stopped before querying info. The separate owner-approved
`haos-cloud-downloads-opt-in` mode allows normal component downloads from
a disposable, GitHub-hosted guest. It uses the same pinned HAOS input and
strict version evidence, without host port forwarding, guest mounts,
production configuration, tokens, or real user data. The runner bounds
QEMU's IPv4 egress to web downloads, NTP and its DNS resolver, rejects
private destinations except DNS to the resolver, and blocks IPv6 egress.
QEMU runs under a separate unprivileged user with a clean environment.
Only a structured guest CLI response counts. This check is not installation,
app discovery or upgrade proof; other labels remain offline.
