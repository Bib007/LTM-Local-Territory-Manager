# E29 · Gennemgået og Aflever

Den eksplicit sammensatte, lokale Portal kan vælge
`mountPortalLogin(root,{ …, showMine:true, showActions:true })`.
E29 gælder egne aktive **digitale** tildelinger. Der er to adskilte knapper
med tydelig bekræftelse: Aflever kort (gennemgået afkrydset som standard,
kan fjernes) og Meld gennemgået og behold kort. Fysiske tildelinger bruger
ikke de digitale handlinger.

Portal bruger den krypterede B62-kanal med `loans.return` og
`loans.retain`. Den logiske retain-rute kalder den eksisterende
D22-transaktion med genvalidering før commit, uden ny HTTP-rute.
Begge handlinger bruger C17-bindingen og en tilfældig
idempotensnøgle. Handlingen afsendes kun efter klik på den specifikke
bekræftelse; ingen automatisk gentagelse eller offline-kø. En kvittering
kræver korrekt lån, cyklus-/udlånsrevision og resultatstype. Den skelner
mellem gemt i Portal og senere Desktop-synkronisering. En udeblevet
kvittering påstår ikke succes; listen skal hentes igen før en ny handling.
Efter bekræftet aflevering forsvinder adgang til kortet.

Fiktivt ende-til-ende-scenarie med HTTPS, WebAuthn og B62 afprøver
cancel, standardflueben, gennemgået/behold, aflevering og fysiske
tildelinger. Ingen ændringer af drift, rigtige tildelinger, dataopbevaring
eller sikkerhedsmodel. E67's fysiske tests og IB-bagside forbliver åbne.
