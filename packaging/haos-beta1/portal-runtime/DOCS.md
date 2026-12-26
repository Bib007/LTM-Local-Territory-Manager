# LTM Portal Beta

LTM Portal er den mobile del af Local Territory Manager. Brug den sammen med **Distrikt Beta** på samme Home Assistant. Distrikt Beta åbnes på pc, mens Portal kan bruges i mobilens browser.

## Hvad kan du afprøve?

- Log ind med adgangsnøgle via en invitation til den parrede testkonto.
- Se, tag, gennemgå og aflever fiktive distriktskort. Brug forsiden og den godkendte bagside af S-12.
- Se grupper og menighedsstatistik, og send forslag eller fiktive IB-forslag, som distriktstjeneren kan behandle i Desktop.

## Før første brug

1. Behold de eksisterende Beta-apps. Opdatér **Distrikt Beta** og **LTM Portal Beta** på de aftalte betakanaler. Lad **Distrikt** (Stable) og normal Portal være urørt.
2. Klargør den separate **Beta 10-backup** før en Desktop-opgradering. Hvis Desktop stopper med en fejl om manglende backup, så stop og afinstallér ikke.
3. Når installatøren har klargjort den sikre forbindelse mellem appsene, skal du åbne **Distrikt Beta → Open Web UI** og aktivere LTM Portal under Indstillinger. Vælg **Portal → Forbind Desktop og Portal → Brug den parrede Portaladresse**, og test forbindelsen. Under **Hvor Portal kan åbnes** kan en administrator vælge mellem de adgangsveje, installationen er klargjort til. Brug din eksisterende adgangsnøgle efter opdatering.

Førstegangsparring og godkendelse af en ny offentlig forbindelse er installationsopgaver. De almindelige Portal-indstillinger ændres i Desktop; kopiér ikke installationsnøgler eller tunneloplysninger til browseren.

**Denne beta er kun til opdigtede personer, adresser og kort.** Brug ikke rigtige distrikts- eller IB-oplysninger. Portal erstatter ikke Stable eller den normale Portal.

### Invitationer på mail

1. Åbn **Distrikt Beta → Open Web UI → Portal → Invitationsmail**. Vælg **Vis mailstatus**. Mailopsætningen kan flyttes fra en eksisterende installation uden at indtaste den gamle nøgle. Hvis installationen ikke har en mailnøgle, skal en administrator åbne Desktop via den beskyttede lokale adgang på `127.0.0.1` for at gemme en ny Brevo-nøgle. Nøglen vises ikke igen, og gemning sender ingen mail. Brug en godkendt afsenderopsætning uden kliksporing eller omskrevne links.
2. Under **Invitationer og adgang** vælges den godkendte modtager. Læs den viste mailadresse igennem, før du godkender afsendelsen. Brug kun adresser, du har lov til at teste med.
3. Modtageren åbner Portal fra knappen i mailen og bruger engangskoden fra mailen til at oprette en adgangsnøgle. **Mailtjenesten har modtaget** betyder ikke **leveret til indbakken**. Forsøg ikke automatisk igen ved et ukendt resultat.

Portal og Desktop beholder deres eksisterende adgangskontrol. Der sendes aldrig distriktskort eller IB-oplysninger med invitationen.

### Valgfri gennemgang af opsætning til flere kort

Åbn Desktop via **Open Web UI**, og brug gennemgangen under de klargjorte
Portal-kort. Kontrollér kortet, forkynderen, gruppen og det viste offentlige
fingeraftryk. En bekræftelse i Desktop sendes til den allerede parrede Portal
som en særskilt, skrivebeskyttet gennemgang. Der er ikke noget JSON-felt at
udfylde i Home Assistant. Gennemgangen udgiver ikke kort, ændrer ikke
brugeradgang og spærrer ikke papirkort.
