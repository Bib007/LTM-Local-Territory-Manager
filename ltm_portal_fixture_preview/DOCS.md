# LTM Portal Beta

LTM Portal er den mobile del af Local Territory Manager. Brug den sammen med **Distrikt Beta** på samme Home Assistant. Distrikt Beta åbnes på pc, mens Portal kan bruges i mobilens browser.

## Hvad kan du afprøve?

- Log ind med adgangsnøgle via en invitation til den parrede testkonto.
- Se, tag, gennemgå og aflever fiktive distriktskort. Brug forsiden og den godkendte bagside af S-12.
- Se grupper og menighedsstatistik, og send forslag eller fiktive IB-forslag, som distriktstjeneren kan behandle i Desktop.

## Kendt begrænsning i 2.0.0-beta.12

I Desktop: **Portal → Kopiér kortdiagnostik**. Rapporten indeholder ikke kortdata eller nøgler.

Efter bekræftet login kan **Mine distrikter** og **Ledige kort** stadig fejle på nogle eksisterende installationer. Behold din adgangsnøgle, og brug Desktop til kortarbejde imens. Opret ikke en ny invitation som løsning på denne fejl.

Offentlig adgang skal fortsat være klargjort særskilt. Behold de eksisterende Home Assistant-indstillinger i denne beta. Mobilkontrollerne E67, E68 og E69 afprøves på den fysiske telefon efter udgivelse.

## Hvad styres hvor?

- **Desktop → Portal:** Gem Portaladressen og test parringen. Vælg, hvor Portal kan åbnes, blandt allerede klargjorte adgangsveje. Administrér mailopsætning, invitationer og adgang her.
- **Home Assistant / installatør:** Opdatér eller genstart appsene her. Ved ny opsætning skal den sikre forbindelse og en eventuel offentlig betatunnel klargøres særskilt. Behold de gamle felter til parring, offentlig adgang og versionskontrol. De gamle mailfelter er en særskilt indstilling; se nedenfor.

## Før første brug

1. Behold de eksisterende Beta-apps. Opdatér **Distrikt Beta** og **LTM Portal Beta** på de aftalte betakanaler. Lad **Distrikt** (Stable) og normal Portal være urørt.
2. Klargør den separate **Beta 10-backup** før en Desktop-opgradering. Hvis Desktop stopper med en fejl om manglende backup, så stop og afinstallér ikke.
3. Når installatøren har klargjort den sikre forbindelse mellem appsene, skal du åbne **Distrikt Beta → Open Web UI** og aktivere LTM Portal under Indstillinger. Vælg **Portal → Forbind Desktop og Portal → Brug den parrede Portaladresse**, og test forbindelsen. Under **Hvor Portal kan åbnes** kan en administrator vælge mellem de adgangsveje, installationen er klargjort til. Brug din eksisterende adgangsnøgle efter opdatering.

### Kun ved ny parring

1. Åbn Portal via **Open Web UI** i Home Assistant over HTTPS. Hold siden med Portalens offentlige fingeraftryk åben. Hvis appsene allerede er parret, skal du beholde parringen.
2. Aktivér Portal i Desktop. Åbn **Portal** under Administration som administrator via Desktops beskyttede lokale adgang på `127.0.0.1`. Sammenlign fingeraftrykkene i de to apps. Gem de fire Desktop-nøgler og vælg **Medtag Portalens tre særskilte nøgler**. Gem også Portalens kontrollerede fingeraftryk til næste opstart. Kladden udløber efter en time.
3. Angiv Desktops offentlige fingeraftryk i Portal. Hvis en separat betatunnel er klargjort, kan du tillade, at Desktop senere tilbyder offentlig adgang. Tunnelens legitimationsoplysninger skal forblive i Portalens beskyttede lager.
4. Godkend i Portal og genstart Desktop inden for 90 sekunder. Test forbindelsen i Desktop. Ved udløb før parring skal du genstarte Portal og kontrollere fingeraftrykkene igen. Offentlig og privat browseradgang starter slukket.
5. Under **Hvor Portal kan åbnes** i Desktop vælger du **Hent adgangsstatus**. Vælg en klargjort adgangsvej, og kontrollér **Aktiv adgang** efter gemning. Hvis den offentlige adresse ikke kan vælges, skal installatøren først klargøre den særskilt. En bestået forbindelsestest betyder ikke, at offentlig adgang er aktiv. Behold de gamle HA-indstillinger i denne beta.

**Denne beta er kun til opdigtede personer, adresser og kort.** Brug ikke rigtige distrikts- eller IB-oplysninger. Portal erstatter ikke Stable eller den normale Portal.

### Midlertidig afbrydelse af Portal

Stop kun **LTM Portal Beta** under **Indstillinger → Apps** i Home Assistant, hvis
den digitale adgang skal afbrydes med det samme. Kontrollér, at appen står som
stoppet. Behold Desktop kørende. Brug **Daglig brug → Se de spærrede kort** i
Desktop, og hold de viste kort ude af papirudlån, indtil status er afstemt.
Et app-stop tilbagekalder ikke varigt adgangsnøgler og sletter ikke data.

En teknisk operatør kan fra Portal-appens lokale konsol bruge
`python -m portal.haos_setup review-emergency-stop --admin-key <lokal nøglefil> --account-id <konto-id> --revision <revision>`
til at kontrollere den lokale nøgle og den aktuelle administrator. Brug ikke en
offentlig browser eller en chat til nøglen. Kontrollen ændrer intet.

En teknisk operatør kan anmode om en vedvarende lokal afbrydelse med
`request-local-service-stop` og de samme argumenter plus
`--confirm-keep-paper-holds`. Den anmodning beder Beta-appen lukke og
forhindrer åbning efter genstart. Kontrollér altid appens faktiske status i
Home Assistant. Hvis den ikke er stoppet, så stop den dér. Lån, kort,
adgangsnøgler og de beskyttede data ændres ikke. Dette er ikke en permanent
tilbagekaldelse af konti eller en gendannelsesvej.

Efter en lokal afbrydelse kan en HA-administrator vælge
`review_after_local_stop: true` i Portal Beta og starte appen til
afstemning. Ingress viser, at Portal er lukket. Vælg **Kontrollér kontoversionerne nu** under **Portal** i Desktop.
Afstemning åbner ikke login, invitationer, kortlister eller tunnelen.
Den fjerner ikke spærringen, og kontakt alene betyder ikke, at data er afstemt.

En lokal operatør kan derefter forberede en lukket genåbning med
`prepare-closed-recovery`, samme lokale nøgle- og kontoparametre som ved
kontrollen ovenfor og `--confirm-browser-stays-closed`. Kommandoen gemmer
browseradgang som slået fra, også hvis den før var offentlig. Den fjerner
ikke det lokale stop og ændrer ikke konti, nøgler eller kort.

`inventory-closed-access` viser kun antal lokalt gemte åbne konti, nøgler der
ikke er markeret tilbagekaldt, og invitations- eller gruppeskiftsposter der
ikke er udløbet. Den bruger de samme lokale nøgle- og kontoparametre. Et tal
siger ikke, at en nøgle eller invitation kan bruges, eller at Portal er klar
til at åbne. Ingen navne, nøgler eller koder vises.

### Invitationer på mail

1. Åbn **Distrikt Beta → Open Web UI → Portal → Invitationsmail**. Vælg **Vis mailstatus** og derefter **Brug eksisterende mailopsætning**, hvis knappen vises. Kontrollér den nye status i Desktop; flytningen sender ingen mail. Når Desktop bekræfter, at det styrer invitationsmail uden de gamle HA-felter, er mailopsætningen flyttet. Betapakken fjerner ikke de gamle felter automatisk. Behold dem, hvis du vil kunne rulle tilbage til en version, som stadig bruger dem. Sæt mail på pause i Desktop, ikke via det gamle HA-felt. Hvis installationen ikke har en mailnøgle, skal en administrator åbne Desktop via den beskyttede lokale adgang på `127.0.0.1` for at gemme en ny Brevo-nøgle. Nøglen vises ikke igen, og gemning sender ingen mail. Brug en godkendt afsenderopsætning uden kliksporing eller omskrevne links.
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
