# Offentlig Portal-beta: fiktivt login på separat adresse

- Beta: `https://betaportal.localterritorymanager.com`.
- Normal Portal: `https://portal.localterritorymanager.com`. Denne ændres ikke.
- Betaen bruger en kortlivet, fiktiv invitation. Rigtige konti, parring, IB,
  distriktshændelser og vedvarende data er ikke tilkoblet.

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
