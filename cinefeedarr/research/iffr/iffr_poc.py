"""IFFR saved-HTML multi-page parser. Requires beautifulsoup4. No network access."""
from __future__ import annotations
import argparse
import csv
import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from urllib.parse import urljoin, urlparse
from bs4 import BeautifulSoup

SECTIONS = {'tiger-competition': 'Tiger Competition', 'big-screen-competition': 'Big Screen Competition'}
META = re.compile(
    r"^(?:(.+?)\s*\|\s*)?(\d{1,3})['’]\s*\|\s*(.+?)(?:\s*\|\s*(.+))?$"
)

@dataclass
class Film:
    title: str
    director: str
    country: str
    runtime_minutes: int
    festival_year: int
    section: str
    source_url: str
    premiere: str = ''
    tmdb_id: int | None = None
    release_year: int | None = None

def parse_listing(html: str, *, year: int, section_slug: str, min_runtime: int = 70):
    if section_slug not in SECTIONS:
        raise ValueError('Unknown section')
    soup = BeautifulSoup(html, 'html.parser')
    cards = soup.select('ul[data-component="list-films"] [data-component="teaser-film"]')
    films, skipped = [], []
    for card in cards:
        link, meta = card.select_one('h3 a[href]'), card.select_one('p.text-md.font-bold')
        if not link or not meta:
            skipped.append('missing title link or metadata')
            continue
        title = link.get_text(' ', strip=True)
        match = META.fullmatch(meta.get_text(' ', strip=True))
        if not match:
            skipped.append(f'{title}: unrecognized metadata')
            continue
        director, runtime, country, premiere = match.groups()
        if int(runtime) < min_runtime:
            continue
        url = urljoin('https://iffr.com', link['href'])
        films.append(Film(
            title,
            (director or '').strip(),
            country.strip(),
            int(runtime),
            year,
            SECTIONS[section_slug],
            url,
            (premiere or '').strip()
        ))
    next_link = soup.select_one('nav.pagination a.next[href]')
    next_url = urljoin('https://iffr.com', next_link['href']) if next_link else None
    return films, {'cards': len(cards), 'skipped': skipped, 'next_page': next_url}

def parse_pages(paths, *, year, section_slug, min_runtime=70):
    films, seen, reports = [], set(), []
    for path in paths:
        page_films, info = parse_listing(path.read_text(encoding='utf-8-sig'),
                                         year=year, section_slug=section_slug,
                                         min_runtime=min_runtime)
        duplicates = 0
        for film in page_films:
            key = film.source_url.rstrip('/').casefold()
            if key in seen:
                duplicates += 1
                continue
            seen.add(key)
            films.append(film)
        reports.append({'file': str(path), **info, 'extracted': len(page_films), 'duplicates': duplicates})
    return films, reports

def main():
    ap = argparse.ArgumentParser(description='Combine saved IFFR competition listing pages')
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument('--input', type=Path, nargs='+', help='One or more saved HTML files')
    group.add_argument('--input-dir', type=Path, help='Directory containing saved HTML pages')
    ap.add_argument('--glob', default='*.html', help='File pattern with --input-dir')
    ap.add_argument('--year', type=int, required=True)
    ap.add_argument('--section', choices=sorted(SECTIONS), required=True)
    ap.add_argument('--min-runtime', type=int, default=70)
    ap.add_argument('--output', type=Path, default=Path('iffr_candidates.json'))
    args = ap.parse_args()
    if not 1972 <= args.year <= 2100 or args.min_runtime < 0:
        ap.error('Invalid year or runtime threshold')
    paths = args.input if args.input else sorted(args.input_dir.glob(args.glob))
    if not paths or any(not p.is_file() for p in paths):
        ap.error('No readable HTML files found')
    films, reports = parse_pages(paths, year=args.year, section_slug=args.section,
                                 min_runtime=args.min_runtime)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps([asdict(f) for f in films], indent=2, ensure_ascii=False), encoding='utf-8')
    csv_path = args.output.with_suffix('.csv')
    with csv_path.open('w', encoding='utf-8-sig', newline='') as out:
        writer = csv.DictWriter(out, fieldnames=list(Film.__dataclass_fields__))
        writer.writeheader()
        writer.writerows(asdict(f) for f in films)
    for report in reports:
        print(f"{report['file']}: {report['cards']} cards, {report['extracted']} extracted, "
              f"{report['duplicates']} duplicates, {len(report['skipped'])} unparseable")
        if report['next_page']:
            print(f"  Next page advertised: {report['next_page']}")
        for warning in report['skipped'][:5]:
            print('  Warning:', warning)
    print(f'Combined {len(films)} unique films from {len(paths)} file(s) -> {args.output}, {csv_path}')
    print('Note: pagination links are reported, not fetched. Save each page locally.')

if __name__ == '__main__':
    main()
