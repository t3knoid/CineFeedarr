"""Write collection-specific static Radarr feeds into a built site."""
from pathlib import Path
from .collection_feeds import collection_json, collection_rss


def write_collection_feeds(session, out_dir, base_url, collections=('angelika', 'international-arthouse')):
    root = Path(out_dir) / 'feeds'
    root.mkdir(parents=True, exist_ok=True)
    written = []
    for collection in collections:
        rss = collection_rss(session, collection, title=collection.replace('-', ' ').title(),
                             link=f'{base_url.rstrip("/")}/presets/{collection}/',
                             description=f'CineFeedarr {collection} collection', base_url=base_url)
        json_data = collection_json(session, collection)
        for suffix, content in (('rss', rss), ('json', json_data)):
            path = root / f'{collection}.{suffix}'
            path.write_text(content, encoding='utf-8')
            written.append(path)
    return written
