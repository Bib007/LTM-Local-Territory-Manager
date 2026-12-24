"""Illustrated Danish handover guide, generated without live records or extra libraries."""
from textwrap import wrap

from pdf_export import pdf_document, text

INK = '0.10 0.19 0.27'
BLUE = '0.12 0.34 0.53'
PALE = '0.91 0.95 0.98'
RULE = '0.66 0.75 0.81'
PAPER = '0.98 0.99 1'
GOLD = '1 0.93 0.75'


def label(x, y, value, size=11, color=INK):
    return color + ' rg ' + text(x, y, value, size)


def box(x, y, width, height, color):
    return f'{color} rg {x} {y} {width} {height} re f'


def rule(x, y, width):
    return f'{RULE} RG 0.7 w {x} {y} m {x+width} {y} l S'


def paragraph(x, y, value, width=86):
    return [label(x, y-15*i, row) for i, row in enumerate(wrap(value, width))]


def page(number, title, intro):
    return [
        box(0, 709, 595.28, 132.89, BLUE),
        label(42, 803, 'LTM / GUIDE TIL OVERDRAGELSE', 11, '1 1 1'),
        label(42, 752, title, 30, '1 1 1'),
        *paragraph(42, 677, intro),
        rule(42, 44, 512),
        label(42, 28, 'LTM LÆSEARKIV  /  Illustrationer med fiktive data', 9),
        label(502, 28, f'{number} / 3', 9),
    ]


def section(y, title, description):
    return [label(42, y, title, 14, BLUE), *paragraph(42, y-21, description)]


def cards_example():
    panels = [
        ('S-12 / Forside', 'Kort 24', 'Eksempelvej: 2-8', 'Ret vejlinjen i feltet.'),
        ('IB-bagside', 'Kort 24', 'Eksempelvej 4', 'Ret adressen i feltet.'),
        ('S-13 / Historik', 'Kort 24', 'Anna Eksempel', 'Udfyld datoer og navn.'),
    ]
    commands = []
    for i, (heading, number, field, note) in enumerate(panels):
        x = 42 + i*173
        commands.extend([
            box(x, 460, 166, 120, PALE),
            label(x+11, 557, heading, 12, BLUE),
            label(x+11, 536, number, 10),
            box(x+11, 500, 144, 24, '1 1 1'),
            label(x+17, 508, field, 10),
            label(x+11, 477, note, 9),
        ])
    return commands


def log_example():
    commands = [box(42, 540, 512, 46, PALE), box(42, 512, 512, 28, PAPER)]
    for x, heading, value in zip(
            (54, 127, 294, 426),
            ('Kort', 'Forkynder', 'Udleveret', 'Afleveret'),
            ('24', 'Anna Eksempel', '04.12.2026', '(åben)')):
        commands.extend([label(x, 555, heading, 11, BLUE), label(x, 522, value, 11)])
    return commands


def map_example():
    return [
        box(42, 435, 512, 155, PALE), box(55, 447, 158, 130, '1 1 1'),
        label(67, 557, 'Distriktskort', 12, BLUE),
        rule(67, 545, 124),
        label(67, 525, '24 · Eksempelkvarter', 10),
        label(67, 501, '25 · Prøvekvarter', 10),
        box(227, 447, 314, 130, PAPER),
        f'{BLUE} RG 2 w 256 470 m 290 550 l 386 554 l 374 482 l h S',
        f'{BLUE} RG 2 w 386 554 m 501 544 l 519 474 l 374 482 l h S',
        label(309, 513, '24', 17, BLUE), label(442, 511, '25', 17, BLUE),
        box(299, 487, 5, 5, BLUE), box(414, 534, 5, 5, BLUE),
    ]


def handover_pdf():
    first = page(1, 'Videre uden LTM',
                 'Brug læsearkivet, hvis en anden skal overtage distriktsarbejdet, eller I vil fortsætte med papir og almindelige filer.')
    first += section(620, 'Start med at pakke ZIP-filen ud',
                     'Gem originalen privat. Brug samme kortnummer i PDF, papir og regneark.')
    first += cards_example()
    first += section(440, 'S-12 og IB · ret eller skriv i hånden',
                     'Åbn forsider og IB-bagsider fra PDF-mappen. Klik i et udfyldeligt felt, ret teksten, og gem en kopi. Genåbn den for at kontrollere, at ændringen blev gemt.')
    first += section(352, 'S-13 · før historikken videre',
                     'Vælg tjenesteåret i S-13-mappen. Udfyld udlevering, aflevering og eventuel gennemgang efter jeres arbejdsgang. Opret et nyt ark for næste tjenesteår.')
    first += section(264, 'Når et felt ikke kan redigeres',
                     'Prøv en PDF-læser med formularstøtte, brug tekstnoter på en kopi, eller print og skriv i hånden. Kortgrafik og faste PDF-sider kan bruges som underlag.')
    first += section(176, 'Opbevar arkivet privat',
                     'PDF, CSV og KML kan indeholde private oplysninger. Del kun det nødvendige med den ansvarlige, og brug en sikker overdragelse.')

    second = page(2, 'Før et manuelt register',
                  'Brug ét register til den daglige drift. Det kan være et regneark eller en mappe med udskrifter og en håndskrevet udleveringsliste.')
    second += [label(42, 620, 'Eksempel på én udlevering', 14, BLUE), *log_example()]
    second += section(474, 'Udlever og aflever',
                      'Slå kortet op i kort.csv. Filtrér udleveringer.csv på tomt afleveret-felt for at finde aktive udlån. Tilføj en række ved udlevering, og udfyld afleveret ved returnering.')
    second += section(389, 'Registrér gennemgange, adresser og IB',
                      'Brug gennemgange.csv til datoen for en gennemgang. Slå adresser op i adresser.csv, og hold ib.csv eller IB-bagsiden ajour. Bevar kortnumre med foranstillede nuller som tekst.')
    second += section(304, 'Hold styr på opgaver og øvrige lister',
                      'Brug PDF/04-alle-opgaver.pdf som oversigt og opgaver.csv til status og næste dato. Forkyndere, områder, forsidetekster og KTM-besøg har hver deres CSV, hvis I bruger dem.')
    second += section(219, 'Åbn CSV med de rigtige indstillinger',
                      'Vælg UTF-8 og semikolon ved import. Gem en arbejdskopi som regneark, eller print de relevante tabeller. Opdater selv kopierne, når noget ændres i jeres register.')
    second += section(134, 'Afstem ved overdragelsen',
                      'Sammenlign aktive udleveringer, seneste gennemgange og IB. En PDF-rettelse opdaterer hverken CSV, KML eller LTM.')

    third = page(3, 'Se distrikterne på et kort',
                 'Digitale kort i PDF-mappen kan åbnes eller printes direkte. Hvis I vil zoome og tænde eller slukke for distrikter, kan I åbne KML-filen i et kortværktøj.')
    third += [label(42, 619, 'Eksempel på to distriktsgrænser', 14, BLUE), *map_example()]
    third += section(399, 'Find filen',
                     'Åbn KML-mappen, og find distriktskort.kml. Den indeholder de gemte grænser og adressepunkter for kort med geografi.')
    third += section(329, 'Se den i Google Earth',
                     'I Google Earth på nettet kan du vælge Ny og åbne en lokal KML-fil. Vælg distriktskort.kml, find kortnummeret i listen, og zoom ind. Google Earth Pro kan også åbne KML.')
    third += [
        box(42, 171, 512, 86, GOLD),
        label(55, 235, 'Ved upload til et kortprojekt', 13),
        *paragraph(55, 216, 'KML kan indeholde adressepunkter og kortnavne. Brug kun et godkendt, privat miljø, og del aldrig hele ZIP-filen, IB eller personlister med et kortværktøj.', 81),
    ]
    third += section(141, 'Fortsæt med det, I har',
                     'Kort uden gemt geografi findes i forsiderne og tabellerne. Hold ændringer i jeres eget register. Brug en separat LTM-backup, hvis LTM senere skal gendannes.')
    return pdf_document([first, second, third])
