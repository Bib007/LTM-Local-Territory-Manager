# Privat Desktop-kandidat til Portal Beta 1

Dette er den fiktive testudgave på **det eksisterende macOS Beta-spor**
(`org.localterritorymanager.ltm.beta`), ikke en ny installationskanal.
Stable-pakken, Beta 10 og deres data skal ikke ændres som led i denne prøve.
Kandidaten starter kun en lokal tjeneste og bruger en ny, markeret
`Distrikt-beta-portal-fictional`-profil under brugerens Application Support.
Den åbner ikke gamle data eller sikkerhedskopier, og henter ikke opdateringer
fra det offentlige LTM-feed.

På macOS, byg i en frisk mappe fra den eksakte, godkendte kilde:

```sh
python scripts/build_native_desktop.py --private-portal-beta --output dist-private-portal-beta
```

Byggeren producerer `LTM.app` med det almindelige Beta-bundle-id, men med en
særskilt startkontrol, der kun tillader den fiktive profil. Den normale
Desktop-bygning og versionsfil ændres ikke. Bygning er ikke en installation,
signering, notarisation eller udgivelse.

Test den byggede app, **uden at kopiere den til Programmer og uden at åbne
den i Finder**, med testens midlertidige HOME:

```sh
LTM_PRIVATE_NATIVE_EXECUTABLE="$PWD/dist-private-portal-beta/LTM.app/Contents/MacOS/LTM" \
  python -m unittest discover -s distrikt/tests -p test_private_desktop_beta.py -v
```

Uden variablen bruger samme test kilde-entréen, også på Linux. Den tester
opstart, genstart med bevarede fiktive data, adskillelse fra Stable/Beta 10,
slået-fra opdatering/backupimport og eksisterende Portal-opsætning for en
lokal administrator. Forbindelsestjekket viser **ikke tilgængelig**, indtil
den særskilt beskyttede synkroniseringsdel er koblet til denne app. Det er
ikke bevis for Portal-login eller for en forbindelse til en HAOS-maskine.
