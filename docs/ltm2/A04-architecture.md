# A04 – Arkitektur, datakilder og eksklusivt ejerskab

**Grundlag:** develop-2.0.0, `732b5f2533dc34ca27f28722ea771f003c7bd6e9`; A01–A03 integreret. Dato: 11.12.2026. Lokal HAOS-pilot; syntetiske data. Læs [A01](A01-inventory.md), [A02](A02-mvp.md) og [A03](A03-threat-model.md) sammen med dette notat. AGENTS.md samt opgave 04, B01–B08, O01–O05 og B02-opfølgningen i den reviderede udviklingsplan/koncept er gennemgået. Planen viser 3/72 godkendte opgaver. **Koordinatorrevision 11.12.2026:** Ejerbeslutninger O01 A, O02 A, O03 automatisk valideret adresse/administrativ note- og slettebehandling, O04 B, O05 egne fysisk lånte kort online med gennemgå/behold, og B02-opfølgning A er verificeret i den opdaterede Drive-tabel. O06 er udskudt til efter A61; 24 timer er alene konfigurerbar syntetisk testparameter. O07/O08 og alle relevante eksterne driftsgates forbliver åbne. Ingen private dokumentlinks eller installationstal/hemmeligheder i repo.

Dette notat fastlægger tekniske principper og valgte komponenter til A05/A06. Navne på tilstande, meddelelser og intervaller nedenfor er konceptuelle, ikke wire-format, kontraktfiler eller implementeret sikkerhed. Ingen hosting, kode, migration eller testmiljø oprettes i A04.

## 1. Komponenter og deployment

```text
 LOKALT ADMINISTRATIONSNET                         HAOS (selvstændig host)
 ┌──────────────────────────────────┐             ┌────────────────────────────────────┐
 │ distrikt/ eksisterende Desktop   │  T2 mTLS    │ portal/                            │
 │ lokal UI + autoriseret adapter   │────────────>│ separat sync-listener (kun lokalt) │
 │ domæneregler + reservation       │<────────────│ sync, durable inbox/outbox          │
 │        │ T1                     │ D initierer  │               │                   │
 │ Store + lokale modul-DB'er       │ alle kald    │ autorisation + domæne + SQLite T3 │
 │ historik, S-13, kartotek         │             │               │                   │
 └──────────────────────────────────┘             │ separat browser-listener + assets │
             │                                     │     │ T4 valideret HTTPS         │
             │ T8 separat backup                    │ cloudflared (isoleret connector)  │
             v                                     └─────┬─────────────┬───────────────┘
  krypteret backup (nøgler adskilt)                        │ tunnel      ├─T6 godkendt mail
             ^                                            │ udgående    └─T7 valgfri push
             └──────────────────────── T8 ────────────────┘
                                                  Cloudflare edge (TLS afsluttes)
                                                          │ T5 HTTPS + ekstra
                                                          │ autentificeret payload B↔P
                                                  mobil/PC browser + authenticator
```

D = Desktop (eller den eksisterende lokale LTM-server, hvis den er den ene udpegede kartoteksmaster); P = Portal; B = browser. Én aktiv D og én aktiv P pr. installation, ikke multi-master eller delt cloud. D initierer lokalt alle synkroniseringskald, både afsendelse og hentning af P-events. P skal aldrig forbinde til D-DB, D-API eller filshare. Offentlig browser-listener serverer kun portalens egne assets og browseroperationer; ingen sync-, parring-, backup-, HA-admin-, debug- eller databaseinterface via tunnel. Adskilt listener/bind/firewall og separate auth-domæner; ikke blot skjult URL. Lokal administration af P til bootstrap/nødstop/recovery har særskilt stærk autentifikation, ikke offentlige administrator-credentials. Ingen indgående hjemmeport, ingen ny betalt hosting, ingen fælles installationsdomæne for alle. B05 er POC-valg.

| Sti (planlagt, ikke oprettet) | Ansvar / grænse |
| --- | --- |
| distrikt/ | Eksisterende LTM, Store, lokalt kartotek/rapporter og papirflow; adapter, reservationsregister og holdbar sync i samme lokale domænetransaktion. Eksisterende lokale profiler er ikke portalkonti. |
| portal/ | Separat backend, frontend, repository/domæneregler, migrations og enheds-/service-tests. Kun egen DB. Domænelag uafhængigt af hosting og HTTP; ingen import af hele Desktop eller direkte Store-adgang. |
| shared/ | Små versionerede, sprogneutrale kontrakter (JSON Schema, eventsemantik, fælles syntetiske golden fixtures) fra A05. Ingen hemmeligheder, runtime-DB, netværkskonfiguration eller fælles mutationsmotor. Del kun rent validerings-/beregningskode efter behov. |
| ltm_portal/ | Selvstændig HAOS app-pakkedefinition og Docker-buildkontekst, persistent datamappe, supervision og konfiguration. Samme portalimage til lokale Docker-tests; build skal eksplicit inkludere portal/ og nødvendigt shared/ uden at kopiere repoets øvrige indhold. A06/43–48 afklarer konkret build-layout. |
| tests/integration/ | Syntetiske D/P fixtures, separat CI-smoke og senere API-/event-/concurrency-/restore-/browserprøver. Ingen rigtige kartoteker. |
| docs/ltm2/ | Beslutningsnotater; kan følge med eksisterende installationspakker (A01), derfor kun offentligt materiale. |

Én almindelig frontend og versionskompatibelt serviceinterface gør senere Cloud Sync mulig via en ny deployment-/storageadapter, men **ingen** Cloud Sync, multi-tenant, ekstra serverpakker eller generisk pluginarkitektur i første pilot. Separate instances og identiteter for Stable/Beta/portal/test. A06 verificerer de faktiske buildkontekster og eventuelle path-kollisioner før oprettelse.

## 2. Teknologivalg

| Lag | Valg til MVP og begrundelse | Fravalg / validering |
| --- | --- | --- |
| Runtime | Python 3.13 som mål for HAOS-container, samme sprog som D; understøttet Debian slim/Python-base, amd64/aarch64, reproducerbar versionslåst build. | Ingen runtime på Desktop ud over den nødvendige kompatible adapter; præcise image-tags, Python-kompatibilitet og wheels verificeres i A06/43–48. |
| HTTP/backend | FastAPI + Uvicorn, én worker pr. portalinstans, Pydantic til strengt validerede requestmodeller, almindeligt synkront service-/repositorylag; separate listener-/route-allowlists for browser og lokal mTLS-sync. | Ikke eksponere eksisterende D-server eller skrive egen offentlig HTTP-server. Ingen Django-admin, Redis, Celery, microservices, Kubernetes eller separat beskedbroker. En worker er driftssimpel, ikke selve låsen; DB-transaktioner håndhæver invariants. A06 må vælge let reverse proxy/sidecar for mTLS hvis listenerisolering kræver det. |
| Frontend | Semantisk HTML, CSS, ES-moduler/vanilla JS, lokale assets, WebAuthn og Web Crypto via validerede biblioteker. Genbrug demoens afprøvede UX og rene hjælpefunktioner efter review, ikke demoens adgangslogik. | Ingen SPA-framework, CDN-scripts, native app eller beskyttet offline-PWA. Lille buildtrin kun til at bundle/pinne sikkerhedsafhængigheder lokalt. |
| Portal-DB | En lokal SQLite-fil, Python sqlite3, fremmednøgler, UNIQUE/constraints, korte BEGIN IMMEDIATE skrive-transaktioner, busy timeout, rollback-journal DELETE + synchronous FULL (eller EXTRA hvor valideret), durable outbox/inbox i samme DB; lokale diske, ingen netværksfilshare. | Ikke PostgreSQL eller distribueret DB for pilotens 126/6/180 syntetiske belastning. Ingen antagelse om faktisk benchmark; mål. WAL kan vurderes for enkelt P-DB ved dokumenteret behov, ikke D's vedhæftede DB'er. |
| Migrationer | Nummererede SQL-migrationer med versionsjournal, checksum, eksplicit transaktion og schema-/kompatibilitetskontrol; stdlib sqlite3 frem for fuld ORM/Alembic ved begrænset schema. | Ingen automatisk destruktiv downgrade eller blanket create-if-not-exists over ukendt schema. A06 vælger præcist migrationsværktøj og tester fejl/rollback; D's eksisterende format ændres først i relevant opgave. |
| Sikkerhed | Python ssl/OpenSSL for TLS/mTLS; py_webauthn (pakken webauthn) til serververifikation; WebAuthn API eller lille lokalt bundlet browserhelper. JOSE JWE/JWS med joserfc (Python) og jose (browser) er første POC-kandidat til indholdskryptering, se §8. OS CSPRNG; age-format/værktøj til krypteret backup som kandidat. | Ingen egen kryptografisk primitive/KDF, JWT som uigenkaldelig selvautoriserende session, hjemmelavet password-/OTP-login eller crypto via CDN. Pakkeversioner låses efter interoperabilitets-, platform-, licens- og sårbarhedstjek; ingen påstand om sikkerhedsaudit. |
| Sync/job | Holdbare SQLite-journaler og lille D-initieret poll-/wake-loop; afgrænsede batches, ét aktivt skriveflow pr. installation. | Ikke WebSocket som nødvendig datakanal, ekstern kø, direkte synkron DB-replikering eller afhængighed af at D står tændt. |

Kontrolleret konkret i A01-baselinen på denne commit: Store.__init__/transaction i distrikt/app/store.py åbner en filbaseret main (settings), ATTACH'er moduler, journal_mode=DELETE, synchronous=FULL, RLock og BEGIN IMMEDIATE. Bevar multi-file atomaritet: reservation/event/inbox/outbox skal ligge inden for samme Store-transaktion og på samme pålidelige lokale filesystem. Ikke egen uafhængig sync-DB med efterfølgende dual-write; SQLite dokumenterer undtagelser ved main=:memory: og WAL på tværs af ATTACH [K1–K2]. D's eksisterende revision er cache/revisionstoken, ikke persistent eventcursor. Kontroller også uafhængig ændring af profil-JSON: ikke brug den som autoritativ portalrollejournal. Ingen ny D-kode ud over denne målrettede kildeverifikation læst.

## 3. Dataautoritet og ejerskab

Autoritet betyder retten til at ændre det pågældende felt/objekt, ikke hvor det kan læses. P er ikke en generel kopi af D. A03's feltallowlists og G02/G04 gælder alle projektioner. D har ingen ret til at overtage aktiv digital reservation ved manglende forbindelse.

| Domæne | Autoritativ skriver | P/D projektion og konfliktregel |
| --- | --- | --- |
| Kort, geografi, område, S-12 | D master, stabil kort-ID og version; D må ikke ændre reservationens medlemskab/identitet eller nødvendige kortdetaljer uden koordinering | P modtager minimal ledig/egen-kortprojektion for bekræftet digital reservation og godkendte egne fysisk udleverede kort (O05) med kort-/låneversion og scope. Fastfrys relevant digital kortversion; fysisk projektion følger D's version. Ændringer der påvirker tildeling, adresser eller print: invalider forældet projektion og afstem, ikke last-write-wins. |
| Forkyndere, grupper, roller, kontoønske/mail | D kartotek, eksplicit rolle-/gruppetildeling og tærskel for gamle kort; stabile ID'er | P serverhåndhæver nyeste anvendte autorisationssnapshot; gruppetjener og gruppeassistent har samme eksplicit tildelte egen-gruppe-læse-/forslagsrettigheder, inkl. nødvendige papirbrugerstatusser. Forslag til D, ingen automatisk oprettelse/opgradering eller handling på andres vegne. |
| Fysiske tildelinger | D alene, kun D-ejede kort; ingen digital reservation | P viser godkendt kort/S-12 og nødvendig lånestatus til egen aktuelle låner med portalkonto, ikke ledig digital pulje. P kan kun journalføre en revisionskontrolleret gennemgå/behold-anmodning; D afgør og committer gennemgang, P viser først gennemført efter D's commitresultat. Ingen digital return eller automatisk gennemgang via return. |
| Digital reservation | D udsteder eksklusiv generation; P modtager og anvender kun en autoritativ grant; P afleverer/fencer før D genvinder | Begge journalfører samme handover; D's lås holdes fra før grant til verificeret surrender. Revision, generation og installationsidentitet afgør; ingen tidsbaseret frigivelse. |
| Digitale tildelinger | P, kun aktiv generation og frisk autorisation | D importerer via lokal adapter som projektion/historik, ingen selvstændig D-udlevering. D kan sende revoke/kommando, først gennemført når P har håndhævet og kvitteret. |
| Gennemgang/aflevering/behold | D for papir, P for aktiv digital tildeling | P holdbar digital hændelse og ny lokal digital tilstand; D importerer præcis én gang via eksisterende loan-/completion-semantik. Fysisk online gennemgå/behold er derimod en holdbar anmodning til D, ikke en P-autoriseret domænehændelse; D genvaliderer og anvender eller afviser (§5). |
| IB, indberetning og afgørelse | D endeligt kartotek og manuelle godkendelser; P ejer ventende indberetninger på autoriseret aktiv tildeling under G02 | Adresse valgt fra eget korts validerede adresseliste auto-godkendes, journalføres og synkes til D, vises som ny registrering; D genvaliderer version, medlemskab og dublet før commit, uden manuel godkendelse ved gyldig adresse. Fri note kræver adminvalidering, sletning kræver godkendelse; ingen direkte sletning/merge eller tavs konflikt. Betinget IB-scope fra A02/A03 udvides ikke implicit af fysisk kortvisning; A05 fastlægger projektionen uden nye produktvalg. |
| Konti, passkeys, sessioner, adgang | D ønsket scope, status, invitation/revoke; P credentials, challenge, autentifikationssession, faktisk håndhævet status og lokalt deny/nødstop | P's lokale deny har forrang over ældre D-enable. Ny aktivering kræver nyere eksplicit adminbeslutning og genverifikation; D får minimal kontostatus/aktivitet, aldrig private nøgler/sessioner. Ingen P selvregistrering. |
| Historik/S-13/statistik | D samlet nødvendig historik, S-13, officielle rapporter og Desktop-indstilling for gamle kort; P foreløbige digitale events og egne operationelle aggregater | D rapport kan være ufuldstændig før sync. P viser egen gruppes relevante forkynder-/kortoplysninger og almindelig samlet menighedsstatistik som på LTM-forsiden, uden personhenførbare filtre på andre grupper, rangering eller råhistorik. Versioneret D-snapshot + endnu ikke anvendte autoritative digitale events med vandmærke; fysisk anmodning tæller først efter D-commit, ingen dobbeltoptælling. |
| Synkroniseringsstatus | Hver side ejer egen journal, commit/ack-watermark og observation af peer | Ikke én global timestamp som bevis. Afsender må vise afventende indtil dokumenteret modtagelse/commit; konflikt og genstart synlige. |

### Desktop-skriveveje omfattet af reservationsgrænsen (A01)

Implementér en fælles domænevagt i Store/adapteren **inde i samme låste transaktion som skrivningen**, ikke kun i Handler eller UI. D's egne profiler, importere, undo, batchjobs og recovery skal bruge samme vagt. For importerede autoritative P-events findes en snæver intern autorisationssti, bundet til præcis generation, eventidentitet, forventet revision og operation; aldrig generel bypass. A06 og 18–25/66 skal enumerere faktiske entrypoints ved målrettet kodegennemgang og regressionsprøver; følgende er samtlige kategorier identificeret af A01, ikke påstand om fuld call-graph-audit.

| Eksisterende skrivevej | Krav |
| --- | --- |
| Store._mutate / loan.issue (og initial/from_box, batch op til fem, alle lokale profiler) | Afvis alle ikke-D-ejede eller uafklarede kort atomisk; ingen delvis batchudlevering. |
| folder.set, folder.set_many | Kun D-ejet, ikke aktivt lån; afvis reserverede kort også ved automatisk mappeflow. |
| loan.finish (return/retain), completion.record, create_completion, dato-/lånekorrektion, påmindelser | P-aktive digitale lån ændres ikke direkte; admin-kommando/revoke til P, autoritativt event importeres med vagt. Fysisk online behold anvendes alene via D's eksisterende retain-semantik efter atomisk kontrol af aktivt fysisk lån, låner, revision og anmodnings-ID; fysisk retur konkurrerer i samme Store-TX. Påmindelsesmetadata må ikke skabe lån eller ændre scope. |
| history_loans.apply_loans, history_grid.mutate_grid, history_import.apply, S-13-import og manuelle efterregistreringer | Preview er ikke tilladelse; apply genvaliderer generation, låneinterval og history_token. Blokér korrektioner, der kan kollidere med aktiv eller ventende digital cyklus; ingen omgåelse via historik. |
| card.save, kortoprettelse/-import, arkiv/under opbygning, områdeflyt, omnummerering, kopiering | Stabil identitet og version; ingen nyt fysisk kort som klon af reserveret distrikt; blokér ændring af relevant identitet/geografi/printindhold eller koordinér efter sikker tilbageføring. |
| WorkflowStore.restructure/workflow_mutate, split/merge, GeoStore.geo_mutate (geo.assign, geo.boundary), adresseimport/fravalg/vejlinjer/printrevision | Kontrollér alle berørte kort og adresser i én transaktion; lås påvirkede generationer, ingen overlap/ændret medlemskab på aktiv projektion; afstem og re-reservér efter behov. |
| ib.save, delete af IB, ib.review.resolve og andre IB-/printændringer | D godkendt master, versions- og G02-kontrol; P-indbakke er ny særskilt kø, ikke eksisterende papirreview. Påvirker kortversion, men ventende sletning må ikke blokere legitim retur; behold minimal sag efter kortfrigivelse. |
| publisher_data.save/merge, gruppeskift/sletning, kontorettigheder | Stabil binding; udsted revokation, blokér destruktiv merge/sletning hvis aktiv digital tildeling/ventende events berøres, ingen navn-baseret remap; friskhedsgrænse og tydelig afventende status. |
| delete, restore, recovery.purge, undo, direkte Store.put/SQL, ReviewedMutation.prepare/finish og reconcile | Ingen implicit frigivelse via soft-delete, batch, rollback, undo eller stale snapshot. Genvalider inde i transaktion, også direkte skrivninger; retention må ikke fjerne levende dedup/tombstone. |
| portable.Restores.preview/apply, reset_beta, connection_backup, setup/migration, import/restore af hele kartoteket | Restorekarantæne før første skrivning/visning; ingen genskabt adgang/reservation. Sammenhold uafhængig sikkerhedsjournal og peer; nyt par/epoch efter restore, ingen gammel klient/legacy binær adgang til nye data. |

Papirbrugere og ikke-reserverede kort fortsætter ved P/tunnel-nedetid med D's **lokalt verificerede** ejerskab. Ved beskadiget/tilbagerullet D-database eller ukendt reservationsregister gælder særskilt karantæne, ikke normal offline-drift.

## 4. Eksklusiv reservation og samtidighed

### Model

Pr. installation: varig identitet for D/P og sikkerhedsepoke for aktive par. Pr. kort: stabilt kort-ID, monotont stigende reservationsgeneration (fencing token), lokal ejerskabsstatus, handover-identitet, kortversion, låne-/cyklusrevision og evt. aktiv digital tildeling. D er udsteder af generationer, P holder durable accepteret/lukket high-water/tombstones. En ny generation må først udstedes efter foregående er lukket og sikkert afstemt. Ingen generation genbruges ved restore eller genparring; ny epoke først efter fencing og recovery. Reservation er **ikke** en lease: friskhed begrænser adgang, ikke ejerskab. Kortlås i UI er kun gestusfunktion.

| Konceptuel tilstand | D papirudlevering | P digital claim | Tilladt overgang |
| --- | --- | --- | --- |
| Kasse | Ja | Nej | Mappe, fysisk lån, under opbygning/arkiv eller frys til ny generation |
| Mappe | Ja | Nej | Kasse eller fysisk lån; ved digital klargøring først fysisk kort ud af mappen, atomisk D-status/lås, verificér faktisk papirplacering |
| Fysisk udleveret | Nej nyt lån | Nej | D return/retain; egen onlinevisning og anmodning om retain ændrer ikke ejerskab. Derefter kasse ved afslutning, ingen digital grant før fysisk lån lukket. |
| Under opbygning/arkiveret/slettet | Nej | Nej | Kun eksplicit D-godkendt aktiv status og normal klargøring |
| Overdragelse D→P / uafklaret | Nej | Nej indtil P har committet gyldig grant | D frosset og grant i outbox; efter P-commit kan P være autoritativ selv hvis D's ack mangler; D UI viser uafklaret, ikke frit kort |
| Klar til digital udlevering | Nej | Ja, hvis frisk og P har aktiv grant | Atomisk P-claim eller P-fence for ubrugt kort |
| Digitalt udleveret | Nej | Nej nyt lån | P behold (samme lån, ny cyklus), P return, revoke efter autoritativt forløb |
| Afleveret, afventer sync/tilbageføring | Nej | Nej | P lukker lånet straks og kortadgangen, bevarer grant og kø; D importerer, P bekræfter lukket generation |
| Lukket generation, D afventer afstemning | Nej indtil D har committet verified release | Nej, P-tombstone | D genvinder kun ved bevis og import/kvittering; kasse (O04 B). |
| Konflikt/restore/nødstop | Nej for berørte/uafklarede | Nej | Afstem eksplicit, ikke TTL, manuel flagændring eller tabt ack. |

Papirplacering er en administrativ og fysisk invariant: systemet kan ikke forhindre at nogen udleverer et fysisk kort uden om LTM. Før klargøring skal admin sikre at papirkort ikke er ude eller ligger til fri udlevering. Ingen ny fysisk/digital tildeling ved ukendt ejer. UI kan vise "afventer" på D samtidig med at P har autoritativt committet claim; dette er korrekt, fordi D er frosset.

### Sekvens A – normal D→P, inkl. tabt ack

```text
 Admin/D                        P                           B (P1/P2)
    | TX: check D-ejet, fri,       |                           |
    | frys D + ny gen + grant      |                           |
    | COMMIT                       |                           |
    |---- grant(gen, version) ---->|                           |
    |                             | TX: validate peer/gen     |
    |                             | inbox + aktiv grant +     |
    |                             | projektion; COMMIT        |
    |<--- ACK efter commit --------|                           |
    | TX: bekræft status; COMMIT   |<--- to samtidige tag -----|
    |                             | TX: præcis én aktiv loan  |
    |                             | + event; COMMIT           |
    |                             |---- succes/konflikt ----->|
```

Hvis D crasher før freeze-commit, ingen grant må være sendt. Efter commit før send er begge blokeret; retry samme grant. Hvis P crasher før commit, ingen claim eller ack. Hvis P committer men ack tabes, P kan være klar/udleveret; D forbliver frosset og genforsøg returnerer eksisterende resultat/status uden at overskrive P's nyere lån. Claim serialiseres i P-DB med unik aktiv tildeling pr. kort og betinget opdatering på generation/revision; samtidige P1/P2 eller to P-processer på samme DB kan ikke begge vinde. Ikke to aktive P-instanser med separate kopier af DB.

### Sekvens B – digital return, synkronisering og retur til kassen (O04 B)

```text
 B                        P                            D
 |---- aflever ---------->|                            |
 |                        | TX: luk loan + evt. én      |
 |                        | completion + outbox;       |
 |                        | retur-afventer; COMMIT      |
 |<--- gemt i P ----------|                            |
 | (ingen ny kortadgang)  |<---- poll fra D -----------|
 |                        |---- events til retur-W ---->|
 |                        |                            | TX: inbox+historik
 |                        |                            | + mapping; COMMIT
 |                        |<--- durable ACK til W ------|
 |                        | TX: check ingen aktiv loan, |
 |                        | alle relevante events ACK,  |
 |                        | tombstone gen + surrender   |
 |                        | i outbox; COMMIT            |
 |                        |---- surrender(gen,W) ------>|
 |                        |                            | TX: verificér W/gen
 |                        |                            | & fencebevis, D-ejet
 |                        |                            | kasse + inbox; COMMIT
 |                        |<--- release-ACK ------------|
```

W = for denne generation sammenhængende afslutningsvandmærke for kort-/låne-/cyklushændelser, ikke klokkeslæt. P skal være blokeret mod nye claims/retains og relevante kortmutationer fra retur-commit til release. Verserende særskilte IB-sager kan leve videre med egen sagsidentitet/version uden at mutere gammel tildeling; D skal have modtaget det nødvendige indberetningsgrundlag før frigivelse, men godkendelse af en allerede modtaget IB-sag må ikke være et krav for brugerens aflevering. P-surrender tombstone er permanent for generationen og sendes kun efter D's commit-ACK af alle ejerskabsrelevante hændelser. D verificerer identitet, generation, watermarks og at lokalt aktivt lån er lukket. D release-ACK er oprydningsbevis, ikke en betingelse for at P må genåbne: P må aldrig genåbne samme generation. P-eventet kan være committet før D sync; kvittering til bruger skal tydeligt adskille det fra D's afstemning. Ved behold flyttes cyklusstart, tildeling består; ingen surrender.

### Sekvens C – afbrydelse, annullering eller tilbageføring af ubrugt digitalt kort

```text
 D frosset gen G             P
    |--- grant G (forsinket) ...          |
    |--- annuller/fence G -------------->|
    |                                    | TX: hvis aldrig set/ledig:
    |                                    | gem durable lukket G,
    |                                    | fjern adgang/claim, COMMIT
    |<--- bevis lukket G -----------------|
    | TX: verificér, afstem, kasse        |
    |          ... grant G ankommer ----->| AFVIS: G lukket
```

Er grant allerede aktivt lånt, afvis annullering som ubrugt. D må sende særskilt revokation, P lukker adgang og registrerer autoritativ afslutning/afstemning efter gældende workflow, aldrig opfinde en gennemgang. Hvis netbrud, ingen bevis eller ubekræftet return, bliver kortet blokeret. P og D håndterer duplicate/late acknowledgements på samme handover-ID, ikke som ny grant. Ved tabt surrender/ACK: P forbliver lukket, D forbliver låst indtil modtaget bevis, retry af samme ID. Hvis D allerede har frigivet, er gentaget bevis idempotent og må ikke ændre nyt lån eller generation. A05 skal definere eksplicitte afvisnings- og afstemningsresultater.

**Alternativ O04 A (ikke valgt):** P-return-commit kunne lukke den gamle tildeling og atomisk åbne ny ledig P-status i samme aktive reservation, mens D fortsat er frosset og historik sync'es løbende. Ville give bedre digital tilgængelighed, men større kø, version-/printkompleksitet og gentagne digitale lån før D har historik. Ejer valgte B den 11.12.2026: ingen automatisk digital genåbning; først kasse efter afstemning, ny digital udlevering kræver ny generation og klargøring. Anbefal at fastholde B for pilot; A05 bruger B som eneste aktive default.

### Sikkerhedsargument og forudsætninger

I1: Hvis D kan udlevere fysisk, har P ikke nogen gyldig claim-ret eller aktiv digital tildeling. I2: P kan kun claim efter D's durable freeze og gyldig grant. I3: D kan først genvinde ejerskab efter P's irreversible durable fence + afstemt historik. I4: En generation med tombstone kan aldrig genåbnes; gamle kommandoer/ACK'er kan ikke påvirke ny generation. I5: højst ét aktivt lån pr. kort i den autoritative DB, håndhævet med atomisk compare-and-set og constraint; D's afspejlede digitale lån er ikke et nyt autoritativt lån.

Induktionsargument: start D-ejet, P ingen grant. Freeze reducerer D-rettighed før grant kan sendes; grant åbner kun P; claim/retain/return bevarer D-frys; fence fjerner P-rettighed før D-release. Lokal transaktion er lineariseringstidspunkt. Netbrud, duplication, uorden, crash før commit eller tabt ack ændrer ikke durable state, kun viden/tilgængelighed; derfor kan ingen sådanne ordener åbne begge sider. Dette forudsætter korrekt implementeret transaktion, durable storage, autentificeret peer, kun én aktiv instans pr. rolle og ingen udetekteret rollback/klon eller omgåelse af D-vagt. Restore/hosttab kræver særskilt fencing (§7); ingen distribueret algoritme kan opdage to fuldstændigt tilbagerullede kopier uden uafhængigt nyere bevis. Ved partition vælges integritet frem for tilgængelighed for reserverede kort.

## 5. Sync- og konfliktarkitektur

- D-initieret tovejs poll/sync over lokal mTLS. D transaktion skriver domæneændring + event/outbox og revision atomisk; P tilsvarende. D adapter læser afgrænset batch efter commit, frigiver Store-lock før I/O. P sender holdbare P-events på næste poll. Ingen netværkskald, SMTP eller push i D/P-DB-transaktion.
- Persistent event-ID (tilfældigt stabilt ID), installations-/peeridentitet, epoke, strømsekvens, reservationgeneration og objektrevision. Monotont sekvensnummer pr. autoritativ afsenderstrøm inden for epoke; objektversion pr. domæneobjekt, ikke tid. A05 fastlægger navne/typer, kanonisk payloadhash, version, maks størrelser og streamafgrænsning. Klientoperation har stabil idempotensidentitet; retry af samme logiske handling genbruger den. Anden payload med samme ID er konflikt, ikke succes.
- Modtager validerer autenticitet, retning, version, scope, forventet revision og fortløbende rækkefølge. Samme lokale TX: inbox/dedup, domænemutation, mapping og evt. reaktions-outbox. Først efter holdbar commit returneres ack. Afsender markerer leveret lokalt efter autentificeret ack. Ack af modtagelse uden domænecommit er ikke anvendelsesbevis.
- Dublet med samme identitet/hash returnerer registreret resultat, uden ny sideeffekt. Manglende event/gap: behold ventende batch eller anmod om manglende sekvens, cursor må ikke springe over. Ændret payload, gammel epoke, revision mismatch, ukendt schema, forkert grant eller forbudt felt: afvis/karantæne, synlig konflikt; ingen blind last-write-wins. Uafklaret ejerskab fryses. Sikkerheds-deny kan anvendes straks på autentificeret revokation selv hvis almindelig sync har gap, men må aldrig rykke anvendelseswatermark frem eller senere rulles tilbage af en gammel enable.
- Genforsøg med bounded exponential backoff+jitter, identisk event-ID, begrænset batch/kø, ingen sletning af uacknowledged data ved pladsmangel. Stop nye digitale mutationer før kø/disksikkerhedsgrænse, vis nødtilstand. Uafklaret svar til browser betyder statusopslag/afstemning, ikke ny operation. Ved genstart genindlæs journal og fortsæt fra vedvarende watermark, ikke RAM.
- Afstemning: autentificeret sammenlign epoker, generationer, lukkede marks, revisionsoversigt, sekvensvandmærker og hashes; snapshots er projektioner, aldrig tavs erstatning af eventhistorik. Konfliktkø med ansvarlig admin, minimal audit, begrænset visning. Ny snapshot efter fuld validering må ikke omgå manglende historik eller revoke.
- D's eksisterende loan.issue, loan.finish og create_completion genbruges gennem intern adapter; map P-loan-ID stabilt til D-loan-ID i samme TX som første anvendelse. Behold bruger samme loan-ID med ny cycle_start og én completion; return med complete=false skaber ingen gennemgang; dato/cyklus valideres mod autoritativ historik og fælles lokal kalender/tidszone, UTC til sikkerhedstimestamps. Historiske korrektioner/printrevision kræver eksplicit afstemning, ikke omskrivning af tidligere events. Eksisterende allocation_rows/s13_pdf forbliver beregner af S-13, med korrekt tjenesteår og ingen dublet ved retain.
- Før sync: P autoritativ for aktiv digital reservation og P-events, D er låst og kan være rapportmæssigt forsinket. Efter sync: D's historik har anvendt autoritative hændelser, men D får ikke ejerskab alene ved ack; først særskilt surrender/release. P sletter synket følsom payload efter godkendt retention og afstemning, behold minimale dedup/generation-/revoke-marks længere end alle tilladte retry/restorevinduer; aldrig genåbne ved purge.

### Fysisk kort online – D-autoriseret gennemgå/behold (O05)

O05 udvider visning og gennemgang, **ikke** digital reservation eller fysisk låneautoritet. P modtager særskilt minimeret fysisk låneprojektion (stabilt D-låne-ID, kort-ID, lånerbinding, forventet låne-/cyklusrevision, relevant kortversion, scope og status). Kun den relevante aktuelle låner med portalkonto kan læse kort/S-12 og sende anmodning; gruppeansvarlige har alene egen-gruppe-status for andres kort. Projektionen er ikke en grant, giver aldrig claim-ret og må ikke bruges af digital return/retain-handler. D's lukning, genudlevering, ændrede låner, revision eller scope invaliderer gamle projektioner og anmodninger; anvend de samme revokations- og friskhedskrav som ved digital adgang. Ved afbrudt sync kan en tidligere autoriseret fysisk projektion være stale indtil opdatering/udløb; P må ikke påstå at lånet stadig er aktuelt på D.

```text
 B (egen fysisk låner)             P                             D
    |--- gennemgå/behold -------->|                             |
    |                             | TX: check scope/freshness,  |
    |                             | journalfør anmodning+ID;     |
    |                             | COMMIT                       |
    |<--- afventer Desktop -------|                             |
    |                             |<--- D poll -----------------|
    |                             |--- anmodning med forventet ->|
    |                             |    loan/låner/revision       |
    |                             |                             | TX: dedup, genvalider,
    |                             |                             | retain ELLER afvis,
    |                             |                             | gem resultat; COMMIT
    |                             |<--- commitresultat ---------|
    |                             | TX: resultat + projektion   |
    |                             | COMMIT                      |
    |<--- gennemført / afvist ----|                             |
```

- P journalfører stabil anmodnings-/idempotensidentitet, aktør, installations-/epokebinding, fysisk låneidentitet, forventet kort-/låne-/cyklusrevision, ønsket gennemgangsdato og auditkontekst. A05 fastlægger wire-format, validering og datosemantik. Det er en anmodning, ikke en completion eller ny lokal cyklus. Ved manglende D-forbindelse vises afventende status, også efter P-genstart; ingen optimistisk succes, ingen ændring i historik, statistik eller S-13.
- D's adapter behandler kun autentificeret anmodning fra parret P. Under samme Store-lås og transaktion som fysisk aflevering, genudlevering og øvrige loan.finish-mutationer genvalideres aktuelt D-ejet fysisk aktivt lån, stabil låner-/kontobinding, adgang/revokation, kortversion, forventet låne-/cyklusrevision og gyldig dato. Afvis afsluttet, ændret, fremmed eller uafklaret lån samt forældet/ukendt scope. Ved accept anvendes eksisterende retain (complete=true, samme lån, ny cyklus og præcis én gennemgang); ingen ny reservation eller udlevering.
- D deduplikerer på holdbar anmodningsidentitet og payloadhash, gemmer resultat inkl. endelig afvisning sammen med eventuel domæneændring i samme TX og kvitterer først efter commit. Samme ID og payload returnerer tidligere resultat uden ny mutation (og uden at eksponere data efter revokation); ændret payload med samme ID er konflikt. Distinkte anmodninger på samme forventede revision kan ikke begge gennemføres. Tabt kvittering/genstart genforsøges med samme ID, aldrig med ny revision eller nyt lån automatisk. P's statusopdatering må ikke overskrive en nyere D-projektion eller genåbne et afsluttet lån. Resultatvisning kontrollerer fortsat scope.
- Hvis fysisk aflevering committer først, afvis den gamle online anmodning, ingen gennemgang. Hvis retain committer først, eksisterende fysisk return ser ny cyklus og må validere revision på ny; ingen tabt eller dobbelt gennemgang. Hvis D senere genudleverer samme kort, matcher tidligere anmodning ikke det nye låne-ID, heller ikke ved samme låner. P-inbox/outbox og D-journal bevares ved normal genstart; restore håndterer uafklaret resultat i karantæne.
- Ved tryk på digital Aflever for fysisk kort vises præcis: **“Kortet er udleveret fysisk, aflever det fysiske kort til distriktstjeneren”**. Ingen mutation, completion, køanmodning eller return-event; server afviser også direkte kald, herunder complete=true og manipuleret lånetype. Fysisk aflevering foregår uændret i D.

Denne sti er uafhængig af den digitale freeze/grant/surrender/release-model i §4. D kan fortsat afslutte et fysisk lån uden P; online anmodninger låser ikke kortet mod papirflow.

## 6. Nedetid, friskhed, tilbagekaldelse (O06)

Drive, ejerbeslutning 11.12.2026: første HAOS-installation forventes at køre både LTM og Portal døgnet rundt, som adskilte tjenester. Endelig adgangsfriskhedsgrænse er **udskudt til efter A61 og før reel drift**. Følgende er konfigurerbare syntetiske testparametre og tekniske mål, ikke godkendte driftsgrænser eller målt performance; 24 timer er koordinatorens foreløbige testværdi. A05 gør værdier konfigurerbare inden godkendte sikkerhedsgrænser; klienten kan ikke forlænge dem. Afprøv særskilte appnedbrud, fælles hostgenstart, netbrud, tilbagekaldelse og fail-closed. Dataansvarlig godkender endelige risici/retention.

| Parameter | Anbefalet start | Begrundelse / acceptkrav |
| --- | --- | --- |
| Normal sync når D kører | poll hvert 30 s, straks wake efter lokal ændring; mål p95 end-to-end anvendelse ≤ 60 s på sundt LAN | Lav trafik, tydeligt køtal/last applied; netfejl backoff 2–60 s med jitter; ingen onlinekrav til papir. |
| Friskhed for beskyttet P-adgang | 24 timer fra sidste verificerede D-autorisation | Syntetisk testparameter, ikke driftsgrænse; ved udløb afvis list/detail/fil/IB/mutation og luk flygtig visning. Ingen automatisk forlængelse ved P-aktivitet, sync af andre data, netfejl eller frisk login. |
| Revokation online | næste godkendte request efter P-commit af deny; mål D→P ≤ 60 s ved sund forbindelse; aktiv visning revalideres senest 30 s mens online | D markerer afventende indtil P-ACK; browser kan ikke fjernslette download/screenshot. Ved ingen vej til P kan revokation forsinkes op til den resterende friskhedsfrist, ikke love 60 s offline. |
| Clock skew | højst 60 s afvigelse ved verificeret D/P-kontakt; derudover karantæne for friskhed og sikkerhedstokens | UTC og monotont elapsed time; ingen sikkerhedsbeslutning baseret på browserur. Kalenderdato for domæne separat. |
| Session og invitation (foreløbigt) | idle 30 min, absolut 12 h; invitation 24 h, OTP 5 min og max 5 forsøg før lås/rate limit; recovery-grant højst 10 min | Passkey kan forny session inden for D-friskhed; A05/12–15 fastlægger endeligt, OTP kun verificeret invitation/gendannelse; ny passkey før følsom adgang (B02 besluttet). |
| Lokal nødstop | server-side deny ved commit; mål ingen nye beskyttede operationer og sessioninvalidation inden 5 s efter autoriseret lokal kommando | Uafhængig af D og Cloudflare; tunnel kan også stoppes. In-flight operationer lineariseres før stop eller afvises, ingen tavs tabt commit. Nødstop frigiver aldrig reservation. |
| RPO / RTO | RPO 0 committede events ved normal crash/genstart med fungerende disk; backup mindst dagligt, katastrofe-RPO mål ≤ 24 h; RTO mål ≤ 4 h for service og ≤ 1 arbejdsdag for afstemt drift | Ikke en garanti mod diskdestruktion; usynkede events efter sidste backup kan være uoprettelige, så bloker kort og undersøg manuelt. Mål ved fysisk restoreøvelse; sikkerhed før RTO. |

Friskhedsbevis skal være D's autentificerede nye, komplette og konsistente adgangssnapshot/watermark (scope, konto, revokation, relevante fysiske låneprojektioner og reservationer) anvendt i P. P sender frisk challenge, registrerer konservativt starttidspunkt; svar bundet til challenge/epoke og vandmærke, ingen genbrug af tidligere bevis ved retry. D må ikke bekræfte ny friskhed hvis relevante ændringer er uafsendt eller gap ukendt. P's lokale deny kan ikke ophæves af snapshot. Gem udløb og sikkerhedsjournal holdbart; brug monotont ur mens process kører, efter genstart kun resterende tid hvis betroet UTC, uændret epoke, guard og ingen tilbagegang kan etableres; ellers kræv ny D-kontakt. Ved urtilbagegang, skift i epoke eller usikkerhed, fail closed. Skewbudget trækkes konservativt fra tilladt alder. Genstart må ikke starte en ny 24-timers periode.

Kortere alternativ (8 timer): mindre stale-eksponering, men aften/dag efter D slukket kan ikke hente/aflevere. Længere alternativ (72 timer): bedre weekenddækning, men tilbagekaldelse kan være forsinket op til tre døgn, større risiko for stale grupper/IB. 24 timer beholdes alene til syntetisk afprøvning. Begge HAOS-tjenester forventes at køre døgnet rundt; endeligt valg efter A61, ikke en beslutning om realdata. Ved udløb kan bruger ikke registrere digital return eller ny fysisk gennemgå/behold-anmodning; vis sikker generisk vejledning til admin/papir, bevar P's committede kø, admin kan afstemme ved næste kontakt. Ingen ukrypteret fallback, ingen tidsudløb af selve reservationen. P kan modtage autoriseret sync/revoke/recovery mens beskyttet browseradgang er blokeret. D kan fortsat arbejde med ikke-reserverede verificerede kort.

## 7. Backup, migration og installation

HAOS: selvstændig ltm_portal-app (aarch64/amd64), separat persistent dataområde, DB og config/key references; container med least privilege, read-only kode/rootfs hvor muligt, AppArmor, ingen privileged mode, Docker socket, host-netværk eller HA-supervisor/admin-token medmindre dokumenteret strengt nødvendigt og særskilt godkendt. Separate mounts for drift og krypterede backups; cloudflared har kun connector-token og adgang til browser-origin. Lokal sync-listener kræver mTLS og må ikke routes via edge. Docker bruger samme P-servicekontrakt og tests; HAOS Supervisor håndterer startup/watchdog, men watchdog-genstart er ikke recoverygodkendelse.

Startup: proces-/schema-/dataintegritetscheck, lokale låse/single-writer, security guard/epoke, queue/revokation, derefter readiness. Liveness må ikke erklære at data er autoriseret; readiness skelner normal, begrænset stale, karantæne. Generisk healthcheck uden personinfo, kun lokal/health-scope. Watchdog må ikke geninitialisere tabt DB automatisk; fejl bevares og vises lokalt. Migrationer versionslåste, backup før migrering, schema-checksum og integritetsprøve; afvis ukendt eller inkompatibel version. D/P version mismatch blokerer berørte sync-operationer, ikke ikke-reserveret papir. Expand/contract kompatibilitet og rollback af kode kun hvor schema/eventkontrakt og aktive reservationer er kompatible; ellers recoverykarantæne og kontrolleret forward-fix. Aldrig restore gammel snapshot som almindelig rollback.

Backup: separat D-konsistent modulbackup via Store-lock (inkl. nyt reservations-/syncregister) og P-DB snapshot via SQLite Backup API eller stoppet konsistent kopi [K3]. Ingen kopi af tilfældige aktive modul-DB'er på forskellige tidspunkter. Snapshot-manifest indeholder installation/epoke, schema, revisioner, vandmærker, reservations-/revokationsstatus og integritetskontrol. P-backup omfatter nødvendige kontobindinger/public credentials, journal, outbox/inbox, tombstones, sager og godkendte data; ingen levende sessions, OTP, transient secrets eller browsercache. Krypteret arkiv før ekstern kopi med etableret autentificeret format (age-kandidat), separat recoveryprivate key og adgang, verificeret manifest/proveniens og integritet før import. Kryptering er ikke signatur fra betroet afsender; kontrollér backupens oprindelse. Roter efter godkendt retention, ikke purge tombstones hvis gamle snapshots kan bruges. HAOS-platformbackup er ikke automatisk tilstrækkelig; sørg for at platformens restorevej ikke omgår karantæne eller inkluderer nøgle sammen med ukrypterede data. Ingen ikke-godkendt cloudbackup.

### Restore, anti-rollback og fencing

Risikoen er ikke kun gammel P-DB: en gammel D-backup kan vise et kort i kassen, som P stadig har. Brug en separat **lokal sikkerhedsjournal/guard uden for almindelig restore**, pr. aktiv host, der forankrer installationsidentitet/epoke, monotont commit-watermark og reservations-/revokationsmarks (minimale ID'er, ingen fulde payloads). Dette er en anti-rollback-foranstaltning, ikke en tredje autoritativ domænedatabase. D's primære register/outbox/inbox forbliver atomisk i Store. Ved sikkerheds-/ejerskabsrelevant commit: skriv/fsync guard som pending før DB-transaktion, commit DB, opdatér/fsync guard til committet watermark før succes/ny adgang/afsendelse; ved crash pending skal processen afstemme mod lokale durable commitdata eller blokere berørte rettigheder, aldrig gætte. Serialisér vagt og DB-ændring under samme logiske writer-lås. A05/implementering fastlægger robust crash-protokol og præcise fsync/atomisk replace semantics; ingen dual-write antaget atomisk. Manglende plads/guard-skrivningsfejl afviser nye operationer. Stale guard, DB eller ukendt mismatch kræver karantæne, også efter appopdatering. Normal genstart med intakt DB/guard og friskhed er ikke restore.

Restore-procedure:
1. Før gendannelse: stop adgang/claim, tunnel og sync-mutation, fence tidligere instans (stop og fjern netværk/credentials, verificér ingen parallel host/klon), bevar kø, nyere marks og evt. disk til recovery. D UI markerer uafklarede reservationer; hvis D-register ukendt, blokér alle potentielt berørte kort.
2. Verificér backup/proveniens/schema og gendan i karantæne, aldrig åbne gammel DB direkte. Genopbyg revokation, tombstones, reservationer og dedup mod intakt peer + nyere guard/journal og autoriseret afstemning. Alle hændelser gennem relevante invariants; ingen blind overwrite. Selv en frisk backup giver ikke automatisk ret til at reaktivere.
3. Rotér peer-/applikationssessionsnøgler, etabler ny sikkerhedsepoke gennem kontrolleret parring, revokér gamle sessions og invalider gamle invitationer/recovery/OTP; gamle passkeyregistreringer kræver revalidering mod dokumenteret aktuelt kontosæt, ved tvivl ny passkey. P får nyt komplet scope/friskhedsbevis. Gamle epoker kan kun læses under eksplicit recovery, ikke almindelig mutation.
4. Afstem vandmærker, generationsfence, lån, historik, verserende IB, dedup og sletninger. Ukendte events/gaps og reservationer forbliver blokeret. Hvis bevis mangler, dokumentér tab, rekonstruér kun verificerbare fakta ved autoriseret manuel proces og bekræft faktisk fysisk kortplacering; ingen falske gennemgange eller automatisk release.
5. Åbn først godkendte objekter; kræv testet recovery og dataansvarlig procedure. Backup/restore af en ældre D-version uden portalvagt er ikke understøttet på data med reservationer; data/versionguard og separat installering skal afvise dette eller eksplicit isolere. Ingen parallel aktiv Stable/Beta mod samme DB.

**Grænse:** En samtidig tilbagerulning af DB, guard og peer til konsistente gamle snapshots, eller en offline klon der fortsat kan udlevere papir, kan ikke opdages rent lokalt. Restore af hele HAOS/host er derfor altid en organisatorisk/teknisk karantænehændelse med uafhængigt nyere bevis (fx offline recoveryjournal eller intakt peer), fencing af den gamle instans og manuel kontrol. Hvis guard kan rulles tilbage uden at dette registreres af platformens restoreproces, er det en uløst driftssikkerhedsrisiko: A06/43–48/61/49–54 skal verificere hook/isolation og stop ved manglende bevis. Ingen realdata før dette er etableret. Ved total tab af begge sider og nyere beviser kan RPO/automatisk afstemning ikke garanteres. Systemet må ikke opfinde ejerskab for at opfylde RTO. Normal papiradministration af verificeret D-ejede kort er uafhængig af P; det gælder ikke ukendt/tilbagerullet kartotek.

## 8. Sikkerhedsarkitektur (T1–T8 og S01–S08)

| Grænse | Teknisk krav |
| --- | --- |
| T1 D→DB | Lokal OS-adgang, diskbeskyttelse, transaktionel adapter, adgang til kartotek kun via D's eksisterende autoriserede domæne; ingen portalfilshare. |
| T2 D↔P | Lokal mTLS (TLS 1.3 foretrukket, ingen certifikat-bypass), separat sync-listener, installation/peer/epoke bundet til certifikat, kortlivet pairing, scoped servicecredential, rotation og revoke. |
| T3 P→DB/HAOS | Separat OS-bruger/data, minimalt mounts, krypteret storage eller dokumenteret tilsvarende hvilebeskyttelse; DB/keys klartekst i autoriseret proces, root-risiko består. |
| T4 edge→connector→origin | Cloudflare tunnel udgående, valideret lokal HTTPS, origin hostname/CA, noTLSVerify=false. Zonens TLS-mode alene er ikke bevis. Connector adskilt fra DB/keys/sync og ikke adgang til HA-admin. |
| T5 browser↔edge↔P | TLS ved edge, autentificeret ekstra indholdskryptering, neutral endpoint, no-store, scope og sessionsbinding. Aktiv proxy kan ændre kode, se metadata og misbruge klienten; G03 åben. |
| T6 mail | Lokal service til godkendt mailudbyder via valideret TLS; generisk tekst, ingen kort/IB; mailkode læsbar for mailtjenesten, kortlivet verifier, rate limit. |
| T7 push | Opt-in Web Push (standard payloadkryptering/VAPID) via godkendt leverandør; ingen person/kort/IB i tekst, endpoint begrænset; afmeld/revoke/410, ingen cache. Maps kun godkendt distriktspunkt, ingen IB. |
| T8 backup | Separate autentificerede krypterede arkiver, uafhængig recovery og guard, retention, verificeret restorekarantæne. Ingen realdata uden G01–G05. |

### Parring, nøgler, autentifikation og autorisation

D/P bootstrap lokalt af autoriseret admin; ny P står i låst setup. Generér hver sides nøglepar i lokal sikker nøglelagring, etabler servercertifikat/CA eller pin gennem uafhængig lokal kanal (fx sammenlign fingerprint på begge adminflader). Kortlivet engangsparringskode/QR knytter forsøget til specifik installation og begge peer-nøgler; koden alene er ikke serveridentitet. Gensidig TLS med private CA/certifikater, valideret identitet og peerallowlist efter bootstrap; parring forbruges atomisk, rate limit, ingen offentlig pairing. En ny parring erstatter ikke tidligere generationer eller revokationer. Rotation med autoriseret overlap og eksplicit revoke; tabt nøgle = afstem/fence, aldrig automatisk reset.

B: passkey-first WebAuthn med RP ID/origin/challenge/type/signatur/UV, serverstyret challenge og credentialbinding til stabil konto; passkeyprivatnøgle forbliver i authenticator/sync-økosystem. NIST A03 K10: e-mail er ikke godkendt out-of-band-authentication i NIST-modellen. B02-opfølgning A er besluttet: begrænset mail-grant udelukkende til verificeret invitation/recovery med adminidentitetskontrol; ny passkey kræves før følsom adgang. Recovery-session har kun bootstrap/recovery-scope, ingen kort-, gruppe-, IB-, fil- eller mutationsadgang. Ikke almindelig loginfallback eller MFA-garanti; G04 og A61 er fortsat nødvendige. Forslag: tilfældig højentropi invitation, indtastningskode/one-time verifier med serverhemmelighed og kort TTL (laventropi OTP må ikke opbevares som let brute-forcebar usaltet hash), atomisk engangsforbrug og generiske fejl. Ingen kode/hemmelighed i request-URL/log; generisk landingsside og separat indtastning foretrækkes. Ingen selvregistrering eller faste adgangskoder. Sessionrotation, serverrevokation, scopecheck ved alle kald, cookieflags Secure/HttpOnly/SameSite hvis transportcookie; CSRF/origin og applikationsproof uafhængigt af cookie (edge ser headers).

Autorisation default deny (S01): fire roller fra A02/A03, konto+objekt+felt+gruppe+aktiv tildeling+friskhed+flag+revision, på alle routes inklusive filer, eksport, batch, afledte felter, fejl og mutationskommandoer. Lokal admin er ikke generel mobil-superbruger. O01: gruppetjener og gruppeassistent har samme afgrænsede læse-/forslagsrettigheder i egen gruppe; ingen handling på andres vegne. O02: egen gruppes relevante person-/kortfelter og almindelig samlet menighedsstatistik som LTM-forsiden; ingen personhenførbare filtre på andre grupper. O05: kun egen aktive fysiske tildeling giver kort-/S-12-visning og gennemgå/behold-anmodning; server validerer lånetype, scope og revision og afviser fysisk digital return. Ingen fremmed gruppes personliste eller IB. IB serverflag default off (S06) overalt, også sync, S-12 og aggregater; O03: valgt valideret adresse fra eget kort auto-godkendes med ny-registrering i D, fri note og sletning kræver adminbehandling. D genvaliderer version, medlemskab og dubletter, ingen automatisk overtrædelse af gate eller scope; 65/66/68/71 implementerer modellen. P's rolle-/kontobinding kan ikke selvopgraderes; P deny har forrang. Statistik S08: småcelle-/komplement-/differensbeskyttelse som teknisk krav, formålsbegrænsning og ingen personrangering; tærskel for gamle kort følger D-indstillingen, konkrete statistiske beskyttelsesgrænser i A05/69.

### Ekstra autentificeret indholdskryptering: POC-valg, ikke godkendt protokol

A61 anbefales at afprøve **standardiseret JOSE JWE (RFC 7516) + JWS (RFC 7515)** med joserfc og browser-jose, Web Crypto-baseret. Kandidatprofil: ECDH-ES med P-256 og A256GCM til kryptering, ES256 til signatur, separat signing/encryption key usage, strict algorithm allowlist; bibliotekernes standard JWE CEK/IV-håndtering, ikke håndrullet AES/KDF/nonce. JWE giver autentificeret ciphertext, men ECDH-ES alene autentificerer ikke afsender. Brug et gennemgået, signeret-inden-i-krypteret envelope-mønster; P signerer svar og challenge bundet til session og klientnøgle; B's kortlivede signerings-/krypteringsnøgler bindes server-side til den verificerede WebAuthn-challenge/session, så kopieret transportcookie ikke alene giver adgang. Før login: krypter også invitation/OTP og WebAuthn-request/response hvor relevant til uafhængigt autentificeret P-nøgle; bootstrap-respons autentificeres før følsomt indhold, ingen nøgleaccept alene fra edge/JWK-URL.

A05/A61 skal fastlægge/reviewe præcis interoperabel profil, ikke antage at standarderne alene er en sikker applikationsprotokol. Signatur/verificeret identitet, kryptering, kontekst og replay er forskellige kontroller: bind installation, protokolversion, epoke, session, afsender/modtager, retning, operation/objekt, request-ID/responsekorrelation og udløb til autentificeret indhold. Følsomme ID'er/rolle/operationer placeres i krypteret payload, ikke synlige JWE-headers. Valider signatur og server-state før mutation, ingen algoritmeforhandling til svagere/ukrypteret variant, ingen arbitrær key-URL, kompression eller fejl-orakler. Replayjournal/engangschallenge med atomisk idempotens, afvis forkerte/udløbne/tilbagekaldte sessioner, samme ID med ændret indhold. Separat nøgle pr. funktion, kortlivede browsernøgler, rotation/udløb, ingen hemmelighed i leveret JS, localStorage, URL eller logs; RFC-testvektorer, interoperabilitet og nonce-/CEK-unikhed verificeres også efter genstart. Store filer behandles begrænset/afgrænset og autentificeret, ingen ubeskyttet fil-URL eller uverificeret delvis rendering. POC fastlægger størrelses-/RAM-grænser på fysisk mobil. HPKE RFC 9180 er alternativ hvis JOSE-profil ikke kan gennemgås/implementeres sikkert; ingen egen protokol eller antagelse om interoperabilitet.

Betroet browser-bootstrap: P's langsigtede offentlige verificeringsnøgle/fingerprint skal kunne verificeres via en uafhængig kanal (lokal admin/QR). Normal proxy med uændret klient og verificerede nøgler ser ciphertext, metadata og transportcookies, ikke følsom payload. **Aktiv proxy:** samme proxy kan levere ændret HTML/JS, ignorere pin-check, bruge WebAuthn på legitim origin, læse klartekst og misbruge non-exportable nøglers operationer. CSP/SRI/Service Worker fra samme origin er ikke uafhængig tillidsrod. POC skal demonstrere begrænsningen; ingen påstand om E2EE mod aktiv proxy. Uafhængigt verificeret klientkode eller anden verificeret tillids-/transportmodel kræves hvis residual ikke kan accepteres af relevant dataansvarlig/organisation. Gratis Tunnel garanterer ikke EU-afgrænsning, heller ikke krypteret payload og metadata. Ingen betalt løsning bestilles, intet ukrypteret fallback; G03 og O07 forbliver driftsstopklodser.

Cache/log/fejl: beskyttet indhold og auth-responser no-store, ingen beskyttet SW/offlinecache, rens DOM/blob-URL/session ved logout/revoke/udløb, men ingen garanti om allerede gemt kopi. Restriktiv CSP, kontekstuel encoding, ingen usikker HTML eller tredjepartsscripts, låste dependencies, samme-origin og CSRF, størrelses-/rate limits. Generiske fejl til klient, krypterede nødvendige detaljer, minimal pseudonym audit uden payload/credentials/IP-historik ud over godkendt behov. Leverandørlogs og cache verificeres i A61; ingen telemetri/supportdump til udvikler. Disk/backupkryptering og nøgleadskillelse (OS key store/permissions, lokale recoverykeys) kræver konkret verifikation på HAOS og D; ingen påstand om at almindelig SQLite automatisk er krypteret. Root og kompromitteret klient er residualrisici.

## 9. Sporbarhed og statisk scenariereview

| A03 | Arkitekturmodforanstaltning / efterfølgende verifikation |
| --- | --- |
| R01/R02, S01 | Separat P-policy og auth-domæne, objekt-/felt-/gruppescope, D-role-master, P-deny; A05/09, alle fire roller og direkte ID-/fil-/batchtests. |
| R03/R04, S02 | WebAuthn, mailkode udelukkende verificeret invitation/recovery, ny passkey før følsom adgang (B02 A), serverstyrede sessioner, rotation/rate/CSRF/revoke; 12–15/61; mailkonto og recoveryrace. |
| R05/R08, S03 | Lokalt bundlet frontend, CSP/encoding, neutral route, no-store, generiske fejl, ingen kortfil/cache/IB-bagside-læk; A06/61 og canaries i alle renderer/logs. |
| R06/R07, S03 | mTLS, valideret origin, JOSE-kandidat, uafhængig nøgleparring, sessionsbinding/replay, aktiv proxy eksplicit residual; A05/61, G03. |
| R09/R10/R20, S04 | Freeze/grant/surrender, durable generation/tombstone, atomic TX+inbox/outbox og S-13 mapping; fysisk online retain-anmodning er ikke digital event, D genvaliderer låne-ID/revision under samme TX som fysisk return, holdbar resultatdedup; A05/18–25/66; races, crash, reorder og retry. |
| R11/R12, S05 | 24 h konfigurerbar syntetisk testværdi, endelig grænse efter A61, deny-forrang, persistent watermark, restorekarantæne, anti-rollback og fencing; 49–54, test stale fysisk/digital tildeling og tilbagerulning. |
| R13/R15/R21/R23, S07 | Isoleret HAOS/DB/keys/build, guard, backup/recovery, queue/backpressure, watchdog og kapacitet; A06/43–48/49–54/72. |
| R14/R22, S08 | Samme afgrænsede gruppebeføjelser, egen gruppe og samlet menighedsstatistik uden personhenførbare fremmede gruppefiltre; småcelle-/differensundertrykkelse. Egen aktiv fysisk kortvisning med særskilt lånescope, version, revokation og ingen digital return; 09/69/71. |
| R16 | G01–G06, særskilt G02/G03/G04, ingen realdata; 57–61. |
| R17, S06 | IB-flag, D kartotek, automatisk valideret adresse med ny-registreringsvisning i D, manuel note-/slettebehandling, særskilt sagsidentitet/version, ingen adgang efter retur; 65/66/68/71. |
| R18/R19, S08 | Generisk mail/push, leverandørgate, minimal integritetsbeskyttet audit, retention/slettejournal og restore; 13/63/57/61. |

### Scenarier (designgennemgang, ikke kørt applikation)

| ID | Hændelse | Forventet sluttilstand / vurdering |
| --- | --- | --- |
| C01 | Normal papir og mappe, P slukket | D-ejet kort kan udleveres/afleveres; ingen P-kald. |
| C02 | D freeze vs samtidig papirudlevering | Samme Store-TX; præcis én vinder. Hvis aktivt fysisk lån, ingen grant. |
| C03 | Crash før freeze-commit | Ingen grant sendes, D forbliver ejer; guard pending kræver lokal afstemning. |
| C04 | Crash/netbrud efter freeze før grant | D blokeret; P endnu ikke claim; retry samme generation. |
| C05 | P commit, ack tabt, P1 claim mens D viser afventende | P autoritativ, D låst; genforsøg giver eksisterende resultat. |
| C06 | To P-klienter tagger samme kort | Én atomisk claim, én konflikt; ingen nyt lån ved tabt svar/retry. |
| C07 | Annullering ankommer før forsinket grant | P durable tombstone; grant afvises; D frigiver først efter bevis. |
| C08 | Annullering racer med P-claim | Serialiseres; claim-vinder kræver autoritativ afslutning, fence-vinder afviser claim. |
| C09 | Behold og aflever samtidigt; complete=false | Én revision vinder; eventmapping: ingen dublet, samme lån ved behold, ingen completion ved retur uden gennemgået. |
| C10 | Retur mens D slukket; P genstart | P return-pending med varig kø, gammel adgang lukket, ingen re-claim; D senere importerer. |
| C11 | D import commit, ack tabt | P stadig pending; retry idempotent, ingen ekstra completion/S-13-række. |
| C12 | P surrender commit, svar tabt | P permanent fence, D fortsat frosset; retry frigiver først efter verificeret proof. |
| C13 | D release commit, ack tabt, senere papir eller ny reservation | P forbliver lukket for gammel generation; duplicate surrender må ikke ændre nyt lån/gen. |
| C14 | Gap, ændret ID-payload, ukendt version eller konflikt | Ingen cursor-spring/overskrivning; synlig konflikt, berørte kort blokeret. |
| C15 | D-role/revoke under partition, stale session | P deny ved modtaget ændring, ellers adgang kun resterende friskhedsfrist; D afventende, lokalt nødstop muligt. |
| C16 | P restart/urtilbagegang efter D-friskhedsbevis | Ingen ny TTL; intakt bevis og betroet tid kræves, ellers deny. |
| C17 | Restore gammel P efter revoke eller surrender | Guard/peer mismatch eller restoreflag → karantæne, nyt epoch, ingen gammel session/claim. |
| C18 | Restore gammel D med kort fejlagtigt i kasse | Guard/peer mismatch → karantæne, ingen papirudlevering af ukendt kort; ingen timeout-frigivelse. |
| C19 | Total hosttab, begge guards/snapshots tilbagerullet eller klonet D | Uløst uden uafhængigt nyere bevis og fysisk/administrativ fencing; ingen automatisk recovery. Drift blokeret indtil procedure/test. |
| C20 | IB flag fra eller ventende sag under retur | Ingen IB-projektion/afledte felter; sag separat efter afstemning, ingen genåbnet adgang; almindelig retur ikke afhængig af admin-afgørelse. |
| C21 | Forkert origin/nøgle, replay eller aktiv edge ændrer JS | Ærlig klient og P afviser mismatch/replay; aktivt ændret klient kan omgå klientkontrol, G03 fortsat åben. |
| C22 | Mail/push nede, kø/disk fuld, tunnel nede | Ingen login-bypass eller tavs eventdrop; stop nye risikofyldte mutationer, papir for verificeret D-ejede kort fortsat muligt. |
| C23 | O04 B retur komplet og ny klargøring | D-kasse først efter sync+surrender; ingen auto-ledig i P, næste grant har ny generation. |
| C24 | Legacy D, parallel Stable/Beta eller ukendt DB-version | Må ikke skrive i portalaktiveret kartotek uden kompatibel vagt; isolation/migration gate før åbning. |
| C25 | Fysisk aflevering committer før online gennemgå/behold | D afviser anmodning for afsluttet lån; ingen completion, ingen ny reservation; P viser afvist efter commitresultat. |
| C26 | Online fysisk retain committer før samtidig fysisk aflevering | D gemmer én gennemgang på samme lån, ny cyklusrevision; fysisk return genvaliderer, ingen dobbelt gennemgang eller mistet update. |
| C27 | Stale fysisk tildeling, ændret revision eller forkert låner/scope | P afviser kendt stale/fremmed scope; D afviser ved apply selv hvis P-snapshot var frisk; ingen mutation. |
| C28 | Kort genudleveres fysisk til samme eller anden person | Ny låneidentitet; gammel anmodning kan ikke anvendes på nyt lån, gammel projektion fjernes ved opdatering/revokation. |
| C29 | D slukket / netbrud efter P har gemt fysisk retain-anmodning | P viser holdbart afventende, ingen ny completion eller statistik; efter genstart/poll D afgør. Papirflow kan fortsætte. |
| C30 | D commit af fysisk retain eller afvisning, resultatkvittering tabt | Retry med samme ID/hash giver tidligere resultat uden ny mutation, også efter genstart; P må ikke genåbne afsluttet lån. |
| C31 | Genforsøg med ændret payload / to særskilte anmodninger på samme revision | Samme ID med ændret payload afvises; to ID'er med samme forventede revision kan højst anvendes én gang; ingen automatisk remap til ny revision. |
| C32 | Digital Aflever trykkes på fysisk kort eller manipuleret return-kald med complete=true | Vis “Kortet er udleveret fysisk, aflever det fysiske kort til distriktstjeneren”; server afviser, ingen køanmodning, completion eller return. |
| C33 | Gruppeassistent/gruppetjener prøver delegation eller andre gruppers personfiltre | Samme egen-gruppe-læse-/forslagsret, ingen fremmede personfiltre/handlinger, men godkendte samlede menighedstal vises; gamle-kort-tærskel fra D. |
| C34 | IB valgt adresse, fri note, sletning, stale adresse og flag fra | Gyldig listeadresse auto-godkendes og vises som ny i D efter sync; note og sletning afventer admin; stale/fremmed/dublet afvises; flag fra ingen IB-behandling eller afledt læk. |
| C35 | Mailkode/recovery-session uden ny passkey | Kun verificeret invitation/recovery, ingen beskyttet adgang; ny passkey og normal autorisation kræves, ingen OTP-loginfallback. |
| C36 | Begge HAOS-apps kører, separat appnedbrud eller fælles hostgenstart | 24 h syntetisk parameter, test separat og fælles fejl, revokation/fail-closed; intet automatisk TTL-reset eller reservationsrelease. |

Supplerende begrænset abstrakt statisk tilstandsgennemgang i JavaScript: 55 nåelige tilstande og 317 overgangskanter i en enkeltkortmodel med op til to generationer (D kasse/fysisk/frosset, P ingen/klar/lån/pending/lukket; grant, ack, return, import, surrender, annullering, papirudlevering efter release og ny klargøring). 186 kanter modellerer gammel grant/ACK/surrender som afvist eller idempotent uden stateændring. 0 tilstande med D-udleveringsret samtidig med P-claim/aktiv eller pending digital reservation. Tabt besked og genstart med intakt durable state er modelleret som uændret state. Modellen forudsætter de dokumenterede atomiske transaktioner og generationstjek; ingen fuld event-, multikort-, clock-, guard- eller restoremodel, og gentagelser/guards behandles også kvalitativt ovenfor. Ikke en formel verifikation af implementering, runtime-test eller POC. Reproducer model og udvid med generations-/epoke-/restore-fault-injection i A05/49–54. Konstruktionskrav og sikkerhedsargument i §4, ikke påstand om at eksisterende kode er sikker.

## 10. Ejerbeslutninger og åbne betingelser

| ID | Status / næste skridt |
| --- | --- |
| O04 | **Besluttet B i Drive 11.12.2026:** kasse efter bekræftet aflevering, sync og sikker surrender/release; ingen auto digital pulje. Alternativ A dokumenteret, ikke aktiv. A05 skal afspejle beslutningen. |
| O06 | **Udskudt til POC** (Drive 11.12.2026): første HAOS forventes at køre D og P døgnet rundt. Behold §6's 24 h alene som konfigurerbar syntetisk testparameter, 30 s poll/60 s online revoke/60 s skew og RPO/RTO som forslag. Afklar endelig grænse og nødstopansvar efter A61, før reel drift; ingen automatisk frigivelse. |
| O07 / G03 | Gratis Tunnel kun syntetisk POC. EU/overførselsvilkår og aktiv proxy fortsat uafklarede, inkl. uafhængig trustmodel. Valg af crypto-profil efter POC/review; ingen realdata. |
| O08 / G01,G05,G06 | Udstyr, dataansvar, backup/recovery/overdragelse, RPO/RTO, retention og faktisk pilotbeslutning kræver ejer og eksterne godkendelser. Hvem kan fysisk fence gammel host, hvordan uafhængig restorejournal beskyttes, og hvordan HAOS hel-restore opdages skal verificeres. |
| O01 | **Besluttet A:** samme afgrænsede læse-/forslagsrettigheder i egen gruppe for gruppetjener og gruppeassistent, ingen yderligere delegation. A05/09. |
| O02 | **Besluttet A:** egen gruppes relevante forkynder-/kortoplysninger; almindelig samlet menighedsstatistik som LTM-forsiden; ingen personhenførbare filtre på andre grupper; gamle-kort-tærskel følger D. A05/69. |
| O03 | **Besluttet:** valideret adresse fra eget korts liste auto-godkendes og vises som ny registrering i D; fri note adminvalideres, sletning godkendes. G02 og flag fra består. A05/65/66/68/71. |
| O05 | **Besluttet:** egen fysisk tildeling online med kort/S-12, kun gennemgå/behold som D-autoriseret låneanmodning; digital aflevering af fysisk lån afvises uden mutation. A05, jf. §5. |
| B02-opfølgning/G04 | **Besluttet A:** mailkode kun verificeret invitation/gendannelse; ny passkey før følsom adgang. G04 og mobil/recovery-POC stadig åbne; ingen almindeligt mail-OTP-login. |

**Uløste design-/driftsforhold:** (1) backup-rollback/kloning uden uafhængigt nyere bevis kan ikke løses med lokal DB alene, (2) fysisk udlevering uden for LTM kræver organisatorisk kontrol, (3) offline revoke begrænses af friskhed, (4) diskdestruktion kan miste usynket historik trods normal crash-RPO 0, (5) aktiv proxy og EU samt IB/godkendelser, (6) endelig JOSE-profil, korrekt key bootstrap, HAOS storage/guard og buildintegration skal verificeres. Ingen af disse skjules som bestået sikkerhed. G01–G06 er fortsat åbne; syntetisk udvikling kan fortsætte.

### Følgeændringer i tidligere noter (sporbarhed til A05)

A02/A03 er historiske, integrerede noter og ændres ikke i denne opgave. Følgende nyere ejerbeslutninger har forrang for de berørte krav; A05 skal dokumentere sporbarhed og kontraktdelta uden at ændre øvrige gates.

| Tidligere krav | Nødvendigt delta i A05 og kommende tests |
| --- | --- |
| A02 M04/M06, O05 og rollematrix; A03 datafortegnelse, R01/R08/R11/R20/R22, S01/S03/S05 | Egne aktive fysiske kort/S-12 bliver tilladt med frisk, versionsbundet låneprojektion. Fysisk retain er D-anmodning, ikke P-event; særskilt pending/resultat/dedup og returafvisning. Ingen claim/reservation, ingen ekstra adgang til andres kort. |
| A02 M08/O01/O02; A03 rollematrix, R02/R14/R22, S01/S08 | Ens læse-/forslagsbeføjelser, egen gruppes relevante status, almindelig samlet menighedsstatistik uden personhenførbare fremmede filtre, D-tærskel og fortsat disclosure-kontrol. |
| A02 M07/O03/G02; A03 R17/S06 og IB-dataflow | Auto-godkend valideret listeadresse med synlig ny registrering i D, note kræver adminvalidering, sletning kræver godkendelse; konflikt/dublet/stale adresse afvises, flag og særskilt G02 uændret. |
| A02 M05/O04; A03 R09/R10/R12/S04 | Valg B allerede indarbejdet; ingen ændring af eksisterende digitale reservationsmodel eller retur til kassen efter sikker afstemning. |
| A02 M09/M10; A03 R03/R04/S02/O07 | B02 A afløser åben recovery-afvejning: mailkode kun verificeret invitation/gendannelse, ny passkey før følsom adgang; G04 og POC uændret. |
| A02 M12–M14/O06; A03 R11/R12/R15/S05/S07 | Forventet døgndrift af begge HAOS-apps; 24 h alene syntetisk parameter, endelig friskhedsgrænse efter A61. Særskilte appfejl, fælles genstart, stale access og revokation testes. |

## 11. Krav til A05, A06, 61 og senere arbejde

| Opgave | Konkret handoff |
| --- | --- |
| A05 | Versionerede schema/events, stabile installation/peer/epoke/kort/loan/event-/operation-ID'er, generation og per-objektrevision, strømsekvens og ack/watermark, idempotens/hash og resultat/fejlsemantik; eksplicit state machine med O04 B, annullering før grant, claim/retain/return/revoke/surrender/release og tombstone, crash-/restore-/guardsemantik og kompatibilitet. Felt-/rolle-/objektscope efter O01/O02, versioneret autorisationsfriskhedsbevis med fysisk låneprojektion, O05 fysisk retain-anmodning med stabil ID/hash, forventet låne-/cyklusrevision, pending/committed/rejected-resultat, D-validering og dedup før svar, eksplicit afvisning af fysisk digital return, IB-auto-godkendelse/ny registrering og særskilte note-/slettesager efter O03, B02-recovery-scope og S-13 mapping. Medtag normale, stale, race og tabt-ack-eksempler (§9 C25–C36). Indarbejd følgeændringer til A02/A03 ovenfor; ingen implicit udvidelse af scope eller lukning af eksterne gates. POC-afhængig crypto envelope holdes som versioneret syntetisk profil, ikke produktionsgodkendt; bind signatur/session/retning/version og replayjournal. |
| A06 | Opret kun godkendt afgrænset struktur, syntetiske fixtures, separat smoke/CI, dependency locks og package allowlists. Kontrollér build-kontekst og at portal/shared kun følger relevante pakker, ingen testdata/hemmeligheder i release, Stable/Beta separeres. Verificér eksisterende Desktop-regression, målrettet SQLite-transaktions-/restorevagt og path/HAOS kompatibilitet efter implementering. |
| 61 | Gratis Tunnel + valideret origin, lokale listenergrænser, mTLS-parring og uafhængig nøglefingerprint; JOSE POC, RFC-testvektorer, begge retninger, login/sessionbinding, forkert nøgle/signatur/tag/alg/version/nonce/replay, cache/log/metadata/filer, manipuleret HTML/JS og ærlig vs aktiv proxy; fysisk iOS Safari/Android Chrome og PC WebAuthn, verificeret mail-invitation/recovery uden følsom adgang før ny passkey, syntetisk mailmulighed, separat appnedbrud, fælles HAOS-genstart, netbrud, 24 h testparameter og fail-closed, EU-vilkår og residual. Endelig O06-grænse efter A61. Dokumentér hvad der ikke kan garanteres; ingen realdata/køb. |
| 18–25, 66 | D adapter, vagt på alle lokale skriveveje, holdbar sync, cursor/dedup, autoritativ historik, netbrud og afstemning. |
| 65, 66, 68, 71 | IB-model/API, sync, mobil og D-indbakke/gruppeadministration; særskilt G02 og serverflag, auto-godkendt valideret listeadresse som ny registrering, manuel note-/sletteafgørelse, objekt-/sagsversioner, returdestination må ikke afhænge af godkendelse. |
| 43–48, 49–54/72, 57–60 | HAOS/Docker, physical platform/build/recovery og storagebeskyttelse; alle C01–C36 og A03 R01–R23, 126 fiktive personer/6 grupper/180 kort, fault injection, målt RPO/RTO, mTLS/crypto/role/cache/restore tests, eksakt kandidatcommit, papirregression. Dataansvarlig lukker relevante gates, ingen reel pilot eller release før godkendelse. |

## 12. Kilder og status

Teknisk kildetjek 11.12.2026 (produktversioner og konkrete platformsegenskaber genverificeres ved A06/61; ingen påstand om afprøvet implementering):

- K1 [SQLite ATTACH](https://www.sqlite.org/lang_attach.html) og [Atomic commit](https://www.sqlite.org/atomiccommit.html) – multi-DB-atomaritet, main-fil/rollback-journal.
- K2 [SQLite isolation](https://www.sqlite.org/isolation.html), [PRAGMA synchronous](https://www.sqlite.org/pragma.html#pragma_synchronous) – transaktioner og durability.
- K3 [SQLite Backup API](https://www.sqlite.org/backup.html) – snapshot af én DB; flere vedhæftede D-moduler kræver fælles lock.
- K4 [FastAPI deployment concepts](https://fastapi.tiangolo.com/deployment/concepts/) og [Uvicorn deployment](https://uvicorn.dev/deployment/) – procesmodel.
- K5 [HAOS app configuration](https://github.com/home-assistant/developers.home-assistant/blob/master/docs/apps/configuration.md), [How apps work](https://contributors.home-assistant.io/apps/how-apps-work/) – arkitektur, startup, watchdog, mounts.
- K6 [py_webauthn](https://duo-labs.github.io/py_webauthn/) og A03 K10/K11 – WebAuthn, recoverybegrænsning.
- K7 [RFC 7515](https://www.rfc-editor.org/rfc/rfc7515.html), [RFC 7516](https://www.rfc-editor.org/rfc/rfc7516.html), [joserfc](https://jose.authlib.org/en/), [jose](https://github.com/panva/jose) – standardformater og POC-biblioteker; ingen audit- eller interoperabilitetspåstand.
- K8 [RFC 9180](https://www.rfc-editor.org/rfc/rfc9180.html) – alternativ hybridkryptering, ikke valgt profil.
- K9 [Cloudflare origin parameters](https://developers.cloudflare.com/tunnel/reference/origin-parameters/) og [HTTPS origins](https://developers.cloudflare.com/tunnel/troubleshooting/https-origins/) samt A03 K6–K9 – TLS-verifikation, region-/proxybegrænsninger.
- K10 [age](https://github.com/FiloSottile/age) – kandidat til standardiseret krypteret backupformat, oprindelsesverifikation separat.

Statisk review: alle 23 risici, otte sikkerhedskrav, otte tillidsgrænser, O01–O05/B02-ejerbeslutninger og udskudt O06, 36 fejl-/normalforløb (24 oprindelige og 12 målrettede koordinatorrevisionsscenarier C25–C36), tidligere begrænset abstrakt modelkontrol, datakilder og lokale mutationsgrænser gennemgået. C25–C32 er en kvalitativ revisionskontrol af fysisk låneautoritet, race/retur, stale revision, genudlevering og resultatdedup; C33–C36 dækker grupper, IB, recovery og O06. Den tidligere digitale abstrakte model er uændret og er ikke en modeltest af den nye fysiske anmodningssti. Ingen POC, runtime-, fysisk platform-, regression- eller sikkerhedstest er udført; ingen påstand om bestået implementering. Kun dette dokument tilføjes, ingen kode/DB/kontrakt/workflow/prototype/Drive/installation/merge/release. Afventer koordinatorens godkendelse og integration.
