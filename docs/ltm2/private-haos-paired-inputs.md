# Fiktiv parring til den samlede HAOS-betaprøve

Opsætningen er kun til en isoleret prøve. Brug ikke en eksisterende installation, en produktionsdatabase eller Beta10 som kilde. Pakkerne skal fortsat starte uden parring, når klargøringsfilerne ikke er installeret.

Byg ét nyt sæt klargøringsfiler med:

```sh
PYTHONPATH="$PWD:$PWD/distrikt/app" python3 -m scripts.prepare_haos_paired_fictional \
  --private-fictional-haos --output /absolut/testmappe/ltm-haos-fictional-par \
  --marker-origin https://marker.example.test
```

Til prøven med ét kort adresseret til én bruger, tilføj
`--targeted-first-card`. Det kræver nye fiktive filer på begge sider;
kombinér ikke målrettet og almindelig opsætning. På integrationskladden
vælges den isolerede Supervisor-prøve eksplicit med commit-emnet
`[supervisor-ci] paired-targeted ...`. En grøn workflow uden gennemført
installationsstep er ikke bevis for kortets tur.

Brug den faktiske **isolerede** markøradresse før en samlet prøve. Kommandoen opretter kun nye fiktive filer og sender ikke noget over nettet. En eksisterende outputmappe afvises. Gå ikke videre uden `READY-TO-STAGE.txt`.

| Kilde | Placering i den isolerede prøve |
| --- | --- |
| `desktop-data/` | Nye, navngivne undermapper i den fiktive Desktop-apps `/data`, privat ejet af dens runtime-bruger. |
| `portal-data/` | Kun `ltm2-private-home/paired-fictional-beta` i den fiktive Portal-apps `/data`, privat ejet af dens runtime-bruger. |
| `portal-config/` | Nye, navngivne undermapper i Portal-appens `/config`. Lad `public-beta` og adgangsnøglen fra den allerede kørende fiktive loginprøve være urørt. |
| `operator-only/` | Behold uden for begge apps. Brug rolle-kontrolsummerne til den isolerede markør og send første revisions-/kontrolsumpar med dens særskilte engangsnøgle. Anvend derefter den særskilte Desktop-rolle til at registrere første reservation som én versionsændring. Ingen kortdata i markøren. |

Overfør ikke hele outputmappen som en app-mappe. Bevar separate tilladelser, og overskriv ikke eksisterende filer. Ingen genklargøring oven på en afvist delskrivning. Denne klargøring indeholder ét fiktivt kort og én fast fiktiv bruger; den er ikke en konvertering af en virkelig menighed eller et bevis for godkendt IB-levering.

## Én samlet Supervisor-prøve

Det eksisterende private Supervisor-workflow har tilstanden `paired-full`.
Begge kandidater bygges fra samme commit og installeres som opdateringer
af de eksisterende app-ID’er, efter at begge historiske testapps er stoppet.
Prøven starter én separat fiktiv Desktop-profil og ét Portal-kort; den
genbruger den fiktive passkey fra den gamle Portal. Efter at kortet er
taget, genstarter Supervisor begge apps. Prøven tjekker kort, godkendt
IB-adresse og dato igen med samme passkey og afleverer kortet til Desktop.
Den kontrollerer også, at den gamle Beta10-profil og den fiktive
Stable-kontrolfil er uændrede.

Desktop kontrolleres via dens faktiske lokale HTTP-listener. Chromium
bruger Portals faktiske TLS-origin og en virtuel passkey via et lukket
stdio-relæ, uden at eksponere en port eller starte en offentlig tunnel.
Den isolerede Supervisor får en særskilt HTTPS-markør og en midlertidig
CA, som ikke hører til i en udgivelse. Kun revisionsnumre og
kontrolsummer går til markøren; kort og IB bliver mellem de to apps.
Det er en Supervisor-prøve, ikke en fysisk HAOS-test eller en udgivelse.
