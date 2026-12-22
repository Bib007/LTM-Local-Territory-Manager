# J55 · Installations- og driftsguide til den fiktive prøve

Guiden er til en testadministrator på en **separat, disponibel installation**
med fiktive data. Den ændrer ikke din almindelige Home Assistant eller LTM
1.16 Stable, og den er ikke en betaudgivelse. Der er endnu ikke en
installationsvej, hvor de to HAOS-apps kan synkronisere til den samme
brugerprøve. Den separate [fiktive Betaportal](public-beta-origin.md) er ikke
den samlede kandidat. Brug [den samlede acceptplan](combined-beta-acceptance.md)
til at planlægge én HAOS- og mobilprøve. Start med den del, du vil se:

| Mål | Vælg denne vej | Det virker ikke her |
| --- | --- | --- |
| Prøve den samlede brugerflade på én computer | [Privat kildearkiv](private-candidate-archive.md) og [start og nulstilling](first-fixture.md) | Ingen HAOS, rigtig mail eller løbende Desktop-synkronisering |
| Prøve en ren Portal-container og genstart | [Docker-prøven](H43-container-synthetic.md) | Ingen Supervisor, passkey eller Portal–Desktop-parring |
| Prøve Supervisor, start/stop og status | [Lokal HAOS-opstartsprobe](H44-supervisor-smoke.md) | Ingress giver status, ikke Portal-login |
| Bygge de to separate HAOS-testapps | [Desktop/server](private-haos-desktop-beta.md) og [Portal](H44-portal-local-app.md) | Containerlokalt login er ikke adgang fra telefonen, og forbindelsesprøven åbner ikke for dataudveksling |

## Start fra ren testinstallation

1. **Vælg en eksakt commit.** Gem commit, Git-træ og pakkens kontrolsum i
   testnotatet. Kontrollér om maskinen er amd64 eller arm64/aarch64. Brug den
   relevante bygge- og afhængighedsvej fra tabellen, ikke et gammelt image
   eller en tilfældig Store-pakke.
2. **Hold appene adskilt.** Brug hver sin identitet og datamappe: Desktop/server
   til arbejdsfladen fra en PC, Portal til forkynderens brugerflade. På en
   frisk Desktop-prøve skal den lokale papirarbejdsgang fungere, mens Portal
   er slået fra. Kontrollér, at det er testappen du har åbnet, før du indtaster
   den fiktive adgangskode eller ændrer indstillinger.
3. **Kontrollér opstart før login.** Start kun den valgte testapp manuelt. Ved
   fejl: notér version, arkitektur, sidste trin og en renset log. Stop, hvis
   pakken kræver at du ændrer netværk, certifikattillid eller rettigheder ud
   over, hvad der er beskrevet for prøven.

## Domæne, parring og daglig brug

- **Domæne og login:** Ingress og det interne appnavn er ikke Portalens
  telefonadresse. Følg [tjeklisten til privat HTTPS](H46-private-https-checklist.md)
  for en separat, betroet Portal-adresse, når den er godkendt. Intet her
  opretter DNS, tunnel eller ekstern adgang. Den lokale fiktive prøve bruger
  invitationen fra terminalen og sender ingen mail.
- **Parring:** [Prøven med to apps på samme Supervisor](H44-same-supervisor-peer-bridge.md)
  dokumenterer den private forbindelse. En sund app, et certifikat eller
  svaret `QUARANTINED` er ikke bevis for parring eller synkronisering. Vis en
  registrering som gemt i Portal indtil Desktop faktisk har kvitteret. Hvis
  forbindelsen mangler, så registrér den som uverificeret; lad papirarbejdet
  fortsætte lokalt og gæt ikke på status for reserverede kort.
- **Nødstop:** Stop den isolerede Portal-app, hvis testadgangen skal afbrydes.
  Det er ikke den [særskilte logiske spærring](C18-revocation-expiry.md), og det
  frigiver ikke reserverede kort. Notér, hvad der var afventende, før du
  genstarter, genparrer eller gør noget med reservationerne.

## Backup, opdatering og overdragelse

- Prøv gendannelse i en frisk testinstallation først. Hold Portalens og
  Desktops kopi adskilt og gem den testede version sammen med kopien.
  En Portal-databaseprøve erstatter ikke en Supervisor-gendannelse.
- Ved prøven af opgradering fra Desktop Beta 10 skal en uafhængig LTM-ZIP,
  en stoppet kopi af Beta-appens datamappe og det nøjagtige gamle image
  verificeres **før** opdatering. Supervisor-backup alene omfatter ikke de
  ekskluderede Beta 10-data. Brug [den isolerede opgraderingsprøve](private-haos-beta1-supervisor-check.md)
  og [kontrollen af Store-identitet](private-haos-beta1-delivery-acceptance.md).
  Den lokale testapp beviser ikke, at den eksisterende Store-app kan opdateres
  på stedet. Stop hvis du får *Installér* i stedet for *Opdatér* i den senere
  godkendte prøve med den faktiske Beta-identitet.
- Overdrag kun testnotatet, versionerne, placeringen af testkopierne og de
  åbne punkter. Undlad koder, nøgler, invitationslinks, profiler og oplysninger
  om virkelige personer. Slet kun det disponible miljø, når prøven er afsluttet.

## Notér resultatet

Gem dato, arkitektur, HAOS/Supervisor-version hvis relevant, commit, testvej,
faktisk set resultat og eventuelt første stop. Skriv separat hvad der er
**bestået**, **ikke kørt** og **afventer**. Docker-CI tæller ikke som
Supervisor, og en browseremulering tæller ikke som fysisk mobil.
Se [platformsmatricen](I52-platform-verification.md) og
[de åbne punkter før en samlet prøve](private-first-test-gates.md).
