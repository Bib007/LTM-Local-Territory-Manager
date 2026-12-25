# LTM Portal Beta

LTM Portal er den mobile del af Local Territory Manager. Brug den sammen med **Distrikt Beta** på samme Home Assistant. Distrikt Beta åbnes på pc, mens Portal kan bruges i mobilens browser.

## Hvad kan du afprøve?

- Log ind med adgangsnøgle via en invitation til den parrede testkonto.
- Se, tag, gennemgå og aflever fiktive distriktskort. Brug forsiden og den godkendte bagside af S-12.
- Se grupper og menighedsstatistik, og send forslag eller fiktive IB-forslag, som distriktstjeneren kan behandle i Desktop.

## Før første brug

1. Behold de eksisterende Beta-apps. Opdatér **Distrikt Beta** og **LTM Portal Beta** på de aftalte betakanaler. Lad **Distrikt** (Stable) og normal Portal være urørt.
2. Klargør den separate **Beta 10-backup** før en Desktop-opgradering. Hvis Desktop stopper med en fejl om manglende backup, så stop og afinstallér ikke.
3. Aktivér parring og login, når begge beta-apps er klargjort til samme test. Login er slået fra som udgangspunkt. I den parrede testinstallation bruges [Betaportal](https://betaportal.localterritorymanager.com). Brug den eksisterende parrede adgangsnøgle efter en opdatering, hvis den allerede er oprettet.

**Denne beta er kun til opdigtede personer, adresser og kort.** Brug ikke rigtige distrikts- eller IB-oplysninger. Portal erstatter ikke Stable eller den normale Portal.

### Invitationer på mail i Beta 4

1. Under Home Assistant → Distrikt Beta → Konfiguration indstiller operatøren `beta_invitation_mail` til sand, angiver den godkendte testmailadresse i `beta_invitation_mailboxes` og gemmer nøglen under `beta_invitation_brevo_key`. Genstart Distrikt Beta. Som standard er funktionen slået fra. Brug en godkendt afsenderopsætning for `noreply@auth.localterritorymanager.com` uden kliksporing eller omskrivning af links.
2. Åbn Desktop → Indstillinger → LTM Portal → Invitationer. Vælg en ny opdigtet forkynder i en testgruppe (begge navne starter med `TEST-`), kontrollér valget, vælg den godkendte testmailadresse og tryk **Send invitation på mail**.
3. Aktivér Portal-adgangen og giv engangskoden separat. Modtageren trykker **Åbn LTM Portal** i mailen, indtaster koden og opretter sin adgangsnøgle. Mailen indeholder ikke koden. **Mailtjenesten har modtaget** betyder ikke **leveret til indbakken**. Send ikke automatisk igen ved ukendt resultat. Beta 4 sender stadig den første mail til en ny, opdigtet konto. Genudstedelse til en eksisterende konto kræver et separat, godkendt forløb.

Brug kun adresser, som operatøren har fået lov at teste med. Den godkendte mailudbyder behandler testmailens adresse og startlink, men får ikke engangskoden, forkyndernavnet, gruppen eller distriktsdata. Dette er ikke C63's separate engangskodepilot.
