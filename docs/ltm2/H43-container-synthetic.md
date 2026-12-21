# H43: isoleret pakkeprøve for Portal

Kørslen **Portal container packaging (synthetic only)** bygger på GitHubs
native amd64- og arm64-runnere. Den pakker den eksisterende syntetiske
Portal-forside, ikke en Home Assistant-app, og hverken indhold eller image
sendes til et register. Python-basen er låst til et multiarkitektur-digest;
pakker hentes som wheels fra Portals fastlåste afhængigheder.

Konteksten hentes fra den testede commit, ikke fra bind mounts eller en
brugers arbejdskopi. Containeren kører uden root, eksternt netværk, integrerede
rettigheder eller åbne porte. Den første prøve bruger kun skrivbar
`/tmp`. En særskilt genstartsprøve opretter et tomt Docker-lager kun til
fiktive data, lukker og genskaber containeren og sammenligner en
kontrolsum af den tilfældige databaseidentitet og datasættets størrelser.
Prøven starter også en ren installation på et andet tomt Docker-lager,
som skal have sin egen identitet og bestå samme helbredstjek.
Prøven kontrollerer loopback-`/health`, den fiktive forside,
fravær af Desktop-filer og at forsøgets adgangsnøgle-rute ikke er åbnet i
denne indpakning. Det fiktive testlager fjernes efter kørslen.

## Hvad prøven ikke godkender

- H43 er først fuldt afprøvet med godkendt driftsindpakning
  og de krævede installationsprøver. Den fiktive container er én afgrænset prøve.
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
