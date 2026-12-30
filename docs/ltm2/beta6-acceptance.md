# LTM Beta 6 · Det sidste samlede tjek

Kandidat: **Desktop 2.0.0-beta.6** og **Portal 0.1.11** på de to eksisterende
HAOS-betakanaler. Versionerne er ikke i sig selv bevis på en udgivelse eller
installation. Brug kun et isoleret Home Assistant med fiktive kort, grupper,
mail og adgangsnøgler. Der installeres ikke på en deltagers HAOS på deres
vegne. Stable 1.16 er ikke en del af testen.

## Før den fysiske prøve

- Gem de to eksakte kandidatidentiteter (kildecommit og pakkekontrolsum) i
  testnotatet. Genstart begge apps; tjek at samme fiktive parring, konto,
  eksisterende lån og papirhistorik bevares. Skeln mellem installeret
  automatiseret test og den fysiske mobilprøve.
- Opsæt et fiktivt aktivt kort med et allerede registreret IB-emne, et ledigt
  kort og en anden gruppe uden adgang til det aktive kort. Behold den
  eksisterende fiktive nøgle i opgraderingsprøven. Til de to fysiske mobiler
  kan der bruges én oprettet testkonto pr. platform; nulstil ikke den gamle
  testkonto for at flytte en passkey mellem platforme. Prøv ikke med
  rigtige IB-oplysninger eller en rigtig
  ekstern modtager. Godkend den beskyttede leveringsvej separat.
- Kør den samlede prøve én gang, når kandidaten er klar. Notér **bestået**,
  **afvigelse** eller **ikke kørt** pr. enhed og forløb. En viewport i
  Chromium eller WebKit må ikke markeres som iPhone eller Android.

## Én rejse på iPhone/Safari, Android/Chrome og PC

1. **Kort og demo (E67 og design):** Åbn Mine distrikter, Ledige kort og Min
   konto. Sammenlign det lyse layout med den godkendte demo på mobil og PC.
   Åbn eget kort, prøv lås, zoom, rotation, stor visning og Tilbage. Afvis
   først Google Maps, og kontrollér derefter at bekræftelse kun videregiver
   fiktivt midtpunkt. Se [E67-mobilprøven](E67-mobile-check.md) for betjening.
2. **IB (E68):** Registrér en fiktiv adresse og et separat fritekstforslag.
   Skift en dato uden at overskrive den tidligere registrering. Kontrollér
   status efter nyt login, afvisning og sletning. Ingen dubletter eller
   oplysninger fra andre kort. Skift mellem de to S-12-sider kun i den
   godkendte prøve med fiktive data.
3. **Gruppe og statistik (E69):** Skift mellem egen gruppe og Statistik.
   Kontrollér papir/digital, status, alder, frist og søgning. Kontrollér
   månedstal, dækningsgrad og gennemløbstid fra kendte eksempeldata samt
   tom visning. En kladde skal overleve faneskift; send den højst én gang.
   Ingen valg eller data fra en anden gruppe må dukke op.
4. **Gennemgang og aflevering:** Åbn handlingen fra kortet, og annullér.
   Kortet skal fortsat være udleveret. Aflever derefter det aftalte
   fiktive kort, genstart, bekræft samme adgangsnøgle og præcis én
   Desktop-kvittering. Behold et andet kort til den anden telefon, så
   begge enheder kan prøve flowet uden at genbruge en afsluttet udlevering.

## To adskilte oprindelige krav

- **Gammelt aktivt lån:** Den fiktive opgraderingsprøve har vist et bevaret
  Beta4-lån. Det er ikke bevis for projektejerens konkrete lån. Tjek
  brugerens eget lån kun efter særskilt aftale eller ved hans egen
  bekræftelse; del ikke kortnummer, adresser eller adgangsnøgle.
- **Portalindstillinger i Desktop:** Test frisk start, genstart uden de
  midlertidige indstillinger, portaltilstande og papirbrug med Portal
  stoppet. Dokumentér uafhængig første godkendelse og betingelser for
  offentlig adgang separat. Ingen offentlig lytter må åbne ved førstegangsparring.

Først når alle oprindelige punkter til og med F71 er verificeret på den
samlede kandidat, kan de flyttes til Færdig og Beta 6 udgives.
