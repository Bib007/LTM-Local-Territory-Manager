# LTM 1.15.0-beta.6

- Start Territory Helper-importen på opsætningsguidens første trin, godkend alle kort, og fortsæt guiden bagefter. Kontrollér importadvarsler under Opfølgninger.
- Saml importerede lokationer i vejlisten med de enkelte adresser bevaret. Første import opretter ingen genprintopgaver.
- Foreslå en redigerbar ydergrænse ud fra distriktskortene, hent DAR-adresser inden for grænsen, og find vejlinjer i kortnotater med hentede DAR-data.
- Godkend kort med ugyldige rækker, ret de oprindelige værdier i Opfølgninger, og fortsæt guiden under en delvis import. Foreslå DAR-adresser fra importerede koordinater og se, om en distriktsgrænse er gemt.
- Se hvilken CSV-række eller KML-grænse der kræver kontrol, og hvad LTM fandt i eksporten. Match KML efter kort-id, kortnavn og distriktstype i mappen eller en entydig eksisterende grænse.
- Vælg automatisk adresser inden for alle gemte kortgrænser med én handling. Bevar eksisterende adressevalg, og spring nye adresser i flere kortgrænser over. Ignorér alle kendte kortoverlap samlet under Opfølgninger.
- Foreslå DAR-adresser fra importerede koordinater på alle kort samlet. Gem entydige match også på kort med uafklarede adresser, bevar gemte valg og grænser, og gennemgå usikre kort enkeltvis.
- Importér også en separat samlet distriktsgrænse som KML/GeoJSON; eksisterende grænse erstattes kun ved udtrykkeligt valg.
- Eksportér til Territory Helper fra Backup og vedligeholdelse: lokal ZIP med KML, skabelonbaserede CSV-filer og særskilt eksportkontrol. Automatisk opdeling ved 500 distrikter, 200 forkyndere, 500 tildelingsrækker og 1.000 lokationer pr. fil med nummerering, antal og importrækkefølge.
- Territory Helper-eksport: brug den faktiske distriktstype (standard (Imported)) på tværs af kort, lokationer og tildelinger. Eksportér eventuelt uden grænser, når kortene allerede er importeret; kontrollér kortmatch via Distriktsmatch.json.
- International Overture-adressehentning (beta): verificerede kilder i udvalgte områder i 12 lande, med kildeangivelse og kildebestemt printkontrol. Dækning kan være delvis. Koordinatmatch, Auto huse inden for grænsen, adressekontrol uden automatisk nedlæggelse, internationale IB og vejlinjeforslag fra lokale noter.
- Fysiske S-12-forsider med kildepligtige adresser kan printes med uafhængigt indtastede vejlinjer og uændret layout. Kildepligtige IB kan printes med særskilt uafhængigt registreret vejnavn og husnummer; blandede eksportformater følger fortsat deres eksisterende licensblokering. Komplet vej- og postnummerdækning er endnu ikke verificeret.
- Territory Helper-eksport i to trin: eksportér grænser først, match derefter faktiske importerede kort via en ny KML/GeoJSON-eksport fra Territory Helper. Tildelinger og lokationer bruger det verificerede kortnummer, ikke importens rækkefølge. Manglende eller tvetydige match stopper eksporten.

## English

- Start the Territory Helper import from the first step of setup, approve all territories, and continue the guide. Review import warnings under Follow-ups.
- Group imported locations in the road list and keep individual addresses. The first import creates no reprint tasks.
- Suggest an editable outer boundary from territory cards, download DAR addresses within it, and find road lines in territory notes using downloaded DAR data.
- Approve cards with invalid rows, correct the original values in Follow-ups, and resume setup during a partial import. Suggest DAR addresses from imported coordinates and see whether a territory boundary is saved.
- See which CSV row or KML boundary needs review and what LTM found in the export. Match KML using territory ID, territory name and folder type, or one matching known boundary.
- Automatically select addresses within all saved territory boundaries in one action. Preserve existing address selections and skip new addresses within multiple boundaries. Dismiss all known boundary overlaps together under Follow-ups.
- Suggest DAR addresses from imported coordinates across all territories. Save unambiguous matches even on territories with unresolved addresses, preserve saved selections and boundaries, and review uncertain territories individually.
- Import a separate overall territory boundary from KML/GeoJSON; replacing an existing boundary requires explicit selection.
- Export to Territory Helper from Backup and maintenance: local ZIP with KML, template-based CSV files and a separate review report. Automatically split files at 500 territories, 200 publishers, 500 assignment rows and 1,000 locations, with numbering, counts and import order.
- Territory Helper export: use the actual destination territory type (default (Imported)) consistently; optionally omit boundaries when already imported and verify territory mappings in Distriktsmatch.json.
- International Overture address retrieval (beta): verified sources in selected areas of 12 countries, with attribution and source-specific print restrictions. Coverage may be partial. Coordinate matching, automatic house selection within boundaries, address review without automatic retirement, international do-not-call entries and street-line suggestions from local notes.
- Physical S-12 fronts with attribution-required addresses can be printed using independently entered street lines without changing the layout. Attribution-required do-not-call entries can be printed using separate independently entered street names and house numbers; mixed-format exports retain their existing licensing gates. Complete street and postcode coverage is not yet verified.
- Two-step Territory Helper export: boundaries first, then match actual destination geometry from a Territory Helper KML/GeoJSON export. Assignments and locations use verified destination numbers. Missing or ambiguous matches block dependent exports.
