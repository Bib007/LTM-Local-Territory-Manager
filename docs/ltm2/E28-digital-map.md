# E28 · Digital kortvisning

Den eksplicit sammensatte, lokale testportal kan vælge
`mountPortalLogin(root,{ …, showMine:true, showMap:true })`.
Kortet åbnes fra en aktiv, egen tildeling efter WebAuthn. Anmodningen
`cards.detail` går kun via den eksisterende krypterede B62-kanal med den
eksakte C17-binding fra `cards.mine`. Portalens standardvisning er stadig
inaktiv; ingen serverruter, rettigheder eller funktioner for ledige kort ændres.

Det lokale SVG-kort viser den eksisterende geografiske afgrænsning. Det har
zoom, træk/panorering, rotation, nulstilling og tastaturbetjening. Ingen
tredjepart modtager koordinater eller identifikatorer, og adresse- eller
PDF-indhold vises eller gemmes ikke. Kortet og igangværende læsning ryddes
ved tilbage, logout, unmount eller pagehide, og forældede svar kan ikke
genoprette visningen. Ingen kortgeometri lagres i browseren.

Testscenariet bruger fiktive data og rigtig Chromium med lokal TLS, B62 og
WebAuthn. Det afprøver egne kort, tomt fremmed scope, stående og liggende
viewport, zoom/panorering/rotation og rydning. Det er ikke en fysisk
iOS-/Android-test, driftsaktivering eller E67's komplette kortoplevelse.
