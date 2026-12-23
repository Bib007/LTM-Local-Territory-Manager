# Installation og opdatering

> **LTM 2.0 (beta):** ZIP-pakker og manuel installation kræver Python 3.10 eller nyere. Det ændrer ikke kravene til 1.16 Stable.

## Egen computer eller privat server

Hent pakken til din platform fra [seneste Stable-udgivelse](https://github.com/Bib007/LTM-Local-Territory-Manager/releases/latest). App- og serverpakkerne i ZIP kræver Python 3.9 eller nyere. Hvis udgivelsen også tilbyder en [DMG eller Setup.exe](NATIVE-INSTALLERS.md), følger Python med i den installation. Til privat server eller Linux kan du følge [Egen hosting](SELF-HOSTING.md). Luk LTM før opdatering, og behold datamappen.

[English](INSTALL.en.md) · [Kom i gang](https://localterritorymanager.com/da/guide/#first-setup)

Vil du prøve nye funktioner løbende ved siden af den stabile app, så følg [HA-betavejledningen](BETA.md).

## Home Assistant OS

Programmet kører som en separat app/tilføjelse med eget login og normalt port **8787**. Det åbnes på hjemmenetværket eller via VPN på egen router. Det bruger ikke Ingress eller Nabu Casa.

### Installation fra repository

Dette er standardvejen uden manuel kopiering af programfiler:

1. Åbn **Indstillinger → Apps / Tilføjelser → butik** i HA.
2. Åbn **⋮ → Repositories**, og tilføj `https://github.com/Bib007/LTM-Local-Territory-Manager`. [Direkte HA-link](https://my.home-assistant.io/redirect/supervisor_add_addon_repository/?repository_url=https%3A%2F%2Fgithub.com%2FBib007%2FLTM-Local-Territory-Manager).
3. Vælg **Distrikt → Installer**. HA henter selv programfiler og bygger installationen.
4. Under konfiguration sættes `access_host` til HA-maskinens faste private IP, uden `http://`, port eller skråstreg.
5. Vælg en adgangskode på mindst 12 tegn under `password`. Det er appens egen kode.
6. Behold port **8787 → 8787**, start appen, og åbn dens private webadresse.

Fremtidige programopdateringer installeres fra HA. Der skal ikke kopieres programfiler via Samba. Opret ikke portviderestilling fra internettet til appen.

<a id="existing-local-app-safe-update"></a>

### Opdater en eksisterende lokal app

En eksisterende **lokalt installeret** app kan opdateres i den samme lokale mappe:

1. Hent en privat backup under **Indstillinger → Backup og gendannelse** i appen.
2. Stop kun Distrikt i HA. Afinstallér ikke appen.
3. Pak den komplette udgivelses-ZIP ud på din Mac, og forbind til HA's `local_apps`-deling.
4. Find `Opdater-Home-Assistant-Mac.command` i `scripts`-mappen (i 1.12.1 og ældre pakker ligger den i hovedmappen). Start filen med `bash`, og vælg den delte **local_apps**-mappe.
5. Vent på **FÆRDIG**. Ved **STOP** skal kopieringsfejlen løses, mens appen forbliver stoppet.
6. Vælg **Kontroller for opdateringer → Opdater → Start** i HA. Behold de eksisterende indstillinger.

Hjælperen kontrollerer kopierede filer og skriver `config.yaml` sidst. Den kopierer ikke databaser. En normal opdatering i samme installation kræver ikke import af backup.

### Skift fra lokal app til repository

HA giver repository-appen en anden identitet end den lokale app. Den får derfor sin egen datamappe. Det er et **engangsskift**, ikke en almindelig opdatering:

1. Eksportér en frisk privat backup fra den fungerende app. Behold backup og den gamle app.
2. Stop den gamle app, før den nye startes på samme port.
3. Installer repository-appen, og vælg adgangskode og privat adresse lokalt.
4. Importér backup gennem den nye app, og gennemgå den viste oversigt før bekræftelse.
5. Gendan den særskilte forbindelsesbackup, eller tilslut dine forbindelser igen.
6. Behold den gamle installation stoppet, indtil du har sikret dig, at data er overført.

Hvis mål-installationen allerede har delte Google-kort, skal deres offentlige adgang først fjernes. Import blokeres ellers for at undgå efterladte delte billeder. En ny tom installation kræver ikke dette trin.

### Brug mobilen udefra

Forbind telefon eller computer til **VPN på din egen router**. VPN'en skal tillade adgang til netværket med HA-maskinen og TCP-port 8787. Åbn derefter samme private adresse som hjemme, fx `http://DIN_PRIVATE_IP:8787`, og brug appens eget login.

Et VPN-abonnement, der kun ændrer internetplacering, er ikke en forbindelse til dit hjemmenetværk. Hvis lokal Wi-Fi virker, men VPN ikke gør, kontrolleres VPN-ruter og firewall. Brug den faste private IP, hvis `.local`-navnet ikke virker gennem tunnelen.

## Mac og Windows fra ZIP

Installer Python 3.9 eller nyere fra [python.org](https://www.python.org/downloads/). Pak hele ZIP-filen ud. Åbn `Distrikt/Start-LTM-App.command` på Mac eller `Distrikt/Start-LTM-App.cmd` på Windows. Har du valgt en serverpakke, skal du i stedet bruge startfilen med `Start-LTM-Server` i navnet.

Ældre samlede ZIP-pakker kan bruge `Distrikt-lokal/Start-Distrikt.command` eller `Distrikt-lokal/Start-Distrikt.cmd`. Private data til den lokale app ligger normalt i `~/Library/Application Support/Distrikt` på Mac og `%LOCALAPPDATA%\Distrikt` på Windows.

## Backup, flytning og tilbageførsel

Brug appens private eksport/import ved flytning mellem platforme. Import **erstatter** data og fletter ikke. Adgangskoder, login og Google-forbindelsesfiler følger ikke med.

**HA-backup indeholder ikke LTM-data.** Tag de relevante sikkerhedskopier i LTM før opdatering, flytning og afinstallation.

- Tag en databackup af distriktskort, udlån, historik og øvrige registreringer.
- Tag en særskilt kontobackup, hvis du bruger profiler og roller.
- Tag en særskilt krypteret forbindelsesbackup, hvis du har gemte Google Drive- eller adresseforbindelser.

Behold tidligere programpakke og tilhørende backup lokalt. Gå ikke tilbage over en fremtidig uforenelig databaseændring uden en passende backup.

## Kilder og flere guider

- [Home Assistant-repositories](https://developers.home-assistant.io/docs/apps/repository/)
- [Lokale HA-apps](https://developers.home-assistant.io/docs/apps/tutorial/)
- [Google Drive og QR](GOOGLE-DRIVE.md)
- [Privatliv og datastrømme](PRIVACY.md)

### Lokal IB-import fra billeder

HA-pakken indeholder lokal Tesseract med dansk og engelsk. På Mac/Windows skal motor og sprogdata installeres på maskinen, hvor LTM kører. En telefon med adgang til LTM på HA behøver ingen motor. Se [trin, godkendelse, begrænsninger og desktopinstallation](../distrikt/DOCS.md#ib-fra-billeder--beta).
