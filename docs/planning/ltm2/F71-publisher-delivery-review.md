# F71 · Forslag til leveringskontrakt (ikke godkendt)

Kun syntetisk design. [Payloadskitsen](F71-publisher-proposal-payloads.schema.json)
bruges ingen steder i kørende kode. Den ændrer ikke A05 v1/v2, journaler,
parring, browserrettigheder, API-ruter eller leveringsstatus.

1. **Gemt i Portal:** B62 giver kvittering for egen gruppe, når den fiktive
   køpost er skrevet. Gruppen, kontoen og revisionsnumrene kommer fra
   serverens autoritative binding, aldrig fra formularen. Kun navn og kort
   begrundelse fra gruppetjener eller gruppeassistent. Brug den eksisterende
   validering for synlige tegn og normalisering; skemaet kontrollerer kun formen.
2. **Modtaget i Desktop:** Undersøg genbrug af D21's autoriserede, holdbare
   kvittering. Samme forslag-ID, afsendt hændelse og hash skal stemme sammen
   med parring, epoch og revisionsbeviser. Kvittér først efter én atomisk
   Desktop-commit. En genafspilning med identisk dokumentation må ikke skabe
   et andet forslag. Ved afvigelse eller brud på friskhed: ingen aflevering
   eller ændring af forkynderkartotek. Ingen kvittering fra en HTTPS-status alene.
3. **Behandlet i Desktop:** Kun Desktop-administrator afgør sagen.
   Ved navnesammenfald vælges en eksisterende person i samme gruppe, eller
   der vælges et nyt entydigt navn. Ingen automatisk gruppeflytning, konto,
   invitation eller mail. Behandling og holdbart resultat skrives atomisk.
   Portal får kun resultat for eget forslag, ikke det valgte forkynder-id,
   privat begrundelse eller navn fra en anden gruppe.

Før aktivering kræves et særskilt versionsreview: ny hændelse og resultat i
den godkendte udgave af A05, ingen fallback, ingen omskrivning af tidligere
journaler. Afprøv tabt kvittering, nøjagtig retry, genstart, tilbagekaldt
rolle, gruppeskift, konflikt ved navnesammenfald, restore-fence og tidligere
A05-peers. Det kræver et selvstændigt, nuværende D21/G41-bevis; ingen lokal
syntetisk prøve erstatter driftstilladelsen.

## Lokal prøve af administratorens valg

Kør `PYTHONPATH=distrikt/app python -m unittest discover -s docs/planning/ltm2 -p test_f71_review_probe.py`.
Prøven genbruger nøgleindekset for Desktop-navne og aliaser. Den afviser
navnekollision, valg uden for gruppen, flyttet person og en forældet liste.
Kaldet returnerer kun et lokalt udkast til handling, uden at oprette, knytte
eller flytte en person. Det er ikke bevis for godkendelsesret, sikker transport,
holdbar genafspilning eller transaktionsgrænse.
