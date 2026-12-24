"""Self-contained desktop entry, without system Python or private cloud services."""
import runpy
import sys

import server
import s13_reader  # Ensure separate PDF reader is included by PyInstaller.


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args == ['--ltm-check-network-resources']:
        # Offline validation in the actual frozen binary: no credentials or
        # requests to Google/DAR and no changes to any user data.
        import json
        import ssl
        import urllib.request
        from address_source import datafordeler_opener
        from sharing import google_opener
        from publication_dates import date_font
        for opener in (datafordeler_opener(),google_opener()):
            handler=next(h for h in opener.handlers if isinstance(h,urllib.request.HTTPSHandler))
            context=handler._context or ssl.create_default_context()
            if not context.check_hostname or context.verify_mode!=ssl.CERT_REQUIRED or context.cert_store_stats()['x509_ca']<1:
                raise RuntimeError('Invalid HTTPS trust configuration')
        date_font()
        print(json.dumps({'ok':True,'build':server.IMPORT_BUILD}))
        return
    if args == ['--ltm-check-overture-client']:
        from overture_preview import check_client
        check_client();return
    if args and args[0]=='--ltm-overture-download':
        from overture_preview import worker
        worker(args[1:]);return
    if args == ['--ltm-read-s13']:
        # Maintain the existing disposable subprocess boundary for PDF imports.
        runpy.run_module('s13_reader', run_name='__main__')
        return
    server.main(args)


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        print('LTM kunne ikke starte: ' + str(error), file=sys.stderr)
        sys.exit(1)
