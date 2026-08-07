# WM-Fanreaktionen – Datenkern

Dieses Projekt sammelt und verbindet Daten zu **allen Spielen einer Weltmeisterschaft**.
Es enthält bewusst noch keine Sentiment- oder Textanalyse.

## Datenfluss

```text
football-data.org -> teams + matches
Bluesky API       -> bluesky_posts_raw -> reactions
YouTube-Team      -> youtube_videos + youtube_comments_raw -> reactions
```

Alle Quellen werden über `match_id` mit einem Spiel verbunden. SQLite ist die
zentrale Datenhaltung; JSON und CSV dienen als Rohdaten bzw. Austauschformat.
Über `export_all_tables()` werden alle Datenbanktabellen zusätzlich als CSV in
`data/exports/` geschrieben. SQLite bleibt dabei die maßgebliche Quelle.

## Tabellen

- `teams`: Mannschaften
- `team_aliases`: alternative Namen wie Germany, Deutschland und GER
- `matches`: Spiele und getrennte Ergebnisse für reguläre Spielzeit,
  Verlängerung und Elfmeterschießen
- `bluesky_posts_raw`: noch nicht normalisierte Bluesky-Treffer
- `bluesky_search_hits`: Zuordnung eines Posts zu Match und Suchanfrage
- `bluesky_post_validation`: Annahme/Ablehnung mit Grund und Inhaltsmarkierung
- `youtube_videos`: statische Zuordnung eines Videos zu einem Match
- `youtube_comments_raw`: importierte YouTube-Kommentare
- `reactions`: validierte, gemeinsame Tabelle beider Plattformen
- `reaction_matches`: erlaubt die Zuordnung eines Inhalts zu mehreren Matches
- `collection_runs`: Fortschritt, Fehler und Zählwerte der Bluesky-Batchläufe

## Einrichtung

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Trage den football-data.org-Schlüssel in `.env` ein. Die Datei wird von Git
ignoriert. Alternativ kannst du die Variable vor Jupyter setzen:

```powershell
$env:FOOTBALL_DATA_API_KEY = "DEIN_SCHLUESSEL"
jupyter lab
```

Für die authentifizierte Bluesky-Suche ergänze in `.env` deinen Handle und ein
separat in Bluesky erzeugtes **App-Passwort**. Verwende niemals dein normales
Bluesky-Passwort:

```text
BLUESKY_HANDLE=dein_handle.bsky.social
BLUESKY_APP_PASSWORD=dein-app-passwort
```

## Reihenfolge

1. `notebooks/01_football_data.ipynb`: Datenbank erstellen und WM-Spiele laden.
2. `notebooks/02_bluesky.ipynb`: Suchvarianten an einem Match testen.
3. `scripts/collect_youtube_finished_matches.py`: YouTube-Rohdaten für beendete Spiele sammeln.
4. `scripts/collect_bluesky_raw_finished_matches.py`: Bluesky-Rohdaten für beendete Spiele sammeln.
5. `scripts/build_database_from_raw.py`: YouTube- und Bluesky-Rohdaten in
   `data/database/wm_fan_reactions.db` übernehmen.
6. `notebooks/03_integration.ipynb`: YouTube-CSV-Dateien einzeln prüfen und übernehmen.
7. `notebooks/04_bluesky_batch.ipynb`: Bluesky direkt über die DB sammeln, wenn keine Raw-CSV-Stufe nötig ist.

Die Batch-Sammlung überspringt bereits vollständig abgeschlossene Matches.
Fehlgeschlagene oder partielle Läufe werden in `collection_runs` dokumentiert
und können beim nächsten Start fortgesetzt werden.

Die YouTube-Kollegen erhalten:

- `data/exports/match_catalog.csv`
- `contracts/youtube_videos_template.csv`
- `contracts/youtube_comments_template.csv`
- `YOUTUBE_DATA_CONTRACT.md`

Sie liefern `youtube_videos.csv` und `youtube_comments.csv` im gleichen Format
zurück. Jede Videozeile muss eine `match_id` aus dem Match-Katalog enthalten.
Standardmäßig werden pro Match genau drei Videos mit den Rängen 1, 2 und 3
verlangt. Kommentar-IDs, Video-IDs, Zeitstempel und Zähler werden validiert.

### YouTube-Sammlung für beendete Spiele

Das Skript `scripts/collect_youtube_finished_matches.py` sammelt für alle
beendeten Spiele aus `data/exports/match_catalog.csv` jeweils drei Videos und
die öffentlich verfügbaren Top-Level-Kommentare. Als Videoquellen werden nur
die Kanäle `FIFA`, `MAGENTA SPORT`, `Sportschau Fußball` und
`sportstudio fußball` berücksichtigt.

Der YouTube-Schlüssel wird aus `YOUTUBE_API_KEY` oder `GOOGLE_API_KEY` gelesen:

```powershell
$env:YOUTUBE_API_KEY = "DEIN_SCHLUESSEL"
python scripts/collect_youtube_finished_matches.py
```

Die offiziellen Lieferdateien werden hier geschrieben:

```text
data/raw/youtube/youtube_videos.csv
data/raw/youtube/youtube_comments.csv
```

Zusätzlich dokumentiert `data/raw/youtube/youtube_video_candidates_report.csv`,
welche drei Videos pro Spiel ausgewählt wurden. Antworten auf Kommentare werden
nicht als eigene Zeilen gespeichert; ihre Anzahl steht wie im Datenvertrag
vorgesehen in `reply_count`.

## Datenbank aus Rohdaten bauen

Die SQLite-Datenbank ist die maßgebliche Arbeitsdatei. Der komplette Import aus
den vorhandenen Rohdaten läuft so:

```powershell
python scripts/build_database_from_raw.py
```

Das Skript liest `data/raw/youtube/` und `data/raw/bluesky/`, ersetzt die
Plattformdaten in `data/database/wm_fan_reactions.db` und befüllt danach die
gemeinsame Tabelle `reactions`. CSV-Exports werden nur auf Wunsch erzeugt:

```powershell
python scripts/build_database_from_raw.py --export-csv
```

## Datenqualität

Ein Bluesky-Post wird nur übernommen, wenn mindestens ein Alias beider Teams im
Text steht und `created_at` innerhalb von 24 Stunden vor bzw. nach Anpfiff liegt.
Ablehnungen erhalten einen Grund wie `missing_team_alias`,
`outside_time_window` oder `invalid_created_at`. Mögliche News-/Botquellen
werden als `possible_news` bzw. `possible_bot` markiert, aber nicht gelöscht.

Automatisch gepflegt werden offizielle Teamnamen, Kürzel, akzentfreie Varianten
und einige verbreitete lokale Namen. Weitere Aliase können über
`contracts/team_aliases_additional.csv` ergänzt werden.

## NLP-Pipeline (Sentiment, Emotion, Themen)

Alle drei Verfahren sind mehrsprachige Transformer-Modelle (kein
Übersetzungsschritt) und laufen als eigene Precompute-Skripte, die ihre
Ergebnisse versioniert in SQLite ablegen (`sentiment_method` /
`emotion_method` / `topic_method`), damit ältere Verfahren nicht überschrieben
werden.

| Analyse | Modell | Begründung |
|---|---|---|
| Sentiment | `cardiffnlp/twitter-xlm-roberta-base-sentiment-multilingual` | Auf Social-Media-Text trainiert, ~8 Sprachen |
| Emotion | `MilaNLProc/xlm-emo-t` | Gleiche XLM-T-Architektur wie Sentiment, aber nur 4 Klassen (Freude/Wut/Angst/Trauer), keine "neutral"-Klasse -- unterhalb `EMOTION_CONFIDENCE_THRESHOLD` wird auf `no_emotion` gemappt |
| Themen | BERTopic + `paraphrase-multilingual-MiniLM-L12-v2` | TF-IDF-Clustering wuerde Sprachen nicht gemeinsam behandeln; semantische Embeddings schon |
| Sprache | fastText `lid.176` | Schnell, offline, keine API-Abhaengigkeit |

Diese Modelle brauchen `torch`/`transformers`/`bertopic`, die auf sehr neuen
Python-Versionen (getestet: 3.14) keine stabilen Wheels haben. Separates
venv mit **Python 3.12** einrichten:

```powershell
python3.12 -m venv .venv312
.\.venv312\Scripts\Activate.ps1
pip install -r requirements.txt
pip install torch transformers sentencepiece fasttext bertopic sentence-transformers wordcloud stopwordsiso
```

fastText-Sprachmodell einmalig herunterladen (liegt unter `models/`, ist
gitignored):

```powershell
curl -o models/lid.176.ftz https://dl.fbaipublicfiles.com/fasttext/supervised-models/lid.176.ftz
```

Alle drei Analysen auf der gesamten Datenbank berechnen (laeuft je nach
Textmenge mehrere Stunden, daher am besten nacheinander bzw. im Hintergrund):

```powershell
python scripts/precompute_sentiment_ml.py
python scripts/precompute_emotion_ml.py
python scripts/precompute_topics_ml.py
```

Torschützenkönig-KPI aktualisieren (eigener football-data.org-Endpunkt
`/v4/competitions/WC/scorers`, getrennt vom Match-Endpunkt, der keine
Scorer-Daten liefert):

```powershell
python scripts/update_top_scorers.py
```

## Dashboard

Das Streamlit-Dashboard liest direkt aus `data/database/wm_fan_reactions.db`
und hat 5 Reiter: **Overview** (KPIs, Reaktionsverlauf mit Turnier-Meilensteinen,
Turnierbaum -- unabhängig von den Filtern) sowie **Sentimentanalyse**,
**Emotionserkennung**, **Themenanalyse** und **Word Cloud** (gemeinsam gefiltert
über Plattform, Turnierphase, Team und Spiel in der Seitenleiste).

```powershell
streamlit run dashboard/app.py
```

Ohne das optionale `watchdog`-Paket erkennt Streamlit Codeänderungen nicht
zuverlässig automatisch -- nach Dashboard-Änderungen ggf. manuell neu starten
oder vorher `pip install watchdog` ausführen.

## Tests

```powershell
python -m pytest -q
```

## Wichtige Abgrenzung

Die öffentliche historische Bluesky-Suche ist keine Garantie für eine
vollständige Erfassung aller Posts. Suchtreffer, Suchanfragen und Validierung
werden deshalb getrennt gespeichert. Die Daten stellen eine über die
Bluesky-Suche erreichbare Stichprobe dar.
