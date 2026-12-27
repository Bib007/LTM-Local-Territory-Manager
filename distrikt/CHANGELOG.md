# Ændringslog · Distrikt Beta til Home Assistant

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

## 2.0.0-beta.4

- **Portalinvitationer:** Desktop og Portal bruger samme gyldighed for mailinvitationer. En e-mailet engangsinvitation gælder i op til 10 minutter, mens selve den kontrollerede overførsel fortsat skal ske inden for ét minut.
- **Portal-indstillinger:** Den separate LTM Portal-fane vises nu også for godkendte brugerprofiler i HAOS-betaen.
- Eksisterende betadata og lokale HAOS-app-id’er genbruges.

## 2.0.0-beta.3

- **Portalinvitationer:** Åbn Indstillinger → LTM Portal → Invitationer. Når betamail er konfigureret, kan en administrator sende et personligt startlink med en tydelig knap til en tilladt testmailadresse. Engangskoden vises separat.
- **Opgradering:** En godkendt Beta 10-kopi, som allerede bruges i Beta 2, genbruges uden ny import.

## 2.0.0-beta.2

- **Opgradering fra Beta 10:** Importen forbereder en separat 2.0-kopi fra en godkendt fiktiv Beta 10-backup og kontrollerer, at posterne stemmer. Den oprindelige Beta 10-profil og Stable overskrives ikke.

## 2.0.0-beta.1 · 24. december 2026

- **Desktop og Portal:** Brug Desktop i en pc-browser til at invitere en fiktiv bruger, udlevere kort og se kvitteringen efter aflevering i Portal.
- **Kort og IB:** Den parrede Portal kan tage og aflevere kort, vise begge sider af S-12 og sende fiktive IB-forslag til behandling i Desktop.
- **Overblik:** Gruppevisning, menighedsstatistik og Forslag er med. Kort, der er reserveret digitalt, kan ikke udleveres igen på papir; andre papirudlån kan fortsætte med Portal slukket.
- **Kendt opstartsproblem:** En almindelig opdatering fra Beta 10 kan stoppe, fordi den eksisterende testprofil ikke er klargjort til 2.0. Afinstallér ikke for at løse fejlen. Den almindelige Home Assistant-backup omfatter ikke Beta 10's datalager.
- **Afgrænsning:** Kun HAOS og fiktive data. Stable, normal Portal og produktionsdata er ikke del af denne beta.

## 1.16.0-beta.10 · 17. december 2026

- LTM-logoet blev gjort større på brede skærme. Nyhedsvinduet viser versionsnavnet uden gentagelse.
