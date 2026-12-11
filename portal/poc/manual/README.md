# LTM A61 – manuel syntetisk testportal

**IKKE produktion.** Separat proces, intet Desktop/portal-runtime, ingen database, ingen persondata, ingen ekstern tunnel, ingen release. Alle identiteter, challenges, JOSE-nøgler, sessioner og proxy-captures er i RAM; TLS-filer ligger i en tilfældig privat tempmappe. Ingen produktionsdomæner eller credentials. A61-profil og eksisterende låste testafhængigheder genbruges. B62/B12 implementeres ikke her.

## Start på Mac

Forudsætninger: Python 3.13 (`python3.13`), Node 22/npm, Git, adgang til pakkeinstallation. Fra repo-root på den aftalte featurebranch:

```sh
git fetch origin feature/ltm2-a61-manual-poc
git switch feature/ltm2-a61-manual-poc
bash portal/poc/manual/start.sh
```

Scriptet laver egen venv i manual/.venv ved første start og installerer kun A61's eksisterende testbiblioteker og jose i portal/poc/node_modules. Ved fejl installér på ny efter at have fjernet den særskilte venv. Der kræves tilgængelige wheels til din platform; ingen fallback til produktionsmiljø. Standard er kun 127.0.0.1. Terminalen viser READY med `url`, `rp_id`, `gate`, `jose_fingerprint`, `ca_sha256`, `ca_file`. Hold gate privat; ikke i URL, logfil eller screenshots.

### HTTPS og tillid (Mac)

1. Brug kun en særskilt testenhed/testprofil. Start genererer en unik kortlivet lokal CA og separate edge/origin-certifikater. CA's private nøgle skrives ikke til disk. Origin er loopback med separat verificeret TLS fra proxyen.
2. Åbn kun filen angivet i terminalens `ca_file` (ikke edge/origin-private nøgler), f.eks. `open /den/viste/sti/A61-TEST-CA.cer`. Sammenlign SHA-256 før installation med `shasum -a 256 /den/viste/sti/A61-TEST-CA.cer` og terminalens `ca_sha256`.
3. Importér CA i Nøgleringstilgang (helst login-nøgleringen), markér tillid til SSL for netop den unikke **LTM A61 TEST ONLY** CA efter behov. En CA-tillid kan påvirke andre apps; fjern den efter testen. Følg ikke browserens certifikatadvarsels-bypass. Åbn terminalens HTTPS-URL, typisk https://localhost:8799, i Safari eller Chrome. RP-ID er nøjagtigt localhost. Ved advarsel: stop, kontrollér certifikat, DNS og tillid.
4. Indtast gate og JOSE-fingerprint fra terminalen (uafhængigt af proxyen) i UI. Det er en demonstreret nøglekontrol, ikke en uafhængig integritetskontrol af browserkoden.

### Telefon (eksplicit LAN)

Vælg et isoleret betroet test-Wi-Fi uden port forwarding, gæsteadgang eller public tunnel. Stop loopback-instansen først. Vælg dedikeret DNS-navn, fx ltm-a61.test i lokal DNS; alternativt Mac'ens dedikerede Bonjour .local-navn hvis både telefon og Mac kan resolve det. Ingen produktionsdomæner. Brug et dedikeret testnavn; undgå at oprette testpasskeys til et generelt brugt hostname. IP er Mac'ens aktuelle private Wi-Fi IPv4 (Systemindstillinger → Netværk → Wi-Fi → Detaljer). Eksempel, **erstat IP/navn**:

```sh
bash portal/poc/manual/start.sh --lan --host ltm-a61.test --bind 192.168.1.42
```

DNS skal resolve præcis den valgte IPv4 på Mac og telefon; scriptet kontrollerer Mac. Hvis .local ikke virker på Android, brug lokal DNS .test på et testnetværk og sørg for at enhedens DNS ikke omgår det. Browser/OS kan afvise lokalt RP-ID eller lokale CA'er; registrér fejl, omgå ikke sikkerhedskontroller. IP-literal er ikke RP-ID; åbn nøjagtigt terminalens HTTPS-hostname og port på begge enheder, ikke IP eller localhost på telefon. RP-ID er hostname uden port. LAN binder kun den eksplicitte RFC1918 IPv4 (ikke 0.0.0.0); ingen automatisk firewallåbning. Hvis firewall spørger, tillad kun på isoleret netværk og fjern tilladelsen bagefter. Gate er fælles for denne ene testproces; alle med gate kan registrere og nulstille syntetiske identiteter.

- iPhone: overfør **kun CA .cer** sikkert direkte fra Mac (fx AirDrop), verificér fingerprint via den lokale overførsel/Mac. Installér den downloadede profil i Indstillinger → Generelt → VPN og enhedshåndtering; aktivér fuld tillid for netop test-CA under Generelt → Om → Indstillinger for certifikattillid. Åbn i Safari. Forudsætter understøttelse af passkeys og enhedslås.
- Android: overfør kun CA .cer direkte til testtelefonen. Installer som bruger-CA under Sikkerhed/Privatliv → Flere sikkerhedsindstillinger → Installer certifikat → CA-certifikat (navne varierer). Kontrollér tillid i Chrome; hvis enheden/browseren afviser, stop og registrér det. Aktivér ikke usikker browsermode. Test med understøttet credential manager og enhedslås.
- Brug samme LAN-URL og CA på Mac og mobil; ny proces genererer ny CA, gate og JOSE-nøgler. Registrér separat syntetisk passkey pr. enhed, eller test credential sync hvis den faktisk tilbydes. Ingen garanti for .local/.test på alle browsere; fysisk test er et åbent krav.

## Testforløb

1. Kontrollér HTTPS, WebAuthn og fingerprint med terminalens værdier. Prøv forkert fingerprint først: forbindelsen skal afvises.
2. Opret test-passkey; login via Touch ID/Face ID/PIN eller understøttet authenticator. Oprettelse alene giver ikke login. Log ud og log ind igen. Registrér OS/browser/version og eventuelle fejl.
3. Send testbeskeden. Forvent verificeret signeret/krypteret svar med den browsergenererede tilfældige syntetiske canary. Tryk Vis proxy-observation: request og response er kompakt JWE med fem dele; canary skal ikke findes i de observerede exchange-bodies.
4. Tryk Manipulér, Forkert nøgle, Replay (efter en vellykket besked). Alle skal give DENIED. Proxy-observationen viser de tre afvisninger. Dette er kontrollerede, syntetiske tests, ikke en produktionspenetrationstest.
5. Log ud. Nulstil ved at skrive RESET SYNTHETIC. Alle testidentiteter, sessions, challenges og capturehistorik forsvinder fra den aktuelle proces. Login med tidligere credential skal fejle. Andre faner får afvisning ved næste request; ingen push-revocation. Gentag på Mac og telefon efter behov. Ingen rigtig adresse, navn, mail eller kortdata.

## Oprydning

Stop med Ctrl-C: RAM og tempcertifikater fjernes ved normal afslutning; efter tvungen afbrydelse fjern kun den viste `ltm-a61-manual-...` tempmappe. Fjern netop den unikke A61-test-CA fra Mac Nøglering, iOS installeret profil/certifikattillid, Android brugercredentials; fjern eventuelt overført .cer. Slet kun testpasskeys mærket LTM A61 TEST ONLY/a61-test-* i den relevante credential manager (og eventuelt synkroniserede enheder). En nulstilling server-side kan ikke slette authenticatorens private nøgle. Fjern eventuel test-DNS, firewalltilladelse og særskilt manual/.venv hvis ønsket; behold andre projekters data. Luk browserfaner. Intet tunnelsetup.

## Tillidsmodel og begrænsninger

- Genbruger A61 `profile.py` Receiver, joserfc ES256 JWS indeni ECDH-ES/A256GCM JWE, py_webauthn, browser-jose og Web Crypto ikke-eksporterbare private nøgler. Server-side engangschallenges, krævet UV, RP/origin, discoverable credential/account binding, klientnøgler bundet til loginchallenge, TTL, RAM-replay og responsekorrelation. Browserens canonical encoding gælder kun lukket syntetisk ASCII-fixture, ikke generisk JCS.
- Lokal gate og syntetisk selvregistrering er bevidst kun test. Registrering, login-assertion, gate, sessionshandle og logout er synlige for TLS-proxy; kun den signeret-krypterede loginchallenge og exchange-bodies har den ekstra kryptering. Ingen produktions-preauth, invitation/recovery, rate-limit, holdbar dedup, key lifecycle eller fuld sessionsprotokol; B62/B12 er særskilte opgaver. 120 s challenge, 30 s envelope og 15 min session er testparametre. Synkronisér enhedernes ur; profilen har streng tidskontrol. Logout/reset revokerer RAM-state, ikke hardwarecredential.
- Proxyen afslutter TLS og genopretter verificeret TLS til loopback-origin. Den kontrollerede observation gemmer kun exchange-bodies/status i RAM (maks. otte), ikke cookies/gate/logintrafik. Den er i samme testproces som origin, ikke en isoleret angriber. Ciphertextvisning beviser kun fravær af den browsergenererede syntetiske canary i de observerede bodies ved normal proxy; headers, trafikmønstre, JS og metadata er ikke skjult. En aktiv proxy kan erstatte HTML/JS, læse klartekst og ignorere fingerprintcheck eller misbruge WebAuthn og non-exportable keys. Se eksisterende A61 aktiv-proxy Chromium-test. Ingen påstand om E2EE mod aktiv proxy eller produktionssikkerhed. Uafhængig klientintegritet og G03 er åbne.
- Lokal CA-installation er en midlertidig trust bootstrap, ikke en produktions-TLS-model. Test kun på isoleret netværk og egne enheder. Ingen offentlig eksponering eller virkelige data.

## Automatiseret verifikation

Fra repo-root efter installation (egen venv; CI bruger eksisterende A61-miljø):

```sh
cd portal/poc
manual/.venv/bin/python -m playwright install chromium
manual/.venv/bin/python -m unittest manual.test_manual -v
manual/.venv/bin/python -m unittest discover -p 'test_*.py' -v
```

Automatiseret test bruger faktisk subprocess/startup, TLS-validering, Chromium med ephemeral SPKI-trust og CDP virtual authenticator, mobil viewport, forkert fingerprint, register/login/logout/reset, exchange/negative/proxy, route-isolation. SPKI-undtagelsen er kun i testharness; brug ikke certifikatbypass fysisk. Se workflow **LTM A61 synthetic POC** på branchens præcise HEAD for faktiske resultater. Fysisk Mac/iPhone/Android, DNS, certifikatinstallation, passkey-manager, biometrisk UV og LAN er ikke automatisk verificeret og skal afprøves af ejer. Ingen integration, Drive eller release.
