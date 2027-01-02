# Ændringslog

## Ikke udgivet

- Ved kortopdeling bevares printpåmindelsen, uden at der også oprettes en opgave.
- Find ledige kortnumre øverst i Opdelingsforslag eller ved nummerfeltet uden at miste indtastninger. Distriktsnavn og distriktsnummer er tydeligt adskilt.
- Søg i lokale trin-for-trin-guider fra toppen af LTM, bl.a. hvordan du ændrer perioden for statistikker på forsiden.

## 1.16.2-beta.1 · 2026-12-31

- Brugere med backupretten kan hente en delvis sikkerhedskopi, når private opgaver spærrer for en fuld backup. ZIP-filen udelader private opgaver uden adgang og deres billeder. Import stopper, hvis den ville fjerne private opgaver, som mangler i filen.

## 1.16.1 · 2026-12-31

- **Daglig brug og opgaver:** Sæt flere kortudleveringer i kø og fortsæt, mens de gemmes. Registrér en gennemgang uden at aflevere kortet. Opgaver tæller først som åbne på forfaldsdagen og kan indeholde genveje til den relevante handling.
- **Forsiden:** Se menighedsnavnet, de næste to vagter og en flerårig historik med zoom, månedsdetaljer, gennemsnitlig udlånstid og planlagte KTM-besøg. Giv roller adgang til tjenesteårets status eller de udvidede statistikker.
- **Distriktskort og IB:** Find ledige kortnumre, brug ens vejlinjer, og få hjælp til genprint af IB-bagsider. Opdel kort med en forhåndsvisning, redigér skel og husfordeling, og vælg nye numre med historikken bevaret på det valgte kort.
- **Indstillinger og brugere:** Indstillingerne er grupperet efter opgave. Brugeres forløb viser de nyeste handlinger øverst og login nederst i hver gruppe. Roller kan få adgang til fuld databackup. I vagtplanen kan ansvarlige søge afløser for egen vagt og gemme flere vagter samlet.
- **Google Drive og læsearkiv:** Drive-deling kan aktiveres under Forbindelser og er slået fra som standard. Læsearkivet indeholder også digitale kort som separate PNG-billeder til offline brug.
- **Home Assistant og PDF:** Appinformationen og standardændringsloggen vises på engelsk med link til dansk. Den indbyggede PDF-læser er opdateret.

## 1.16.1-beta.4 · 2026-12-31

- Vælg en måned i den flerårige historik for at åbne detaljer under grafen. Valget bliver stående ved rulning og zoom, indtil du vælger måneden igen eller vælger en anden.
- Brugeres forløb viser de nyeste handlinger øverst og login nederst i hver gruppe.

## 1.16.1-beta.3 · 2026-12-31

- Forsidens historikdialog har en større graf, en markering frem til næste planlagte KTM-besøg, farver til sammenligning og gennemsnitlig udlånstid pr. måned.
- Udleveringskøen viser status uden en spinner over næste udleveringsdialog, mens køen arbejder.
- Brugeres forløb markerer registrerede login og viser handlinger med ikoner og farver.
- De næste to vagter vises ved siden af grafen over Næste skridt. Gem vagter og luk-knappen ligger øverst i vagtindstillingerne ved rulning.
- Opdateringsbeskeden viser guiden til ledige kortnumre og den større historikvisning.

## 1.16.1-beta.2 · 2026-12-30

- **Daglig brug og vagtplan:** Læg flere udleveringer i kø, registrér en gennemgang og behold kortet, søg afløser for din egen vagt, og se de næste to møder på forsiden.
- **Distriktskort:** Find ledige kortnumre, brug stednavne på tværs af kortvisninger, og få tydeligere hjælp til opdeling og genprint af IB-bagsider.
- **Indstillinger og brugere:** Indstillingerne er grupperet efter opgave. Brugeres forløb viser de seneste registrerede handlinger, og rolleindstillingerne forklarer, hvilke rettigheder en fuld databackup kræver.
- **Google Drive og læsearkiv:** Drive er slået fra som standard og kan aktiveres under Forbindelser. Det lokale læsearkiv indeholder også digitale kort som separate PNG-billeder.
- **Home Assistant:** Beta har sin egen app, egne data og eget login. Appinformationen og den primære ændringslog vises på engelsk med link til de danske noter.
- **Forsidestatistik og opdeling:** Roller kan få adgang til de udvidede forsidestatistikker. I opdelingseditoren kan kortet, der beholder historikken, få et nyt nummer. Adresser ved afrundede yderkanter kan indgå, og editoren viser de adresser, der kræver en rettelse af skellet.

## 1.16.1-beta.1 · 2026-12-27

- **Home Assistant:** Forbered et selvstændigt 1.x-betaspor med egen app, egne data og eget login ved siden af 2.0-betaen.
- **Sikkerhed:** Opdatér den indbyggede PDF-læser.

## 1.16.0 · 2026-12-18

- **Daglig brug:** Find en bestemt forkynders kort, sortér efter kortnummer eller ældste udlevering, og udlevér flere kort til samme forkynder. Kort ude åbner den filtrerede distriktsliste. Hurtige handlinger, opfølgninger, lånekø og kortfiltre er lettere at bruge på små skærme.
- **Kort og navigation:** Aktive filtre er tydelige; søgning og placering i oversigten bevares. Se og justér opdelingsforslag med forhåndsvisning, og flyt skillelinjer uden at ødelægge gyldige grænser. Midlertidige Overture-fejl forsøges igen inden for en fast grænse.
- **Sket siden sidst og ændringshistorik:** Åbn listen i et popupvindue med detaljer pr. hændelse og en læsestatus pr. konto. Historikken har direkte links til det, rollen må se. Fortryd handling findes under Indstillinger.
- **Brugsstatistik og login:** Vis antal online brugere uden at tælle flere faner, og se de seneste 200 registrerede login, udlogninger, afgange og tilbagevendinger. Et kendt browsernavn kan vises på loginsiden; en frisk anonym browser viser kun LTM. Den syv dage lange huskede loginmulighed er fjernet.
- **Forside og rapporter:** Stil selv grænser for ældste ledige kort og gennemsnitlig udlånstid. Lad månedsgrafen følge tjenesteår eller kalenderår. KTM-markeringer skelner planlagt fra gennemført; rapporten har en ny printforside med LTM-logo.
- **Indstillinger og rettigheder:** Mere overskuelig adgang til forbindelser, eksport og backup; bedre afgrænsning af blandt andet opgaver, import, IB, print og områder. Gendannelse af historiske udlån og advarsler om ugemte ændringer beskytter eksisterende data.

## 1.16.0-beta.10 · 2026-12-17

- **Login og indlæsning:** LTM-logoet er lidt større på brede skærme. Mobilvisning og privat håndtering af menighedsnavnet er uændret.
- **Nyheder:** Popupoverskriften er nu »Nyt i version 1.16« uden gentaget versionsmærke.

## 1.16.0-beta.9 · 2026-12-17

- **Aktivitet:** En tilbagevenden efter »Forlod LTM« vises og meddeles uden at blive forvekslet med et nyt login. »Forlod LTM« har også 10 sekunders nedtælling. Brugsstatistik viser de seneste 200 hændelser med mere luft i listen.
- **Daglig brug:** »Kort ude« åbner de udleverede distriktskort. I forkynderopslaget kan du sortere efter ældste udlevering eller kortnummer.
- **Forsiden:** Månedsgrafen kan følge tjenesteåret eller kalenderåret. De to grænsekort har tydeligere titler.
- **1.16-nyheder:** Se eksempler på forkynderopslaget og de to forsidegrænser øverst i popupvinduet.
- **Navigation og opstart:** Tydeligere tandhjul og et centreret ikon i den foldede menu. Logo og menighedsnavn har bedre plads, hvor skærmen er bred nok.

## 1.16.0-beta.8 · 2026-12-17

- **Brugsstatistik:** Åbn historikken fra en knap i Indstillinger. Listen skelner mellem login, udlogning og »Forlod LTM«, også når man logger ind igen kort efter. Login- og udlogningsbeskeder viser en nedtælling, og forbindelsesstatus viser antallet af online brugere.
- **Sket siden sidst:** Hver hændelse har en kort beskrivelse, med flere detaljer når man åbner den.
- **Login, indlæsning og navigation:** Mere plads til logo og menighedsnavn. Sidemenuknappen er rykket op ved navnet. Menighedsnavnet vises fortsat kun, når det allerede er kendt eller den aktuelle indlæsning er godkendt.
- **Forside og rapport:** Grænsekortene matcher Årets fremdrift bedre, og rapportens printforside har LTM-logo og slogan.

## 1.16.0-beta.7 · 2026-12-17

- **Online og aktivitet:** LTM følger hver fane. Et modtaget lukkesignal har en kort frist til genindlæsning. Ellers registreres fravær efter cirka 15 sekunder uden kontakt. »Forlod LTM« er ikke det samme som »Loggede af«. Én tilbageværende fane holder brugeren online eller i baggrunden.
- **Sket siden sidst:** Genåbning kan vise ændringer også uden nyt login. Oversigten bevarer ulæste hændelser og fjerner knappen fra nyheden om forkynderopslag.
- **Login og indlæsning:** Den godkendte indlæsningsside viser menighedens navn før resten af data. En kendt browser husker navnet på loginsiden; en ny, anonym browser viser kun LTM. Logo og navn står side om side.
- **Ændringshistorik og fortryd:** Ikoner og blå aktør er tilbage, og detaljer og links findes bag pilen. Fortryd handling er flyttet til Indstillinger med de eksisterende adgangskrav.
- **Kort og samlet udlevering:** Synlige filtre, samlet valg i filterrækken, tæller ved Opdelingsforslag og mere fleksible skillelinjer. Valgte udleveringskort holder sig fri af forslag, så Fjern kan bruges. Sidepanelknappen er et kompakt ikon.
- **Forsiden:** Udlåns- og gennemgangsgrænser viser dage til eller over grænsen. Flere statistikker og Popularitet er flyttet ned under Opfølgninger.

## 1.16.0-beta.6 · 2026-12-17

- **Login og Sket siden sidst:** Oversigten åbner kun som popup. Se ændringer siden sidste bekræftede session med præcise tidspunkter. Udgivelsesnyheder vises højst én gang pr. konto og version; en læst nyhed vender ikke tilbage.
- **Historik og aktivitet:** Ændringshistorikken har korte rækker med åbnebare detaljer og præcise links. Brugsstatistik viser, hvor mange unikke brugere der er logget ind, og de seneste registrerede login og udlogninger. Notifikationer er nemmere at læse.
- **Rapporter og mål:** KTM-rapporten starter med de seneste 12 måneder. Besøg placeres efter dato. Forsiden viser de to mål med større overskrifter og færre detaljer; opgaver om målene oprettes i redigeringen.
- **Daglig brug:** Mere luft og retning i knapperne. Se aktive og for gamle kort hver for sig, åbn lånekøen ved siden af Print liste, og rul i den uden at flytte siden bagved. Oftest valgte forkyndere er nemmere at få øje på.
- **Kortopdeling:** Se en opdeling i 3–20 kort inden navngivning. Håndtag forbliver læsbare ved zoom, og en ydre skillelinje kan tilsluttes en fælles skillelinje i en gyldig opdeling.
- **Login og indlæsning:** Vis LTM-logo og den sidst autoriserede menighed på den samme browser og installation. Skift sprog fra globussen ved login. Login kan ikke længere gemmes i syv dage.
- **Samlet udlevering:** Vælg flere kort til samme forkynder i et overskueligt panel. Med mappefunktionen slået til foreslås kun andre egnede kort i mappen.

## 1.16.0-beta.5 · 2026-12-17

- **Forløb efter login:** Vis kun relevant aktivitet eller nye funktioner. Opsummeringen har separate tællere, detaljer åbner ved valg, og ældre huskede login får vejledning, hvis deres interval ikke blev gemt.
- **Historik:** Se resultat på nye registreringer, hvor det er kendt. Afsluttede udlån viser, om de er gennemgået, og kan rettes med de eksisterende rettigheder og gendannelsesmuligheder.
- **KTM og rapporter:** Registrér et kommende besøg som planlagt uden at tælle det som gennemført. Se flere tidligere besøg i rapporter og på forsiden.
- **Mål på forsiden:** Vælg separate vejledende mål for ældste ledige kort og gennemsnitlig udlånstid, og opret opgaver om at følge op. Målene ændrer ikke udlånsreglerne.
- **Daglig brug:** Bedre plads til knapper på mobil, synlig indlæsning af opfølgninger og lokale data, og en liste over op til 25 kort tættere på fristen. Afgrænsningshåndtag kan flyttes rundt om hjørnerne.
- **Aktivitet:** Nyligt aktive findes under Brugsstatistik. Korte beskeder skelner mellem login, udlogning og inaktivitet uden gentagelser ved almindelige statusopdateringer.
- **Overture:** Brug den konfigurerede HTTPS-proxy til kortdata. Midlertidige kildefejl forsøges igen inden for en fast grænse og vises tydeligere, hvis de fortsætter.

## 1.16.0-beta.4 · 2026-12-17

- **Indstillinger:** Find forbindelser, eksport og backup lettere. Oprydningen ændrer ikke dine gemte indstillinger.
- **Daglig brug:** De vigtigste kort- og opfølgningshandlinger er tydeligere. Filtre, tastaturfokus og trykflader fungerer bedre på små skærme.
- **Kort og navigation:** Søgning, filtre, valgt kort og listeposition bevares, når du går tilbage fra kortvisningen.
- **Sket siden sidst:** Relevante ændringer åbner i en oversigt, der kan markeres som læst. Læsestatus gemmes pr. konto, og nyheden om forkyndersøgningen har et eksempelbillede med fiktive data.
- **Historik og kladder:** Forkynderhistorik sorteres efter indleveringsdato. Gendannelse af gamle udlån bevarer kortets korrekte status, og appen advarer før ugemt forsidetekst og opgavesvar kasseres.

## 1.16.0-beta.3 · 2026-12-16

- **Ændringshistorik:** Se læsbare hændelser med tidspunkt, relevante detaljer og links til de poster, du har adgang til.
- **Sket siden sidst:** Oversigten viser ændringer siden dit forrige login. Den bliver stående på forsiden og følger dine rettigheder.
- **Forkynderopslag:** Knappen hedder nu Se specifik forkynders kort. Nyheden vises på forsiden for brugere med adgang.

## 1.16.0-beta.2 · 2026-12-11

- **Daglig brug:** Knappen Se forkynderens kort er flyttet hen ved siden af Udlever og Aflever og matcher deres design. Hvert kort vises i sin egen boks med udleveringsdato og tid siden udlevering.

## 1.16.0-beta.1 · 2026-12-11

- **Daglig brug:** Find en forkynder med autofuldførelse. Se udleverede kort med navn og vejnavne, eller vis dem på vejkortet med forkynderfilteret slået til.
- **Sket siden sidst:** Oversigten kan nulstilles pr. bruger og virker også for administratorer. Den viser nye opgaver, afventende IB- og adresseopfølgninger og udlån, der er blevet for gamle.
- **Brugere og roller:** Find rettigheder med søgning og undergrupper. Styr blandt andet opgavetildeling, telefonnumre, import, IB, print og områder hver for sig.

## 1.15.3-beta.2 · 2026-12-05

- **Sket siden sidst:** Separate tællebokse og et kort for hver hændelse.
- **Udlevering:** Udelad enkelte forkyndere fra de oftest valgte, og vælg, hvor mange forslag der vises (0–15).

## 1.15.3-beta.1 · 2026-12-05

- **Sket siden sidst:** Se antal udleverede og indleverede kort siden din forrige login. Åbn detaljer med kort og tidspunkt samt de navne, din profil har adgang til.
- **Private opgaver:** Vælg privat ved oprettelse. Opgaven vises kun til opretteren og den ansvarshavende.
- **Indstillinger:** Redigér beskedskabeloner samlet under Indstillinger. IB-matchgrænsen er flyttet til IB-fanen under Kort og adresser.
- **Google Drive:** Nye kort-PDF’er indeholder digitalt kort og printforside. Opdatér en tidligere upload for at erstatte PDF’en på samme link.

## 1.15.2 · 2026-12-05

- **For gamle distrikter:** Søg på forkynder, kortnummer, kortnavn, område og vej. Se kortoplysninger direkte i oversigten og på print, sortér efter dato eller forkynder, og få hver forkynder i sin egen printboks.
- **Påmindelser:** Redigér navngivne beskedskabeloner med automatiske felter, generér beskeder for ét eller alle for gamle kort, kopiér til SMS eller åbn WhatsApp. Tilføj telefonnummer i beskeddialogen uden at miste kladden. Registrér manuelt sendte påmindelser pr. gennemgangscyklus i den nye tællerboks.
- **Distriktsbord og opgaver:** Valgfri vagtplan med foreslåede mødedatoer, afløseropslag og overtagelse fra forsiden. Gentag planlagte opgaver ugentligt, månedligt eller på faste datoer, og sortér efter næste frist.
- **Kort og statistik:** Se kortpopularitet for hele historikken, få et diskret tip om vandret telefonvisning, og gennemgå Google Drive-kort med individuelle valg af husnumre og streger før samlet udgivelse.
- **Sikkerhed og backup:** Privat, atomisk sikkerhedskopi før import/nulstilling; gendannelse validerer datoer, aktive udlån, referencer og dubletter, stopper ved mulig offentlig Drive-deling og ruller forbindelsesændringer tilbage ved fejl.
- **Historik, rapporter og adresser:** Bedre søgning og sidevalg i historik, fælles datokontrol, korrekt S-13-håndtering af gennemgange og åbne udlån, bevaret kortudsnit efter print, godkendelse af DAR-ændringer og beskyttelse af manuelle adresser og besøgstal.
- **Arbejdsgang og overdragelse:** Advarsler om ugemte ændringer, bevarede filtre, tydeligt importresultat og illustreret guide til manuel overdragelse med PDF, CSV og KML.
- **Installation:** Windows-appens udgivelsesspor indeholder en versioneret Setup.exe og SHA-256-kontrolsum.

## 1.15.2-beta.7 · 2026-12-05

- Vis antallet af sendte påmindelser i en afrundet boks og WhatsApp-handlingen som en grøn knap med telefon-/chatikon.
- Tilføj og gem et manglende telefonnummer direkte i beskeddialogen uden at miste beskedkladden eller kortvalget. Eksisterende telefonnumre og andre forkynderoplysninger overskrives ikke.

## 1.15.2-beta.6 · 2026-12-05

- Rediger standardbeskeden og flere navngivne beskedskabeloner direkte fra for gamle distriktsudleveringer. Indsæt felter for navn, brugernavn, kortnummer, kortnavn, område, vejlinjer, udleveringsdato og alder. Kortlinjen gentages automatisk for alle relevante kort.
- Gem et valgfrit telefonnummer med landekode på forkynderen. Åbn en færdigudfyldt WhatsApp-samtale ved et aktivt valg; beskeder sendes aldrig automatisk. Telefonnumre beskyttes af adgangsrettigheder og backupvalidering.
- Registrér manuelt sendte påmindelser med +1 pr. kort og aktuel gennemgangscyklus. Vælg en besked om ét kort eller alle for gamle kort hos forkynderen. Generering eller åbning af WhatsApp tæller ikke som afsendelse.

- Vis kortnavn, område og vejlinjer direkte under kortnummeret på listen og i begge printsorteringer for gamle udleveringer. Søg også efter område og vejnavn.

## 1.15.2-beta.5 · 2026-12-05

- Ved print efter forkynder vises hver forkynder i sin egen boks med navn, antal kort og udleveringer. Sortering efter dato bevarer den samlede liste.

## 1.15.2-beta.4 · 2026-12-05

- Listen over distrikter udleveret for længe har en tydelig printknap med valg af sortering efter udleveringsdato eller forkynderens navn. Udskriften følger den aktuelle søgning og kan gemmes som PDF.

## 1.15.2-beta.3 · 2026-12-05

- LTM advarer om ugemte ændringer i flere dialoger, husker distriktsfiltre og viser de registreringer, som importen faktisk gennemførte.
- Historikken finder interne kortnumre, skifter side efter en søgning og skelner mellem tom historik og gemte gennemgange. Planlagte opgaver sorteres efter næste frist.
- Forsiden og rapporten bruger samme datokontrol. S-13 holder gennemgange på det rigtige kort og bevarer åbne udleveringer fra ældre historik.
- DAR-forslag kræver godkendelse af den viste ændring. Manuelle adresser bevares ved hentning, og ugyldige besøgstal afvises.
- Når en rapport er gjort klar til print, vender kortet tilbage til det udsnit, du så før. Backup kontrollerer dubletter, referencer og gennemgangsdatoer før gendannelse.

## 1.15.2-beta.2 · 2026-12-04

- Telefonhintet på digitale kort vises nederst til højre.
- Vagtplanen vises som tabel med opsætning under Indstillinger i fanen. Åbne afløseropslag markeres med gult og kan overtages fra forsiden af alle indloggede brugere.
- Læsearkivet indeholder en illustreret guide til at overdrage distrikterne og fortsætte manuelt med PDF, CSV og KML.

## 1.15.2-beta.1 · 2026-12-03

- Hvis en forbindelsesbackup ikke kan gendannes helt, rulles allerede opdaterede forbindelser tilbage ved en skrive- eller databasefejl.
- Gendannelse af en data-backup stopper, hvis et kort stadig kan være offentligt delt via Google Drive.
- Forhåndsvisning af en backup afviser flere aktive udlån af samme kort og aktive udlån på inaktive kort.
- Den automatiske sikkerhedskopi før dataimport eller Beta-nulstilling gemmes privat og først, når filen er skrevet færdig.
- Backupkontrollen afviser nu udlån med ugyldige datoer eller datoer i forkert rækkefølge samt aktive udlån til slettede forkyndere.
- Kortpopularitet kan vises for hele historikken med perioden Altid.
- Planlagte opgaver kan gentages ugentligt, på en bestemt dag i måneden, først eller sidst på måneden eller på faste datoer.
- Digitale kort viser et tip om at vende telefonen vandret.
- Google Drive-upload kan gennemgås kort for kort og godkendes samlet. Husnumre og streger kan vælges for hvert kort.
- Distriktsbordets vagtplan kan slås til i indstillinger. Den foreslår mødedatoer og giver brugere mulighed for at bede om eller overtage en vagt.

## 1.15.1 · 2026-12-03

- Udlevering viser et præcist kortnummer øverst, når du søger.
- IB-bagsiden på blankt papir har en smallere og tættere liste med vejnavn, husnummer og dato på samme linje.

## 1.15.1-beta.1 · 2026-12-03

- Udlevering viser et præcist kortnummer øverst, når du søger.
- IB-bagsiden på blankt papir har en smallere og tættere liste med vejnavn, husnummer og dato på samme linje.

## 1.15.0 · 2026-11-30

- **Territory Helper:** Importér kort, KML-grænser, lokationer, IB og tildelinger fra opsætningsguiden. Godkend kort samlet, håndtér afvigelser under Opfølgninger, og eksportér i to trin med KML-grænser først.
- **Kort og adresser:** Foreslå ydergrænser, koordinatmatch og vejlinjer; vælg adresser inden for kortgrænser samlet. Markér flere adresser med Se bort fra og én fælles note.
- **International adressehentning:** Overture med 69 gennemgåede kilder i 20 lande og delvis regional dækning; Danmark bruger fortsat DAR. Kildeangivelser og licensbestemte print- og delingsbegrænsninger bevares.
- **Offlinekort og privatliv:** Hent en lokal Protomaps-kortpakke, og slå ekstern datahentning fra uden at fjerne eksisterende adresser og grænser. Google Drive-deling styres separat.
- **Opdeling af kort:** Opret 2–8 kort i én korteditor med redigerbare fælles grænser, alternative forslag, adressevalg og besøgstal. IB følger entydigt matchede adresser, og nye kort arver gennemgangsdatoerne uden at kopiere udleveringer, noter eller historiske besøgstal. Opdelingen kan fortrydes inden for to minutter, hvis data ikke er ændret.
- **IB, rapporter og læsearkiv:** Juster matchgrænsen for IB (80–99 %, standard 95 %), vis områdenavne på rapportkort, og brug redigerbare S-12-, IB- og S-13-læsekopier. Forbedret revisionskontrol og sideopdeling.
- **Øvrigt:** Kortindstillinger og Google Drive-gennemsigtighed samlet, forbedret international kortvisning og interne rettelser. Automatisk anonymisering af historik er ikke aktiveret. Den særskilte optimering af IB-gemning i PR #213 er ikke medtaget.

## 1.15.0-beta.14 · 2026-11-30

- Territory Helper-import og -eksport samt forhåndsvisning af Overture Maps er tilgængelige i både Stable og Beta med de gældende adgangsrettigheder.

## 1.15.0-beta.13 · 2026-11-30

- Ved opdeling af et distriktskort arver alle nye kort de registrerede gennemgangsdatoer. De kopierede gennemgange markeres i historikken; tidligere udleveringer, noter og besøgstal kopieres ikke.

## 1.15.0-beta.12 · 2026-11-30

- Opdeling i 3–8 kort fastholder det valgte antal som et konkret mål. Hvis den almindelige geografiske beregning ikke rammer antallet, afprøves alternative fælles skillelinjer. Alle adresser skal stadig ligge på præcis ét kort, og husstande holdes samlet.
- IB uden teknisk adressekobling kan følge det korrekte kort, når vejnavn, husnummer og eventuelt postnummer passer til kortets lokale adresser. Lejligheder kan følge en entydigt placeret bygning. IB-tekst, dato og printoplysninger ændres ikke. Kun reelt uafklarede IB-placeringer blokerer opdelingen.

## 1.15.0-beta.11 · 2026-11-30

- Korteditoren åbner med en redigerbar alternativ skillelinje, hvis det første opdelingsforslag ikke kan bruges. Den gamle adresseformular åbnes ikke længere automatisk.
- Eksisterende kortproblemer, eksempelvis IB uden adressekobling eller overlappende nabokort, vises som advarsler i editoren. De skal stadig afklares før opdelingen kan gennemføres.
- Hvis korteditoren ikke kan åbnes, vises årsagen og mulighed for at prøve igen. Ingen kort eller adresser ændres før endelig godkendelse.

## 1.15.0-beta.10 · 2026-11-30

- Opdelingsforslag og almindelig opdeling åbner korteditoren direkte, også ved to kort. Angiv kortnummer og øvrige kortindstillinger i editoren, før den endelige kontrol og godkendelse.
- Hentet Protomaps-kort vælges automatisk. Uden en lokal kortpakke anvendes lokale kortdata som standard; onlinekort er fortsat valgfrit, når ekstern datahentning er tilladt.
- Større kort med faste besøgstal og en tydelig værktøjslinje til flytning, tilføjelse og fjernelse af punkter, panorering, adressevalg og fortrydelse. Tilpasset mindre skærme.
- Vælg huse i samme editor, og beregn en ny fælles grænse uden at ændre databasen. Overflødige punkter på ydergrænsen kan fjernes, når dens form bevares. Ugyldige eller overlappende grænser afvises fortsat.

## 1.15.0-beta.9 · 2026-11-30

- Opdel distriktskort geografisk med fælles grænser, alternative forslag og prioritering af gennemgående veje, vandløb og jernbaner. Overlappende eller ugyldige grænser afvises.
- Se alle foreslåede kort, adresser og besøgstal før godkendelse. Opret 2–8 kort i én handling med individuelle kortindstillinger.
- Vælg huse direkte på kortet, flyt skillelinjen, tilføj eller fjern knækpunkter, og flyt endepunkter langs deres yderkant. Zoom og panorér med lokale kortdata, OpenStreetMap eller en hentet Protomaps-kortpakke.
- Vælg hvilket geografisk område der beholder det oprindelige kortnummer, noter og gennemgangshistorik. Adresseknyttet IB følger adressen; hele opdelingen kan fortrydes inden for to minutter, hvis data ikke er ændret.
- Google Drive-kortets gennemsigtighed findes nu sammen med de øvrige indstillinger under Deling og QR. Den gemte værdi bevares.
- Intern kodeoprydning og mindre forbedringer. Automatisk anonymisering af historik er fortsat ikke aktiveret.

## 1.15.0-beta.8 · 2026-11-29

- Automatisk adressehentning med Overture udvidet til 69 gennemgåede datakilder i 20 lande, herunder delvis regional dækning. Danmark bruger fortsat DAR. Kildeangivelser og kildebestemte print- og delingsbegrænsninger bevares.
- Vælg IB-matchgrænse mellem 80 og 99 % under Indstillinger (standard 95 %). Usikre match kræver manuel kontrol.
- Rapportkort kan vise områdenavne i stedet for distriktsnumre. Overflødige forklaringstekster er fjernet.
- Territory Helper-eksportens første trin indeholder kun KML-grænser; øvrige oplysninger eksporteres i andet trin.
- Deaktivér ekstern datahentning permanent i Indstillinger; Google Drive-deling styres separat. Eksisterende lokale adresser og grænser bevares.
- Markér flere adresser på kortet og gem Se bort fra med én fælles note i én handling.
- Hent hele distriktsgrænsens vejkort som en lokal Protomaps-kortpakke. Vis det gemte kortgrundlag uden internet, og vælg efter hentning, om ekstern datahentning skal slås fra. Adresser hentes separat. Dækning kan være delvis.
- Automatisk anonymisering af historik er ikke aktiveret i denne beta.

## 1.15.0-beta.7 · 2026-11-29

- Manuelle S-12-vejlinjer gemmes med korrekt revisionskontrol og separate felter.
- OpenStreetMap-baggrundskortet forbliver synligt ved international zoom.
- IB-forslag normaliserer store/små bogstaver, mellemrum, tegnsætning og aa/å. Entydige match over 95 % kan godkendes samlet; øvrige forslag fra 80 % kræver individuel godkendelse. Husnummer, lejlighed og angivet postnummer skal passe.
- Læsearkivet tåler baggrundsopdateringer med uændret revision. Reelle samtidige dataændringer afbryder fortsat eksporten.
- Redigerbare S-12-, IB- og S-13-læsekopier, inklusive tomme felter og fortsættelsessider. Lange vejlister pagineres. Fysisk print og licensbegrænsninger er uændrede.

## 1.15.0-beta.6 · 2026-11-28

- Start Territory Helper-importen på opsætningsguidens første trin, godkend alle kort, og fortsæt guiden bagefter. Kontrollér importadvarsler under Opfølgninger.
- Saml importerede lokationer i vejlisten med de enkelte adresser bevaret. Første import opretter ingen genprintopgaver.
- Foreslå en redigerbar ydergrænse ud fra distriktskortene, hent DAR-adresser inden for grænsen, og find vejlinjer i kortnotater med hentede DAR-data.
- Godkend kort med ugyldige rækker, ret de oprindelige værdier i Opfølgninger, og fortsæt guiden under en delvis import. Foreslå DAR-adresser fra importerede koordinater og se, om en distriktsgrænse er gemt.
- Se hvilken CSV-række eller KML-grænse der kræver kontrol, og hvad LTM fandt i eksporten. Match KML efter kort-id, kortnavn og distriktstype i mappen eller en entydig eksisterende grænse.
- Vælg automatisk adresser inden for alle gemte kortgrænser med én handling. Bevar eksisterende adressevalg, og spring nye adresser i flere kortgrænser over. Ignorér alle kendte kortoverlap samlet under Opfølgninger.
- Foreslå DAR-adresser fra importerede koordinater på alle kort samlet. Gem kun entydige, komplette match, bevar gemte valg og grænser, og gennemgå usikre kort enkeltvis.
- International Overture-adressehentning (beta): verificerede kilder i udvalgte områder i 12 lande, med kildeangivelse og kildebestemt printkontrol. Dækning kan være delvis. Koordinatmatch, Auto huse inden for grænsen, adressekontrol uden automatisk nedlæggelse, internationale IB og vejlinjeforslag fra lokale noter.
- Fysiske S-12-forsider med kildepligtige adresser kan printes med uafhængigt indtastede vejlinjer og uændret layout. Kildepligtige IB kan printes med særskilt uafhængigt registreret vejnavn og husnummer; blandede eksportformater følger fortsat deres eksisterende licensblokering. Komplet vej- og postnummerdækning er endnu ikke verificeret.

## 1.15.0-beta.5 · 2026-11-28

- Territory Helper-importen kan læse op til 500 distriktsgrænser fra samme KML-fil.

## 1.15.0-beta.4 · 2026-11-28

- Importér Territory Helper-eksporter i opsætningsguiden. Kontrollér og gem hvert kort med grænse, lokationer, IB og tildelinger.

## 1.15.0-beta.3 · 2026-11-27

- Opret distriktskort under opbygning, også med kun en tegnet grænse. Fjern markeringen, når kortet er klar til udlevering.
- Markér adresser som Under opbygning eller Andet, og redigér markeringen under Adresser → Mere → Markerede adresser.
- Brug Se bort fra i adressepanelet på kortet, også fra visningen af den samlede distriktsgrænse.


## 1.14.4 · 2026-11-27

- Distriktskort under opbygning udelades fra rapporttal, rapportkort og S-13.

## 1.14.3 · 2026-11-27

- Opret distriktskort under opbygning, også med kun en tegnet grænse. Fjern markeringen, når kortet er klar til udlevering.
- Markér adresser som Under opbygning eller Andet, og redigér markeringen under Adresser → Mere → Markerede adresser.
- Brug Se bort fra i adressepanelet på kortet, også fra visningen af den samlede distriktsgrænse.


## 1.14.3-beta.1 · 2026-11-27

- Opret distriktskort under opbygning, også med kun en tegnet grænse. Fjern markeringen, når kortet er klar til udlevering.
- Markér adresser som Under opbygning eller Andet, og redigér markeringen under Adresser → Mere → Markerede adresser.
- Brug Se bort fra i adressepanelet på kortet, også fra visningen af den samlede distriktsgrænse.

## 1.14.2 · 2026-11-27

- **Forside:** Ældste kort i rækken vises først og har en forklaring på, hvad tallet fortæller om distriktets gennemgang. Det andet felt hedder nu »Hvor længe en forkynder gennemsnitligt har kortet«.

## 1.14.2-beta.1 · 2026-11-27

- **Forside:** Ældste kort i rækken vises først og har en forklaring på, hvad tallet fortæller om distriktets gennemgang. Det andet felt hedder nu »Hvor længe en forkynder gennemsnitligt har kortet«.

## 1.14.1 · 2026-11-27

- **Rapportkort:** Distriktsnumre og deres stregmarkeringer er slået fra som standard i forhåndsvisning og PDF. De kan slås til med »Vis distriktsnumre på rapportkortet«.
- **Flere statistikker:** Se kort, besøg, IB og distriktsdækning med tydeligere overskrifter, små målere og nøgletal for tiden fra udlevering til aflevering.
- **Popularitet:** Se udleveringer og gennemgange pr. kort, også for kort uden aktivitet. Vælg periode, se månedsgennemsnit, og sortér i begge retninger.

## 1.15.0-beta.2 · 2026-11-26

- **Forside:** Popularitet viser udleveringer og gennemgange pr. kort, med valg af periode og sortering i begge retninger. Flere statistikker har tydeligere overskrifter, små målere, en forklaring på besøgstal og nye nøgletal for udlevering og aflevering.

## 1.15.0-beta.1 · 2026-11-26

- **Forside:** Åbn Flere statistikker for at se kort, besøgspunkter, IB og distriktsdækning. Dialogen viser gennemsnit, små cirkeldiagrammer og tal for tjenesteåret, de seneste 12 måneder og kalenderåret.

## 1.14.0 · 2026-11-26

- **Daglig brug:** Udlever op til fem kort samlet med samme dato og forkynder. Søg efter ekstra kort i kortvælgeren, brug hurtigvalg til hyppige modtagere, og markér flere kort ved aflevering pr. forkynder. Kort til mappen kan åbnes direkte fra listen.
- **Forside og navigation:** En enklere forside, tydelig gul målmarkering og en kompakt, sammenklappelig venstremenu. Beskeden om Fortryd kan lukkes og vises også uden for forsiden.
- **Kort og filtre:** Større kortoversigt, tydelig kortaktivering og genvej til at vise hele distriktet. Kort og adresser har mere ensartede filtre og menuer. Mindre brugte valg samles under »Mere« på smalle skærme. IB-redigering vender tilbage til den oprindelige kortvisning.
- **Forkyndere og historik:** Filtrér gruppelisten til forkyndere med aktuelle udleveringer. Ved manuel registrering af historik er gennemgang valgt som standard og kan fravælges. Uden en indleveringsdato gemmes udleveringen som aktiv.
- **Rapporter og iPad:** A4-kortet beskæres tættere om distriktet, S-13 og rapportsider har forbedret sideopdeling, og rapporten viser faktiske gennemgangsdatoer og aktuelle udleveringer. Rapporten kan fortsætte uden kort ved kortfejl. Hjemmeskærmsikon, dialogfokus og tilbageknap i selvstændig printvisning er forbedret.
- **Opfølgninger, indstillinger og gemning:** Opfølgninger samles hurtigere, indstillinger er opdelt tydeligere, og status ved gemning og forbindelsesfejl er mere præcis. Udlevering og aflevering undgår unødig genberegning af distriktsgrænsens adressetal. Forbindelsesprøver gentager aldrig en skrivning.
- **Omfang:** Samler 1.14.0-beta.1 til beta.5. Yderligere optimering af IB-sletning i PR #213 afventer sin egen beta.

## 1.14.0-beta.5 · 2026-11-26

- Ved tilføjelse af historik for et kort er »Kortet blev gennemgået« valgt på forhånd. Valget kan slås fra. En registrering uden indleveringsdato gemmes som aktiv udlevering uden gennemgang.

## 1.14.0-beta.4 · 2026-11-26

- Den sammenklappede venstremenu fylder mindre, og knappen til at folde den ud har fortsat en trykflade på 44 px.
- I gruppelisten står tjekboksen tæt på »Vis kun forkyndere med udleverede kort«, og hele etiketten kan trykkes.
- Filtre og menuer i Distriktskort og Kort og adresser følger udtrykket fra Opfølgninger. På smalle skærme samler »Mere« de mindre brugte adressefiltre.
- Rapportens kortside zoomer ind på distriktsgrænsen og bruger mere af A4-siden, så kortfelter og numre er lettere at læse.

## 1.14.0-beta.3 · 2026-11-25

- **Gemning og forbindelser**. Oversigten efter en gemning frasorterer logposter tidligere. Forbindelsesstatus giver mere præcis vejledning og kan lukkes efter genoprettelse. Gemmehastigheden på installationen skal stadig måles.
- **Daglig brug**. Søg direkte efter ekstra kort ved samlet udlevering, markér flere kort i aflevering pr. forkynder, og åbn kort fra listen over kort til mappen. Fremhævet overskrift til hyppigt valgte forkyndere. Gruppelistens midlertidige filter viser forkyndere med aktuelle udleveringer.
- **Kort og navigation**. Sammenklappelig venstremenu, tydelig kortaktivering og nulstilling af fremhævning ved Vis hele distriktet. IB-redigering vender tilbage til den oprindelige kortvisning. Fortrydelsesbeskeden kan lukkes og vises uden for forsiden.
- **iPad og rapporter**. Lokalt hjemmeskærmsikon, rettet fokus ved dialogåbning og tilbageknap i selvstændig printvisning. A4-kort og S-13 får justeret sideopdeling. Klare tekster for bekræftelse af printet kortforside og -bagside. Rapporten viser faktiske gennemgangsdatoer og aktuel udleveringsstatus. Fysisk iPad og udskrift skal afprøves.
- **Opfølgninger og indstillinger**. Hurtigere indsamling af opfølgninger, filtre der tilpasser sig bredden, og tydeligere opdeling i indstillingsfanerne.

> Ændringerne vises som standard på dansk, også i Home Assistant. [English changelog](CHANGELOG.en.md) indeholder den oprindelige fulde versionshistorik. Nye udgaver skal beskrives på begge sprog.

## 1.14.0-beta.2 · 2026-11-25

- **Gemning:** Undgår unødvendig genberegning af distriktsgrænsens adressetal ved udlevering og aflevering. Tidligere prøve med 16.000 fiktive adresser: klik til bekræftelse 669 → 164 ms ved udlevering og 668 → 166 ms ved aflevering med gennemgang. Video fra den virkelige installation før rettelsen viste ca. 3,3 og 3,5 sekunder; forbedringen på den installation er endnu ikke verificeret.
- **Synkronisering:** Særskilte forklaringer ved forbindelsesfejl, udløbet login, ubekræftet gemning og bekræftet gemning med forældet oversigt. Forbindelsesprøver gentager ikke skrivninger. Manuel opdatering/genåbning afviser at overskrive åbne kladder.
- **Daglig brug:** Genbrug kortvælgeren ved samlet udlevering af højst fem kort, med synlige valg og fjernelse. Større centreret gemmeindikator, venstrestillede knapper med kant og op til fem hyppigt valgte forkyndere.
- **Kort, filtre og mobil:** Større Kortoversigt med samlet betjening og direkte adgang til hele distriktet. Aktive filtre og nulstilling, sjældne valg under … Mere og et sammenklappeligt filterpanel med resultatantal på smalle skærme. Ombrydning af betjening og dialoger.
- **Forside:** Ens tekststørrelse for gennemgangstallene og tydelig gul målmarkering med matchende forklaring.
- **Rapportprint:** Undgår unødvendige netfliser ved direkte offlineprint, når rapportkortet ikke er åbnet. Fysisk iPad fra hjemmeskærmen og reel installationshastighed er fortsat uverificeret.

## 1.14.0-beta.1 · 2026-11-25

- **Daglig brug:** Tydeligere valg mellem udlevering og aflevering. Vælg visning pr. forkynder eller i kortrækkefølge. Udlever op til fem ledige kort i én handling med samme dato og modtager, og få hurtigvalg til hyppige modtagere.
- **Kort og forside:** Kortfiltre viser antal og aktive valg. Ekstra kortværktøjer er samlet, og Kortoversigt kan zoome tilbage til hele distriktet. Forsiden har færre forklaringer og intet søgefelt.
- **Rapporter og indstillinger:** Samlet indstillingsnavigation med ændringshistorik under Brugsstatistik. Tre rapportfaner og mulighed for rapport uden grafisk kort ved fejl i kortvisningen.
- **Gemning og påmindelser:** Synlig gemmestatus i dialogen, hurtigere opslag ved udlevering og initialer på beskeder om gamle udleveringer for navngivne profiler.

## 1.13.0 · 2026-11-24

- **Forside:** Tjenesteårets mål og dækning, besøgsestimat for de unikke gennemgåede kort, gennemsnitlig gennemgangstid for 12 måneder og ældste ledige kort med særskilt visning af ukendte datoer.
- **Daglig brug:** Sammenklappelig navigation, kompakte korttabeller, færre sekundære knapper og beskyttelse af kladder ved faneskift. Ved aflevering til kassen eller pr. forkynder kan man markere kort og gå videre efter individuel bekræftelse. Fortryd knyttes til den viste datarevision.
- **Rapporter og brugsstatistik:** KTM viser besøgspunkter på aktuelle kort, ét IB-tal og en periodisk liste over manglende gennemgange med de gældende adgangsgrænser. Brugsstatistik har egen fane og estimerer aktiv redigeringstid ud fra historiske gemninger.
- **Opgaver, kort og historik:** Enklere opgavefiltre, ulæste svar, påmindelser om gamle udleveringer, områdefarver med eksplicit massevalg, justerbare månedintervaller og valgfri historikperiode. Rapportkortet husker visningen af distriktnumre.
- **Deling og vejledning:** Godkendte Google Drive-PDF’er får søgbare adresselister med fortsat filtrering af private IB-oplysninger. Hjemmesideguiden erstatter den personlige guide. En afgrænset offlinekonverter kan læse enkelte NW Scheduler-/TH-grænsefiler.
- **Drift og gemning:** Genbrug af komplette DAR-veje, bedre konfliktvisning og forbindelsesprøver med stigende interval. Gemning genbruger indstillinger og undgår ekstra aktivitetslæsning ved tom gendannelsesliste. Ubekræftede skrivninger gentages ikke automatisk.
- **Omfang:** Samlet promovering af 1.13.0-beta.1–beta.5 med rettelserne fra Stable 1.12.40. Ufærdige flytteforslag, fuld NW Scheduler-/TH-migrering og arbejde uden for beta.5 indgår ikke.

## 1.13.0-beta.5 · 2026-11-24

- **Forside:** Målmarkering viser den forløbne andel af tjenesteåret og afstanden til målet. Gennemsnitlig gennemgangstid bruger afsluttede gennemgange fra seneste 12 måneder; ældste ledige kort viser kendt gennemgangsalder på tværs af mappe og kasse, med ukendte datoer særskilt.
- **Design:** Sammenklappelige navigationsgrupper, ensartede ikoner, færre sekundære knapper, kompakte korttabeller med faste overskrifter, én indstillingsnavigation med separat brugsstatistik og avancerede valg. Faneskift beskytter reelle ugemte ændringer.
- **Daglig brug:** Vælg næste synlige kort efter bekræftet aflevering; fortrydelsesknappen er tydeligere og bundet til den viste datarevision.
- **Drift:** Hurtigere automatiske forbindelsesprøver med gradvist stigende interval. Ingen automatisk gentagelse af ubekræftede skrivninger eller tab af kladder. Fjern redundant aktivitetslæsning, når gendannelseslisten er tom, og genbrug indlæste indstillinger. Den faktiske gemmehastighed afhænger fortsat af installation og datamængde.

## 1.13.0-beta.4 · 2026-11-23

- **To gennemgangsmål på forsiden:** Gennemsnitlig gennemgangstid viser dagene fra udlevering til aflevering med registreret gennemgang, kun for afsluttede forløb. Ældste kort i gennemgangskøen viser hvor længe næste ledige kort har ventet siden den seneste relevante dato. Begge har korte forklaringer, og ukendte datoer vises særskilt.
- **Kortere forside:** Fjern de dobbelte titel-/tjenesteårsoverskrifter og den overflødige særskilte gennemgangstæller. Forsidens dækningsboks viser nu både fremdrift i procent og anslåede besøg på de unikke aktuelle kort, der er gennemgået i tjenesteåret. Gentagne gennemgange af samme kort giver ikke ekstra besøg i denne dækningsvisning; rapporternes særskilte historiske optællinger ændres ikke.
- **Brugsstatistik i egen fane:** Indstillinger har nu et selvstændigt valg til Brugsstatistik, som ikke længere optager plads mellem øvrige indstillinger. Rettigheder og læseadgang bevares.
- **Aflever til kassen:** Samme valgte kort og højrepanel med kortdetaljer som ved Aflever pr. forkynder. Vælg og markér kort enkeltvis eller alle viste, og åbn næste markerede udlevering. Hver aflevering kræver fortsat sin egen formular med gennemgangs-, dato- og IB-kontrol; ingen blind masseaflevering.

## 1.13.0-beta.3 · 2026-11-23

- **Daglig brug og opgaver:** Enklere opgavefiltre, adressekontrol nederst, ulæste opgavesvar og kopierbare påmindelser om for gamle udleveringer under Forkyndere. Udleveringsdialogen er ryddet op, IB-revision er en tydelig fravalgt checkbox, og valgte kort fremhæves ved aflevering pr. forkynder.
- **Kort, historik og indstillinger:** Områdefarver med eksplicit masseoverskrivning og individuelle kortvalg; justerbare månedintervaller; valgfrit antal års historik; husket visning af distriktnumre i rapportkortet; mere læsbar historik på mobil og desktop.
- **Hurtigere og sikrere arbejde:** Genbrug af komplette DAR-veje, tydeligere hentetal og konfliktadresser; geografiske forhåndsvisninger og forbindelsestjek venter ikke bag lange writes. Snapshots bruger mindre arbejde, mens redigeringskonflikter og kvoter bevares. Særskilte rollerettigheder til daglige handlinger og oprydning.
- **Deling og vejledning:** Godkendte Google Drive-PDF'er får en søgbar, grupperet adresseliste fra side 3. Private IB-oplysninger filtreres fortsat. Den personlige guide/nyhedsvisning erstattes af hjemmesideguiden; kun logoets klikflade fører til forsiden. Ufærdige flytteforslag er skjult.
- **Vedligeholdelse og afgrænset import:** Gamle arbejdsnoter ryddes op. Offlineværktøjet til enkelte NW Scheduler-/TH-grænsefiler følger med som forsøgsvis filkonverter; udenlandsk adressehentning eller fuld migrering er ikke tilføjet. Ekstra GitHub-grene arkiveres som tags og fjernes først efter verificeret betaudgivelse.
- **Redesignet forside:** Det store tjenesteårs-banner og de to høje ringe er erstattet af en kompakt oversigt med tydelig fremdriftsbjælke for andelen af aktuelle kort gennemgået i tjenesteåret, stort gennemsnit mellem gennemgange, besøgsskøn og korte genveje. Diagrammer og opfølgning står under hovedtallene; øvrige påmindelser følger længere nede. Responsivt i lyst/mørkt tema og fortsat adgangsbegrænset for oversigtsroller.
- **Forsidens anslåede besøg:** Hver gennemgang tæller nu kortets aktuelt kendte besøgstal minus de tilknyttede IB. Historiske gennemgange med tidligere ukendt antal kan derfor tælle, når kortet nu har et kendt besøgstal. Et kort med 35 besøg og 2 IB bidrager med 33 ved hver gennemgang.
- **Hele sidste tjenesteår i månedsdiagrammet:** Foregående års gennemgange vises i alle 12 måneder, selv når de tilsvarende måneder i dette tjenesteår endnu ikke er begyndt. Indeværende måned sammenlignes fortsat med samme dato sidste år.
- **Tidligere Stable-rettelser bevaret:** Historikimport understøtter begge datoordener og redigerbar bekræftelse. S-13 benytter originalformularen i kalenderår, tjenesteår og rullende periode, med periodeangivelse for de tilpassede udtræk.
- Beregningen er et nutidigt skøn, ikke registrerede husbesøg. Ingen kort, IB eller historikposter ændres. Rettelserne fra Stable 1.12.40 er indarbejdet uden at fjerne Beta-funktionerne fra beta.1 og beta.2.

## 1.13.0-beta.2 · 2026-11-21

- **KTM-rapportens besøgspunkter:** Rapportens øverste tal summerer nu kun kendte besøgspunkter på aktuelle distriktskort, inklusive manuelle vejlinjer. DAR-adresser uden et distriktskort tæller ikke. Kort uden fuldt kendte besøgstal oplyses særskilt, så subtotalen ikke fremstilles som fuldstændig.
- **Ét korrekt IB-tal:** Rapporten viser én total med alle aktive IB-registreringer, også manuelle IB uden DAR-tilknytning. Den geografiske IB-deloptælling er fjernet fra KTM-rapporten, men de eksisterende geografiske data ændres ikke.
- **Dækning og manglende distrikter:** Ét tydeligt dækningsdiagram erstatter hjemme-/udleveret-opdelingen i rapportens hovedtal. Hvert aktuelt kort uden registreret gennemgang i det valgte kalenderår, tjenesteår eller de seneste 12 måneder vises med nummer, navn, område og senest kendte gennemgangsdato – også i periodens PDF.
- **Afgrænsning og adgang:** Gentagne gennemgange og arkiveret kort-historik tæller som hændelser, men kun aktuelle kort indgår i dækningsprocent og mangelliste. Roller med kun rapportoverblik ser samlede tal, aldrig kortlisten; samlet IB er stadig beskyttet af IB-læserettigheden. Original S-13 ændres ikke.
- Kun rapportvisning og summer er ændret, ikke indholdet i registreringer eller databaseformat.

## 1.13.0-beta.1 · 2026-11-21

- **Brugsstatistik (Beta):** Nyt, læsebaseret overblik under Indstillinger viser estimeret aktiv redigeringstid på tværs af LTM, pr. bruger og pr. måned samt antal gemte ændringer og dage med aktivitet.
- **Historik bagud:** Beregningen genbruger eksisterende aktivitetsposter. Kun intervaller mellem to gemte ændringer inden for 15 minutter tælles. Længere pauser og enkeltstående ændringer giver ingen tidsestimat; læsning, ikke-gemte rettelser og aktivitet før loggen kan ikke rekonstrueres.
- **Adgang og privatliv:** Kun brugere med både Administrere indstillinger og Se aktivitet kan hente statistikken. Fælles login og historik uden pålidelig brugeridentitet holdes adskilt fra navngivne brugere. Kun summer og tidsperioder returneres, ikke rå registreringer, kort eller personoplysninger. Ingen databasemigration.

## 1.12.36-beta.1 · 2026-11-21

- Beta og Stable har nu ét fælles versionsgrundlag: næste fejlrettelses-Beta hedder 1.12.36-beta.1, og dens Stable-udgave hedder 1.12.36. Nye bagudkompatible funktioner starter en minor-version, og uforenelige ændringer starter en major-version.
- Udgivelsesworkflows validerer nu versionsrækkefølge, entydige Git-tags, seneste Stable som grundlag for Beta og samme programkode fra seneste Beta til Stable. En eksisterende Beta-genudgivelse springes over med en tydelig besked i stedet for at ændre et tidligere tag.
- Denne overgangs-Beta indeholder de samme brugerfunktioner som Stable 1.12.35. Ingen ændringer i brugerdata, rettigheder eller driftskanal.

## 1.12.35 · 2026-11-21

- **Rapporter og IB:** Rapporten tæller nu alle aktive IB-registreringer, også manuelt oprettede uden tilknyttet DAR-adresse. Antallet af kortlagte IB inden for distriktsgrænsen vises særskilt, og begge tal respekterer IB-rettighederne.
- **Sikker samlet IB-adressegodkendelse:** Forhåndsvis og godkend i én handling de entydige DAR-adressematch for manuelle IB på alle distriktskort. Tvivlsomme match udelades; ændret grundlag afvises, og handlingen kan fortrydes samlet.
- **Menighedstilpasning:** Vælg egne betegnelser for hjemme/kasse, mappe og udleveret, tilpas den vejledende kortfordeling, og fravælg mappen, hvis menigheden kun bruger hjemme/ude. De eksisterende placeringer og historik bevares.
- **Interne distriktskortnavne:** Tilføj et valgfrit internt navn pr. kort, søg efter det i administrationen, og bevar det gennem import, læsbar eksport og backup. Officielle distriktsnavne og -numre, S-12/S-13 og offentlig deling ændres ikke.
- **Tidligere Stable-rettelser bevares:** Sikker gemmedialog, fokus/scroll under autosave, oprydning i forældede DAR-fejl og det korrekt opmålte IB-læsearkiv følger fortsat med.
- DAR-preview-isolering i åben PR #134 og øvrige uafsluttede PR'er er ikke inkluderet. macOS-server kræver stadig sin særskilte fysiske godkendelse.

## 1.12.19-beta.37 · 2026-11-21

- **Menighedstilpasning:** Vælg jeres egne visningsnavne for hjemme/kasse, mappe og udleveret. En menighed kan fravælge mappen og bruge hjemme/ude uden at miste gemte placeringer eller historik. Statuskoder og officielle formularer ændres ikke.
- **Samlet IB-adressegodkendelse:** Gennemgå sikre, entydige DAR-match for manuelle IB på alle distriktskort i én forhåndsvist og bekræftet handling. Tvivlsomme match springes over; rettigheder og samlet Fortryd bevares.
- **Interne distriktskortnavne:** Hvert kort kan få et valgfrit internt navn, som vises og kan søges i administrationen, uden at erstatte det officielle navn. Lange navne ombrydes på mobil og computer.
- **Data og privatliv:** Interne navne følger redigering, rettigheder, import, læsbar eksport og sikkerhedskopier. Eksisterende kort, udleveringer, IB og historik bevares. S-12/S-13 og offentligt delte kort viser fortsat kun de officielle oplysninger.
- **Stable-rettelser med i Beta:** Rettelserne til gemmedialog, autosave, fokus/scroll, forældede DAR-beskeder og IB-læsearkiv med korrekt printlayout og knap ved sikkerhedskopi er også med i Beta-koden. Stable er ikke ændret af denne udgivelse.

## 1.12.19-beta.36 · 2026-11-21

- **Rapportens IB-antal:** Vis alle aktive IB-registreringer, også manuelle IB-linjer uden DAR-adressetilknytning. Vis særskilt hvor mange der kan knyttes til kortlagte adresser inden for den gemte distriktsgrænse.
- **Adgangsbeskyttelse:** Begge IB-tal følger fortsat rettigheden til at se IB, og eksisterende data ændres ikke.

## 1.12.34 · 2026-11-20

- Læsearkiv: PDF'en med IB-bagsider bruger nu samme opmålte layout som almindeligt IB-print, inklusive vejgrupper, kolonner, datoer og fortsættelsessider. Manglende sider stopper eksporten uden en ufuldstændig pakke.
- Indstillinger → Data: Knappen **Eksportér læsearkiv** står direkte ved siden af **Sikkerhedskopi**.

## 1.12.33 · 2026-11-20

- Gemning og autosave: Scrollpositionen i både siden og en lang redigeringsdialog bevares under baggrundsgemning; fokus og tekstmarkør bliver i det felt, der redigeres.

## 1.12.32 · 2026-11-20

- Gem kort og vejliste: Bekræftelsesboksen lukkes, når den kontrollerede gemning er sat i gang; den kommer ikke tilbage under baggrundsgemningen.
- Korteditor: Gamle status- og fejlbeskeder ryddes ved skift af kort, tegneværktøj eller adressevalg. Forsinkede fejl fra et tidligere valg bliver ikke vist igen.
- Manuel vejliste: Automatisk gemning bevarer fokus og tekstmarkør i det felt, der redigeres, i stedet for at flytte indtastningen til distriktnummeret.

## 1.12.31 · 2026-11-20

- Historikimport opretter ukendte forkyndere i gruppen "Ikke i en tjenestegruppe".
- To forkyndere kan sammenlægges under et valgfrit navn fra forkynderens side. Udleveringer og historik bevares, og tidligere navne genkendes ved senere import.
- Tjenestegruppe, gruppefunktion og pionerstatus bevares fra den forkynder, sammenlægningen åbnes fra. Sammenlægningen kan fortrydes som seneste handling.
- Navigation kan fortsætte under indlevering og andre almindelige gemninger samt kortgemning efter de nødvendige kontroller. Gemmekøen beskytter nyere kladder og profilkonflikter; status er først færdig, når gemning og opdatering er bekræftet.
- Redigeringsværktøjerne står lige under både kortets grænse og den samlede grænse med tekst, ikoner og trykvenlige knapper.
- Intervalvisning udelader (lige)/(ulige), når samme vej på kortet har begge slags husnumre. Rene lige eller ulige veje beholder mærket.
- Home Assistant kan registrere vedvarende svarproblemer uafhængigt af statusafleveringen. Korte interne statuslæsninger udløser ikke fejlalarm. Genimportér det opdaterede driftsblueprint for den nye beskedtype; eksisterende automationer ændres ikke automatisk.

## 1.12.19-beta.35 · 2026-11-20

- Historikimport opretter ukendte forkyndere i gruppen "Ikke i en tjenestegruppe".
- To forkyndere kan sammenlægges under et valgfrit navn fra forkynderens side. Udleveringer og historik bevares, og tidligere navne genkendes ved senere import.
- Tjenestegruppe, gruppefunktion og pionerstatus bevares fra den forkynder, sammenlægningen åbnes fra. Sammenlægningen kan fortrydes som seneste handling.
- Navigation kan fortsætte under indlevering og andre almindelige gemninger samt kortgemning efter de nødvendige kontroller. Gemmekøen beskytter nyere kladder og profilkonflikter; status er først færdig, når gemning og opdatering er bekræftet.
- Redigeringsværktøjerne står lige under både kortets grænse og den samlede grænse med tekst, ikoner og trykvenlige knapper.
- Intervalvisning udelader (lige)/(ulige), når samme vej på kortet har begge slags husnumre. Rene lige eller ulige veje beholder mærket.
- Home Assistant kan registrere vedvarende svarproblemer uafhængigt af statusafleveringen. Korte interne statuslæsninger udløser ikke fejlalarm. Genimportér det opdaterede driftsblueprint for den nye beskedtype; eksisterende automationer ændres ikke automatisk.

## 1.12.30 · 2026-11-19

- DAR-grænseforslag undersøger nu, om blokeringen kan løses med nye grænser på nabokort. Forslagene vises på kortet og kræver særskilt godkendelse før samlet gemning. Nabokortenes adresser, IB, udlån og historik bevares.
- Mislykkede grænseforslag vises med en forklaring. Et DAR-valg uden grænse præsenteres ikke længere som et færdigt forslag. Ukendte adressekoordinater og sammenfaldende indgange forklares særskilt.

## 1.12.19-beta.34 · 2026-11-19

- DAR-grænseforslag undersøger nu, om blokeringen kan løses med nye grænser på nabokort. Forslagene vises på kortet og kræver særskilt godkendelse før samlet gemning. Nabokortenes adresser, IB, udlån og historik bevares.
- Mislykkede grænseforslag vises med en forklaring. Et DAR-valg uden grænse præsenteres ikke længere som et færdigt forslag. Ukendte adressekoordinater og sammenfaldende indgange forklares særskilt.

## 1.12.29 · 2026-11-18

- Historikskabelonen åbner normalt i Microsoft Excel. Nyeste periode står til venstre, og tidligere udfyldte skabeloner kan fortsat importeres.
- Fjern prikker i editoren ved at trykke på de hjørner, der skal fjernes fra et korts grænse eller den samlede grænse. Gem derefter grænsen.
- Små kortændringer og indleveringer genbruger de indlæste geodata, når de geografiske oplysninger er uændrede. Det reducerer unødvendig genindlæsning efter gemning.

## 1.12.19-beta.33 · 2026-11-18

- Historikskabelonen viser den nyeste periode længst til venstre og de ældre perioder mod højre.
- Importen læser både den nye skabelon og tidligere udfyldte skabeloner med ældste periode først.

## 1.12.19-beta.32 · 2026-11-18

- Historikskabelonen åbner normalt i Microsoft Excel efter rettelse af filstrukturen.
- Vælg Fjern prikker, og tryk på de hjørner, du vil fjerne fra et korts grænse eller den samlede distriktsgrænse. Gem derefter grænsen.
- Små kortændringer og indleveringer genbruger de indlæste geodata, når kortets geografiske oplysninger er uændrede. Det reducerer unødvendig genindlæsning efter gemning.

## 1.12.28 · 2026-11-17

- **Excel-historik:** Download skabelonen med de normale importrettigheder. Den har fem ud- og indleveringsperioder pr. kort og særskilt markering af gennemgang.
- **Daglig brug:** Læg flere kort i mappen, se forsidens summer med ind- og udleveringsrollen, og opret IB-opfølgning ved indlevering.
- **Rapport og DAR:** Vis eller skjul distriktsnumre på rapportkort og udskrift. DAR kan øge afstanden til fravalgte huse omkring korte kanter.
- **Ydelse:** Hurtigere første korttegning, genbrug af gemmesvaret og færre geodataaflæsninger.
- **Login og opdateringer:** Vælg at forblive logget på i op til syv dage, og få besked om nye versioner i den samme kanal.

## 1.12.19-beta.31 · 2026-11-17

- **Historik:** Excel-skabelon med fem ud- og indleveringsperioder pr. kort og særskilt markering af gennemgang.
- **Daglig brug:** Vælg flere kort til mappen, og se forsidens summer med ind- og udleveringsrollen.
- **Rapport og DAR:** Vis eller skjul distriktsnumre i rapportkort og print. DAR kan øge afstanden til fravalgte huse omkring korte kanter.
- **Ydelse:** Genbrug samme geodataaflæsning, når serveren opbygger et koldt kortsvar.
- **Login og opdateringer:** Vælg at forblive logget på i op til syv dage, og få en besked om en nyere version i den samme kanal.

## 1.12.19-beta.30 · 2026-11-17

- **Korteditor:** Tegner først adressepunkter, når kortudsnittet er tilpasset. Øvrige adresser vises fortsat ved panorering og zoom.
- **Gemning:** Browseren genbruger det allerede læste JSON-svar efter en bekræftet gemning.

## 1.12.19-beta.29 · 2026-11-17

- **Korteditor:** Genbruger adressegrupper og opslag af, hvilket distriktskort en adresse tilhører. Det reducerer arbejdet ved åbning og genoptegning af store kort. Alle adresser kan stadig ses ved panorering og zoom.

## 1.12.26 · 2026-11-16

- **DAR-forslag:** Grænsen omslutter valgte adresser og kan skære hele klynger af fravalgte adresseprikker fra. Forslaget søger afstand til nabogrænser og fravalgte prikker. Ved tæt bebyggelse kan grænsen stadig ligge tæt på en adresse.
- **Korteditor:** Forslaget kontrolleres ved gemning. Hvis en valgt adresse kræver overlap med et nabodistrikt, viser editoren en advarsel. Eksisterende grænser erstattes, når brugeren gemmer et nyt forslag.
- **S-12:** Forkortede husnummerintervaller bevarer markeringen lige eller ulige.

## 1.12.27 · 2026-11-16

- **Fast sprog:** En rolle kan låse appens sprog til dansk eller engelsk.
- **Udleveringsrolle:** Begræns brugeren til Forside, Ind/udlevering og Forkyndere. Rollen kan udlevere og aflevere eksisterende kort.
- **Opfølgninger:** Brugere med adgang til kortdata kan se kort uden geografisk grænse, også når systemet blev sat op til daglig udlevering.

## 1.12.19-beta.28 · 2026-11-16

- **Roller:** Administratoren kan låse sproget til dansk eller engelsk og vælge en udleveringsrolle med adgang til Forside, Ind/udlevering og Forkyndere.
- **Opfølgninger:** Brugere med adgang til kortdata kan se kort uden geografisk grænse, også når systemet blev sat op til daglig udlevering.

## 1.12.19-beta.27 · 2026-11-16

- **DAR-grænser:** Når det ikke er muligt at holde den ønskede afstand hele vejen rundt, forsøger Foreslå grænse at rykke enkelte kanter væk fra de fravalgte adresseprikker. Hvert snit kontrolleres mod valgte adresser og nabogrænser.

## 1.12.19-beta.26 · 2026-11-16

- **DAR-grænser:** Foreslå grænse forsøger at holde omkring seks meters afstand til fravalgte adresseprikker, så husene kan få plads på et senere nabokort. Tætliggende huse kan kræve mindre afstand.

## 1.12.19-beta.25 · 2026-11-16

- **DAR-grænser:** Foreslå grænse vurderer mellemrum mellem fravalgte adresseprikker samlet. Et samlet snit kan holde både klyngen og mellemrummene udenfor, mens de valgte adresser bevares indenfor.

## 1.12.19-beta.24 · 2026-11-16

- **DAR-grænser:** Foreslå grænse kan skære et helt stykke med fravalgte adresser fra i ét snit. Den nye kant kontrolleres mod alle valgte husprikker, andre indlæste adresser og nabogrænser.

## 1.12.19-beta.23 · 2026-11-16

- **DAR-grænser:** Foreslå grænse former et sammenhængende areal omkring de valgte huse og skærer andre indlæste adresseprikker fra. Hvis der ikke findes et sikkert forslag, beholder korteditoren den aktuelle tegning. Forslag, der skal omslutte en valgt adresse i et nabodistrikt, viser en advarsel om overlap.

## 1.12.23 · 2026-11-15

- **S-12-forsiden:** Vælg et kort første–sidste-interval for hver DAR-vejlinje. Se ændringen straks i forhåndsvisningen, og gem den til print og eksport. Lige og ulige sider kan vælges hver for sig.

## 1.12.24 · 2026-11-15

- **Adresseændringer:** Brug **Afvis alle adresser uden for distriktsgrænsen** til at gennemgå og afvise de afventende DAR-adresser, der ligger uden for den gemte grænse. Adresser på grænsen samt usikre flytninger gennemgås fortsat enkeltvis.
- **Opgaver:** Brug **Marker udført eller svar** til at afslutte en opgave med en valgfri note eller et svar. Den, der fordelte opgaven, kan finde svaret under **Svar til mig**. Svaret kan slettes fra opgavehistorikken.
- **DAR-forslag:** Fejl i vejlisten viser nu kortnummer, vejnavn, postnummer og det interval, der blev slået op.
- **S-12:** Vælg visningen af lige og ulige husnumre hver for sig, og se ændringen straks. Det gemte interval bruges i print og eksport. Delte PDF’er kan opdateres fra kortet.

## 1.12.25 · 2026-11-15

- **DAR-forslag:** Den automatiske grænse holder andre kendte huse og lokalt gemte bygninger uden for kortet.
- **Nabokort:** Forslaget søger en omvej med mindst tre meters afstand til nabogrænser. En smal krydsning vises med en besked, når kortudsnittet kræver den for at forbinde de valgte huse.
- **Korteditor:** Brug **Foreslå grænse** til at beregne en ny grænse for adressevalget. Et forslag kontrolleres igen ved gemning. Hvis der ikke er en sikker grænse, kan den tegnes i hånden.

- **Læsearkiv:** Dan kortene samlet ud fra lokale kortdata, og få kortgrænser og adressepunkter i KML. Store arkiver pakkes på disk.
- **Sikkerhedskopi:** ZIP-navnet indeholder dato og klokkeslæt. Vælg Gem som i browsere med filvælger, eller brug browserens downloadindstillinger. Import understøtter ZIP-filer op til 512 MB.
- **Distrikter:** Åbn markerer kortet på listen, så markeringen passer, når du lukker kortet.
- **Samtidige rettelser:** Åbne redigeringer bevarer deres eget grundlag, mens brugerne arbejder på forskellige kort.

## 1.12.19-beta.22 · 2026-11-15

- **DAR – tilbage til det klassiske omrids:** Grænseforslaget tager igen udgangspunkt i den oprindelige brede polygon omkring de valgte adresser. Hvis en anden indlæst DAR-adresse eller en eksisterende distriktsgrænse ligger indenfor, prøver algoritmen nu at lave et lokalt indhak i stedet for at kassere hele formen og tegne en smal rute.
- **Præcise begrænsninger:** Kun andre kendte, aktive indlæste adresseprikker og nabodistrikters polygoner fungerer som hindringer. Vejbelægning, baggrundskort og bygningskonturer uden selvstændig adressetilknytning indskrænker ikke forslaget. Uundgåelige krydsninger markeres fortsat til manuel kontrol. Tidligere gemte grænser ændres ikke automatisk.

## 1.12.19-beta.21 · 2026-11-15

- **Ny DAR-grænsealgoritme:** Foreslå grænse tegner nu rummelige, enkle distrikter i stedet for tynde korridorer. I åbne områder forsøger den brede, lige linjeforløb; ved tæt bebyggelse tilpasses grænsen til de valgte adresser.
- **Relevante hindringer:** Tomme bygninger, veje, græsarealer og andet kortgrundlag spærrer ikke længere automatisk for grænsen. Kendte adresser uden for valget og tilhørende bygninger holdes fortsat ude, og nabodistrikter får fortsat afstand eller synlig advarsel ved uundgåelig krydsning. Kontrollér altid forslaget før gemning.

## 1.12.19-beta.20 · 2026-11-15

- **S-12 / husnumre:** Valget **Vis fra første til sidste** bevarer nu (lige) og (ulige) for den pågældende husnummerside. På blandede veje vises begge markeringer ved forkortede intervaller, så det tydeligt fremgår hvilke numre der hører til hver side. Forhåndsvisning, print, PDF, delte kort og læsearkiv anvender samme oplysning; de faktiske adresser og besøgstal ændres ikke.

## 1.12.19-beta.19 · 2026-11-15

- **DAR-grænser:** Forbindelser mellem de valgte huse søger mod den gemte vej, når der er plads. Grænseforslaget kan forbinde husene skråt og holder afstand til øvrige huse og nabogrænser.

## 1.12.19-beta.18 · 2026-11-15

- **DAR-grænser:** Grænseforslaget erstatter små trappetrin med længere linjer, hvor der er plads. Det beholder knæk ved huse og nabogrænser, når det kræves for at respektere adressevalget og afstanden.

## 1.12.19-beta.17 · 2026-11-15

- **DAR-forslag:** Den automatiske grænse holder andre kendte huse og lokalt gemte bygninger uden for kortet.
- **Nabokort:** Forslaget søger en omvej med mindst tre meters afstand til nabogrænser. En smal krydsning vises med en besked, når kortudsnittet kræver den for at forbinde de valgte huse.
- **Korteditor:** Brug **Foreslå grænse** til at beregne en ny grænse for adressevalget. Et forslag kontrolleres igen ved gemning. Hvis der ikke er en sikker grænse, kan den tegnes i hånden.

## 1.12.19-beta.16 · 2026-11-15

- **Læsearkiv:** Dan kortene samlet ud fra lokale kortdata, og få kortgrænser og adressepunkter i KML. Store arkiver pakkes på disk.
- **Sikkerhedskopi:** ZIP-navnet indeholder dato og klokkeslæt. Vælg Gem som i browsere med filvælger, eller brug browserens downloadindstillinger. Import understøtter ZIP-filer op til 512 MB.
- **Distrikter:** Åbn markerer kortet på listen, så markeringen passer, når du lukker kortet.
- **Samtidige rettelser:** Åbne redigeringer bevarer deres eget grundlag, mens brugerne arbejder på forskellige kort.

## 1.12.19-beta.15 · 2026-11-15

- **Distriktskort:** Se virkningen på selve forsiden, så snart du vælger et husnummerinterval. **Gem og fremvis kort** åbner den gemte forside, og tidligere delte PDF’er får en genvej til at blive opdateret.

## 1.12.22 · 2026-11-14

- **Opgaver:** Vedhæft op til fem PNG- eller JPEG-billeder. Se dem i opgavelisten og på det tilknyttede kort. Billederne gemmes lokalt og følger med i den almindelige sikkerhedskopi.
- **IB:** Gennemgå DAR-forslag for hele kortet i en tabel. Alle entydige ændringer er valgt på forhånd, og hver adresse kan fravælges.
- **Vejlinjer på kortets forside:** Saml lige og ulige numre for samme vej på én linje, og læg besøgsantallet sammen. Veje med kun lige eller ulige adresser beholder deres mærkning.

## 1.12.19-beta.14 · 2026-11-14

- **Forsidens vejlinjer:** Tilføj et valg pr. geografisk vejlinje mellem **Vis de valgte numre** (standard) og **Vis fra første til sidste**. Eksempel: de valgte adresser 3, 7, 9, 15, 25, 67 kan vises på S-12 som 3–67, uden at mellemliggende husnumre bliver tilføjet til distriktet.
- Valget gemmes kun som visning, knyttet til vejlinjens DAR-adresse-ID'er. Besøgstal, udvalgte adresser, geografiske grænser, IB og historik er uændrede. Eksisterende manuelle tilføjelser til vejlinjer bevares, og en uafklaret DAR-opdeling overskriver ikke indstillingen.
- Samme tekst anvendes i S-12, PDF/print, offentlige PNG-kort, backup og CSV-læsearkiv. Ændring kræver genprint. Danske/engelske regressionstests med fiktive vejnumre og uændret adresseudvalg. Stable er urørt.

## 1.12.19-beta.13 · 2026-11-14

- **Adresseændringer / Opfølgninger:** Tilføj knappen »Afvis alle adresser uden for distriktsgrænsen« med forhåndsvisning af konkrete afventende adresser, antal og manuel bekræftelse. Grænsen kontrolleres på serveren ud fra den gemte samlede distriktsgrænse, aldrig ud fra fælles vejnavn.
- Behold adresser på selve grænsen. Flytninger fra adresser indenfor grænsen og poster med manglende/usikre koordinater skal fortsat gennemgås enkeltvis. Afvisningen fjerner kun afventende ændringer og bevarer kort, IB, historik, udleveringer og hentede DAR-adresser.
- Afvisningen er atomisk og afviser forældede forhåndsvisninger, dobbelthandlinger og samtidige adressekontroller. Funktionen er rettighedsstyret og testet med fiktive adresser på samme vej, på/uden for grænsen og ved ændring af grænsen. Stable er ikke ændret.

## 1.12.19-beta.12 · 2026-11-14

- **DAR-adresseforslag:** Vis kortnummer, konkret vejnavn, bekræftet postnummer og de husnummerintervaller fra vejlisten, der var under behandling, når en vej ikke kan findes i DAR. Behold den oprindelige fejlårsag og gør tydeligt, at DAR ikke dermed har udpeget et bestemt fejlagtigt husnummer.
- Behold fejlbeskeden på skærmen, indtil brugeren prøver igen eller forlader visningen. Vis tilsvarende præcis vej, postnummer og interval, hvis ingen aktive DAR-adresser matcher nummerintervallet, eller intervallet er ugyldigt.
- Regressionstest med opdigtede vejnavne og husnumre, dansk/engelsk, sikker HTML-visning, mobil/desktop, ingen utilsigtet kortgemning. Ingen ændringer i Stable.

## 1.12.19-beta.11 · 2026-11-14

- **Opgaver og svar:** Erstat den lille runde knap med en synlig knap med flueben og teksten »Marker udført eller svar«. Gør afslutning og valgfrit svar let at finde på computer, tablet og mobil.
- Brug en særskilt »Genåbn«-knap for afsluttede opgaver, og vis »Ikke forfalden« for opgaver, der endnu ikke kan afsluttes. Knappen åbner stadig den eksisterende svar-/bekræftelsesdialog og ændrer ikke opgaven, før brugeren gemmer.
- Bevar opgavehistorik, rettigheder, gentagelser og eksisterende kortdata. Udvid browsertesten med dansk mobilknap, engelske tilstande og svar-flow.

## 1.12.19-beta.10 · 2026-11-14

- **DAR-adresser fra vejliste:** Fjern genbrugsoptimeringen fra beta.9 efter brugerfeedback om manglende hastighedsforbedring. Genindfør den oprindelige funktion, der henter alle bekræftede veje på ny fra DAR, før adresser foreslås.
- Fjern afkrydsning for genhentning, lokal optællingsbesked og tilhørende cachekode. Bevar normal forhåndsvisning, konfliktkontrol og eksplicit godkendelse før kortgemning. Øvrige betaændringer og Stable påvirkes ikke.

## 1.12.19-beta.9 · 2026-11-14

- **DAR-adresser fra vejliste:** Genbrug komplette, lokalt hentede DAR-veje uden en ny forespørgsel. Hent automatisk kun manglende veje; en delvis adresseimport tæller ikke som en komplet vej.
- Tilføj et tydeligt valg, hvis alle veje ønskes hentet på ny fra DAR. Vis hvor mange veje der blev genbrugt og hentet. Postnummer, aktive adresseintervaller og den normale godkendelse før kortgemning kontrolleres fortsat.
- Udvid prøver med opdigtede veje, delvise downloads, blandede lokale/manglende veje og mobil-/desktop-browserforløb. Stable ændres ikke af betaudgivelsen.

## 1.12.19-beta.8 · 2026-11-14

- **Opgaver:** Skriv et valgfrit svar ved afslutning. Den, der fordelte opgaven, kan finde det under Svar til mig. Slet svaret fra afslutningshistorikken, hvis det skal fjernes.

## 1.12.19-beta.7 · 2026-11-14

- **Opgaver:** Vedhæft op til fem PNG- eller JPEG-billeder. Se dem i opgavelisten og på det tilknyttede kort. Billederne gemmes lokalt og følger med i den almindelige sikkerhedskopi.
- **IB:** Gennemgå DAR-forslag for hele kortet i en tabel. Alle entydige ændringer er valgt på forhånd, og hver adresse kan fravælges.
- **Vejlinjer på kortets forside:** Saml lige og ulige numre for samme vej på én linje, og læg besøgsantallet sammen. Veje med kun lige eller ulige adresser beholder deres mærkning.

## 1.12.21 · 2026-11-12

- **Samlet Stable efter Beta 1.12.19-beta.6:** Saml forbedringerne fra beta.5 og beta.6 i en ny Stable-udgave, med samme programkode som den kontrollerede beta samt særskilt Stable-version.
- **Forkyndere og kort:** Gruppedelte lister og korrekte optællinger, bekræftet sletning, massehandling til mappen og separate offentlige/interne distriktsnumre med stabile kort-ID'er.
- **Gennemgange og rapporter:** Bedre historikredigering, vejledning til KTM-besøg, eksplicit rapportperiode og genskabt tidslinje med »Sidste KTM besøg«.
- **Kort, DAR og print:** S-13-forhåndsvisning på mobil, OSM-genprøvning eller rapport uden baggrundskort, valgfrie DAR-forsidetekster og begrænsede S-12-layoutjusteringer.
- **Opgaver og deling:** Reversibelt »Se bort fra« på opfølgninger, tydelig uploadstatus og sikker genprøve i Google Drive samt kontrollerede forslag til distriktsopdeling.
- Bevar Stable og Beta som separate installationer med egne data, login og porte. Mac-server-udgivelse kræver fortsat sin særskilte fysiske godkendelse.

## 1.12.19-beta.6 · 2026-11-12

- **DAR på kortets forside:** Tilføj valgfri fritekst til vejnavn og husnumre. Forsiden viser DAR-vejlinjen efterfulgt af din tekst. Tidligere gemt fritekst bevares som et supplement.

## 1.12.19-beta.5 · 2026-11-12

- **Forkyndere:** Vis korrekte totaler og filtrerede optællinger, gruppér efter menighedsgruppe og kræv bekræftelse før sikker sletning. Bevar rettigheder og historiske udleveringer.
- **Gennemgange og historik:** Giv en mere overskuelig historikvisning med kontrolleret redigering af kendte datoer og bevar oprindelige registreringer.
- **KTM-besøg:** Vis tydeligt »Vælg tirsdagen i KTM-ugen«, uden at slette tidligere bemærkninger andre steder.
- **Mobil og kortgrundlag:** Vis S-13 direkte på telefon/tablet og giv mulighed for at prøve OpenStreetMap igen eller generere rapporten uden baggrundskort ved fejl og timeout.
- **Massehandling:** Læg flere specifikt udvalgte distriktskort i mappen med konfliktkontrol, rettigheder, bekræftelse og korrekt status.
- **Distriktsnumre:** Adskil offentligt og internt distriktnummer, og bevar kortets tekniske ID, adresse- og udleveringsrelationer ved kontrolleret omnummerering.
- **Rapportprint:** Vælg kalenderår, tjenesteår, seneste 12 måneder eller alle tre bevidst; bevar månedstidslinjen og markeringen »Sidste KTM besøg«.
- **Opfølgninger:** Tilføj reversibelt »Se bort fra« med historik, genaktivering og adgangskontrol uden at skjule kritiske fejl.
- **Google Drive:** Vis faktiske trin ved kortgenerering og upload, undgå dobbeltbehandling, og tillad sikker genprøve med fornyet forhåndsgodkendelse.
- **DAR-forsidetekst:** Overstyr vej- og husnummeretiketter manuelt uden at ændre de originale DAR-adresser, og bevar ens udtryk på kort og eksport.
- **S-12-layout:** Justér små, begrænsede tekst- og QR-positioner pr. skabelon med nulstilling; bevar læsbar QR og korrekt A4/IB-fortsættelse.
- **Opdelingsforslag:** Indstil lokalt maksimum for besøg pr. kort, og ignorer eller genaktivér konkrete forslag uden automatisk omfordeling.
- Kør syntetiske sikkerheds-, adgangs-, PDF-, print-, responsiv-, platform- og backup-regressionstests. Dette er **Beta**; Stable ændres ikke.

## 1.12.20 · 2026-11-09

- Overfør de afprøvede forbedringer fra Beta 1.12.19-beta.4 til Stable: personlig påmindelse om åbne opgaver med adgangsstyret automatisk opdatering og genvej til brugerens egne opgaver.
- Bevar og vis korrekt de vejledende kortantal for forkynderroller ved brugerkonti. Vejledningen begrænser ikke udlevering.
- Vælg allerede eksisterende kort til den daglige mappe uden dubletter; sortér distriktskort efter længst tid siden gennemgang uden at miste filtrene.
- Forbedr IB-bagsidens udskrivning i originalstørrelse med korrekt sideopdeling, og bevar historiske opgavelister og profilrettigheder.
- Hold Stable og Home Assistant Beta adskilt med egne data og porte. Versionsnummer og afprøvede Stable-pakker opdateres særskilt.

## 1.12.19-beta.4 · 2026-11-09

- Vis brugerens egne aktuelle, åbne opgaver ved den personlige velkomst, og giv en genvej til filtrene **Åbne** og **Mine opgaver**.
- Hold optællingen privat og rettighedsstyret. Opdater automatisk via den eksisterende profilstatus, også når en anden bruger ændrer opgaver.
- Bevar historiske opgaver, noter, opfølgninger, tidsfrister og menutællere; ret JavaScript-kontraktfejlen fra det nye personfilter.
- Test med opdigtede administrator-/redaktørkonti, forskellige læserettigheder, opgavetællinger, ændret ansvar og mobil/desktop. Stable 1.12.19 påvirkes ikke.

## 1.12.19-beta.3 · 2026-11-09

- Ret en fejl, hvor vejledende kortantal blev nulstillet til rollefordelingen efter gemning med brugerprofiler. Gemte tal bevares og vises korrekt efter opdatering.
- Vis de vejledende antal til brugere med adgang til forkyndere, uden at give ekstra redigeringsrettigheder eller adgang til anden administration.
- Tilføj HTTP- og browsertests af gemning, genindlæsning og mobilvisning med opdigtede konti. Anbefalingerne begrænser aldrig udlevering.

## 1.12.19-beta.2 · 2026-11-09

- Udnyt bagsiden af det originale IB-kort på 94 × 146 mm bedre. Alle oplysninger bevares, og ekstra kortsider laves kun ved behov; A4 er fortsat kontrolark.
- Erstat oprettelse af nye kortnumre under daglig brug med søgning og bekræftet placering af et eksisterende kort i mappen. Identitet, udlevering og historik bevares.
- Flyt sorteringen **Længst siden gennemgang** til distriktskortoversigten, uafhængigt af øvrige filtre; kort uden kendt dato vises først.
- Vis nuværende og vejledende antal aktive kort efter lokalt indstillede roller for forkyndere, pionerer, gruppeassistenter og tilsynsmænd. Ved flere roller bruges det højeste forslag uden spærring.
- Test IB, kortsøgning, mappeflytning, sortering, roller, filtre og mobil/desktop med opdigtede data. Stable 1.12.19 ændres ikke.

## 1.12.19-beta.1

- Synkronisér Beta med den verificerede Stable 1.12.19. Bevar særskilte program- og datamapper, port 8788 i Home Assistant, logins og native installationsidentiteter. Nye funktioner prøves først i Beta.

## 1.12.19

- Muliggør lokal sikkerhedskopi af forbindelser i Chrome via browserbaseret kryptering, også over privat HTTP. Eksisterende krypterede filer fungerer fortsat.
- Brug den almindelige, opmålte printmotor til forsider fra læsearkivet, også med bogstavhusnumre og arkiverede kort.
- Lad brugeren vælge husnumre og forbindelsesstreger på Drive-kort; alle røde besøgsprikker bevares, og ændrede billeder kræver ny godkendelse.
- Vis den autentificerede bruger i aktivitetsoversigten og 48-timers gendannelse; opfind aldrig navne på ældre hændelser.
- Brug **Gem som**, hvor browseren tillader det, og forklar ellers downloadindstillingerne. Fjern det gamle Tally-menulink.
- Native macOS-installationer til Intel/Apple Silicon og Windows Setup bevarer datamappen. Ejeren bekræftede installation og opdatering 8. november 2026.
- Home Assistant får sin egen Supervisor TCP-watchdog. Mac-serveren afventer fortsat særskilt fysisk LAN/VPN-test.
- Stable er den verificerede basis; Beta får samme funktioner, men beholder særskilte data og login.

## 1.12.18 · 2026-11-07

- Undgå deadlock mellem Home Assistants statusarbejder og en gemt oversigt, når printgodkendelse gemmes.
- Indlæs printvalideringsdata én gang pr. oversigt eller batch i stedet for at hente alle gemte kortbilleder gentagne gange.
- Deaktivér godkendelsesknapper under gemning, og ignorér hurtige gentagne klik.
- Kontrollér sletning af udlevering mod historikken for netop det valgte kort; uvedkommende baggrundsgemninger må ikke tvinge genindlæsning, men reelle historikændringer skal stadig blokere forældet sletning.
- Skjul afsluttede adressekontroller med nul fund fra forsiden, og fjern tomme gennemgangshandlinger; tidsplanen findes fortsat i indstillingerne.
- Udgiv kort med alle røde prikker, selv når ikke alle husnumre kan placeres tydeligt på tætte kort.
- Test 380 kort/760 sider, samtidige HTTP-godkendelser, printtokener, deadlock og dobbeltklik.

## 1.12.17 · 2026-11-07

- Dan Google Drive-PDF'ens forside med den normale printskabelon, browseropsætning og vejgruppering på dansk og engelsk i stedet for en særskilt tilnærmelse.
- Godkend flere printede for- og bagsider samlet efter gennemgang og udtrykkelig bekræftelse. Ændret indhold afviser hele batchen; forhåndsvisning og print godkender aldrig automatisk.
- Bevar de godkendte røde prikker, husnumre og PDF'ens struktur med to sider.

## 1.12.16 · 2026-11-06

- Del én Google Drive-PDF på to sider: først det digitale kort og derefter hele den printbare forside. Lange vejlinjer ombrydes.
- Bevar forbindelsen mellem husnumre og deres røde prikker med hjælpelinjer i tætte områder.
- Tilføj menighedsnavn på intern rapports forside samt ringdiagrammer for gennemgange og kortplacering.

## 1.12.15 · 2026-11-06

- Vis alle gemte adresser som røde prikker med husnumre på det offentlige Drive-/QR-billede. IB-listen forbliver på det fysiske korts bagside.
- Tilføj link til den tosprogede vejledning under Hjælp, og fjern dobbelte genveje til opsætning og brugeradministration.
- Medtag kortlagte besøgssteder og IB-poster inden for distriktsgrænsen i rapporten med uændret adgangskontrol.

## 1.12.14 · 2026-11-06

- Bevar alle almindelige røde adresse- og IB-besøgsmarkører på private distriktskort, samlede kort og lokale PNG-filer, også ved tætte eller sammenfaldende koordinater.
- På udtrykkeligt godkendte offentlige Drive-/QR-billeder vises gemte IB-steder som neutrale adresseprikker med godkendte husnumre, uden privat IB-status eller noter. De tælles som gemte punkter, men ikke som resterende besøg.
- Kontrollér daterede PNG-billeder i 2200 × 1560 og godkendelsen; eksisterende Drive-/QR-links ændres først ved ny, godkendt billedudgave. Præcisér privatlivsvejledning på begge sprog.

## 1.12.13 · 2026-11-05

- Slet en enkelt fejlagtig udlevering fra Historik efter kontrol af kort, forkynder, datoer og status. Vælg fysisk placering ved sletning af en aktiv udlevering. Bevar gennemgange og noter; udleveringen kan gendannes i 48 timer, medmindre en nyere udlevering skaber konflikt.

## 1.12.12 · 2026-11-05

- Hold tætsiddende besøgsprikker adskilt i digitale distriktskort og PNG'er, også ved eksport efter zoom. Tidligere delte billeder kan gendannes og godkendes igen på samme Google Drive-fil og QR-link.

## 1.12.11 · 2026-11-05

- Vis en besøgsmarkør ved hver gemt kortkoordinat, også i fokuseret kortvisning, så forskellige steder ikke smelter sammen til én rød prik.
- Fortsæt lange IB-bagsider på tydeligt mærkede ekstra printsider. Søg på dato eller adresse, og print en samlet oversigt uden at opfinde dag eller måned for upræcise datoer.
- Tilbyd et gennemgået lokalt adresseforslag til en manuel IB-linje. Intet tilknyttes automatisk; post-ID og registreret dato bevares, og linjen må forblive manuel.
- Hold forbindelser adskilt fra data- og kontobackup. En forbindelsesadministrator kan lave browserkrypteret backup af Google Drive, Datafordeler og Adressevælger med egen adgangsfrase og gendanne den efter udtrykkelig godkendelse.
- Forbered fem uafhængige udgivelsesspor fra samme kode/version: Home Assistant, macOS-app, macOS-server, Windows-app og Windows-server. Første desktoppakker er platformmærkede Python-ZIP'er, ikke DMG/EXE.

## 1.12.10 · 2026-11-04

- Kræv gennemgang af præcis kort, dato og udlevering før sletning af en fejlagtig gennemgang. Aktiv udlevering bevares, seneste gennemgang genberegnes, og den slettede dato dukker ikke op igen via historikken.
- Vis kun den valgte rapportperiode: kalenderår, tjenesteår eller seneste 12 måneder. Tal, diagrammer og kort følger valget.

## 1.12.9 · 2026-11-04

- Udlever kort direkte fra kassen, flyt valgte kort mellem kassen og mappen i oversigten, og vis deres aktuelle placering.
- Medtag originale engelske S-12- og S-13-PDF'er uændret. Formularsprog kan vælges separat for hver printside og huskes; rapportformularer følger brugerfladens sprog.
- Brug særskilt engelsk S-13-feltkort/baggrund i browser og PDF. Dansk S-13-PDF forbliver byteidentisk med 1.12.8; datoer, navne, adresseudvalg og besøgstal bevares.
- Tilbyd engelske originalfiler i app og på website; bevar danske formularer og adskilte Beta-/Stable-data.

## 1.12.8 · 2026-11-02

- Vis sammenhængende husnummerintervaller på fysiske forsider uden at splitte ved interne bogstavvarianter. Manglende grundnumre giver brud; sidste bogstav (fx 3–9B) og separate lige/ulige rækker bevares.
- Beregn vejoversigter fra gemt adressemedlemskab, også efter kold genindlæsning, uden ændringer af besøg, manuelle vejtekster, offentlig kortprivatliv eller originalformularer.

## 1.12.7 · 2026-11-02

- Gendan kompakte, præcise vejintervaller med `&` ved huller, separate lige/ulige linjer og intervaller for sammenhængende bogstavnumre. Kombinér adressetyper på forside uden at ændre besøg eller gemte adresser.
- Beskyt formularens oprindelige sidefod mod overlappende vejtekster. Tilpas tætte forsider inden for det tilladte område, og blokér print med tydelig fejl, hvis indholdet ikke kan være der.
- Tilføj browsertest af tætte forsider, mobil/desktop og print i original størrelse. S-12-/S-13-originaler ændres ikke.
- Brug nyt versionsnummer, så installationer med 1.12.6 får en normal Home Assistant-opdatering.

## 1.12.6 · 2026-11-02

- Ret vejlabels, der mistede oplysninger: hold lige og ulige numre adskilt, bevar huller og bogstavnumre, ombryd lange linjer, og kræv ny printgennemgang af reparerede geografiske etiketter.
- Forstå hele veje, **kun lige/ulige** og intervaller som **23–25 & 24–26** i gennemgåede DAR-forslag. Bevar paritetskrav, og medtag alle lejligheder under valgte husnumre.
- Lad IB-import starte med eksplicitte manuelle linjer uden DAR; indlæs forsider og bagsider fra separate Excel-/CSV-filer, bevar datoer, og print uden geografiske adresser.
- Tilknyt senere én manuel IB-linje til én konkret adresse på samme kort. Ændret importpolitik kræver ny forhåndsvisning; eksisterende poster genkobles aldrig i stilhed.
- Forklar kolonnemapping fra egne filer og DAR's valgfrie rolle i den engelske importvejledning.

## 1.12.5 · 2026-11-02

- Bevar kendt måned/år, kun årstal eller bogstavelig datoformulering ved import og manuel oprettelse af IB. Opfind aldrig dag/måned; oplysningerne bevares ved redigering, print, privat eksport og backup.
- Foreslå DAR-adresser ud fra kortets eksisterende vejnavne og husnummerintervaller efter bekræftelse af postnummer. Hent hele veje, gennemgå alle enheder og grænseforslag, og gem først efter bekræftelse. Forældede data, reserverede enheder og uklare intervaller blokerer usikker anvendelse.
- Markér ændret forside til print; bevar udleveringer, gennemgangshistorik og IB-poster.
- Overfør aktuelle Drive-ønsker med deres oprindelige prioritet til planen. Internationale adresser og engelske originalformularer behandles senere.

## 1.12.4 · Opgaveansvar og manuel fordeling

- Giv mulighed for ansvarlige brugere på opgaver, private egne etiketter, opgavefiltre og tilknyttede opfølgninger.
- Tilføj manuelt forslag til opdeling/flytning med præcis forhåndsvisning af adresser og atomisk flytning af tilhørende IB-poster.
- Bevar seneste datoreference til planlægning, eller brug midlertidige kort med udlevering, aflevering og afslutning; historik og genprintopgaver bevares.
- Færdiggør erklærede engelske brugerfladetekster, opgave- og vedligeholdelsesfunktioner og læsbare konfliktfelter; originalformularer og brugerdata beholder sproget.
- Bevar den gendannede forside, roller, guider, import og særskilte Beta-data.

## 1.12.3 · Gendan den velkendte forside

- Gendan den velkendte forside for profilbrugere med relevante rettigheder, herunder ringdiagrammer, genveje, nøgletal, månedssammenligning og opfølgninger.
- Giv brugere med kun opsummeringsadgang samme forside baseret på samlede tal uden adgang til private registreringer eller ændring af rapportrettigheder.
- Bevar rapporten med tre perioder på siden Rapporter.

## 1.12.2 · Profiler, sikker gemning og fleksibel import

- Tilføj personlige profiler, administratorstyrede roller, separate oversigtsrettigheder til forside og rapporter samt rettighedsfiltrerede personlige guider.
- Understøt valg af ark, overskriftsrække og kolonner ved import af understøttede kort- og IB-regneark, med forhåndsvisning og godkendelse.
- Vis pålidelige gemmekvitteringer, bevar editorens udgangspunkt og konfliktforslag, og afslut rundtur sikkert.
- Forbedr rapporter og tillad godkendte manuelle vejlinjer på onlinekortets forside.
- Tilføj engelsksproget README, førstegangsgrænseflade og dokumentation samt en demo med to fiktive rollevisninger. Originale printformularer ændres ikke; oversættelsen er fortsat delvis.

## 1.12.2-beta.83 · Gemning, rundtur og manuelle onlinekort

- Uændrede formularer gemmes ikke igen; samtidige kladder beholder deres eget udgangspunkt og konfliktforslag.
- En gemt ændring kaldes ikke afvist ved efterfølgende læsefejl. Reelt udløb forklares med bevarede felter.
- Rundturens sidste trin fungerer også efter opsætningsdialogen.
- Onlineforsiden kan vise sikre manuelle vejlinjer uden gættet geografi eller besøgstal. Godkendelse og samme QR bevares.
- Rapporten viser tre perioder og aktuelle gennemgangs-/udleveringstal; original S-13 er bevaret.
- Flere profil-, backup- og konflikttekster er oversat. Engelsk er fortsat delvis.
- Rettigheder ved sammensatte handlinger, databackuppens afgrænsning og håndtering af ufuldstændige forespørgsler er strammet.

## 1.12.2-beta.82 · Læsbare rettelser og datoer på onlinekort

- Gennemgå samtidige rettelser som almindelige felter med vejnavn, numre, besøg og adressetype. Kortgrænser vises grafisk.
- Se seneste registrerede gennemgang og den aktuelle udleveringsdato på onlinekortet.
- Godkend kortbilledet og datoopdateringen én gang. Datoerne kan derefter ajourføres på samme Google-fil og QR-link.
- Adresse-, grænse- og IB-ændringer kræver stadig et nyt godkendt billede. Gendannelse genoptager ikke tidligere uploads.
- Fjern offentlig adgang stopper også datoopdateringen, mens en eventuel lukning hos Google afventer bekræftelse.

## 1.12.2-beta.81 · Tjenestegrupper og gruppeimport

- Angiv tjenestegruppe, tilsynsmand eller assistent og en særskilt pionermarkering på forkynderen.
- Filtrér forkyndere efter gruppe, og se gruppen sammen med deres kort og historik.
- Importér en gruppeliste fra Excel eller CSV. Se nye navne og før/efter-oplysninger før samlet godkendelse.
- Bevar eksisterende udlån, historik og identitet. Gruppefunktioner opretter ingen brugerkonti eller rettigheder.
- Samtidige uafhængige rettelser bevares; forskellige gruppevalg gemmes til gennemgang.

## 1.12.2-beta.80 · Vejintervaller og kortregister

- Importér kortnumre, manuelle vejlinjer og intervaller som 1–19 fra Excel eller CSV.
- Brug kortene uden geografiske adresser. Vælg adresser kort for kort senere med samme kortnummer, IB og historik.
- Manglende besøgstal vises som ukendt på kort, print og i totaler. Intervaller tælles ikke automatisk.
- Udfyld et kendt besøgstal senere. Tidligere gennemgange med ukendt antal bevares uændret.

## 1.12.2-beta.79 · IB fra Excel

- Hent Excel-skabelon, og upload XLSX eller CSV direkte i den lokale app.
- Gennemgå manglende oplysninger og manuelle linjer. Adresser uden sikkert match kan skrives på et valgt kort efter din bekræftelse.
- Se og ret et manglende postnummer bagefter. Dubletter og eksisterende IB bevares; kun bagsiden markeres til genprint.
- Samtidige dato- og postnummerrettelser bevares. Forskellige rettelser til samme postnummer gemmes til gennemgang.

## 1.12.2-beta.78 · Adressekontrol og driftsbeskeder

- Adressekontrollen prøver hurtigt igen efter korte afbrydelser og bevarer færdige udsnit. Gentagne fejl, kildeventetid og ressourcepres giver en passende pause.
- Se den seneste afbrydelse, fremdriften og tidspunktet for næste forsøg. Længere arbejdsrunder kan genoptages.
- Vis LTM-driftsstatus i Home Assistant. Importér en klar beskedopskrift, vælg din telefon og tilføj egne noter. En særskilt prøve sender én besked uden overbelastning eller dataændringer.
- HA-appen får adgang til Home Assistants lokale API for at aflevere status. Afleveringen kan slås fra i appens HA-indstillinger. Se vejledningen om adgangens omfang.

## 1.12.2-beta.77 · Profilrettelser og backup i appen

- Vælg den tidligere eller senere rettelse i en tydeligere konfliktvisning. Påmindelsen opdateres straks efter gennemgang.
- Hent og gendan en separat kontobackup under Backup og vedligeholdelse. Gendannelse kræver adgangskode, forhåndsvisning og bekræftelse.
- Vælg pr. rolle, om brugeren skal se påmindelsen om databackup. Det giver ikke adgang til selve sikkerhedskopien.
- Brugere og roller har egen indstillingsfane. Datafordeler og Google Drive er samlet under Forbindelser, som kan skjules efter rolle.
- Forsiden byder den indloggede bruger velkommen. Opfølgninger forklarer tydeligere næste handling.

## 1.12.2-beta.76 · Brugere og samtidige rettelser

- Aktivér personligt login fra den eksisterende installation. Distriktsdata bevares.
- Opret brugere og egne roller, og vælg læse- og skriverettigheder i appen.
- Gem uafhængige rettelser samtidig. Ved uenighed bevares udgangspunktet og begge rettelser til gennemgang med påmindelse på forsiden.
- Se nylig aktivitet, og giv hver ny profil sin egen introduktion.
- Rolleændringer gælder også åbne sessioner. En mistet gemmekvittering kræver stadig kontrol før næste ændring.
- Separat lokal kontobackup og administratorgendannelse er beskrevet i brugervejledningen. Almindelig databackup indeholder ikke konti.
- Lokal stop/opdatering fungerer også med profiler. Udlevering til en eksisterende forkynder kræver ikke ret til at oprette nye forkyndere.

## 1.12.2-beta.75 · Privat server på valgt adresse

- Startguiden genfinder nu serveren på den private adresse, den faktisk lytter på.
- Serverens statuskontrol bruger den lokale forbindelse direkte.
- Beta.74s startguide og adskilte data er bevaret. W74 er fortsat åbent.

## 1.12.2-beta.74 · Startguide til egen computer og server

- Ny fælles startguide til Mac, Windows og Linux med valg af lokal brug eller privat server.
- Serveren får eget login og data, lytter på den valgte private adresse og åbner ingen browser.
- Udgivelsen har nu også en samlet programpakke til egen computer. Python skal fortsat installeres separat.
- W74 er delvist leveret; et separat appvindue og selvstændige installationer mangler. OCR-arbejdet er fortsat på pause.

## 1.12.2-beta.73 · Billedimport og opfølgninger

- IB-billeder i PNG, JPG og JPEG kan åbnes og læses lokalt. En fejl i appens billedregler er rettet.
- Tallet ved Opfølgninger indlæses fra start, uden at du skal åbne fanen først.
- Billedimport kræver stadig gennemgang af adresser og datoer samt din godkendelse.

## 1.12.2-beta.72 · IB-billeder og sikker afslutning

IB fra billeder omfatter nu også kontrolleret afslutning, når selve LTM lukkes under en billedlæsning. Den lokale OCR-proces stoppes og dens midlertidige filer ryddes op, før serveren lukker. Kø, kortvalg, redigerbar tekst, præcise adresser/datoer og godkendelse er som i beta.71. Ingen ekstern AI eller cloud-OCR. S-12-forsider er fortsat ikke med.

## 1.12.2-beta.71 · Lokal IB-import fra billeder

Indstillinger → Import har nu IB fra billeder. Vælg op til 20 PNG-/JPEG-billeder i kø. Hvert billede læses på det lokale LTM-system, får sit eget kortvalg og redigerbar tekst samt forslag. Hver linje skal have en adresse fra det valgte kort og en kontrolleret dato eller springes over ved dit valg. Forhåndsvisningen og IMPORTÉR IB kræves før gemning. Næste billede startes manuelt; tidligere godkendte filer bevares ved lukning eller fejl.

HA-pakken medtager lokal Tesseract med dansk og engelsk. På Mac og Windows kræves en separat lokal Tesseract-installation; appen viser, hvis den mangler. Ingen ekstern AI, cloud-OCR eller automatisk adresseoprettelse bruges. S-12-forsider, automatisk fortolkning af flere spalter og fuld W85 er fortsat åbne. Håndskrift og uklare billeder kan kræve manuel rettelse.

## 1.12.2-beta.70 · Overlappende kortgrænser

Opfølgninger advarer, når to gemte distriktskortgrænser dækker et fælles areal. Hver berørt kombination vises én gang med links til begge kort. Du kan søge på begge kortnumre og navne. Fælles kanter og hjørner udløser ingen advarsel; adresser valgt på flere kort vises fortsat som egne punkter.

Kontrollen bruger de lokalt gemte grænser og ændrer ingen kort eller adresser. Grænser skal rettes manuelt, hvis overlappet er utilsigtet. Dansk/engelsk og telefon/tablet understøttes. Foto- og IB-genkendelse er fortsat under udvikling.

## 1.12.2-beta.69 · Færdig, når ændringen er gemt

- Permanent sletning og almindelige ændringer får den opdaterede oversigt med, når gemningen bekræftes. Du skal derfor ikke vente på en ekstra hentning eller skifte menu for at se resultatet.
- Hvis forbindelsen afbrydes eller svaret ikke kan læses, bliver du stadig bedt om at kontrollere resultatet, før du prøver igen.
- Datafordelerens nøgle og forbindelseskontrol findes nu under Indstillinger → Forbindelser. Hent adresser har en genvej dertil. Din gemte nøgle bevares.
- Udseende, samlet Import og Opfølgninger samt filkøen fra de seneste betaer er med.

## 1.12.2-beta.68 · Vælg dit udseende og prøv det nye overblik

- Vælg Mørkt, Lyst eller Følg enheden nederst i menuen. Valget huskes i din browser og kan skiftes uden at miste åbne formularer.
- Demoen bruger appens fælles designfiler og viser den samme opbygning på forside, genveje og nøgletal. Den har eksempelvisninger for Opfølgninger og Kort og adresser; alle oplysninger er stadig opdigtede.
- Adressevejledningen er gennemgået på dansk og engelsk med aktuelle menuer, hentestatus, genoptagelse og gennemgang af adresseændringer. Gamle beskeder om en manglende afprøvning er fjernet.
- Filkøen fra beta.67 er med. Automatisk genkendelse af billeder er fortsat under planlægning.

## 1.12.2-beta.67 · Flere kortfiler i kø

- Vælg op til 20 Excel-/CSV-filer til kortimport. Hver fil får sin egen forhåndsvisning og godkendelse; næste fil importeres ikke automatisk.
- Se den aktuelle fil, importerede filer og filer, du har sprunget over. Allerede godkendte filer bevares ved lukning eller fejl.
- Grænsen er 2 MB pr. fil og 20 MB samlet. Filerne behandles fortsat på dit eget system.
- Dette er første trin mod lettere masseimport. Fotos og automatisk tekstgenkendelse er endnu ikke med.

## 1.12.2-beta.66 · Import og opfølgninger samlet

- Import af historik, distriktskort og IB findes nu under Indstillinger → Import. Du gennemgår og godkender stadig oplysningerne, før de gemmes.
- Den nye menu Opfølgninger samler kortkontrol, genprint, langvarige udleveringer og adresseændringer. Hvert forhold får sin egen linje og tæller; forside og bagside tæller hver for sig.
- Forsiden åbner det fælles overblik. Genprint og kortkontrol er flyttet fra Kort og adresser, så du har ét sted at følge op.
- Søgning, filtre og dansk/engelsk er med i det nye overblik. Åbning af import eller opfølgninger ændrer ingen registreringer.
- Forbedringerne fra beta.65 med tydelig adressehentning og mindre unødig dataoverførsel er med.

## 1.12.2-beta.65 · Mindre ventetid og tydelig adressehentning

Samler forbedringerne nedenfor og sikrer samtidig, at almindelig kortgemning ikke starter en ekstra hentning af kortdata.

## 1.12.2-beta.64 · Bedre overblik under adressehentning

- Adressehentning viser, hvad den arbejder med, og hvor mange adresser der er modtaget. Antallet tælles uden dubletter ved nye forsøg. Der vises ingen gættet resttid.
- Større adresseområder deles også i mindre udsnit, når ét opslag kræver for mange forespørgsler. Færdige udsnit bevares, hvis hentningen må fortsættes senere.
- Gemning viser tydeligt, når ændringen er gemt, mens oversigten opdateres. Sletning og gendannelse af oplysninger uden kortændringer henter ikke længere alle kortdata igen.
- Rettelsen fra stabil 1.12.1 er bevaret: almindelig gemning og udlevering kræver ikke unødig genindlæsning.

## 1.12.2-beta.63 · Flere små forbedringer i daglig brug

- Ugentlige opgaver tæller først fra den dag, de skal udføres. Når de markeres udført, fortsætter de til næste dato med bevaret historik.
- Digitale kort har en lysere baggrund, så røde besøgsprikker og husnumre er tydeligere. Tidligere delte billeder opdateres først, når et nyt billede godkendes.
- Tekster om lokal lagring og adressehentning passer nu også til Home Assistant, Windows og andre enheder.
- Gemte visninger vises ved den geografiske kortoversigt.
- GitHub-forsiden har fire løse filer. Engelsk introduktion, bidragsvejledning og Mac-hjælp ligger i mapper; den gamle danske dublet er fjernet.
- Rettelsen fra 1.12.1 er med: almindelig gemning og udlevering kræver ikke genindlæsning efter ændringer i baggrunden.

## 1.12.1 · Arbejd videre uden unødig genindlæsning

Fjerner den generelle afvisning af ændringer fra andre faner/enheder, indtil brugerprofiler og samtidig redigering bliver udviklet samlet. Kort kan fortsat udleveres og rettes, når Google-delingen skifter status i baggrunden. Kontrol af kort, datoer og dobbelte udleveringer er bevaret. [Læs nyheder og opdateringsråd](https://github.com/Bib007/LTM-Local-Territory-Manager/blob/main/docs/RELEASE-NOTES.md).


## 1.12.0 · Mere overblik over dine distriktskort

En samlet opstartsguide, import af eksisterende kort og udleveringer, bedre telefon-/tabletbetjening og et tydeligere overblik i det daglige. Arbejd med adresser og kort, gem opgaver, print oversigter, og vælg selv, om du vil dele kortbilleder med QR-koder.

Læs [nyhederne og opdateringsvejledningen](https://github.com/Bib007/LTM-Local-Territory-Manager/blob/main/docs/RELEASE-NOTES.md). Tag en privat sikkerhedskopi i appen før opdatering.

## 1.12.0-beta.62 · Sikkerhedskontrol før stabil

- Opdatér den lokale PDF-læser fra pypdf 6.10.0 til 6.21.2 med kendte rettelser til ressourceforbrug. Bevar separat importproces, tids-/hukommelsesgrænser og lokal behandling.
- Afvis DTD/XML-entiteter i XLSX-parseren uanset XML-kodning; almindelige UTF-16-ark fungerer fortsat.
- Udvid API-prøver for login, tokens, fremmed Origin og filstier. Tilføj afhængighedskontrol og kontrol af alvorlige statiske Python-fund før beta/stabil publicering.
- Forenkl menupunktet Idéer og feedback. Adressehentning og Drive/gendannelse er ejerbekræftet; løbende adressestatus (W82) ligger efter stabil.

## 1.12.0-beta.61 · Manuel kortinddeling og klargøring til stabil udgivelse

- W81: fjern automatiske grænse- og inddelingsforslag fra aktiv opsætning. Gamle personlige planer peger på manuel korttegning; IB-import og eksisterende data bevares.
- Afvis gamle forslags-/oprettelseskald på serveren. Bevar generator, tidligere vejledninger og isolerede prøver til senere udvikling.
- Opdatér kom-i-gang og begrænsninger, og saml udestående ejerprøver før stabil udgivelse. Overførte Google-ønsker er ryddet efter ejerens bekræftelse.

## 1.12.0-beta.60 · Adressehentning, kortdata og læsbare fejlforklaringer

W78: DAR GraphQL genprøver midlertidige netfejl og HTTP 429/500/502/503 op til to gange på samme forespørgsel og kildetidspunkt. Ventestatus vises, serverens korte Retry-After respekteres, og pause kan afbryde ventetiden. Længere/ukendt cooldown stopper sikkert. Login-/skema-/certifikatfejl genprøves ikke automatisk; tids- og størrelsesgrænser bruger stadig mindre udsnit. NET-DNS, NET-RESET, NET-CONNECTION og NET-TLS skelner sikre fejlkategorier uden nøgler, URL eller leverandørtekst. Færdige udsnit og kontrollen før adresseændringer bevares. Ejerens konkrete hentning skal stadig genprøves.

W79: Hentning af veje, bygninger, vandløb og jernbaner kræver intet postnummer. Feltet vises og kræves kun, når man vælger adresser med den ældre kilde. Med Datafordeleren hentes alle postnumre i udsnittet. Et skjult felt sendes ikke og kan ikke blokere kortdatahentningen.

W80: Gemmestatus med en forklaring kan åbnes med tryk eller tastatur. Hele teksten står i et panel, der tilpasses skærmen og kan rulles. Den tidligere afkortning af årsagen på telefon er erstattet; åbne formularer og gemningskontroller bevares.

## 1.12.0-beta.59 · Feedback uden konto eller e-mail

W23: Menupunktet Idéer og feedback åbner nu den verificerede Tally-formular i en ny fane. Menuen forklarer tjenesten og håndtering af manuelt indsendt tekst/billeder. Ingen lokale data, nøglefiler eller logs overføres automatisk. Ejeren har bekræftet prøven uden login og med billede.

## 1.12.0-beta.58 · Bedre touchbetjening på telefon og tablet

W75: På touchskærme får knapper, formularfelter, menuer og kortets zoom større trykflader. Formulartekst er mindst 16 pixels, så felter på iPhone/iPad ikke alene udløser automatisk zoom på grund af lille tekst. Dialoger tilpasses også skærmens aktuelle højde i liggende visning og holder rulning inde i dialogen.

På smalle skærme vises hvert kortforslag som en samlet lodret række med nummer, navn, område, besøg og kontrol/advarsler. Alle felter kan gennemgås uden at rulle tabellen sidelæns. Tastatur- og skærmlæseroplysninger samt oprettelsesgodkendelsen bevares. Skrivebordsvisning og print ændres ikke.

## 1.12.0-beta.57 · Komplette adresseudsnit og kortforslag uden kort HTTP-tidsgrænse

W76: Med Datafordeleren hentes adresser nu direkte fra DAR-punkter indenfor det viste udsnit. Alle postnumre i udsnittet medtages, også veje der mangler i OpenStreetMap, og grænsen på 45 OSM-vejnavne bruges ikke til denne hentning. Store udsnit opdeles i små opslag med ét fælles tidspunkt; tids-/størrelsesfejl opdeler videre, og ufuldstændighed vises tydeligt. Færdige udsnit bevares ved fejl. Baggrundens OSM-hentning er særskilt og kan fejle uden at blokere DAR-adresser. Den ældre adressekilde bevarer sine begrænsninger. Samlet distriktsgrænse er fortsat valget til større, vedvarende hentninger.

W77: Forslag til distriktskort og kontrol af rettede grænser kan nu beregnes i baggrunden på den lokale server. Browseren følger med korte statuskald, så en beregning over 30 sekunder ikke alene afbrydes som en Wi-Fi-/VPN-fejl. Kun ét forslag beregnes ad gangen, og forladte eller forældede svar erstatter ikke en nyere redigering. Netfejl og udløbet forespørgsel har hver sin forklaring. Forslag er fortsat læsning; kort oprettes først efter kontrol og OPRET KORT. Det parkerede arbejde med nye vejnetfunktioner genoptages ikke.

## 1.12.0-beta.56 · Natlig adressekontrol på Home Assistant

W73: Under Opgaver kan du nu slå automatisk adressekontrol til, vælge hver 1–30 dage og et klokkeslæt i serverens lokale tid. Kontrollen bruger den gemte samlede distriktsgrænse og din Datafordeler-forbindelse. Appen skal køre i Home Assistant.

Forsiden viser seneste gennemførte kontrol samt antal nye, ændrede og foreslået fjernede adresser. Alle fund venter på gennemgang og udtrykkelig godkendelse. Eksisterende distriktskort ændres ikke automatisk. En ufuldstændig hentning giver aldrig forslag om fjernelser.

Ved fejl gemmes fremdriften, og opgaven prøver automatisk igen efter stigende ventetid. Genstart fortsætter samme udtræk. Manuelle hentninger, grænseændring, nulstilling og gendannelse venter, mens kontrollen arbejder eller afventer genprøve. Slå opgaven fra for at stoppe efter det aktuelle opslag.

## 1.12.0-beta.55 · Lille logo på Drive-kortet

W72: Det digitale distriktskort har nu et lille LTM-logo øverst til højre med “Local Territory Manager” under. Kortets lyse baggrund, husnumre, besøgsprikker og printforside bevares. Logoet dannes lokalt uden ekstra netkald eller persondata.

Eksisterende Drive-billeder ændres først via Opdater Google Drive-upload, ny forhåndsvisning og udtrykkelig godkendelse. Samme fil og QR-link bevares.

## 1.12.0-beta.54 · Enkel topbar og tydeligere Drive-kort

W70: Menighedsnavnet er fjernet fra topbaren. Logo, betamarkering og gemmestatus bevares, og det gemte navn bruges fortsat i indstillinger, sidepanel og rapporter.

W71: Det digitale kort til Google Drive viser nu OSM-baggrunden med 50 % styrke over hvidt. Farvet fyld inden for distriktsgrænsen er fjernet fra dette billede, så det ikke mørkner baggrunden igen. Besøgsprikker er kraftigere røde, og husnumre er mørkerøde med hvid kontur; begge vises uden dæmpning. Grænse, oplysninger og printforside bevares.

Eksisterende Drive-billeder ændres først, når du vælger Opdater Google Drive-upload, kontrollerer det nye billede og godkender publicering. Status viser, når kortbilledet bruger et ældre design. Samme fil og QR-link bevares. Der sker ingen automatisk genpublicering, og private IB, noter og forkyndere indgår fortsat ikke i billedet.

## 1.12.0-beta.53 · Vandløb og jernbaner som skel

W16, delopgave: Hentning af et kortudsnit medtager nu også offentlige vandløb og jernbaner fra OpenStreetMap. Distriktsforslag kan følge egnede gennemgående forløb før vejforslagene. Blå vandløb og grå stiplede jernbaner vises i editoren og i den lokale kortbaggrund; husnumre og besøgsprikker beholder deres styrke. Ældre kortdata skal opdateres ved at hente relevante udsnit igen.

Første beregning bruger sammenhængende forløb i lag 0 uden bro-/tunnelmærkning. Huller, navneskift, forgreninger og bro-/tunnelstykker forbindes ikke ved gæt. Alle adresser og lejligheder kontrolleres med de eksisterende geometriregler, og ændrede skel kræver ny forhåndsvisning. Forslag kan fortsat rettes og kræver OPRET KORT før oprettelse. Kontroltekster om skel følger dansk/engelsk og bevarer kildens navne. W16 er fortsat delvist åben for mere komplekse vejnet og yderligere skeltyper. [Vejledning om naturlige skel](https://github.com/Bib007/LTM-Local-Territory-Manager/blob/develop/docs/NATURLIGE-SKEL.md).

## 1.12.0-beta.52 · Forslag langs enkle vejforgreninger

W16, delopgave: Automatisk distriktsinddeling kan nu også afprøve gennemgående forløb i enkle forgrenede vejnet. Kun lokale vejstykker med samme navn og præcist fælles registrerede punkter forbindes; knæk og kurver bevares. Eksisterende uforgrenede forslag prøves først. Besøgstallet og de hidtidige geometrikontroller vælger mellem mulige faktiske vejforløb, før et geometrisk reserveforslag anvendes.

Navneskift, huller, sløjfer og uklare kryds gættes ikke, og søgningen har faste arbejdsgrænser. Lejligheder i samme hus holdes sammen; adresser, besøgstal og eksisterende kort bevares. Forslaget kan fortsat rettes og skal godkendes med OPRET KORT. Ingen nye netkald eller automatisk kortoprettelse. Dansk/engelsk vejledning forklarer begrænsningerne. W16 er ikke samlet afsluttet: vandløb, jernbaner og mere komplekse vejnet kræver fortsat manuelt arbejde.

## 1.12.0-beta.51 · Topbar og roligere digitale kort

W66: Menighedsnavnet i topbaren står nu ved logoets hovedtekst i stedet for midt mellem hovedtekst og undertekst. Tom plads i logoets højre side udnyttes, uden at ændre logoets 360 × 66 pixels. Lange navne afkortes fortsat visuelt med den fulde tekst i hjælpeteksten; mobilens kompakte identitet, betamarkering og gemmestatus bevares. Den private reference er ikke medtaget i kode eller kontrolbilleder.

W40: På digitale Drive-kort nedtones kun baggrundens vejkort, ikoner/skel og lokale vej-/bygningslag. Valgte husnumre, røde besøgsprikker, distriktsgrænse, miniature og kildeangivelse beholder deres styrke. Almindelige lokale korteksporter ændres ikke. Eksisterende Drive-filer, links og QR bevares; layoutopfølgning beder om ny lokal forhåndsvisning og udtrykkelig godkendelse, ikke automatisk upload eller genpublicering. Fiktive tætte/spredte kort og topbarer i stabil-/betavisning ved 320/390/768/1440 pixels indgår nu i browserkontrollen.

## 1.12.0-beta.50 · S-13 med navne og udleveringer

W69: Den lokale historikimport aflæser nu også forkyndernavne, udleveringer og indleveringer i understøttet digital S-13. Efter ejerens afklaring bliver en udlevering uden indleveringsdato et aktivt udlån; en indlevering afslutter udlånet og registrerer kortet som gennemgået. Forhåndsvisningen viser navnematch, nye forkyndere, aktive/afsluttede udlån og konflikter før udtrykkelig godkendelse. En ekstra femkolonners CSV-skabelon understøtter manuel overførsel fra scanninger og fotos; den eksisterende skabelon med kortnummer/dato bevares.

Entydigt ens navne genbruges. Dubletter og allerede kendte kortcyklusser springes over; overlappende udlån, uklare navne, ugyldige datoer og gendannelige poster skal rettes før lagring. En kendt gennemgang uden udlån kan kobles til den importerede udlevering uden at tælle igen eller ændre dato/besøgstal. Eksisterende udlån overskrives ikke. Aktive udlån med ældre udleveringsdato medtages; afsluttet historik følger toårsgrænsen. Hele importen gemmes atomisk. Historiske besøgstal gættes ikke, og filer/navne videresendes ikke automatisk.

## 1.12.0-beta.49 · Forstå Adressevælger og token

W36: Kortdata forklarer nu Adressevælgerens online vejforslag, valgfriheden og forskellen fra Datafordelerens DAR GraphQL-forbindelse og API-key. Det fremgår, hvilke søgefelter der sendes ved online forslag, og hvordan forslag kan begrænses til lokalt gemte veje. Status viser standardtoken eller gemt egen token uden at vise værdien. Det valgfrie tokenfelt er flyttet under Avanceret, og det forklares, at et tomt felt og Gem tokenvalg gendanner standardtoken uden at ændre Datafordeler-nøglen. Dansk/engelsk vejledning og link til KDS’ officielle tokenvejledning følger med. Opslag, forbindelser og gemmehandlinger fungerer som før.

## 1.12.0-beta.48 · Sammenlign månedstal med sidste år

W32: Forsidens månedsgraf viser nu parvise søjler for det valgte tjenesteår og samme måneder sidste år. Tabellen viser de præcise datoperioder og registrerede antal. Indeværende måned tælles til i dag og til samme kalenderdato sidste år; afsluttede måneder sammenlignes som hele måneder, og skuddag tilpasses kalenderen. Fremtidige måneder er ikke begyndt. Manglende registreringer fra sidste år vises som ? / Ingen registreringer frem for et bekræftet nul. Der vises ingen misvisende procentændring ved ukendt historik. Gentagne gennemgange og arkiverede kort tælles fortsat med; personnavne og IB indgår ikke.

W31-opfølgning: Den manglende typing_extensions-afhængighed til pypdf på Python 3.9/3.10 følger nu med lokalt og med licens. PDF-processen bruger isoleret Python uden installerede tredjepartspakker, så aflæsningen afhænger af programmets egne filer. Beta.47’s Python 3.9-kontrol identificerede manglen. Udgivelsen kræver nu også fulde Python 3.9-/3.13-prøver direkte i betaforløbet. Historikimporten kræver fortsat grønne kontroller før afslutning.

## 1.12.0-beta.47 · Lokal historikimport

W31: Indstillinger → Data kan importere de seneste to års gennemgange fra CSV og understøttede digitale S-13-filer: den originale udfyldelige formular og LTM’s egen PDF-eksport. Filen aflæses lokalt; kortnummer og gennemgangsdato vises i en redigerbar kladde før udtrykkelig godkendelse. Navne og udleveringsdatoer importeres ikke. Dubletter og ældre datoer vises som fravalgte; ukendte/uklare kort, fremtidige datoer og gendannelige poster skal rettes før hele importen kan gemmes. Eksisterende udlån og historiske registreringer overskrives ikke. Aktuelle og arkiverede kort understøttes. En ændret database eller udløbet forhåndsvisning kræver ny kontrol.

Historiske besøgstal gættes ikke fra nutidens adresser: importerede gennemgange markeres med ukendt besøgstal, og rapporten forklarer deres udeladelse fra besøgsskønnet. Scanninger/fotos og andre PDF-layouts indtastes i CSV-skabelonen. Ekstern OCR er kun et frivilligt alternativ med tydelig oplysning om usikker privatlivssikkerhed; ingen fil videresendes automatisk. PDF-læsning sker i en tidsbegrænset lokal proces med medfølgende pypdf og licens.

Eksportforbedringerne fra den ikke udgivne beta.46-kandidat følger med. Dens pakkekontrol stoppede korrekt, fordi server- og HA-versionen var forskellige; begge versionsfelter er nu beta.47. Ingen offentliggjort beta overskrives.

## 1.12.0-beta.46 · Hurtigere læsearkiv

W57-opfølgning: PDF-dannelse holder ikke længere databaselåsen under hele arbejdet. Appen kan fortsat bruges, og dataversionen kontrolleres igen før download; ændrede data giver ingen delvis fil. Kortfiltreringen bruger ét frosset datasnapshot frem for gentagne databaseopslag pr. kort. Kortbilleder dannes med en uigennemsigtig baggrund for mindre billedbehandling. Ingen ændring af gemte data eller arkivets indhold.

407 Python-prøver består (én forventet overspringning), herunder ændring under eksport og optælling af databaseopslag. Eksisterende browser- og platformskontroller kræves før udgivelse.

## 1.12.0-beta.45 · Læsearkiv og forenklet forside

Tre sammenhængende ønskepunkter: W57, W68 og W48. Det fulde lokale læsearkiv fra eksportarbejdet i beta.44 følger med her: fire PDF'er, CSV og S-13 for hele historikken med indlejrede digitale OpenStreetMap-kort. Hvert kort vises og medtages af brugeren; ingen automatisk massehentning eller Google-upload.

W68: Ejerens nye feedback erstatter W44-løsningen: både datointervallet og den forklarende tekst under Dit lokale overblik er fjernet helt. Tjenesteårets overskrift og rapporternes egne perioder bevares.

W48: Forsidens gennemsnit viser hele måneder og dage i stedet for et decimaltal i måneder. Samme kendte intervaller for aktuelle og arkiverede kort anvendes. Gennemsnittet afrundes én gang til nærmeste hele dag og omregnes med 30 dage pr. måned, som oplyses ved tallet. Ental/flertal, 30-/60-dagesgrænser og manglende historik er kontrolleret på dansk/engelsk. Ingen datoer eller historik ændres.

## 1.12.0-beta.44 · Læsearkiv med PDF, CSV og fuld S-13

W57: Indstillinger → Data tilbyder en lokal ZIP, der kan læses uden LTM. Fire PDF'er indeholder alle forsider på den originale blanke formular, IB-bagsider pr. kort, digitale kort og alle opgaver. S-13 følger for hvert tjenesteår i den gemte historik. CSV dækker kort, præcise adresser og eksisterende vejlinjer, IB, udleveringer med forkyndere, gennemgange, områder, forkyndere, opgaver, besøg og menighed. Aktive og arkiverede registreringer bevares. Ingen nøgler, adgangskoder eller rå forbindelses-/indstillingsfiler kopieres.

Digitale kort bruger appens offentligt afgrænsede kortindhold og OpenStreetMap-baggrund. Hvert kort vises og medtages af brugeren før næste kort hentes; der er ingen automatisk massehentning. Den færdige PDF har indlejrede billeder og kræver ikke internet. Kort uden geografi fremgår af forsider og CSV. OSM-attribution bevares.

Eksporten bindes til én dataversion. Manglende billeder, ændrede data, udløbet forløb, annullering eller fejl giver ingen delvis download. ZIP'en har kontrolsummer og læsevejledning og ændrer hverken data, genprintgodkendelser, backupdato eller Google-adgang. CSV bevarer Unicode og beskytter mod fortolkning af brugerdata som regnearksformler; tegn uden for PDF-standardfonten vises med deres Unicode-kode i læse-PDF. Den eksisterende gendannelsesbackup er uændret.

## 1.12.0-beta.43 · Fælles rapportoversigt og forklaret datoperiode

W51: Rapporten samler tjenesteåret og de seneste 12 måneder med hver sin periode, gennemgange, anslåede besøg, dækning og månedsgraf på én fælles oversigt. Oversigten findes både digitalt og på den første printside. Kortene følger fortsat på to særskilte sider med tydelige periodeoverskrifter; original S-13 og distriktets oplysninger bevares. Rapportens to første faner vælger, hvilket periodekort der vises under oversigten. Målinger, historiske år og aktuelle kortbestande beregnes som før. Ingen IB-adresser indgår i oversigten.

W44: Datoerne under Dit lokale overblik forklarer nu udtrykkeligt perioden for gennemgange og anslåede besøg. Kort og opgaver viser aktuel status; datoerne er ikke en installationsdato. Hjælpen følger dansk/engelsk.

## 1.12.0-beta.42 · Ændringslog i Home Assistant

W64: Home Assistant-pakkens ændringslog var stoppet ved beta.29, selv om projektets ændringslog var opdateret. Appmappens CHANGELOG.md indeholder nu også beta.30–42 i samme rækkefølge som projektets ændringslog. Tidligere versionsnoter bevares; ældre udgivelser og tags ændres ikke.

Pakning af både komplet program og HA-beta afvises fremover, hvis de to ændringslogfiler er forskellige, eller den aktuelle version ikke står først. Prøver dækker den tidligere fejl, bevaret historik og den faktiske ZIP-fils ændringslog/kontrolsum. Der ændres ingen lokale data eller adressefunktioner. Visning på ejerens egen HA kontrolleres efter næste opdatering.

## 1.12.0-beta.41 · DAR-opslag uden aliaser

Ejerens læsende beta.40-kontrol accepterede almindelige opslag for alle fem DAR-entiteter, men afviste både ét alias og flere rodfelter. Adressehentningen bruger nu ét almindeligt opslag ad gangen, også ved mange ID'er. Samme tidspunkt, filtre, separate cursors, afbrydelse og fælles resultat-/anmodningsgrænser bevares. Ingen delvise svar frigives til import. Fiktive leverandørprøver afviser nu aliaser og flere rodfelter; vej- og grænseforløbet fejlede før rettelsen og består efter. En rigtig hentning efter opdateringen udestår; W62 er fortsat åben.

## 1.12.0-beta.40 · Læsende DAR-kontraktkontrol

W62 er fortsat åben. En ny kontrol i Kortdata → Datafordeleren prøver de samme projektioner og filtre som adressehentningen med fiktive søgeværdier. Den sammenligner enkeltopslag, ét alias og ti aliases uden at oprette hentningsjob, gemme adresser eller ændre checkpoints og forbindelsen. Kun faste fejlkategorier, genkendte fejlkoder og en afgrænset liste diagnoseord vises; ingen rå leverandørtekst, data, stier eller nøgler. Prøven er tidsbegrænset. Den eksisterende grønne forbindelseskontrol er ikke en prøve af de faktiske dataopslag. Der er endnu ikke dokumenteret en årsagsrettelse eller en vellykket livehentning.

## 1.12.0-beta.39 · Sikker GraphQL-diagnose og mindre opslag ved størrelsesfejl

W62: Beta.38-prøven fejlede både på grænsen og på en enkelt vej med en generisk GraphQL-afvisning. Den bagvedliggende afvisningsårsag er endnu ikke bekræftet. Fejlteksten viser nu en sikker kategori: GQL-SCHEMA, GQL-ACCESS, GQL-LIMIT, GQL-RESULT eller GQL-REJECTED, opslagets entitet og genkendte fejlkoder/feltnavne. Rå leverandørbeskeder, søgeværdier, URL'er, nøgler og fejlstier vises ikke. Dansk/engelsk bevarer de samme diagnostikkoder.

Kun genkendte størrelsesfejl udløser tilpasning: færre poster pr. side, enkeltopslag i stedet for alias-batches og derefter mindre grænseudsnit. Tidspunkt, filter, cursor og fuldstændighedskontrol bevares; vedvarende fejl stopper begrænset. Andre afvisninger genprøves ikke som størrelsesfejl. HTTP 400/422 med struktureret GraphQL-fejl behandles også. Ingen delvise resultater importeres. Ny faktisk ejerprøve er nødvendig; dette er ikke en færdigmelding af W62.

## 1.12.0-beta.38 · Ret tomme GraphQL-adressehentninger

W62: Punktstatus var fejlagtigt behandlet som adresse-/husnummerstatus 3. DAR-adressepunkter har en særskilt livscyklus med 8 = i brug, og tjenester kan udelade punktstatus. Punktopslag bruger nu entitets-ID/geometri og det fælles faste tidspunkt; husnumre, adresser, veje og postnumre kræver fortsat status 3. Punktsvar uden status og med status 8 accepteres; eksplicit ugyldige punktstatusser og brudte koordinater/relationer afvises. Hentning af vej, postnummer og grænse er dækket af realistiske, fiktive tests.

Gamle GraphQL-grænsecheckpoints genhentes automatisk med rettelsen, så et tidligere tomt udsnit ikke springes over som færdigt. Et reelt tomt resultat får en tydelig advarsel; et tomt GraphQL-svar kan ikke udgå områdets eksisterende lokale adresser. Ejerens prøve i beta.37 bekræftede fejlen; ny faktisk hentning i beta.38 mangler fortsat. Forbindelseskontrol alene er ikke bevis for adressehentning.

Grundlag: [DAR-livscyklus](https://danmarksadresser.dk/adressedata/kodelister/livscyklus) og [DAR GraphQL](https://confluence.kds.dk/pages/viewpage.action?pageId=187105632). Ingen lokale adresser eller nøgler er brugt som testdata.

## 1.12.0-beta.37 · Backuppåmindelse følger serverens kalender

W52-opfølgning: Sidste backupdato og appens i dag regnes nu i samme lokale serverkalender, også når UTC-datoen er dagen før. Dermed kommer 14-dagespåmindelsen ikke en dag for tidligt omkring midnat. Sommer-/vintertid dækkes af syntetiske tests. Det er en ren beregning ved læsning; tidsstempler, backupfiler, historik og udsættelser ændres ikke.

## 1.12.0-beta.36 · Ugentlige opgaver på forsiden

W53: En opgave kan gentages ugentligt på en valgt ugedag. Første forekomst er den valgte dag fra og med i dag. Forfaldne opgaver vises på forsiden og kan markeres udført derfra. Tekst, korttilknytning, opgaven og afslutningshistorikken bevares. Næste forekomst lægges på den valgte ugedag strengt efter udførelsesdagen. Forsinkede uger opretter ikke kopier eller opdigtede gennemførelser.

For tidlig eller gentagen udførelse af samme forekomst afvises; historik og næste dato gemmes atomisk og kan fortrydes sammen. Redigering bevarer historikken. Ingen gentagelse stopper fremtidige forekomster uden at slette opgaven/historikken. Ældre klienters almindelige tekstredigering fjerner ikke gentagelsen. Datoer/historik bevares ved genstart og gendannelse. Ingen automatisk kortflytning, upload eller ekstern påmindelse; dansk/engelsk skifter uden at miste formularens valg og tekst.

## 1.12.0-beta.35 · Lokal backuphistorik og påmindelse

W52: De seneste 100 manuelle backupforsøg vises under Indstillinger → Data med særskilt status for oprettet ZIP, startet browserdownload og afsluttet filskrivning via filvælgeren. Annullering registrerer ingen backup. Fejlet filskrivning beholder kun ZIP-oprettelsen; den udskyder ikke påmindelsen. Filstier, filnavne, nøgler og forbindelsesoplysninger gemmes ikke i denne historik. Eksisterende backupregistreringer bevares uden at blive omtalt som bekræftet filskrivning.

Forsiden påminder, hvis ingen overførsel er registreret, eller der er gået mindst 14 kalenderdage. Udsæt skjuler feltet til næste kalenderdag, ikke i 24 timer. Browserdownload betyder kun, at overførslen er startet; kontrollér filen i browseren. Historikken følger dataene ved gendannelse og indeholder kun registreringer fra før ZIP'ens oprettelse. Ingen automatisk backup, upload eller ekstern besked.

## 1.12.0-beta.34 · Opsætning følger gemte handlinger

W47: Relevante opsætningstrin afsluttes automatisk efter en gennemført gemning: menighed, mappeminimum, begge printprofiler, forkynder, kort, ydergrænse, IB-import og registreret backup. Fremdriften gemmes i samme transaktion som handlingen og følger med ved Fortryd. Åbning, forhåndsvisning og afvist gemning tæller ikke. Spring over og eksisterende fremdrift bevares. Forbindelser og den samlede gennemgang af udleveringer bekræftes fortsat manuelt; én registrering beviser ikke, at hele gennemgangen er færdig.

Nye installationer og en udtrykkeligt godkendt beta-nulstilling starter med mappeminimum 0, også for land. Eksisterende valg ændres ikke. Mappetrinnet afsluttes ved et ændret minimum eller et eksplicit indtastet og gemt 0; en uvedkommende indstillingsgemning godkender ikke standardværdien.

## 1.12.0-beta.33 · Hurtig oprettelse med inklusivt interval

W54: Hurtig oprettelse har et særskilt intervalvalg med start/slut inklusive, valgfrit antal cifre/nuludfyldning og ét valgfrit foranstillet bogstav. 0–300 med fire cifre giver 0000–0300, i alt 301 kort. Bogstavet og nuludfyldningen indgår i den synlige forhåndsvisning. Højst 500 kort oprettes ad gangen, og den eksisterende egen liste er uændret; her betyder 1–10 stadig ét bogstaveligt kortnummer.

Antal og alle endelige numre vises før godkendelse. Serveren efterprøver interval, længder og dubletter igen ved oprettelsen. Eksisterende, arkiverede og gendannelige kortnumre reserveres som før, uanset store/små bogstaver. Et ugyldigt interval eller én dublet stopper hele oprettelsen. Eksisterende kort overskrives ikke.

## 1.12.0-beta.32 · Én samlet opgavefunktion

W50: Noter og opgaver er samlet under Opgaver. Gamle noter bliver opgaver med uændret tekst, kortreference, datoer og udført-status, også efter import af ældre backup. Aktive og gendannelige poster konverteres i en transaktion; aktivitetshistorik ændres ikke til opgaver. Gamle data-/API-navne bevares for kompatibilitet. Redigering af udførte opgaver og tilknytning til arkiverede kort bevarer status og reference.

Navigationen tæller kun åbne opgaver. Kortlisten/mappen viser et tydeligt opgavemærke. Udleveringsformularen viser en stærkere advarsel med de åbne opgaver og opdaterer den ved kortvalg. Der er ingen ny obligatorisk spærring eller automatisk IB-ændring. Separate notefiltre, noteoprettelse og valg af note/opgave er fjernet fra opgavefunktionen. En valgfri opgave kan stadig tilføjes ved aflevering/gennemgang. KTM-besøgets selvstændige tekstfelt kaldes Bemærkning.

## 1.12.0-beta.31 · Logo i fuld størrelse og bevidst kortbetjening

W49: Det eksisterende desktoplogo bevarer 360 × 66 px, mens menighedsnavnet står på samme vandrette linje efter en tankestreg. Mobilikonet bevarer 34 × 34 px. Lange navne afkortes visuelt med hele titlen tilgængelig; beta-markering, navigation og gemmestatus er bevaret.

W59: Kortets interaktive detaljevisning kræver Ctrl/Command til panorering og hjulzoom, eller eksplicit aktivering til touch/tastatur. Normal rulning går til dialogen. Kortet kan låses igen uden at nulstille udsnittet. Lyttere fjernes ved lukning, og nyt kort starter låst. Medlemskab, gemte grænser, eksport og publiceringsgodkendelse ændres ikke.

Disse to ønskepunkter er afgrænset fra beta.30. Rigtig API-hentning og ekstern GitHub-cache/PR-oprydning er fortsat åbne ejer-/Support-trin. Main er stabil 1.11.1.

## 1.12.0-beta.30 · API-hentning og sikkerhedskopi

W62: Hentning af en vej med egen Datafordeler-nøgle afhænger ikke længere af det gamle systems vejforslag. Det gælder også vejene i et lille OSM-kortudsnit. Den nye kilde bruger det præcise officielle vejnavn og postnummer; der vælges ikke en tilfældig nabovej. Regler for komplette adresser, lejligheder, opdateringer og bevarelse af lokale data er uændrede. Rettelsen er testet med fiktive svar; ejerens rigtige API-hentning skal fortsat bekræftes.

W55: Ved HTTP 401/403 forklares på dansk/engelsk, at en ny nøgle kan være op til 15 minutter om at blive aktiv. Afvist adgang og nøglekontrol beskrives fortsat; andre net-/serverfejl forklares ikke som aktiveringstid. Prøv forbindelse er fortsat en bevidst handling.

W46: Indstillinger tilbyder Gem sikkerhedskopi som… i sikre browserkontekster med understøttet filvælger. Filnavn og placering vælges før hentningen. Annullering henter intet og registrerer ikke en backup. Først en afsluttet filskrivning registreres som gemt. Almindelig download og hjælp til browserens placering er bevaret, også i desktopudgaven; ingen automatisk upload.

W61: Udgivelsespakker og grene/tags er renset; GitHub-cache, gamle PR-henvisninger og resterende udgivelsesmetadata afventer ekstern oprydning. W63: Det brede eftersyn af faste eksempler er afsluttet med en ny test af tomme hentefelter. Main er fortsat stabil 1.11.1.

## 1.12.0-beta.29 · Neutrale felter i adressehentning

Faste vej-, postnummer- og husnummereksempler er fjernet fra Hent en vej og adressevalget. Felterne beskriver nu kun deres formål på dansk/engelsk. Den tidligere stedtekst er også fjernet fra oversættelser og erstattet med opdigtede testdata i prøverne. Gemte lokale adresser og den eksisterende vejnavnesøgning bevares.

W61 er fortsat kritisk og åben: rettelsen i denne beta er ikke en færdigmelding af oprydningen i tidligere udgivelser, betaer eller Git-historik. W62 om fejlslagen faktisk API-hentning er en særskilt, endnu ikke rettet fejl.

## 1.12.0-beta.28 · Kompakt opsætning og menighed i topbaren

Menighedsnavnet vises ved projektets logo i topbaren. Lange navne afkortes visuelt og kan læses i feltets titel; navn og gemmestatus holder sig inden for topbaren, også på mobil og i HA-betaen. Navnet gemmes fortsat kun lokalt.

Opgavelisten på forsiden fylder nu én sammenklappet linje med antal resterende trin. Listen har kompakte handlinger og genveje til menighedsnavn, mappeminimum, printvalg, valgfri Google Drive og første forkynder. Udført/overspringning og eksisterende fremdrift bevares. Listen spærrer ikke normal brug.

Indstillinger → Printprofiler kan nu gemme valg af blankt eller fortrykt papir særskilt for forside og IB-bagside, også før første kort. Eksisterende mål bevares. Gemning åbner ikke print og godkender ingen ændret kortside.

## 1.12.0-beta.27 · Daglig aflevering og tydelig opgavestatus

Kortstatus har nu tydelige farver for udleveret, i mappen og i kassen. Direkte udleverings-/afleveringsknapper åbner de normale kontrollerede formularer; den valgte kortmenu bevares. Ændrede kort kan fortsat være spærret for udlevering.

Daglig brug har fanen Aflever pr. forkynder: alle aktive udlån grupperes efter forkynder, flest kort først, med navnesøgning og aflevering fra hver kortlinje. Ens navne med forskellige registreringer holdes adskilt. Listen og sidemenuen fungerer på smalle skærme og på dansk/engelsk. Ingen udlåns- eller delingsregler ændres.

Cirkelknappen ved opgaver og noter er forklaret med synlig hjælp og tooltip: markér udført eller genåbn uden at slette teksten.

## 1.12.0-beta.26 · Opgavelisten kan afsluttes

Planen på forsiden er nu en liste med Udført, Spring over og Fortryd. Afsluttede trin streges ud. Listen forsvinder, når alle trin er udført eller sprunget over; gemt status huskes på installationen efter genindlæsning. At åbne et trin afslutter det ikke automatisk. Opsætningsplanen kan stadig åbnes fra Indstillinger. Dansk/engelsk og smalle skærme er kontrolleret med fiktive data.

## 1.12.0-beta.25 · Præcis forklaring af adressefristen

Januarfristen gælder lukningen af gammel DAR REST-adgang. API-nøgler til DAR GraphQL kan også oprettes bagefter. Nøglevejledningen og opsætningsplanen forklarer nu forskellen og anbefaler overgang i god tid for at undgå pause i nye hentninger. Gemte adresser bevares. Officielle kilder er kontrolleret 17.10.2026.

## 1.12.0-beta.24 · Læsbare lokale navneforslag

- Navneforslag ved udlevering har lys tekst på mørkegrå baggrund. Hover og tastaturmarkering har en lysere mørk tone og tydelig kant.
- Den fejlagtige hvide fallback er fjernet. Lokale navne, søgning, valg og udleveringspayload er uændrede.
- Browserkontrol bruger opdigtede navne, kontrollerer høj kontrast i den normale tilstand, tastaturmarkering/valg og smal/bred visning.


## 1.12.0-beta.23 · Samlet opsætning og obligatorisk rundtur

- Én normal opsætningsguide med introduktion til lokal drift, fælles HA-installation, backup og valgfri deling. Den parallelle detaljerede guide er samlet ind i forløbet.
- Svar gemmes først som uafsluttet. Rundturens sidste trin afslutter opsætningen og åbner forsiden med den personlige plan; guiden genåbnes ikke. Afbrydelse kan genoptages, og tidligere fuldførte installationer bevares.
- Sprogskift i rundturen bevarer trin og fokus. Afvist/sen afslutning og dobbeltklik håndteres uden ekstra skrivning eller lukning af nyere dialoger.
- Kortplanen har en direkte indgang til egen Datafordeler-nøgle. Officiel REST-frist 15.01.2027 er genkontrolleret; den eksisterende GraphQL-import bevares. Egen konto er et ejertrin.


## 1.12.0-beta.22 · Fast punkt 8–10: print, programpakke og slutkontrol

- Dansk/engelsk printdialog og printknapper med bevarede felter, profilværdier og uændrede originalformularer/rapportindhold.
- Printforberedelse beskytter mod dobbeltklik, ændrede felter/data, navigation og nyere dialoger. Fejlet billedafkodning spærrer print; profilgemning godkender ikke genprint.
- Appens versionsvisning følger den kørende server i begge kanaler; gammel API-etiket er rettet efter pakkestartprøven.
- Komplet programpakke med de linkede vejledninger, køreplan, lokal restliste og demovejledning. Pakningen stopper ved manglende original S-12-PDF eller brudte interne vejledningslinks.
- Printguide og slutkontrol på dansk/engelsk. Egen printer, HA/telefon/VPN, Google-/Datafordeler-konto og eventuel skærmlæser står tydeligt som ejerprøver.
- Fiktive JavaScript-, Python-, pakke- og Chromium-prøver kontrollerer både programforløb og faktiske front-/bagside-/rapport-PDF'er ved fire skærmbredder. Main er stabil 1.11.1.


## 1.12.0-beta.21 · Fast punkt 7: login, tastatur og fokus

- Login kan vælges på dansk/engelsk uden at genskabe felter. Indsendelse kræver én bekræftet anmodning, har timeout og blokerer dobbeltklik. Fejl bevarer indtastning og passende fokus; kun sprogvalget gemmes som præference.
- Loginets lille oversættelse ligger i den allerede offentlige loginfil. Generel app-sprogfil, øvrige programfiler og data kræver fortsat login; cookie, adgangskodekontrol, netværks-/oprindelseskontrol og rategrænse er uændrede.
- Dialoger får navngivning fra overskrift, sammenknyttede feltlabels og meningsfuldt startfokus. Tab/Shift+Tab bliver i dialogen, Escape bevarer den eksisterende gemmekontrol, og lukning returnerer til åbneren, også efter genoptegning.
- Fiktive login-/fokusprøver, LAN-grænser og offline Chromium dækker begge loginvarianter ved fire bredder samt appens native dialog- og Escape-forløb. Fast køreplan: 70 % (7/10). Næste er printbetjening med uændrede originalformularer.

## 1.12.0-beta.20 · Fast punkt 6 afsluttet

- Særskilte skrivninger i opsætning, IB-/kortimport, deling og førstegangsopsætning bruger nu samme tydelige faser: usikker kvittering, kendt afvisning eller bekræftet skrivning med behov for genindlæsning. En læsefejl udløser aldrig automatisk gentagelse.
- Nyere opsætningssessioner, imports, formularer og datasnapshots bevares ved sene svar. Delingshandlinger blokerer dobbeltklik og viser mislykket statuslæsning særskilt efter en accepteret handling.
- Supplerende kontroller beskytter lokale billedvalg, geodatahentninger, farve-/Se bort fra-opfølgning og nyere oprydningskontroller mod sene svar.
- Programprøver og offline Chromium dækker gennemført kortoprettelse med efterfølgende læsefejl, bevaret plan og eksplicit kontrol uden dobbeltskrivning. Fast køreplan: 60 % (6/10). Næste er login, tastatur og fokus; ønskelisten venter.

## 1.12.0-beta.19 · Forståelige domænefejl på dansk og engelsk

- Faste fejl fra kort, adresser, udlån, IB, opsætning, administration og backup følger valgt sprog. Ukendte diagnostikker vises fortsat uændret og HTML-escaped.
- Parameteriserede fejl får valgfrie skabelon-/parametermetadata. Den oprindelige danske fejltekst og ValueError-kontrakt bevares. Brugerens navne, kortnumre, interne filnavne og talgrænser ændres ikke.
- Dato-/IB-linjefejl og backupforhåndsvisning bruger samme sikre renderer. Sprogskift bevarer felter og opdaterer beskeden på stedet; ukendte eller ugyldige metadata falder tilbage til originalen.
- JSON-læsning har nu også tidsgrænse efter modtagne HTTP-headere. Nye kildekatalog-, HTTP-, fiktive UI- og Chromium-prøver dækker fejlforløbene. Fast punkt 6 er fortsat i gang; 50 %.

## 1.12.0-beta.18 · Sene svar bevarer nyere arbejde

- Opfølgning efter noter, IB og omstrukturering kan ikke åbne gamle dialoger eller skifte væk fra nyere arbejde. Sene formularfejl overskriver ikke en nyere fejlbesked.
- Omstruktureringens preview bindes til felter, adressevalg, side og revision. Nyeste kontrol vinder; bekræftelse kræver fortsat ÆNDR KORT og blokerer dobbeltklik. Den kontrollerede payload ændres ikke.
- En kvittering for en gammel baggrundsgrænse rydder ikke en nyere tegning. Områdesletning bevarer et nyere filtervalg.
- Fiktive hændelsesprøver og offline Chromium dækker ændrede felter og sen accepteret opdeling ved fire bredder. Fast punkt 6 er fortsat i gang; køreplan 50 %.

## 1.12.0-beta.17 · Gendannelse uden tab af nyere kladder

- Gendannelse og beta-nulstilling sender kun én anmodning ved dobbeltklik. Uændrede samtykke-, kontroltoken-, versions- og beta-begrænsninger bevares.
- En bekræftet import/nulstilling med fejlet genindlæsning markeres som gemt med behov for kontrol, ikke som en import der skal gentages. Nye skrivninger spærres indtil eksplicit genindlæsning.
- Sene svar eller datasnapshots erstatter ikke nyere dialoger eller navigation. Sikkerhedskopien fra en normal gennemført handling kan fortsat hentes lokalt.
- Nye fiktive transferprøver og offline Chromium ved fire bredder dækker sen accepteret import og bevaret nyere kladde. Fast punkt 6 er stadig i gang; 50 % er uændret.

## 1.12.0-beta.16 · Sikker gemmekvittering og bekræftelse

- Fælles dansk/engelsk fejlbeskeder skelner mellem læsefejl, afvist ændring, udløbet login, usikkert resultat og bekræftet gemning med fejlet genindlæsning.
- Usikkert resultat stopper kø og automatisk gemning. Forbindelsestjek gensender aldrig; eksplicit Opdater henter det gemte resultat før videre arbejde. Felterne bevares, indtil brugeren vælger at lukke uden gensendelse.
- Skrivepayload kopieres ved kølægning. Sene svar lukker ikke nyere dialoger. Administrative previews kræver samme formular, værdier og revision; dobbelt bekræftelse blokeres.
- Fiktive request-/bekræftelsesprøver og offline Chromium dækker tabt svar efter faktisk gemning ved fire bredder. Punkt 6 er fortsat i gang; domænefejl og de øvrige bekræftelsesforløb mangler. Fast køreplan uændret 50 %.

## 1.12.0-beta.15 · Google Drive- og QR-betjening

- Kortgemning skelner mellem serverens nye revisionsnummer og en ændret tegning. En vellykket gemning afsluttes korrekt, også ved oprettelse af et nyt kort; nyere kladder bevares. Prøvet gennem den rigtige API-håndtering.
- Dansk/engelsk i delingsstatus, Google-guide, preview/godkendelse og QR. Sprogskift bevarer billede, checkbox, URL og godkendelsesdata. Offentlige billeder og originale printformularer ændres ikke.
- Nyeste polling vinder. Sene preview-/QR-svar erstatter ikke nyere dialoger. Publicering blokerer dobbeltklik, kræver en uændret kontrolleret revision og bevarer nyere navigation efter svar.
- Forbindelsesfilens indlæsning beskyttes mod navigation og genopbygning under polling. Ugyldig JSON vises uden at citere filindhold. Program-/browserprøver bruger fiktive svar, et genereret prøve-PNG og ingen Google-konto. Fast køreplan: 50 %.

## 1.12.0-beta.14 · Opsætning og lokal IB-import

- Dansk/engelsk i opsætningens fire trin, områder, nummerering, kortforslag og lokal IB-import. Sprogskift bevarer kortinstans, kladdenavne/-numre, geometri og IB-kontrol. Dataværdier, CSV-kolonner og bekræftelsesord er uændrede.
- Ændret opsætning, dato, fil, revision eller navigation beskytter mod forældede forslag. Ombyttede filindlæsninger bruger kun den nyeste fil; fejlede filer kan ikke godkende et gammelt IB-token. Felter spærres under oprettelse.
- Nye kontrakt-/hændelsesprøver og udvidet offline Chromium ved fire skærmbredder. Den faste køreplans punkt 4 er afsluttet: 40 %.

## 1.12.0-beta.13 · Korteditor og grænser

- Dansk/engelsk betjening i geografisk korteditor, samlet grænse og KML/GeoJSON-import. Sprogskift bevarer kort, zoom, fokus, valgte adresser, tegning, formularer og importfil. Gemte typer og API-værdier ændres ikke.
- Forsinkede forhåndsvisninger, oprydning og import kan ikke erstatte nyere kladder/dialoger. Gemning bruger en fast kopi, afviser ændret/annulleret valg før skrivning og bevarer en nyere tegning under gemning. Dobbeltgemning og reference-deling af kortgrænser er rettet.
- Gentagelige fiktive Chromium-prøver ved 320/390/768/1440 pixels kræves før HA-betaudgivelse. Kortvælgeren holder sig inden for en smal skærm. Fast køreplans punkt 3 er afsluttet; planen er 30 %, og ønskelisten venter.

## 1.12.0-beta.12 · Digitalt QR-kort

- Delt kortbillede får et nyt blåt layout med stor kortflade, tydeligt kortnummer/navn og miniature af printforsiden i hjørnet. Den blanke S-12-forside og printets vejlinjeformatering genbruges.
- Miniaturen bygges kun af den offentlige opskrift, ikke af private kortdata. IB, noter og kortholdere indgår ikke. Lange navne og tætte/tomme kort er afprøvet i fiktive SVG/PNG-billeder.
- Eksisterende QR-links og adgangscyklus bevares. Ældre layout markeres til manuel opdatering; nyt billede kræver fortsat preview og udtrykkelig godkendelse.

## 1.12.0-beta.11 · Kurvede og sammenhængende vejskel

- Automatisk inddeling kan følge vejens faktiske knæk og kurver. Samme-navn-vejstykker forbindes kun ved præcist fælles endepunkt uden forgrening; huller lukkes ikke ved gæt.
- Tvetydige skæringer, løkker, selvkrydsning og komplekse grænsekrydsninger afvises. Areal, overlap, hvert adressepunkt og hele huse kontrolleres. Manuelle rettelser og eksplicit samlet oprettelse bevares.
- Dansk/engelsk inddelingsvejledning beskriver lokale vejdata, kontrol og begrænsninger. Naturlige skel er næste del af W16; ønsket er ikke markeret afsluttet.

## 1.12.0-beta.10 · Første vejbaserede skel

- Automatisk kortinddeling foretrækker nu egnede, lokalt hentede gennemgående lige vejstykker som skel, også på skrå. Ingen nye netkald og ingen automatisk kortoprettelse.
- Korte vejfragmenter forlænges ikke kunstigt. Husenes lejligheder og faktiske adressepunkter bevares samlet. Manglende egnede vejstykker giver en tydelig markering af geometrisk deling til manuel rettelse.
- Vejdata indgår i kontrollen af forældede forhåndsvisninger. Kurvede veje, sammensatte vejforløb og naturlige skel er fortsat udestående under W16.

## 1.12.0-beta.9 · Forkynderforslag

- Udlevering får en lokal søge- og forslagsliste med fornavn/efternavn, højst otte forslag, tastaturvalg og berøring. Søgetekst og navne forlader ikke appen.
- Nye navne kan fortsat skrives frit og oprettes først ved registrering. Escape/Tab vælger ikke et navn; Enter i en åben liste gemmer ikke ved et uheld. Dansk/engelsk og formularens data bevares.
- Programprøver dækker hændelser og gemmekontrakt; visuel mobil-/skærmlæserkontrol står særskilt.

## 1.12.0-beta.8 · DAR GraphQL

- Egen lokalt gemte Datafordeler-nøgle bruges til komplette vej-, postnummer- og grænsehentninger. Flade opslag sammenkobles lokalt med stabile adresse-ID'er og bevarede etage-/døroplysninger.
- Grupperede opslag reducerer antal netkald. Kilde og skemafingeraftryk følger checkpoints; ufuldstændige svar gemmes ikke som komplette veje/udsnit. Genstart fortsætter kun ufærdige dele af samme hentning.
- Uden nøgle fortsætter den hidtidige kilde. Ved kildeskift kræves en ny opdatering. Adresseforslag fra Adressevælger er fortsat en særskilt tjeneste. Egen Datafordeler-/HA-prøve står særskilt fra fiktiv programkontrol.

## 1.12.0-beta.7

- Kortdata får trinvis vejledning til egen Datafordeler-konto og API-key, lokal lagring og eksplicit forbindelseskontrol. Nøglen udelades fra portable sikkerhedskopier.
- Dette klargør DAR v3-forbindelsen; selve adresseimporten flyttes i et efterfølgende trin.

## 1.12.0-beta.6

- Den ekstra opfølgningsliste er fjernet fra KTM-rapporten og samlet PDF efter ejerens ønske. De øvrige rapportoversigter og original S-13 bevares.

## 1.12.0-beta.5

- Opsætningsguidens radioknapper arver ikke længere tekstfelters fulde bredde. Valgtekst og forklaring holdes inden for deres boks på smalle skærme.

## 1.12.0-beta.4

- Rapporten får en aktuel opfølgningsliste med manglende historik, gennemgange over 12 måneder og aktuelle udlån over fire måneder.
- Kort vises én gang med datoer og årsager; arkiverede kort udelades. Ingen personnavne, noter eller IB-adresser føjes til listen. Samme liste følger samlet PDF.

## 1.12.0-beta.3

- Fast topbar ved rulning på computer og mobil; logoet åbner forsiden med kontrol af ugemte ændringer.
- Fuldt projektlogo i topbaren på computer, kompakt mærke på mobil og tydelig beta-identitet.
- HA-ikon og logo følger nu både normal programpakke og betapakke.

## 1.12.0-beta.2

- Betaen kan nulstille testdata med bekræftelse, automatisk lokal sikkerhedskopi og kontrol af delte kort. Login og forbindelser bevares.

## 1.12.0-beta.1 · HA-beta under klargøring

- Separat HA-betakanal med port 8788, egne data og egen login-cookie. Små nummererede prereleases udgives først efter program-, Mac-, Windows- og HA-kontrol.

- Google Drive-billeder er private mellem udlån og åbnes automatisk ved udlevering. QR-linket bevares; afventende/fejlede adgangsændringer og nyt forsøg vises. Ingen udlåns- eller personoplysninger uploades.

- Selvstændigt link til idéer og feedback via GitHub med valgfrie bilag og tydelig oplysning om offentligt indhold; aktiveres med næste stabile udgivelse.
- HA-installationssiden forklarer funktioner, første start, lokal adgang og backup.
- KTM-kort får læsbare distriktnumre med forbindelsesstreger, når der er trangt. Kortets egen printside bliver automatisk stående eller liggende efter geografien; fiktive PDF-rapporter er kontrolleret visuelt.
- Det overflødige tal for midlertidige kort er fjernet fra distriktets oplysninger.

- Spørgsmål ved første start med personlig opsætningsplan og en valgfri rundtur i de rigtige sider.
- Lokal Excel-/CSV-import af allerede fordelte kort, områder, kortnavne og adresser med kontrol før oprettelse.
- Præcise importerede lejligheder kan bruges til lokal IB-import; besøgstal bevares.
- Regnearksskabelon med dansk vejledning og udfyldningsfelter.


- Blå identitet og valgfri velkomstguide.
- Dansk/engelsk navigation, centrale kort-/udleveringsformularer, forkyndere, opgaver, indstillinger, rapportskærme, kortoversigt og adresselister.
- Kladder bevares ved sprogskift og flere forsinkede forhåndsvisninger.
- Forbindelseskontrol bekræfter ikke en usikker gemning.
- Backupoversigten sammenligner synlige kort og noter korrekt og bevarer arkiverede poster.
- Originalt dansk print, gemte værdier og datastier bevares.

## 1.11.0 · første offentlige kildekodeudgave

- Lokal distriktsadministration til Mac, Windows og Home Assistant OS.
- Opstart på en fast lokal IP kræver ikke reverse DNS; det undgår forsinket Mac-start uden netværksopslag.
- Kort, forkyndere, udleveringer, gennemgange, IB, lokale backups og dansk print.
- Gennemgået programkode og tomme S-12/S-13-formularer; ingen brugerregistreringer eller private kørselsfiler.
- Dansk README og opsætningsguider med engelsk som ekstra valg.
- Installation og senere programopdateringer via HA-repository uden manuel kopiering af programfiler.
