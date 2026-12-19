# Første private LTM 2.0.0-prøve: hvad der mangler

Dette er ikke en installationsgodkendelse. Brug kun et nyt testmiljø og
fiktive data. Ændr ikke en eksisterende HAOS-installation, dens DNS,
certifikater eller backups.

| Del | Kan prøves nu | Resterende kontrol |
| --- | --- | --- |
| Computer | Lokal HTTPS, Desktop-invitation, passkey, S-12 og tre kortændringer til Desktop. | En rigtig operatørs oplevelse og forhold uden for Chromium. |
| HAOS-status | Den separate lokale Supervisor-app har kun fiktivt lager, forside og sundhedsstatus. | Supervisor skal finde og bygge appen; Ingress skal åbne siden; lageret skal overleve genstart. |
| HAOS Portal-login | Ikke en del af statusappen. | Beslut særskilt intern HTTPS-adresse og tillid på testenheder; test derefter Portal-login og synkronisering på det samlede miljø. |
| iPhone og Android | Ingen fysisk passkey- eller telefonprøve er godkendt endnu. | Brug samme eksakte kandidat, kontrollér enhedens certifikattillid og følg [mobil-tjeklisten](E67-mobile-check.md). |

## Vælg et isoleret Supervisor-miljø før telefonadgang

Den mindst indgribende vej til første **statusprøve** er en ny disponibel
HAOS-VM uden eksisterende HA-data. [Home Assistant OS understøtter VM-installation](https://www.home-assistant.io/installation/alternative/).
En [officiel Supervisor-devcontainer](https://contributors.home-assistant.io/os/supervisor/development/)
kan bruges i et særskilt udviklingsmiljø til at kontrollere lokal app, build
og Ingress, men den dokumenteres ikke som fysisk HAOS. Brug ikke
udviklingscontaineren mod en eksisterende installation. Til en statusprøve
er ingen ekstern Portal-adresse, Cloudflare-ændring eller telefon nødvendig.

Ved den første godkendte **loginprøve** skal den separate Portal-adresse
kun kunne nås fra de valgte testenheder. Den skal have sit eget HTTPS-
certifikat og passkey-domæne. [Home Assistant Ingress](https://contributors.home-assistant.io/apps/guides/ingress/)
er en proxy under Home Assistants login og kan ikke genbruges som LTM's
separate testdomæne. Et lokalt testnet er førstevalg. En
[privat Cloudflare-rute](https://developers.cloudflare.com/cloudflare-one/networks/connectors/cloudflare-tunnel/private-net/cloudflared/connect-private-hostname/)
er kun en senere mulighed, hvis fjernadgang faktisk er nødvendig. Hverken
klienttilmelding, ruter, offentlig adgang eller certifikattillid ændres
som del af statusprøven.

Når Supervisor-prøven køres, notér: kildecommit, arkivets SHA-256,
virtualisering/fysisk hardware, Supervisor-version, ingen eksisterende
data, build, forside, sundhedsstatus, to genstarter og om samme fiktive
installation blev bevaret. Slet kun det disponible testmiljø bagefter.
