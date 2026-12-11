# A02 – MVP og afgrænsning: lokal HAOS-pilot

**Grundlag:** develop-2.0.0, commit `cf4fb66451af71ab8710c82e80af4f7646135d64`. A01 er godkendt i udviklingsplanen og integreret; se [A01-inventory.md](A01-inventory.md). A02 er en konceptuel kravspecifikation til koordinatorens godkendelse, ikke en implementeret funktion, juridisk godkendelse eller versioneret API-/databasekontrakt.

## 1. Kildehierarki og sporbarhed

Kildekontrol 11.12.2026: AGENTS.md, A01, de relevante faner i den seneste udviklingsplan og koncept/beslutninger. Nyere, konkrete beslutninger og opdaterede opgaver går foran ældre koncepttekst. Beslutninger B01–B07 har vedtagne hovedvalg, selv om beslutningstabellens statusfelter stadig står åbne; B08 er ikke afgjort. Demoen er UX-reference med syntetiske data, ikke bevis for backend, sikkerhed eller drift. Den offentlige prototype kunne ikke åbnes under A02; dens dokumenterede status af 11.12.2026 er brugt. Ingen private dokumentlinks, demohemmeligheder, navne eller installationsoplysninger gengives her.

| Kildereference (ID i udviklingsplan/koncept) | Bindende hovedvalg for MVP | Krav nedenfor |
| --- | --- | --- |
| B01; 02, 64, afleveringsflow i fase E | Papir og digitalt sideløbende; selvbetjent tag, direkte aflevering og separat behold. | M01–M06 |
| B02; 12, 14–15 | Passkey først; engangskode ved første opsætning/passkey-problem, adminstyret gendannelse. | M09–M10 |
| B03; 13, 63 og Desktop-kontoadministration | Mail fra godkendt afsender; invitation, mail, aktivitet, status og deaktivering fra lokal forkynderliste. | M09–M10, M13 |
| B04–B05; arkitekturbeslutning 11.12; 43–48, 61–62 | Local Server på HAOS først; separat DB, eget domæne, gratis tunnel + ekstra indholdskryptering til POC; ingen indgående hjemmeport. | M12–M14, G01–G04 |
| B06; 18, 19–25 og udvidet sync | Portalhistorik ved slukket Desktop, begrænset adgangsfriskhed, holdbar og konfliktkontrolleret sync. | M02–M06, M12–M14 |
| B07–B08; 57–60 | Frivillig, godkendt lokal pilot (3–5 deltagere, 4 uger); offentlig release kræver ny beslutning. | G05–G06 |
| 09, gruppeportal og Desktop-gruppeadministration; koncept Ø01 | Fire roller, egen gruppe inkl. papirbrugere, menighedsaggregater, ingen selvopgradering/andres kortdetaljer. Forslag og handlinger på andres vegne er åbne. | M08, O01–O02 |
| IB-opgaven, 02 og demo D02; admin-indbakke | Betinget IB, adresse/fri note, dato, godkendelsesstyret sletning. | M07, G02, O03 |
| Mobilkrav i fase E og demooversigt | S-12, kortlås, kortvisning, rotation, Maps, mobil/PC, valgfri hjemskærmsgenvej og push. | M03–M04, M07, M11 |
| 49–54, 72 og 57–60 | E2E-, sikkerheds-, platform-, belastnings-, backup- og regressionsgate før pilot. | G01–G06 |

Konflikter afklaret: Ældre koncept/salgstale beskriver kun administrativ udlevering og anmodning om aflevering; B01 erstatter dette for digitalt reserverede kort. Ældre privatlivsafsnit udelukker IB fra første version; nyere plan inkluderer IB som **betinget, server-side deaktiveret som standard**, ikke tilladelse til virkelig behandling. Ældre koncept om Desktop som eneste udlånsautoritet erstattes af B06 og A04-planen for eksplicit reserverede digitale kort. Ældre forslag om fast adgangskode/MFA erstattes af passkey/OTP. Ældre beskrivelser af flere hostingplatforme er fremtidige spor; HAOS er første mål. D01–D06 er demoarbejde, ikke ekstra MVP-backendopgaver. Antal 60 i ældre koncept er afløst af den reviderede plan på 72 opgaver.

## 2. Scope og ufravigelige invariants

Desktop fortsætter med papir, lokalt kartotek, administration, rapporter og S-13. Portalen er frivillig browseradgang på mobil/PC uden tvungen installation eller portalkonto. Lokal HAOS-portal har egen service og DB, og kan føre digitale hændelser med Desktop slukket. Lokal Docker-pakning understøtter HAOS-arbejdet; selvstændige andre installationer er ikke pilotkrav. Ingen direkte internetadgang til Desktop-DB, HA-administration eller eksisterende Desktop-API.

Følgende gælder for alle brugerrejser, ikke kun UI:

- Præcis én autoritativ aktiv tildeling pr. kort; et digitalt reserveret kort kan ikke fysisk udleveres, heller ikke ved nedetid, import eller direkte kasseudlevering. Papirflow må ikke afhænge af portalens tilgængelighed for ikke-reserverede kort.
- Identitet via stabile lokale ID'er, særskilt portalkonto, servervalideret aktør, rolle, gruppescope, tildeling og revision. Ingen tilladelse alene fordi en klient viser en knap, kender et ID eller er gruppetjener.
- Hver succesfuld mutation er holdbart gemt på den autoritative side før kvittering. Ukendt resultat markeres som uafklaret, ikke som succes eller sikker afvisning. Genforsøg må ikke skabe en anden tildeling/gennemgang. Ingen tavs overskrivning.
- Beskyttet indhold kræver aktuel autorisation og friskhed. Afvis som standard ved tvivl; ingen offentlig kortfil, beskyttet offline-cache, følsom URL/log eller direkte klientadgang til fuldt kartotek.
- Syntetiske data under hele udvikling, POC og test. Reelle personoplysninger (også konti/grupper og metadata) først efter alle relevante godkendelser. Ingen husstandsstatus eller registrering af enkeltbesøg.

### Konceptuelle kortplaceringer (A05 fastlægger konkret state machine)

| Placering | Tilladt ejer/brug | Synlighed i ledige digitale kort |
| --- | --- | --- |
| I kassen | Desktop; fysisk udlevering/mappeskift som hidtil | Nej |
| I mappen | Desktop; fysisk udlevering | Nej |
| Klar til digital udlevering | Eksklusiv reservation til portal, bekræftet og aktiv | Ja |
| Udleveret fysisk | Aktivt fysisk lån; Desktop | Nej |
| Udleveret digitalt | Aktivt digitalt lån; portalens autoritet under reservation | Nej |
| Under opbygning / arkiveret / slettet | Ikke udleverbar | Nej |
| Afstemning / reservation uafklaret / nødstop | Sikker blokering, ikke ny udlevering | Nej |

Markering i Desktop er ikke i sig selv bevis for vellykket overdragelse. Ved tilbageføring til papir skal portaladgang og reservation afstemmes før fysisk udlevering. Efter digital aflevering er adgang til den gamle tildeling straks lukket. Destination (digital pulje igen eller kasse efter afstemning) fastlægges i O04; indtil da er en ikke-afstemt reservation blokeret for papir, og ingen automatisk genudlevering antages. Kortlås i mobilvisning er en gestus-/scrollfunktion, ikke en reservation eller sikkerhedsgrænse.

## 3. MVP-brugerrejser og acceptkriterier

Krav-ID'erne er lokale sporbarheds-ID'er for A02, ikke API-navne. Hver række har normalforløb, afvisning og fejl-/recoveryforløb. Test med to fiktive grupper A/B, brugere P1/P2 i A og P3 i B, en papirbruger P4 uden konto og kort T1/T2/T3. Ingen virkelige personer eller adresser.

| ID / brugerrejse | Normal drift – observerbart resultat | Afvisning, fejl og genopretning – observerbart resultat |
| --- | --- | --- |
| M01 – Papir og opt-in | Portal er slået fra på ny Desktop-installation. Admin kan oprette og udlevere papirkort til P4 uden mail/konto, lægge i mappe, aflevere og registrere gennemgang. Eksisterende historik og S-13 opdateres som før. | Med HAOS/tunnel slukket fungerer papir for ikke-reserverede kort. P4 skal ikke oprette portalbruger. Forsøg på papirudlevering af digitalt reserveret T1 afvises også via alternativ lokal skrivevej. Slukning af portal frigiver ikke T1 tavst. |
| M02 – Klar digitalt | Admin vælger frit T1 til digital pulje i Desktop; efter bekræftet reservation er det synligt som klar digitalt, aldrig samtidig i mappen. Admin kan tage et ledigt kort ud af puljen efter sikker afstemning. | Afvis aktivt lån, arkiveret/planlagt/slettet kort, uafklaret reservation, konflikt og gentaget/stale skift. Ved netbrud midt i overdragelse: synlig afventende status, ingen papir- eller digitaludlevering uden bekræftet ejer. |
| M03 – Ledige kort og selvbetjent tag | Logget ind P1 ser kun udleverbare digitalt reserverede kort med grænse, nr/navn, område, antal besøg, godkendt IB-tal hvis aktiveret, sidste gennemgang og relevante udleveringsdatofelter. Ingen vejnavne, husnumre, IB-detaljer, tidligere låner eller direkte fil-URL. P1 tager T1 uden admin-godkendelse og får kvittering samt egen kortvisning. | To samtidige tag fra P1/P2: præcis én vinder; taber ser opdateret liste. Stale liste, uautoriseret bruger, direkte ID-forespørgsel og kort i mappen afvises. Tabt kvittering: afstem og gentag sikkert, ingen dublet. Ingen adresse i respons, HTML, kortlag eller skjulte payloads før tildeling. |
| M04 – Mine kort, S-12 og visning | P1 ser egne aktive digitale kort med sidste gennemgang, udleveringsdato og beregnet tid siden udlevering/cyklus. Tom liste har tomtilstand. Kort, S-12 for-/bagside med godkendt indhold, stor visning og tilbageknap, intern pinch/pan, rotation og kortvarigt rotationsbanner fungerer på iOS/Android og PC. Kort er låst mod utilsigtet zoom som standard, scroll passerer det, zoomforsøg viser advarsel; oplåsning aktiverer kortzoom. Navigér til åbner distriktets geografiske placering, ikke IB. | P2/P3 kan ikke læse T1 via direkte URL/API, inklusive S-12/filer. Ved udløb, aflevering eller tilbagekaldelse lukkes visning og ny hentning; ugyldig session, kortversion eller netfejl viser sikker fejl/ny login. Ingen uautoriseret cache eller detaljer fra fallback. IB slået fra må heller ikke lække via S-12 bagside. |
| M05 – Aflever direkte | P1 vælger Aflever; gennemgået er valgt som standard, kan fravælges. Bekræftelse viser korrekt kort og valg. Portal gemmer afsluttet tildeling og evt. én gennemgang uden godkendelse; adgang ophører. Kvittering adskiller gemt i portal fra synket til Desktop. | Afvis andres, afsluttet, tilbagekaldt eller stale tildeling og ugyldig dato. Ved timeout/refresh må resultat afstemmes; gentag samme handling uden dobbeltgennemgang. Hvis gennemgået fravælges, registreres ingen gennemgang. Synkronisering må ikke genåbne adgang. |
| M06 – Meld gennemgået og behold | Separat tydelig handling (ikke aflevering). P1 registrerer én gennemgang; samme aktive tildeling fortsætter med ny cyklusstart og opdaterede tidsfelter. Efter sync repræsenteres dette som eksisterende retain-semantik i S-13. | Afvis forkert ejer, afsluttet lån, tidligere end cyklus eller stale version. Samtidig aflevering/behold af samme revision giver én konsistent orden eller konflikt, ikke dobbeltgennemgang. Tabt kvittering genafstemmes. |
| M07 – IB (betinget) | Med flag til og syntetiske data: P1 ser IB på eget tildelte kort, foldbar Administrér IB og stor IB-visning uden rotationsbanner. Adresseforslag fra eget kort (op til fem i demo-UX), fri note til admin, dato i dag som standard, tilladt datoredigering uden særskilt godkendelse. Ny adresse/note når admin-indbakke; admin kan verificere, godkende, afvise eller omsætte note til korrekt adresse uden dublet. Sletteanmodning har afventende status; først admin-godkendelse fjerner posten, afvisning bevarer den. | Flag fra blokerer alle IB-læsninger/-skrivninger og afledte felter/print/cache. Afvis fremtidig dato, dublet, forkert kort/adresse, fremmed bruger, gruppeansvarlig uden egen tildeling og direkte sletning. Stale edit/sletning eller afbrudt sync markeres til afstemning; behold post indtil godkendelse, aldrig tavs sletning. Indsendte sager overlever genstart og kan behandles efter aflevering uden at åbne adgang igen. O03 afklarer behandlingsregler. |
| M08 – Roller og gruppeoversigt | Fire serverhåndhævede roller. Gruppeassistent/gruppetjener ser egen gruppe inkl. P4, relevante statusser, kortnumre, alder, gamle kort, søgning/filtre. Admin styrer grupper, roller, tærskel og konti. Gruppeportal viser egne gruppetotaler og tilladte menighedsaggregater: dækning, besøg, kø, gennemgangstid, lager, månedsgraf og øvrige aftalte statistikker. Forslag til ny forkynder går til admin, ingen automatisk invitation/rolle. | P1 ser ikke gruppeoversigt uden rolle. Gruppe A kan ikke se personliste, kortdetaljer eller IB i gruppe B eller andres IB i A. Rolle-/gruppeskift håndhæves på næste autoriserede kald; stale/ukendt scope afvises. Tom gruppe fungerer; papir/digital tælles én gang, ingen rangliste af personer. Forslags- og handlebeføjelser afgrænses i O01–O02. |
| M09 – Invitation og mail | Admin opretter portalkonto knyttet til eksisterende lokalt ID fra forkynderlisten, registrerer mail og sender kortlivet engangsinvitation fra godkendt afsender. Brugeren gennemfører første login; admin ser status/seneste aktivitet og kan geninvitere. | Afvis selvregistrering, forkert/udløbet/brugt link, dobbelt kontobinding, uautoriseret invitation og deaktiveret konto. Mailfejl giver synlig status og sikker gensendelse uden at efterlade flere gyldige invitationer. Ingen kort-/IB-data i mail, URL eller logs; hemmeligheder kun lokalt. |
| M10 – Passkey, OTP, gendannelse | Første opsætning og login med passkey på iOS/Android, alternativ kortlivet engangskode ved første opsætning eller passkey-problem; adminstyret gendannelse, nulstilling og ny passkey. Logout afslutter session. | Afvis genbrugt/udløbet kode, forkert origin, replay, brute force, kontoopslag ved fejl, sessionsmisbrug og deaktiveret konto. Nulstilling invaliderer gamle sessioner/legitimationsmidler; mailnedetid giver fejl uden sikkerhedsbypass. Ingen fast adgangskode som standard. |
| M11 – Frivillig push og hjælpetekst | Bruger vælger aktivt push til/fra; generisk besked om at åbne portalen, ingen navn, adresse, kortnummer, IB eller personhenførbare oplysninger i beskeden. Hjemskærmsgenvej er valgfri; dansk vejledning og dansk/engelsk grundstruktur, brugbar mobil/PC. | Afvisning af tilladelse, manglende platformstøtte, leveringsfejl eller feature fra påvirker ikke kerneflow. Afmelding/logout/revokation fjerner eller invaliderer abonnement; klik kræver nyt gyldigt scope. Ingen beskyttet service-worker-cache. Leverandør og metadata kræver særskilt afklaring. |
| M12 – Desktop slukket og sync | HAOS kører selvstændigt. Efter etableret reservation kan P1 inden for adgangsfriskhedsgrænsen se kort, tage, beholde og aflevere uden Desktop. Portal gemmer hændelser holdbart; efter genstart og Desktop-sync opdateres eksisterende historik/S-13 én gang. Admin ser seneste sync, kø, fejl og konflikter. | To hændelser overlever genstart; dubletter, uorden, tabt kvittering og forsinkelse må ikke give tab eller dobbeltanvendelse. Konflikt markeres, ingen tavs overskrivning eller frigivelse. Ved overskredet friskhedsgrænse lukkes beskyttet adgang og berørte handlinger; Desktop kan fortsat arbejde med ikke-reserverede kort. |
| M13 – Kontofjernelse og tilbagekaldelse | Admin kan fra LTM deaktivere portalkonto eller tilbagekalde tildeling; når portal modtager og håndhæver ændringen, afvises aktive sessioners relevante adgang, nye hentninger, IB og handlinger. Lokal forkynder og nødvendig historik bevares. | Ved afbrudt forbindelsesvej vises tilbagekaldelse som afventende, ikke som gennemført. Mulighed for lokal portalblokering/nødstop; ellers fail closed ved friskhedsgrænsen. Genparring/restore må ikke genskabe adgang. Allerede hentede kopier kan ikke fjernslettes. |
| M14 – Nødstop, netværk og genopretning | Admin kan stoppe portal/tunnel og revokere sessioner, bevare hændelser til sikker afstemning, se reservationer og fortsætte papirflow. Efter kontrolleret afstemning kan digitale reservationer tilbageføres til papir og portaldata slettes iht. godkendt politik. | Simulér portalnedbrud, netfejl, tabt kvittering og restore af ældre backup. Ingen ukrypteret fallback, ingen tavs frigivelse af reservation, ingen genåbning af revokeret adgang, ingen ubevidst datatab. Uafklarede kort forbliver blokeret til afstemning; normal papiradministration af øvrige kort virker. |

M04: papirbrugeres status kan indgå i egen gruppe uden konto. Om en portalkonto også skal kunne se et fysisk lånt kort som status eller fuldt kort er O05; digital kortadgang til papirudlån er ikke implicit. M05/M06: dato/cyklus-validering skal respektere eksisterende historik, præcis dato- og tidssemantik afklares i A05. M07: almindelig aflevering/gennemgang må ikke gøres afhængig af IB-slettegodkendelse.

## 4. Rolle- og adgangsmatrix (konceptniveau)

J = ja inden for angivet scope og gyldig autorisation; N = nej; B = betinget feature/godkendelse; F = forslag til admin, ingen direkte ændring; Å = åbent, afvis som standard. Roller er eksplicit tildelt; gruppefunktion i lokalt kartotek giver ikke automatisk portalrettighed. Administratorbeføjelser til andre personers data udøves i godkendt lokal administrationsflade, ikke ved generel adgang til andres kort i mobilvisningen.

| Funktion | Forkynder | Gruppeassistent | Gruppetjener | Admin/distriktstjener |
| --- | --- | --- | --- | --- |
| Ledige digitale kort, minimal metadata; tag selv | J | J | J | J |
| Egne aktive digitale kort, S-12, aflever/behold | J | J | J | J |
| Egne IB, indberetning, dato, sletteanmodning | B | B | B | B |
| Se anden forkynders kortdetaljer/S-12/IB via mobilportal | N | N | N | N |
| Egen gruppe: forkynderliste inkl. uden konto, kortnr/status/alder | N | J | J | J (alle grupper lokalt) |
| Gruppeaggregater | N | J (egen) | J (egen) | J |
| Menighedsaggregater, ingen andre gruppers personliste | N | J | J | J |
| Tilføj forkynderforslag | N | F | F | J (lokal validering/oprettelse) |
| Invitér/deaktivér/nulstil andre | N | Å | Å | J |
| Send påmindelser, tildel/aflever for andre | N | Å | Å | J (lokal administration med reservation og audit) |
| Godkend/afvis IB-sletning og behandl indberetning | N | N | N | B (lokal indbakke) |
| Ændr gruppetilknytning, roller, tærskler, reservationer og portalopsætning | N | N | N | J |
| Nødstop/afstemning | N | N | N | J |

Admin kan have egen personlig kortvisning, men administration af hele kartoteket giver ikke automatisk mobiladgang til andres kort. Gruppeassistentens scope er foreløbig samme læse-/forslagsniveau som gruppetjenerens efter eksplicit tildeling; forskelle/delegering afklares i O01. Menighedsaggregater må ikke muliggøre rekonstruktion af andre gruppers persondata, især ved små grupper; A03 afklarer minimering. Enhver ændring af scope kontrolleres også for direkte kald, downloads og cache, ikke kun navigation.

## 5. Fravalg og senere udgivelser

| Uden for HAOS-pilot | Afgrænsning |
| --- | --- |
| Cloud Sync | Senere selvstændig deploy-pakke, region-/leverandør-/databaseprovisionering og samme kontrakttests; ingen central LTM-cloud eller delt DB på tværs af installationer. |
| Windows/macOS-portalservere, øvrige selvstændige hosts | Senere release; eksisterende Windows/macOS Desktop skal fortsat fungere og testes mod HAOS. |
| Native mobilapp, obligatorisk installation og login for papirbrugere | Ingen; browser/hjemskærmsgenvej er tilstrækkelig. |
| Husstandsstatus, beboernoter, besøgslog pr. adresse | Ikke i MVP. Afgrænset IB-adresse/indberetning er ikke generel husstandsregistrering. |
| Fuld online Desktop-database, S-13/fuld historik pr. person i mobilportal | Ikke i MVP. S-13 forbliver i Desktop; kun nødvendige status- og rapportaggregater online. |
| Offline-cache af beskyttede kort/IB og offline browser-mutationer | Ikke i MVP. Offline Desktop er ikke det samme som offline portal eller klient. |
| Fast adgangskode som standard, offentlig selvregistrering, uafklarede delegerede rettigheder | Ikke i MVP. OTP/passkey og adminstyret konto er hovedvalg. |
| Offentlig stable/self-hosted release til andre | B08 afventer særskilt beslutning efter pilot; ingen fælles installationsdomæne til alle. |

## 6. Betingede funktioner og release-gates

Gate betyder dokumenteret forudsætning, ikke en opnået godkendelse. En syntetisk testkandidat kan udvikles mens driftsgates er åbne.

| Gate | Krav før aktivering/udgivelse |
| --- | --- |
| G01 – Reelle data og organisatorisk tilladelse | Afklar relevant dataansvarlig, gældende organisatorisk vejledning, formål, GDPR-grundlag (inkl. art. 6/9 hvor relevant), leverandører, regioner, adgang, retention, backup, beredskab, overdragelse og tilladelse til lokal frivillig pilot. Ingen reelle oplysninger før afklaring og bestået sikkerhedstest. |
| G02 – IB online | Separat dokumenteret godkendelse af IB-behandling, felter, formål, frister og adminarbejdsgang. Server-side flag standard fra, også for tal/afledte felter, med eksplicit autoriseret aktivering. Test M07 med syntetiske data både fra/til. Hvis særskilt IB-tilladelse mangler, er IB ikke en aktiv pilotfunktion; papir/øvrige funktioner må kun anvendes efter G01/G03–G05. Ingen påstand om at IB er godkendt. |
| G03 – Tunnel, EU, aktiv proxy | Gratis tunnel + ekstra autentificeret browser/portal-kryptering er POC-valg, ikke godkendelse af drift. Valider origin/TLS, nøgleparring, anti-replay, no-store, neutral sti, ingen følsom URL/log, ingen nøgler hos proxy. Test normal TLS-afsluttende proxy med syntetiske data; aktiv proxy kan ændre leveret frontend og se metadata. Gratis tunnel garanterer ikke EU-behandling. Uafklaret EU-krav eller uacceptabel aktiv-proxy-risiko blokerer reelle data; intet automatisk fald tilbage til ukrypteret payload. |
| G04 – Mail og push | Godkendt mailudbyder, afsender, regionale/databehandlervilkår, levering/fejl, sikker OTP og invitation. Push er individuelt opt-in og kan være helt slået fra; særskilt leverandørafklaring (inkl. endpoints/metadata). Hvis mail ikke er godkendt, ingen reel mailbaseret invitation/OTP og ingen pilot med uopfyldt loginforløb. |
| G05 – Pilotkandidat | 49–54/72: E2E, fire roller/objektgrænser, samtidighed og genstart, tilbagekaldelse, backup/restore, sikkerhed, HAOS/Docker, Windows/macOS Desktop, fysisk iOS Safari/Android Chrome og PC. Belastning mindst 126 fiktive forkyndere, 6 grupper og 180 kort, samtidige tag/afleveringer. Mål acceptabel responstid på mål-HAOS; ingen datatab/dobbeltudlevering/læk, ingen uafklarede kritiske/høje fund uden eksplicit afklaring. Eksisterende papirregression og påkrævede pakkeprøver skal bestå på kandidatcommit. Syntetisk installations-/driftsguide og dokumenterede begrænsninger. |
| G06 – Frivillig pilot og offentlig release | Efter G01–G05 (IB/push særskilt betinget) 3–5 frivillige i 4 uger, med papir-alternativ og gruppeansvarlige efter aftale. Evaluer brugbarhed og driftsbyrde; stop hvis nødvendigt. Særskilt B08/releasebeslutning, eksisterende releasepolitik og eksakt verificeret commit. Ingen offentlig stable fra A02. |

## 7. Åbne beslutningspunkter

Disse er ikke nye vedtagne ejerbeslutninger. Default deny/afstemningsblokering er en sikker midlertidig afgrænsning, ikke permanent beslutning. Koordinatoren indhenter svar før relevante implementeringer; A03–A05 kan dokumentere alternativer uden at give ekstra adgang.

| ID | Beslutning / anbefalet minimum indtil afklaring | Senest |
| --- | --- | --- |
| O01 | Skal gruppetjener/assistent have samme faste læse-/forslagsrettigheder eller individuelt delegeres? Hvem må invitere, tilføje direkte, sende påmindelser, tildele eller aflevere på andres vegne? Anbefalet: samme afgrænsede egen-gruppelæsning efter eksplicit tildeling, forslag til admin; øvrige handlinger afvist. | A03/A05, før 09 og gruppeimplementering |
| O02 | Hvilke personfelter, kortnumre, tærskel, aggregater og små-gruppebeskyttelse er nødvendige? Ingen rangering; ikke hele kartoteket. Admin fastlægger tærskel, detaljerede statistiske definitioner afstemmes med Desktop. | A03/A05 før gruppefunktioner |
| O03 | IB: præcise tilladte felter, grundlag/organisatorisk tilladelse, om valideret adresse tilføjes straks eller først efter adminbehandling, fri note som indbakke frem for IB-post, datoredigeringens synkroniserings-/konfliktregler, frister og sletteproces inkl. ved tilbagekaldelse. Anbefalet indtil afklaring: adresse/note til admin, ingen automatisk permanent IB-oprettelse; eksisterende post bevares ved afventende sletning. Ingen reelle IB før G02. | A03/A05, før IB-backend/indbakke |
| O04 | Efter digital aflevering: automatisk tilbage til digital pulje eller kasse via afstemning? Hvordan frigives kort, ved printrevision og nødstop? Anbefalet: aldrig implicit papirfrigivelse; midlertidigt blokeret ved tvivl, A05 fastlægger overgang. | A04/A05 før reservation |
| O05 | Må konto se egne fysisk udleverede kort som metadata eller også fuldt S-12/kort? Anbefalet minimum: ingen ekstra adgang til fysisk låns detaljer før særskilt beslutning; papir uden konto fungerer uændret. | A03/A05 før kortprojektion |
| O06 | Adgangsfriskhed, maksimal nedetid, clock skew og tilbagekaldelsesfrist, hvem der kan udløse lokalt nødstop; fastlæg målelige grænser og sikker afstemning uden at gøre Desktop-online til et generelt krav. | A04/A05 før 18/sync |
| O07 | EU-afgrænsning for tunnel/metadata/krypterede data, aktiv proxy, betroet nøgleparring og acceptabel residualrisiko; mail/push-udbydere og om gratis ramme kan opfyldes. Ingen implicit godkendelse ved POC. | A03–A05, POC 61, før G01–G04 |
| O08 | Faktisk pilotudstyr, dataansvar, drifts-/backup-/overdragelsesansvar, deltagere og dato samt retention. Offentlig udgivelse B08 afventer evaluering. | A03, før 57–60 |

## 8. Krav til A03–A05 og A01-krydstjek

| Opgave | Skal tage højde for |
| --- | --- |
| A03 – persondata/trusler | M01–M14, rolle-/objektgrænser, papirbrugere i gruppeoversigt, minimale ledige/egne kort-projektioner og S-12, IB-flag inkl. afledte data, mail/OTP/passkeys, push-endpoints, eksport/cache/log/backup, retention, revokation, Maps uden IB, EU og aktiv proxy, G01–G04 samt O01–O03/O05/O07/O08. |
| A04 – arkitektur/datakilde | Separat service og DB; Desktop-master for kartotek, portalautoritet på reserverede digitale kort. Eksplicit ejer før tag; lokal adapter, ingen direkte DB-adgang; transaktionel outbox/inbox, holdbar kø, friskhed, nødstop, restore/rollback, portal/desktop-isolation, HAOS og senere hostingadapter. O04/O06/O07. |
| A05 – API/events | Versionerede ID'er, scope, revisioner, tildelings-/reservationshændelser, komplet/retain, dato/cyklus, tilbagekaldelse, gruppe/konto, IB-indbakke og godkendelse; deduplikering, konflikt, kvittering, replay, uorden og minimal krypteret projection. Definér nøjagtig status-/synlighedsmatrix og returregler efter O01–O06. Ingen fælles kontrakt fastlægges her. |

A01-krydstjek: eksisterende loan.issue/loan.finish/create_completion og S-13-semantik er egnet som Desktop-adapterens genbrugspunkt, ikke en ekstern portal-API. Eksisterende in_folder og active_loan er utilstrækkelige alene til M02/M03; alle relevante skriveveje (inkl. import, kortomlægning, undo, restore) må kontrollere reservation. Eksisterende revision/aktivitet er ikke persistent distribueret sync. Profiler er ikke forkynderidentiteter; state_for begrænser felter/moduler, ikke fremtidig egen-gruppe/objektscope. Fuld geo_state og fysisk IB-opfølgning er ikke portal-read-model eller digital godkendelseskø. Record-backup og konti er separate; restore kræver afstemning, så adgang ikke genåbnes. Portalens kode skal isoleres fra eksisterende app/build og pakker; A06 verificerer isolation. Ingen åbenlys uløselig integrationskonflikt identificeret; disse er forudsætninger for kommende arbejde, ikke beståede implementeringstests.

## 9. Verifikation og status

Statisk kravreview på baseline: alle 14 brugerrejser har normal-, afvisnings- og fejl-/recoverykriterier, sporbarhed til B01–B08 og nyere plan/koncept, konceptuel rollematrix, eksplicitte fravalg og seks gates. Modstridende ældre krav er håndteret i afsnit 1; resterende valg er markeret åbne (O01–O08). Ingen fuld applikations-/browsertest udført; live-demo ikke verificeret. Ingen kode, DB, fælles kontrakter, prototype, Drive eller release ændret. Kun dette dokument er leverancen; afventer koordinatorens review og integration.
