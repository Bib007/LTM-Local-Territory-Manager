# D66-R2 · IB og autorisation i syntetiske fixtures

## IB-sager og autoritative lister

Portal binder det lokale P-pollbevis `ib_submissions` til den vagtbeskyttede C65-sag samt eksakt event-ID, envelope- og payload-hash, oprindeligt claim-event, konto, forkynder, auth-revision, lån, kort, generation, handover og kort- og projektionsrevision. Desktop kontrollerer attesten under samme HMAC-bevis som det committede poll, finder den importerede claim før sagen og kontrollerer den frosne D-projektion og den eksplicitte kontobinding. Portals committede D-sekvens ved indsendelse binder dato og sletning til den IB-liste, som faktisk var gældende på det tidspunkt. Attesten gemmes med sagen i indbakken. En eventuel senere returnering ændrer ikke den oprindelige autorisation.

Desktop genvaliderer en adresseregistrering og committer den automatisk, hvis den eksakte adresse og revision stadig stemmer, og adressen er ledig i IB-kataloget. En lokal Desktop-administrator afgør noter, dato og sletning via case-ID, oprindeligt event-ID og payload-hash. Ved datoændring eller sletning kontrolleres eksakt IB-ID og revision på det oprindelige kort. Uoverensstemmelser giver en holdbar konflikt. Sletning efterlader en tombstone med ny IB-revision. Desktop beholder den oprindelige afgørelse og ID ved retry.

Det komplette `snapshot_version=1.0.0`-snapshot er et lokalt D-commitbevis knyttet til `ib.case.result` ved eksakt resultat-ID, envelope-hash og D-strømsekvens. Det har case-ID, kort, generation, handover, frossen kort- og projektionsrevision samt forrige og ny monoton IB-snapshotrevision. Desktop committer katalogændring, afgørelse og snapshot sammen. Portal anvender snapshot og afgørelse i samme indbakketransaktion på resultatets plads i den fælles D-strøm. Portal validerer komplette entries, versionskæden og den eksakte ændring af målposten, inklusive bevarelse af øvrige poster. A05 v1/v2-envelopes, eventtyper og skemaer bruges uændret.

Snapshotbeviset binder til den seneste D-frysning for kortet ved afgørelsen. En afgørelse efter returnering kan derfor opdatere listen under en nyere generation. Et opslag bruger stadig aktuel konto, eget aktivt lån, eksakt frossen binding og friskhedsbevis. En historisk afgørelse giver aldrig den tidligere låner adgang. Return, surrender og release følger D24. IB-kataloget og adresserne findes kun i den særskilt provisionerede Desktop-fixture. HMAC- og snapshotbeviserne er syntetiske. Der er fortsat ingen produktionsadapter, godkendt driftskapacitet, restorebevis eller IB-bagside.

## Autorisation og gruppeskift

Migration 023 gemmer den oprindelige autorisationsperiode på højst 60 sekunder. En verificeret udløbet projektion kan passere journalen og fremføre revisionsstanden, så en efterfølgende deaktivering kan committe. Enhver autorisation i den vagtbeskyttede synkroniseringsadapter kræver fortsat den eksakte revision og gyldighedsperiode. Genstart, retry og et nyt transportbevis forlænger ikke gyldigheden. Automatisk konvertering af eksisterende v2-fixtures er ikke en del af den eksplicitte fixtureprovisionering.

Gruppeprojektioner er fulde, versionerede erstatninger. De kan passere journalen både før og efter et autorisationsskift. Portal holder visninger tilbage, mens samme person står i to gældende gruppeprojektioner, eller når et aktivt medlems kontobinding og listen er uenige. Papirmedlemmer uden konto følger de verificerede gruppelister. Ved fjernelse først kan personen mangle midlertidigt i begge visninger. B09 begrænser fortsat felter og rolle, og B10 styrer kontoautorisation.

## Handoff til F33

- **Invitation.** F33 forbinder Desktop-administratorens etablering af konto og den stabile forkynderbinding med den godkendte engangsbootstrap i C13. OTP, credential, adgangsgivende mail og genbrug af invitation hører til det særskilte flow. [C13](C13-invitations.md)
- **Recovery.** F33 forbinder en eksplicit og eksakt Desktop-adminbeslutning med C14's revisionsbundne engangsgrant. Recovery-sessionen forbliver begrænset, og gammel credential og sessionscope skal spærres før nye passkeys. [C14](C14-account-recovery.md)
- **Reaktivering.** F33 skal føre en selvstændig nyere adminbeslutning ind i B10 og verificere, at gammel credential, lokalt deny, revocation og restorebeviser fortsat håndhæves. D66's indbyggede Desktop-snapshot kan ikke reaktivere en deaktiveret konto. [A05 §4](A05-contracts.md#4-autorisation-konti-og-felter-o01o02b02)
