# D21 · Fra lokal protokolprøve til brugerflade

`tests/integration/guarded_sync_witness.py` kan genbruges af en anden isoleret
kildeprøve uden at arve D21's unittest-klasse. Kildeprøven skal selv oprette
de fiktive datalagre, parre dem og etablere en faktisk Desktop-mTLS-forbindelse.
Brug kildekopien med projektroden, `distrikt/app` og `tests/integration` på
Python-stien. `CommittedSource.capture` bruger den parrede Desktop-forbindelse
og D20's committede journal, tjekker den eksakte D-strøm og begrænser beviset med
den eksisterende D19-frist. Det er et bevis fra det lokale testmiljø, ikke et
nyt login, en ekstra autorisation eller G41. Prøven er ikke pakket i Portal.

Montér endnu ikke D21 som en almindelig B62-handler. B62 ejer en
skrivertransaktion til autentificering og replay. D21 ejer selv låsen,
skrivertransaktionen og sidecar-beviset, som bl.a. dækker auth- og
journal-tabeller. En handler, der bare åbner D21 parallelt, deler ikke
commitgrænsen og kan låse eller invalidere det eksisterende bevis. En adskilt
login-database med kopierede kontodata ville heller ikke i sig selv bevise
aktuel autorisation i D21.

Før første samlede browserprøve skal den isolerede integration derfor have
en verificeret transaktionsgrænse for B62-session, replay og D21's guard.
Kontrollér derefter, at det samme aktuelle konto- og enhedsbevis og den korteste
oprindelige frist stadig gælder før både domænecommit og udlevering af det
krypterede svar. Test tilbagekaldelse, udløb, genstart og tabt kvittering fra
den virkelige browserindgang. Den lokale protokolprøve forbinder endnu ikke
browseren eller HAOS med Desktop.
