# Privat V2-prøve på en computer

Kun fiktive data. Denne kildepakke er ikke en udgivelse eller en HAOS-installation.
Prøven åbner udelukkende på denne computers IPv4-loopback og sletter sine
midlertidige Portal- og Desktop-data, når den afsluttes. Desktop udsteder en
fiktiv invitation over den eksisterende synkronisering. Kortændringer gemmes
i Portal; denne lokalstarter afstemmer dem endnu ikke tilbage til Desktop.

1. Byg den separate kildepakke med
   `python scripts/stage_ltm2_candidate.py --private-fictional-v2`. Sammenlign
   arkivets SHA-256 med `candidate.json`, og udpak arkivet i en ny mappe.
2. Brug et separat Python-miljø med Portal-afhængigheder og den godkendte
   browserbundle fra kildeversionen. Kør fra pakkens rod:
   `PYTHONPATH=.:distrikt/app python -m scripts.ltm2_v2_fictional_run --help`.
3. Prøven kræver en separat, betroet test-CA og præcist
   `ltm-portal-fixture.test` i HTTPS-certifikatet samt et separat Desktop/
   Portal-certifikatpar til loopback mTLS. Brug aldrig produktionsnøgler,
   slå ikke TLS-kontrol fra, og importér ikke test-CA'en i systemets fælles
   nøglelager. Den automatiske browserprøve bruger en midlertidig Chromium-
   profil med egen tillid og lokal navneopløsning.
4. Start med `--private-fictional` i en privat lokal terminal. Brug den
   viste prøveadresse og invitation i den klargjorte browserprofil.
   Videregiv ikke invitationen. Det nuværende korte vidnevindue er ikke
   forlænget og genåbnes ikke automatisk; efter udløb startes en ny tom prøve.

Der er ingen mailafsendelse, ingen HAOS Ingress-login og ingen adgang
fra en telefon på netværket. Godkendt IB på S-12-bagsiden er fiktiv og
skrivebeskyttet. Den almindelige V1-pakke er uændret.
