# Privat prøvearkiv til samme computer

Kør `python scripts/stage_ltm2_candidate.py` fra den tilsigtede Git-commit.
Kommandoen opretter en ny, privat mappe og viser dens placering. Der er
to filer: `ltm2-fictional.tar` og `candidate.json` med commit, Git-træ
og SHA-256 for arkivet. Lokale ændringer, databaser, hemmelige nøgler,
HAOS-installationsmanifest og brugerprofiler følger ikke med.

Kontrollér SHA-256, pak arkivet ud i en særskilt mappe, og følg
[den lokale startvejledning](first-fixture.md) i den udpakkede mappe.
Brug [den samlede forkynderprøve](publisher-local-candidate.md)
til kort, IB og statistik i samme login. Gruppeassistenten beskrives
[separat](E69-local-proposal.md). Python- og Node-afhængigheder installeres
som i vejledningen; arkivet indeholder ingen installer eller præbyggede
afhængigheder. Ctrl+C rydder de midlertidige prøvelagre.

Arkivet er en privat kildekodeprøve, ikke en udgivelse eller en HAOS-
installation. Den automatiske arkivprøve verificerer, at Desktop og
Portal starter lokalt fra den udpakkede kode uden et Git-checkout. Den beskyttede forkynderrejse verificeres fra det udpakkede arkiv i
Chromium med testafhængigheder. Der er ikke koblet rigtig
Desktop-synkronisering, mail eller offentlige netværksadresser på.
