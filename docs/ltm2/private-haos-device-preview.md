# Lokal Portal-prøve i HAOS

Kandidaten opdaterer den eksisterende Portal-preview-app med samme slug.
Installationen og Home Assistant-visningen virker som før med
`private_device_login` slået fra og ingen udstillet port. Desktop Beta og
1.16 Stable er separate og bliver ikke opdateret af denne pakke.

For et isoleret forsøg med en fiktiv bruger skal en administrator levere
`plan.json`, `certificate.pem`, `key.pem` og `trusted-ca.pem` i den private
app-mappes `private-device`-undermappe. Mappen skal kunne læses og skrives
af appens bruger (UID 10001, mode 0700; nøglefil 0600). Brug kun et certifikat
for den aftalte, private Beta-adresse som testtelefonen kan validere.

Slå først appens loginvalg til, når en godkendt privat netværksvej ender på
appens TCP 8443 (browseren bruger HTTPS på sin egen Beta-adresse). Aktiver
ikke en WAN-port. Den faktiske klient-IP skal bevares gennem portmappingen.
Home Assistant Ingress er kun til preview, ikke en loginvej eller TLS-proxy
for Portal. Se [Supervisor-appens portindstillinger](https://contributors.home-assistant.io/apps/reference/configuration/#network).

Når den særskilte loginproces har startet, oprettes
`private-device/portal-device-login.json` med link og engangskode. Hent
filen i den private app-mappe, ikke gennem web-UI eller appens log.
Filen fjernes ved normalt stop; efter et unormalt stop må en forældet
fil kun fjernes, mens appen er stoppet. Forsøgsbruger og nøgle forsvinder
ved genstart. Denne kandidat giver ingen parring, dataoverførsel, virkelige
invitationer eller publiceret Beta 1.
