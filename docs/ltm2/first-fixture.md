# Første lokale prøve: fiktive data

Denne startkommando er til udvikling på samme computer som browseren. Den er
ikke en HAOS-installation, en mobilprøve eller en betaudgivelse. Del ikke
adresserne via tunnel, reverse proxy eller viderestilling.

## Start og nulstil

Fra repositoryets rod, i et separat Python 3.13-miljø:

```sh
python3.13 -m venv .venv-ltm2-fixture
. .venv-ltm2-fixture/bin/activate
python -m pip install -r portal/requirements.txt
python scripts/start_ltm2_fixture.py
```

På Windows aktiveres miljøet med `.venv-ltm2-fixture\Scripts\Activate.ps1`.
Startlinjen viser to lokale URL'er og en engangsadgangskode til den fiktive
Desktop-administrator. Åbn dem i en separat browserprofil. Behold terminalen
åben, og del ikke startlinjen. Standarddatasættet er 126 opdigtede forkyndere,
seks grupper og 180 kortposter i hver tjenestes adskilte lager. Vælg
`--fixture small` for seks forkyndere, to grupper og otte kortposter.

Stop med Ctrl+C. Normal afslutning lukker begge tjenester og fjerner deres
midlertidige data. Næste start giver et nyt, rent datasæt, nye porte og ny
adgangskode. Ingen data importeres fra en eksisterende installation. Kortene
er testposter uden adresse- eller kortgeometri.

## Hvad prøven omfatter

- **Desktop:** Log ind som den fiktive administrator. Åbn kort- og
  forkynderoversigten. Under Portal-indstillinger kan du kontrollere, at
  funktionen er slået fra på en frisk start, og at opt-in kun åbner opsætningen.
- **Portal:** Den eksisterende lokale Portal-forside åbner. Dens lager er
  adskilt fra Desktop-lageret. Den valgfri loginprøve nedenfor har én fiktiv
  forkynderkonto og ét klart fiktivt digitalt kort. Udlevering, kortvisning,
  fiktiv S-12-forside, gennemgang og aflevering er koblet til Portals eget
  lager. Beskyttet fiktiv IB kan tilvælges som beskrevet nedenfor;
  synkronisering med Desktop er ikke koblet på.
- **Senere:** Brug [E67-mobiltjeklisten](E67-mobile-check.md) først på en samlet
  kandidat med godkendt, enhedstilgængelig HTTPS. S-12-bagsiden kan allerede
  prøves lokalt med fiktive adresser; G02 blokerer rigtige oplysninger. Der er
  ikke testet på fysisk HAOS, iPhone eller Android.

### Til automatiske HTTPS-prøver

Start med `--https` for at give Portal et nyt, 12-timers certifikat kun til
localhost og 127.0.0.1. Startlinjen viser det offentlige certifikat og dets
SHA-256-fingeraftryk, så en testklient kan verificere netop det certifikat.
Ved genstart dannes et andet certifikat. En testklient med kun det gamle
certifikat skal afvise den nye forbindelse; kontrollér det nye fingeraftryk.
Tilføj ikke certifikatet til maskinens globale tillidslager, og slå ikke
browserens certifikatkontrol fra. Dette er ikke et certifikat til HAOS eller
telefoner. Desktop forbliver på lokal HTTP.


### Valgfri adgangsnøgleprøve

```sh
npm --prefix portal install --ignore-scripts --no-audit --no-fund
python scripts/start_ltm2_fixture.py --https --portal-login
```

Dette er stadig kun en prøve på loopback og med et nyt fiktivt lager. Brug den
fulde Portal-adresse fra terminalen inklusive `#fixture-key=…`, som forankrer
tilliden til denne kørsels B62-nøgler. Prøven kræver en klient, der allerede er
konfigureret til at verificere netop det viste lokale certifikat; uden den
verifikation kan den ikke bruges. Når klienten har verificeret certifikatet,
vælg **Jeg har en invitation**, indsæt den fiktive engangsinvitation fra
terminalen, opret en adgangsnøgle, log ud og log ind igen. Ingen mail sendes.
Luk og genstart for at få en ny invitation; kun denne prøvekørsels konti
forsvinder ved nulstilling. En ny kørsel kan ikke bruge den gamle invitation.
Forsiden uden `--portal-login` har fortsat ingen aktiv login- eller B62-rute.


### Ét fiktivt digitalt udlån

Efter login kan du hente **Ledige kort**, vælge TEST-001 og bekræfte
udlevering. Find det derefter i **Mine distrikter**. Kortets omrids er
opdigtet og uden adresser. S-12-forsiden er et simpelt fiktivt testdokument;
bagsiden kan kun vælges i den beskyttede fiktive IB-prøve. Du kan melde gennemgået og beholde kortet eller aflevere
det. Kvitteringerne betyder **gemt i Portal**, ikke **synkroniseret med Desktop**.
Denne prøve simulerer den forudgående Desktop-reservation med fast, fiktivt
opstartsbevis. Den foregiver ikke at have sendt eller modtaget en virkelig
Desktop-kvittering.

Tilføj `--portal-ib` til loginprøven, hvis du vil afprøve den beskyttede
IB-visning. Kun eget aktive fiktive digitale kort viser den godkendte
eksempeladresse og dato. Fiktive noter går i Portal-køen og afventer
administrator; startprøven har endnu ingen Desktop-behandling af dem.
S-12-bagsiden med virkelige data er fortsat lukket. Den almindelige IB-indstilling forbliver
slået fra, også når den beskyttede prøve er valgt. Brug ikke faktiske
adresser eller noter.

Du kan logge ud, logge ind igen og vælge **Hent mine sagers status** på
samme aktive kort. Listen viser kun antal pr. status for dine egne fiktive
sager, ingen noter eller sagsnumre. Efter aflevering er dette kort og dets
sagsoversigt ikke længere tilgængelige i prøven.

Adresse A og B er godkendte fiktive adresser. Du kan anmode om datoændring
eller sletning; den oprindelige adresse og dato gælder fortsat, mens sagen
afventer. Brug **Hent adresser igen** ved en udløbet reference eller
uafklaret afsendelse. Adresse C kan indberettes og vises derefter som
**Afventer Desktop**, ikke som endeligt godkendt.


Vælg **Vis S-12-bagside** i kortvisningen, når den fiktive IB-prøve er valgt.
Forsiden og bagsiden vises én ad gangen. Bagsiden viser kun godkendte
fiktive adresser og datoer på eget aktive digitale kort, ikke sager, noter,
rå referencer eller afventende indberetninger. Der dannes ingen downloadfil.
Når du lukker siden, skifter kort, åbner stor kortvisning eller logger ud,
ryddes bagsiden. Portalens eksisterende IB-panel til indberetninger og
godkendelser er uændret. G02 og godkendt levering med rigtige oplysninger
er fortsat åbne.

### Fiktiv gruppeassistent

Start en separat kørsel med `--https --portal-login --portal-proposals`.
Se [prøven med forkynderforslag](E69-local-proposal.md). Denne tilstand er
ikke den almindelige forkynders kort- og IB-prøve. Forslag bekræftes kun
som gemt i Portal; der er ingen levering til Desktop eller rigtig mail.

### Fiktive menighedstal

Start en separat kørsel med `--https --portal-login --portal-statistics`.
[Statistikprøven](E69-local-statistics.md) viser faste, fiktive totaler uden
filtre. Den er hverken koblet til Desktop eller godkendt til rigtige data.
