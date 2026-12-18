# Samlet lokal forkynderprøve: kort, IB og statistik

Efter opsætning fra [den lokale vejledning](first-fixture.md):

```sh
python scripts/start_ltm2_fixture.py --https --portal-login --portal-ib --portal-combined
```

Brug den fiktive invitation og den certifikatverificerede Portal-adresse fra
terminalen. I den samme forkyndersession kan du arbejde på et fiktivt kort,
se godkendte fiktive IB-adresser og S-12-bagsiden, og vælge **Vis menighedens
statistik** fra kortoversigten. Tallene er faste eksempler uden filtre.
**Tilbage til distrikter** rydder statistikvisningen uden at lukke login.
Logout lukker begge visninger. Ctrl+C fjerner prøveinstallationen.

Gruppeassistenten testes stadig i [sin egen prøvekørsel](E69-local-proposal.md).
Dette er fortsat på samme computer, ikke HAOS eller en fysisk telefonprøve.
Kort- og IB-kvitteringer er lokale i Portal; ingen sikker levering til Desktop,
virkelige oplysninger, invitationer pr. mail eller udgivelse.

## Særskilt prøve af den beskyttede synkronisering

Fra en kildekopi med de samme Python-afhængigheder som den lokale kandidat:

```sh
python scripts/rehearse_ltm2_guarded_sync.py
```

Hvis standardmappen til midlertidige filer ligger på tmpfs eller et netværksdrev,
så sæt `TMPDIR` til en skrivbar mappe på et understøttet lokalt filsystem, f.eks.
ext4. Desktop-vagten afviser lagring, den ikke kan verificere; slå den ikke fra.

Prøven bruger D66-regressionens midlertidige Portal- og Desktop-databaser.
Desktop udsteder et fiktivt kort via den lokalt bundne mTLS-forbindelse. Når
forbindelsen lukkes, tager den fiktive forkynder kortet, melder det gennemgået
og beholder det, og afleverer det derefter i Portal-fixturen. Efter
genforbindelse henter Desktop hændelserne via mTLS. Prøven afbryder en import
og taber en kvittering undervejs. Den verificerer de gemte hændelser, begge
gennemgange og at ejerskabet til sidst ligger tilbage i Desktop. Ved succes
vises én JSON-linje med resultatet, uden kortnumre, id'er eller nøgler.

Det er en selvstændig protokolprøve, ikke synkronisering fra browserkandidaten
ovenfor. Brugerhandlingerne kaldes direkte i Portal-fixturen; der åbnes ingen
produktionstjeneste, og der leveres ingen IB-data. Lokale, syntetiske
commitbeviser er ikke uafhængig G41-verifikation. Prøven installerer eller
starter ikke noget på HAOS.
