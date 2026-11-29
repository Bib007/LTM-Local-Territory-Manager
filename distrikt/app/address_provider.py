"""Installation-level address source preference. International fetching is not yet enabled."""
PROVIDERS=('danish','manual','overture')

def choice(value):
    if value not in PROVIDERS:
        raise ValueError('Vælg en gyldig adressekilde.')
    return value

def selected(store):
    return (store.get('settings','config') or {}).get('address_provider','danish') if store is not None else 'danish'

def set_preference(store, config, value):
    value=choice(value)
    if value!=config.get('address_provider','danish'):
        task=store.get('settings','address-check-task') or {}
        if task.get('run'):
            raise ValueError('Afslut eller stop den automatiske adressekontrol før adressekilden ændres.')
    config['address_provider']=value

def require_danish(store):
    if selected(store)!='danish':
        raise ValueError('Den valgte adressekilde bruger ikke dansk adressehentning. Skift kilde under Indstillinger → Forbindelser.')


def external_data_enabled(store):
    return (store.get('settings','config') or {}).get('external_data_enabled', True) is not False if store is not None else True


def require_external_data(store):
    if not external_data_enabled(store):
        raise ValueError('Ekstern datahentning er slået fra. Brug lokale data, eller slå den til under Indstillinger.')
