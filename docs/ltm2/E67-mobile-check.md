# E67 · Mobilprøve med fiktive distrikter

Brug først tjeklisten, når en samlet, isoleret kandidat er klar. Den lokale
loopback-prøve og den private HAOS-statuspakke er ikke denne kandidat.
Brug aldrig eksisterende menighedsdata, rigtig mail eller offentlig adgang.
Notér commit, HAOS-version, telefonmodel, system, browser og udfald.
Start på computer; gentag derefter med Safari på iPhone og Chrome på Android.
Brug en ny testkonto og kun opdigtede oplysninger til hver kørsel.

## 1. Installation og adgang (før kortprøven)

- [ ] Start den godkendte, private prøve på HAOS. Kontrollér build, opstart, sundhedsstatus og genstart på den fysiske enhed. Kontrollér, at almindelig LTM stadig kan køre med Portal slået fra.
- [ ] Som lokal Desktop-administrator: sæt den lokale Portalopsætning på pause. Kort og den gemte Portal-adresse skal bevares, og et tidligere forbindelsestjek må ikke længere gælde. Genaktivér opsætningen og kør et nyt tjek. Dette er ikke prøven af nødstop for et parret system.
- [ ] Kontrollér godkendt HTTPS på begge telefoner uden certifikatadvarsler. Bekræft, at forsøget ikke bruger rigtig mail eller en offentlig adresse.
- [ ] Opret en adgangsnøgle med den fiktive invitation, log ud og log ind igen. Kontrollér, at en almindelig forkynder, en gruppeassistent og en administrator kun kan åbne deres egne testfunktioner.

## 2. Kort og IB

- [ ] Log ind. Hent ledige kort. Tjek område, seneste gennemgang og antal besøg. Ingen adresser eller IB må være synlige.
- [ ] Annuller udlevering og kontrollér, at kortet er ledigt. Bekræft derefter én gang. Kontrollér, at kortet kun står én gang under Mine distrikter.
- [ ] Åbn kortet. Træk og zoom med to fingre, og kontrollér zoomadvarslen. Lås kortet og rul siden. Lås op og nulstil.
- [ ] Skift til stor visning. Drej telefonen. Banneret skal forsvinde i liggende visning. Luk stor visning og kontrollér, at kortet beholder placering og zoom.
- [ ] Annuller Google Maps. Intet vindue må åbne. Ved bekræftelse må kun midtpunktet af distriktets geografiske afgrænsning følge med, også efter panorering. Punktet kan ligge uden for et uregelmæssigt distrikt.
- [ ] Skift mellem fiktiv S-12-forside og bagside. Én side vises ad gangen. Kun godkendte eksempeladresser og datoer må stå på bagsiden af eget aktive digitale kort. Kontrollér, at der ikke er en downloadknap, fritekstnoter eller adresser fra andre kort. Adgang til rigtige IB-oplysninger kræver stadig G02 og en godkendt leveringsvej.
- [ ] Hvis syntetisk IB er aktiveret, åbn egne godkendte adresser. Stor kortvisning, tilbage og logout skal rydde listen. Kontrollér også browserens tilbageknap efter logout.
- [ ] Afbryd forbindelsen under hentning. Ingen tidligere kort eller adresser må blive vist på en ny tildeling.

## 3. Aflevering, rettigheder og gendannelse

- [ ] Meld gennemgået, behold først kortet, og aflever det derefter. Afslut med telefonens tilbagefunktion. Visningen må ikke genåbne det afleverede kort eller tidligere IB-oplysninger.
- [ ] Send et fiktivt forslag som gruppeassistent. Kontrollér forskellen mellem gemt i Portal, modtaget i Desktop og endeligt behandlet. Se, at man ikke kan vælge en anden gruppe i formularen. Test kun faktisk levering, hvis den er koblet på kandidaten.
- [ ] Når den godkendte testbackup er klar, gendan på den isolerede HAOS-prøve. Tjek, at tilbagekaldt adgang ikke genåbnes, at tildelinger ikke dubleres, og at uafklarede data forbliver blokeret. Lokal krypteret gendannelse i hukommelsen tæller ikke som bestået.
- [ ] Notér, hvad der kunne afprøves fysisk, hvad der kun var simuleret, og hvad der ikke var tilgængeligt. Send fejlnoter uden adgangskoder, invitationer eller adresser.

Den automatiske Chromium-prøve i test_portal_passkeys.py bruger den tilvalgte renderS12Front fra s12-front.mjs sammen med showMine, showMap og showAvailable. Den almindelige installation aktiverer ikke denne prøve. Linket til Google Maps opsnappes lokalt under automatiseret test.
