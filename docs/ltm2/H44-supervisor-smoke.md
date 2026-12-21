# H44: privat Supervisor-opstartsprobe

Dette er ikke Portal-appen og ikke en udgivelse. Prøven er et separat
lokalt app-katalog, som først dannes, når man kører
`python scripts/stage_haos_fixture.py` fra den tilsigtede Git-commit.
Kommandoen skriver kun til en ny, privat midlertidig mappe og installerer
intet. Det eksisterende app-repository får ikke et synligt Portal-manifest.

Den senere afprøvning skal foregå på en separat, disponibel Supervisor/HAOS
med fiktive data. Se [Home Assistants vejledning om lokale
app-prøver](https://contributors.home-assistant.io/apps/guides/testing/).
Prøven startes manuelt, bruger et kortlivet syntetisk lager og
kræver ingen ekstra HA-API-rettigheder, mappemonteringer, host-netværk eller
åbne host-porte. Ingress-status er kun for Supervisor; watchdog kontrollerer
`/health`. Panelindholdet er en statusbesked, ikke programfunktioner eller
persondata. Prøven henter ikke brugeroplysninger fra Home Assistant.

**Kontrollér ved en senere rigtig prøve:** at Supervisor selv bygger den
lokale pakke på den relevante arkitektur, at manuelt start/stop og watchdog
virker, og at Ingress viser status uden host-porte. Ingen almindelig Portal,
Desktop-synkronisering, IB eller adgangsnøgler er koblet på. Vedvarende
data og Supervisor-backup/gendannelse skal udvikles og afprøves separat.
Se [Supervisor-konfigurationen](https://contributors.home-assistant.io/apps/reference/configuration/)
og [Ingress-afgrænsningen](https://contributors.home-assistant.io/apps/guides/ingress/).

### Pakkeprøve for krypteret gendannelse

Den private pakke indeholder også G40-prøven, som CI starter eksplicit
inde i den samme image på begge arkitekturer med slukket netværk og uden
værtsmonteringer. Prøven opretter nye, fiktive data, krypterer et snapshot
med en separat midlertidig nøgle og kontrollerer gendannelse i hukommelsen.
Prøven er ikke en HTTP-rute, åbner ingen ny port, opretter ingen varige
backups og køres ikke automatisk ved opstart. Supervisor-backup, vedvarende
lagring, nøgler i drift og fysisk HAOS-gendannelse er fortsat uprøvet.

G42: Når den fiktive browserindgang svarer, kontrollerer CI selve
Portal-processen (PID 1), ikke kun brugeren på containerbilledet. Den skal
køre med bruger og gruppe 10001, uden ekstra grupper eller aktive Linux-
privilegier, og containerens rodfilsystem skal være skrivebeskyttet.
Prøven kontrollerer Docker-opsætningen, ikke rettighederne i en fysisk Supervisor.
