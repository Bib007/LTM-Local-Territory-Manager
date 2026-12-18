# E69 · Forslag fra fiktiv gruppeassistent

Efter opsætning af [den lokale prøve](first-fixture.md):

```sh
python scripts/start_ltm2_fixture.py --https --portal-login --portal-proposals
```

Dette er en særskilt loginrolle i samme startværktøj. Brug den fiktive
invitation og den certifikatverificerede Portal-adresse fra terminalen.
Der er 126 fiktive personer i seks grupper som standard. Brug kun et
opdigtet navn og en kort opdigtet begrundelse. Forslagskøen bruger den
gruppe, der følger med kontoen; der kan ikke vælges en anden gruppe.

Beskeden **Gemt i Portal. Afventer Desktop.** betyder, at den fiktive
anmodning er gemt i Portals isolerede prøvelager. Den er ikke leveret,
godkendt eller anvendt i Desktop. Der oprettes ingen konto, invitation
eller person automatisk. Log ud for at rydde formularen; stop med Ctrl+C
for at fjerne prøveinstallationen. Denne tilstand har ikke kort- eller
IB-funktioner og kan ikke kombineres med `--portal-ib`. Gruppelisten viser kun denne fiktive gruppes 21 medlemmer i standarddatasættet,
også personer uden konto. Prøv papirfilteret og den overskredne eksempeludlevering
for TEST-002. Listen ryddes ved logout. Statistik og sikker levering til Desktop
afprøves ikke her.

## Tilvalg: modtagelse i den fiktive Desktop-indbakke

```sh
python scripts/start_ltm2_fixture.py --https --portal-login --portal-proposals --portal-proposal-delivery
```

Dette ejergodkendte tilvalg er kun til den samme computer og det midlertidige,
fiktive datasæt. Portalens eksisterende passkey og B62 kontrollerer først hvert
forslag. Den isolerede bro læser kun committede forslag fra den fiktive,
aktive gruppe og sender dem i en særskilt version `f71-fixture/1` med særskilte
midlertidige signeringsnøgler i begge retninger. Samme forslag-ID og samme
signerede indhold kvitteres uden ekstra post. Modtagelsen skrives før
kvitteringen. Et nyt forsøg med ændrede data afvises.

Desktop-administratoren kan gennem **Indstillinger → Forbindelser** se
**Fiktive forslag modtaget i Desktop**. Opdatér siden for at se nye forslag.
En post her er en modtagelse, ikke en godkendelse eller oprettelse.
Portalens formular kvitterer først for dens egen kø. Med **Tjek modtagelse**
kan afsenderen hente den verificerede Desktop-kvittering for eget forslag.
Broen er ikke A05
v1/v2, et nyt netværksendepunkt, rigtig D21/G41-parring eller et nødstop.
Ingen konto, person, invitation eller mail oprettes. Uden tilvalget vises
ingen prøveindbakke. Stop med Ctrl+C for at fjerne begge testlagre.
