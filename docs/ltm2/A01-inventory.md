# A01 – Kortlægning af eksisterende LTM

**Grundlag:** develop-2.0.0, [362c92e65250ce316715f6377c9e4bede2da7def](https://github.com/Bib007/LTM-Local-Territory-Manager/tree/362c92e65250ce316715f6377c9e4bede2da7def), version 1.16.0-beta.2. HEAD matchede aftalt baseline ved opstart. Kildegennemgang 11.12.2026; alene dokumentation. Alle eksisterende filstier og nævnte funktioner nedenfor er kontrolleret på baseline; linjetal er navigationshjælp, ikke API-kontrakter.

## 1. Komponentoversigt og indgangspunkter

Desktop, LAN/VPN-server og HAOS benytter samme Python-backend og browserbaserede UI. Store samler domæneregler via mixins for workflows, geodata, administration, setup og opfølgninger. Ingen eksisterende selvstændig forkynderportal i de undersøgte komponenter.

| Sti fra repositoryroden | Verificerede symboler og ansvar |
| --- | --- |
| `distrikt/app/server.py` | `Handler.allowed`, `Handler._post`, `app_state`, `main`; /api/state, /api/mutate, /api/export/s13, /api/export/backup, /api/restore/preview og /api/restore/apply. |
| `distrikt/app/store.py` | `Store.transaction`, `all`, `get`, `put`, `active_loan`, `mutate`, `guarded_mutate`, `_mutate`, `create_completion`, `state`, `loan_history_tokens`. |
| `distrikt/app/workflow_store.py` | `WorkflowStore.workflow_mutate`, `activity`, `record_task_completion`, `restructure`, `task_visible`, `is_ib_review`; opgaver, backupkvitteringer, undo og kortomlægning. |
| `distrikt/app/history_loans.py` | `LoanPreview.add`, `overlaps`, `apply_loans`; historisk import og sammenkædning af gennemgange. |
| `distrikt/app/history_grid.py`, `distrikt/app/history_import.py` | `mutate_grid`, `_check_revision`, `_check_interval`; `preview`, `apply` for historisk import. |
| `distrikt/app/pdf_export.py`, `distrikt/app/profile_features.py`, `distrikt/app/s13_reader.py` | `allocation_rows`, `s13_pdf`, `shared_card_pdf`; `summaries`, `current_territory_totals`; `read` for S-13-import. |
| `distrikt/app/publisher_data.py` | `normalized`, `names`, `validate_groups`, `save`, `merge`; kartotek, ikke kontorettigheder. |
| `distrikt/app/profile_accounts.py`, `distrikt/app/profile_policy.py`, `distrikt/app/profile_routes.py` | `ProfileAccounts.authorize`, `authorized_session`, `login`, `save_user`, `save_role`; `route`, `mutation`, `state_for`; `ProfileRuntime.state`, `mutate`, `ProfileRoutes.profile_scope`. |
| `distrikt/app/profile_edits.py`, `distrikt/app/concurrent_edits.py` | `ReviewedMutation.prepare`, `finish`, `capture`, `reconcile`; samtidige redigeringer og konfliktgennemgang. |
| `distrikt/app/geo_store.py`, `distrikt/app/territory_paths.py` | `GeoStore.geo_state`, `geo_mutate`, `geo_preview`, `address_key`; `split_polygon_path`, `road_paths`, `network_paths`, `divider_paths`, `path_partition`. Sidstnævnte er geometri/opdeling, ikke filstier eller portalrouting. |
| `distrikt/app/ib_address_suggestions.py` | `card_addresses`, `address_fields`, `ib_postcode`, `independent_ib_print`, `split_ib_matches`; adressevalidering og IB-print. |
| `distrikt/app/portable.py`, `distrikt/app/connection_backup.py` | `write_snapshot`, `digest`, `Restores.preview`, `Restores.apply`, `reset_beta`; separat forbindelsesbackup via `export` og `restore`. |

## 2. Datamodel og statusovergange

Store benytter stabile interne ID'er (nye via new_id), ikke kortnummer/personnavn som relationsnøgle. Relevante JSON-records i SQLite:

| Record | Centrale felter |
| --- | --- |
| cards | id, number, internal_number, name, area_id, kind, temporary, planned, archived, in_folder, last_completed, addresses, address_ids, geo_addresses, imported_addresses, geo_polygon/polygon, front_revision/back_revision. |
| loans | id, card_id, publisher_id, assigned, cycle_start, returned, initial, evt. reminder_count. Aktiv = returned mangler/er tom. |
| completions | id, card_id, loan_id, date, assigned (cyklusstart), previous_completed, visits, evt. visits_unknown. |
| publishers | id, name, aliases, group, group_role, pioneer, evt. contact_phone, exclude_from_suggestions. Gruppefunktioner: overseer, assistant eller tom. |
| ib | id, card_id, evt. address_id, road, number, date eller date_text, evt. postcode og missing_fields. |
| settings / geo / maps / notes / ignored / visits | Konfiguration og områder; geodata og ændringer; kortbilleder/publikationer; opgaver og aktivitet; fravalgte adresser; besøg. |

Status er sammensat af kortets felter og aktivt udlån, ikke et fælles status-enum. LOCATION_LABEL_KEYS (home, folder, issued) er UI-labelnøgler.

| Fra → til | Handling i Store._mutate |
| --- | --- |
| Kasse ↔ mappe | `folder.set` kontrollerer aktivt udlån og evt. expected_in_folder; planlagte kort må ikke lægges i mappen. `folder.set_many` håndterer individuelle afvisninger. |
| Mappe/kasse → udleveret | `loan.issue` afviser aktivt udlån, planned og archived samt krævet, manglende printgodkendelse. Kasseudlevering kræver eksplicit from_box når mappeflow gælder, undtagen initial registrering. Opretter loan og nulstiller in_folder. Op til fem kort kan udleveres atomisk. |
| Udleveret → kasse | `loan.finish` med retain=false sætter returned og in_folder=false. complete=true opretter gennemgang. Dato må ikke ligge før cycle_start. |
| Udleveret → fortsat udleveret | `loan.finish` med retain=true kræver complete=true, opretter gennemgang, flytter cycle_start og nulstiller påmindelsestæller; samme loan-ID. |
| Ikke udleveret → gennemgang | `completion.record` afviser aktivt udlån og dubleret dato; benytter create_completion. |
| Under opbygning / arkiv | `card.save` med planned=true kræver aflevering og fjerner mappeplacering; arkiverede kort holdes adskilt i state. Omlægning sker gennem workflow/restructure. |
| Sletning / gendannelse | `delete`, `restore`, `recovery.purge`; soft delete med batch og tidsstempel, 48 timers gendannelse. Historiksletning kontrollerer kortspecifik history_token (ældre klienter: revision). |

**Ingen selvstændig digital reservation, digitalt ejerskab eller portal-sync-kontrakt** i eksisterende undersøgte kort-/udlånsmodeller. Et ekstra boolsk felt alene er utilstrækkeligt: også direkte kasseudlevering, import, historikkorrektion, sammenlægning, sletning, undo og restore skal respektere fremtidig ejerskabsgrænse.

### S-13 og rapporter

`pdf_export.allocation_rows` beregner tjenesteår 1. september–31. august ud fra lån, cyklusser og gennemgange. Retain-forløb må ikke blive dobbeltallokeringer. Tidligere gennemgange og arkiverede kort bevares, planned udelades. `s13_pdf` anvender disse rækker. `profile_features.summaries` giver lokale dashboard-/rapportaggregater; rapportvarianten udelader planned. Oversæt portalhændelser til eksisterende historikmodel, så S-13 ikke behøver et parallelt beregningssystem. Desktop-rapporten kan være ufuldstændig før sync; markér dette.

### Kortdata og IB

`card.save` validerer vejlinjer, besøgstal, typer og kortnumre. Geografisk medlemskab kan ikke ændres med almindelig vejlinjeredigering. GeoStore håndterer geo.assign og geo.boundary; geo_state samler adresseposter, ejerskab, polygoner, fravalg og adressestatus. Fuld geo_state er et administrativt kartotek, ikke portal-read-model. Respekter også kildelicenser og printrestriktioner.

`ib.save` validerer valgt address_id mod kortet, afviser dublet ved adressevalg og forkert card_id, understøtter præcis/ubestemt dato og markerer bagsiden til revision. `delete` af IB markerer ligeledes bagsiden. `loan.finish` kan atomisk oprette fysisk IB-revisionsopgave med lånets ID som deduplikeringsnøgle; ib.review.resolve afslutter den. Det er **ikke** en eksisterende godkendelseskø for digitale IB-sletninger; ny kø og autorisation kræves.

## 3. Lagring, revisionskontrol og adgang

- Store.__init__ åbner SQLite med vedhæftede moduldatabaser: records(id PRIMARY KEY, payload, deleted_at, batch), user_version=1. Ukendt format afvises før skrivning; task-migration og visse ældre kortdata normaliseres ved opstart.
- Store.transaction anvender RLock, BEGIN IMMEDIATE, rollback, DELETE-journal og FULL synchronous. En ændret transaktion genererer ny global revision og invaliderer caches. Revisionen er ikke en persistent, monotont stigende, distribueret eventcursor. Print-/historiktokens har afgrænset anvendelse.
- Store.guarded_mutate registrerer aktivitet og kortvarig undo. Profilredigeringer benytter sessionsbundne snapshots og trevejsafstemning i ReviewedMutation/reconcile; konflikter gemmes til gennemgang. Udlevering/aflevering validerer aktuel tilstand. Generel revision-afvisning for fælles login er ikke aktiv. Aktivitet og undo er ikke en pålidelig sync-outbox.
- Profiler og forkyndere er forskellige identiteter. ProfileAccounts gemmer lokale brugere/roller i separat JSON, anvender saltet password-KDF, sessionskontrol og rettighedsskema 5 med migrationer. Publisher-data er kartotek uden portal-login, mailinvitation eller automatisk identitetsbinding. Brug ikke navn/telefon som login-ID eller gruppefunktion alene som autorisation.
- Handler.allowed kontrollerer lokal host/origin, privat netværk, login og mutationstoken. ProfileRuntime.mutate kombinerer domæne- og rettighedskontrol; state_for begrænser moduler og felter, men er ikke designet til forkynderens egen tildeling eller egen gruppe på objektniveau. Eksisterende API må ikke eksponeres som offentlig portal. LAN-sikkerhed er ikke en internet-sikkerhedsmodel.

### Backup, restore og migration

portable.write_snapshot kopierer moduldatabaser under Store-lock til ZIP med manifest og fjerner ældre forbindelses-token. Almindelig record-backup omfatter ikke kontologin. Restores.preview/apply validerer arkiv og digest, kræver uændret data efter preview, opretter sikkerhedskopi før erstatning i transaktion, bevarer destinationsforbindelse og kræver ny gennemgang af importerede publiceringer. server.py rydder profilsnapshots ved restore og koordinerer med baggrundsopgaver. connection_backup er separat, ikke en portalbackup.

Desktop-restore, reset, undo og historikoprydning må ikke genaktivere gamle digitale tildelinger eller genafspille allerede anvendte events. Portalens DB, migrations, deduplikeringsjournal, sync-cursor og tilbagekaldelser kræver egen konsistent backup/restore-politik og eksplicit afstemning efter gendannelse. Historikretention er konfigurerbar (history_years); 48-timers gendannelse er en anden mekanisme.

## 4. Genbrug og integrationsgrænser (forslag)

Separat portalservice og portal-DB. Desktop er kartoteksmaster; portal ejer eksplicit digitalt reserverede kort og deres hændelser frem til sync. En Desktop-adapter skal oversætte godkendte sync-kommandoer til eksisterende domæneregler og historik i atomisk lokal transaktion. Ingen direkte eksterne SQL-skrivninger eller Store.put som offentlig API.

| Genbrug | Integrationskrav |
| --- | --- |
| loan.issue / loan.finish / create_completion | Stabil mapping fra portal-event til lokalt loan-ID, valideret dato og cyklus; deduplikering overlever genstart. Ingen blind gentagelse af retain. |
| folder.set, active_loan og kortvalidering | Digital reservationsgrænse ved alle relevante skriveveje; eksklusiv ejer før selvbetjent tag, atomisk claim i portal og eksplicit tilbagelevering af ejerskab. |
| S-13/rapportlogik | Bevar records og beregninger. Test aflevering, behold, efterregistrering, historiksletning og tjenesteår på tværs af sync. |
| card_addresses/address_fields, geo_polygon og vejlinjer | Særskilte allowlist-projektioner: ledige kort kun minimumsmetadata, grænse og tilladte aggregater; egne aktive kort kan få godkendte detaljer. Ingen fuld geo_state, private noter, profiler eller forbindelser. |
| publisher_data og profile_policy | Genbrug kartotekets stabile ID og gruppeoplysninger; separat konto, objekt- og gruppescope. Gruppevisning af personer uden konto er ikke tilladelse til andres kortdetaljer/IB. |
| Transaktioner og testfixtures | Genbrug principper og domænekommandoer på Desktop-siden; ny persistent outbox/inbox, event-ID, forventet revision pr. objekt, konfliktjournal og tilbagekaldelses-/friskhedsregler. |

Risici: dobbeltudlevering mellem offline Desktop og portal, dublet efter tabt kvittering, forkert cyklus ved forsinkede hændelser, kortomlægning med ændret ID/medlemskab, publisher-merge, sletning/restore med gammel cursor, datalæk via bred state/rapport/cache/log og sammenblanding af lokale roller med portalroller. Fail closed ved uklar reservation, tilbagekaldelse eller forældet adgang; hold ikke portalens netværkskald åbent inde i Desktop-transaktionen. Sammenhæng mellem sync-event og domæneændring skal være atomisk på hver side, med retry og afstemning mellem siderne. Ingen rigtig drift før nødvendige godkendelser og sikkerhedstest.

## 5. Installation, struktur og build

| Verificeret sti | Betydning for portal |
| --- | --- |
| `distrikt/app/desktop_entry.py` (main), `distrikt/app/launcher.py` (launch, validate) | Native entry og lokal/LAN-start; bevar disse. |
| `distrikt/config.yaml`, `distrikt/Dockerfile`, `distrikt/run.sh`, `repository.yaml` | Nuværende HA-app (amd64/aarch64) bygger Python-app og templates, starter eksisterende LAN-server med persistent data. Ingen ingress. Portal bør få egen add-on/service og dataområde; genbrug ikke eksisterende netværks- eller loginsetup. |
| `scripts/build_release.py` (files, build), `scripts/build_beta.py` (entries, build) | Program-only pakker, kontrol af private/runtime-filer og checksums; Beta er isoleret. Release bygger rekursivt app/templates/translations og medtager også docs/ltm2 Markdown. Hold dokumentationen offentlig og fri for private oplysninger. |
| `scripts/build_tracks.py` (entries, _desktop_entries, _home_assistant_entries), `scripts/build_native_desktop.py` (command, build) | Separat pakning af fem eksisterende udgivelsesspor; PyInstaller inkluderer eksisterende app og templates. |
| `docs/RELEASE-TRACKS.md`, `AGENTS.md`, `.github/CONTRIBUTING.md` | Stable/Beta-isolation, immutable releases, fysiske platformsgates og syntetiske tests. |

Anbefalet layout (nye stier, ikke eksisterende): portal/ til backend, frontend, portal-migrations og syntetiske tests; docs/ltm2/ til kontrakter og beslutningsnotater. Egen HAOS-pakke/buildkontekst senere. Desktop-adapter placeres først under distrikt/app, når kontrakten er fastlagt. Portal må ikke placeres inde i nuværende app-assetmappe: det kan utilsigtet følge med eksisterende Desktop- og HA-pakker. En separat service i samme repo gør atomiske kontraktændringer og fælles review mulige uden sammenblanding af runtime, data eller udgivelser. Senere serverpakker/Cloud Sync kræver særskilte buildbeslutninger. Ingen build/workflow ændres i A01.

## 6. Eksisterende tests og CI

Alle nedenstående testfiler og viste testnavne er verificeret på baseline.

| Testfil under distrikt/tests/ | Eksisterende dækningspunkt |
| --- | --- |
| test_store.py | test_concurrent_overlapping_batch_issues_are_all_or_nothing; test_retained_card_starts_new_cycle; test_atomic_folder_update; test_undo_expected_revision_cannot_undo_newer_action. |
| test_loan_deletion.py | test_stale_delete_is_rejected_after_return_and_cannot_touch_neighbor; test_active_location_and_recovery_preserve_retained_completion. |
| test_backup_history.py | test_history_restores_with_snapshot_not_current_installation; test_legacy_receipt_stays_compatible_and_history_is_bounded. |
| test_ib_addresses.py | Adresse-/IB-regler, bl.a. test_global_action_requires_ib_bulk_permission. |
| test_security_boundaries.py | test_record_backup_excludes_custom_token_and_preserves_destination_connection; test_card_import_requires_area_permission_only_for_new_areas. |
| test_profiles_integration.py | test_return_only_role_cannot_issue_move_or_record_completion; test_bulk_folder_two_authenticated_users_and_permission_denial; test_ib_review_is_not_a_note_and_note_editor_cannot_close_it_over_http. |
| test_workflows.py | test_active_card_uses_loan_completion_instead_of_unrelated_manual_event. |
| test_report_coverage.py | test_retained_dates_are_coverage_not_additional_events; test_planned_territories_are_excluded_from_reports_and_s13. |

Målrettet Python-kontrol ved senere integrationsændringer, fra repositoryroden med fiktive data:

```sh
for f in test_store test_loan_deletion test_backup_history test_ib_addresses test_security_boundaries test_profiles_integration test_workflows test_report_coverage; do
  python -m unittest discover -s distrikt/tests -p "$f.py" -v || exit 1
done
```

Fuld Python: `python -m unittest discover -s distrikt/tests -v`.
JavaScript: `for f in distrikt/tests/test_*.cjs; do TZ=Europe/Copenhagen node "$f" || exit 1; done`.
Browserprøver i `.github/workflows/check.yml`: scripts/check_desk_browser.cjs, scripts/check_profiles_app_browser.cjs, scripts/check_loan_deletion_browser.cjs, scripts/check_report_period_pdf_browser.cjs, scripts/check_report_mobile_browser.cjs, scripts/check_ib_print_browser.cjs. Følg workflowets Playwright-setup og miljøvariabler; WebKit og Chromium hvor angivet. Pakkeprøver: `python scripts/test_build_release.py` og `python scripts/check_release_smoke.py`.

**Verificeret historisk CI:** GitHub Actions på baseline rapporterede completed/success for [Checks](https://github.com/Bib007/LTM-Local-Territory-Manager/actions/runs/48780664427), Platformskontrol (48780664378), Native desktop installers (preview) (48780664416) og HA beta release (48780664348). Checks omfatter Python 3.9/3.12/3.13, JavaScript, browser-, sikkerheds-, HA-status- og pakkekontroller. Push-trigger i check.yml omfatter main/develop, ikke feature/ltm2-* eller develop-2.0.0; PR og manuel/reusable kørsel findes. Ny grøn feature-push kan ikke forudsættes. **A01 har kun udført statisk kilde-/sti-/symbolkontrol og opslag af eksisterende CI; ingen tests er kørt på ny, ingen release er startet.** Grøn historisk CI beviser ikke portalens endnu ikke implementerede egenskaber.

## 7. Anbefalinger til 02–06

| ID | Afgrænset anbefaling |
| --- | --- |
| 02 | Frys brugerrejser og acceptkriterier for papir/digitalt flow, ledige kort, direkte aflevering med complete som default, retain, egen kortvisning, S-12, IB-slettegodkendelse, grupper og invitationer. Afgræns første HAOS-leverance. |
| 03 | Dataflow og trusselsmodel: kontobinding, objektscope, gruppescope, dataminimering, logs/cache, backup, tilbagekaldelse, eksterne proxyer og godkendelser. Brug syntetiske data. |
| 04 | Fastlæg separat service/DB, Desktop-adapter, autoritet pr. kort og felt, offline reservation, fail-closed og restore-afstemning. Ingen direkte Desktop-DB-adgang. |
| 05 | Versionér API/events, stabil eventidentitet, persistente revisioner, claim/release, loan-ID-mapping, complete/retain, slettegodkendelse, replay, konflikt og kvittering. Definér tilladte statusovergange og samtidige papir/digitale afvisninger. |
| 06 | Opret afgrænset portalstruktur, fiktive fixtures, separat CI-smoke og eksisterende Desktop-regression; verificér ingen utilsigtet portalpakning i nuværende build. |

Ingen forslag udgør en godkendt fælles kontrakt. A01 ændrer kun dette notat. Koordinatoren gennemgår og integrerer samt opdaterer fremdriftsplanen.
