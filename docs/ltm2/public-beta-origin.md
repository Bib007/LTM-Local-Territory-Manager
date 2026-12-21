# Offentlig Portal-beta: fiktivt login på separat adresse

- Beta: `https://betaportal.localterritorymanager.com`.
- Normal Portal: `https://portal.localterritorymanager.com`. Denne ændres ikke.
- Betaen bruger en kortlivet, fiktiv invitation. Preview 0.1.4 tilføjer et
  fiktivt distrikt, TEST-001. Tag kortet, åbn kortvisningen og prøv
  S-12-forsiden. Der er ingen bagside, download eller Desktop-synkronisering.
  Rigtige konti, parring, IB og vedvarende data er ikke tilkoblet.

Den separate beta-proces skal have sin egen private TLS Unix-socket i en mappe,
som kun processen og den aftalte tunnelconnector kan læse. Der er ingen
lytteport på værtsmaskinen, og Home Assistant Ingress bruges ikke til login.
Startprocessen kræver særskilt tilvalg, verificeret TLS, og skriver invitationen
til en privat fil. Ved stop fjernes fil og socket. LAN-profilen er uændret.

Den senere Cloudflare Tunnel-rute skal kun matche beta-værtsnavnet og pege på
`unix+tls:`-socketen med navne- og CA-verifikation slået til. Der må ikke være
en catch-all til Portal. Se [Cloudflares protokolvalg](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/routing-to-tunnel/protocols/).
Cloudflare leverer browserkoden og er derfor en del af tillidsgrænsen her.
Browserens kryptering er ikke en garanti mod en kanttjeneste, der kan ændre
den kode. Brug derfor kun fiktive testdata i denne profil.

Denne ændring opretter ikke DNS, tunnel eller HAOS-port. Bekræft netvej,
betaens HTTPS-certifikat og den faktiske installationspakke før den åbnes.

## Klargøring i samme Home Assistant-app

Den separate pakkevariant `--public-tunnel` bruger samme appidentitet, men
indeholder en versions- og checksumfastlåst cloudflared. Indstillingen
`public_beta_login` er som standard slået fra og kan ikke bruges sammen
med LAN-login. Den genererer kun en regel for betaens værtsnavn; alle andre
værtsnavne får 404. Der åbnes ingen port i routeren eller i appens manifest.

Operatøren lægger tunnelens afgrænsede legitimationsfil i
`/config/public-beta/tunnel.json`. Brug app-brugeren som ejer, mode 0700
på mappen og 0600 på legitimationsfilen. Brug aldrig en legitimationsfil
fra normal Portal. Send den ikke i chat, og læg den ikke i kildepakken.
Appen genererer selv et separat syvdages certifikat til den lokale
socket. Det erstatter ikke Cloudflares offentlige HTTPS-certifikat og
skal ikke installeres på testenheder. Start kun med
testtunnelens egne legitimationsdata, når den faktiske DNS-rute, offentlig
HTTPS og ejerskab er verificeret. Link og fiktiv engangskode genereres i en
privat `run-*`-mappe og fjernes ved normalt stop.

En opdatering genstarter denne midlertidige prøve. Det tidligere link og
den tidligere adgangsnøgle virker ikke efter genstart, og tildelingen af
TEST-001 bliver nulstillet. Behold samme HAOS-app og samme webadresse; brug
det nye private startlink og den nye invitation, når opdateringen er startet.
