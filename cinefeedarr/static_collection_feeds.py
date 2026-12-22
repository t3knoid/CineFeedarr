"""Write collection-specific static Radarr feeds into a built site."""

from pathlib import Path

from .collection_feeds import collection_json, collection_rss
from .presets import COLLECTION_FEEDS


def write_collection_feeds(session, out_dir, base_url, collections=None):
    root = Path(out_dir) / "feeds"
    root.mkdir(parents=True, exist_ok=True)
    if collections is None:
        collections = tuple(COLLECTION_FEEDS)
    written = []
    for collection in collections:
        metadata = COLLECTION_FEEDS.get(collection, {})
        title = metadata.get("name", collection.replace("-", " ").title())
        description = metadata.get(
            "description",
            metadata.get("source", f"CineFeedarr {collection} collection"),
        )
        rss = collection_rss(
            session,
            collection,
            title=title,
            link=f"{base_url.rstrip('/')}/presets/{collection}/",
            description=description,
            base_url=base_url,
        )
        json_data = collection_json(session, collection)
        for suffix, content in (("rss", rss), ("json", json_data)):
            path = root / f"{collection}.{suffix}"
            path.write_text(content, encoding="utf-8")
            written.append(path)
    return written
