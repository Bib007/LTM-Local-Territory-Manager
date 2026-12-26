# LTM 2.0.0 · Menighedens første HAOS-beta

Denne udviklingsgren er til menighedens egen installation af Desktop og
Portal. LTM 1.16 Stable og dens data ændres ikke. Første leverance er HAOS,
ikke Mac, Windows eller en guide til andre menigheders domæner. Den senere
selvhosting skal oprette sin egen identitet, eget domæne og eget lager;
denne installations Portal er ikke en fælles hostingtjeneste.

Installationsaftalen adskiller tre ting:

1. Browserens HTTPS-adresse, hvor forkynderen logger ind med passkey.
2. De to faste Supervisor-appidentiteter til intern, gensidigt autentificeret
   trafik. En offentlig browseradresse må aldrig bruges som synk-peer.
3. En separat HTTPS-versionstjeneste, som kun får revisionsnumre og
   kontrolsummer. Kort, personer, IB og passkeys bliver i appene.

De to apps skal eje hver sin private, vedvarende installationskonfiguration
med samme installations-ID. Den oprettes uden at overskrive tidligere valg.
Et match erstatter ikke certifikattillid, pairing-kvittering, ejerskab eller
uafhængig versionskontrol. Værktøjet må derfor ikke kalde installationen
forbundet alene fordi filerne matcher.

Næste produktstykke er den administratorstyrede D19-parring med de
eksisterende godkendte mekanismer samt tydelig status i Desktop. Derefter
forbinder vi invitation til en forkynder og udlevering af almindelige kort.
Den eksisterende fiktive prøve ændrer ikke det normale login eller data.

## Klargør installationsindstillinger

Fra kildekoden køres følgende på administratorens egen maskine. Output skal
være en ny mappe, og versionsadressen skal være installationens egen
HTTPS-versionstjeneste, ikke Portalens webadresse.

```sh
python3 -m scripts.prepare_haos_deployment \
  --output /absolut/privat/menighed-haos \
  --version-origin https://version.example.test
```

Der oprettes ét rollebeskyttet dokument pr. app. Der hentes ingen data, og
ingen tjeneste startes. Et eksportpar er endnu ikke en D19-parring.

## Lokal godkendelse af Portalens peer

`portal.haos_pair_enrollment.enroll_portal_peer` er Portalens lokale
førstegangsforløb, ikke en browserfunktion. Den lokale administrator
godkender den eksakte D19-binding med de to separat kontrollerede
certifikatfingeraftryk. Desktop beviser, at den har sin egen nøgle, og
Portal gør det samme uden at hente Desktop-nøglen. Portal gemmer først
parringen, når begge beviser og administratorens godkendelse er valideret.
Rollefilerne skal matche hinanden, men kan ikke erstatte disse kontroller.

Koden er verificeret med de eksisterende isolerede lagre. Endnu mangler
appstartens brug af det lokalt ejede lager og Desktop-side installationsflow.
De nuværende D19-lagre er udtrykkeligt fiktive; de omdøbes ikke til
menighedslagre. At Portal har gemt sin binding betyder hverken, at begge
apps er parret, eller at der må synkroniseres.

Desktop har et separat, lokalt D19-register under
`/data/ltm-deployment/desktop-peer`. Den lokale administrator placerer
sin separate nøgle i den private mappe. Registeret oprettes først ved en
gyldig, underskrevet godkendelse, og en senere ændring af installationens
identitet åbner ikke det gamle register. Hverken en kopi af et fiktivt
register eller Desktop-brugerprofilen er en gyldig erstatning. Appen
starter ikke automatisk synkronisering ud fra dette register.

Portal har tilsvarende et særskilt register under
`/config/ltm-deployment/portal-peer` med sit eget databaseformat. Det
indeholder kun identitet, godkendelser og transportparring, ikke
Portal-konti, kort eller adgangsnøgler. Det oprettes kun eksplicit og kan
ikke erstatte det fiktive datalager eller et menighedslager. Den målrettede
prøve etablerer samme D19-legitimation i begge appregistre og læser den
igen efter genåbning. Den afprøver ikke opdatering på brugerens HAOS eller
synkronisering af distrikter.

Begge HAOS-kandidatapps har den eksplicitte indstilling
`congregation_peer_transport` (slået fra som standard). Med den slået til
og de lokale registre og certifikater på plads svarer Portal kun på den
interne Supervisor-adresse; Desktop laver én forbindelsesprøve ved
opstart. Prøven bekræfter gensidig TLS og det gemte peer på begge sider.
Den udstiller ingen kort-, login- eller skrivemetoder. Den er verificeret
mellem to lokale netværksadresser; en Supervisor-installation er endnu
ikke afprøvet. Denne funktion frigiver ikke synkronisering.

## Invitation til en forkynder

Den lokale invitationsadapter udsteder kun en kode, hvis Desktop har
godkendt den eksakte beslutning og Portal stadig ser den angivne konto
som en aktiv forkynder. Den bruger den eksisterende C13-kode og udløbstid,
og viser beta-adressen separat fra koden. Den sender ingen mail, ændrer
ingen adgangsnøgle og opretter ikke en konto for brugeren. Adapteren skal
stadig kobles til Desktopens verificerede beslutninger og Portalens
driftslager; en gemt parring alene giver ikke invitationstilladelse.

### Første opsætning af konto og adgangsnøgle

Menighedens beta starter med et tomt app-ejet kontolager. Der migreres ikke
en gammel beta-adgangsnøgle. Det nye lager bruger Portalens allerede
lokalt godkendte installationsidentitet. Det ligger under
`/config/ltm-deployment/portal-accounts`, adskilt fra både peer-registret
og det gamle prøvelogin. Et eksisterende lager nulstilles ikke.

Den lokale prøve oprettede et tomt lager, gennemførte C13-udstedelse til en
fiktiv, eksplicit godkendt forkynder og genåbnede kontoen uden at ændre det
gamle prøvelager. Det er ikke en test af browserlogin eller oprettelse af
en adgangsnøgle på en fysisk enhed.

Når Portalens parregister og administratorens offentlige nøgle ligger i
den private appmappe, kan den lokale operatør køre
`python3 -m portal.haos_setup initialize-accounts` som Portal-processens
bruger. Kommandoen kan ikke overskrive et eksisterende lager, starte en
offentlig tjeneste eller oprette en konto. Det næste trin er at koble
den lokale Desktop-beslutning til invitationen.

B12-login kan nu åbnes lokalt mod det nye kontolager og den faste
WebAuthn-adresse `betaportal.localterritorymanager.com`. Testen indløser
en fiktiv invitation gennem den eksisterende B62-protokol og henter
registreringsindstillinger til netop beta-domænet. Den opretter ikke en
fysisk passkey og starter ingen offentlig loginrute. Kontoens faktiske
Desktop-autorisation skal leveres af en godkendt driftskilde; den må ikke
erstattes af en vellykket forbindelsestest eller en fast testkonto.

Før konto-oprettelsen kan den lokale operatør køre
`python3 -m portal.haos_setup initialize-peer --admin-key /absolut/privat/nøgle.pem`.
Den uafhængigt installerede administrator-public key skal allerede være i
Portalens private peer-mappe. Kommandoen tjekker, at nøglerne hører sammen,
før der oprettes et register. Den private nøgle kopieres ikke, og
kommandoen bekræfter kun administratoren, ikke en Desktop-parring eller
adgang til kort.

Med de to private rollemappers certifikater på plads kan administratoren
gennemføre første parring mellem to lokale konsoller:

1. Sammenlign certifikaternes fingeraftryk ad en separat, betroet vej.
2. På Portal kør `python3 -m portal.haos_setup pair-portal --admin-key
   /privat/operator.pem --desktop-cert /privat/desktop.pem --desktop-pin
   HEX --portal-pin HEX`. Tag kun Desktopens **offentlige** certifikat med.
3. På Desktop kør `python3 -m portal.haos_setup prove-desktop --desktop-pin
   HEX --portal-pin HEX`. Overfør den ene udfordringslinje direkte til
   denne konsol, og før svaret direkte tilbage til den ventende Portal.
   Udfordringen er kortvarig; læg den ikke i log, mail eller chat.
4. Før Portalens kvitteringslinje direkte til Desktop-kommandoen
   `python3 -m portal.haos_setup finish-desktop --desktop-pin HEX
   --portal-pin HEX`. Den lokale Desktop-administrator skal kontrollere,
   at linjen faktisk kom fra den netop gennemførte Portal-handling.

Nøgler flyttes ikke mellem appsene. Det er en administratorfunktion på
lokale konsoller, endnu ikke en knap i HAOS. Den samme lokale prøve
gennemfører begge sider og efterfølgende TLS-kontrol. Den afprøver ikke
installation i en rigtig Supervisor, login på en fysisk enhed eller distriktsudlevering.

På Desktop opretter `python3 -m portal.haos_setup initialize-desktop`
den private mappe og dens separate lokale administratornøgle. Gentagen
kørsel overskriver ingenting. Servicecertifikaterne installeres fortsat
eksplicit; kommandoen udsteder dem ikke.

Desktop har en lokal forhåndsvisning under Portalindstillinger, hvor
administratoren kan vælge præcis én nuværende forkynder i en
tjenestegruppe. Valget genlæses under den aktuelle administrators
rettigheder og viser kun navn, gruppe og beta-adresse. En telefon, mail,
anden gruppe eller privilegeret rolle følger ikke med. Funktionen
opretter eller sender ingen invitation endnu: Den skal kobles til en
verificeret Desktop-beslutning på Portalens side.

### Uafhængig kontrol af dataversion

Den nye HAOS-kontrol læser kun revisionsnummer og kontrolsum for Desktop
og Portal. Den bruger udelukkende den særskilte HTTPS-adresse, som
operatøren lagde i appens lokale konfiguration. Hvis en af de lokale
versioner ændres under kontrollen, fristen udløber eller tjenesten ikke
bekræfter begge versioner, afvises kontrollen. Den må ikke bruges som
konto-, kort- eller synkroniseringstilladelse. Der er ikke gjort et
live-kald eller aktiveret en Cloudflare-tjeneste til dette trin.

Portalens kontolager kan nu foretage en kontobeslutning med en særskilt
versionskontrol: Den reserverer den aktuelle dataversion før den lokale
ændring, gemmer den nye version sammen med selve ændringen og returnerer
først succes efter den eksterne kvittering. Tjenesten modtager kun
revisionsnumre og lokalt nøglebeskyttede kontrolsummer. Et tabt svar
udløser ikke automatisk gentagelse eller frigivelse. Dette kræver den
faktiske, verificerede Desktop-journal som kilde. Prøven bruger fiktive
konti og en lokal erstatning for versionstjenesten; intet er aktiveret i drift.

Portal kan også anvende kontrollen ved udstedelse af en invitation til
en eksisterende, godkendt forkynder. Før reservationen kontrolleres den
eksakte Desktop-beslutning for hver udstedelse, inklusive gentagelser.
Koden returneres først, når den nye dataversion er kvitteret. En lokal
prøve forbinder det med B12-invitationsindløsning på beta-domænet, men
bruger en fiktiv Desktop-autoritet og en lokal erstatning for
versionstjenesten. Det offentlige login må endnu ikke aktiveres:
indløsning, nøgleregistrering og ændring af kontorettigheder skal også
bindes til det verificerede driftsforløb.

Desktop kan nu gemme en eksplicit godkendelse af det forhåndsviste valg i
en særskilt lokal journal. Den genlæser administratorens rettigheder og
forkynderen, bruger stabile konto- og forkynder-ID'er, afviser et ændret
valg og flytter ikke automatisk en person til en ny gruppe. Godkendelsen
udløber efter 60 sekunder. Prøven viser, at journalen kan genåbnes, og at
den hverken indeholder navn eller telefon. Transport af beslutningen og
bekræftelse på den uafhængige dataversion er stadig nødvendige før
Portal kan bruge den; denne journal giver ikke i sig selv adgang.

Med den lokale Desktop-journal oprettet vises nu **Gem valget lokalt**
efter forhåndsvisning. Bekræftelsen er engangsbrug, knyttet til den
samme administrators aktuelle session og udløber efter 60 sekunder.
Desktop tjekker igen, at personen og gruppen er de samme, før beslutningen
skrives. Knappen sender ikke en invitation og må først kobles til Portal
efter en verificeret, holdbar overførsel.

Desktop-journalen adskiller lokale kladder fra bekræftede
versionsændringer. At gemme en kladde ændrer ikke den fælles dataversion.
Ved en godkendt ændring revalideres administrator og forkynder, begge
versionsnumre kontrolleres, og Desktop returnerer først den gemte
beslutning efter den uafhængige kvittering. Appens almindelige, lokale
knap gemmer fortsat kun kladder, indtil den verificerede anden app kan
levere den aktuelle version.

Før Desktop udleverer en gemt beslutning til den interne transport, kan
den nu kontrollere, at det stadig er den seneste godkendelse, og at
administratoren, forkynderen, gruppen, fristen og den uafhængige
dataversion stadig stemmer. Den afleverer kun interne ID'er og den
oprindelige frist. En lokal kladde kan ikke udleveres. Den faktiske
netværksmodtagelse i Portal er fortsat ikke slået til.

Appene kan nu udveksle deres reelle journalversioner på samme
HAOS-interne, gensidigt autentificerede forbindelse. Hver app beregner
sin egen værdi og verificerer begge via sin egen uafhængige konfiguration;
en forkert eller forældet version giver ikke klarmelding. Desktop kan vise
resultatet separat fra selve forbindelsestesten. Det er verificeret
lokalt med to separate appregistre, rigtige TLS-sokler og en lokal
erstatning for versionstjenesten. Det er endnu ikke en tilladelse til at
overføre en forkynderkonto, en invitation eller et kort.

Portalens første modtager kan nu bruge en i forvejen verificeret
Desktop-beslutning til at oprette præcis én almindelig forkynderkonto og
udstede koden i samme transaktion. Den afviser ændrede grupper og
gentagelser, kan ikke ændre en eksisterende konto og opbevarer kun
interne ID'er i dette trin. Ingen kode frigives uden den uafhængige
kvittering. Prøven er lokal og bruger en fiktiv verifieret afsender;
modtageren er endnu ikke på netværket.

Lokal samlet prøve: En administrator logger ind i Desktop, vælger en
fiktiv forkynder, og den rigtige Desktop-journal gemmer godkendelsen.
Portal opretter derefter den ene konto og indløser invitationen til
passkey-opsætning. Prøven bruger de to rigtige kodeveje og begge
vedvarende journaler. Versionstjenesten og overleveringen mellem
processerne er lokale testadaptere; prøven er derfor ikke en
netværksprøve af de installerede HAOS-apps.

`python3 -m portal.haos_setup initialize-login-keys` klargør
Portalens separate tekniske servicenøgler i det nye konto-slot. De er
ikke forkynderens passkey. Appen bruger det samme sæt efter genstart og
opretter ikke automatisk et nyt sæt, hvis filen mangler. Den lokale prøve
åbner loginservicen igen med de gemte nøgler og afviser en ny oprettelse.

### Første automatiske overlevering mellem parringens konsoller

I en **isoleret Supervisor med de to lokale, fiktive test-apps** kan
operatøren køre én kommando fra testværtens Docker-miljø, efter at begge
registre, certifikater og de separat verificerede fingeraftryk er klar:

```sh
python3 -m scripts.haos_pair_operator --private-fictional \
  --desktop-pin DESKTOP_HEX --portal-pin PORTAL_HEX \
  --admin-key /privat/operator.pem --desktop-certificate /privat/desktop.pem
```

Stierne er Portalens lokale stier. Værktøjet flytter de korte beskeder
direkte mellem de eksisterende to konsolkommandoer og skriver hverken
parringskode eller kvittering til terminalen. Det åbner ikke en
netværksrute, starter ingen synkronisering og genprøver ikke en fejl
automatisk. Hvis sidste trin fejler, kan Portal allerede have gemt sin
side. Kontrollér derfor begge registre, før en operatør prøver igen.

Denne automatisering er udviklet og afprøvet lokalt med kontrollerede
konsolsvar. Første afprøvning i de installerede apps er en særskilt
prøve. Dette er ikke endnu en knap i Home Assistant.

På den private invitationsforbindelse kan den beskyttede modtager nu
bede Desktop om at genkontrollere den eksakte, kortvarige godkendelse.
Desktop genlæser administratorens session, forkynderen, gruppen og sin
journalversion uden at skrive til journalen. Portalens egen
versionskontrol og kontotransaktion gælder stadig; et svar på
forbindelsen er ikke en konto- eller korttilladelse. Den lokale prøve
viser, at en afvist genkontrol hverken opretter konto, udsteder kode
eller holder den uafhængige version låst. Den beskyttede modtager er
endnu ikke aktiveret i den normale installerede Portal.

### Målrettet digital udlevering

Skeln mellem **læg i den digitale pulje** og **udlevér til én valgt
forkynder**. Det eksisterende A05 V2-`reservation.grant` binder kort,
generation, handover og revisioner, men indeholder ikke en modtager.
Desktop må derfor ikke bruge denne besked alene til en målrettet
udlevering. Portal skal under samme verificerede reservation kunne
binde én konto og håndhæve bindingen på både visning og modtagelse.

Desktop har en lokal forhåndskontrol af kort, papirplacering og
modtager. Den kan genkontrollere det eksakte udvalg under den
eksisterende D20-transaktion, men opretter ikke selv en reservation.
En almindelig lokal arbejdsmappe må ikke bruge den beskyttede
skrivevej. Fortsæt med en versioneret modtagerbinding; tilføj ikke
uventede felter til den eksisterende lukkede V2-kontrakt.

### Fælles konto for den isolerede kortprøve

Kontotjek og A05-kortjournal har hver sin revisionskæde. De må ikke
overskrive eller erstatte hinandens versionspar. Den fiktive prøve skal
bevare én parring og én forkynderkonto: samme installations-ID, Portal-ID,
epoke, begge certifikatfingeraftryk, konto og autorisationsrevision.
Kortvisningen genbruger den aktuelle login-session uden at oversætte den
til en fast testkonto. Den etablerer stadig sit eget kontrollerede
kortbevis og kontrollerer den eksakte modtager i D21. Et udløbet kontotjek,
et gruppeskift eller et andet certifikat afviser brug af kortet.

Dette er endnu ikke en installeret kortfunktion. Prøven må hverken åbne
IB eller aktivere fælleskort som erstatning, når det målrettede bevis
mangler. Det separate versionspar for kort og den samme konto mangler
fortsat at blive samlet og verificeret i Supervisor.

### Normal parret Portal-opstart

I den parrede Portal-kandidat vælger kombinationen af
`congregation_peer_transport` og `public_beta_login` ét fælles
kontolager til Desktop-godkendelser og browserlogin. Den fiktive
loginproces startes ikke parallelt. Det samme eksisterende beta-domæne
og den lokalt installerede tunnelkonfiguration bruges; opstart ændrer
ikke DNS. Manglende login- eller tunnelopsætning stopper den nye rute.

En invitation kan kun udstedes efter Desktops aktuelle godkendelse og
den uafhængige versionskvittering. Den godkendte lokale Portal-operatør
kan se ventende konto-ID'er med
`python3 -m portal.haos_invitation_handoff --pending` og hente én
invitation med `--take KONTO_ID`. Den engangskode står adskilt fra
startlinket, udleveres kun én gang og sendes ikke automatisk med e-mail.
Kør ikke kommandoen i en delt terminal eller et job med synlige logs.
Ingen app-rute udleverer koden.

Det normale kontolagers egne nøgler genbruges ved genstart; en nøgle fra
den tidligere separate fiktive profil er ikke bekræftet som migreret.
Normal installations-, login- og returprøve på udgivelsespakkerne er
fortsat særskilt fra de lokale kontroller.
