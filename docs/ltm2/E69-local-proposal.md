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

### Forberedelse til administratorens behandling

Prøvestarteren opretter desuden en lokal beslutningsjournal ved modtagelsen.
Den bruger den faktiske Desktop-profil og kræver en aktiv administrator.
Ét modtaget forslag kan afvises, knyttes til en person med præcis samme
navn i gruppen eller få noteret et nyt, ledigt navn. Beslutningen er bundet
til modtagelsens ID og hash. Identisk gentagelse fra samme administrator
giver samme resultat. Ændrede beslutninger, forskellige grupper og
dubletter afvises. Navne sammenlignes uden forskel på store og små
bogstaver samt variantmellemrum.

Dette grundlag har endnu ingen knapper eller HTTP-rute til beslutninger.
Portal viser fortsat kun modtagelse, ikke godkendelse. Beslutningsjournalen
ændrer ikke personlisten og opretter ikke en bruger, invitation eller mail.

### Fiktiv afgørelse i Desktop

I **Indstillinger → Forbindelser** kan administratoren nu registrere et
eksakt match fra samme gruppe, notere et entydigt nyt testnavn eller afvise
forslaget. Det ændrer ikke forkynderlisten, opretter ikke en bruger og
flytter ikke nogen. I Portal vælges først **Tjek modtagelse**, derefter
**Tjek afgørelse**. Portal ser kun den signerede status for afsenderens
eget forslag, aldrig det valgte navn, forkynder-ID eller en begrundelse.
Dette er fortsat én privat, fiktiv prøve, ikke en ny A05-protokol eller
del af en virkelig HAOS-installation.

Efter et nyt login kan afsenderen vælge **Tjek seneste forslag**. Kun
status for det seneste forslag fra samme konto og grupperevision vises.
Navn og begrundelse genindlæses ikke, og der sendes ikke et nyt forslag.

Den lokale prøve kan genstarte leveringsarbejderen inden for samme
fiktive session. Testen taber de midlertidige kvitteringer, genlæser den
committede kø og kontrollerer, at Desktop ikke får dubletter. En slukket
konto må ikke åbne leveringen igen. Testen gemmer ikke nøgler på disk og
er ikke en genstart af HAOS eller en gendannelse fra backup.

Gendannelsesprøven kopierer den lukkede, fiktive SQLite-indbakke til et
nyt lager i testsuiten. Efter gendannelse viser den samme Desktop-rute
afgørelsen, og et eksakt gensend giver samme kvittering uden en ny post.
En kopi fra før afgørelsen indeholder ikke en godkendt status for den.
Prøven ændrer ikke det oprindelige lager og dokumenterer ikke HAOS-backup
eller en produktionsregel for at vælge mellem gamle sikkerhedskopier.
