# LTM 2.0.0: HAOS-beta, status til review

Kladde [#468](https://github.com/Bib007/LTM-Local-Territory-Manager/pull/468).
Ingen udgivelse eller ændring på ejerens Home Assistant, eksisterende
Betaportal, 1.16 Stable, DNS eller live-synkronisering.

## Verificeret

- [GitHub CI](https://github.com/Bib007/LTM-Local-Territory-Manager/actions/runs/51222042029),
  PR-head `c5ead9326a4ba0c96000420b607e1201f31a643e`: I en isoleret
  Supervisor blev Portal opdateret fra 0.1.4 til 0.1.6 og Desktop fra
  1.16.0-beta.10 til 2.0.0-beta.1. Desktop startede først efter verificeret
  gendannelse af en fiktiv kopi; den eksisterende loginfil blev bevaret.
  Uden gendannelsesbevis blev opstart afvist uden at ændre det gamle
  profilindhold.
- De installerede apps etablerede autentificeret kontakt på Supervisors
  interne net. Portal afviste synkronisering korrekt, før der var en
  uafhængig godkendelse af, hvilken dataversion de to apps måtte bruge.
- Kopier med samme platform, filsystemlag, konfiguration og kilderevision
  bestod udlevering og aflevering af ét fiktivt kort på et *separat*
  internt testnet. Afleveringen var registreret efter genåbning.
- [Genstartskontrollen](https://github.com/Bib007/LTM-Local-Territory-Manager/actions/runs/51229046510)
  i den faktiske Desktop-pakke godkendte kun den aktuelle, skrivebeskyttede
  kopi med frisk svar fra et uafhængigt vidne. Ældre data og fraværende
  svar blev afvist. [En senere CI-kørsel](https://github.com/Bib007/LTM-Local-Territory-Manager/actions/runs/51243332961)
  verificerede en egentlig Supervisor-genstart med frisk uafhængig
  godkendelse og bevaret Desktop-loginfil. Den samme kørsel viste, at et
  fiktivt kort kunne udleveres, tages og afleveres i de to installerede
  containere via særskilte testprocesser, og at Desktop beholdt
  afleveringen efter genåbning af testjournalen. De kørende apps'
  almindelige synkronisering var stadig lukket.
- [Supervisor-prøven](https://github.com/Bib007/LTM-Local-Territory-Manager/actions/runs/51250327382/job/158307881863)
  på `034e3c5` opdaterede Portal fra 0.1.4 til 0.1.6. Chromium
  brugte samme virtuelle adgangsnøgle og åbnede samme fiktive kort
  efter opdateringen uden en ny invitation. Det var ikke en fysisk
  telefonprøve eller en opdatering af ejerens HAOS.
- [PDF- og Python-kontrollen](https://github.com/Bib007/LTM-Local-Territory-Manager/actions/runs/51299555761)
  på `2051148` bestod sikkerhedstjek og Python 3.10, 3.12 og 3.13.
  Minimum Python 3.10 gælder 2.0.0, ikke 1.16 Stable.

## Før tilbagevendende brug på HAOS

1. **Genstart:** Gendannelsesbeviset er med vilje til engangsbrug. Før en
   beta må almindelig genstart kunne bevare profilen uden at forveksle en
   gendannet, ældre kopi med det senest godkendte indhold. Verificér
   den valgte driftstjeneste for frisk godkendelse; genbrug ikke en gammel
   opgraderingskvittering eller CI-nøglen.
2. **Synkronisering i de kørende apps:** Forbind de faktiske Supervisor-apps
   til en uafhængig, vedvarende kontrol af dataversionen, og gentag
   kortforløbet i det miljø. Testnettet ovenfor og en vellykket første
   kontakt beviser ikke, at denne forbindelse allerede er aktiv.
3. **Udgivelse og én fælles brugertest:** Bevar de to eksisterende
   beta-spor, og hold Stable adskilt. Verificér det faktiske opdateringsspor,
   backup og tilbageførsel før ændring af en kørende installation. Saml
   derefter iPhone/Android/PC-prøverne i [én guide](combined-beta-acceptance.md).
   Brug kun fiktive data, og hold live-IB lukket.

Dette er CI-evidens og en reviewstatus, ikke en installationsvejledning
eller godkendelse til at opdatere en aktiv HAOS-installation.
