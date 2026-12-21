# LTM 1.16: Desktop UI regression checks

The audit applies to LTM 1.x only, not Portal 2.0. All browser fixtures use disposable local stores and fictional cards, publishers and accounts. No public maps or external address services are contacted by the D06 test.

## Coverage

| Area | Automated evidence |
| --- | --- |
| Home, Territory desk, territory list and geographic overview, publishers, tasks, follow-ups, reports, addresses, settings | D06: actual navigation, active sidebar item, language, theme, viewport and horizontal overflow at 320, 390, 768 and 1440 px in Chromium and WebKit |
| Card details and task filters | D05/D06: labelled controls, minimum touch targets, preserving typing/keyboard focus across filter changes, modal focus containment and Escape returning focus |
| Light and dark themes | D06: text, secondary text and link contrast against the three shared background colours. This is a token-level check, not a complete screen-reader or contrast certification. |
| Language and app state | D06: switching Danish/English updates the task owner options in place without clearing the selected filter; existing D01–D04 and activity checks cover the respective settings, navigation and recap flows |
| Restricted roles, fictional data and no privilege expansion | Existing access, profiles, task ownership, D03 and D04 tests exercise restricted roles and the same server actions; this CSS and language audit does not change authorisation |
| Print, public export and demo | Existing browser and package checks cover print choices, public export, the standalone demo, and the snapshot of shared design assets; D06 does not modify print forms or public content |
| Device and release limits | Browser emulation is not a physical iPad, network, printer or screen-reader test. Native package and installer results must be verified separately for the release candidate. |

D05 addresses a task toolbar that can overflow at 320 px and lose focus after redrawing. D06 fixes the task-owner dropdown so these choices are localised after a runtime language switch. Other tested desktop workflows retain their existing filters, actions and permissions.

The WebKit pass caught horizontal overflow from a long native select option in congregation settings at both 320 and 390 px. The option is shorter; its full explanation now wraps below the bound control. The underlying option values and saved settings are unchanged.
