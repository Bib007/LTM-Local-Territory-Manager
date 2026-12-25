# F32: Reset an existing Portal login

In the Desktop Web UI, open **Indstillinger → LTM Portal → Invitationer og adgang**.
Select the existing publisher and choose **Kontrollér valget**. For an active or
blocked Portal account, with reviewed-address invitation mail enabled,
choose **Nulstil Portal-adgang**, review the new recipient address, then confirm
**Nulstil og send ny invitation**. Ask the recipient to open the existing Portal
domain from their new invitation and register a new passkey with its one-time code.

This keeps the Desktop publisher, group and records. It advances the witnessed
Portal access revision and revokes older credentials. An old code or passkey
cannot reactivate access. The Portal account identity and retained history are not
deleted. No new access exists until the paired Portal has committed the reset,
and the publisher has registered the new passkey. A mail-provider acceptance is
not proof of inbox delivery; if confirmation is ambiguous, check the recipient and
Portal state before starting another reset.

A reset is different from an ordinary invitation or reissue. It requires the
existing paired approvals and both independent version checks. It is not exposed
in the Portal browser, and may not override a Portal-local emergency stop or
account deny. It uses the approved fictional Beta profile. Already reviewed group assistants
and group overseers can reset through the same address-review steps without
altering their role or group; ordinary mail enrolment cannot create or elevate
a staff account.

The selection view shows the latest witnessed Desktop approval timestamp.
It does not show or collect Portal sign-in/activity history.
