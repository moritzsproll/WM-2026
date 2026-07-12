# To-do: YouTube-Team

Ihr liefert die YouTube-Daten für die WM-Fanreaktionen. Der Datenkern (Matches, Bluesky,
Import) ist schon vorbereitet — ihr müsst nur Videos finden, Kommentare sammeln und zwei
CSV-Dateien zurückgeben.

## Was ihr bekommt

| Datei | Wo | Zweck |
|---|---|---|
| `data/exports/match_catalog.csv` | vom Datenkern-Team (nach Notebook 01) | Liste aller WM-Spiele mit `match_id` |
| `contracts/youtube_videos_template.csv` | im Repo | Vorlage für Videos |
| `contracts/youtube_comments_template.csv` | im Repo | Vorlage für Kommentare |
| `YOUTUBE_DATA_CONTRACT.md` | im Repo | Detaillierte Regeln |

Die `match_catalog.csv` liegt nicht im Git-Repo. Holt sie euch direkt vom
Datenkern-Team (Teams, Mail, geteilter Ordner).

---

## Eure Aufgaben

### 1. Match-Liste einlesen

- [ ] `match_catalog.csv` vom Datenkern-Team erhalten
- [ ] Spalten verstehen: `match_id`, `kickoff`, `home_team_name`, `away_team_name`, …
- [ ] `match_id` wird **unverändert** in euren Dateien übernommen

### 2. Pro Spiel 3 Videos finden

Für **jedes Match** in der Katalog-Liste:

- [ ] Genau **3 YouTube-Videos** zu diesem **einen** Spiel suchen
  - z. B. Highlights, Reaktionsvideos, offizielle Clips
  - **Keine** Sammelvideos zu mehreren Spielen
- [ ] Pro Video eintragen:
  - `video_id` (YouTube-ID aus der URL)
  - `match_id` (aus dem Katalog)
  - `video_title`, `channel_name`, `published_at`, `video_url`
  - `search_query` (mit der ihr das Video gefunden habt)
  - `selection_rank`: **1**, **2** oder **3** (jeden Rang genau einmal pro Match)

Vorlage: `contracts/youtube_videos_template.csv`

### 3. Kommentare zu diesen Videos sammeln

- [ ] Für jedes der 3 Videos die Kommentare exportieren
  - manuell, Browser-Extension, YouTube API oder eigenes Skript — egal wie
- [ ] Pro Kommentar eintragen:
  - `comment_id` (eindeutig)
  - `video_id` (muss in der Videodatei vorkommen)
  - `text_original` (nicht leer)
  - `published_at`, `updated_at` (ISO-Format, z. B. `2026-06-20T22:15:00Z`)
  - `author_name`, `like_count`, `reply_count` (Zähler ≥ 0)

Vorlage: `contracts/youtube_comments_template.csv`

### 4. Dateien abgeben

Speichert die fertigen Dateien hier (Ordner ggf. anlegen):

```text
data/raw/youtube/youtube_videos.csv
data/raw/youtube/youtube_comments.csv
```

- [ ] Beide CSVs an das Datenkern-Team schicken **oder** ins gemeinsame Repo legen
- [ ] Spalten exakt wie in den Vorlagen (keine Extra-Spalten, keine umbenannten Spalten)
- [ ] Keine doppelten `video_id` oder `comment_id`

---

## Checkliste vor Abgabe

- [ ] Jedes Match hat genau 3 Videos mit `selection_rank` 1, 2 und 3
- [ ] Jede `match_id` in den Videos existiert in `match_catalog.csv`
- [ ] Jede `video_id` in den Kommentaren existiert in `youtube_videos.csv`
- [ ] Keine leeren Pflichtfelder
- [ ] Zeitstempel sind gültig (ISO 8601 mit `Z` oder Zeitzone)
- [ ] `like_count` und `reply_count` sind nicht negativ

---

## Was danach passiert (nicht eure Aufgabe)

Das Datenkern-Team führt `notebooks/03_integration.ipynb` aus. Das importiert eure CSVs,
prüft sie automatisch und schreibt die Kommentare in die gemeinsame `reactions`-Tabelle
(zusammen mit den Bluesky-Daten).

Bei Validierungsfehlern meldet sich das Datenkern-Team mit der konkreten Fehlermeldung.

---

## Bei Fragen

- Format & Regeln: `YOUTUBE_DATA_CONTRACT.md`
- Technischer Import: `wm_fan_core/youtube_import.py`
- Ansprechpartner Datenkern-Team: _[Name eintragen]_
