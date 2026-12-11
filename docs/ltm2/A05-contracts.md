# A05 – Version 1 API- og hændelseskontrakt

**Status:** kontraktdesign til koordinatorreview; ingen implementering, sikkerhedsgodkendelse eller realdata. **Baseline:** `develop-2.0.0` ved `bb7044c2a4c53e109742db56fec2b00b0691f9a6`. Kun syntetiske eksempler. **Normative maskinlæsbare filer:** `shared/contracts/v1/messages.schema.json`, `events.schema.json`, `examples.json` (JSON Schema Draft 2020-12). Dette dokument er den normative domæne-/endpoint-/overgangsdel, som supplerer strukturskemaerne; schemas alene beviser ikke race-, auth- eller kryptografiegenskaber.

## 1. Versions- og identitetsregler

- `contract_version = "1.0.0"` på hver besked; v1 accepterer **kun præcis 1.0.0**. Ingen automatisk minor-versionforhandling eller implicit fallback. `UNSUPPORTED_VERSION` før behandling. Fremtidige additive ændringer kræver ny aftalt schema-version og tests; breaking ændring kræver v2. Ukendt felt afvises (`additionalProperties:false`); ikke ignoreret.
- Alle ID'er er UUID-strenge i kanonisk lowercase form, genereret med CSPRNG; de er opake og må aldrig være kortnummer, mail, navn eller adresse. `installation_id` = varig D-installation, `peer_id` = parret P-installation (omvendt i P→D); `security_epoch_id` = varig sikkerheds-/parringsepoke, ikke boot-ID. `card_id`, `publisher_id`, `account_id`, `loan_id`, `address_id`, `ib_id`, `group_id`, `case_id`, `handover_id`, `credential_id` har særskilte namespaces. Genudlevering fysisk får **nyt loan_id**, retain bevarer samme loan_id. `operation_id` = logisk operation, `request_id` = stabil logisk anmodning og resultatkorrelation, `event_id` = stabil outbox-hændelse. Genforsøg genbruger alle tre identiteter, hvor relevante.
- `generation` er D-udstedt, monotont voksende **per card_id**, starter ved 1; ikke tidslease. P gemmer accepteret high-water og permanent tombstone pr. (installation, epoch, card, generation). D må ikke udstede ny generation før forrige sikkert er afsluttet. Epoch-rotation må ikke genbruge generation eller slette tombstones. `card_revision`, `loan_revision`, `cycle_revision`, `auth_revision`, `address_revision`, `case_revision` er persistente, strengt voksende positive heltal inden for objekt/epoch; forventede revisioner sammenlignes atomisk med aktuelle. En retain øger cycle_revision, ikke loan_id; enhver fysisk return/genudlevering invalidérer gamle forventede revisioner.
- `stream_id` er varigt ID pr. afsender/peer/epoch/retning; `stream_sequence` er sammenhængende 1-baseret stigende eventsekvens; `ack.contiguous_sequence` og `committed_watermark` er 0-baserede indtil første commit. ACK omfatter kun **holdbart** committet sammenhængende præfiks; `from_sequence` og `to_sequence` skal matche den faktiske sorterede eventliste, uden hul eller dublet. Ingen cursor-spring ved fejl. Separate D→P og P→D strømme og separate vandmærker for generationens closing events.
- `occurred_at` er RFC3339 UTC med `Z`, kun audit; `cycle_date`, `completion_date`, `ib_date`, `new_date` er ISO kalenderdato `YYYY-MM-DD` i D-konfigureret lokal tjenestedagszone (første pilot: `Europe/Copenhagen`). Valider kalenderdato mod autoritativ serverdato, cyklusstart og tidligere completion, ikke browserur; fremtidige datoer afvises. Friskhed bruger verificeret D-bevis og betroet monotont forløb, aldrig event-timestamp som ejerbevis. Maks. 60 s skew er syntetisk testparameter.
- `payload_sha256` = lowercase hex SHA-256 over kanoniseret **fuld** payload efter RFC 8785 JCS UTF-8, eksklusive transport-signatur/envelope. Samme request/event ID + samme hash returnerer journalført resultat; samme ID + anden hash giver `IDEMPOTENCY_CONFLICT` uden mutation. Hash er integritets-/dedup-nøgle, **ikke** autentifikation; mTLS/JOSE/signatur og session valideres separat. Audit journalfører minimal metadata, ikke følsom payload.
- Schemaernes event-`payload` valideres **yderligere** ved opslag af `event_type` i `events.schema.json`; type, påkrævede felter, enum, `additionalProperties:false`. Den generiske transport-wrapper er ikke tilladelse til generisk mutation. Conditional: `digital.return.complete=true` kræver `completion_id` og `completion_date`; `complete=false` forbyder begge. `physical.retain.result.status=committed` kræver `reason_code=none` og committed revisions + completion ID; `rejected` kræver en ikke-`none` reason og forbyder committed felter. `ib.case.result` med oprettet IB kræver `ib_id`. Disse cross-field regler er normative og er udtrykt med betingede `if/then/else` i `events.schema.json`; de skal også håndhæves ved implementering.
- Fælles response `status=committed|pending|rejected`; `committed` kræver `committed_at` og `result`, `rejected` kræver `error`; `pending` er holdbar ventetilstand, ikke succes. HTTP: 200 committed/read, 202 pending, 400 INVALID_SCHEMA, 401 AUTH_REQUIRED, 403 FORBIDDEN/IB_DISABLED/PHYSICAL_RETURN_FORBIDDEN, 404 generisk for ikke-synligt objekt, 409 STALE_REVISION/CONFLICT/IDEMPOTENCY_CONFLICT/GENERATION_FENCED, 410 EXPIRED, 422 invalid domain date, 423 QUARANTINED, 426 UNSUPPORTED_VERSION, 429 RATE_LIMITED, 503 UNAVAILABLE. `error.message` er generisk, ingen PII eller eksistens-orakel; `correlation_id` er opakt. `retryable` er eksplicit; 5xx/ukendt svar er **ukendt udfald**, kræver samme request-ID eller read-status, ikke ny operation.

## 2. State machine og transaktioner

Synlig status er en **afledt projektion**, ikke et frit skrivbart enum. `ownership_unresolved` dækker freeze-pending, grant-ack-ukendt, surrender/release-pending, restore og konflikt; konkret årsag og seneste bevis gemmes separat. `digital_return_pending` er P-committet lukket lån, endnu ikke D-afstemt. Under opbygning, arkiveret og slettet er D-ejede ikke-udleverbare terminal-/administrative statusser, der kræver eksplicit D-revalidering for genaktivering.

| Fra | Til | Autoritet | Atomisk forudsætning/effekt |
|---|---|---|---|
| `in_box` | `in_folder` | D | folder.set; D-owned only |
| `in_folder` | `in_box` | D | folder.set; no active loan |
| `in_box` | `physical_issued` | D | loan.issue; active loan unique |
| `in_folder` | `physical_issued` | D | loan.issue; active loan unique |
| `physical_issued` | `physical_issued` | D | loan.finish retain=true complete=true; cycle revision +1 |
| `physical_issued` | `in_box` | D | loan.finish retain=false; completion optional |
| `in_box` | `ownership_unresolved` | D | freeze new generation, persist outbox; no active loan |
| `in_folder` | `ownership_unresolved` | D | remove paper first, freeze new generation |
| `ownership_unresolved` | `digital_ready` | P | grant committed for exact generation; D remains frozen |
| `digital_ready` | `digital_issued` | P | claim unique, current auth/generation/revisions |
| `digital_issued` | `digital_issued` | P | retain complete=true; same loan new cycle |
| `digital_issued` | `digital_return_pending` | P | return complete true/false, close access immediately |
| `digital_ready` | `ownership_unresolved` | P | fence unused grant; tombstone |
| `digital_return_pending` | `ownership_unresolved` | P | events D-ACK, surrender tombstone, pending D release |
| `ownership_unresolved` | `in_box` | D | verified unused fence OR surrendered all events + closing watermark; O04 B |
| `in_box` | `under_construction` | D | planned; no active/reserved loan |
| `in_box` | `archived` | D | archive; no active/reserved loan |
| `in_box` | `deleted` | D | soft delete; no active/reserved loan |
| `under_construction` | `in_box` | D | explicit unplan + validation |
| `archived` | `in_box` | D | explicit restore + validation |
| `deleted` | `in_box` | D | explicit restore within policy + validation |

**Antal tilladte overgangsklasser:** 21. Alle andre overgange er afvist. Særligt afvis: physical→digital grant, digital grant→physical issue, pending→paper uden release, digital return→digital_ready automatisk, expired freshness→release, arkiv/planlagt/slettet→claim, physical return via browser. Uafklaret ejerskab er fail-closed. D's lokale Store-vagt beskytter **alle** skriveveje (import, batch, undo, historik, geo, restore, papir, S-13) under samme lås/TX som mutation; P bruger serialiseret SQLite write-TX og unik aktiv loan pr. kort. Ingen HTTP eller mail inde i TX.

**Freeze/grant:** D atomisk verificerer D-ejet, ledigt, korrekt papirplacering, kortrevision og fysisk lånefravær; gemmer freeze, ny generation og outbox i samme Store-TX. P accepterer kun korrekt parret epoke, højere ikke-tombstonet generation og matchende card revision; journalfører inbox+grant+projektion før ACK. Hvis grant-ACK tabes, er D stadig frosset, P kan allerede være autoritativ. `fence` af ubrugt grant (også før forsinket grant) journalføres som tombstone; hvis claim allerede har vundet, kræves normal revoke/return/surrender.

**Claim/retain/return:** P claim sammenligner generation, grant, friskhed, kortrevision, objekt-/felt-/kontoautorisation og ingen aktiv loan; én TX skriver loan + event + outbox. Retain bruger samme loan_id, fuldfører én cyklus og flytter cyklusstart; return afslutter loan og kan valgfrit oprette præcis én completion. Browserens returstandard er `complete=true`, eksplicit `false` opretter ingen completion. Return lukker adgang **straks ved P-commit**, men frigiver ikke generation. D importerer events idempotent til eksisterende `loan.issue`/ `loan.finish`/ `create_completion`-semantik og S-13; ingen parallel rapportmotor, ingen dobbeltallokering. P er autoritativ for aktiv digital cyklus indtil sikker afstemning.

**Surrender/release (O04 B):** D committer alle digitale låne-/completion-/IB-indberetningsgrundlag i sekvens og ACK'er closing watermark W. P verificerer ingen aktive lån/claims/retains og W ACK'et; atomisk permanent tombstone+surrender. D kontrollerer eksakt generation, peer, epoch, tombstonebevis, sammenhængende W og ingen aktiv D-loan; atomisk release til `in_box` og kvittering. P må aldrig genåbne generationen, heller ikke ved tabt release-ACK. Ny digital udlevering kræver nyt D freeze og **højere generation**. Ventende adminafgørelse af IB må ikke blokere brugerens return; nødvendigt indberetningsgrundlag skal være committet før release.

**Crash, tabte ACK og restore:** Outbox/inbox/event-ID, generationer, tombstones, conflict-journal og D-vagt er persistente. Crash før commit → ingen kvittering eller event; crash efter commit → samme ID genafspilles uden dublet. Manglende sekvens eller ukendt version → konfliktjournal og blokeret kort, ikke skip. Restore af gammel D/P eller begge kræver uafhængigt nyere guard-bevis, karantæne, fysisk/administrativ fencing og ny epoke efter afstemning; **ikke** automatisk frigivelse på timer, re-pairing eller backuprestore. Legacy D uden vagt må ikke åbne portalaktiveret kartotek. D's SQLite ATTACH-transaktion skal være atomisk på samme lokale filesystem med rollback-journal, ikke separat dual-write.

## 3. Fysisk lån online (O05)

Egen aktuelle fysiske låner med aktiv konto får særskilt minimeret låneprojektion: `card_id, loan_id, publisher_id, account_id, card_revision, loan_revision, cycle_revision, auth_revision, issued_date, status` samt godkendte egne kort-/S-12-felter. D er **eneste** autoritative skriver for fysisk lån; projektionen er aldrig digital grant. Browser `POST /v1/loans/{loan_id}/physical-retain` sender `physical.retain.request`-payload med stabilt `request_id`, JCS-hash, aktør, forventet card/loan/cycle/auth-revision og dato. P checker aktuelt scope, gemmer request+outbox i samme TX og svarer **202 pending**. D poller via mTLS, deduplikerer på (epoch, request_id, hash), genvaliderer **under samme Store-TX som fysisk loan.finish**: aktivt D-ejet fysisk lån, eksakt loan_id og lånerbinding, uændret card/loan/cycle-revision, autorisation/revokation, dato og historik. Accept = eksisterende `loan.finish retain=true complete=true`, præcis én completion, samme loan_id og ny cyklus; journalfør `physical.retain.result committed` atomisk med mutation. Afvisning journalføres holdbart med specifik intern reason og generisk klientfejl, **ingen** completion. P viser først succes efter D's committed-resultat er modtaget, committet og scope revalideret. Tabt ACK → retry samme ID/hash, samme resultat; ny payload med gammelt ID → konflikt. Ny fysisk udlevering har nyt loan_id og kan aldrig matches af gammel anmodning.

Fysisk aflevering, online retain, genudlevering og korrigeret fysisk lån konkurrerer om samme D-lås/TX. Return vinder → retain afvises `loan_closed`; retain vinder → fysisk return må genvalidere ny revision. Distinkte anmodninger på samme forventede revision kan højst én gang skabe completion. P kan vise holdbart pending under D-/netnedbrud, aldrig falsk succes. Hvis bruger vælger digital Aflever for fysisk lån: **“Kortet er udleveret fysisk, aflever det fysiske kort til distriktstjeneren”**. Server afviser `PHYSICAL_RETURN_FORBIDDEN` før domænemutation; **ingen completion, aflevering, køanmodning eller journalført domænehændelse**, også ved manipuleret `complete=true`.

## 4. Autorisation, konti og felter (O01/O02/B02)

| Rolle | Ledige digitale kort | Eget aktivt digitalt/fysisk kort, S-12 | Egen gruppes person-/kortstatus | Samlet menighedsstatistik | Handlinger |
|---|---|---|---|---|---|
| Forkynder | Minimal projektion | Ja, efter loan+revision+freshness | Nej | Almindelige aggregater | Eget claim, digital retain/return, fysisk retain-request; IB kun separat G02 |
| Gruppeassistent | Minimal projektion | Ja som forkynder | Ja, egen gruppe, inkl. papirbrugere | Almindelige aggregater | Samme egne lånehandlinger; forslag i egen gruppe |
| Gruppetjener | Minimal projektion | Ja som forkynder | **Samme som assistent** | Almindelige aggregater | **Samme som assistent**, ingen delegation |
| Administrator | Minimal projektion | Kun eget aktive lån; øvrige data administreres i D | Ingen generel mobil-superbruger | Almindelige aggregater | D-styret invitation/revoke, godkendelser og opsætning; ingen bypass af eget-loan-krav |

Feltallowlists: **ledig** `card_id, number, name, area, boundary_simplified, visit_count, last_completed_date, ib_count` (kun IB-gate og aggregationskontrol; ingen adresser, S-12, vejlinjer, tidligere låner); **egen aktiv** samme + tilladte adresser/vejlinjer/S-12, `issued_date, cycle_start, elapsed_days, loan_type, pending_status`; **egen gruppe** `publisher_id, display_name, group_id, card_id, card_number, loan_type, issued_date, age_days, overdue_boolean` for relevante medlemmer, uden detaljerede fremmede kort/S-12/IB; **menighed** kun samme almindelige samlede KPI'er som D-forsiden, uden personhenførbare andre-gruppefiltre, småcelle-/komplement-/differensudtræk eller råhistorik. Gamle-kort-tærskel fra versioneret D-konfiguration, ikke P-hardcode. En ikke-tilknyttet gruppe/forældet snapshot giver generisk deny. Alle kald, fejl, batch, kortlag, PDF/print, filer, billeder og aggregerede felter håndhæver serverbaseret objekt-, felt-, gruppe-, revision-, flag- og friskhedskontrol; ingen client-side sikkerhedsgrænse. Ingen ny adgang til IB via fysisk kortvisning.

D opretter kontoønske via forkynderlisten, binder stabil `publisher_id` til `account_id`, verificerer mail/invitation og sender minimal konto-/rolle-/gruppeprojektion. P ejer credential, WebAuthn challenge, passkey/public key, session og lokal deny; D ejer rolle/gruppetildeling og deaktiveringsønske. Invitation og adminverificeret recovery bruger kortlivet, engangs mailkode med rate-limit og verifier, **alene** til bootstrap. Recovery-session er særskilt `recovery_only`: ingen `/me`-detaljer, kort, grupper, IB, filer, mutation eller almindelig session. Ny passkey kræves før følsom adgang. Passkey-login verificerer origin, RP-ID, challenge, sign counter/credential binding og session. Server session-ID roteres, kan tilbagekaldes, har CSRF/origin- og browser-crypto-binding; lokalt deny har forrang. Gruppeskift og disable øger auth_revision, invaliderer gamle projektioner, grants og sessioner ved P-commit; offline D-revoke er afventende indtil P modtager eller freshness udløber. Re-enable kræver nyere eksplicit adminhandling, ikke stale snapshot. Syntetiske session-/OTP-værdier er i A04 §6, ikke godkendte driftstal.

## 5. IB-kontrakter (O03, G02, opgaver 65/66/68/71)

IB er **server-side default off** for samtlige dataflows, sync, kortlag, bagside/S-12, print, eksport, filer, statistik og log. G02 og organisatorisk tilladelse kræves før realdata. Ingen implicit IB-adgang for gruppeansvarlige, administratorens browser eller egne fysiske kort; denne v1 IB-skriveflade er **kun egne aktive digitale lån**. Adresse fra eget versionerede korts validerede `address_id`-liste → `ib.address.report`; P kontrollerer scope, adresseversion og dato, D genvaliderer medlemskab, adresseversion, dublet, fremtidig dato og aktuel case-revision før endeligt commit. Gyldig adresse **auto-godkendes** uden manuel afgørelse og vises i D som **ny registrering**; ved sync-afventning vises ikke falsk permanent succes. Fri note → `ib.note.request` og `pending_admin`; sletning → `ib.delete.request`, kræver admin; datoredigering → `ib.date.request`, valideres og kan kræve administrativ afgørelse efter D-regler. Sagsstatus `pending_admin|approved|rejected|conflict|new_in_desktop`; hver afgørelse øger case_revision og journalføres, D ejer IB-kartotek og afgørelser. Ingen direkte P-sletning/merge. Konflikt på ændret IB/adresse/loan/version → afvis og konfliktjournal, ikke last-write-wins. Efter digital return kan indsendt sag afgøres uden at genåbne kortadgang; browser får ikke ny IB-detaljeadgang. Return/surrender afventer nødvendigt indberetningsgrundlag, **ikke** adminbeslutningen.

## 6. Endpointkatalog (browser og lokal sync)

Ingen generisk `/api/mutate`, direkte Desktop-DB, vilkårlige HTTP verbs eller klientvalgte roller. Browser- og mTLS-listener har **forskellige** allowlists. Alle POST kræver `request_id`, `operation_id`, `idempotency_key`, JCS-hash, forventet relevant revision og serverkontrolleret actor/session; GET har no-store og serverauth. Path-ID er lookup, aldrig autorisation. Sync er D-initieret over lokal mTLS, ikke eksponeret via tunnel.

| Metode | Endpoint | Autorisation | Effekt / projektion |
|---|---|---|---|
| POST | `/v1/auth/invitations/verify` | recovery-only | verify invitation/OTP; one-use, rate-limited; never domain data |
| POST | `/v1/auth/passkeys/options` | recovery-only or signed-in | challenge, bound origin/RP/epoch |
| POST | `/v1/auth/passkeys/complete` | recovery-only or signed-in | verify attestation/assertion; activate normal session only after credential binding |
| POST | `/v1/auth/sessions/close` | signed-in | revoke session and client binding |
| GET | `/v1/me` | signed-in | minimal account, role, group and auth revision |
| GET | `/v1/cards/available` | signed-in | digital grant only; boundary, name, number, area, visits and allowed aggregate IB count |
| GET | `/v1/cards/mine` | signed-in | own digital/physical active loans, loan type and status |
| GET | `/v1/cards/{card_id}` | own-current-loan | full allowed card and S-12; no unassigned address leakage |
| GET | `/v1/cards/{card_id}/s12` | own-current-loan | server-filtered no-store protected asset; IB gate applies |
| POST | `/v1/cards/{card_id}/claim` | publisher | expected generation/card revision, idempotency key; P atomic claim |
| POST | `/v1/loans/{loan_id}/retain` | own-active-digital | expected loan/cycle revision, completion date; P atomic retain |
| POST | `/v1/loans/{loan_id}/return` | own-active-digital | complete default true; P closes; physical type always PHYSICAL_RETURN_FORBIDDEN |
| POST | `/v1/loans/{loan_id}/physical-retain` | own-active-physical | P durable request, pending until D authoritative result |
| GET | `/v1/requests/{request_id}` | original actor and current scope | pending/committed/rejected; no stale success |
| GET | `/v1/groups/mine` | group assistant/overseer | own-group publisher/card minimal status only |
| POST | `/v1/groups/mine/proposals` | group assistant/overseer | own-group proposal; no mutation on another's behalf |
| GET | `/v1/statistics/congregation` | signed-in | same approved overall dashboard aggregates; no other-group person filters |
| POST | `/v1/ib/address-reports` | own-active-digital and IB enabled | validated address from own versioned card list; auto-approve after D revalidation |
| POST | `/v1/ib/note-requests` | own-active-digital and IB enabled | admin review required |
| POST | `/v1/ib/delete-requests` | own-active-digital and IB enabled | admin approval required |
| POST | `/v1/ib/date-requests` | own-active-digital and IB enabled | date/revision/dublet validation |
| GET | `/v1/ib/cases/{case_id}` | own authorized case and IB enabled | case status only; no access after loan return unless explicit case-status scope |
| POST | `/v1/sync/hello` | D mTLS peer only | peer/epoch/version/guard negotiation, no browser access |
| POST | `/v1/sync/exchange` | D mTLS peer only | bidirectional bounded batches, durable ACKs, no cursor skip |
| POST | `/v1/sync/ack` | D mTLS peer only | contiguous durable commit watermark |
| GET | `/v1/sync/status` | D mTLS peer only | conflicts, fences, watermarks and recovery status |
| POST | `/v1/sync/reconcile` | D mTLS peer only | explicit authorized proof-based recovery; no auto release |

**Antal endpoints:** 27. WebAuthn-options og challenge er stateful og rate-limited; pre-auth requests har begrænset bootstrap-envelope, ikke fuld domæne-request. D-admin handlinger (freeze, papir, rolle, IB-afgørelse) udføres i eksisterende D-domæneadapter med specifikke interne kommandoer og events, **ikke** via browser-API. `/v1/sync/reconcile` er ikke en generisk repair-mutation: kræver eksplicit dokumenteret proof/guard, manuel admin-autorisation og revisionskontrol; ellers `QUARANTINED`.

## 7. Eventkatalog og mapping

`events.schema.json` har **21 entydige typer**, alle med specifik payload og afvisning af ukendte felter. D→P: `reservation.freeze/grant/fence/release`, `authorization.snapshot/revoke`, `account.invite/disable`, `physical.retain.result`, `ib.case.result`. P→D: `reservation.surrender`, `digital.claim/retain/return`, `physical.retain.request`, `ib.address.report/note.request/delete.request/date.request`, `group.proposal`. `digital.revoke` er D→P-kommando om at P skal håndhæve og kvittere; det er ikke D's direkte ændring af P-lån. `reservation.freeze` er D-intern audit/outbox-hændelse, P må ikke anse den alene for grant. `reservation.release` er D's autoritative box-commit-resultat og P-ack-oprydning, ikke ny P-claimret.

**Mapping:** `digital.claim` → D-loan.issue-projektion med stabil ekstern loan_id; `digital.retain` → D-loan.finish retain=true complete=true + én completion og ny cycle_start; `digital.return complete=true` → D-loan.finish retain=false complete=true + én completion; `complete=false` → loan.finish retain=false complete=false uden completion. `physical.retain.request` → **kun D** atomisk loan.finish retain=true complete=true ved valid revision; `physical.retain.result` → P-status, ikke ny completion. Eventmapping og S-13 får stabile import-ID'er, unik mapping pr. (epoch,event_id,loan_id,cycle_revision) og D-history-token/revisionsvagt. `ib.address.report` opretter efter D-validering én ny registrering, `ib.note.request` er sag, ikke automatisk IB. S-13 tjenesteår forbliver 1. september–31. august beregnet af eksisterende D-rapportmotor. `group.proposal` ændrer intet D-kartotek uden separat godkendt D-flow.

## 8. Sync, batch og fejlsemantik

D initierer `hello → exchange → ack` over lokalt mTLS med fast parret peer-cert/fingerprint, installation/epoch/contract/guard. Hver afsender har egen stream og journal; P kan ikke ringe ind i D. Max. 100 events pr. batch i schema; 1..100 og sammenhængende seq skal valideres **før** apply. Inbound dedup journal og domæneændring committes i samme D Store-TX eller P SQLite-TX; ACK kun efter commit. Ved tabt ACK returneres samme durable result, ikke en ny hændelse. En sekvens-gap, forkert hash, gammel generation, auth-revision, forkert peer, ukendt event, version eller ID med ændret payload → konfliktjournal, stop berørt strøm/objekt, ingen watermark-fremrykning. Et konfliktobjekt frigives aldrig via TTL. Backpressure/disk fuld → fail-closed for nye risikofyldte mutationer; papir på sikkert D-ejede kort fortsætter. Fysisk retain-request journalføres holdbart i P, D's afvisning/accept er en separat result-event med reference til originalt request_id/hash. Return-/retain-events fra P er allerede autoritative P-commits, men D's historie/S-13 er foreløbig indtil D-ACK.

**Restore:** parret epoch, guard high-water, generation og tombstones skal bevares uafhængigt af genoprettet snapshot; ved tvivl karantæne og dokumenteret manuel afstemning/fencing, ikke automatisk replay eller release. Første HAOS-pilot forventer både D og P døgnet rundt som separate services. **O06 er udskudt til efter A61**: 24 h beskyttet friskhed, 30 s poll, 60 s online revoke og 60 s skew er kun konfigurerbare syntetiske testparametre. D's sikkerhedsrelevante auth-snapshot udstedes og kvitteres med version/epoch og udløb; P-session kan aldrig forlænge det. Offline browser kan ikke skabe autoritative events uden P.

## 9. Ekstra krypteret browsertransport – syntetisk POC-kandidat

`joseEnvelope` i `messages.schema.json` er **transportcontainer**, ikke en gennemtestet sikker protokol. A61 afprøver standardbiblioteker og JOSE: JWS ES256 signeret **før** JWE ECDH-ES/P-256 + A256GCM; signerings- og krypteringsnøgler adskilles. En konkret POC protected signed payload skal indeholde `profile=jose-poc-v1`, `contract_version`, `installation_id`, `security_epoch_id`, `sender_id`, `recipient_id`, `direction=browser_to_portal|portal_to_browser`, `session_id` (eller bootstrap challenge), `request_id`, `operation_id`, `endpoint`, `key_id`, `issued_at`, `expires_at`, `nonce_id`, `payload_sha256` og `payload`; alle felter signeres og krypteres. Kun faste `alg`/`enc`-allowlists, ingen `none`, kompression, `jku`/ekstern JWK-URL eller ukrypteret fallback. JWE's ydre header indeholder kun nødvendige alg/enc/kid og ufølsom version; **ingen** konto/kort/rolle/IB-ID. Replayjournal binder session+nonce+request+hash, atomisk engangsforbrug og idempotent retry efter commit; forkert retning/epoch/key/session/freshness/tag/signatur → generisk afvisning uden kryptoorakel. Klientnøgler skal bindes til verificeret WebAuthn-session, P-nøgle autentificeres uafhængigt af tunnel; før login kræves sikker bootstrap, ellers ingen følsom transport. Key rotation kræver overlap uden downgrade og revokation.

**Uafklaret sikkerhedsrisiko:** En aktiv proxy kan levere ændret HTML/JS og omgå klientens kryptering. JOSE alene beviser **ikke** beskyttelse mod aktiv proxy. A61 skal verificere trusselsmodel, key bootstrap, signatur-/krypteringsinteroperabilitet, mobil WebAuthn, log/cache/metadata og eventuel uafhængig klientintegritet. Ingen sikkerhedsgodkendelse eller reel drift her.

## 10. Scenarie- og trusselssporbarhed

A04 C01–C36 gennemgået som **statisk kontraktgennemgang**, ikke runtime-/modelcheck-resultat:

| Scenarier | Kontraktregel / forventet udfald |
|---|---|
| C01–C04 | paper independent, freeze race, pre/post-commit crash → in_box/physical_issued/ownership_unresolved; no grant before D freeze |
| C05–C08 | lost grant ACK, simultaneous claim, fence before grant, fence/claim race → digital_ready/digital_issued or fenced; one winner |
| C09–C13 | retain/return race, P restart, lost D event ACK, surrender/release ACK → same loan per retain; at most one completion; box only after verified release |
| C14–C19 | sequence gap, stale auth, restart/clock, P/D restore and clone → quarantine, deny, no TTL release; independent guard needed |
| C20–C24 | IB off, active proxy, outage/full disk, O04 box, incompatible legacy → deny, no leaked projection, guarded compatibility |
| C25–C28 | physical return vs retain, stale borrower/revision, reissue → D atomic loan revision and distinct loan ID; old request rejected |
| C29–C32 | physical offline pending, lost result ACK, replay and physical return → durable pending/dedup; physical return no mutation |
| C33–C36 | group scopes, IB modes, recovery without passkey, HAOS outage → field deny, G02, no recovery data, synthetic freshness |

A03 R01–R23 og S01–S08:

| Risici | Kontroller | Kontraktdækning |
|---|---|---|
| R01,R02,R14,R22 | S01,S08 | role/object/field auth, group aggregate, own physical loan |
| R03,R04 | S02 | passkey bootstrap, recovery-only session, revoke |
| R05,R06,R07,R08 | S03 | no-store/no-cache, local assets, JOSE POC, active proxy residual |
| R09,R10,R20 | S04 | D/P transaction ownership, durable event mapping and physical dedup |
| R11,R12 | S05 | freshness, generations, restore quarantine |
| R13,R15,R21,R23 | S07 | durability, guard, backups, queue limits and HAOS recovery |
| R16,R17 | S06 | external gates and IB flag default off |
| R18,R19 | S08 | mail/push metadata, retention and audit |

**Modelafgrænsning:** ovenstående overgangstabel og scenarieanalyse er en endelig, kvalitativ state-machine-review af 10 statusser og 21 overgangsklasser. Den reproducerer A04's digitale freeze/grant/surrender/release-invariants og udvider med fysisk retain-konflikt. Der er **ikke** kørt en formel state-space explorer, interleaving-/crash-modelchecker, SQLite-integrationsprøve eller sikkerhedstest. Cross-service atomicitet og ekstern guard kan ikke bevises alene ved skemaer.

## 11. Historisk forrang og handoff

A01 er faktisk Desktop-inventar; A02/A03 bevares historisk, men A04's koordinatorrevision og ejerbeslutninger har forrang ved konflikt. **O01** ens egen-gruppe-læse-/forslagsrettigheder, **O02** egen-gruppefelter og samlet menighedsstatistik med D-gamle-kort-tærskel, **O03** auto-valideret IB-adresse/ny D-registrering og manuel note/sletning, **O04 B** kasse efter afstemning, **O05** egne fysiske kort online og D-autoriseret retain-anmodning, **B02 A** recovery-only mailkode og ny passkey er indarbejdet. Dette ændrer A02 M04/M06/M07/M08/M09/M10/M12–M14 og A03 R01/R02/R03/R04/R08/R09/R10/R11/R12/R14/R17/R20/R22 samt S01–S08 **i fremtidig implementering**, ikke ved omskrivning af tidligere noter. Ingen ny ejerbeslutning træffes.

**Åbne gates:** O06 efter A61; O07/G03 EU-overførsel, aktiv proxy, tunnel/crypto-review; O08/G01/G05/G06 driftsansvar, backup, fysisk fencing, retention, organisatorisk/GDPR-godkendelse og pilot/release; særskilt IB G02 og login G04. Ingen realdata før relevante godkendelser. Papirflow uden portal forbliver funktionsdygtigt. A06 kan oprette `portal/` struktur, syntetiske fixtures og CI mod de præcise v1 paths. Efterfølgende opgaver 09/12–15 implementerer konti, 18–25/66 sync+Store-vagt, 65/68/71 IB, 49–54/61 sikkerhed/restore og 57–60 pilot/release. Implementering må ikke vælge en svagere auth-/ejerskabsmodel eller ændre v1-kontrakt stiltiende.

**Verifikationsgrænse:** syntaks, lokale JSON Schema-referencer, positive/negative fixtures og de tre betingede payloadregler er genstand for målrettet statisk validering. Der er ikke kørt et tredjeparts JSON Schema-valideringsbibliotek eller applikations-/sikkerhedstest. Kontrakt-review og tilstandsoversigt er ikke et formelt bevis. Ingen Drive-, app-, workflow- eller releaseændringer.
