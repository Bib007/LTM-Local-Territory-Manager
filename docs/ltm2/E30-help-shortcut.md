# E30 · Hjælp, log ud og genvej

Portalens hjælpesektion forklarer invitation/adgangsnøgle, Mine distrikter
og eksplicit log ud på dansk og engelsk. Man skal kunne bruge siden med
en almindelig browser; en genvej er valgfri. Fold genvejsguiden ud for at
se de normale browsertrin på iPhone/iPad, Android og computer.

Genvejen går til Portalens startside, ikke en beskyttet kortvisning.
Ingen service worker, offline-cache, ny lagring eller ændring af logout.
Det eksisterende B62-logout afslutter den verificerede session; ukendt
udfald må ikke beskrives som bekræftet, og lukning af en fane er ikke logout.
Portalens lokale testtilstand og krav til særskilt aktivering er uændret.

Kilder til browsernes egne menuer: [Apple, Safari-genvej](https://support.apple.com/guide/iphone/iphea86e5236/ios)
og [Google, Chrome-genvej](https://support.google.com/chrome/answer/15085120).

Chromium-testen dækker hjælp og genvejsvejledning ved 320/390/768/1440 px,
begge sprog/temaer og tastatur. Den klikker ikke i den fysiske telefons
browser, og der er ikke oprettet genveje eller installeret noget.
