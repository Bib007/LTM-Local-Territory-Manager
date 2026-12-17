# D66-R1 · syntetisk synkronisering

## Implementeret under A05 v2

- C64- og C65-events sendes i samme P-strøm. Desktop gemmer eksakte envelopes i den fælles D23-indbakke og indekserer IB-sager efter case-ID i samme vagtbeskyttede commit. Portal genvaliderer IB-sagen mod journal, lånebinding og projektionsrevision før sit lokale pollbevis. En ACK beviser modtagelse af et sammenhængende præfiks. D24 kræver fortsat særskilte beviser for surrender og release.
- En logget ind lokal Desktop-administrator kan afvise et fritekstnotat med eksakt case-ID, oprindeligt event-ID og payload-hash, også efter returnering. Aktør, resultat og original reference følger samme Desktop-commit. Portal anvender afgørelsen under C65 og den fælles D-watermark. Vagtbeskyttede retries genbruger den oprindelige kvittering. Afgørelsen genåbner ingen låneadgang.
- Desktop udsender syntetiske, fulde gruppeprojektioner fra kortlagte lokale grupper og autorisationsprojektioner eller deaktivering fra en lokal administratorbeslutning for eksisterende, eksplicit kortlagte konti. Portal bruger B10 til revisionsskift og deaktivering. B09 begrænser gruppevisningen til den aktuelle egen-gruppe-funktion og de aftalte felter, inklusive papirmedlemmer uden konto. Ved uoverensstemmelse mellem medlemskab og kontoautorisation lukkes adgangen, indtil begge er afstemt. Migration 022 tilføjer lagring af den seneste gruppeprojektion. Eksisterende v2-fixtures på 021 kan læses med deres oprindelige vagt.

## Kontrakter til koordinatoren

Forslagene er forelagt i [PR #298](https://github.com/Bib007/LTM-Local-Territory-Manager/pull/298#issuecomment-7789080676).

**IB-opdatering.** A05 v1/v2 fryser kortprojektionen under den digitale generation. Et `ib.case.result` kan bekræfte en afgørelse, men bærer hverken en ny IB-revision eller autoritativt note- og datoindhold. C65 markerer en IB-liste, der kræver nyt indhold, som utilgængelig. En eksakt godkendt sletning kan alene skjule den tilsvarende projicerede IB-revision. Returnering og status følger fortsat deres egne adgangs- og commitkrav.

Forslaget er en versioneret D→P-hændelse med komplet IB-snapshot i den fælles D-strøm. Den skal binde eksakt kort, generation, handover, frossen kort- og projektionsrevision samt en monoton IB-revision. Desktop skal committe ændring, afgørelse og snapshot atomisk. Portal skal anvende snapshottet i D-strømrækkefølge efter afgørelsen og kun på den eksakte, stadig gyldige binding. Revocation og returnering tager fortsat forrang. En autoritativ tom liste og en utilgængelig liste skal fortsat kunne skelnes. Den syntetiske initialprojektion i denne ændring kan kun deklarere en tom IB-liste, når Desktop faktisk har et tomt lokalt katalog for kortet.

**Dato og sletning.** A05 bærer case-ID, IB-ID og forventet IB-revision, plus ny dato for en datoændring. Desktop kan gemme den eksakte anmodning, men hverken IB-ID eller et aktuelt lån beviser den oprindelige aktør og det historiske scope. Forslaget er en særskilt attestation i det lokale syntetiske P-commitbevis, bundet til event-ID/hash, konto/auth-revision, lån, kort, generation og projektionsrevision. Desktop skal krydstjekke attesten med sin claim- og projektionsjournal og kontrollere aktuel IB-revision samt en særskilt administratorbeslutning. Den syntetiske HMAC er alene fixturebevis. Dato- og sletteanmodninger bliver liggende uden IB-mutation eller afgørelse, indtil kontrakten er godkendt og implementeret.

Positiv adresseregistrering og notegodkendelse afventer den aftalte autoritative IB-opdatering og en stabil Desktop-binding for adresse og IB-indhold. Nyinvitation, recovery og eksplicit reaktivering er uden for den implementerede kontosynkronisering. Fixtures åbner ingen ny produktionsrute eller lytter. G02 og G41 forbliver lukkede.
