# E69 · Forslag fra fiktiv gruppeassistent

Efter opsætning af [den lokale prøve](first-fixture.md):

```sh
python scripts/start_ltm2_fixture.py --https --portal-login --portal-proposals
```

Dette er en særskilt loginrolle i samme startværktøj. Brug den fiktive
invitation og den certifikatverificerede Portal-adresse fra terminalen.
Der er 126 fiktive personer i seks grupper som standard. Brug kun et
opdigtet navn og en kort opdigtet begrundelse. Forslagskøen bruger den
gruppe, der følger med kontoen; der kan ikke vælges en anden gruppe.

Beskeden **Gemt i Portal. Afventer Desktop.** betyder, at den fiktive
anmodning er gemt i Portals isolerede prøvelager. Den er ikke leveret,
godkendt eller anvendt i Desktop. Der oprettes ingen konto, invitation
eller person automatisk. Log ud for at rydde formularen; stop med Ctrl+C
for at fjerne prøveinstallationen. Denne tilstand har ikke kort- eller
IB-funktioner og kan ikke kombineres med `--portal-ib`. Gruppelisten viser kun denne fiktive gruppes 21 medlemmer i standarddatasættet,
også personer uden konto. Prøv papirfilteret og den overskredne eksempeludlevering
for TEST-002. Listen ryddes ved logout. Statistik og sikker levering til Desktop
afprøves ikke her.
