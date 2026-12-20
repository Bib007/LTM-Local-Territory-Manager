# LTM Portal til Home Assistant – test af installationen

Dette er ikke LTM 2.0.0 Beta 1. Appen er separat fra LTM Stable og LTM
Beta. Den viser Portalens forside i Home Assistant og opretter kun et
fiktivt lager i sin egen appmappe. Ingen passkeys, login, IB, parring
eller synkronisering. Indtast eller importér ikke rigtige data.

Tilføj dette Git-repository i Home Assistant App Store:
`https://github.com/Bib007/LTM-Local-Territory-Manager#portal-haos-preview`.
Installér **LTM Portal HAOS-test**, start den manuelt og vælg **Åbn webgrænseflade**.
Kontrollér, at forsiden åbner, og at den stadig åbner efter stop og start.
Installationen ændrer ikke din eksisterende LTM Beta eller Stable.
Versionspakken 0.1.0 er en prøve; den har ingen offentlig Portal-adresse.

Kilde: `0cd2f80fb12dd2cc433d2485da0966dce9ddbe08`. Runtime-filer og Dockerfile
er uændrede fra den eksisterende HAOS-statuspakke. På denne gren er
appens visningsnavn og beskrivelse gjort tydelige. Selve App Store-linket
er ikke endnu afprøvet på ejerens Home Assistant.
