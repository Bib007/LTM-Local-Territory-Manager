# Ændringslog for LTM 2.0 HAOS Beta / LTM 2.0 HAOS Beta changelog

## 2.0.0-beta.18

### Dansk
- **Gør ledigt i Portal:** Ved en udløbet godkendelse, før der er reserveret et kort, kan Desktop bruge en anden aktiv, kontrolleret Portal-adgang. Det fælles kort vises på tværs af grupper, og kun én kan tage det.
- **Udlever digitalt:** En udløbet overførselsgodkendelse til den samme forkynder kan fornyes. Efter digital retur åbner Desktop først for papirudlån, når Portal har bekræftet afslutningen.
- Opdatér begge tilføjelser. Til betatest med fiktive data.

### English
- **Make available in Portal:** When an approval has expired before any card was reserved, Desktop can use a different verified active Portal account. The shared card appears across groups and can be claimed only once.
- **Issue digitally:** An expired transfer approval for the same publisher can be renewed. After a digital return, Desktop allows paper lending only after Portal confirms completion.
- Update both add-ons. For beta testing with fictional data.

## 2.0.0-beta.17

### Dansk
- **Hjemme → Udlever digitalt** sender til den valgte forkynder uden først at gøre distriktet fælles. Modtageren kan acceptere kortet i Portal.
- **Gør ledigt i Portal** viser mere præcise fejl og skelner mellem intern forbindelse, kortlager og den tidligere godkendte konto. Fejlen på den berørte HAOS-installation er endnu ikke bekræftet løst.
- Opdatér begge tilføjelser. Til betatest med fiktive data.

### English
- **Home → Issue digitally** sends the territory to the selected publisher without publishing it to the shared list first. The recipient can accept it in Portal.
- **Make available in Portal** reports more precise failures and distinguishes the internal connection, card journal and previously approved account. The issue on the affected HAOS installation is not yet confirmed fixed.
- Update both add-ons. For beta testing with fictional data.

## 2.0.0-beta.16

### Dansk
- **Gør ledigt i Portal** understøtter ældre parrede kortlagre. Portal opgraderer formatet ved den første godkendte fælles kortudgivelse uden at nulstille parring eller kortlån.
- Opdatér begge tilføjelser til Beta 16. Til betatest med fiktive data.

### English
- **Make available in Portal** supports older paired card journals. Portal upgrades the format during the first approved common publication without resetting pairing or card loans.
- Update both add-ons to Beta 16. For beta testing with fictional data.

## 2.0.0-beta.15

### Dansk
- **Gør ledigt i Portal** lægger et kort på den fælles liste uden valg af forkynder. Bekræft, at papirkortet er taget ud af omløb; Desktop viser først kortet som ledigt, når Portal har kvitteret.
- Opdatér både Desktop og Portal til Beta 15. Til betatest med fiktive data.

### English
- **Make available in Portal** adds a card to the shared list without choosing a publisher. Confirm that the paper card is out of circulation; Desktop only shows the card as available after Portal acknowledges it.
- Update both Desktop and Portal to Beta 15. For beta testing with fictional data.

## 2.0.0-beta.14

### Dansk
- **Udlever digitalt** kan genoptage en stadig gyldig første godkendelse, hvis dens kvittering gik tabt. Kortet reserveres først efter bekræftet kvittering.
- Opstart tjekker nu de gemte kortversioner i stedet for at forvente et tomt kortlager. Forhåndstjekket logger mere præcise fejlkoder uden kortdata eller nøgler.
- En tidligere godkendt Beta 12- eller Beta 13-profil kan genåbnes med sit eksisterende login og lån. Opdatér begge apps til samme version.

### English
- **Issue digitally** can resume a still-valid first approval if its acknowledgment was lost. The card is only reserved after the acknowledgment is confirmed.
- Startup checks existing card journals instead of expecting empty ones. Preflight logs more specific failure codes without card contents or secrets.
- An already approved Beta 12 or Beta 13 profile can reopen with its existing login and loans. Update both apps to the same version.

## 2.0.0-beta.13

### Dansk
- **Udlever digitalt** kan i det fiktive betaforløb lægge et nyt kort på den fælles Portal-liste efter at have hentet og kvitteret for et eksisterende personligt lån. Lånet og papirspærringerne bevares.
- Desktop kan genåbne en tidligere godkendt Beta 12-profil på samme volumen uden at erstatte adgangen eller godkendelsen.
- Brug kun fiktive data. Denne beta migrerer ikke vilkårlige historiske kortforløb eller flere aktive lån på én gang. Opdatér begge apps til samme version.

### English
- In the fictional beta, **Issue digitally** can publish a new card to the common Portal list after importing and acknowledging one prior personal loan. The original loan and paper holds are retained.
- Desktop can reopen an already approved Beta 12 profile on the same volume without replacing credentials or the original approval.
- Fictional data only. This beta does not migrate arbitrary card histories or multiple outstanding loans at once. Update both apps to the same version.

## 2.0.0-beta.12

### Dansk
- Portal viser en tom kortliste i stedet for en fejl, når begge apps har bekræftet, at der ingen digitale kort er, og den aktive forkynder endnu ikke findes i den nye kortoversigt.
- Desktop og Portal logger, hvilket trin en kortoverførsel når, uden at logge kortindhold, persondata eller nøgler.
- Udgivelsen nulstiller ikke parringen. Kortlisten og udlevering på den berørte installation er endnu ikke bekræftet.

### English
- Portal shows an empty list rather than an error when both apps confirm that there are no digital territories and the active publisher has not yet been mirrored into the new territory registry.
- Desktop and Portal log how far a territory handoff proceeds without logging territory contents, personal data or credentials.
- This release does not reset pairing. Listing and issuing territories on the affected installation are not yet verified.


## 2.0.0-beta.11

### Dansk
- **Desktop → Portal → Kopiér kortdiagnostik** samler de seneste tekniske hændelser fra Desktop, med tidspunkt, trin og revisionsnumre, uden persondata, kortindhold eller nøgler.
- Desktop og Portal logger særskilt reservation, lokal gemning og afsluttende svar. Desktop viser kun **Gemt lokalt, ikke bekræftet**, når den aktuelle journal stemmer med den observerede lokale gemning. Ellers er resultatet ukendt.
- Denne fejlfindingsbeta nulstiller ikke parringen, gentager ikke kortudlevering og afstemmer ikke en uafsluttet kortændring. Hvis fejlen opstår, kopiér rapporten under Portal i Desktop. Behold din adgangsnøgle og eksisterende lån.

### English
- **Desktop → Portal → Copy territory diagnostics** copies recent Desktop diagnostics with timestamps, stages and revision numbers, without personal data, territory contents or credentials.
- Desktop and Portal log reservation, local commit and witness confirmation separately. Desktop reports **Saved locally, not confirmed** only when the current journal matches the observed local commit. Without that evidence the result is unknown.
- This diagnostic beta does not reset pairing, retry territory issuance or reconcile pending changes. If affected, copy the report from Desktop's Portal settings. Keep your existing passkey and loans.


## 2.0.0-beta.10

### Dansk
- Desktop skjuler Portalens opstartsadvarsler, når Portal er slået fra lokalt (F35).
- Portalstatus viser ventende invitationsforsøg uden at påstå, at mailen er sendt (F35).
- Du kan kontrollere en registreret tilbagekaldelse mod de aktuelle dataversioner for begge apps. Det er ikke en kontrol af gamle sessioner eller mail (F35).
- Desktop kan kontrollere de aktuelle kortversioner i begge apps uden genstart, også efter at kortlagrene er taget i brug. Resultatet skelner mellem en almindelig forbindelsestest og bekræftede kortversioner. Testen ændrer ingen kort eller lån (F35).
- Når en anden forkynder har den eneste adresserede reservation, viser Portal dine lister som tomme, efter at begge kortlagre har bekræftet, at du ingen egne kort har.
- Portal viser, når den valgte kortliste venter på en igangværende hentning.
- Portal henter kun den valgte kortliste ved første åbning, ikke begge i baggrunden.
- Den åbne kortliste prøves én gang igen efter et browserudfald, uden nyt login eller gentagelse af udlevering.
- Portalens kortlog skelner mellem fejl i privat forbindelse, versionskontrol og læsning af korttilbud uden at logge persondata.
- Desktop skelner mellem overtaget privat adgang, uafklarede HA-felter og den offentlige forbindelse.
- En ældre parret Portal kan starte med standardindstillingerne i Home Assistant, når Desktop allerede har overtaget privat adgang. Portal beholder den gemte adgangstilstand.
- En gammel HA-indstilling for lokal Portal-adgang tilsidesætter ikke længere en allerede godkendt Desktop-opsætning.
- Desktop behøver ikke længere engangsnøglen fra første parring for at starte med en eksisterende, gemt forbindelse.
- Begge apps kan genbruge den allerede gemte versionsadresse, hvis den gamle adresse fjernes fra HA-indstillingerne (Portalopsætning).
- Portal kan genoptage en aktiv session, når du genindlæser samme fane inden for 15 minutter efter login eller sidste vellykkede genoptagelse. Logout, udløb eller tilbagekaldt adgang kræver nyt login.
- Under et gruppeskift kan du sætte nye kort- og IB-anmodninger på pause i ét trin. Desktop kontrollerer derefter begge apps for åbne sager. Du bekræfter lukning af den gamle adgang én gang. Desktop viser, om Portal også har bekræftet lukningen. Når begge apps har bekræftet spærringen, vises den gemte målgruppe uden at vælge forkynderen igen. Godkendelse klargør målgruppen. Når den nye nøgle er registreret, kan begge apps klargøres i ét trin. Åbning af Portal-adgang kræver stadig sin egen bekræftelse.
- Når en Portal-bruger skifter gruppe fra forkynderoversigten, åbner Gem en gennemgang af flytningen. Desktop åbner det gemte flytteønske direkte i Portal uden at sende en invitation eller ændre gruppe og adgang.
- Hvis hjemmeskærmsappen åbner uden browserens opsætning, kan du kopiere dit startlink fra Portal, indsætte det i appen og logge ind med din eksisterende adgangsnøgle. Det skal stadig prøves på en fysisk telefon.
- Begge HAOS-pakker kontrolleres for uventede rettigheder, porte og monteringer under bygning (G42).
- Den lokale adgangsoversigt tæller gemte konti, nøgler og invitationsposter uden at åbne Portal (F36).
- En lokal operatør kan slå den gemte browseradgang fra som led i genåbningen, uden at ophæve nødstoppet (F36).
- Efter en lokal afbrydelse kan en administrator kontrollere kontoversionerne fra Desktop, mens Portal-login er lukket (F36).
- En lokal operatør kan stoppe Portal Beta uden at frigive kort. Efter stoppet springer almindelig genstart klargøring af Portalens databaser og lyttere over (F36).
- Lokale operatører kan kontrollere adgang til Portalens nødstop uden at aktivere det (F36).
- Daglig brug viser, hvor mange kort der er spærret for papirudlån, og åbner den filtrerede liste (F36).
- Kort, der stadig er reserveret digitalt, kan ikke vælges til papirudlån, heller ikke ved udlevering af flere kort (F36).
- Portal skriver faste driftsmeldinger om adgangsnøgler, kortlister og utilgængelig forbindelse i Home Assistant-loggen, uden navne, kortdata eller adgangsoplysninger (G39).
- En Portaladministrator kan flytte en eksisterende mailopsætning direkte fra invitationsguiden og derefter indtaste modtagerens adresse. Flytningen sender ingen mail.
- Under Min konto kan du se og navngive aktive adgangsnøgler. Navnet gemmes i Portal uden at ændre selve nøglen. Du kan fjerne en enkelt nøgle, men ikke den sidste. Fjernelse logger dig ud på alle enheder.
- Når distriktskortet roteres ved normal zoom, tilpasses kortet til visningen, så hele afgrænsningen kan ses uden at nulstille (E67).
- Ved et udløbet IB-valg bliver den indtastede dato bevaret, når den samme adresse kan genfindes entydigt, også hvis første genindlæsning fejler (E68). Portal sender ikke automatisk en anmodning.
- Hvis kortversionen afvises ved opstart, viser Portal-menuen i Desktop nu den kendte årsag, fx afvist adgang, afvist versionspar eller manglende svar. Desktop skelner også mellem uventede svar og kortversioner, der ikke kunne bekræftes. Det løser ikke i sig selv fejlen i kortlisterne (F35).
- Opsætningen i Desktop viser parring, seneste bekræftede gennemgang eller aflevering og kort med ubekræftet status separat (F35).
- Søgning og filtre på Min gruppe kan ryddes samlet uden at ændre menighedsstatistikken (E69).
- Det normale parrede invitationsflow åbner et særskilt ekstra-nøgleforløb, når Portal er klargjort og Desktop styrer invitationsmail. Den eksisterende nøgle tilbagekaldes ikke. Samlet test i de installerede apps afventes.

**Kendte begrænsninger:** Den oprindelige kortlistefejl på eksisterende HAOS-installationer kan stadig forekomme. Fuld offentlig Portalopsætning og kontrolleret genåbning efter nødstop mangler. E70 kommer efter beta.10.

**Prøv på HAOS:** Opdatér begge beta-apps til samme version. Brug den eksisterende adgangsnøgle, og kontrollér et eksisterende lån samt Mine distrikter og Ledige kort. Prøv hjemmeskærmslink og genindlæsning på mobil. Prøv udlevering og aflevering med et fiktivt kort.

### English
- Desktop hides Portal startup warnings while Portal setup is disabled locally (F35).
- Portal status shows waiting invitation attempts without claiming that email was sent (F35).
- Check a recorded access withdrawal against both apps’ current data versions. This does not confirm the state of old sessions or email (F35).
- Desktop can check current territory versions in both apps without restarting, including journals that already contain activity. The result distinguishes basic reachability from confirmed territory versions. No territories or loans are changed (F35).
- When the only addressed reservation belongs to another publisher, Portal shows your lists as empty after both card journals confirm that you have no cards of your own.
- Portal shows when the selected card list is waiting for another read to finish.
- Portal loads only the selected card list on first opening rather than preloading both.
- The visible card list retries once after the browser reconnects, without signing in again or repeating an issue.
- Portal card logs distinguish private peer setup, version verification, and offer reading failures without logging personal data.
- Desktop distinguishes confirmed private access management, unresolved legacy HA settings, and the public connection.
- An older paired Portal can start with Home Assistant defaults once Desktop has taken over private access. Portal preserves the saved access mode.
- A legacy HA local Portal setting no longer overrides an already approved Desktop-managed policy.
- Desktop no longer depends on the one-time pairing setup key when restarting with an existing installed connection.
- Both apps can use the installed version-check address when its old duplicate is removed from HA settings (Portal setup).
- Portal can resume an active session when you refresh the same tab within 15 minutes of sign-in or the last successful resume. Signing out, expiry or revoked access requires a new sign-in.
- Desktop distinguishes unexpected version-check replies from unconfirmed territory versions, without treating either as a passkey error (F35).
- During a group move, pause new territory and DNC requests in one step. Desktop then checks both apps for open cases. Confirm closing previous access once. Desktop shows whether Portal also confirmed the closure. Once both apps confirm the block, the saved destination group is shown without selecting the publisher again. Approval prepares the destination group. After the new key is registered, prepare both apps in one step. Opening Portal access still requires its own confirmation.
- When editing a Portal member’s group from the publisher list, Save opens a review of the move. Desktop opens the saved request directly in Portal without sending an invitation or changing membership or access.
- If the home-screen app opens without browser setup, copy your Portal start link into the app and sign in with your existing passkey. Physical phone testing is still needed.
- Both HAOS packages are checked for unexpected privileges, ports and mounts during packaging (G42).
- A local access inventory counts saved accounts, keys and invitation records without opening Portal (F36).
- A local operator can turn off saved browser access during recovery without lifting the emergency stop (F36).
- After a local interruption, an administrator can check account versions from Desktop while Portal sign-in remains closed (F36).
- A local operator can stop Portal Beta without releasing territories. Normal restart after the stop skips preparing Portal databases and listeners (F36).
- Local operators can check the Portal emergency-stop prerequisites without activating it (F36).
- Daily Use shows how many territories are blocked from paper loans and opens their filtered list (F36).
- Territories that are still reserved digitally are no longer selectable for paper issue, including batch issue (F36).
- Portal reports fixed passkey, territory-list and connection outcomes in the Home Assistant log without names, territory data, or credentials (G39).
- A Portal administrator can migrate the existing mail setup directly from the invitation wizard and then enter the recipient address. Moving the setup does not send an email.
- In My account, view and name active passkeys. The name is saved in Portal without changing the passkey itself. You can remove an individual passkey but not the last one. Removal signs you out on all devices.
- Rotating a territory map at its default zoom fits the entire boundary within the view without needing a reset (E67).
- If an IB edit expires, refreshing keeps the entered date when the same address can be identified unambiguously, even if the first refresh fails (E68). No request is sent automatically.
- If the card version check fails at startup, Desktop’s Portal menu shows the known reason, such as access refusal, an unaccepted version pair, or no reply. This does not itself fix the card lists (F35).
- Desktop setup separates pairing, the latest confirmed completion or return, and territories with unconfirmed status (F35).
- Clear search and filters together in My group without changing congregation-wide totals (E69).
- The normal paired invitation flow mounts separate extra-passkey enrollment when Portal is configured and Desktop manages invitation mail. The existing passkey is not revoked. Installed end-to-end verification is pending.

**Known limitations:** The original card-list failure may still occur on existing HAOS installations. Full public Portal setup and controlled reopening after an emergency stop are pending. E70 follows beta.10.

**Check on HAOS:** Update both beta apps to the same version. Use your existing passkey and check an existing loan, My territories and Available cards. Try opening the home-screen shortcut and reloading on mobile. Try issuing and returning a fictional card.

## 2.0.0-beta.9 · 2026-12-28

### Dansk
- Vælg dansk eller engelsk og hilsenen bror, søster eller den neutrale hilsen, før du sender en almindelig invitation. Modtageren vises stadig før afsendelse.
- Antallet af Portal-kortforslag kan ændres fra både Menighedstilpasning og Portal. Begge steder bruger samme indstilling.
- Du kan lægge alle de viste kortforslag klar i én handling. Kortene offentliggøres ikke, før de er gennemgået særskilt.
- Kortversionens logkode skelner mellem afvist adgang, konflikt mellem versionerne og manglende eller ugyldigt svar. Fejlen på eksisterende installationer er genskabt, men endnu ikke løst.

**Mangler stadig:** Flere adgangsnøgler og redigering i Min konto er ikke slået til. Frit mailfelt kræver fortsat Desktop-mailopsætning. Hjemmeskærmsgenvej og genlogin efter browserens genindlæsning er ikke rettet i denne beta.

### English
- Choose Danish or English and a brother, sister or neutral greeting before sending a regular invitation. The recipient is still shown before sending.
- The Portal suggestion count can be changed in both Congregation settings and Portal. Both use the same setting.
- Prepare all displayed territory suggestions in one action. Territories are not published until separately reviewed.
- Card-version diagnostics distinguish an access refusal, a version conflict and a missing or invalid response. The failure on an existing installation was reproduced but is not yet fixed.

**Still open:** Extra passkeys and passkey editing in My account are not enabled. Entering a different address still requires Desktop-managed mail. Home-screen launch and sign-in after a browser reload are unchanged in this beta.

## 2.0.0-beta.8 · 2026-12-28

### Dansk

- **Daglig udlevering:** Fysisk er standard. Vælg digital udlevering i samme formular for ét ledigt kort fra kassen. Bekræftede digitale udlån vises som **Ude · Portal** i Distrikter. Kortforslag til papir og Portal overlapper ikke. Klargøring publicerer ikke kort automatisk.
- **Portal i Desktop:** Forbindelse, invitationer og adgang er samlet i Portal-menuen, øverst under Administration. Under Distrikter er kort, der afventer en kvittering, adskilt fra bekræftede modtagelser og afleveringer.
- **Privat Portaladgang:** Adgangsstatus viser, når Desktop har overtaget privat adgang. Den offentlige tunnel ændres ikke.
- **Invitationer:** En almindelig invitation foreslår forkynderens gemte mail. Du kan vælge en anden adresse, som først gemmes efter mailtjenestens accept. Mailen viser menighedens navn og en engangskode, der er nemmere at kopiere. Mailstatus viser, om Desktop har overtaget og ikke længere bruger de gamle HA-mailfelter.
- **Login:** Passkey-login bruger ét klik, når browseren tillader det. Ellers vises **Videre**. Feltet til gruppeskift vises kun under hjælp.
- **Hjemmeskærm:** Portal har sit eget appikon på iPhone og Android. Tilføj genvejen igen, hvis en eksisterende genvej bruger det gamle ikon.
- **Opgradering:** Desktop genbruger en allerede godkendt Beta 10-import fra Beta 7.
- **Kortlister:** Portal venter nu på et langsommere svar fra Desktop inden for den eksisterende tidsgrænse. Opsætningssiden viser ikke længere linket «Opdatér status».
- **Fejlsøgning:** Portal skelner mellem en afvist kortliste og et svar, den ikke kan læse. Desktop viser kun Portal-status på forsiden, når opsætningen eller kortforbindelsen kræver opmærksomhed. Portal-menuen viser også, om kortforbindelsen mangler klargøring.

**Kendt problem:** Fejlen i **Mine distrikter** og **Ledige kort** på den eksisterende Beta 7-installation er endnu ikke genskabt. Lokale prøver med fiktive kort bestod; det bekræfter ikke, at eksisterende installationer er rettet. Invitationer til ekstra enheder er ikke slået til i denne udgave.

**Prøv på den godkendte testinstallation:** Brug den eksisterende adgangsnøgle. Tjek begge kortlister, én digital udlevering og aflevering med et fiktivt kort samt én fysisk udlevering. Bekræft at begge HAOS-apps har samme betanummer.

### English

- **Daily assignments:** Paper is the default. Use the same form to assign one available territory from the box digitally. Confirmed digital assignments show as **Out · Portal** in Territories. Paper and Portal suggestions no longer overlap. Preparing a card does not publish it automatically.
- **Portal in Desktop:** Connection, invitations and access share the Portal menu at the top of Administration. Under Territories, pending receipts are separate from confirmed deliveries and returns.
- **Private Portal access:** Access status shows when Desktop manages private access. The public tunnel is unchanged.
- **Invitations:** Ordinary invitations suggest the publisher’s saved email. You can enter a different address, which is saved only after the provider accepts the send. The email shows the congregation and a code that is easier to copy. Mail status shows whether Desktop has taken over and no longer needs the old HA email settings.
- **Sign-in:** Passkey sign-in uses one click when supported by the browser and falls back to **Continue**. The group transfer form appears only under help.
- **Home screen:** Portal has its own icon on iPhone and Android. Re-add an existing shortcut if it still shows the old icon.
- **Upgrade:** Desktop reuses an existing approved Beta 10 import from Beta 7.
- **Card lists:** Portal now gives a slower Desktop response time to arrive within the existing deadline. The setup page no longer shows the refresh status link.
- **Troubleshooting:** Portal distinguishes a rejected list from an unreadable response. The Desktop home page only shows Portal setup when it needs attention. The Portal menu also identifies a card connection that still needs setup.

**Known issue:** The **My territories** and **Available cards** problem on the existing Beta 7 installation has not been reproduced. Local fictional card checks passed; this does not verify a fix on existing installations. Invitations for extra devices are not enabled in this release.

**Check on the approved test installation:** Keep your existing passkey. Check both card lists, one fictional digital assignment and return, and one paper assignment. Confirm both HAOS apps show the same beta version.

## 2.0.0-beta.7 · 2026-12-27

### Dansk

- Desktop og Portal har nu samme versionsnummer. Opdatér begge på de eksisterende HAOS-betakanaler.
- Portal har temaerne System, Lys og Mørk. Temaet huskes i browseren. Kortsider, invitationen og siden ved manglende adgang er gjort mere overskuelige.
- Det er tydeligere, hvordan man kommer videre med sit personlige startlink. Trinene bruger «Næste» og «Videre», hvor man blot går videre.
- Desktop viser den fulde modtageradresse, før invitationen sendes. Bekræftet afsendelse og aktivering er samlet i én handling. Adgangen kan stadig trækkes tilbage.
- Portalopsætningen i Desktop forklarer, hvornår offentlig adgang er klargjort, og hvordan eksisterende mailopsætning overtages.

**Kendt problem:** Mine distrikter og Ledige kort kan stadig fejle efter login på en eksisterende installation. Behold adgangsnøglen og brug Desktop til kortarbejde imens. E67, E68 og E69 afprøves på fysisk mobil efter udgivelsen.

### English

- Desktop and Portal now share one version. Update both apps through the existing HAOS beta channels.
- Portal offers System, Light and Dark themes and remembers the selection in the browser. Card views, invitations and the no-access page are clearer.
- The personal start link has clearer recovery instructions. Simple progression uses “Next” and “Continue”.
- Desktop shows the full recipient address before sending. One confirmed action sends the invitation and enables access. Access can still be withdrawn.
- Desktop’s Portal settings explain when public access has been provisioned and how to adopt existing mail settings.

**Known issue:** My territories and Available cards can still fail after sign-in on an existing installation. Keep your passkey and use Desktop for territory work in the meantime. Physical mobile checks for E67, E68 and E69 follow publication.
