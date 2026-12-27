# LTM

## Release tracks and current priority
- For 1.x: develop is the regular development/Beta source, main is Stable, and beta is the generated HA Desktop update channel. Preserve the existing release process.
- For 2.0: use the `develop-2.0.0` integration stream and the existing paired Desktop Beta and Portal Beta HAOS channels, with their existing app identities and one shared release version. Do not merge into `develop` or `main` to trigger a legacy release workflow. [Beta 1 scope and release procedure](docs/ltm2/BETA1-SCOPE.md) is historical; follow the current owner-approved scope and the owner Beta policy below.
- Fix a failing product path before adding another isolated test. Work in the existing integration stream; do not create unrelated PRs for progress notes. Prioritize the agreed Beta scope, packaging/update and concrete data/access defects.
- Keep package/tag versions immutable and use the exact checked commit and [version policy](docs/VERSIONERING.md). Keep Stable/Beta installations, login and data separate. HAOS 2.0 does not require Mac or Windows builds; those tracks retain their own checks, including the physical Mac-server LAN/VPN/restart check.

## Owner HAOS Beta preflight and acceptance
- Use focused preflight checks on the exact installable pair: verify packaging, install/update compatibility, and the affected paths that could plausibly lose data, lock users out, or expose access. Stop on credible data-loss or access-control risks. Test with fictional data, temporary storage and separate Beta identities. Do not use real records or credentials or weaken authentication, separation, rollback protection or data integrity.
- An owner-approved test Beta may ship with documented limitations. Do not block publication on checks that need the owner's HAOS, physical-phone acceptance (E67, E68 and E69), exact hardware/layout, or costly or fragile CI that cannot prove the real behavior. Note what remains unverified and give the owner a short check to run after publication. Do not rerun synthetic CI merely to substitute for that check.
- Report separately what is implemented, verified and released. State known issues and unverified checks explicitly; a source archive or skipped check is not release or acceptance evidence. Do not move a Drive item to `Færdig` until its acceptance is confirmed.
- Publish only within the owner's explicit test Beta approval and via the existing paired channels. Publication approval is not permission to install, download onto or modify the owner's HAOS, use real data or credentials, publish elsewhere, or touch Stable.

# Focused work and limited AI allowance

The owner has a limited shared ChatGPT/Codex allowance. Use the least expensive model and lowest reasoning level adequate for the task. Small text/UI/test changes start on a small model with low reasoning; ordinary implementation starts on a small model with low/medium reasoning. Escalate only for a concrete unresolved problem or meaningful risk to data, authentication, concurrency or release correctness. Do not default to Sol High, Astra, Max/Ultra or fast mode. If the tool cannot change the model, state that limitation rather than claiming a change.

Do not read the whole repository to make a small change. Read applicable AGENTS.md instructions, the task and current diff, then search narrowly with rg in the likely component. Open only relevant functions, direct dependencies and focused tests. Expand scope only when evidence requires it; stop discovery once the change path is understood. There is no requirement to read every source file, document, planning note or previous chat.

Exclude vendor/generated/build output, release bundles, old checkout copies, archived plans and unrelated documentation from routine searches. Do not reload unchanged files or dump whole logs/large files when a bounded excerpt answers the question. Use one canonical checkout and a short continuation note with branch/head, changed files, verification and remaining blockers.

Use at most one implementation chat by default. Parallel work is appropriate only for genuinely independent tasks with distinct files and a clear benefit. Send a compact task prompt with relevant file paths, base branch and acceptance criteria; do not copy the full project/chat history. Do not start extra chats just to review a small safe change.

Run focused checks after an edit and reuse valid results. Apply the owner HAOS Beta preflight above; preserve required safety and data-preservation checks and the separate release requirements for other tracks. Monitor with compact status and longer/event-driven waits, avoid repeatedly reading whole chats or logs, and notify the owner only on meaningful progress, completion or a blocker.

Se [bidragsvejledningen](.github/CONTRIBUTING.md) for testkommandoer og [udgivelsessporene](docs/RELEASE-TRACKS.md).
