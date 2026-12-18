# E69 · Fiktive menighedstal uden filtre

Efter opsætning fra [den lokale vejledning](first-fixture.md):

```sh
python scripts/start_ltm2_fixture.py --https --portal-login --portal-statistics
```

Brug den fiktive invitation og den certifikatverificerede adresse fra
terminalen. Menighedens statistik viser kun faste fiktive totaler, ingen
personer, grupper, filtre eller mulighed for at åbne detaljer. Logout
rydder tallene. Dette er en særskilt tilstand i den lokale prøve og kan
ikke bruges sammen med kort, IB eller gruppeassistenten.
Tallene er ikke udledt af virkelige data eller synkroniseret med Desktop.
Prøven er ikke en godkendelse af, hvilke virkelige tal der kan vises sikkert.
