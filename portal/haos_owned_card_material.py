"""One fixed S-12 front for the isolated owned-account card rehearsal."""
from .s12_pdf import static_pdf

OWNED_CARD_NUMBER = "TEST-OWNED"
OWNED_CARD_NAME = "TEST-D21-OWNED"
OWNED_FRONT = static_pdf(b"BT /F1 14 Tf 30 40 Td (TEST-D21 Owned) Tj ET\n")
