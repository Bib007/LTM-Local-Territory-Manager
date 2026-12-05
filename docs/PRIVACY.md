# Privatliv og datastrømme

[English](PRIVACY.en.md)

Maskinen, som kører Python-appen, opbevarer de private SQLite-filer. Desktopversionen bruger en lokal forbindelse. HA-versionen bruger den valgte private adresse, appens eget login og LAN/VPN. Appregistreringer sendes ikke til udvikleren, telemetri eller en AI-tjeneste.

| Handling | Hvad forlader maskinen | Modtager |
| --- | --- | --- |
| Almindelig redigering af kort, forkyndere, IB og udleveringer | Intet til udvikleren | Kun den lokale server |
| Visning af OpenStreetMap | Kortflisernes koordinater og almindelige forbindelsesoplysninger, som viser det betragtede område | OpenStreetMap |
| Online vejforslag | De offentlige vej-/postnummerdele, der søges efter | Adressetjenesten |
| Hentning af adresser og bygninger | Vej/postnummer eller et geografisk rektangel | Officielle danske adressetjenester / OSM |
| Valgfri Google-forbindelse | OAuth-godkendelse og API-kald | Google |
| Godkendt offentligt kort | En godkendt PDF med digitalt kort, printforside og adresseliste | Den valgte Google Drive-konto |
| Privat backup | En fil, der hentes til browser/enhed | Det sted, hvor operatøren efterfølgende gemmer den |

Delte kort-PDF’er viser alle tilladte adressepunkter med ens røde prikker og husnumre og har derudover en adresseliste fra side 3. Listen indeholder vej, husnummer, eventuelt postnummer og kun de etage-/dørdetaljer, som allerede er godkendt til offentlig visning. IB-tilknyttede enheder vises højst på husnummerniveau uden etage/dør, og den private IB-liste bliver på det fysiske korts bagside. Det digitale kort viser datoerne for seneste gennemgang og den aktuelle udlevering, når datoerne findes. Efter godkendelse kan appen opdatere dem automatisk. PDF’en udelader IB-status, private noter, forkyndernavne, tidligere udleveringer og databasefiler.

IB-ændringer kræver et nyt billede dannet i browseren og en ny godkendelse. Serveren kan uploade et godkendt billede, men danner ikke selv nye OSM-billeder. Fjernelse af forældet offentlig adgang kræver kontakt til Google. Følg delingsstatus og løs eventuelle fejl.

Webdemoen har opdigtede data og gemmer ændringer i den enkelte browser. Den har ingen privat import, rigtig Google-publicering eller forbindelse til en installeret app. Webværten modtager almindelige webforespørgsler; browserens demotilstand er ikke en delt serverdatabase.

Offentlig kildekode og installationspakker indeholder programfiler og tomme formularer. Lokale databaser, rigtige geografiske filer, private kortbilleder, adgangskoder og forbindelsesfiler skal blive på eget system. Den offentlige programudgave bygger på en gennemgået filsamling med en selvstændig historik.

Lokal drift kan begrænse deling og give kontrol. Den dokumenterer ikke i sig selv lovmæssig overholdelse. Følg gældende regler, lokale instruktioner og passende praksis for adgang, opbevaring og sletning. Dette dokument beskriver programmet og er ikke juridisk rådgivning.

Private sikkerhedskopier kan indeholde data længere end appens 48 timers gendannelsesvindue. Gamle kopier skal håndteres særskilt. Del aldrig rigtige registreringer i fejlmeldinger eller AI-samtaler.
