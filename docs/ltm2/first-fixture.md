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
  adskilt fra Desktop-lageret. Denne launcher kobler ikke browserens passkey,
  udlevering, IB, aflevering eller synkronisering til forsiden endnu. Der er
  derfor ingen Portal-testkonti i denne prøve.
- **Senere:** Brug [E67-mobiltjeklisten](E67-mobile-check.md) først på en samlet
  kandidat med godkendt, enhedstilgængelig HTTPS. S-12-bagsiden med IB forbliver
  lukket. Der er ikke testet på fysisk HAOS, iPhone eller Android.

### Til automatiske HTTPS-prøver

Start med `--https` for at give Portal et nyt, 12-timers certifikat kun til
localhost og 127.0.0.1. Startlinjen viser det offentlige certifikat og dets
SHA-256-fingeraftryk, så en testklient kan verificere netop det certifikat.
Tilføj ikke certifikatet til maskinens globale tillidslager, og slå ikke
browserens certifikatkontrol fra. Dette er ikke et certifikat til HAOS eller
telefoner. Desktop forbliver på lokal HTTP.
