# H46 · Privat HTTPS-prøve før adgang fra telefon

Denne tjekliste er til en senere, særskilt godkendt prøve med fiktive data.
Den er ikke en vejledning til at åbne produktionsadgang. Den eksisterende
Home Assistant-appbutikadresse er ikke adressen, som browseren bruger til
adgangsnøgler. Beta og Stable må ikke dele adgangsnøgler eller browser-origin.

## Før prøven

- Notér den præcise kandidatcommit, det godkendte Beta-værtsnavn og RP ID
  (det navn adgangsnøglen er bundet til). Brug den samme godkendte HTTPS-origin
  gennem invitation, registrering og genlogin. Brug hverken HA Ingress,
  en midlertidig tunneladresse eller Stable som erstatning.
- Hvis Cloudflare Tunnel vælges til testen, adskil browserens certifikat fra
  certifikatet mellem connectoren og Portal. Vælg en udgående forbindelse
  uden indgående hjemmeport, og tillad connectoren adgang til Portalens
  browserlytter alene, ikke HA, Desktop, database eller sync-lytter.
- Lad connectoren verificere originens navn og certifikatkæde:
  `originServerName` matcher det forventede navn på origin-certifikatet;
  en privat CA angives som `caPool`, og `noTLSVerify` forbliver slået fra.
  Zonens Full (strict) er ikke bevis for disse indstillinger eller for ekstra
  indholdskryptering. Se [Cloudflares indstillinger for origin](https://developers.cloudflare.com/tunnel/reference/origin-parameters/).
- Sæt cache-bypass for hele det fiktive Beta-værtsnavn, og verificér at ingen
  senere regel genaktiverer cache. Bevar `Cache-Control: no-store` på
  beskyttede svar. Registrér kun udfald og statuskoder; kopier ikke URL'er
  med engangskoder, cookies, invitationer eller nøglemateriale til testloggen.
  Se [Cloudflares cache-regler](https://developers.cloudflare.com/cache/how-to/cache-rules/create-dashboard/)
  og [reglernes prioritet](https://developers.cloudflare.com/cache/how-to/cache-rules/order/).

## Hvad prøverne faktisk kan godkende

| Prøve | Forventet resultat |
| --- | --- |
| [Lokal certifikatkontrol](private-first-test-gates.md) | Matchende navn og kæde består på loopback; forkert navn, udløb eller ukendt CA stopper prøven. Det beviser ikke, at en telefon stoler på certifikatet. |
| Safari på iPhone og Chrome på Android og computer | Korrekt Beta-origin åbner uden advarsel. En ny fiktiv adgangsnøgle registreres dér og virker efter logout. Log OS, browser og kandidatcommit. |
| Certifikatfornyelse på samme Beta-origin | Et nyt gyldigt certifikat accepteres. Den eksisterende fiktive adgangsnøgle virker stadig. Forkert certifikat afvises uden manuel undtagelse; afprøv kun fejl i den isolerede prøve. |
| Afgrænsning fra den godkendte private testklient | Kun den tilsigtede Portal kan åbnes. Beskyttede svar caches ikke, og HA, Desktop og sync er ikke tilgængelige via samme vej. |

Den lokale gennemgang af certifikatfornyelse bruger et udløbet testcertifikat
og derefter et nyt certifikat og en ny servernøgle fra samme fiktive CA.
Loopback-prøven beholder samme Beta-origin og RP ID. Den erstatter ikke
testen af en eksisterende adgangsnøgle på en fysisk enhed.

Skriv særskilt, hvad der er bestået lokalt, i browseremulering og på fysiske
enheder. Godkend først telefonadgang, når den relevante fysiske prøve er
gennemført. Den særskilte proxy- og indholdsprøve hører til H47.
