# Privat V2-prøve på en computer

Kun fiktive data. Denne kildepakke er ikke en udgivelse eller en HAOS-installation.
Prøven åbner udelukkende på denne computers IPv4-loopback og sletter sine
midlertidige Portal- og Desktop-data, når den afsluttes. Desktop udsteder en
fiktiv invitation over den eksisterende synkronisering. Kortændringer gemmes
i Portal først. Prøvens afsluttende Desktop-tjek bruger den eksisterende
mTLS-forbindelse og viser kun, hvad Desktop har bekræftet.

1. Byg den separate kildepakke med
   `python scripts/stage_ltm2_candidate.py --private-fictional-v2`. Sammenlign
   arkivets SHA-256 med `candidate.json`, og udpak arkivet i en ny mappe.
2. Brug et separat Python-miljø med Portal-afhængigheder og den godkendte
   browserbundle fra kildeversionen. Kør fra pakkens rod:
   `PYTHONPATH=.:distrikt/app python -m scripts.ltm2_v2_fictional_run --help`.
3. På Linux med Chromium og `certutil` kan starteren selv klargøre
   certifikater og åbne en isoleret browser:
   `PYTHONPATH=.:distrikt/app python -m scripts.ltm2_v2_fictional_run --private-fictional --guided-chromium /sti/til/chromium --bundle /sti/til/b62-content.js`.
   Brug adressen og invitationen fra den private terminal i det nyåbnede
   vindue. Brug ikke dit normale browservindue.
4. Ved manuel start kræves en separat, betroet test-CA og præcist
   `ltm-portal-fixture.test` i HTTPS-certifikatet samt et separat Desktop/
   Portal-certifikatpar til loopback mTLS. Brug aldrig produktionsnøgler,
   slå ikke TLS-kontrol fra, og importér ikke test-CA'en i systemets fælles
   nøglelager.

Videregiv ikke invitationen. Prøven lukker efter 45 sekunder som standard
(kan sættes med `--finish-in`), så Desktop kan nå at tjekke ændringer.
Hvis det oprindelige vidnevindue udløber, vises ingen Desktop-bekræftelse.
Efter udløb startes en ny tom prøve.

Der er ingen mailafsendelse, ingen HAOS Ingress-login og ingen adgang
fra en telefon på netværket. Godkendt IB på S-12-bagsiden er fiktiv og
skrivebeskyttet. Den almindelige V1-pakke er uændret.

Til G41-prøven kan samme program startes med `--marker-dir /sti/til/ny-privat-mappe`.
Installer først arbejdsprocessens afhængigheder med
`npm --prefix scripts/g41-fictional-marker ci --ignore-scripts` på Node 24.
Markørmappen skal være privat, tom ved første start og uden for begge
appdatamapper. Den lokale workerd-proces gemmer kun revisionsnumre, hashes og
skrivetilladelser. Appdata sendes ikke til Cloudflare. Genbrug ikke en markørmappe
til en frisk prøve: Den tidligere markør afviser den nye begyndelsestilstand.
Dette tilvalg åbner ikke Portal eller Desktop på netværket.
