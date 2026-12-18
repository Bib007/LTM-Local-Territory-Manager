# D21 · Fra lokal protokolprøve til brugerflade

`tests/integration/guarded_sync_witness.py` kan genbruges af en anden isoleret
kildeprøve uden at arve D21's unittest-klasse. Kildeprøven skal selv oprette
de fiktive datalagre, parre dem og etablere en faktisk Desktop-mTLS-forbindelse.
Brug kildekopien med projektroden, `distrikt/app` og `tests/integration` på
Python-stien. `CommittedSource.capture` bruger den parrede Desktop-forbindelse
og D20's committede journal, tjekker den eksakte D-strøm og begrænser beviset med
den eksisterende D19-frist. Det er et bevis fra det lokale testmiljø, ikke et
nyt login, en ekstra autorisation eller G41. Prøven er ikke pakket i Portal.

Montér endnu ikke D21 som en almindelig B62-handler. B62 ejer en
skrivertransaktion til autentificering og replay. D21 ejer selv låsen,
skrivertransaktionen og sidecar-beviset, som bl.a. dækker auth- og
journal-tabeller. En handler, der bare åbner D21 parallelt, deler ikke
commitgrænsen og kan låse eller invalidere det eksisterende bevis. En adskilt
login-database med kopierede kontodata ville heller ikke i sig selv bevise
aktuel autorisation i D21.

Før første samlede browserprøve skal den isolerede integration derfor have
en verificeret transaktionsgrænse for B62-session, replay og D21's guard.
Kontrollér derefter, at det samme aktuelle konto- og enhedsbevis og den korteste
oprindelige frist stadig gælder før både domænecommit og udlevering af det
krypterede svar. Test tilbagekaldelse, udløb, genstart og tabt kvittering fra
den virkelige browserindgang. Den lokale protokolprøve forbinder endnu ikke
browseren eller HAOS med Desktop.

Den interne, lukkede handlingsdel `SyntheticInbox._evaluate_guarded_action`
kan nu køres i den allerede verificerede D21-transaktion uden at forsøge at
åbne en ny skriver. En almindelig SQLite-skriver på samme database er ikke
tilstrækkelig. Funktionen kan ikke selv åbne en session, commite, opdatere
sidecar eller udlevere et svar. Kaldet i den eksisterende D21-dispatcher
bevarer alle disse trin og de oprindelige tidsgrænser. B62 er endnu ikke
koblet på den samme skriver og kan stadig ikke bruges til en parret
browserprøve.

Den private D21-skriver er trukket ud i `_guarded_domain_writer`. Den ejer
stadig sin egen SQLite-forbindelse, slotlås og pending-markør. Den giver kun
adgang til én på forhånd fastlagt D21-handling. Kaldet modtager ikke SQL
eller en ekstern transaktion. Resultatet kan først hentes, når de oprindelige
frister, commit, sidecar og slutkontrol er gennemført. En afbrudt handling
kan ikke genbruges eller committes ved at fange dens fejl inde i skriveren.
Det er et trin mod en fælles skriver, ikke en B62-forbindelse: den særskilte
budgettering, bootstrap, replay og WebAuthn skal stadig integreres.

Den almindelige B11/B62-skriver er lukket for en D21-markeret testdatabase.
Det gælder også allerede oprettede sessionstjenester og den særskilte
installation af B62-nøgler. Dette åbner ikke en alternativ skriver. En
senere prøve skal bevare D21's lås og commitbevis for alle varige ændringer,
herunder nøglemetadata, adgangsforsøg og gentagelsesjournal, samt beholde
de eksisterende særskilte commits for forsøg, der skal tælle ved afvisning.

### Samme forbindelse, adskilte commits

Den private `_owned_writer` holder én bestemt SQLite-forbindelse åben til den
fiktive B08-slot, så TEMP kan leve mellem transaktioner. Den fælles
`_guarded_transaction` accepterer kun den aktive ejer udstedt af selve
indbakken og bevarer slotlås, filidentitet, synkroniseringskontroller,
pending-markør og originale frister. En lukket, kopieret eller vilkårlig
forbindelse er ikke en ejer. Overfladen er intern Python, ikke en B62-handler.

En målrettet prøve viser, at B12's budgetpost kan committe separat, at B62's
nonce og domæne-replay kan committe sammen med en egentlig D21-tildeling, og
at afbrudt tildeling ruller både replay og tildeling tilbage uden at refundere
budgetposten. Den viser også, at B12's TEMP-frist overlever næste transaktion
på samme forbindelse, men ikke skrives i det varige lager. Prøven bruger
en betroet, fiktiv kontekst, ikke et browserlogin.

Almindelig B11/B62 er fortsat afskåret fra denne slot. B62's eksisterende
v1-gate åbnes ikke for v2. En browserkobling mangler fortsat fast ansvar for
nøgleprovisionering og -rotation, invitation og WebAuthn, samt budgettering
før browserautorisation, også når D-beviset ikke længere kan bruges. I
prøven bruges stadig den aktive, parrede D19-forbindelse til hver commit.

## Særskilt V2-codec til den fiktive browserprøve

Ejerens valg omfatter kun den private fiktive prøve. Et særskilt
`ltm-content-fixture-v2`-profilnavn, version og endepunkt er underskrevet i
beskeden. Koden vælger profilen eksplicit på både Python- og JavaScript-siden;
ingen forhandling, mærkning af allerede verificerede V1-beskeder eller
tilbagefald til V1. Den kontrollerer den uafhængige descriptor-pin og det eksakte
fiktive HTTPS-origin inkl. port. V1 og Desktop/Portal-peerformatet i A05
ændres ikke.

Codec-prøven udveksler to signeret-krypterede bootstrapbeskeder mellem
Node/Web Crypto og Python over en lokal testpipe. Den er ikke en HTTP-,
TLS-, passkey- eller Desktop-brugerprøve. Intet V2-endepunkt er monteret.
Det næste trin skal bruge adskilte friske nøgler, den samme ejede D21-skriver
og et aktuelt Desktop-bevis; ingen produktionsinitialisering eller aktivering.

Kanalprøven opretter nye, adskilte V2-nøgler med en aktuel Desktop-forbindelse
og committer kun de offentlige fingeraftryk i det bevogtede fiktive lager.
Genåbning bruger friske nøgler og tilbagekalder forrige generation i samme
commit. En lukket forbindelse eller et udløbet Desktop-bevis kan ikke udgive
en descriptor. Nøglerne bindes stadig ikke til en HTTP-rute i denne del.

Den interne V2-transport kan nu gennemføre de to krypterede bootstraptrin
mod den parrede fiktive database. Browserens anonyme session lever i samme
midlertidige skriver som dens binding; den sender ingen kort- eller
kontodata. Forsøgsregnskab committes separat, og svar med sessionscookie
frigives først efter bevogtet commit med den oprindelige beskedfrist.
V2-cookien har et særskilt værtsbundet navn. Bootstraptrinnet alene giver
hverken login eller kortadgang. Der er fortsat ingen monteret HTTP-rute.

Den interne kanal kan også indløse én fiktiv C13-invitation, registrere en
fiktiv adgangsnøgle, afslutte sessionen og verificere en ny signatur ved
genlogin under samme D21-lagringskontrol. Testlauncheren vælger en konkret,
allerede autoriseret forkynder i den parrede testdatabase. Dette er ikke
Desktop-administratorens invitation eller maillevering (F33). Prøven bruger
WebAuthn-verifikatoren med en testautentifikator i Python, ikke en browser.

Den samme parrede, krypterede protokolprøve trækker listen over ledige kort,
tager et fiktivt kort, genforsøger uden dobbelt udlevering, åbner det, melder
det gennemgået og afleverer det. Desktop importerer de tre journalhændelser
via den eksisterende bevogtede mTLS-synkronisering. Den bruger kun en
godkendt fiktiv forside og aktiverer ingen IB-ruter. Det er en integreret
Python-protokolprøve, endnu ikke en brugertest i browser eller HAOS.

En separat Chromium-CI-prøve kører den eksisterende loginflade med virtuel
passkey og sender derefter de fiktive kortkommandoer fra browseren. Alt
browser-HTTP opsnappes lokalt i testen; kun Desktop↔Portal-forbindelsen
bruger rigtig loopback-mTLS. Den dokumenterer ikke en kørende HAOS-rute,
ekstern adresse, fysisk telefon eller uafhængig gendannelseskontrol.

Den særskilte lokale testadapter kan modtage V2-protokolprøven gennem
ASGI via en direkte loopback-forbindelse med det nøjagtige HTTPS-origin.
Den normale Portal-app installerer ikke adapteren. Standard-V1-ruten,
fremmede peers og videresendte proxyoplysninger åbner den ikke. Den
lokale ASGI-prøve efterligner transportens TLS-flag og er ikke en påstand
om aktiv HTTPS-server eller fysisk adgang.

En ekstra CI-prøve kører samme Chromium-forløb mod en faktisk V2-
loopbackserver med et præcist fiktivt TLS-certifikat. Den uafhængige test-CA
lægges kun i en midlertidig Chromium-tillidsdatabase. HTTP opsnappes ikke i
denne prøve, og browseren accepterer ikke certifikatfejl. Normal Portal og
HAOS installerer fortsat ikke V2-testendepunktet.

## Fiktiv Desktop-godkendelse til invitation

Den afgrænsede F33-prøve anvender den eksisterende A05 V2-hændelse
`account.invite`. Kun en godkendt Desktop-administrator i det fiktive
testlager kan udstede den for en aktiv forkynder med den aktuelle
autorisationsrevision. Den indeholder en reference og en frist, aldrig
en kode. Portal gemmer og kvitterer først for den signerede hændelse.
Derefter kan den lokale testlauncher hente én engangskode i en separat
bevogtet commit, hvis autorisation og invitation stadig gælder. Gentaget
levering, genstart og udløb udsteder ikke en ny kode. Prøven sender ingen
mail og åbner ikke nogen almindelig Desktop- eller Portal-rute.

Den samlede lokale HTTPS-protokolprøve bruger også den Desktop-godkendte
kode: den registrerer og genbruger en fiktiv passkey og afleverer
udlevering, gennemgang og aflevering til Desktop. Denne variant kontrollerer
den rigtige ASGI-rute med en fiktiv forespørgsel, ikke en fysisk telefon.

## Fiktiv S-12-visning i testsporet

V2 kan nu udlevere den beskyttede S-12-forside. En særskilt intern
visningsprøve kan også hente syntetiske, godkendte IB-adresser og datoer
til bagsiden for eget aktive digitale kort. Efter aflevering afvises
den tidligere visning. V2 sender ingen rå IB-id'er, redigeringsreferencer
eller IB-PDF. Læseruten er slået fra som standard; ændringer, rigtige
IB-data og G02-godkendelse er ikke en del af denne prøve.

Chromium-prøven for denne variant bruger den Desktop-godkendte fiktive
invitation over ægte lokal HTTPS. Den åbner forsiden og bagsiden gennem
de faktiske Portal-knapper ved 390 px, skifter kun én side ad gangen og
kontrollerer, at de fiktive adresser ryddes, når kortet lukkes. Ingen
produktions-IB, handlinger til redigering eller fysisk telefon bruges.

Den faste, private V2-side monterer selv Portalens brugerflade fra
testlinket. Fingeraftrykket i linket kommer fra den lokale launcher og
udleveres ikke af browserens HTTP-endepunkt. Engangskoden findes kun hos
testoperatøren. Uden korrekt separat fingeraftryk forbliver siden lukket.
Chromium-prøven behøver derfor ikke længere at injicere loginopsætningen
i den rigtige HTTPS-prøve. HAOS-installation og fjernadgang er ikke slået til.
