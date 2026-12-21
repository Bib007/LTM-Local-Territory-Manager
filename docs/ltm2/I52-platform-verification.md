# I52 · Platforme og mobil

## Senest registrerede udviklingsgrundlag

`770ac1f85652c26bf6c94104df5c98de6f480de4` (21. december 2026).
Det er et udviklingscommit, ikke en samlet HAOS-installationskandidat.
PR-kørslerne nedenfor testede `e7233356e62dfadee16a597d538d5abd1e2f790e`;
den flettede commit har samme Git-træ, og efterkontrollen kørte på selve
flettecommittet.

| Miljø | Hvad er verificeret? | Hvad mangler på én samlet kandidat? |
| --- | --- | --- |
| Desktop-isolation | [Linux CI](https://github.com/Bib007/LTM-Local-Territory-Manager/actions/runs/50755689414/job/156622627625): eksisterende Desktop-tests og pakkernes adskillelse fra Portal. | Windows og macOS: registrér test af de relevante native udviklingsbuilds, versioner og arkitekturer; Linux-kørslen tæller ikke. Ingen installation på ejerens Mac. |
| Portal i computerbrowser | [Chromium CI](https://github.com/Bib007/LTM-Local-Territory-Manager/actions/runs/50753505495/job/156615604385): virtuel passkey og fiktiv aflevering, herunder gendannelse efter manglende kvittering. | Afprøv samme kandidat i det godkendte testmiljø, hvor Desktop og Portal faktisk er koblet sammen. |
| Docker og HAOS-pakker | Fiktive [Docker-pakker](https://github.com/Bib007/LTM-Local-Territory-Manager/actions/runs/50753505400) og [private HAOS-byg](https://github.com/Bib007/LTM-Local-Territory-Manager/actions/runs/50753505417) bestod på amd64 og arm64. | Supervisor: faktisk installation eller opdatering, genstart og gendannelse med kandidatens egne data; bekræft at begge apps kan arbejde sammen. Genskab ikke den tidligere statusprøve alene for at få endnu et grønt resultat. |
| iOS Safari | Ejeren har allerede bekræftet den separate A61-prototype på iPhone. Se [tidligere beviser](private-first-test-gates.md). | Gennemfør det fulde C15-forløb på kandidaten med fysisk iPhone. A61 skal ikke gentages. |
| Android Chrome | Ingen fysisk godkendelse dokumenteret på dette grundlag. | Gennemfør samme C15-forløb på fysisk Android; Chromium med lille viewport er ikke det samme. |

## Når den samlede kandidat er klar

1. Skriv én kandidat-SHA i prøverapporten. Brug det godkendte, private
   fiktive miljø og dets særskilte Portal-HTTPS-adresse. En statusvisning i
   Home Assistant Ingress er ikke et Portal-login.
2. Saml telefonprøverne med [E67-mobiltjeklisten](E67-mobile-check.md).
   Kør [C15's mobilforløb](C15-limited-otp.md#mobile-verification-record)
   på begge platforme: invitation, forkert kode, foranstillede nuller,
   gensendelse, udløb, genbrug af tidligere kode, gendannelsestilstand,
   ny passkey med brugerverifikation, nyt login og bortfald af gammel
   adgang efter nulstilling. Hvis godkendt kodelevering mangler, noteres
   det som blokeret; brug ikke rigtig mail og åbn ikke for offentlig adgang.
3. Notér pr. række: kandidat-SHA, dato, mål, arkitektur, OS-/browser- eller
   Supervisor-version, samt **bestået**, **fejlet**, **simuleret**, **ikke kørt**
   eller **blokeret**. Link til CI eller skriv en kort fejlbeskrivelse uden
   personoplysninger, koder eller adresser. Vent med at bede ejeren teste,
   til de uafhængige kontroller er gennemført.

I52 er åben, indtil de faktiske platformskørsler er dokumenteret på
kandidaten. Der er ikke givet godkendelse til drift eller udgivelse.
