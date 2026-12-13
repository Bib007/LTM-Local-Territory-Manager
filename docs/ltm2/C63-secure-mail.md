# C63 · Sikker mail til afgrænset, syntetisk prøve

Status 12.12.2026 · C63-R2. Brevo erstatter Cloudflare som eneste
mailadapter. Ingen automatisk fallback, ingen offentlig webhook. Ejer har
oplyst, at auth.localterritorymanager.com er autentificeret, at
noreply@auth.localterritorymanager.com er oprettet, at forhåndsvisning er
deaktiveret, at logretention er én måned og at en testnøgle findes lokalt.
Disse indstillinger er ikke selvstændigt verificeret. Ingen ekstern
afsendelse eller godkendelse til drift indgår i R2.

## Leverandør og databeskyttelse

- [Brevo Free](https://help.brevo.com/hc/en-us/articles/208580669-FAQs-What-are-the-limits-of-the-Free-plan)
  tillader 300 mails pr. dag på tværs af kontoen. Op til 1.000 ekstra
  transaktionsmails kan havne i kø. En forsinket mail kan ankomme efter
  udløb. Ingen køb, opgradering eller betalingsfunktion i adapteren.
- [Zoho Mail](https://www.zoho.com/mail/help/usage-policy.html) udelukker
  automatisk transaktionsmail. Bevar eksisterende Zoho MX og SPF.
  [Cloudflare Free](https://developers.cloudflare.com/email-service/platform/pricing/)
  begrænser afsendelse til verificerede destinationer. Cloudflare er DNS-vært.
- Kontrollér [Brevo-domæne, DKIM og DMARC](https://help.brevo.com/hc/en-us/articles/12163873383186-Authenticate-your-domain-with-Brevo-Brevo-code-DKIM-DMARC)
  og kontrollér SPF for den faktiske envelope sender. Undgå dobbelt SPF på
  samme navn. Kontrollér DMARC-alignment via DKIM eller SPF. Ingen DNS-ændring.
- Modtageradresse, engangskode og metadata er synlige for mailudbydere.
  HTTPS dækker API-forbindelsen, ikke hele mailvejen. Domænet kan afsløre
  religiøs tilknytning. Afklar dataansvar, hjemmel, eventuel artikel 9,
  DPA, underbehandlere, sletning, backups og overførsler efter
  [GDPR](https://eur-lex.europa.eu/eli/reg/2016/679/oj).
  [EU-datalagring](https://help.brevo.com/hc/en-us/articles/360001005510-Data-storage-location)
  dokumenterer ikke alle adgangsforhold. Bekræft [logpolitik](https://help.brevo.com/hc/en-us/articles/4415743225746-Configure-a-custom-retention-period-for-your-transactional-logs-and-email-previews),
  ingen sporing eller indholdslogning og beskyttelse af vedvarende køer.
  G01/G03/G04, Desktop-binding og sikker overdragelse er fortsat driftskrav.

## C63-R2 · Leveringsbevis og loft

[POST /v3/smtp/email](https://developers.brevo.com/reference/send-transac-email)
bruger api-key i header og kun sender, én to-adresse, generisk subject og
textContent. HTTP 201 med ét messageId starter kun kontrol. Ingen kode,
adresse eller nøgle i URL. Brevos besked-id URL-kodes som filter i
[GET /v3/smtp/statistics/events](https://developers.brevo.com/reference/get-email-event-report).
Ingen vedvarende lagring af API-svar, eventdata eller besked-id.

Højst fire GET efter 0, 15, 35 og 59 sekunder fra pollingstart.
[Brevos generelle grænse](https://developers.brevo.com/docs/api-limits) for
GET /v3/smtp/statistics/events er fem kald pr. minut og to pr. sekund.
Den isolerede pilot reserverer ét opslag til forhåndskontrollen. Hold
kontoen fri for andre hændelsesopslag i mindst 61 sekunder før kontrollen
og under prøven. Vent mindst 61 sekunder efter sidste leveringsbekræftelse
før næste forhåndskontrol. Ved 429 standses prøven uden genforsøg.
Dette er en grænse pr. isoleret prøve. Parallel drift kræver fælles
kvotestyring på tværs af klienter og er ikke godkendt.
Spring passerede tidspunkter over. Der sendes kun én POST. Stop før næste
forsøg ved udløbet OTP eller 60 sekunders pollingbudget. Budgettet
kontrolleres igen efter netværkskald. Socket-timeout er fire sekunder pr.
operation. Kun delivered med eksakt messageId og email samt tidszoneangivet
date mellem afsendelsessekund og aktuel tid inden udløb kan bruges. Hvis
from findes, skal afsender også matche. Kræv synkroniseret ur. Et fyldt
resultatvindue, tvetydighed, kø uden levering, fejl, 429 eller timeout
giver ingen godkendelse. En bounce eller afvisning stopper forsøget.
Levering til modtagerserver er ikke bevis for læsning eller indbakkeplacering.
R1 kræver stadig særskilt positiv handoff og afsluttende commit.

Migration 012 reserverer ét tidsstempel i samme transaktion som koden.
Standardloftet er to forsøg i hele testdatabasens levetid, også efter fejl
og genstart. Brug aldrig en ny database for at omgå loftet. En fremtidig
konfiguration over to kræver særskilt godkendelse og bruger højst 300
reservationer i rullende 24 timer. Grænsen er lokal, ikke en aflæsning af
Brevos resterende kontokvote. Andre installationer, kampagner og allerede
kølagte mails kan forbruge den samme kvote. Kontrollér ledig kapacitet før test.

## Serverkontrakt

Ingen offentlig route eller aktivering som standard. Opret BrevoMail
kun med særskilt godkendt lokalt kontonavn, fast noreply-afsender, én verificeret
testdestination, approved=True og lokal nøglefunktion. Brug local_token
med absolut sti i privat servicekatalog uden sync, backup eller repo.
Kun regulær POSIX-fil ejet af tjenesten, ingen gruppe-/anden adgang,
links eller deling med C15-nøglen. Alternativt injiceres lokal OS-nøglering.
Ingen globale nøgler, miljødump, debug, HTTP-tracing eller crash-data.

MailDelivery(transport, provider=..., authorize=..., handoff=...) kræver
C15-transporten. Trusted Desktop skal verificere den aktuelle beslutning,
den unikke servergenererede UUID for leveringsforsøget, konto hos leverandør,
afsender og præcis modtager fra autoriseret lokal projektion. Funktionen
authorize(d, request_id, account, sender, destination) skal være gentagelig,
tidsbegrænset og afvise tilbagekaldt adgang. Ingen klientvalgte adresser.
Kald deliver(d, request_id) efter C13/C14-commit i stedet for separat C15 issue.
Kun handoff(d, request_id, otp_id) får handle via den særskilte beskyttede
bootstrapkanal. Kræv oprindelig godkendt modtagerkontekst, ingen URL, sync
eller logning og returnér True ved sikker overdragelse. Reel Desktop-binding
og beskyttet handoff er integrationskrav. Ingen mail indeholder handle,
navn, konto, kort, link eller distriktsoplysninger. A05 og B62 er uændrede.

Migration 010 gemmer request-hash, konto, tidspunkt og neutral status.
Dubletkontrol og kodeudstedelse committer sammen før netværk. Maks. tre
udstedelser pr. konto og 30 samlet pr. 600 sekunder med 30 sekunders pause
pr. konto. Pruning sker ved ny tilladt reservation. Ingen varig mailkø.
Samme UUID giver duplicate i beslutningens levetid. Et nedbrud kan efterlade
reserved. Gensend aldrig automatisk efter ukendt udfald. Brug nyt godkendt
UUID og ny kode inden for beslutningens frist. C15 roterer begge værdier
og bevarer alle forsøgsgrænser. Ved udløb kræves ny beslutning.

Ét ekstra forbindelsesforsøg før HTTP-data ved netværksfejl. Ingen retry
på TLS-fejl, efter POST eller ved uklar accept. Fast HTTPS-vært, TLS 1.2+,
certifikat- og værtskontrol, fire sekunders socket-timeout, ingen redirects.
accepted kræver verificeret leveringshændelse, vellykket handoff og commit.
Statusværdierne failed, expired, denied og uncertain indeholder ingen hemmelighed. Kø eller ukendt resultat giver ingen ny
automatisk afsendelse. En mail kan være afgået ved samtidig tilbagekaldelse,
men den kan ikke alene indløses. Ingen garanti om præcis én ekstern levering.

## Afgrænset ekstern prøve efter særskilt tilladelse

1. Kør først de syntetiske tests i isoleret Python 3.13 med portalens
   testafhængigheder. Kommandoen bruger udelukkende mock-HTTPS.

   `python -m unittest discover -s tests/integration -p test_portal_mail.py -v`

2. Afvent udtrykkelig tilladelse til højst to mails til præcis én
   ejerstyret testpostkasse. Bekræft Free, mindst to ledige mails, ingen
   kø, deaktiveret preview, logretention og adgang til både send og events.
   Stop hvis ændringer, betaling eller anden modtager er nødvendig.
3. Brug én isoleret 012-testdatabase, udelukkende fiktive portaldata,
   lokalt B62/C15-testmiljø, ingen offentlig lytter. Begræns udgående
   mailtrafik til api.brevo.com:443. Slå tracing, skærmoptagelse og
   HTTP-debug fra. Angiv kun den absolutte filsti til local_token lokalt.
   Kopiér aldrig nøgle, mailindhold eller handle til konsol, chat eller repo.
4. Efter godkendelse sammensættes tjenesten lokalt som nedenfor. Parametrene
   er betroede lokale værdier og funktioner. Uden verificeret Desktop-
   beslutning, modtagerkontrol og separat beskyttet testkanal skal prøven stoppe.

   ```python
   provider = BrevoMail(account="owner-test", sender=SENDER,
                        destination=owner_test_mailbox, local_secret=local_token(private_path),
                        approved=owner_approved, daily_limit=2)
   delivery = MailDelivery(transport, provider=provider,
                           authorize=verify_test_command, handoff=protected_test_handoff)
   ```

5. Opret én C13-testinvitation og kassér bearer-token. Brug et godkendt
   UUID med delivery.deliver(decision, request_id). Kræv accepted, faktisk
   modtagelse, korrekt DKIM/SPF/DMARC og fravær af links og handle. Samme
   UUID skal give duplicate uden mail. Stop ved usikkert udfald.
6. Efter mindst 61 sekunder fra leveringsbekræftelsen og inden beslutningen udløber bruges kun ét
   yderligere godkendt UUID. Kontrollér afvisning af første kodepar og
   engangsbrug af det nye til recovery_only. Verificér replay-afvisning
   og krav om UV-passkey. Ingen flere afsendelser. Fjern testdata og mails,
   aftal tilbagekaldelse af testnøglen med ejer. Registrér kun build,
   neutral status og pass/fail. Fysisk mobilprøve håndteres separat i I52.

## C63-R1 · Bekræftelse før indløsning

Migration 011 knytter reservationens request-hash til C15-kodens HMAC og
gemmer handle-hash på kvitteringen. Begge er envejsværdier. Ingen kode
eller råt handle gemmes. NULL fra før migration 011 giver altid afvisning.
Genudsted ældre koder. Historiske statusser uden handle-hash er ikke
leveringsbevis. En tom, HMAC-bundet værdi er kun til separat C15-udstedelse.

1. Reservér og rotér koden atomisk. Efter commit er status reserved.
2. Udfør POST og dernæst beskyttet handoff uden writer lock. Handoff
   kvitterer for sikker modtagelse af handle, aldrig for indløsning. Klienten
   skal vente på afsluttende succes før første forsøg. Tidlige forsøg tæller.
3. Efter positiv kvittering kontrolleres adminbeslutning, afsender,
   modtager, autorisationsrevision, aktivt grant, reservation, handle og
   tidsfrister igen under writer lock. Kun den samme reserved-række kan
   overgå til accepted. Funktionen returnerer først succes efter commit.
4. Ved både forsøgsregistrering og indløsning kræver en mailkode en
   committed accepted-kvittering for samme request-hash, konto og handle.
   Selve indløsningen genkontrollerer desuden HMAC og det aktuelle grant.
   Manglende kvittering afviser også efter oprydning eller genstart.

En klient kan have begge værdier før et nedbrud. Reserved giver stadig ingen
adgang. Ved manglende eller negativ handoff-kvittering fjernes kun koden for
den pågældende reservation. En forsinket kvittering kan ikke godkende eller
slette en nyere kode. Ved commit-fejl returneres uncertain uden ny POST.
Ved ukendt udfald er den holdbare database afgørende. En faktisk gennemført
commit efter bekræftet handoff er gyldig, selv hvis svaret til kaldet gik
tabt. Ved rollback forbliver koden spærret. Brug kun ny godkendt udstedelse
med nyt UUID inden for de eksisterende grænser.
