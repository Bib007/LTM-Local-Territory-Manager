# H43: isoleret pakkeprøve for Portal

Kørslen **Portal container packaging (synthetic only)** bygger på GitHubs
native amd64- og arm64-runnere. Den pakker den eksisterende syntetiske
Portal-forside, ikke en Home Assistant-app, og hverken indhold eller image
sendes til et register. Python-basen er låst til et multiarkitektur-digest;
pakker hentes som wheels fra Portals fastlåste afhængigheder.

Konteksten hentes fra den testede commit, ikke fra bind mounts eller en
brugers arbejdskopi. Containeren kører uden root, eksternt netværk, integrerede
rettigheder, åbne porte eller vedvarende data. Kun `/tmp` er midlertidigt
skrivbar. Prøven kontrollerer loopback-`/health`, den fiktive forside,
fravær af Desktop-filer og at forsøgets adgangsnøgle-rute ikke er åbnet i
denne indpakning. Ved stop forsvinder data.

## Hvad prøven ikke godkender

- H43 er først fuldt afprøvet med den aftalte, vedvarende syntetiske
  lagring og genstart på de understøttede arkitekturer.
- H44 kræver sit eget HAOS-manifest og en test på en separat HAOS-installation.
  Den kommende Supervisor-konfiguration må ikke genbruge Distrikts datamappe,
  rettigheder eller netværk. Valider watchdog og den afgrænsede indgang til
  appen, før den kan præsenteres som installerbar. Brug [Home Assistants
  appkonfiguration](https://contributors.home-assistant.io/apps/reference/configuration/).
- H45 kræver verificeret Supervisor-opstart og backup/gendannelse med fiktive
  data. Denne pakke åbner ingen rigtig installation.
- Desktop-synkronisering, login på enheder, offentlig DNS/tunnel og
  udgivelse er ikke en del af denne prøve.

`ltm_portal/`, den eksisterende Distrikt-app og releasebyggerne ændres ikke.
