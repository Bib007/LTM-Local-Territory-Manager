# LTM 1.15.2-beta.1

- Hvis en forbindelsesbackup ikke kan gendannes helt, rulles allerede opdaterede forbindelser tilbage ved en skrive- eller databasefejl.
- Gendannelse af en data-backup stopper, hvis et kort stadig kan være offentligt delt via Google Drive.
- Forhåndsvisning af en backup afviser flere aktive udlån af samme kort og aktive udlån på inaktive kort.
- Den automatiske sikkerhedskopi før dataimport eller Beta-nulstilling gemmes privat og først, når filen er skrevet færdig.
- Backupkontrollen afviser nu udlån med ugyldige datoer eller datoer i forkert rækkefølge samt aktive udlån til slettede forkyndere.

## English

- If a connection backup cannot be fully restored, existing connections are restored after a file write or database error.
- Data restore stops if a card might still be publicly shared through Google Drive.
- Backup preview rejects multiple active assignments of the same card and active assignments of inactive cards.
- The automatic safety backup before data import or Beta reset is private and is saved only after the file has been fully written.
- Backup validation now rejects assignments with invalid or out-of-order dates, and active assignments to deleted publishers.
