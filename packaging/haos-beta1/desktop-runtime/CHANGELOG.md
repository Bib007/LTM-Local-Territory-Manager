# Ændringslog · Distrikt Beta til Home Assistant

## 2.0.0-beta.4

- **Portalinvitationer:** Desktop og Portal bruger samme gyldighed for mailinvitationer. En e-mailet engangsinvitation gælder i op til 10 minutter, mens selve den kontrollerede overførsel fortsat skal ske inden for ét minut.
- **Portal-indstillinger:** Den separate LTM Portal-fane vises nu også for godkendte brugerprofiler i HAOS-betaen.
- Eksisterende betadata og lokale HAOS-app-id’er genbruges.

## 2.0.0-beta.3

- **Portalinvitationer:** Åbn Indstillinger → LTM Portal → Invitationer. Når betamail er konfigureret, kan en administrator sende et personligt startlink med en tydelig knap til en tilladt testmailadresse. Engangskoden vises separat.
- **Opgradering:** En godkendt Beta 10-kopi, som allerede bruges i Beta 2, genbruges uden ny import.

## 2.0.0-beta.2

- **Opgradering fra Beta 10:** Importen forbereder en separat 2.0-kopi fra en godkendt fiktiv Beta 10-backup og kontrollerer, at posterne stemmer. Den oprindelige Beta 10-profil og Stable overskrives ikke.

## 2.0.0-beta.1 · 24. december 2026

- **Desktop og Portal:** Brug Desktop i en pc-browser til at invitere en fiktiv bruger, udlevere kort og se kvitteringen efter aflevering i Portal.
- **Kort og IB:** Den parrede Portal kan tage og aflevere kort, vise begge sider af S-12 og sende fiktive IB-forslag til behandling i Desktop.
- **Overblik:** Gruppevisning, menighedsstatistik og Forslag er med. Kort, der er reserveret digitalt, kan ikke udleveres igen på papir; andre papirudlån kan fortsætte med Portal slukket.
- **Kendt opstartsproblem:** En almindelig opdatering fra Beta 10 kan stoppe, fordi den eksisterende testprofil ikke er klargjort til 2.0. Afinstallér ikke for at løse fejlen. Den almindelige Home Assistant-backup omfatter ikke Beta 10's datalager.
- **Afgrænsning:** Kun HAOS og fiktive data. Stable, normal Portal og produktionsdata er ikke del af denne beta.

## 1.16.0-beta.10 · 17. december 2026

- LTM-logoet blev gjort større på brede skærme. Nyhedsvinduet viser versionsnavnet uden gentagelse.
