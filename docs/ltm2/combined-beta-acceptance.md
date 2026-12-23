# LTM 2.0.0 · Én samlet prøve med fiktive data

Dette er planen for én samlet operatørprøve, ikke en opdateringsbesked.
Prøven skal ikke gentage tidligere loginforsøg eller ændre 1.16 Stable.

## Hvad der er til rådighed, og hvad der ikke er

| Del | Verificeret | Mangler på den samlede kandidat |
| --- | --- | --- |
| Eksisterende Betaportal | 0.1.4 er tilgængelig på samme HAOS-app-repository. Testlogin og genlogin er tidligere bekræftet af ejeren på den separate beta-origin. I [pakkeskifteprøven](https://github.com/Bib007/LTM-Local-Territory-Manager/pull/459) bevarede 0.1.4 sin registrering og det fiktive testkort efter udskiftning af appfilerne. | Den kørende version skal aflæses ved prøven. Automatiseret pakkeskift er ikke Supervisor-opdatering. 0.1.4 har TEST-001 og S-12-forside, ikke parret aflevering, S-12-bagside eller IB. |
| Desktop/server | Papirudlån, mappe og genstart er afprøvet i den fiktive Store. [Efterkontrollen](https://github.com/Bib007/LTM-Local-Territory-Manager/actions/runs/50946026405) viste, at et reserveret kort ikke kan genbruges som papir, mens et almindeligt papirkort stadig virker. | Versionsløftet på det eksisterende Desktop Beta-spor og genstart/rollback på den faktiske Supervisor. Se [Isoleret opgraderingsprøve](private-haos-beta1-supervisor-check.md). Stable skal ikke flyttes, opdateres eller bruges til testen. |
| Bindeled mellem apps | I [isoleret Supervisor](https://github.com/Bib007/LTM-Local-Territory-Manager/actions/runs/51428754263) parrede de installerede prøveapps og bevarede parring, fiktiv invitation og virtuel adgangsnøgle efter genstart. Versionskontrollen prøvede et isoleret lager. | Den normale betaopsætning skal bruge den godkendte, særskilte dataversionstjeneste kun til revisionsnumre og kontrolsummer. Kort, personer, IB og adgangsnøgler bliver i HAOS. Afprøv det faktiske kortforløb før et punkt markeres bestået. |
| Mobil og adgang | Chromium/WebKit og afgrænsede fysiske loginprøver dækker forskellige ting. | Den samlede kandidat på iPhone/Safari, Android/Chrome og PC. Beskyttet IB og S-12-bagside kræver fortsat godkendt vej. |

## Klargøring før den fysiske prøve

- Opdatér **de to eksisterende beta-apps** på samme HAOS, og først når
  udgivelsen er godkendt og de korrekte versioner vises som **Opdatér**:
  [Desktop Beta](https://github.com/Bib007/LTM-Local-Territory-Manager#beta)
  (`9e5a50d1_distrikt_beta`, kandidat `2.0.0-beta.1`) og
  [Portal Beta](https://github.com/Bib007/LTM-Local-Territory-Manager#portal-haos-preview)
  (`a688c396_ltm_portal_fixture_preview`, kandidat `0.1.6`). Afinstallér
  ikke og tilføj ikke repository igen. Stemmer den tilbudte version eller
  identitet ikke med releasebeskeden, så stop og lad appen være.
  Desktop åbnes i en PC-browser, og Portal bruger
  `betaportal.localterritorymanager.com`. Normal Portal og 1.16 Stable
  forbliver urørte.
- Notér nøjagtig version, kildecommit og kontrolsum for begge pakker, plus
  Supervisor-version og arkitektur. En udgivet HAOS-pakke er ikke det samme
  som en installeret og genstartet pakke.
- Brug kun fiktive grupper, kort og personer. Gør klart, hvilken rolle
  der prøves: forkynder, gruppetjener/assistent, Desktop-administrator og
  lokal papirbruger uden Portalkonto. Medtag fiktive grupper uden data.
- Før Desktop Beta opdateres, verificér en selvstændig Beta-kopi og en
  afprøvet tilbagevej. En Supervisor-backup er ikke nok for Beta 10's
  ekskluderede data. Ingen kopiering mellem Beta og Stable.
- Genbrug en allerede registreret beta-adgangsnøgle til samme konto.
  Kun en ny konto skal bruge den personlige invitation ved første login.
  Hvis en normal opdatering beder om en ny nøgle til samme konto, notér
  det som afvigelse frem for at nulstille kontoen.

## Prøven, når den samlede kandidat er klar

1. **Start og lokal drift:** Åbn Desktop Beta fra PC, bekræft korrekt
   testversion, og udlevér et fiktivt papirkort med Portal slået fra.
   Lokal drift må ikke afhænge af en Portal-forbindelse.
2. **Mobil og kort:** Brug det eksisterende beta-startlink på iPhone og
   Android. Kontrollér det fiktive kort, tilbageknap, scroll, kortlås, zoom,
   rotation og S-12-forside med [E67-tjeklisten](E67-mobile-check.md).
   Google Maps må kun modtage distriktets midtpunkt efter bekræftelse.
3. **Parrede handlinger, kun når aktiveret i godkendt testkandidat:**
   Klargør ét fiktivt distrikt i Desktop til den valgte forkynder. Kontrollér
   at en anden konto ikke ser det. Modtag og åbn dit kort i Portal, meld
   gennemgået, og aflever. Se forskellen på gemt i Portal og bekræftet i
   Desktop. Genstart begge apps og kontrollér samme login og én kvittering.
   Forsøg ikke at frigive en uafklaret reservation manuelt.
4. **Rettigheder og IB, kun når godkendt til den konkrete prøve:**
   Vis egne sager, men ikke andre gruppers private data. Kontrollér,
   at S-12-bagsiden kun viser godkendte eksempeladresser og datoer på eget
   aktive kort og ryddes ved lukning. Test ikke rigtig mail eller IB-data.
5. **Afslutning:** Log ud. Notér pr. trin **bestået**, **fejlet**,
   **simuleret**, **ikke kørt** eller **blokeret**. Brug kun den verificerede
   Beta-tilbagevej, hvis en gendannelsesprøve er godkendt. Del ingen
   koder, invitationslinks, nøgler, adresser eller persondata i testnotatet.

Hvis kun Betaportal er klar, må rapporten kun beskrive Betaportalsporet.
Genkør ikke brugerprøven, bare fordi en isoleret CI-kørsel blev grøn.
