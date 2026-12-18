# E67 · Mobilprøve med fiktive distrikter

Brug en isoleret testinstallation med egen testkonto, ét aktivt distrikt og et ledigt kort. Test både på iPhone med Safari og på Android med Chrome. Angiv dato, commit, enhed, system, browser og resultat for hvert punkt. Undlad personoplysninger i fejlrapporter.

- [ ] Log ind. Hent ledige kort. Tjek område, seneste gennemgang og antal besøg. Ingen adresser eller IB må være synlige.
- [ ] Annuller udlevering og kontrollér, at kortet er ledigt. Bekræft derefter én gang. Kontrollér, at kortet kun står én gang under Mine distrikter.
- [ ] Åbn kortet. Træk og zoom med to fingre, og kontrollér zoomadvarslen. Lås kortet og rul siden. Lås op og nulstil.
- [ ] Skift til stor visning. Drej telefonen. Banneret skal forsvinde i liggende visning. Luk stor visning og kontrollér, at kortet beholder placering og zoom.
- [ ] Annuller Google Maps. Intet vindue må åbne. Ved bekræftelse må kun midtpunktet af distriktets geografiske afgrænsning følge med, også efter panorering. Punktet kan ligge uden for et uregelmæssigt distrikt.
- [ ] Vis og skjul den godkendte S-12-forside. Kontrollér at det er det rigtige kort. Bagsiden er fortsat afgrænset af G02 og en godkendt leveringsvej.
- [ ] Hvis syntetisk IB er aktiveret, åbn egne godkendte adresser. Stor kortvisning, tilbage og logout skal rydde listen. Kontrollér også browserens tilbageknap efter logout.
- [ ] Afbryd forbindelsen under hentning. Ingen tidligere kort eller adresser må blive vist på en ny tildeling.

Den automatiske Chromium-prøve i test_portal_passkeys.py bruger den tilvalgte renderS12Front fra s12-front.mjs sammen med showMine, showMap og showAvailable. Den almindelige installation aktiverer ikke denne prøve. Linket til Google Maps opsnappes lokalt under automatiseret test.
