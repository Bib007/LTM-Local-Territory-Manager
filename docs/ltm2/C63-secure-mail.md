# C63 · Sikker mail til afgrænset, syntetisk prøve

Status 12.12.2026 · Ingen leverandør er godkendt til drift. Ingen ekstern
mail, kontoændring, DNS-ændring eller betaling er gennemført. B03/O07/G04
tillader undersøgelse med 0 kr. ekstra løbende. C15 og B02 A gælder fortsat.

## Leverandører

- **Zoho Mail**. Offentlig DNS for localterritorymanager.com viser Cloudflare
  NS, MX hos mx.zoho.eu, mx2.zoho.eu og mx3.zoho.eu samt én SPF med
  `include:zohomail.eu ~all`. Der var intet DMARC-svar på _dmarc ved opslaget.
  DKIM-selector er ikke verificeret. Zoho Admin viste login, så konkret
  abonnement, region, alias og SMTP/API-rettigheder er ubekræftede.
  [Gratisplanen](https://www.zoho.com/workplace/pricing.html) omfatter i udvalgte
  regioner ét domæne, op til fem brugere og 5 GB pr. bruger.
  [SMTP](https://www.zoho.com/mail/help/zoho-smtp.html) er beskrevet for
  gratis organisationer med godkendt identitet. [Brugspolitikken](https://www.zoho.com/mail/help/usage-policy.html)
  udelukker automatisk og transaktionel mail uanset SMTP/API. Behold MX.
  [ZeptoMail](https://www.zoho.com/zeptomail/pricing.html) er kreditbaseret
  uden dokumenteret varig gratis ramme. [Zoho GDPR](https://www.zoho.com/mail/gdpr.html).
- **Cloudflare Email Sending** er valgt til adapteren, alene som prøve.
  [Workers Free](https://developers.cloudflare.com/email-service/platform/pricing/)
  kan sende gratis til destinationer verificeret i egen konto. Andre modtagere
  kræver Workers Paid. Indgående Routing kan ikke erstatte Sending.
  [REST](https://developers.cloudflare.com/email-service/api/send-emails/rest-api/)
  kræver et kontoafgrænset token med senderettighed og godkendt domæne.
  [SMTP](https://developers.cloudflare.com/email-service/api/send-emails/smtp/)
  findes også med TLS på port 465. Ingen SMTP-fallback. Kontrollér aktuelle
  [grænser](https://developers.cloudflare.com/email-service/platform/limits/)
  og gratisstatus i kontoen før prøven. Intet automatisk abonnementsskift.
- **Brevo Free** er reserve til vilkårlige modtagere. [300 pr. dag](https://help.brevo.com/hc/en-us/articles/208580669-FAQs-What-are-the-limits-of-the-Free-plan)
  deles med andet forbrug. Op til 1.000 beskeder kan havne i kø ved
  overskridelse. Bekræft transaktionsaktivering, SMTP-nøgle eller
  [API-nøgle](https://developers.brevo.com/docs/send-a-transactional-email),
  [afsender og domæne](https://help.brevo.com/hc/en-us/articles/12163873383186-Authenticate-your-domain-with-Brevo-Brevo-code-DKIM-DMARC).
  [Log og forhåndsvisning](https://help.brevo.com/hc/en-us/articles/4415743225746-Configure-a-custom-retention-period-for-your-transactional-logs-and-email-previews)
  kan gemmes ubegrænset som standard. Kræv deaktiveret indholdsvisning,
  dokumenteret sletning og købeskyttelse før brug. Ingen automatisk failover.
  [EU-datalagring](https://help.brevo.com/hc/en-us/articles/360001005510-Data-storage-location)
  dokumenterer ikke alle underbehandleres adgang. [GDPR](https://help.brevo.com/hc/en-us/articles/360001258744-How-does-Brevo-comply-with-the-GDPR).

## DNS og databehandling

Efter særskilt DNS-godkendelse kan et [separat afsendersubdomæne](https://developers.cloudflare.com/email-service/configuration/subdomains/)
bruges, fx noreply@auth.localterritorymanager.com. Kontrollér de konkrete
genererede bounce-MX/SPF og DKIM TXT-poster før accept. Undgå to SPF-poster
på samme navn. Bevar Zoho MX, SPF og DKIM på hoveddomænet. Kontrollér DMARC
på afsenderdomænet og arvet politik. Start evt. med p=none til overvågning,
kontrollér alignment og godkend rapportmodtageren før skærpelse.
Ingen ændring eller eksisterende afsendergodkendelse antages.

Mailudbyderen og modtagerens mailserver ser adresse, generisk emne, klar
engangskode og metadata. HTTPS gælder første hop, ikke ende-til-ende.
Domænet kan afsløre religiøs tilknytning. Afklar dataansvar, hjemmel,
eventuel artikel 9, dataminimering, DPA, underbehandlere, slettefrister,
brudshåndtering og overførselsgrundlag efter [GDPR](https://eur-lex.europa.eu/eli/reg/2016/679/oj).
[Cloudflare DPA](https://www.cloudflare.com/cloudflare-customer-dpa/) åbner for
behandling uden for EØS. Kontrollér faktisk aftaledækning, overførsler,
[aktivitetslog](https://developers.cloudflare.com/email-service/observability/logs/),
sporing, køer, backups og adgang. Kræv dokumenteret beskyttelse mod klartekst
i persistente køer og mod koder i logs, også hos leverandøren. Dette er ikke
verificeret. G01/G03/G04 og organisatorisk godkendelse består.

## Serverkontrakt

Ingen offentlig route eller aktivering som standard. Opret CloudflareMail
kun med særskilt godkendt konto, fast noreply-afsender, én verificeret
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
accepted kræver øjeblikkelig leverandørkvittering og vellykket handoff.
Det beviser ikke indbakkelevering. failed, expired, denied og uncertain
udleverer ingen hemmelighed. Kø eller ukendt resultat giver ingen ny
automatisk afsendelse. En mail kan være afgået ved samtidig tilbagekaldelse,
men den kan ikke alene indløses. Ingen garanti om præcis én ekstern levering.

## Afgrænset ekstern prøve efter særskilt tilladelse

1. Ejer godkender leverandør, nulpris, dataforhold, afsender, én egen
   verificeret testpostkasse og højst to syntetiske mails. Afvis køb.
   Stop hvis DNS kræver ændring uden særskilt godkendelse.
2. Verificér Sending-domæne, godkendt destination, rettigheder og logpolitik.
   Installér kortlivet token lokalt. Ingen nøgler i chat eller terminalhistorik.
3. Brug isoleret frisk testdatabase, en fiktiv konto og en separat beskyttet
   testklient. Kald tjenesten med godkendt invitation. Kontrollér kvittering,
   faktisk modtagelse, SPF/DKIM/DMARC og fravær af handle, links og persondata.
4. Gentag samme UUID uden ny mail. Efter 30 sekunder send én godkendt
   genudstedelse. Afvis gammel kode og handle. Indløs ny én gang til
   recovery_only. Kontrollér replay-afvisning og krav om ny UV-passkey.
5. Stop ved fejl eller usikkerhed. Tilbagekald testtoken og fjern fixtures,
   testmails og klienttilstand. Registrér kun build, udfald og DNS-pass/fail.
   Fysisk mobilprøve håndteres separat i I52.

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
