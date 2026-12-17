# E25 — synthetic mobile portal shell

The existing loopback entry point now displays a responsive Danish/English
shell with Overview and Help. It includes a skip link, focus targets, readable
type, a system light/dark theme and an accessible status announcement.
Only the language preference is stored in the browser. The existing
credential-free, no-store health request remains the only API call. The shell
handles loading, failure and retry without displaying raw server errors.

Locally reviewed at 320, 390, 768 and 1440 CSS pixels with fictional data.
The Chromium regression covers both appearance modes, language persistence,
keyboard navigation, 44 px navigation targets, overflow and service recovery.
Browser sizes are emulated, not evidence from physical iOS/Android devices.
The existing isolated Portal browser workflow enables this test in CI.

The browser shell does not activate authentication, invitation, card, IB or
sync routes. E26 owns the sign-in and invitation UI; the existing deployment,
data and physical-device gates remain in force.
